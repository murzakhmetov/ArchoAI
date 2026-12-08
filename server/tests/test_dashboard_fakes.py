"""A fake Supabase gateway (PostgREST rows and public storage) for the dashboard tests: stdlib http.server on
127.0.0.1, random port. It enforces what the real one enforces and the dashboard relies on: `select=` projection,
order and limit, a refused anon read of artifacts (the publishable key sees no rows), a missing table (404
PGRST205) or column (400 42703), and Range requests on storage objects. It has no tests of its own.
"""
import hashlib
import http.server
import json
import pathlib
import threading
import urllib.parse

SECRET = "sb_secret_TESTKEY_do_not_leak_0123456789"
PUBLISHABLE = "sb_publishable_TESTKEY_0123456789"


class FakeSupabase:
    def __init__(self):
        self.artifacts, self.sensors, self.box, self.locations = [], [], [], []
        self.missing_tables, self.missing_columns = set(), {}  # table -> {column}
        self.objects = {}        # "bucket/path" -> bytes or pathlib.Path
        self.requests = []       # (method, path, headers dict) of every request
        self.lock = threading.Lock()
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_HEAD(self):
                self.do_GET()

            def do_GET(self):
                with fake.lock:
                    fake.requests.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()}))
                url = urllib.parse.urlsplit(self.path)
                if url.path.startswith("/rest/v1/"):
                    return self.rest(url.path[len("/rest/v1/"):], urllib.parse.parse_qs(url.query))
                if url.path.startswith("/storage/v1/object/public/"):
                    return self.storage(urllib.parse.unquote(url.path[len("/storage/v1/object/public/"):]))
                self.reply(404, b"{}", "application/json")

            def reply(self, status, body, ctype, extra=None):
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for name, value in (extra or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def rest(self, table, query):
                key = self.headers.get("apikey", "")
                if key not in (SECRET, PUBLISHABLE):
                    return self.reply(401, json.dumps({"message": "Invalid API key"}).encode(), "application/json")
                if table in fake.missing_tables or table not in ("artifacts", "sensor_data", "box_data", "artifact_locations"):
                    body = {"code": "PGRST205", "message": f"Could not find the table 'public.{table}' in the schema cache"}
                    return self.reply(404, json.dumps(body).encode(), "application/json")
                rows = {"artifacts": fake.artifacts, "sensor_data": fake.sensors, "box_data": fake.box,
                        "artifact_locations": fake.locations}[table]
                if table in ("artifacts", "artifact_locations") and key != SECRET:
                    rows = []  # no SELECT policy for anon: an empty list, not an error
                columns = query.get("select", ["*"])[0].split(",")
                for column in columns:
                    if column in fake.missing_columns.get(table, ()):
                        body = {"code": "42703", "message": f"column {table}.{column} does not exist"}
                        return self.reply(400, json.dumps(body).encode(), "application/json")
                order = query.get("order", [""])[0]
                if order.endswith(".desc"):
                    rows = sorted(rows, key=lambda r: str(r.get(order[:-5], "")), reverse=True)
                limit = int(query.get("limit", ["1000"])[0])
                out = [{c: r.get(c) for c in columns if c != "*"} if columns != ["*"] else dict(r) for r in rows[:limit]]
                self.reply(200, json.dumps(out).encode(), "application/json")

            def storage(self, rest):
                data = fake.objects.get(rest)
                if data is None:
                    return self.reply(404, b'{"error":"not_found"}', "application/json")
                if isinstance(data, pathlib.Path):
                    data = data.read_bytes()
                etag = '"' + hashlib.md5(data).hexdigest() + '"'
                ctype = "model/gltf-binary" if rest.endswith(".glb") else "image/jpeg"
                headers = {"ETag": etag, "Accept-Ranges": "bytes", "Last-Modified": "Mon, 07 Dec 2026 10:00:00 GMT"}
                if self.headers.get("If-None-Match") == etag:
                    return self.reply(304, b"", ctype, headers)
                span = self.headers.get("Range", "")
                if span.startswith("bytes="):
                    first, _, last = span[6:].partition("-")
                    start = int(first) if first else max(0, len(data) - int(last))
                    end = int(last) if first and last else len(data) - 1
                    if start >= len(data):
                        return self.reply(416, b'{"error":"range_not_satisfiable"}', "application/json", {**headers, "Content-Range": f"bytes */{len(data)}"})
                    end = min(end, len(data) - 1)
                    headers["Content-Range"] = f"bytes {start}-{end}/{len(data)}"
                    return self.reply(206, data[start:end + 1], ctype, headers)
                self.reply(200, data, ctype, headers)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def start(self):
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
