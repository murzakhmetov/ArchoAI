#!/usr/bin/env bash
# Checks the whole ArchoAI system on this Raspberry Pi and prints PASS / FAIL / SKIP per part.
#
#   bash server/check_all.sh          # everything (about 5-10 minutes)
#   QUICK=1 bash server/check_all.sh  # without the slow parts (app end-to-end run, web build, ESP32)
#
# Test data is removed again; the live rows and files are never changed (see each test's notes).
# Logs of failed parts are printed at the end; all logs stay in the folder shown at the start.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$REPO/scripts/scripts/venv/bin/python"
FLUTTER="$HOME/development/flutter/bin/flutter"
export PATH="$HOME/.local/bin:$HOME/development/flutter/bin:$PATH" FLUTTER_SUPPRESS_ANALYTICS=true
# On the Pi a live suite that cannot reach the server, or finds no keys, is a FAIL, not a SKIP
# (server/tests/test_server_api.py). Run with ARCHOAI_REQUIRE_SERVER=0 on a machine without the server.
export ARCHOAI_REQUIRE_SERVER="${ARCHOAI_REQUIRE_SERVER:-1}"
LOGS="$(mktemp -d /tmp/archoai-check.XXXXXX)"
results=()
failed=()

step() {   # name, command...
  local name="$1"; shift
  local log="$LOGS/$(echo "$name" | tr -c 'A-Za-z0-9' '_').log"
  printf '%-48s' "$name"
  if ( "$@" ) >"$log" 2>&1; then   # a subshell: "cd" and "exit" stay inside the step
    local skipped
    skipped="$(tail -1 "$log" | grep -oE '[0-9]+ skipped' || true)"
    echo "PASS${skipped:+ ($skipped)}"; results+=("PASS  $name")
  elif [ $? -eq 77 ]; then
    echo "SKIP ($(tail -1 "$log"))"; results+=("SKIP  $name")
  else
    echo "FAIL"; results+=("FAIL  $name"); failed+=("$name|$log")
  fi
}
skip() { echo "$1"; exit 77; }   # only used inside steps, which run in a subshell
# A unittest suite: SKIP when every test was skipped (a live suite without its server, keys or packages),
# FAIL when it finds no test; PASS says how many were skipped (server/tests/run_suite.py).
suite() { "$PY" -B "$REPO/server/tests/run_suite.py" "$@"; }

services() {
  systemctl is-active --quiet archoai-supabase.service || { echo "archoai-supabase.service is not active"; return 1; }
  systemctl is-active --quiet archoai-api-lan.service || { echo "archoai-api-lan.service is not active"; return 1; }
  # The systemd unit is a oneshot that stays active after the stack died, so look at the containers
  # themselves: docker failing or no container running is a failure, not an empty (clean) list.
  local filter="label=com.supabase.cli.project=ArchoAI" containers unhealthy ports
  # stderr is kept out of the list (a docker warning on a healthy stack must not look like a sick container)
  containers="$(docker ps --filter "$filter" --format '{{.Names}} {{.Status}}' 2>/dev/null)" \
    || { echo "docker ps failed: $(docker ps --filter "$filter" 2>&1 | tail -n 3)"; return 1; }
  [ -n "$containers" ] || { echo "no Supabase container is running"; return 1; }
  # "(unhealthy)" contains "healthy": only "(healthy)" counts as healthy.
  unhealthy="$(printf '%s\n' "$containers" | grep -v '(healthy)' | grep -v supabase_rest || true)"
  [ -z "$unhealthy" ] || { echo "unhealthy: $unhealthy"; return 1; }
  ports="$(docker ps --filter "$filter" --format '{{.Ports}}' 2>/dev/null)" || { echo "docker ps failed (ports)"; return 1; }
  printf '%s\n' "$ports" | grep -q '0\.0\.0\.0\|:::' \
    && { echo "a container port is published on all interfaces"; return 1; }
  return 0
}

clock() {
  # sensor_data, box_data and scanner rows are stamped with this Pi's clock: without network time (no RTC
  # battery, a classroom without internet) the readings get a wrong date and the app's 24 h window is empty.
  command -v timedatectl >/dev/null || skip "timedatectl is not installed"
  local synced
  synced="$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" || skip "timedatectl cannot tell (no systemd?)"
  [ -n "$synced" ] || skip "timedatectl does not report NTPSynchronized"
  if [ "$synced" = yes ]; then
    echo "clock synchronised with network time: $(date -u '+%Y-%m-%d %H:%M UTC')"
    return 0
  fi
  echo "the clock is not synchronised with network time (it says $(date -u '+%Y-%m-%d %H:%M UTC')): new readings and artifacts get this date."
  echo "Fix the time before a demo: sudo timedatectl set-ntp true (needs internet), or sudo date -s 'YYYY-MM-DD HH:MM:SS'."
  return 1
}

camera() {
  "$PY" - "$REPO" <<'EOF'
import os, sys, cv2
from dotenv import dotenv_values
# As the scanner (withbutton.py): a number or a device path (/dev/v4l/by-id/...), from the environment or .env, else 1
setting = (os.environ.get("CAMERA_INDEX") or dotenv_values(os.path.join(sys.argv[1], "archoai_app", ".env")).get("CAMERA_INDEX") or "").strip()
index = int(setting) if setting.isdigit() else (setting or 1)
sys.path.insert(0, os.path.join(sys.argv[1], "scripts", "scripts"))
try:
    from oak_camera import oak_available
except Exception:
    oak_available = lambda: False
if oak_available():  # the turntable scanner prefers the OAK-D Lite: one colour frame and one depth frame
    import time
    from oak_camera import OakCamera
    try:
        cam = OakCamera()
    except RuntimeError as exc:
        print(f"OAK-D: {exc} (busy? a scanner may be running)"); sys.exit(77)
    try:
        frame, start = None, time.monotonic()
        while time.monotonic() - start < 10 and (frame is None or time.monotonic() - start < 3):
            ok, latest = cam.read()  # 3 s: the stereo cameras settle their exposure
            frame = latest if ok else frame
        depth, stale = cam.averaged_depth(after=time.monotonic(), frames=3)  # stale: no new depth frame arrived
    finally:
        cam.release()
    ok = frame is not None and not stale and (depth > 0).mean() > 0.01
    print(f"OAK-D Lite: {frame.shape[1]}x{frame.shape[0]} colour, depth {100 * (depth > 0).mean():.0f}% valid, USB {cam.usb_speed}"
          if ok else "OAK-D Lite gave no picture or no depth")
    sys.exit(0 if ok else 1)
cap = cv2.VideoCapture(index, cv2.CAP_V4L2)
if not cap.isOpened():
    print(f"no camera at index {index}"); sys.exit(77)
for _ in range(10):
    ok, frame = cap.read()
cap.release()
print(f"camera {index}: {frame.shape[1]}x{frame.shape[0]}" if ok else "camera opened but gave no frame")
sys.exit(0 if ok else 1)
EOF
}

web_ui() {
  cd "$REPO/scripts/scripts/web-deepcrack" || return 1
  [ -d node_modules ] || npm ci --no-fund --no-audit || return 1
  CI=true npm test -- --watchAll=false || return 1
  [ -n "${QUICK:-}" ] || CI=true npm run build
}

flutter_checks() {
  [ -x "$FLUTTER" ] || skip "Flutter is not installed in ~/development/flutter"
  cd "$REPO/archoai_app" || return 1
  "$FLUTTER" --no-version-check pub get && "$FLUTTER" --no-version-check analyze && "$FLUTTER" --no-version-check test
}

app_e2e() {
  [ -n "${QUICK:-}" ] && skip "QUICK=1"
  [ -x "$FLUTTER" ] || skip "Flutter is not installed"
  command -v xvfb-run >/dev/null || skip "xvfb is not installed"
  bash "$REPO/server/tests/run_app_e2e.sh"
}

esp32() {
  [ -n "${QUICK:-}" ] && skip "QUICK=1"
  cmp -s "$REPO/monitoring.cpp" "$REPO/scripts/monitoring.cpp" || { echo "the two copies of monitoring.cpp differ"; return 1; }
  [ -f "$REPO/secrets.h" ] || skip "no secrets.h with the Wi-Fi name and password (cp secrets.example.h secrets.h)"
  if [ -x "$HOME/.local/opt/platformio-venv/bin/pio" ]; then
    bash "$REPO/server/esp32.sh" build
  elif command -v arduino-cli >/dev/null && arduino-cli core list 2>/dev/null | grep -q '^esp32:esp32'; then
    local sketch="$LOGS/monitoring" status=0
    mkdir -p "$sketch" && cp "$REPO/monitoring.cpp" "$sketch/monitoring.ino" && cp "$REPO/secrets.h" "$sketch/secrets.h"
    arduino-cli compile --fqbn esp32:esp32:esp32 "$sketch" || status=$?
    rm -f "$sketch/secrets.h"   # the logs folder stays and may be shared: no Wi-Fi password in it
    return "$status"
  else
    skip "neither PlatformIO nor the arduino-cli ESP32 core is installed"
  fi
}

box_fans() {
  [ -n "${QUICK:-}" ] && skip "QUICK=1"
  [ -f "$REPO/box_fans/box_fans.ino" ] || { echo "box_fans/box_fans.ino is missing"; return 1; }
  command -v arduino-cli >/dev/null && arduino-cli core list 2>/dev/null | grep -q '^esp32:esp32' \
    || skip "the arduino-cli ESP32 core is not installed"
  local sketch="$LOGS/box_fans" status=0 secrets="$REPO/box_fans/secrets.h"
  [ -f "$secrets" ] || secrets="$REPO/box_fans/secrets.example.h"   # a compile needs no real Wi-Fi data
  mkdir -p "$sketch" && cp "$REPO/box_fans/box_fans.ino" "$sketch/box_fans.ino" && cp "$secrets" "$sketch/secrets.h"
  arduino-cli compile --fqbn esp32:esp32:esp32 "$sketch" || status=$?
  rm -f "$sketch/secrets.h"   # the logs folder stays and may be shared: no Wi-Fi password in it
  return "$status"
}

turntable_firmware() {
  [ -x "$HOME/.local/opt/platformio-venv/bin/pio" ] || skip "PlatformIO is not installed"
  bash "$REPO/turntable/flash.sh" build
}

echo "ArchoAI system check ($(date '+%Y-%m-%d %H:%M')), logs in $LOGS"
step "server services and network exposure"       services
step "clock (network time)"                        clock
step "camera"                                      camera
step "python unit tests (scripts)"                 suite "$REPO/scripts/scripts/tests" "test*.py"
step "server API: ESP32, scanner and app contracts" suite "$REPO/server/tests" test_server_api.py
step "scanner end to end (withbutton*.py)"         suite "$REPO/server/tests" test_scan_pipeline.py
step "crack detection API (main.py)"               suite "$REPO/server/tests" test_crack_api.py
step "backup and restore"                          suite "$REPO/server/tests" test_backup.py
step "replicator cloud <-> Pi (fake servers)"       suite "$REPO/server/tests" "test_replicate*.py"
step "migrations on a throwaway PostgreSQL"         suite "$REPO/supabase/tests" test_migrations.py
step "database policies (supabase/tests/smoke.sh)" bash "$REPO/supabase/tests/smoke.sh"
step "migrations describe the database (drift)"   python3 "$REPO/supabase/tests/migration_drift.py"
step "web UI (web-deepcrack)"                      web_ui
step "mobile app: analyze + unit tests"            flutter_checks
step "mobile app end to end on the Pi server"      app_e2e
step "ESP32 firmware compiles (monitoring.cpp)"    esp32
step "Box fans firmware compiles (box_fans.ino)"   box_fans
step "turntable firmware compiles (Arduino Uno)" turntable_firmware

echo
printf '%s\n' "${results[@]}" | sort | uniq -c -w4 | awk '{print $2": "$1}' | paste -sd' '
for entry in "${failed[@]}"; do
  echo; echo "---- ${entry%%|*} (last lines of ${entry#*|})"; tail -25 "${entry#*|}"
done
[ ${#failed[@]} -eq 0 ]
