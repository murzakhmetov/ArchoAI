#!/usr/bin/env bash
# ArchoAI dashboard window on the Pi: starts the local dashboard server (if none is running), then opens it in
# a Chromium app window, and stops the server it started when the window closes.
#   bash server/dashboard/run.sh [--fullscreen]
# Environment: ARCHOAI_DASHBOARD_PORT (default 8780), ARCHOAI_DASHBOARD_CHROMIUM (the browser to use).
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${ARCHOAI_DASHBOARD_PORT:-8780}"
URL="http://127.0.0.1:$PORT"
KIOSK=""
for arg in "$@"; do
  case "$arg" in
    --fullscreen) KIOSK="--kiosk" ;;
    -h|--help) sed -n '2,5p' "$0"; exit 0 ;;
    *) echo "dashboard: unknown option $arg (use --fullscreen)" >&2; exit 2 ;;
  esac
done

if ! command -v python3 >/dev/null 2>&1; then
  echo "dashboard: python3 is missing. Install it: sudo apt install python3" >&2
  exit 1
fi
BROWSER="${ARCHOAI_DASHBOARD_CHROMIUM:-}"
if [ -z "$BROWSER" ]; then
  for candidate in chromium chromium-browser; do
    if command -v "$candidate" >/dev/null 2>&1; then BROWSER="$candidate"; break; fi
  done
fi
if [ -z "$BROWSER" ] || ! command -v "$BROWSER" >/dev/null 2>&1; then
  echo "dashboard: Chromium is missing. Install it: sudo apt install chromium (or chromium-browser)" >&2
  exit 1
fi

healthy() { python3 - "$URL/health" <<'PY' 2>/dev/null
import sys, urllib.request
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
sys.exit(0 if opener.open(sys.argv[1], timeout=2).read() == b"ok" else 1)
PY
}

SERVER_PID=""
stop_server() { [ -n "$SERVER_PID" ] && kill "$SERVER_PID" 2>/dev/null; wait "$SERVER_PID" 2>/dev/null; }
trap stop_server EXIT
trap 'exit 130' INT TERM

if healthy; then
  echo "dashboard: the server already runs on $URL"
else
  nice -n 10 python3 "$HERE/dashboard.py" --port "$PORT" &
  SERVER_PID=$!
  # The Supabase stack can be slow at boot: the page opens at once, its data follows. Wait only for the server itself.
  for _ in $(seq 1 60); do
    healthy && break
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
      echo "dashboard: the server did not start (see the message above)" >&2
      SERVER_PID=""
      exit 1
    fi
    sleep 1
  done
  if ! healthy; then echo "dashboard: the server does not answer on $URL after 60 s" >&2; exit 1; fi
fi

# Its own profile folder: the window is its own process and does not reuse a browsing session.
"$BROWSER" --app="$URL/" --user-data-dir="$HOME/.cache/archoai-dashboard" --window-size=1280,800 \
  --no-first-run --noerrdialogs --disable-infobars --password-store=basic $KIOSK
