"""A turntable scan that no server takes is kept on the Pi and saved later, exactly once (failover-5).

turntable_scan.scan() runs for real; the camera, the turntable, DeepCrack, Gemini and Tripo are
stand-ins, and requests.post / store_model are a fake network with two servers (the Raspberry Pi and
the cloud) that can be down, flap, or store a row and lose the answer. The outbox is a temporary
folder. No hardware, network or paid API.

Run from scripts/scripts:  python -m pytest tests/test_turntable_outbox.py -v
"""
import contextlib
import io
import json
import os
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

PI = "http://pi.lan:54321"
CLOUD = "https://abcdefghijklmnopqrst.supabase.co"
SERVERS = [("Raspberry Pi", PI, "pi-key"), ("Supabase cloud", CLOUD, "cloud-key")]
GLB = b"glTF" + b"\0" * 60
TASK = "task-paid-123"
GEMINI_OK = {"name": "Terracotta vessel fragment", "type": "Domestic", "material": "Terracotta", "era": "Iron Age",
             "purpose": "Storage", "condition": "Fragmentary surface wear", "crack_percentage": 12.5}


class FakeResponse:
    def __init__(self, status, payload=None):
        self.status_code = status
        self.text = "" if payload is None else json.dumps(payload)


class Network:
    """The two servers. Storage answers like Supabase Storage (a path that exists: "Duplicate"), the
    artifacts table like PostgREST (an id that exists: 409, code 23505)."""

    def __init__(self):
        self.down = set()  # servers that refuse every connection
        self.flap_after = {}  # server -> the connection drops once it holds this many files
        self.lose_row_answer = set()  # servers that store the next row but whose answer is lost
        self.files = {PI: {}, CLOUD: {}}
        self.rows = {PI: {}, CLOUD: {}}
        self.model_uploads = {PI: 0, CLOUD: 0}
        self.row_error = {}  # server -> (status, payload): the answer to every artifacts row

    def _check(self, base):
        if base in self.down:
            raise ts.requests.ConnectionError(f"{base}: connection refused")
        if base in self.flap_after and len(self.files[base]) >= self.flap_after[base]:
            raise ts.requests.ConnectionError(f"{base}: network flap")

    def post(self, url, headers=None, data=None, json=None, timeout=None):  # json: the name requests uses
        base = PI if url.startswith(PI) else CLOUD
        self._check(base)
        if "/storage/v1/object/" in url:
            path = url.split("/storage/v1/object/", 1)[1]
            if path in self.files[base]:
                return FakeResponse(400, {"statusCode": "409", "error": "Duplicate",
                                          "message": "The resource already exists"})
            self.files[base][path] = data
            return FakeResponse(200, {"Key": path})
        assert url == f"{base}/rest/v1/artifacts", url
        if base in self.row_error:
            return FakeResponse(*self.row_error[base])
        if json["id"] in self.rows[base]:
            return FakeResponse(409, {"code": "23505", "details": f"Key (id)=({json['id']}) already exists.",
                                      "message": 'duplicate key value violates unique constraint "artifacts_pkey"'})
        self.rows[base][json["id"]] = dict(json)
        if base in self.lose_row_answer:
            self.lose_row_answer.discard(base)
            raise ts.requests.ConnectionError(f"{base}: connection reset (the row was stored)")
        return FakeResponse(201)

    def store_model(self, glb, base_url, key, **kwargs):
        try:
            self._check(base_url)
        except ts.requests.ConnectionError:
            return None  # store_model reports a failed upload as None
        self.model_uploads[base_url] += 1
        path = f"models-0/artifact_model_{self.model_uploads[base_url]}.glb"
        self.files[base_url][path] = glb
        return types.SimpleNamespace(url=f"{base_url}/storage/v1/object/public/{path}")

    def probe(self, server, timeout=None):
        return server.url not in self.down


class FakeView:
    def __init__(self):
        self.shots = 0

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
    """make_3d_model stand-in: creates the task at once, delivers the model when gate is set."""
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
            self.assertTrue(row["model_url"].startswith(base + "/storage/v1/object/public/models-0/"))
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


if __name__ == "__main__":
    unittest.main()
