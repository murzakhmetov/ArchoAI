"""A turntable scan that no server takes is kept on the Pi and saved later, exactly once (failover-5).

turntable_scan.scan() runs for real; the camera, the turntable, DeepCrack, Gemini and Tripo are
stand-ins, and requests / store_model are a fake network with two servers (the Raspberry Pi and the
cloud) that can be down, flap, or store a row and lose the answer, with or without the function that
finishes a row saved before its 3D model (finish_scan_artifact). The outbox is a temporary folder.
No hardware, network or paid API.

Run from scripts/scripts:  python -m pytest tests/test_turntable_outbox.py -v
"""
import contextlib
import http.server
import io
import json
import os
os.environ["SCAN_WHITE_CARD"] = "/nonexistent/white_balance.json"  # tests never use the Pi's own calibration
import re
import runpy
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

from test_turntable_scan import load_turntable_scan, serial

ts = load_turntable_scan() if serial is not None else None
REAL_GET, REAL_PATCH = (ts.requests.get, ts.requests.patch) if ts is not None else (None, None)

PI = "http://pi.lan:54321"
CLOUD = "https://abcdefghijklmnopqrst.supabase.co"
SERVERS = [("Raspberry Pi", PI, "pi-key"), ("Supabase cloud", CLOUD, "cloud-key")]
GLB = b"glTF" + b"\0" * 60
TASK = "task-paid-123"
FINISH = "/rest/v1/rpc/finish_scan_artifact"
LOCAL = "http://127.0.0.1:54321"  # the Pi's own server, as the Pi itself reaches it
SECRET = "sb_secret_TEST_ONLY_0123456789"  # the Pi's secret key (supabase/.env)
# The model links finish_scan_artifact() takes (the check of migration 20261208000001)
MODEL_LINK = r"^https?://[^/?#[:space:]]+/storage/v1/object/public/(models-[0-9]{2}|3d1)/artifact_model_[A-Za-z0-9._-]+[.]glb$"
MIGRATION = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "supabase", "migrations",
                         "20261208000001_finish_scan_artifact.sql")
GEMINI_OK = {"name": "Terracotta vessel fragment", "type": "Domestic", "material": "Terracotta", "era": "Iron Age",
             "purpose": "Storage", "condition": "Fragmentary surface wear", "crack_percentage": 12.5}


class FakeResponse:
    def __init__(self, status, payload=None):
        self.status_code = status
        self.text = "" if payload is None else json.dumps(payload)


class Network:
    """The two servers. Storage answers like Supabase Storage (a path that exists: "Duplicate"), the
    artifacts table like PostgREST (an id that exists: 409, code 23505), finish_scan_artifact() like the
    migration 20261208000001 (a server without it: 404 PGRST202). The Pi's own server also answers on
    127.0.0.1 to its secret key."""

    def __init__(self):
        self.down = set()  # servers that refuse every connection
        self.flap_after = {}  # server -> the connection drops once it holds this many files
        self.lose_row_answer = set()  # servers that store the next row but whose answer is lost
        self.refuse_rows = {}  # server -> how many artifacts rows it refuses next (HTTP 503)
        self.files = {PI: {}, CLOUD: {}}
        self.rows = {PI: {}, CLOUD: {}}
        self.model_uploads = {PI: 0, CLOUD: 0}
        self.row_error = {}  # server -> (status, payload): the answer to every artifacts row
        self.finish_rpc = set()  # servers with finish_scan_artifact(); none: the servers before that migration
        self.finish_error = {}  # server -> (status, payload): the answer to every finish_scan_artifact call
        self.finishes = []  # (server, artifact id, model link, task id) of every finish that changed a row
        self.local_secret = None  # the secret key the Pi's server takes on 127.0.0.1 (None: no such server)
        self.no_task_column = False  # the Pi's database lacks artifacts.tripo_task_id (before 20261113000001)
        self.keys = []  # (url, apikey) of every request
        self.model_bucket = "models-01"  # where store_model puts the models

    def _finish(self, base, artifact_id, model_url, task_id):
        # What finish_scan_artifact() does: only a row still being made (no model yet) is changed.
        row = self.rows[base].get(artifact_id)
        if row is None or row.get("status") != "processing" or row.get("model_url"):
            return False
        if model_url:
            row.update(model_url=model_url, status="complete", tripo_task_id=None)
        else:
            row.update(status="pending", tripo_task_id=task_id or row.get("tripo_task_id"))
        self.finishes.append((base, artifact_id, model_url, task_id))
        return True

    def _check(self, base):
        if base in self.down:
            raise ts.requests.ConnectionError(f"{base}: connection refused")
        if base in self.flap_after and len(self.files[base]) >= self.flap_after[base]:
            raise ts.requests.ConnectionError(f"{base}: network flap")

    def post(self, url, headers=None, data=None, json=None, timeout=None):  # json: the name requests uses
        base = PI if url.startswith(PI) else CLOUD
        self.keys.append((url, (headers or {}).get("apikey")))
        self._check(base)
        if "/storage/v1/object/" in url:
            path = url.split("/storage/v1/object/", 1)[1]
            if path in self.files[base]:
                return FakeResponse(400, {"statusCode": "409", "error": "Duplicate",
                                          "message": "The resource already exists"})
            self.files[base][path] = data
            return FakeResponse(200, {"Key": path})
        if url == f"{base}{FINISH}":
            if base not in self.finish_rpc:
                return FakeResponse(404, {"code": "PGRST202", "details": None, "hint": None, "message":
                                          "Could not find the function public.finish_scan_artifact(p_id) in the schema cache"})
            if base in self.finish_error:
                return FakeResponse(*self.finish_error[base])
            assert set(json) <= {"p_id", "p_model_url", "p_tripo_task_id"}, json
            link = json.get("p_model_url")
            if link and not re.match(MODEL_LINK.replace("[:space:]", r"\s"), link):
                return FakeResponse(400, {"code": "22023", "details": None, "hint": None, "message": "not a scan model link"})
            return FakeResponse(200, self._finish(base, json["p_id"], link, json.get("p_tripo_task_id")))
        assert url == f"{base}/rest/v1/artifacts", url
        if base in self.row_error:
            return FakeResponse(*self.row_error[base])
        if self.refuse_rows.get(base):
            self.refuse_rows[base] -= 1
            return FakeResponse(503, {"message": "upstream connect error"})
        if json["id"] in self.rows[base]:
            return FakeResponse(409, {"code": "23505", "details": f"Key (id)=({json['id']}) already exists.",
                                      "message": 'duplicate key value violates unique constraint "artifacts_pkey"'})
        self.rows[base][json["id"]] = dict(json)
        if base in self.lose_row_answer:
            self.lose_row_answer.discard(base)
            raise ts.requests.ConnectionError(f"{base}: connection reset (the row was stored)")
        return FakeResponse(201)

    def _local(self, url, headers):
        # The Pi's server on 127.0.0.1: only the Pi itself reaches it, only with its secret key.
        self.keys.append((url, (headers or {}).get("apikey")))
        assert url.startswith("http://127.0.0.1:") and url.endswith("/rest/v1/artifacts"), url
        if not url.startswith(LOCAL + "/"):
            raise ts.requests.ConnectionError(f"{url}: connection refused (nothing listens on that port)")
        self._check(PI)
        return self.local_secret is not None and (headers or {}).get("apikey") == self.local_secret

    def get(self, url, params=None, headers=None, timeout=None, proxies=None):
        assert proxies == ts.LOOPBACK_PROXIES, proxies  # never through a proxy from the environment
        if not self._local(url, headers):
            return FakeResponse(401, {"message": "Invalid API key"})
        return FakeResponse(200, [])

    def patch(self, url, params=None, headers=None, json=None, timeout=None, proxies=None):
        assert proxies == ts.LOOPBACK_PROXIES, proxies
        if not self._local(url, headers):
            return FakeResponse(401, {"message": "Invalid API key"})
        # Only a row still being made (the same limits as the function).
        assert (params["status"], params["or"]) == ("eq.processing", "(model_url.is.null,model_url.eq.)"), params
        if self.no_task_column and "tripo_task_id" in json:
            return FakeResponse(400, {"code": "PGRST204", "details": None, "hint": None, "message":
                                      "Could not find the 'tripo_task_id' column of 'artifacts' in the schema cache"})
        row = self.rows[PI].get(params["id"].removeprefix("eq."))
        if row is None or row.get("status") != "processing" or row.get("model_url"):
            return FakeResponse(200, [])
        row.update(json)
        self.finishes.append((PI, row["id"], json.get("model_url"), json.get("tripo_task_id")))
        return FakeResponse(200, [dict(row)])

    def store_model(self, glb, base_url, key, **kwargs):
        try:
            self._check(base_url)
        except ts.requests.ConnectionError:
            return None  # store_model reports a failed upload as None
        self.model_uploads[base_url] += 1
        path = f"{self.model_bucket}/artifact_model_{self.model_uploads[base_url]}.glb"
        self.files[base_url][path] = glb
        return types.SimpleNamespace(url=f"{base_url}/storage/v1/object/public/{path}")

    def probe(self, server, timeout=None):
        return server.url not in self.down


class FakeView:
    window_open = False  # no window: no 3D model view

    def __init__(self):
        self.shots = 0

    def hide_model(self):
        pass

    def set_status(self, *args):
        pass

    def set_info(self, *args):
        pass

    def photo(self, after=None):
        self.shots += 1
        return b"\xff\xd8\xff photo %d" % self.shots


class FakeTable:
    def rotate(self, degrees):
        pass


class LineView(FakeView):
    """A FakeView that keeps the info lines like CameraView does (an empty text removes the line)."""

    def __init__(self):
        super().__init__()
        self.lines, self.calls = {}, []

    def set_info(self, key, text, color=(255, 255, 255)):
        self.calls.append((key, text))
        if text:
            self.lines[key] = (text, color)
        else:
            self.lines.pop(key, None)

    def result(self):
        """(text, colour) of the last scan's result line; ("", None) when there is none."""
        return self.lines.get(ts.RESULT_LINE, ("", None))


def tripo(gate=None, task=TASK, glb=GLB):
    """make_3d_model stand-in: creates the task at once, delivers the model (glb None: Tripo failed)
    when gate is set."""
    def make_3d_model(views, timeout=None, on_progress=None, on_task=None, on_uploaded=None):
        if on_uploaded is not None:
            on_uploaded()  # the photos are at Tripo: Gemini may use the upload now
        on_task(task)
        if gate is not None:
            gate.wait(10)
        return glb, task
    return make_3d_model


@unittest.skipIf(ts is None, "pyserial is not installed")
class OutboxTests(unittest.TestCase):

    def setUp(self):
        self.net = Network()
        scans = tempfile.mkdtemp(prefix="scans-test-")
        self.addCleanup(shutil.rmtree, scans, True)
        self.outbox = os.path.join(scans, "outbox")  # the real layout: scans/outbox next to scans/<scan id>
        self.out = io.StringIO()
        self.gates = []  # Tripo stand-ins still waiting
        self.make_3d_model = tripo()
        patches = [
            # for the whole test: the scan's Tripo thread may look it up after scan() returned
            mock.patch.object(ts, "make_3d_model", lambda *args, **kwargs: self.make_3d_model(*args, **kwargs)),
            mock.patch.object(ts, "OUTBOX_DIR", self.outbox, create=True),
            mock.patch.object(ts, "SCANS_DIR", scans),
            mock.patch.object(ts, "SETTLE_SECONDS", 0),
            mock.patch.object(ts, "LATE_SAVES", []),
            mock.patch.object(ts.requests, "post", self.net.post),
            mock.patch.object(ts.requests, "get", self.net.get),
            mock.patch.object(ts.requests, "patch", self.net.patch),
            # never the keys of a real Pi (a test run on the Pi itself)
            mock.patch.object(ts, "SUPABASE_ENV", os.path.join(scans, "no-such-supabase.env")),
            mock.patch.object(ts, "store_model", self.net.store_model),
            mock.patch.object(ts, "probe_server", self.net.probe, create=True),
            mock.patch.object(ts, "servers", lambda: list(SERVERS)),
            mock.patch.object(ts.pipeline, "analyze_cracks_with_ml", lambda *a, **k: b"\xff\xd8\xff cracks", create=True),
            mock.patch.object(ts.pipeline, "analyze_artifact_with_gemini", lambda *a, **k: dict(GEMINI_OK), create=True),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        # Runs before the patches above are undone: no save of a scan may outlive the fake network.
        self.addCleanup(self.finish_background_saves)

    def finish_background_saves(self):
        for gate in self.gates:
            gate.set()
        for job in ts.LATE_SAVES:
            job.join(10)
            self.assertFalse(job.is_alive(), "a background save did not end")

    def scan(self, make_3d_model=None):
        if make_3d_model is not None:
            self.make_3d_model = make_3d_model
        with contextlib.redirect_stdout(self.out):
            ts.scan(FakeTable(), FakeView())
        return self.out.getvalue()

    def scan_with(self, view, make_3d_model=None, table=None):
        """run_scan() as the scanner's main loop calls it (a failed scan is caught there)."""
        if make_3d_model is not None:
            self.make_3d_model = make_3d_model
        with contextlib.redirect_stdout(self.out):
            ts.run_scan(table or FakeTable(), view)
        return self.out.getvalue()

    def send(self):
        with contextlib.redirect_stdout(self.out):
            return ts.send_outbox()

    def kept(self):
        """{scan id: folder} of the scans in the outbox."""
        names = os.listdir(self.outbox) if os.path.isdir(self.outbox) else []
        return {name: os.path.join(self.outbox, name) for name in names
                if os.path.isfile(os.path.join(self.outbox, name, "scan.json"))}

    def only_row(self, base):
        self.assertEqual(len(self.net.rows[base]), 1, self.out.getvalue()[-3000:])
        return next(iter(self.net.rows[base].values()))

    def test_a_scan_no_server_takes_is_kept_and_saved_once_later(self):
        # The finding's case: the Pi stack is down and the cloud connection drops after 3 of 8 uploads.
        self.net.down.add(PI)
        self.net.flap_after[CLOUD] = 3
        output = self.scan()
        self.assertIn("Scan not saved on any server", output)
        self.assertEqual(self.net.rows, {PI: {}, CLOUD: {}})
        kept = self.kept()
        self.assertEqual(len(kept), 1, "the scan must be kept on the Pi:\n" + output[-2000:])
        (scan_id, folder), = kept.items()
        self.assertIn(f"scans/outbox/{scan_id}", output)
        with open(os.path.join(folder, "scan.json"), encoding="utf-8") as f:
            state = json.load(f)
        self.assertEqual((state["scan_id"], state["tripo_task_id"]), (scan_id, TASK))
        with open(os.path.join(folder, "model.glb"), "rb") as f:
            self.assertEqual(f.read(), GLB)
        with open(os.path.join(folder, "angle_060.jpg"), "rb") as f:
            self.assertEqual(f.read(), b"\xff\xd8\xff photo 2")

        # The next start of the scanner: both servers answer again.
        self.net.down.clear()
        self.net.flap_after.clear()
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.kept(), {})
        for base in (PI, CLOUD):
            row = self.only_row(base)
            self.assertEqual(row["id"], state["artifact_id"])
            self.assertEqual((row["name"], row["status"]), (GEMINI_OK["name"], "complete"))
            self.assertTrue(row["model_url"].startswith(base + "/storage/v1/object/public/models-01/"))
            self.assertEqual(row["image_path"], f"{base}/storage/v1/object/public/artifact-images/scans/{scan_id}/analyzed.jpg")
            self.assertEqual(len(row["photo_urls"]), 6)
            self.assertTrue(all(url.startswith(base) for url in row["photo_urls"]))
            self.assertEqual(self.net.model_uploads[base], 1)
        # Sending again finds nothing to do.
        self.assertEqual(self.send(), 0)
        self.assertEqual(sum(len(rows) for rows in self.net.rows.values()), 2)

    def test_a_scan_gemini_cannot_analyze_is_reported_as_not_analyzed_not_pending(self):
        # The row is saved complete (the model arrived) under "Scan <id> (not analyzed)": the scanner
        # window and the terminal must say that too, not "pending" (round-5 post-fix review).
        infos = []

        class RecordingView(FakeView):
            def set_info(self, key, text, *args):
                infos.append((key, text))

        def gemini_down(*args, **kwargs):
            raise RuntimeError("503 UNAVAILABLE")

        with mock.patch.object(ts.pipeline, "analyze_artifact_with_gemini", gemini_down, create=True), \
                contextlib.redirect_stdout(self.out):
            ts.scan(FakeTable(), RecordingView())
        output = self.out.getvalue()
        for base in (PI, CLOUD):
            row = self.only_row(base)
            self.assertRegex(row["name"], r"^Scan \S+ \(not analyzed\)$")
            self.assertEqual((row["condition"], row["status"]), ("Not analyzed", "complete"))
        self.assertIn(f"The scan is saved without a description, named '{row['name']}'.", output)
        gemini_lines = [text for key, text in infos if key == "2-artifact"]
        self.assertTrue(gemini_lines, infos)
        self.assertIn("not analyzed", gemini_lines[-1])
        self.assertNotIn("pending", output.lower() + " ".join(text.lower() for _, text in infos))

    # Round 6: after a scan the screen goes back to READY, which alone cannot tell a saved scan from a
    # failed one. A line under it says how the last scan ended, until the next scan starts.

    def test_the_screen_says_where_the_last_scan_was_saved(self):
        view = LineView()
        self.scan_with(view)
        text, color = view.result()
        self.assertRegex(text, r"^Last scan saved on all servers \(\d+ s\)$")
        self.assertEqual(color, ts.RESULT_OK)

    def test_with_the_cloud_down_the_screen_names_the_server_that_has_the_find(self):
        self.net.down.add(CLOUD)
        view = LineView()
        output = self.scan_with(view)
        self.only_row(PI)
        self.assertRegex(view.result()[0], r"^Last scan saved on Raspberry Pi \(\d+ s\)$")
        # The terminal says the same: the scan is saved, only not on every server.
        self.assertRegex(output, r"\nScan saved on Raspberry Pi only \(the other server: see its error above\), \d+ s\.")
        self.assertNotIn("SUCCESS!", output)

    def test_a_scan_no_server_takes_says_so_on_the_screen(self):
        self.net.down.update({PI, CLOUD})
        view = LineView()
        self.scan_with(view)
        self.assertEqual(len(self.kept()), 1)
        self.assertEqual(view.result(), ("Last scan NOT saved on a server: kept on the Pi", ts.RESULT_BAD))

    def test_a_failed_scan_says_failed_under_ready(self):
        class BrokenTable(FakeTable):
            turns = 0

            def rotate(self, degrees):
                BrokenTable.turns += 1
                if BrokenTable.turns == 3:  # e.g. the Arduino browned out in the middle of the turn
                    raise RuntimeError("turntable reset")

        view = LineView()
        output = self.scan_with(view, table=BrokenTable())
        self.assertIn("Scan error: turntable reset", output)
        self.assertEqual(view.result(), ("Last scan FAILED: see the terminal", ts.RESULT_BAD))
        self.assertEqual(self.net.rows, {PI: {}, CLOUD: {}})

    def test_a_tripo_failure_says_saved_without_its_model(self):
        def tripo_fails(views, timeout=None, on_progress=None, on_task=None, on_uploaded=None):
            on_task(TASK)
            return None, TASK  # e.g. no credits left: make_3d_model reports it and returns no model

        view = LineView()
        self.scan_with(view, tripo_fails)
        self.assertEqual(self.only_row(PI)["status"], "pending")
        self.assertEqual(view.result(), ("Last scan saved WITHOUT its 3D model on all servers", ts.RESULT_WARN))

    def test_a_scan_starts_by_clearing_the_previous_result_and_artifact_lines(self):
        view = LineView()
        view.set_info(ts.RESULT_LINE, "Last scan FAILED: see the terminal", ts.RESULT_BAD)
        view.set_info("2-artifact", "Artifact: an older find: condition good", (140, 255, 140))
        view.calls.clear()
        self.scan_with(view)
        self.assertEqual(view.calls[:2], [(ts.RESULT_LINE, ""), ("2-artifact", "")])
        self.assertIn(GEMINI_OK["name"], view.lines["2-artifact"][0])

    def test_a_late_model_updates_the_line_when_the_find_is_saved(self):
        gate = threading.Event()
        self.gates.append(gate)
        view = LineView()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):  # also while the late saves run
            self.scan_with(view, tripo(gate))
            self.assertEqual(view.result(),
                             ("Last scan: the find is added when its 3D model is ready", ts.RESULT_WAIT))
            gate.set()
            for job in ts.LATE_SAVES:
                job.join(10)
        self.assertRegex(view.result()[0], r"^Last scan saved on all servers \(\d+ s\)$")

    def model_view(self):
        """A LineView with a window, the shown 3D models, and an event set once the scan's Tripo thread has
        offered its model (model_preview.load is a stand-in: no real GLB here)."""
        shown, offered = [], threading.Event()

        class ModelView(LineView):
            window_open = True

            def show_model(self, preview, caption):
                shown.append((preview, caption))

            def hide_model(self):
                pass

        real_offer = ts.offer_model

        def offer_model(*args, **kwargs):
            try:
                return real_offer(*args, **kwargs)
            finally:
                offered.set()

        for patcher in (mock.patch.object(ts, "MODEL_PREVIEW", True), mock.patch.object(ts, "offer_model", offer_model),
                        mock.patch.object(ts.model_preview, "load", lambda glb: ("preview of", glb))):
            patcher.start()
            self.addCleanup(patcher.stop)
        return ModelView(), shown, offered

    def test_the_3d_model_is_shown_in_the_window_once_the_scan_is_over(self):
        view, shown, offered = self.model_view()
        self.scan_with(view)
        self.assertTrue(offered.wait(10), "the Tripo thread offered no model")
        self.assertEqual(shown, [(("preview of", GLB), ts.MODEL_CAPTION)])

    def test_a_3d_model_after_the_time_limit_is_shown_when_it_arrives(self):
        gate = threading.Event()
        self.gates.append(gate)
        view, shown, offered = self.model_view()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            self.scan_with(view, tripo(gate))
            self.assertEqual(shown, [], "no model yet: the window shows the camera")
            gate.set()
            self.assertTrue(offered.wait(10))
            for job in ts.LATE_SAVES:
                job.join(10)
        self.assertEqual(shown, [(("preview of", GLB), ts.MODEL_CAPTION)])

    def test_without_a_3d_model_the_window_shows_the_camera(self):
        view, shown, offered = self.model_view()
        self.scan_with(view, tripo(glb=None))  # e.g. Tripo has no credits left
        self.assertTrue(offered.wait(10))
        self.assertEqual(shown, [])

    def test_a_late_save_leaves_the_line_of_a_newer_scan_alone(self):
        gate = threading.Event()
        self.gates.append(gate)
        view = LineView()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            self.scan_with(view, tripo(gate))
            ts.new_scan_number(view)  # the next scan starts before the first one's model arrives
            gate.set()
            for job in ts.LATE_SAVES:
                job.join(10)
        self.only_row(PI)
        self.assertEqual(view.result(), ("", None))

    def test_a_slow_server_after_the_model_is_not_reported_as_a_model_still_being_built(self):
        # Tripo has delivered and the Pi has the row, but the cloud answers slowly: the terminal must not
        # say the model is still being built, and the screen names the server that has the find.
        release = threading.Event()
        self.gates.append(release)
        fast_post = self.net.post

        def post(url, *args, **kwargs):
            if url == f"{CLOUD}/rest/v1/artifacts":
                release.wait(10)
            return fast_post(url, *args, **kwargs)

        view = LineView()
        with mock.patch.object(ts.requests, "post", post), mock.patch.object(ts, "SCAN_TIME_LIMIT", 2.0):
            output = self.scan_with(view)
            self.assertIn("SUCCESS! Scan saved on Raspberry Pi with its 3D model", output)
            self.assertIn("goes on in the background", output)
            self.assertNotIn("still being built", output)
            self.assertRegex(view.result()[0], r"^Last scan saved on Raspberry Pi \(\d+ s\)$")
            release.set()
            for job in ts.LATE_SAVES:
                job.join(10)
        self.only_row(CLOUD)
        self.assertRegex(view.result()[0], r"^Last scan saved on all servers \(\d+ s\)$")

    def test_a_slow_cloud_does_not_hold_the_scan_once_the_pi_has_it(self):
        # On a venue Wi-Fi (~9 KB/s up) the cloud copy takes minutes: the scan used to wait for it
        # until the time limit. Now it ends when the Pi (this network) has the find.
        release = threading.Event()
        self.gates.append(release)
        fast_post = self.net.post

        def post(url, *args, **kwargs):
            if url.startswith(CLOUD):
                release.wait(20)
            return fast_post(url, *args, **kwargs)

        view = LineView()
        with mock.patch.object(ts.requests, "post", post), mock.patch.object(ts, "SCAN_TIME_LIMIT", 60.0):
            started = time.monotonic()
            output = self.scan_with(view)
            self.assertLess(time.monotonic() - started, 10, "the scan waited for the cloud")
            self.assertIn("SUCCESS! Scan saved on Raspberry Pi with its 3D model", output)
            release.set()
            for job in ts.LATE_SAVES:
                job.join(20)
        self.only_row(CLOUD)

    def test_a_late_save_that_fails_everywhere_replaces_the_waiting_line(self):
        # Tripo is late, so the screen waits for the model; then no server takes the scan. The waiting
        # line must not stay for good: the scan is kept for the next start (round-6 review).
        gate = threading.Event()
        self.gates.append(gate)
        view = LineView()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            self.scan_with(view, tripo(gate))
            self.assertEqual(view.result(),
                             ("Last scan: the find is added when its 3D model is ready", ts.RESULT_WAIT))
            self.net.down.update({PI, CLOUD})  # e.g. the hotspot drops while Tripo finishes
            with contextlib.redirect_stdout(self.out):
                gate.set()
                for job in ts.LATE_SAVES:
                    job.join(10)
        self.assertEqual(view.result(), ("Last scan NOT saved on a server: kept on the Pi", ts.RESULT_BAD))
        self.assertEqual(len(self.kept()), 1)

    def test_a_model_one_server_could_not_store_is_not_reported_as_saved_there(self):
        # Tripo delivered, but the Pi could not store the model (e.g. its disk is full): its row has no
        # model, so the screen must not say the find is saved with it everywhere (round-6 review).
        store = self.net.store_model

        def store_model(glb, base_url, key, **kwargs):
            return None if base_url == PI else store(glb, base_url, key, **kwargs)

        view = LineView()
        with mock.patch.object(ts, "store_model", store_model):
            self.scan_with(view)
        self.assertEqual(self.only_row(PI)["status"], "pending")
        self.assertEqual(self.only_row(CLOUD)["status"], "complete")
        self.assertEqual(view.result(), ("Last scan saved; no 3D model on Raspberry Pi", ts.RESULT_WARN))

    def test_a_model_no_server_could_store_is_reported_as_missing(self):
        view = LineView()
        with mock.patch.object(ts, "store_model", lambda *args, **kwargs: None):
            self.scan_with(view)
        self.assertEqual(self.only_row(CLOUD)["status"], "pending")
        self.assertEqual(view.result(), ("Last scan saved WITHOUT its 3D model on all servers", ts.RESULT_WARN))

    def test_a_screen_error_does_not_fail_a_save_or_keep_a_saved_scan(self):
        # The result line is only a screen line: if drawing it fails, the late saves still count and the
        # saved scan leaves the outbox (round-6 review).
        class BrokenScreen(LineView):
            def set_info(self, key, text, color=(255, 255, 255)):
                if key == ts.RESULT_LINE and text:
                    raise RuntimeError("window closed")
                super().set_info(key, text, color)

        gate = threading.Event()
        self.gates.append(gate)
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            self.scan_with(BrokenScreen(), tripo(gate))
            with contextlib.redirect_stdout(self.out):
                gate.set()
                for job in ts.LATE_SAVES:
                    job.join(10)
        output = self.out.getvalue()
        self.assertIn("(the result line could not be shown: window closed)", output)
        self.assertNotIn("ERROR", output)
        self.assertNotIn("Scan error", output)
        self.only_row(PI)
        self.only_row(CLOUD)
        self.assertEqual(self.kept(), {}, "a saved scan must not stay in the outbox")

    def test_a_row_stored_with_a_lost_answer_is_not_saved_twice(self):
        # The Pi stores the row but the answer never arrives (and the cloud is down): the scanner cannot
        # know the scan is saved, so it keeps it. The later send finds the same artifact id: no copy.
        self.net.down.add(CLOUD)
        self.net.lose_row_answer.add(PI)
        self.scan()
        self.assertEqual(len(self.kept()), 1, self.out.getvalue()[-2000:])
        self.assertEqual(len(self.net.rows[PI]), 1)
        self.net.down.clear()
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.kept(), {})
        self.only_row(PI)
        self.only_row(CLOUD)
        self.assertEqual(self.net.model_uploads, {PI: 1, CLOUD: 1}, "a model stored once is not uploaded again")

    def test_no_server_answers_the_scan_stays_kept(self):
        self.net.down.update({PI, CLOUD})
        self.scan()
        self.assertEqual(len(self.kept()), 1)
        self.assertEqual(self.send(), 1)
        self.assertEqual(len(self.kept()), 1)
        self.assertEqual(self.net.rows, {PI: {}, CLOUD: {}})

    def test_a_saved_scan_leaves_nothing_in_the_outbox(self):
        output = self.scan()
        self.assertIn("SUCCESS", output)
        self.only_row(PI)
        self.only_row(CLOUD)
        self.assertEqual(self.kept(), {})

    def test_a_scan_still_waiting_for_its_model_is_on_disk_and_left_alone(self):
        # Tripo is slower than the time limit: the photos are uploaded, the rows wait for the model.
        # Ctrl+C or a power cut now must not lose the scan: it is already on the Pi's disk, with the
        # paid Tripo task. A second sender (--send-outbox) leaves it to the scanner that is saving it.
        gate = threading.Event()
        self.gates.append(gate)
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            output = self.scan(tripo(gate))
        self.assertIn("will be added together with the model", output)
        kept = self.kept()
        self.assertEqual(len(kept), 1)
        (scan_id, folder), = kept.items()
        with open(os.path.join(folder, "scan.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["tripo_task_id"], TASK)
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.net.rows, {PI: {}, CLOUD: {}}, "a scan in progress is not sent by anyone else")

        # What a power cut would leave: a copy of the folder (no lock held). The next start saves it
        # with the Tripo task, so the app can still fetch the paid model.
        crashed = tempfile.mkdtemp(prefix="outbox-crashed-")
        self.addCleanup(shutil.rmtree, crashed, True)
        shutil.copytree(folder, os.path.join(crashed, scan_id))
        os.remove(os.path.join(crashed, scan_id, ".lock"))
        with mock.patch.object(ts, "OUTBOX_DIR", crashed):
            self.assertEqual(self.send(), 0)
        row = self.only_row(PI)
        self.assertEqual((row["tripo_task_id"], row["status"]), (TASK, "pending"))

        # The scanner itself goes on: the model arrives, the rows already exist (same id), nothing doubles.
        gate.set()
        for job in ts.LATE_SAVES:
            job.join(10)
        self.assertEqual(self.kept(), {})
        self.only_row(PI)
        self.only_row(CLOUD)

    def test_a_stored_model_is_remembered_in_the_kept_scan(self):
        # r5-30: the model reached both servers but no row did (HTTP 500): the model links go into
        # scan.json, so the next attempt does not upload (and pay storage for) the model again.
        self.net.down.update({PI, CLOUD})
        self.scan()
        self.net.down.clear()
        self.net.row_error = {PI: (500, {"message": "boom"}), CLOUD: (500, {"message": "boom"})}
        self.assertEqual(self.send(), 1, "no server has the row: the scan still waits")
        (scan_id, folder), = self.kept().items()
        with open(os.path.join(folder, "scan.json"), encoding="utf-8") as f:
            models = json.load(f)["models"]
        self.assertEqual(set(models), {PI, CLOUD})
        self.assertEqual(self.net.model_uploads, {PI: 1, CLOUD: 1})
        self.net.row_error = {}
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.kept(), {})
        self.assertEqual(self.net.model_uploads, {PI: 1, CLOUD: 1}, "the model is not uploaded again")
        self.assertEqual(self.only_row(PI)["model_url"], models[PI])

    def test_a_folder_with_only_a_lock_file_is_cleaned_up_not_counted(self):
        # r5-30: the scanner that saved the scan removed it between the listing and the lock
        folder = os.path.join(self.outbox, "20261205_101010_abcdef")
        os.makedirs(folder)
        open(os.path.join(folder, ".lock"), "w").close()
        with mock.patch.object(ts, "kept_scans", lambda: ["20261205_101010_abcdef"]):
            self.assertEqual(self.send(), 0)
        self.assertFalse(os.path.exists(folder))
        self.assertNotIn("not saved on any server yet", self.out.getvalue())

    def test_only_a_duplicate_key_409_counts_as_already_saved(self):
        # r5-30: HTTP 409 with another code (23503: a foreign key) is a real failure, not "already there"
        args = ("Raspberry Pi", PI, "pi-key", "20261205_101010_abcdef", "artifact-1", b"jpg", [b"photo"], None, None,
                dict(GEMINI_OK))
        self.net.row_error = {PI: (409, {"code": "23503", "message": "violates foreign key constraint"})}
        with contextlib.redirect_stdout(self.out), self.assertRaisesRegex(RuntimeError, "HTTP 409"):
            ts.save_to_server(*args)
        self.net.row_error = {PI: (409, {"code": "23505", "message": "duplicate key value"})}
        with contextlib.redirect_stdout(self.out):
            self.assertIn("already there", ts.save_to_server(*args))

    def test_the_send_outbox_command(self):
        # ./venv/bin/python turntable_scan.py --send-outbox: exit code 1 while scans wait, 0 when all are saved
        self.net.down.update({PI, CLOUD})
        self.scan()
        with contextlib.redirect_stdout(self.out):
            self.assertEqual(ts.send_outbox_command(), 1)
        self.assertIn(f"Outbox: 1 scan(s) left in {self.outbox}.", self.out.getvalue())
        self.net.down.clear()
        with contextlib.redirect_stdout(self.out):
            self.assertEqual(ts.send_outbox_command(), 0)
        self.assertIn("Outbox: empty, every scan is saved.", self.out.getvalue())
        self.only_row(PI)
        self.only_row(CLOUD)

    def test_the_command_line_option_sends_and_starts_no_scan(self):
        # What the scanner starts in the background: the script as the main program with --send-outbox.
        # It runs from a copy in an empty folder, so its scans/outbox is empty and no real scan is touched.
        folder = tempfile.mkdtemp(prefix="script-copy-")
        self.addCleanup(shutil.rmtree, folder, True)
        script = shutil.copy(ts.__file__, folder)
        no_scan = mock.Mock(side_effect=AssertionError("--send-outbox must not start a scan"))
        with mock.patch.dict(sys.modules, {"withbutton": ts.pipeline}), mock.patch.dict(os.environ), \
                mock.patch("turntable.Turntable", no_scan), mock.patch.object(sys, "argv", [script, "--send-outbox"]), \
                contextlib.redirect_stdout(self.out), self.assertRaises(SystemExit) as done:
            runpy.run_path(script, run_name="__main__")
        self.assertEqual(done.exception.code, 0, self.out.getvalue()[-2000:])
        self.assertIn("Outbox: empty, every scan is saved.", self.out.getvalue())
        no_scan.assert_not_called()

    # The find goes to the app right after Gemini: its row goes in with status 'processing', and the 3D
    # model is added to that row when Tripo delivers it (finish_scan_artifact(), or on the Pi before that
    # migration the Pi's own secret key). The tests above run against servers without either.

    def early(self, *servers):
        """Those servers (default: both) get finish_scan_artifact() (migration 20261208000001)."""
        self.net.finish_rpc.update(servers or (PI, CLOUD))

    def gated(self, glb=GLB):
        """A Tripo stand-in that delivers (glb None: fails) only when the returned gate is set."""
        gate = threading.Event()
        self.gates.append(gate)
        return gate, tripo(gate, glb=glb)

    def late_saves(self):
        with contextlib.redirect_stdout(self.out):
            for job in ts.LATE_SAVES:
                job.join(10)

    def in_app(self, *servers):
        """Waits until those servers (default: both) have the scan's row before its model."""
        deadline = time.monotonic() + 10
        while not all(any(row.get("status") == "processing" for row in list(self.net.rows[base].values()))
                      for base in servers or (PI, CLOUD)):
            self.assertLess(time.monotonic(), deadline, "the find did not go to the app:\n" + self.out.getvalue()[-2000:])
            time.sleep(0.01)

    def pi_keys(self, publishable="pi-key"):
        """The Pi's supabase/.env (server/setup.sh writes it) and its server on 127.0.0.1 taking SECRET."""
        folder = tempfile.mkdtemp(prefix="supabase-env-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, ".env")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"ARCHOAI_PUBLISHABLE_KEY={publishable}\nARCHOAI_SECRET_KEY={SECRET}\n")
        patcher = mock.patch.object(ts, "SUPABASE_ENV", path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.net.local_secret = SECRET

    def test_the_find_is_in_the_app_before_its_3d_model(self):
        self.early()
        gate, make = self.gated()
        view = LineView()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 2.0):
            output = self.scan_with(view, make)
            for base in (PI, CLOUD):
                row = self.only_row(base)
                self.assertEqual((row["status"], row.get("model_url"), row["tripo_task_id"]), ("processing", None, TASK))
                self.assertEqual((row["name"], row["condition"]), (GEMINI_OK["name"], GEMINI_OK["condition"]))
                self.assertEqual(row["image_path"], f"{base}/storage/v1/object/public/artifact-images/scans/"
                                                    f"{row['image_path'].split('/scans/')[1]}")
                self.assertEqual(len(row["photo_urls"]), 6)
            self.assertRegex(output, r"\[\d+ s\] Raspberry Pi: the find is in the app now; its 3D model follows\.")
            self.assertRegex(output, r"\[\d+ s\] Supabase cloud: the find is in the app now; its 3D model follows\.")
            self.assertIn("the find is already in the app, its 3D model is added to it automatically. You can scan the "
                          "next one.", output)
            self.assertNotIn("will be added together with the model", output)
            text, color = view.result()
            self.assertRegex(text, r"^Last scan in the app \(all servers, \d+ s\); 3D model in progress$")
            self.assertEqual(color, ts.RESULT_OK)
            self.assertEqual(len(self.kept()), 1, "the scan is kept until the rows have the model")
            gate.set()
            self.late_saves()
        for base in (PI, CLOUD):
            row = self.only_row(base)
            self.assertEqual((row["status"], row["tripo_task_id"]), ("complete", None))
            self.assertTrue(row["model_url"].startswith(base + "/storage/v1/object/public/models-01/"))
        self.assertEqual(self.net.model_uploads, {PI: 1, CLOUD: 1})
        self.assertEqual(sorted(server for server, *_ in self.net.finishes), sorted([PI, CLOUD]))
        self.assertRegex(view.result()[0], r"^Last scan saved on all servers \(\d+ s\)$")
        self.assertEqual(self.kept(), {})

    def test_a_server_without_the_finish_function_gets_its_row_with_the_model(self):
        # e.g. the cloud project before the migration: its row is written once, with the model, as before.
        self.early(PI)
        gate, make = self.gated()
        view = LineView()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 2.0):
            self.scan_with(view, make)
            self.assertEqual(self.only_row(PI)["status"], "processing")
            self.assertEqual(self.net.rows[CLOUD], {})
            self.assertRegex(view.result()[0], r"^Last scan in the app \(Raspberry Pi, \d+ s\); 3D model in progress$")
            gate.set()
            self.late_saves()
        for base in (PI, CLOUD):
            self.assertEqual(self.only_row(base)["status"], "complete")
        self.assertEqual([server for server, *_ in self.net.finishes], [PI])
        self.assertRegex(view.result()[0], r"^Last scan saved on all servers \(\d+ s\)$")

    def test_without_the_function_the_pi_finishes_its_row_with_its_own_key(self):
        # The Pi before `supabase migration up`: the scanner finishes the Pi's row with the Pi's secret key
        # (supabase/.env), which goes to 127.0.0.1 only. The cloud gets its row with the model, as before.
        self.pi_keys()
        gate, make = self.gated()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 2.0):
            self.scan_with(LineView(), make)
            self.assertEqual(self.only_row(PI)["status"], "processing")
            self.assertEqual(self.net.rows[CLOUD], {})
            gate.set()
            self.late_saves()
        row = self.only_row(PI)
        self.assertEqual((row["status"], row["tripo_task_id"]), ("complete", None))
        self.assertTrue(row["model_url"].startswith(PI + "/storage/v1/object/public/models-01/"))
        self.assertEqual(self.only_row(CLOUD)["status"], "complete")
        with_secret = [url for url, key in self.net.keys if key == SECRET]
        self.assertTrue(with_secret)
        self.assertTrue(all(url.startswith(LOCAL + "/") for url in with_secret), with_secret)
        self.assertNotIn(SECRET, self.out.getvalue())

    def test_the_pi_key_is_used_only_for_the_server_it_belongs_to(self):
        # supabase/.env has another publishable key: PI is not this Pi's own server (e.g. another Pi), so
        # its row is written with the model, as before, and the secret key is not used at all.
        self.pi_keys(publishable="another-pi-key")
        gate, make = self.gated()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            output = self.scan_with(LineView(), make)
            self.assertIn("will be added together with the model", output)
            self.assertEqual(self.net.rows, {PI: {}, CLOUD: {}})
            gate.set()
            self.late_saves()
        self.assertEqual(self.only_row(PI)["status"], "complete")
        self.assertEqual([url for url, key in self.net.keys if key == SECRET], [])

    def test_the_pi_secret_key_never_goes_to_another_machine(self):
        self.pi_keys()
        self.assertEqual(ts.this_pi_secret(PI, "pi-key"), (LOCAL, SECRET))
        self.assertEqual(ts.this_pi_secret("http://raspberrypi.local", "pi-key"), (LOCAL, SECRET))  # default port
        # the port of the server's address: nothing listens on 127.0.0.1:54400 here. No answer tells
        # nothing (it is not "no such server"), and the error text never holds the key.
        with self.assertRaisesRegex(RuntimeError, "does not answer") as caught:
            ts.this_pi_secret("http://10.0.2.228:54400", "pi-key")
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertEqual(self.net.keys[-1][0], "http://127.0.0.1:54400/rest/v1/artifacts")
        self.assertIsNone(ts.this_pi_secret(CLOUD, "pi-key"), "a server on the internet")
        self.assertIsNone(ts.this_pi_secret(PI, "cloud-key"), "another server's key")
        self.net.local_secret = "sb_secret_rotated"  # the server takes another key now
        self.assertIsNone(ts.this_pi_secret(PI, "pi-key"))
        self.net.down.add(PI)
        with self.assertRaises(RuntimeError):
            ts.this_pi_secret(PI, "pi-key")
        with_secret = [url for url, key in self.net.keys if key == SECRET]
        self.assertTrue(with_secret)
        self.assertTrue(all(url.startswith("http://127.0.0.1:") for url in with_secret), with_secret)

    def test_the_pi_key_finish_without_a_model_keeps_the_tripo_task(self):
        self.pi_keys()
        finisher = ts.LocalKeyFinisher(LOCAL, SECRET)
        self.net.rows[PI]["artifact-1"] = {"id": "artifact-1", "status": "processing"}
        self.assertTrue(finisher.finish("artifact-1", None, TASK))
        self.assertEqual(self.net.rows[PI]["artifact-1"], {"id": "artifact-1", "status": "pending", "tripo_task_id": TASK})
        self.assertFalse(finisher.finish("artifact-1", "http://pi.lan:54321/x.glb", None), "nothing is left to finish")
        # A database without that column (before 20261113000001): the row is finished without it.
        self.net.no_task_column = True
        self.net.rows[PI]["artifact-2"] = {"id": "artifact-2", "status": "processing"}
        self.assertTrue(finisher.finish("artifact-2", None, TASK))
        self.assertEqual(self.net.rows[PI]["artifact-2"], {"id": "artifact-2", "status": "pending"})

    def test_a_finish_that_fails_keeps_the_scan_and_the_next_start_adds_the_model(self):
        self.early()
        gate, make = self.gated()
        view = LineView()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            self.scan_with(view, make)
            self.in_app()
            self.net.finish_error = {base: (503, {"message": "upstream connect error"}) for base in (PI, CLOUD)}
            gate.set()
            self.late_saves()
        self.assertIn("ERROR: finish_scan_artifact: HTTP 503", self.out.getvalue())
        self.assertEqual(view.result(), ("Last scan in the app (all servers) WITHOUT its 3D model: it is added at the "
                                         "next start", ts.RESULT_WARN))
        (scan_id, folder), = self.kept().items()
        with open(os.path.join(folder, "scan.json"), encoding="utf-8") as f:
            self.assertEqual(set(json.load(f)["models"]), {PI, CLOUD})
        for base in (PI, CLOUD):
            self.assertEqual(self.only_row(base)["status"], "processing")
        with open(os.path.join(folder, "scan.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["early_rows"], sorted([PI, CLOUD]))
        # A start while the function still fails: the rows exist (same id), but that alone is not
        # "saved": they still wait for their model, so the scan stays.
        self.assertEqual(self.send(), 1)
        self.assertEqual(len(self.kept()), 1)
        for base in (PI, CLOUD):
            self.assertEqual(self.only_row(base)["status"], "processing")
        # The next start of the scanner: the rows get the model stored before, without a second upload.
        self.net.finish_error = {}
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.kept(), {})
        for base in (PI, CLOUD):
            row = self.only_row(base)
            self.assertEqual(row["status"], "complete")
            self.assertTrue(row["model_url"].startswith(base + "/storage/v1/object/public/models-01/"))
        self.assertEqual(self.net.model_uploads, {PI: 1, CLOUD: 1}, "the stored model is not uploaded again")

    def test_a_tripo_failure_after_the_early_row_leaves_it_saved_without_its_model(self):
        self.early()
        gate, make = self.gated(glb=None)  # e.g. Tripo has no credits left
        view = LineView()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            self.scan_with(view, make)
            self.in_app()
            gate.set()
            self.late_saves()
        for base in (PI, CLOUD):
            row = self.only_row(base)
            # pending with the task: the app can still fetch the paid model from Tripo
            self.assertEqual((row["status"], row.get("model_url"), row["tripo_task_id"]), ("pending", None, TASK))
        self.assertEqual(view.result(), ("Last scan saved WITHOUT its 3D model on all servers", ts.RESULT_WARN))
        self.assertEqual(self.kept(), {})

    def test_a_refused_early_row_is_written_with_the_model_instead(self):
        self.early()
        self.net.refuse_rows[PI] = 1  # e.g. the Pi's API restarts just then
        gate, make = self.gated()
        view = LineView()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 2.0):
            output = self.scan_with(view, make)
            self.assertIn("Raspberry Pi: the find could not go to the app before its 3D model (artifacts row: HTTP 503",
                          output)
            self.assertEqual(self.net.rows[PI], {})
            self.assertEqual(self.only_row(CLOUD)["status"], "processing")
            self.assertRegex(view.result()[0], r"^Last scan in the app \(Supabase cloud, \d+ s\); 3D model in progress$")
            gate.set()
            self.late_saves()
        for base in (PI, CLOUD):
            self.assertEqual(self.only_row(base)["status"], "complete")
        self.assertEqual([server for server, *_ in self.net.finishes], [CLOUD])

    def test_an_early_row_with_a_lost_answer_still_gets_its_model(self):
        self.early()
        self.net.lose_row_answer.add(PI)  # the row goes in, its answer is lost
        gate, make = self.gated()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            self.scan_with(LineView(), make)
            self.in_app()
            gate.set()
            self.late_saves()
        row = self.only_row(PI)
        self.assertEqual(row["status"], "complete")
        self.assertTrue(row["model_url"].startswith(PI))
        self.assertEqual(self.net.model_uploads, {PI: 1, CLOUD: 1})
        self.assertEqual(self.kept(), {})

    def test_a_find_in_the_app_waiting_for_its_model_is_on_disk_and_left_alone(self):
        self.early()
        gate, make = self.gated()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 2.0):
            output = self.scan(make)
        self.assertIn("the find is already in the app", output)
        (scan_id, folder), = self.kept().items()
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.net.finishes, [], "a scan in progress is not finished by anyone else")

        # What a power cut would leave: a copy of the folder (no lock held), without the model. The next
        # start finishes the rows with the Tripo task, so the app can still fetch the paid model.
        crashed = tempfile.mkdtemp(prefix="outbox-crashed-")
        self.addCleanup(shutil.rmtree, crashed, True)
        shutil.copytree(folder, os.path.join(crashed, scan_id))
        os.remove(os.path.join(crashed, scan_id, ".lock"))
        with mock.patch.object(ts, "OUTBOX_DIR", crashed):
            self.assertEqual(self.send(), 0)
        for base in (PI, CLOUD):
            row = self.only_row(base)
            self.assertEqual((row["status"], row["tripo_task_id"], row.get("model_url")), ("pending", TASK, None))

        # The scanner itself goes on here: the rows are finished already, nothing doubles.
        gate.set()
        self.late_saves()
        self.assertEqual(self.kept(), {})
        self.only_row(PI)
        self.only_row(CLOUD)

    def test_a_kept_scan_is_not_dropped_while_the_finish_function_cannot_be_reached(self):
        # The probe of finish_scan_artifact() fails (no answer, or an error instead of the function's
        # answer): that must not count as "this server cannot finish rows", which would drop the scan
        # with its row still waiting for the model.
        self.early()
        gate, make = self.gated()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            self.scan_with(LineView(), make)
            self.in_app()
            self.net.finish_error = {base: (502, {"message": "bad gateway"}) for base in (PI, CLOUD)}
            gate.set()
            self.late_saves()
        real_post = self.net.post

        def no_answer(url, **kwargs):
            if url.endswith(FINISH):
                raise ts.requests.ConnectionError("connection reset")
            return real_post(url, **kwargs)

        with mock.patch.object(ts.requests, "post", no_answer):
            self.assertEqual(self.send(), 1)
        self.assertEqual(self.send(), 1)  # the probe answers 502
        self.assertEqual(len(self.kept()), 1)
        for base in (PI, CLOUD):
            self.assertEqual(self.only_row(base)["status"], "processing")
        self.net.finish_error = {}
        self.assertEqual(self.send(), 0)
        for base in (PI, CLOUD):
            self.assertEqual(self.only_row(base)["status"], "complete")

    def test_a_finish_function_that_errors_during_the_scan_gets_the_row_with_the_model(self):
        # The Pi's function answers with an error when the scan asks: whether the Pi could finish a row is
        # not known, so its row is written once, with the model (as before the migration).
        self.early()
        self.net.finish_error = {PI: (502, {"message": "bad gateway"})}
        gate, make = self.gated()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            output = self.scan_with(LineView(), make)
            self.in_app(CLOUD)
            self.assertIn("Raspberry Pi: the find goes to the app together with its 3D model (finish_scan_artifact: "
                          "HTTP 502", output)
            self.assertEqual(self.net.rows[PI], {})
            gate.set()
            self.late_saves()
        for base in (PI, CLOUD):
            self.assertEqual(self.only_row(base)["status"], "complete")
        self.assertEqual([server for server, *_ in self.net.finishes], [CLOUD])
        self.assertEqual(self.kept(), {})

    def test_a_row_one_server_could_not_finish_keeps_the_scan_until_it_has_its_model(self):
        # The Pi's row gets its model, the cloud's finish fails: the scan is saved on the Pi, but it stays
        # kept until the cloud's row has the model too (the next start does that).
        self.early()
        gate, make = self.gated()
        view = LineView()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            self.scan_with(view, make)
            self.in_app()
            self.net.finish_error = {CLOUD: (503, {"message": "upstream connect error"})}
            gate.set()
            self.late_saves()
        self.assertEqual(self.only_row(PI)["status"], "complete")
        self.assertEqual(self.only_row(CLOUD)["status"], "processing")
        text, color = view.result()
        self.assertRegex(text, r"^Last scan saved on Raspberry Pi \(\d+ s\); Supabase cloud: 3D model added at the next "
                               r"start$")
        self.assertEqual(color, ts.RESULT_WARN)
        (scan_id, folder), = self.kept().items()
        with open(os.path.join(folder, "scan.json"), encoding="utf-8") as f:
            state = json.load(f)
        self.assertEqual(state["early_rows"], [CLOUD])
        self.assertEqual(set(state["models"]), {PI, CLOUD})
        # The next start, while the cloud still fails: the scan stays.
        self.assertEqual(self.send(), 1)
        self.assertIn("On Supabase cloud the find is in the app WITHOUT its 3D model", self.out.getvalue())
        # Then the cloud works again: its row gets the model stored before; the Pi's row is left alone.
        self.net.finish_error = {}
        asked = len(self.net.keys)
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.kept(), {})
        row = self.only_row(CLOUD)
        self.assertEqual((row["status"], row["model_url"]), ("complete", state["models"][CLOUD]))
        self.assertEqual(self.net.model_uploads, {PI: 1, CLOUD: 1})
        self.assertNotIn(PI + FINISH, [url for url, _ in self.net.keys[asked:]], "the Pi's row was finished already")

    def test_an_early_row_whose_answer_was_lost_is_finished_after_a_power_cut(self):
        # The server stored the early row but its answer was lost; the power goes before the model comes.
        # The kept copy knows that row may be there (it is recorded before the row is sent), so the next
        # start finishes it instead of taking "the id exists" for a saved scan.
        self.early()
        self.net.lose_row_answer.add(PI)
        gate, make = self.gated()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            self.scan_with(LineView(), make)
        self.in_app()
        (scan_id, folder), = self.kept().items()
        crashed = tempfile.mkdtemp(prefix="outbox-crashed-")
        self.addCleanup(shutil.rmtree, crashed, True)
        shutil.copytree(folder, os.path.join(crashed, scan_id))
        os.remove(os.path.join(crashed, scan_id, ".lock"))
        with open(os.path.join(crashed, scan_id, "scan.json"), encoding="utf-8") as f:
            self.assertIn(PI, json.load(f)["early_rows"])
        with mock.patch.object(ts, "OUTBOX_DIR", crashed):
            self.assertEqual(self.send(), 0)
        for base in (PI, CLOUD):
            row = self.only_row(base)
            self.assertEqual((row["status"], row["tripo_task_id"]), ("pending", TASK))
        gate.set()
        self.late_saves()

    def test_a_model_link_the_function_does_not_take_leaves_the_row_with_the_tripo_task(self):
        # The model went to a bucket the function does not take (SUPABASE_MODEL_BUCKET_NAME set to another
        # one): the row is finished without the model, with the Tripo task, instead of staying 'processing'.
        self.early()
        self.net.model_bucket = "models"
        gate, make = self.gated()
        view = LineView()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            self.scan_with(view, make)
            self.in_app()
            gate.set()
            self.late_saves()
        for base in (PI, CLOUD):
            row = self.only_row(base)
            self.assertEqual((row["status"], row.get("model_url"), row["tripo_task_id"]), ("pending", None, TASK))
        self.assertIn("WARNING: finish_scan_artifact does not take the model link", self.out.getvalue())
        self.assertEqual(view.result(), ("Last scan saved WITHOUT its 3D model on all servers", ts.RESULT_WARN))
        self.assertEqual(self.kept(), {})

    def test_an_early_row_the_server_refused_leaves_no_row_waiting_for_its_model(self):
        # The cloud refuses every row (here its row-level security): no row of the scan is there, so none
        # waits for a model, and the scan the Pi saved leaves the outbox as before (the replicator copies it).
        self.early()
        refused = (403, {"code": "42501", "details": None, "hint": None,
                         "message": 'new row violates row-level security policy for table "artifacts"'})
        self.net.row_error[CLOUD] = refused
        gate, make = self.gated()
        view = LineView()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            output = self.scan_with(view, make)
            self.in_app(PI)
            self.assertIn("Supabase cloud: the find could not go to the app before its 3D model (artifacts row: "
                          "HTTP 403", output)
            gate.set()
            self.late_saves()
        self.assertIn("Supabase cloud: ERROR: artifacts row: HTTP 403", self.out.getvalue())
        self.assertEqual(self.only_row(PI)["status"], "complete")
        self.assertEqual(self.net.rows[CLOUD], {})
        self.assertRegex(view.result()[0], r"^Last scan saved on Raspberry Pi \(\d+ s\)$")
        self.assertEqual(self.kept(), {}, "a refused row was taken for a row waiting for its model")

    def test_only_an_answer_in_the_4xx_range_is_a_refused_row(self):
        row = {"id": "a1", "name": "x"}
        for status, refused in ((400, True), (401, True), (403, True), (409, True), (413, True),
                                (500, False), (502, False), (503, False), (504, False)):
            self.net.row_error[PI] = (status, {"code": "23503" if status == 409 else "XX000", "message": "no"})
            with self.assertRaises(RuntimeError) as caught:
                ts.insert_row(PI, "pi-key", dict(row))
            self.assertEqual(isinstance(caught.exception, ts.RowRefused), refused, status)

    def test_a_row_that_may_wait_for_its_model_keeps_the_scan_while_the_server_cannot_finish_it(self):
        # The Pi (no finish function, its own key) stored the early row but the answer was lost; when the
        # model comes the Pi's server no longer takes that key (rotated): the row cannot be finished, so the
        # save fails and the scan stays kept, instead of counting the existing row as saved.
        self.pi_keys()
        self.net.lose_row_answer.add(PI)
        gate, make = self.gated()
        view = LineView()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 0.5):
            self.scan_with(view, make)
            self.in_app(PI)
            self.net.local_secret = "sb_secret_ROTATED_0123456789"
            gate.set()
            self.late_saves()
        self.assertIn("Raspberry Pi: ERROR: its row of this scan may still wait for its 3D model, and the server no "
                      "longer lets the scanner finish rows", self.out.getvalue())
        self.assertEqual(self.only_row(PI)["status"], "processing")
        self.assertEqual(self.only_row(CLOUD)["status"], "complete")
        text, color = view.result()
        self.assertRegex(text, r"^Last scan saved on Supabase cloud \(\d+ s\); Raspberry Pi: 3D model added at the "
                               r"next start$")
        self.assertEqual(color, ts.RESULT_WARN)
        (scan_id, folder), = self.kept().items()
        with open(os.path.join(folder, "scan.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["early_rows"], [PI])
        self.assertEqual(self.send(), 1)  # the next start, the key still refused: the scan stays
        self.assertEqual(len(self.kept()), 1)
        self.net.local_secret = SECRET  # supabase/.env and the server agree again
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.kept(), {})
        row = self.only_row(PI)
        self.assertEqual((row["status"], row["tripo_task_id"]), ("complete", None))
        self.assertTrue(row["model_url"].startswith(PI + "/storage/v1/object/public/models-01/"))
        self.assertEqual(self.net.model_uploads, {PI: 1, CLOUD: 1})

    def test_the_result_names_a_server_whose_row_waits_although_its_answer_was_lost(self):
        # The cloud stored the early row but its answer was lost (so the scan never heard "in the app"
        # from it), then finishing it fails: the window and the terminal still say that the find may be
        # in the app there without its model, and that the kept scan finishes that row.
        self.early()
        self.net.lose_row_answer.add(CLOUD)
        gate, make = self.gated()
        view = LineView()

        def release():  # once both rows are there, the cloud's finish fails and Tripo delivers
            deadline = time.monotonic() + 10
            while (time.monotonic() < deadline and
                   not all(any(r.get("status") == "processing" for r in list(self.net.rows[b].values()))
                           for b in (PI, CLOUD))):
                time.sleep(0.01)
            self.net.finish_error = {CLOUD: (503, {"message": "upstream connect error"})}
            gate.set()

        threading.Thread(target=release, daemon=True).start()
        with mock.patch.object(ts, "SCAN_TIME_LIMIT", 20.0):
            output = self.scan_with(view, make)
        (scan_id, folder), = self.kept().items()
        self.assertIn("Scan saved on Raspberry Pi only (the other server: see its error above)", output)
        self.assertIn(f"On Supabase cloud the find may already be in the app WITHOUT its 3D model: the scan stays in "
                      f"scans/outbox/{scan_id} and finishes that row at the next start.", output)
        text, color = view.result()
        self.assertRegex(text, r"^Last scan saved on Raspberry Pi \(\d+ s\); Supabase cloud: 3D model added at the "
                               r"next start$")
        self.assertEqual(color, ts.RESULT_WARN)
        self.net.finish_error = {}
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.only_row(CLOUD)["status"], "complete")
        self.assertEqual(self.kept(), {})

    @unittest.skipUnless(os.path.isfile(MIGRATION), "supabase/migrations is not next to scripts/")
    def test_the_fake_server_takes_the_model_links_the_migration_takes(self):
        with open(MIGRATION, encoding="utf-8") as f:
            self.assertIn(MODEL_LINK.replace("^", "'^", 1).replace("$", "$'", 1), f.read())

    def test_the_pi_secret_key_goes_past_any_proxy_of_the_environment(self):
        # HTTP_PROXY and the like apply to 127.0.0.1 too unless NO_PROXY lists it: the requests with the
        # Pi's secret key must not follow them. A real server on 127.0.0.1, real requests calls.
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def answer(self, body):
                seen.append((self.command, self.path, self.headers.get("apikey")))
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.answer("[]")

            def do_PATCH(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.answer('[{"id": "artifact-1"}]')

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        self.pi_keys()
        dead = "http://127.0.0.1:9"  # nothing listens there: a request through it fails
        proxy_env = {name: dead for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY",
                                             "all_proxy")}
        proxy_env.update(NO_PROXY="", no_proxy="")
        with mock.patch.dict(os.environ, proxy_env), mock.patch.object(ts.requests, "get", REAL_GET), \
                mock.patch.object(ts.requests, "patch", REAL_PATCH):
            with self.assertRaises(ts.requests.RequestException):  # the proxy is really there for others
                REAL_GET(f"http://127.0.0.1:{port}/rest/v1/artifacts", timeout=5)
            local = ts.this_pi_secret(f"http://pi.lan:{port}", "pi-key")
            self.assertEqual(local, (f"http://127.0.0.1:{port}", SECRET))
            self.assertTrue(ts.LocalKeyFinisher(*local).finish("artifact-1", None, TASK))
        self.assertEqual([(method, key) for method, _, key in seen], [("GET", SECRET), ("PATCH", SECRET)])


if __name__ == "__main__":
    unittest.main()
