#!/usr/bin/env bash
# The Pi got a new network address (other Wi-Fi, new DHCP lease): point everything at the new one.
#
#   bash server/change_address.sh            # uses the Pi's current address
#   bash server/change_address.sh 10.0.0.5   # or a given address (without http:// and port)
#
# Rewrites the photo / model links stored in the database, then every address of this Pi
# (http://<address>:54321; a cloud address is never changed) in:
#   archoai_app/.env       SUPABASE_URL or SUPABASE_FALLBACK_URL (the app and the scanner scripts);
#   server/replica.env     REPLICA_LOCAL_PUBLIC_URL (the links the replicator writes), when it is set;
#   monitoring.cpp         the server address, both copies (ESP32 sensors);
#   box_fans/box_fans.ino  the server address, when it was the old address of this Pi (ESP32 of the Box).
# Everything is checked first: when a check fails, the reason is printed and nothing is changed.
# Afterwards rebuild the app (copy the new archoai_app/.env to the build computer) and flash the ESP32
# boards (server/esp32.sh upload).
set -euo pipefail
trap 'echo "change_address.sh stopped at line $LINENO (see the error above); run it again once that is fixed." >&2' ERR

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fail() { echo "change_address.sh: $1. Nothing was changed." >&2; exit 1; }

NEW_IP="${1:-}"
if [ -z "$NEW_IP" ]; then  # as server/setup.sh: the source address of the default route, else the first address
  NEW_IP="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "src") print $(i + 1)}' || true)"
  NEW_IP="${NEW_IP:-$(hostname -I 2>/dev/null | awk '{print $1}' || true)}"
fi
[ -n "$NEW_IP" ] || fail "cannot find the Pi's network address; pass it as an argument (bash server/change_address.sh 10.0.0.5)"
[[ "$NEW_IP" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] \
  || fail "'$NEW_IP' is not an address: give it without http:// and port, e.g. 10.0.0.5"
NEW_URL="http://$NEW_IP:54321"

files() {  # check | write: the addresses of this Pi in the files (see the top of this script)
  python3 -I - "$REPO" "$NEW_URL" "$1" <<'EOF'
import pathlib, re, sys

repo, url, mode = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
PI = r"http://[^/\s\"']+:54321"  # an address of this Pi; the cloud's are https://<ref>.supabase.co


def read(path):
    return path.read_text(encoding="utf-8") if path.is_file() else None


env = repo / "archoai_app" / ".env"
text = read(env)
if text is None:
    sys.exit("change_address.sh: archoai_app/.env is missing (bash server/setup.sh writes it). Nothing was changed.")
old, names = set(), []


def pi_setting(match):
    old.add(match.group(2).rstrip("/"))
    names.append(match.group(1))
    return f"{match.group(1)}={url}"


plan = [(env, re.sub(rf"(?m)^(SUPABASE_URL|SUPABASE_FALLBACK_URL)=[ \t]*({PI}/?)[ \t]*$", pi_setting, text), names)]
if not names:
    sys.exit("change_address.sh: archoai_app/.env has no address of this Pi (SUPABASE_URL or SUPABASE_FALLBACK_URL="
             "http://<address>:54321; bash server/setup.sh writes it). Nothing was changed.")
replica = repo / "server" / "replica.env"
if (text := read(replica)) is not None:
    plan.append((replica, re.sub(rf"(?m)^REPLICA_LOCAL_PUBLIC_URL=[ \t]*{PI}/?[ \t]*$",
                                 lambda _: f"REPLICA_LOCAL_PUBLIC_URL={url}", text), ["REPLICA_LOCAL_PUBLIC_URL"]))
for firmware in (repo / "monitoring.cpp", repo / "scripts" / "monitoring.cpp"):
    if (text := read(firmware)) is not None:
        plan.append((firmware, re.sub(rf'(#define SUPABASE_URL\s+"){PI}(/rest/v1/sensor_data")',
                                      lambda m: m.group(1) + url + m.group(2), text), ["SUPABASE_URL"]))
box = repo / "box_fans" / "box_fans.ino"
if (text := read(box)) is not None:  # only the old address: a placeholder or the cloud stays
    plan.append((box, re.sub(r'(#define SUPABASE_URL\s+")([^"]*)(")',
                             lambda m: m.group(1) + url + m.group(3) if m.group(2).rstrip("/") in old else m.group(0),
                             text), ["SUPABASE_URL"]))

if mode == "check":
    print(f"old address: {', '.join(sorted(old))}")
    sys.exit(0)
for path, new, what in plan:
    name = path.relative_to(repo)
    if new != read(path):
        path.write_text(new, encoding="utf-8")  # in place: owner and permissions stay (replica.env holds a secret)
        print(f"{name}: {', '.join(what)} -> {url}")
    else:
        print(f"{name}: unchanged ({'already this address' if url in new else 'no address of this Pi in it'})")
EOF
}

files check || exit 1
echo "new address: $NEW_URL"
docker exec supabase_db_ArchoAI psql -U supabase_admin -d postgres -Atc "select 1" >/dev/null \
  || fail "cannot reach the database: is the server running (systemctl status archoai-supabase), may $(id -un) use docker"

# Links of every artifact that point at another address of this server (".../storage/v1/object/public/...").
docker exec -i supabase_db_ArchoAI psql -U supabase_admin -d postgres -v ON_ERROR_STOP=1 -q -At <<SQL
begin;
set local session_replication_role = replica;  -- keeps updated_at
with changed as (
  update public.artifacts a set
    image_path = regexp_replace(image_path, '^http://[^/]+:54321/storage/', '$NEW_URL/storage/'),
    model_url = regexp_replace(model_url, '^http://[^/]+:54321/storage/', '$NEW_URL/storage/'),
    photo_urls = array(select regexp_replace(u, '^http://[^/]+:54321/storage/', '$NEW_URL/storage/')
                       from unnest(a.photo_urls) with ordinality t(u, n) order by n)
  where image_path ~ '^http://[^/]+:54321/storage/' or model_url ~ '^http://[^/]+:54321/storage/'
     or exists (select 1 from unnest(a.photo_urls) u where u ~ '^http://[^/]+:54321/storage/')
  returning 1)
select 'database links rewritten for ' || count(*) || ' artifacts' from changed;
commit;
SQL
files write
echo "Next: copy archoai_app/.env to the app build computer and rebuild; flash the ESP32 boards whose file changed"
echo "(bash server/esp32.sh upload for monitoring.cpp; box_fans/box_fans.ino as before). The replicator reads"
echo "server/replica.env at its next run."
