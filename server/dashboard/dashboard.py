#!/usr/bin/env python3
"""ArchoAI dashboard window on the Pi: a small local web server and the page it serves (see server/README.md).

It shows what the mobile app shows (artifact cards, sensor readings) in a browser window on the Pi.
Standard library only (runs with the Pi's system python3). It listens on 127.0.0.1 only. It reads the
Supabase stack on the Pi (loopback, http://127.0.0.1:54331) with the keys of supabase/.env; the secret key
(needed for artifacts: anon cannot read them) stays inside this process and never reaches the browser.

    python3 server/dashboard/dashboard.py [--port 8780]

Routes (GET and HEAD only): / and /static/<file> (the page), /health, /api/state (the data as JSON),
/media/<bucket>/<path> (photos and 3D models, streamed from the public storage of the stack).
"""
import argparse
import datetime as dt
import hashlib
import http.client
import json
import os
import pathlib
import re
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
STATIC = HERE / "static"
DEFAULT_ENV_FILE = HERE.parents[1] / "supabase" / ".env"
DEFAULT_SUPABASE_URL = "http://127.0.0.1:54331"
DEFAULT_PORT = 8780
LOOPBACK = ("127.0.0.1", "localhost", "::1")

CACHE_SECONDS = 2.0        # upstream answers are reused for this long
UPSTREAM_TIMEOUT = 6       # seconds for one REST call
MEDIA_TIMEOUT = 30         # seconds without data while a file streams
CHUNK = 64 * 1024
ARTIFACT_LIMIT = 60
READINGS = 20
SPIKE_FRESH = 120          # SPIKE is online below this age (seconds), like the app
SPIKE_FUTURE = 300         # and up to this far in the future (the ESP32 clock may run ahead)
BOX_FRESH = 60
MAKING_MINUTES = 20        # a "processing" row older than this is not shown as "being made"
NEW_MINUTES = 10

ARTIFACT_COLUMNS = ("id", "name", "type", "material", "era", "purpose", "condition", "crack_percentage",
                    "image_path", "photo_urls", "model_url", "tripo_task_id", "status", "length_mm",
                    "width_mm", "height_mm", "created_at", "updated_at")
# A project without the newer migrations lacks these columns: they are asked for again without them.
OPTIONAL_COLUMNS = ("photo_urls", "length_mm", "width_mm", "height_mm", "tripo_task_id", "status", "updated_at")
SPIKE_COLUMNS = ("id", "temperature", "humidity", "air_quality", "air_ppm", "soil_moisture", "soil_temperature",
                 "created_at")
BOX_COLUMNS = ("id", "temperature", "humidity", "created_at")
LOCATION_COLUMNS = ("artifact_id", "latitude", "longitude", "accuracy", "updated_at")

BUCKET_OK = re.compile(r"^(artifact-images|3d1|models-[0-9]{2})$")
PART_OK = re.compile(r"^[A-Za-z0-9._ ()@+~=,-]{1,200}$")
STORAGE_LINK = re.compile(r"/storage/v1/object/public/([^/?#]+)/([^?#]+)")

STATIC_FILES = {
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
    "logo.png": "image/png",
    "vendor/model-viewer.min.js": "text/javascript; charset=utf-8",
    "vendor/THIRD_PARTY_NOTICES.md": "text/plain; charset=utf-8",
}
CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
       "style-src 'self' 'unsafe-inline'; script-src 'self' 'wasm-unsafe-eval'; "
       "connect-src 'self' data: blob:; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; "
       "frame-ancestors 'none'; form-action 'none'")
PASS_HEADERS = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "ETag", "Last-Modified")
KEY_MISSING = ("The secret key is missing: run the dashboard as the user that set up the server "
               "(it reads supabase/.env, ARCHOAI_SECRET_KEY).")


class UpstreamError(Exception):
    """A short, key-free description of why a part of the data is missing."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code = code
        self.text = text


def read_env_file(path):
    """The two keys the dashboard needs from an env file. Missing or unreadable file: no keys."""
    found = {}
    try:
        lines = pathlib.Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return found
    for line in lines:
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].strip()
        name, sep, value = line.partition("=")
        name = name.strip()
        if sep and name in ("ARCHOAI_SECRET_KEY", "ARCHOAI_PUBLISHABLE_KEY"):
            found[name] = value.strip().strip("'\"")
    return found


def check_supabase_url(url):
    """(host, port, scheme) of the Supabase address. Only loopback: the secret key is sent there."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname
    if parts.scheme not in ("http", "https") or host not in LOOPBACK or parts.path.strip("/") or parts.query:
        raise ValueError(f"the Supabase address must be a loopback address like {DEFAULT_SUPABASE_URL} "
                         "(the secret key is sent there), got " + url.split("@")[-1][:80])
    return host, parts.port or (443 if parts.scheme == "https" else 80), parts.scheme


class Config:
    def __init__(self, env=None):
        env = os.environ if env is None else env
        self.supabase_url = (env.get("ARCHOAI_DASHBOARD_SUPABASE_URL") or DEFAULT_SUPABASE_URL).rstrip("/")
        self.host, self.port_up, self.scheme = check_supabase_url(self.supabase_url)
        keys = read_env_file(env.get("ARCHOAI_DASHBOARD_ENV_FILE") or DEFAULT_ENV_FILE)
        self.secret = keys.get("ARCHOAI_SECRET_KEY", "")
        self.publishable = keys.get("ARCHOAI_PUBLISHABLE_KEY", "")
        lang = (env.get("ARCHOAI_LANG") or "").strip().lower()[:2]
        self.lang = lang if lang in ("ru", "en") else "ru"

    def connect(self, timeout):
        cls = http.client.HTTPSConnection if self.scheme == "https" else http.client.HTTPConnection
        return cls(self.host, self.port_up, timeout=timeout)

    def scrub(self, text):
        for key in (self.secret, self.publishable):
            if key:
                text = text.replace(key, "***")
        return text


# ---------- data ----------

def parse_ts(value):
    text = str(value).strip().replace("Z", "+00:00")
    # PostgREST drops trailing zeros of the fraction (".5", ".12345"); Python before 3.11 reads only
    # 3 or 6 digits there, so the fraction is made 6 digits long.
    text = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], text, count=1)
    try:
        stamp = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=dt.timezone.utc)


def media_path(link):
    """/media/<bucket>/<path> for a stored storage link, or None. Only the path matters: the host in
    the stored link is the LAN address of scan time, which changes between networks."""
    match = STORAGE_LINK.search(link) if isinstance(link, str) else None
    if not match:
        return None
    bucket, path = match.group(1), urllib.parse.unquote(match.group(2))
    if not valid_media(bucket, path):
        return None
    return "/media/" + bucket + "/" + urllib.parse.quote(path)


def valid_media(bucket, path):
    if not BUCKET_OK.match(bucket) or not path:
        return False
    parts = path.split("/")
    return all(PART_OK.match(part) and part not in (".", "..") for part in parts)


def upstream_json(cfg, table, params, key):
    """GET /rest/v1/<table>: the parsed rows, or UpstreamError."""
    if not key:
        raise UpstreamError("no_key", "no key")
    path = f"/rest/v1/{table}?" + urllib.parse.urlencode(params, safe=",.()")
    try:
        conn = cfg.connect(UPSTREAM_TIMEOUT)
        try:
            conn.request("GET", path, headers={"apikey": key, "Authorization": f"Bearer {key}",
                                               "Accept": "application/json"})
            response = conn.getresponse()
            body = response.read(8 * 1024 * 1024)
        finally:
            conn.close()
    except (OSError, http.client.HTTPException):
        raise UpstreamError("unreachable", "the data server does not answer") from None
    if response.status == 200:
        try:
            rows = json.loads(body)
        except ValueError:
            raise UpstreamError("other", "the data server sent unreadable data") from None
        return rows if isinstance(rows, list) else []
    detail = {}
    try:
        detail = json.loads(body)
    except ValueError:
        pass
    code = str(detail.get("code", "")) if isinstance(detail, dict) else ""
    message = cfg.scrub(str(detail.get("message", ""))) if isinstance(detail, dict) else ""
    if response.status == 404 or code in ("PGRST205", "42P01"):
        raise UpstreamError("missing", f"table {table} is missing on the server")
    if response.status in (401, 403):
        raise UpstreamError("auth", f"the data server refused the key (HTTP {response.status})")
    err = UpstreamError("http", f"HTTP {response.status} {code} {message[:100]}".strip())
    err.body = cfg.scrub(body.decode("utf-8", "replace"))
    raise err


def fetch_columns(cfg, table, columns, optional, params, key):
    """Rows with the wanted columns; a column the server lacks is dropped and the call repeated."""
    columns = list(columns)
    while True:
        try:
            return upstream_json(cfg, table, {"select": ",".join(columns), **params}, key)
        except UpstreamError as err:
            body = getattr(err, "body", "")
            lacking = next((c for c in columns if c in optional and c in body), None)
            if err.code != "http" or lacking is None:
                raise
            columns.remove(lacking)


def part(builder):
    """Run one part of the state: ok=false with a short text when it fails, the rest still works."""
    try:
        return {"ok": True, **builder()}
    except UpstreamError as err:
        return {"ok": False, "code": err.code, "error": KEY_MISSING if err.code == "no_key" else err.text}


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def build_artifacts(cfg, now):
    rows = fetch_columns(cfg, "artifacts", ARTIFACT_COLUMNS, OPTIONAL_COLUMNS,
                         {"order": "created_at.desc", "limit": ARTIFACT_LIMIT}, cfg.secret)
    try:
        places = fetch_columns(cfg, "artifact_locations", LOCATION_COLUMNS, ("updated_at",), {"limit": 1000},
                               cfg.secret)
    except UpstreamError:
        places = []  # a server without the table only loses the location line
    location = {}
    for place in sorted((p for p in places if isinstance(p, dict)), key=lambda p: str(p.get("updated_at") or "")):
        lat, lon = number(place.get("latitude")), number(place.get("longitude"))
        if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180:
            location[place.get("artifact_id")] = {"lat": lat, "lon": lon, "accuracy": number(place.get("accuracy"))}
    items = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("id") or not row.get("name"):
            continue
        made = parse_ts(row.get("created_at"))
        age = (now - made).total_seconds() if made else None
        model = media_path(row.get("model_url") or "")
        status = row.get("status")
        if model:
            state = "ready"
        elif status == "processing" and age is not None and age < MAKING_MINUTES * 60:
            state = "making"
        else:
            state = "none"
        photos = row.get("photo_urls")
        item = {key: row.get(key) for key in ARTIFACT_COLUMNS
                if key not in ("image_path", "photo_urls", "model_url", "tripo_task_id")}
        item.update({
            "image_path": media_path(row.get("image_path") or ""),
            "photo_urls": [m for m in (media_path(p) for p in photos) if m] if isinstance(photos, list) else [],
            "model_url": model,
            "model_state": state,
            "is_new": age is not None and age < NEW_MINUTES * 60,
            "location": location.get(row["id"]),
        })
        items.append(item)
    return {"items": items}


def build_readings(cfg, now, table, columns, fresh, future):
    rows = fetch_columns(cfg, table, columns, (), {"order": "created_at.desc", "limit": READINGS},
                         cfg.publishable or cfg.secret)
    rows = [r for r in rows if isinstance(r, dict) and parse_ts(r.get("created_at"))]
    rows.sort(key=lambda r: (parse_ts(r["created_at"]), r.get("id") or 0))
    age = (now - parse_ts(rows[-1]["created_at"])).total_seconds() if rows else None
    online = age is not None and -future <= age < fresh
    return {"rows": rows, "online": online}


def build_state(cfg):
    now = dt.datetime.now(dt.timezone.utc)
    with ThreadPoolExecutor(max_workers=3) as pool:
        artifacts = pool.submit(part, lambda: build_artifacts(cfg, now))
        spike = pool.submit(part, lambda: build_readings(cfg, now, "sensor_data", SPIKE_COLUMNS, SPIKE_FRESH,
                                                          SPIKE_FUTURE))
        box = pool.submit(part, lambda: build_readings(cfg, now, "box_data", BOX_COLUMNS, BOX_FRESH, SPIKE_FUTURE))
        data = {"lang_default": cfg.lang, "artifacts": artifacts.result(), "spike": spike.result(),
                "box": box.result()}
    # The ETag ignores "now", so an unchanged answer is a 304.
    etag = '"' + hashlib.sha1(json.dumps(data, sort_keys=True).encode()).hexdigest()[:20] + '"'
    body = json.dumps({"now": now.isoformat(), **data}, separators=(",", ":")).encode()
    return body, etag


class StateCache:
    def __init__(self, cfg):
        self.cfg, self.lock, self.stamp, self.value = cfg, threading.Lock(), 0.0, None

    def get(self):
        with self.lock:
            if self.value is None or time.monotonic() - self.stamp > CACHE_SECONDS:
                self.value = build_state(self.cfg)
                self.stamp = time.monotonic()
            return self.value


# ---------- http ----------

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ArchoAIDashboard"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass  # no access log: nothing of a request is written anywhere

    def log_error(self, fmt, *args):
        sys.stderr.write("dashboard: " + (fmt % args if args else fmt) + "\n")

    # --- helpers
    def send(self, status, body=b"", ctype="text/plain; charset=utf-8", extra=None, head=False):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.security_headers()
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if not head and body:
            self.wfile.write(body)

    def security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)

    def host_ok(self):
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def handle_any(self, head):
        if not self.host_ok():  # DNS rebinding: a page of another name must not reach this server
            return self.send(403, b"bad host\n", head=head)
        if self.command not in ("GET", "HEAD"):
            return self.send(405, b"method not allowed\n", extra={"Allow": "GET, HEAD"})
        path = urllib.parse.urlsplit(self.path).path
        if path in ("/", "/index.html"):
            return self.static("index.html", head)
        if path == "/health":
            return self.send(200, b"ok", head=head)
        if path == "/api/state":
            return self.state(head)
        if path.startswith("/static/"):
            return self.static(path[len("/static/"):], head)
        if path.startswith("/media/"):
            return self.media(path[len("/media/"):], head)
        self.send(404, b"not found\n", head=head)

    def do_GET(self):
        self.handle_any(False)

    def do_HEAD(self):
        self.handle_any(True)

    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = lambda self: self.handle_any(False)

    def etag_matches(self, etag):
        offered = self.headers.get("If-None-Match", "")
        return any(tag.strip().removeprefix("W/") == etag for tag in offered.split(",")) or offered.strip() == "*"

    # --- routes
    def static(self, name, head):
        ctype = STATIC_FILES.get(urllib.parse.unquote(name))
        file = STATIC / name if ctype else None
        try:
            data = file.read_bytes() if file else None
        except OSError:
            data = None
        if data is None:
            return self.send(404, b"not found\n", head=head)
        etag = '"' + hashlib.sha1(data).hexdigest()[:20] + '"'
        extra = {"ETag": etag, "Cache-Control": "no-cache"}
        if self.etag_matches(etag):
            return self.send(304, extra=extra)
        self.send(200, data, ctype, extra, head)

    def state(self, head):
        body, etag = self.server.cache.get()
        extra = {"ETag": etag, "Cache-Control": "no-cache"}
        if self.etag_matches(etag):
            return self.send(304, extra=extra)
        self.send(200, body, "application/json", extra, head)

    def media(self, rest, head):
        bucket, _, path = urllib.parse.unquote(rest).partition("/")
        if not valid_media(bucket, path):
            return self.send(404, b"not found\n", head=head)
        cfg = self.server.cfg
        url = "/storage/v1/object/public/" + bucket + "/" + urllib.parse.quote(path)
        sent = {name: self.headers[name] for name in ("Range", "If-None-Match", "If-Modified-Since", "If-Range")
                if self.headers.get(name)}
        try:
            conn = cfg.connect(MEDIA_TIMEOUT)
            conn.request("HEAD" if head else "GET", url, headers=sent)
            response = conn.getresponse()
        except (OSError, http.client.HTTPException):
            return self.send(502, b"the data server does not answer\n", head=head)
        try:
            if response.status not in (200, 206, 304, 416):
                response.read(1024)
                return self.send(404 if response.status in (400, 404) else 502, b"no such file\n", head=head)
            status = response.status
            streamed = status in (200, 206) and not head
            self.send_response(status)
            for name in PASS_HEADERS:
                if name == "Content-Length" and status not in (200, 206):
                    continue  # no body is passed on: the upstream length would desync the connection
                if response.getheader(name):
                    self.send_header(name, response.getheader(name))
            if status == 416:
                response.read(CHUNK)  # the error body is dropped, the answer says Content-Length: 0
                self.send_header("Content-Length", "0")
            if not response.getheader("Content-Type"):
                self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-cache")
            self.security_headers()
            if streamed and response.getheader("Content-Length") is None:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            while streamed:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError, http.client.HTTPException):
            self.close_connection = True  # the window closed, or the file ended early
        finally:
            conn.close()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, cfg, port):
        super().__init__(("127.0.0.1", port), Handler)
        self.cfg = cfg
        self.cache = StateCache(cfg)


def main(argv=None):
    parser = argparse.ArgumentParser(description="ArchoAI dashboard window (local web server on 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    try:
        cfg = Config()
    except ValueError as err:
        sys.exit(f"dashboard: {err}")
    try:
        server = Server(cfg, args.port)
    except OSError as err:
        sys.exit(f"dashboard: cannot listen on 127.0.0.1:{args.port}: {err}")
    if not cfg.secret:
        print("dashboard: no secret key found (supabase/.env, ARCHOAI_SECRET_KEY): the artifacts stay empty, "
              "the sensors still work. Run it as the user that set up the server.", file=sys.stderr)
    print(f"dashboard: http://127.0.0.1:{args.port}/ (data from {cfg.supabase_url})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
