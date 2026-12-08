"""Tests of server/dashboard/dashboard.py (the dashboard window's local web server) against a fake Supabase
(test_dashboard_fakes.py): routes, the data it builds, the secret key staying inside the process, and the
streaming of photos and 3D models. No network beyond 127.0.0.1.

    python3 -m pytest server/tests/test_dashboard.py -q
    python3 -m unittest server.tests.test_dashboard
"""
import contextlib
import datetime as dt
import http.client
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "dashboard"))

import dashboard  # noqa: E402
from test_dashboard_fakes import PUBLISHABLE, SECRET, FakeSupabase  # noqa: E402

LAN = "http://192.168.1.61:54321/storage/v1/object/public/"


def stamp(seconds_ago):
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=seconds_ago)).isoformat()


def artifact(n, **extra):
    row = {"id": f"00000000-0000-0000-0000-{n:012d}", "name": f"Vase {n}", "type": "Vase", "material": "Clay",
           "era": "Bronze Age", "purpose": "Storage", "condition": "Good", "crack_percentage": 1.25,
           "image_path": LAN + f"artifact-images/photo_{n}.jpg", "photo_urls": [], "model_url": None,
           "tripo_task_id": None, "status": "pending", "length_mm": None, "width_mm": None, "height_mm": None,
           "created_at": stamp(3600 + n), "updated_at": stamp(3600 + n)}
    row.update(extra)
    return row


def env_file(folder, secret=SECRET, publishable=PUBLISHABLE):
    path = pathlib.Path(folder) / "env"
    lines = ["ARCHOAI_JWT_SECRET=not-used"]
    if publishable:
        lines.append(f"ARCHOAI_PUBLISHABLE_KEY={publishable}")
    if secret:
        lines.append(f"ARCHOAI_SECRET_KEY={secret}")
    path.write_text("\n".join(lines) + "\n")
    return path


class DashboardCase(unittest.TestCase):
    secret = SECRET
    publishable = PUBLISHABLE

    def setUp(self):
        self.fake = FakeSupabase().start()
        self.addCleanup(self.fake.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patch = mock.patch.object(dashboard, "CACHE_SECONDS", 0)
        patch.start()
        self.addCleanup(patch.stop)
        self.start_server()

    def start_server(self, **env):
        values = {"ARCHOAI_DASHBOARD_SUPABASE_URL": self.fake.url,
                  "ARCHOAI_DASHBOARD_ENV_FILE": str(env_file(self.tmp.name, self.secret, self.publishable))}
        values.update(env)
        self.cfg = dashboard.Config(values)
        self.stderr = io.StringIO()
        with contextlib.redirect_stderr(self.stderr):
            self.server = dashboard.Server(self.cfg, 0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close()))

    def get(self, path, method="GET", headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.putrequest(method, path, skip_host=True)
            conn.putheader("Host", f"127.0.0.1:{self.port}" if host is None else host)
            for name, value in (headers or {}).items():
                conn.putheader(name, value)
            conn.endheaders()
            response = conn.getresponse()
            return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()
        finally:
            conn.close()

    def state(self):
        status, headers, body = self.get("/api/state")
        self.assertEqual(status, 200, body)
        return json.loads(body)


class TestRoutes(DashboardCase):
    def test_pages(self):
        for path, ctype in (("/", "text/html"), ("/static/index.html", "text/html"), ("/static/app.js", "text/javascript"),
                            ("/static/style.css", "text/css"), ("/static/logo.png", "image/png"),
                            ("/static/vendor/model-viewer.min.js", "text/javascript"),
                            ("/static/vendor/THIRD_PARTY_NOTICES.md", "text/plain")):
            status, headers, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertTrue(headers["content-type"].startswith(ctype), path)
            self.assertTrue(body)
        self.assertEqual(self.get("/health")[::2], (200, b"ok"))
        status, _, body = self.get("/", method="HEAD")
        self.assertEqual((status, body), (200, b""))

    def test_model_viewer_is_the_apps_file(self):
        shipped = (pathlib.Path.home() / ".pub-cache/hosted/pub.dev/model_viewer_plus-1.10.0/assets/model-viewer.min.js")
        body = self.get("/static/vendor/model-viewer.min.js")[2]
        import hashlib
        self.assertEqual(hashlib.sha256(body).hexdigest(), "8367184a607fbe07a78b650c0d359e5ebbd96f7e2b22f95f761f559b63430386")
        if shipped.exists():
            self.assertEqual(body, shipped.read_bytes())

    def test_only_whitelisted_files(self):
        for path in ("/static/", "/static/dashboard.py", "/static/../dashboard.py", "/static/%2e%2e/dashboard.py",
                     "/static/vendor/", "/static/nope.js", "/nope", "/api/", "/api/artifacts", "/media", "/media/"):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_only_get_and_head(self):
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            for path in ("/", "/api/state", "/media/artifact-images/a.jpg", "/health", "/nope"):
                status, headers, _ = self.get(path, method=method)
                self.assertEqual(status, 405, (method, path))
                self.assertEqual(headers["allow"], "GET, HEAD")

    def test_static_etag(self):
        _, headers, _ = self.get("/static/app.js")
        status, _, body = self.get("/static/app.js", headers={"If-None-Match": headers["etag"]})
        self.assertEqual((status, body), (304, b""))


class TestHostAndHeaders(DashboardCase):
    def test_host_check(self):
        for host in ("evil.example", "evil.example:%d" % self.port, "127.0.0.1", "127.0.0.1:1", "localhost", "[::1]:%d" % self.port,
                     "127.0.0.1.evil.example:%d" % self.port, ""):
            for path in ("/", "/api/state", "/health", "/media/artifact-images/a.jpg"):
                self.assertEqual(self.get(path, host=host)[0], 403, (host, path))
        self.assertEqual(self.get("/health", host=f"localhost:{self.port}")[0], 200)
        self.assertEqual(self.get("/health", host=f"127.0.0.1:{self.port}")[0], 200)

    def test_no_cors_headers(self):
        for path in ("/", "/api/state", "/health", "/static/app.js", "/nope"):
            _, headers, _ = self.get(path, headers={"Origin": "http://evil.example"})
            self.assertFalse([h for h in headers if h.startswith("access-control")], path)
        self.assertIn("default-src 'self'", self.get("/")[1]["content-security-policy"])


class TestSecretKey(DashboardCase):
    def test_key_never_leaves(self):
        self.fake.artifacts.append(artifact(1, name=f"has {SECRET} inside?"[:5]))
        self.fake.sensors.append({"id": 1, "temperature": 21.0, "created_at": stamp(5)})
        self.fake.objects["artifact-images/photo_1.jpg"] = b"jpeg"
        seen = []
        for path in ("/", "/static/app.js", "/static/index.html", "/health", "/api/state", "/media/artifact-images/photo_1.jpg",
                     "/media/artifact-images/none.jpg", "/nope", "/static/vendor/THIRD_PARTY_NOTICES.md"):
            for method in ("GET", "HEAD", "POST"):
                status, headers, body = self.get(path, method=method)
                seen.append(body + json.dumps(headers).encode())
        seen.append(self.get("/api/state", host="evil.example")[2])
        blob = b"".join(seen)
        for key in (SECRET, PUBLISHABLE):
            self.assertNotIn(key.encode(), blob)
        self.assertNotIn(SECRET, self.stderr.getvalue())
        # the secret reached the fake only in headers of the REST calls, never in a URL or on the media route
        for method, path, headers in self.fake.requests:
            self.assertNotIn(SECRET, path)
            if path.startswith("/storage/"):
                self.assertNotIn("apikey", headers)
                self.assertNotIn("authorization", headers)

    def test_key_in_error_text_is_scrubbed(self):
        text = self.cfg.scrub(f"boom {SECRET} and {PUBLISHABLE}")
        self.assertNotIn(SECRET, text)
        self.assertNotIn(PUBLISHABLE, text)

    def test_main_prints_no_key(self):
        env = dict(os.environ, ARCHOAI_DASHBOARD_SUPABASE_URL=self.fake.url,
                   ARCHOAI_DASHBOARD_ENV_FILE=str(env_file(self.tmp.name)), NO_PROXY="*", no_proxy="*")
        proc = subprocess.Popen([sys.executable, str(HERE.parent / "dashboard" / "dashboard.py"), "--port", "0"],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            time.sleep(1.0)
        finally:
            proc.terminate()
            out = proc.communicate(timeout=10)[0]
        self.assertIn("http://127.0.0.1:", out)
        self.assertNotIn(SECRET, out)
        self.assertNotIn(PUBLISHABLE, out)

    def test_env_file_parsing(self):
        path = pathlib.Path(self.tmp.name) / "e2"
        path.write_text("# c\nexport ARCHOAI_SECRET_KEY='abc'\nARCHOAI_PUBLISHABLE_KEY=\"pub\"\nOTHER=1\n")
        self.assertEqual(dashboard.read_env_file(path), {"ARCHOAI_SECRET_KEY": "abc", "ARCHOAI_PUBLISHABLE_KEY": "pub"})
        self.assertEqual(dashboard.read_env_file(pathlib.Path(self.tmp.name) / "missing"), {})


class TestLoopbackOnly(unittest.TestCase):
    def test_non_loopback_refused(self):
        for url in ("http://192.168.1.61:54321", "https://abc.supabase.co", "http://example.com", "http://127.0.0.1.evil.example:80",
                    "http://10.0.2.228:54331", "ftp://127.0.0.1", "http://127.0.0.1:54331/sub", "http://user@evil.example:80"):
            with self.assertRaises(ValueError, msg=url):
                dashboard.Config({"ARCHOAI_DASHBOARD_SUPABASE_URL": url, "ARCHOAI_DASHBOARD_ENV_FILE": "/nonexistent"})

    def test_loopback_accepted(self):
        for url in ("http://127.0.0.1:54331", "http://localhost:9", "http://127.0.0.1:54331/", "http://[::1]:5"):
            self.assertTrue(dashboard.Config({"ARCHOAI_DASHBOARD_SUPABASE_URL": url, "ARCHOAI_DASHBOARD_ENV_FILE": "/nonexistent"}))
        self.assertEqual(dashboard.Config({"ARCHOAI_DASHBOARD_ENV_FILE": "/nonexistent"}).supabase_url, "http://127.0.0.1:54331")

    def test_main_refuses_to_start(self):
        env = dict(os.environ, ARCHOAI_DASHBOARD_SUPABASE_URL="http://192.168.1.61:54321",
                   ARCHOAI_DASHBOARD_ENV_FILE="/nonexistent")
        done = subprocess.run([sys.executable, str(HERE.parent / "dashboard" / "dashboard.py"), "--port", "0"], env=env,
                              capture_output=True, text=True, timeout=20)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("loopback", done.stderr)


class TestTimestamps(unittest.TestCase):
    def test_postgrest_timestamps(self):
        # PostgREST drops trailing zeros of the fraction; Python before 3.11 reads only 3 or 6 digits.
        utc = dt.timezone.utc
        cases = {
            "2026-12-08T10:20:30.123456+00:00": dt.datetime(2026, 12, 8, 10, 20, 30, 123456, tzinfo=utc),
            "2026-12-08T10:20:30.12345+00:00": dt.datetime(2026, 12, 8, 10, 20, 30, 123450, tzinfo=utc),
            "2026-12-08T10:20:30.5+00:00": dt.datetime(2026, 12, 8, 10, 20, 30, 500000, tzinfo=utc),
            "2026-12-08T10:20:30.1234567Z": dt.datetime(2026, 12, 8, 10, 20, 30, 123456, tzinfo=utc),
            "2026-12-08T10:20:30+00:00": dt.datetime(2026, 12, 8, 10, 20, 30, tzinfo=utc),
            "2026-12-08T15:20:30.25+05:00": dt.datetime(2026, 12, 8, 10, 20, 30, 250000, tzinfo=utc),
            "2026-12-08T10:20:30.25": dt.datetime(2026, 12, 8, 10, 20, 30, 250000, tzinfo=utc),  # no zone: UTC
        }
        for text, expected in cases.items():
            self.assertEqual(dashboard.parse_ts(text), expected, text)
        for bad in (None, "", "yesterday", "2026-13-40T00:00:00+00:00"):
            self.assertIsNone(dashboard.parse_ts(bad), bad)


class TestState(DashboardCase):
    def test_select_list_and_limits(self):
        self.state()
        asked = {path.split("?")[0]: path for method, path, _ in self.fake.requests}
        query = dict(p.split("=", 1) for p in asked["/rest/v1/artifacts"].split("?")[1].split("&"))
        self.assertEqual(query["select"].split("%2C") if "%2C" in query["select"] else query["select"].split(","),
                         list(dashboard.ARTIFACT_COLUMNS))
        self.assertEqual((query["order"], query["limit"]), ("created_at.desc", "60"))
        self.assertIn("limit=20", asked["/rest/v1/sensor_data"])
        self.assertIn("limit=20", asked["/rest/v1/box_data"])
        # artifacts use the secret key, the readings the publishable one
        keys = {path.split("?")[0]: hdr["apikey"] for method, path, hdr in self.fake.requests}
        self.assertEqual(keys["/rest/v1/artifacts"], SECRET)
        self.assertEqual(keys["/rest/v1/sensor_data"], PUBLISHABLE)
        self.assertEqual(keys["/rest/v1/box_data"], PUBLISHABLE)

    def test_newest_sixty(self):
        self.fake.artifacts.extend(artifact(n) for n in range(1, 71))
        items = self.state()["artifacts"]["items"]
        self.assertEqual(len(items), 60)
        self.assertEqual(items[0]["name"], "Vase 1")  # created_at.desc: the newest first

    def test_links_rewritten(self):
        self.fake.artifacts.append(artifact(
            1, photo_urls=[LAN + "artifact-images/a_0.jpg", "http://10.0.2.228:54321/storage/v1/object/public/artifact-images/a%201.jpg",
                           "https://elsewhere.example/x.jpg", LAN + "private/a.jpg", LAN + "artifact-images/../x.jpg"],
            model_url="http://192.168.1.77:54321/storage/v1/object/public/models-02/artifact_model_1_ab.glb?x=1",
            status="complete"))
        item = self.state()["artifacts"]["items"][0]
        self.assertEqual(item["image_path"], "/media/artifact-images/photo_1.jpg")
        self.assertEqual(item["photo_urls"], ["/media/artifact-images/a_0.jpg", "/media/artifact-images/a%201.jpg"])
        self.assertEqual(item["model_url"], "/media/models-02/artifact_model_1_ab.glb")
        self.assertNotIn("192.168", json.dumps(item))
        self.assertNotIn("10.0.2", json.dumps(item))

    def test_model_state_and_is_new(self):
        glb = LAN + "models-01/artifact_model_1_ab.glb"
        rows = [artifact(1, status="processing", created_at=stamp(60)),
                artifact(2, status="complete", model_url=glb, created_at=stamp(300)),
                artifact(3, status="processing", created_at=stamp(25 * 60)),
                artifact(4, status="pending", created_at=stamp(30)),
                artifact(5, status="processing", model_url=glb, created_at=stamp(30 * 60)),
                artifact(6, status="complete", model_url="", created_at=stamp(11 * 60)),
                artifact(7, status="processing", created_at="garbage")]
        self.fake.artifacts.extend(rows)
        by = {i["name"]: i for i in self.state()["artifacts"]["items"]}
        self.assertEqual([by[f"Vase {n}"]["model_state"] for n in range(1, 8)],
                         ["making", "ready", "none", "none", "ready", "none", "none"])
        self.assertEqual([by[f"Vase {n}"]["is_new"] for n in range(1, 8)],
                         [True, True, False, True, False, False, False])

    def test_making_window_edge(self):
        self.fake.artifacts.append(artifact(1, status="processing", created_at=stamp(19 * 60)))
        self.assertEqual(self.state()["artifacts"]["items"][0]["model_state"], "making")

    def test_locations_merged(self):
        self.fake.artifacts.extend([artifact(1), artifact(2)])
        a1, a2 = self.fake.artifacts[0]["id"], self.fake.artifacts[1]["id"]
        self.fake.locations.extend([
            {"artifact_id": a1, "latitude": 43.2389, "longitude": 76.8897, "accuracy": 12.4, "updated_at": "2026-12-01T10:00:00Z"},
            {"artifact_id": a1, "latitude": 10.0, "longitude": 20.0, "accuracy": 3, "updated_at": "2026-12-02T10:00:00Z"},
            {"artifact_id": a2, "latitude": 999, "longitude": 1, "accuracy": 1, "updated_at": "2026-12-02T10:00:00Z"}])
        items = {i["id"]: i for i in self.state()["artifacts"]["items"]}
        self.assertEqual(items[a1]["location"], {"lat": 10.0, "lon": 20.0, "accuracy": 3})
        self.assertIsNone(items[a2]["location"])

    def test_etag_and_304(self):
        self.fake.artifacts.append(artifact(1))
        status, headers, body = self.get("/api/state")
        self.assertEqual(status, 200)
        etag = headers["etag"]
        time.sleep(0.01)
        status, headers2, body2 = self.get("/api/state", headers={"If-None-Match": etag})
        self.assertEqual((status, body2), (304, b""))
        self.assertEqual(self.get("/api/state", headers={"If-None-Match": "W/" + etag + ', "x"'})[0], 304)
        self.fake.artifacts.append(artifact(2))
        status, headers3, _ = self.get("/api/state", headers={"If-None-Match": etag})
        self.assertEqual(status, 200)
        self.assertNotEqual(headers3["etag"], etag)
        self.assertIn("now", json.loads(body))

    def test_upstream_cached(self):
        with mock.patch.object(dashboard, "CACHE_SECONDS", 60):
            self.state()
            first = len(self.fake.requests)
            self.state()
            self.assertEqual(len(self.fake.requests), first)

    def test_lang_default(self):
        for env, want in (({"ARCHOAI_LANG": "en"}, "en"), ({"ARCHOAI_LANG": "RU"}, "ru"), ({"ARCHOAI_LANG": "de"}, "ru"), ({}, "ru")):
            self.assertEqual(dashboard.Config({**env, "ARCHOAI_DASHBOARD_ENV_FILE": "/nonexistent"}).lang, want)


class TestTolerance(DashboardCase):
    def test_missing_location_table(self):
        self.fake.artifacts.append(artifact(1))
        self.fake.missing_tables.add("artifact_locations")
        part = self.state()["artifacts"]
        self.assertTrue(part["ok"])
        self.assertIsNone(part["items"][0]["location"])

    def test_missing_sensor_table_only_loses_that_part(self):
        self.fake.artifacts.append(artifact(1))
        self.fake.missing_tables.add("sensor_data")
        data = self.state()
        self.assertTrue(data["artifacts"]["ok"])
        self.assertTrue(data["box"]["ok"])
        self.assertFalse(data["spike"]["ok"])
        self.assertEqual(data["spike"]["code"], "missing")
        self.assertIn("sensor_data", data["spike"]["error"])

    def test_missing_optional_columns(self):
        self.fake.artifacts.append(artifact(1, status="complete"))
        self.fake.missing_columns["artifacts"] = {"photo_urls", "length_mm", "width_mm", "height_mm", "tripo_task_id"}
        part = self.state()["artifacts"]
        self.assertTrue(part["ok"], part)
        item = part["items"][0]
        self.assertEqual(item["name"], "Vase 1")
        self.assertEqual(item["photo_urls"], [])
        self.assertIsNone(item["length_mm"])
        retried = [p for m, p, h in self.fake.requests if p.startswith("/rest/v1/artifacts")]
        self.assertGreater(len(retried), 1)
        self.assertNotIn("photo_urls", retried[-1])

    def test_missing_required_column_is_an_error_of_that_part(self):
        self.fake.missing_columns["artifacts"] = {"name"}
        part = self.state()["artifacts"]
        self.assertFalse(part["ok"])
        self.assertEqual(part["code"], "http")

    def test_unreachable_server(self):
        self.fake.stop()
        data = self.state()
        for name in ("artifacts", "spike", "box"):
            self.assertFalse(data[name]["ok"], name)
            self.assertEqual(data[name]["code"], "unreachable")
        self.assertEqual(self.get("/health")[0], 200)
        self.assertEqual(self.get("/media/artifact-images/a.jpg")[0], 502)

    def test_bad_rows_skipped(self):
        self.fake.artifacts.extend([artifact(1), {"id": "", "name": "x"}, {"id": "2", "name": ""}])
        self.assertEqual([i["name"] for i in self.state()["artifacts"]["items"]], ["Vase 1"])


class TestSensors(DashboardCase):
    def reading(self, i, age, **extra):
        return {"id": i, "temperature": 20.0 + i, "humidity": 40.0, "air_quality": 100, "air_ppm": 400 + i,
                "soil_moisture": 30.0, "soil_temperature": 15.0, "created_at": stamp(age), **extra}

    def test_spike_rows_and_online(self):
        self.fake.sensors.extend(self.reading(i, 5 + (30 - i) * 6) for i in range(1, 31))
        spike = self.state()["spike"]
        self.assertTrue(spike["ok"] and spike["online"])
        self.assertEqual(len(spike["rows"]), 20)
        self.assertEqual([r["id"] for r in spike["rows"]], list(range(11, 31)))  # the newest 20, oldest first
        self.assertEqual(set(spike["rows"][0]), set(dashboard.SPIKE_COLUMNS))

    def test_spike_online_rules(self):
        for age, online in ((10, True), (119, True), (125, False), (900, False), (-240, True), (-310, False)):
            self.fake.sensors[:] = [self.reading(1, age)]
            self.assertEqual(self.state()["spike"]["online"], online, age)

    def test_box_online_rules(self):
        for age, online in ((10, True), (55, True), (65, False), (600, False), (-5, True), (-240, True), (-310, False)):
            self.fake.box[:] = [{"id": 1, "temperature": 22.0, "humidity": 50.0, "created_at": stamp(age)}]
            box = self.state()["box"]
            self.assertTrue(box["ok"])
            self.assertEqual(box["online"], online, age)
            self.assertEqual(set(box["rows"][0]), set(dashboard.BOX_COLUMNS))

    def test_empty_tables(self):
        data = self.state()
        self.assertEqual((data["spike"]["ok"], data["spike"]["rows"], data["spike"]["online"]), (True, [], False))
        self.assertEqual((data["box"]["ok"], data["box"]["rows"], data["box"]["online"]), (True, [], False))
        self.assertEqual((data["artifacts"]["ok"], data["artifacts"]["items"]), (True, []))


class TestNoSecretKey(DashboardCase):
    secret = ""

    def test_artifacts_error_but_sensors_work(self):
        self.fake.artifacts.append(artifact(1))
        self.fake.sensors.append({"id": 1, "temperature": 21.5, "created_at": stamp(3)})
        data = self.state()
        self.assertFalse(data["artifacts"]["ok"])
        self.assertEqual(data["artifacts"]["code"], "no_key")
        self.assertIn("supabase/.env", data["artifacts"]["error"])
        self.assertIn("user that set up the server", data["artifacts"]["error"])
        self.assertTrue(data["spike"]["ok"] and data["spike"]["online"])
        self.assertTrue(data["box"]["ok"])
        self.assertFalse([p for m, p, h in self.fake.requests if "/artifacts" in p])

    def test_no_keys_at_all(self):
        self.publishable = ""
        self.start_server(ARCHOAI_DASHBOARD_ENV_FILE=str(env_file(self.tmp.name, "", "")))
        data = self.state()
        self.assertEqual(data["artifacts"]["code"], "no_key")
        self.assertEqual(data["spike"]["code"], "no_key")
        self.assertEqual(self.fake.requests, [])


class TestMedia(DashboardCase):
    def setUp(self):
        super().setUp()
        self.model = bytes(range(256)) * 20000  # 5 MB
        self.fake.objects["models-01/artifact_model_1_ab.glb"] = self.model
        self.fake.objects["artifact-images/dir/pic 1.jpg"] = b"JPEGDATA"
        self.fake.objects["3d1/old.glb"] = b"old"
        self.fake.objects["secret-bucket/x.jpg"] = b"nope"

    def test_streams_whole_file(self):
        status, headers, body = self.get("/media/models-01/artifact_model_1_ab.glb")
        self.assertEqual(status, 200)
        self.assertEqual(body, self.model)
        self.assertEqual(headers["content-length"], str(len(self.model)))
        self.assertEqual(headers["content-type"], "model/gltf-binary")
        self.assertEqual(headers["accept-ranges"], "bytes")
        self.assertIn("etag", headers)
        self.assertIn("last-modified", headers)
        self.assertNotIn("access-control-allow-origin", headers)

    def test_is_chunked_not_buffered(self):
        # the handler reads the upstream body in CHUNK pieces, never with one read of the whole file
        sizes = []
        real = http.client.HTTPResponse.read

        def spy(response, amt=None):
            data = real(response, amt)
            if amt and len(data) > 1000:
                sizes.append(len(data))
            return data
        with mock.patch.object(http.client.HTTPResponse, "read", spy):
            self.get("/media/models-01/artifact_model_1_ab.glb")
        self.assertTrue(sizes)
        self.assertLessEqual(max(sizes), dashboard.CHUNK)

    def test_range(self):
        status, headers, body = self.get("/media/models-01/artifact_model_1_ab.glb", headers={"Range": "bytes=100-199"})
        self.assertEqual(status, 206)
        self.assertEqual(body, self.model[100:200])
        self.assertEqual(headers["content-range"], f"bytes 100-199/{len(self.model)}")
        self.assertEqual(headers["content-length"], "100")
        status, headers, body = self.get("/media/models-01/artifact_model_1_ab.glb", headers={"Range": "bytes=-10"})
        self.assertEqual((status, body), (206, self.model[-10:]))
        status, headers, _ = self.get("/media/models-01/artifact_model_1_ab.glb", headers={"Range": f"bytes={len(self.model) + 5}-"})
        self.assertEqual(status, 416)
        self.assertIn("content-range", headers)

    def test_416_keeps_the_connection_in_sync(self):
        # the upstream 416 has a body: it must not reach the browser, or the next answer on the connection is garbled
        path = "/media/models-01/artifact_model_1_ab.glb"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", path, headers={"Range": f"bytes={len(self.model) + 5}-"})
            first = conn.getresponse()
            body = first.read()
            self.assertEqual(first.status, 416)
            self.assertEqual(first.getheader("Content-Length"), "0")
            self.assertEqual(body, b"")
            conn.request("GET", "/media/artifact-images/dir/pic%201.jpg")
            second = conn.getresponse()
            self.assertEqual((second.status, second.read()), (200, b"JPEGDATA"))
        finally:
            conn.close()

    def test_head_and_conditional(self):
        status, headers, body = self.get("/media/models-01/artifact_model_1_ab.glb", method="HEAD")
        self.assertEqual((status, body), (200, b""))
        self.assertEqual(headers["content-length"], str(len(self.model)))
        status, _, body = self.get("/media/models-01/artifact_model_1_ab.glb", headers={"If-None-Match": headers["etag"]})
        self.assertEqual((status, body), (304, b""))

    def test_path_with_space_and_dirs(self):
        self.assertEqual(self.get("/media/artifact-images/dir/pic%201.jpg")[2], b"JPEGDATA")
        self.assertEqual(self.get("/media/3d1/old.glb")[2], b"old")

    def test_missing_file(self):
        self.assertEqual(self.get("/media/artifact-images/none.jpg")[0], 404)

    def test_bucket_and_path_whitelist(self):
        bad = ["/media/secret-bucket/x.jpg", "/media/private/a.jpg", "/media/models-1/a.glb", "/media/models-001/a.glb",
               "/media/models-0a/a.glb", "/media/artifact-images", "/media/artifact-images/",
               "/media/artifact-images/../models-01/artifact_model_1_ab.glb", "/media/artifact-images/%2e%2e/x",
               "/media/artifact-images/%2E%2E/x", "/media/artifact-images/a/../b.jpg", "/media/artifact-images/./a.jpg",
               "/media/artifact-images//a.jpg", "/media/artifact-images/a//b.jpg", "/media/artifact-images/a%2F%2Fb.jpg",
               "/media/artifact-images/a%252e%252e/b", "/media/artifact-images/a%00.jpg", "/media/artifact-images/a\\b.jpg",
               "/media/artifact-images/a:b.jpg", "/media/artifact-images/a%3Fb.jpg", "/media/artifact-images/a%23b.jpg",
               "/media/http://evil.example/x.jpg", "/media/artifact-images/" + "a" * 300 + ".jpg",
               "/media/..%2Fmodels-01/artifact_model_1_ab.glb"]
        before = len(self.fake.requests)
        for path in bad:
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(len(self.fake.requests), before, "a refused path must not reach the storage")

    def test_is_not_a_url_proxy(self):
        self.assertEqual(self.get("/media/http%3A%2F%2F127.0.0.1%3A1%2Fx")[0], 404)
        self.assertEqual(self.get("/media/artifact-images/x?url=http://evil.example/")[0], 404)
        paths = [p for m, p, h in self.fake.requests]
        self.assertTrue(all(p.startswith("/storage/v1/object/public/artifact-images/") for p in paths))


if __name__ == "__main__":
    unittest.main()
