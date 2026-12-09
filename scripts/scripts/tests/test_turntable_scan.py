"""Unit tests for turntable_scan.py without hardware, network or AI: saving a scan on one server
(save_to_server) and the photos sent to Tripo (tripo_views, make_3d_model).

withbutton.py loads torch, the DeepCrack weights and the Gemini client when it is imported, so a
stand-in with the names turntable_scan.py reads takes its place. The fake server answers like
PostgREST does for the artifacts table of supabase/migrations.

Run from scripts/scripts:  python -m unittest discover -s tests -v
"""
import contextlib
import importlib
import io
import json
import math
import os
os.environ["SCAN_WHITE_CARD"] = "/nonexistent/white_balance.json"  # tests never use the Pi's own calibration
import struct
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import serial  # turntable_scan imports turntable.py, which needs pyserial
except ImportError:  # pyserial missing: skip instead of failing the whole suite
    serial = None


def load_turntable_scan():
    """turntable_scan with a stand-in for withbutton.py. sys.modules and the environment (the module
    sets ARCHOAI_LANG=en) are restored afterwards; the returned module keeps working."""
    pipeline = types.ModuleType("withbutton")
    pipeline.__dict__.update(
        SUPABASE_URL="http://pi.lan:54321", SUPABASE_KEY="sb_publishable_test", BUCKET_NAME="artifact-images",
        MODEL_BUCKET_NAME="3d1", CAMERA_INDEX=0, TRIPO_API_KEY="tsk_test",
        TRIPO_VIEW_ORDER=("front", "left", "back", "right"), TRIPO_NO_FALLBACK_CODES=(2, 1002, 2010),
        TRIPO_WAIT_TIMEOUT_SECONDS=5, print_tripo_progress=lambda progress, status: None)
    saved = {name: sys.modules.get(name) for name in ("withbutton", "turntable_scan")}
    sys.modules["withbutton"] = pipeline
    sys.modules.pop("turntable_scan", None)
    try:
        with mock.patch.dict(os.environ, {"SCAN_STEPS": "6"}):
            return importlib.import_module("turntable_scan")
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


ts = load_turntable_scan() if serial is not None else None

# public.artifacts after every migration in supabase/migrations
ARTIFACT_COLUMNS = {
    "id", "name", "image_path", "model_url", "local_model_path", "created_at", "status", "type", "material",
    "era", "purpose", "condition", "crack_percentage", "updated_at", "tripo_task_id", "model_file_id",
    "photo_urls", "length_mm", "width_mm", "height_mm",
}
SIZES = {"length_mm": 120.0, "width_mm": 80.0, "height_mm": 95.0}
GEMINI_OK = {"name": "Terracotta vessel fragment", "type": "Domestic", "material": "Terracotta",
             "era": "Iron Age", "purpose": "Storage", "condition": "Fragmentary surface wear",
             "crack_percentage": 12.5}


class FakeResponse:
    def __init__(self, status, payload=None):
        self.status_code = status
        self.text = "" if payload is None else json.dumps(payload)


def refused(code, message):
    return FakeResponse(400, {"code": code, "details": None, "hint": None, "message": message})


class FakeServer:
    """Storage uploads succeed; an insert into artifacts is refused like PostgREST refuses it: an
    unknown column (PGRST204), no name (artifacts.name is NOT NULL, no default: 23502) or a size
    outside artifacts_dimensions_range_check (23514)."""

    def __init__(self):
        self.rows, self.uploads = [], []

    def post(self, url, headers=None, data=None, json=None, timeout=None):  # json: the name requests uses
        if "/storage/v1/object/" in url:
            self.uploads.append(url)
            return FakeResponse(200, {"Key": url.rsplit("/object/", 1)[1]})
        assert url.endswith("/rest/v1/artifacts"), url
        row = json
        unknown = sorted(set(row) - ARTIFACT_COLUMNS)
        if unknown:
            return refused("PGRST204", f"Could not find the '{unknown[0]}' column of 'artifacts' in the schema cache")
        if row.get("name") is None:
            return refused("23502", 'null value in column "name" of relation "artifacts" violates not-null constraint')
        if not all(row.get(column) is None or 0 < row[column] < 5000 for column in SIZES):
            return refused("23514", 'new row for relation "artifacts" violates check constraint '
                                    '"artifacts_dimensions_range_check"')
        self.rows.append(dict(row))
        return FakeResponse(201)


@unittest.skipIf(ts is None, "pyserial is not installed")
class SaveToServerTests(unittest.TestCase):
    """One unexpected value in the row must not lose the scan: the photos (and a paid 3D model) are
    uploaded before the row is written, and the same row goes to both servers."""

    def setUp(self):
        self.server = FakeServer()
        patcher = mock.patch.object(ts.requests, "post", self.server.post)
        patcher.start()
        self.addCleanup(patcher.stop)

    def save(self, info, sizes=SIZES):
        with contextlib.redirect_stdout(io.StringIO()):
            return ts.save_to_server("Raspberry Pi", "http://pi.lan:54321", "sb_publishable_test", "20261204-120000",
                                     "6f1c2d3e-0000-4000-8000-000000000001", b"JPEG-analyzed", [b"J0", b"J1"],
                                     None, None, info, dict(sizes))

    def test_analysed_scan_is_saved(self):
        line = self.save(dict(GEMINI_OK))
        self.assertIn("2 photos and size", line)
        self.assertEqual(len(self.server.rows), 1)
        row = self.server.rows[0]
        self.assertEqual({k: row[k] for k in GEMINI_OK}, GEMINI_OK)
        self.assertEqual((row["height_mm"], row["status"], len(row["photo_urls"])), (95.0, "pending", 2))

    def test_extra_keys_in_the_gemini_answer_do_not_lose_the_scan(self):
        # static-1: Gemini's JSON mode has no schema, any key can come back
        for extra in ({"dimensions": "120 x 80 x 95 mm"}, {"notes": "glazed rim"}, {"confidence": 0.8},
                      {"model_url": "https://example.org/made-up.glb"}):
            with self.subTest(extra=extra):
                self.server.rows.clear()
                self.save(dict(GEMINI_OK, **extra))
                self.assertEqual(len(self.server.rows), 1)
                row = self.server.rows[0]
                self.assertEqual((row["name"], row["height_mm"]), (GEMINI_OK["name"], 95.0))
                self.assertFalse(set(extra) & set(row), "Gemini's extra key must not reach the row")

    def test_answer_without_a_name_is_saved_with_a_default_name(self):
        nameless = {k: v for k, v in GEMINI_OK.items() if k != "name"}
        for label, info in (("null name", dict(GEMINI_OK, name=None)), ("no name", nameless),
                            ("blank name", dict(GEMINI_OK, name="  "))):
            with self.subTest(label):
                self.server.rows.clear()
                self.save(info)
                self.assertEqual(len(self.server.rows), 1)
                self.assertEqual(self.server.rows[0]["name"], "Unnamed artifact")

    def test_size_the_database_refuses_is_left_out_and_the_row_is_saved(self):
        # supabase-4: a flat sherd's height rounded to 0.0 mm is outside artifacts_dimensions_range_check
        views = ts.scan_views.ScanViews(photos=[], tripo=[], crack_input=b"", dimensions=(81.2, 60.4, 0.0))
        line = self.save(dict(GEMINI_OK), views.row_fields())
        self.assertEqual(len(self.server.rows), 1)
        row = self.server.rows[0]
        self.assertEqual((row["length_mm"], row["width_mm"], row.get("height_mm")), (81.2, 60.4, None))
        self.assertEqual(row["name"], GEMINI_OK["name"])
        self.assertNotIn("and size", line)

    def save_with_model(self, model, stored_url=None):
        """save_to_server with the scan's model step: model() gives (glb or None, task id) like the scan's
        Tripo wait; store_model answers stored_url (None: the upload failed)."""
        stored = types.SimpleNamespace(url=stored_url) if stored_url else None
        with mock.patch.object(ts, "store_model", lambda *args, **kwargs: stored), \
                contextlib.redirect_stdout(io.StringIO()):
            return ts.save_to_server("Raspberry Pi", "http://pi.lan:54321", "sb_publishable_test", "20261204-120000",
                                     "6f1c2d3e-0000-4000-8000-000000000001", b"JPEG-analyzed", [b"J0", b"J1"],
                                     model, None, dict(GEMINI_OK), dict(SIZES))

    def test_a_paid_model_that_did_not_reach_the_server_keeps_its_tripo_task(self):
        # failover-11: Tripo made (and billed) the model, but the download or the upload failed. The app
        # fetches a model again only through artifacts.tripo_task_id, so the row must carry it.
        for label, model, stored_url in (("download failed", lambda: (None, "task-paid-123"), None),
                                         ("upload failed", lambda: (b"glTF-model", "task-paid-123"), None)):
            with self.subTest(label):
                self.server.rows.clear()
                self.save_with_model(model, stored_url)
                row = self.server.rows[0]
                self.assertEqual(row.get("tripo_task_id"), "task-paid-123")
                self.assertEqual((row["status"], row.get("model_url")), ("pending", None))

    def test_a_stored_model_needs_no_tripo_task_in_the_row(self):
        url = "http://pi.lan:54321/storage/v1/object/public/models-0/artifact_model_1.glb"
        self.save_with_model(lambda: (b"glTF-model", "task-paid-123"), url)
        row = self.server.rows[0]
        self.assertEqual((row["model_url"], row["status"]), (url, "complete"))
        self.assertNotIn("tripo_task_id", row)

    def test_a_project_without_the_tripo_task_column_still_gets_the_row(self):
        old_columns = ARTIFACT_COLUMNS - {"tripo_task_id"}
        with mock.patch(f"{__name__}.ARTIFACT_COLUMNS", old_columns):
            line = self.save_with_model(lambda: (None, "task-paid-123"))
        self.assertEqual(len(self.server.rows), 1)
        self.assertNotIn("tripo_task_id", self.server.rows[0])
        self.assertIn("without columns tripo_task_id", line)


class RecordingTripo:
    """Stands in for TripoClient. The token of an uploaded photo is its content, e.g. "a240"."""

    def __init__(self):
        self.sent = None

    def upload_image(self, data, name, mime):
        return data.decode()

    def create_multiview_to_model(self, views):
        self.sent = dict(views)
        return "task-1"

    def wait_for_task(self, task_id, timeout=None, on_progress=None):
        return types.SimpleNamespace(model_url="https://tripo.example/model.glb")

    def download(self, url):
        return b"glTF" + b"\0" * 16


@unittest.skipIf(ts is None, "pyserial is not installed")
class TripoViewTests(unittest.TestCase):
    """static-6: every photo must reach Tripo under the name of the view it was picked for."""

    def sent(self, views):
        """What make_3d_model hands to Tripo's multiview call: {view name: token}."""
        tripo = RecordingTripo()
        with mock.patch.object(ts, "TripoClient", types.SimpleNamespace(from_env=lambda: tripo)), \
                contextlib.redirect_stdout(io.StringIO()):
            glb, task_id = ts.make_3d_model(views)
        self.assertEqual(task_id, "task-1")
        self.assertIsNotNone(glb)
        return tripo.sent

    def test_photos_of_one_turn_are_named_after_their_nearest_view(self):
        # SCAN_STEPS is a setting (default 6); with 2 or 3 photos two views pick the same photo
        for steps, expected in ((6, {"front": "a0", "left": "a60", "back": "a180", "right": "a240"}),
                                (4, {"front": "a0", "left": "a90", "back": "a180", "right": "a270"}),
                                (3, {"front": "a0", "left": "a120", "right": "a240"}),
                                (2, {"front": "a0", "back": "a180"})):
            with self.subTest(steps=steps):
                photos = [f"a{round(i * 360 / steps)}".encode() for i in range(steps)]
                with mock.patch.object(ts, "STEP_DEGREES", 360 / steps):
                    views = ts.tripo_views(photos)
                self.assertEqual(self.sent(views), expected)

    def test_default_six_photos_give_tripo_exact_front_left_back_right(self):
        # 6 photos 60 degrees apart sent the 60 and 300 degree photos as "left" / "right" (crooked
        # models); the default angles hold all four Tripo views exactly
        with mock.patch.dict(os.environ, {"SCAN_ANGLES": "", "SCAN_STEPS": ""}):
            angles = ts.scan_angles()
        self.assertEqual(angles, [0, 90, 135, 180, 270, 315])
        photos = [f"a{a}".encode() for a in angles]
        with mock.patch.object(ts, "SCAN_ANGLES", angles), mock.patch.object(ts, "SCAN_STEPS", 6), \
                mock.patch.object(ts, "STEP_DEGREES", 60.0):
            views = ts.tripo_views(photos)
            names = [ts.angle_name(i) for i in range(6)]

            class Table:
                steps_per_turn = 200
            moves = ts.turn_moves(Table())
        self.assertEqual(self.sent(views), {"front": "a0", "left": "a90", "back": "a180", "right": "a270"})
        self.assertEqual(names, ["angle_000.jpg", "angle_090.jpg", "angle_135.jpg", "angle_180.jpg",
                                 "angle_270.jpg", "angle_315.jpg"])
        self.assertEqual(moves, [90.0, 45.0, 45.0, 90.0, 45.0, 45.0])
        self.assertAlmostEqual(sum(moves), 360.0)

    def test_servers_on_this_network(self):
        for url, local in (("http://10.0.2.228:54321", True), ("http://172.20.10.3:54321", True),
                           ("http://127.0.0.1:54331", True), ("http://localhost:54321", True),
                           ("http://raspberrypi.local:54321", True), ("http://pi.lan:54321", True),
                           ("https://wvhdhfddtusppjmsgmvn.supabase.co", False), ("http://8.8.8.8", False)):
            with self.subTest(url=url):
                self.assertEqual(ts.on_this_network(url), local)

    def test_a_far_upload_waits_for_the_urgent_ones(self):
        # the cloud copy of the last scan must not take the slow Wi-Fi from Tripo and Gemini
        import threading
        gate, order = ts.UplinkGate(), []
        started = threading.Event()

        def far_copy():
            started.set()
            gate.wait_idle(5)
            order.append("cloud")
        with gate.urgent():
            worker = threading.Thread(target=far_copy)
            worker.start()
            started.wait(2)
            worker.join(0.3)
            order.append("tripo")
        worker.join(5)
        self.assertEqual(order, ["tripo", "cloud"])
        self.assertTrue(gate.wait_idle(0.1))

    def test_scan_angles_and_steps_settings(self):
        for env, expected in (({"SCAN_ANGLES": "0, 120, 240"}, [0, 120, 240]),
                              ({"SCAN_ANGLES": "", "SCAN_STEPS": "4"}, [0.0, 90.0, 180.0, 270.0]),
                              ({"SCAN_ANGLES": "nonsense", "SCAN_STEPS": ""}, [0, 90, 135, 180, 270, 315])):
            with self.subTest(env=env), mock.patch.dict(os.environ, env), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ts.scan_angles(), expected)

    def test_a_list_of_views_is_named_in_order(self):
        self.assertEqual(self.sent([b"a0", b"a90", b"a180"]), {"front": "a0", "left": "a90", "back": "a180"})

    def concurrent_uploads(self, env, views=(b"a0", b"a90", b"a180", b"a270")):
        import threading
        import time as _time
        tripo, lock, state = RecordingTripo(), threading.Lock(), {"now": 0, "max": 0}

        def upload(data, name, mime):
            with lock:
                state["now"] += 1
                state["max"] = max(state["max"], state["now"])
            _time.sleep(0.05)
            with lock:
                state["now"] -= 1
            return data.decode()

        tripo.upload_image = upload
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(ts, "TripoClient", types.SimpleNamespace(from_env=lambda: tripo)), \
                contextlib.redirect_stdout(io.StringIO()):
            ts.make_3d_model(list(views))
        self.assertEqual(len(tripo.sent), 4)
        return state["max"]

    def test_big_photos_go_to_tripo_one_at_a_time_by_default(self):
        # four ~3.5 MB cut-outs at once broke the connection on a phone hotspot every time
        os.environ.pop("TRIPO_UPLOAD_WORKERS", None)
        big = [b"a" * (ts.SMALL_VIEW_BYTES + 1)] * 4
        self.assertEqual(self.concurrent_uploads({}, big), 1)

    def test_small_photos_go_to_tripo_at_the_same_time_by_default(self):
        # ~85 KB WebP cut-outs: one stalled upload on a lossy Wi-Fi must not hold the others
        os.environ.pop("TRIPO_UPLOAD_WORKERS", None)
        self.assertEqual(self.concurrent_uploads({}), 4)

    def test_tripo_upload_workers_setting(self):
        self.assertEqual(self.concurrent_uploads({"TRIPO_UPLOAD_WORKERS": "4"}), 4)
        self.assertEqual(self.concurrent_uploads({"TRIPO_UPLOAD_WORKERS": "1"}), 1)
        self.assertEqual(self.concurrent_uploads({"TRIPO_UPLOAD_WORKERS": "x"}), 4)  # small views: default


@unittest.skipIf(ts is None, "pyserial is not installed")
class CaptureTurnTests(unittest.TestCase):
    """prop-7: after one scan turn the table must be back at its start, in motor steps."""

    class Table:
        def __init__(self, steps_per_turn):
            self.steps_per_turn, self.sent = steps_per_turn, []

        def rotate(self, degrees):
            self.sent.append(f"{degrees:.8g}")

    class View:
        def set_status(self, *args):
            pass

        def photo(self, after=None):
            return b"jpeg"

    def firmware_steps(self, text, steps_per_turn):
        # turntable.ino: the argument is a 32-bit float, every move is lround(degrees * steps / 360.0)
        def f32(value):
            return struct.unpack("f", struct.pack("f", value))[0]
        value = f32(f32(float(text)) * steps_per_turn) / 360.0
        return int(math.floor(abs(value) + 0.5))

    def turn(self, table, scan_steps=6):
        with mock.patch.object(ts, "SCAN_STEPS", scan_steps), \
                mock.patch.object(ts, "STEP_DEGREES", 360.0 / scan_steps), \
                mock.patch.object(ts, "SETTLE_SECONDS", 0), contextlib.redirect_stdout(io.StringIO()):
            return ts.capture_turn(table, self.View())

    def test_six_photos_turn_the_table_exactly_once_round(self):
        for steps_per_turn, scan_steps in ((200, 6), (200, 7), (3200, 6), (6400, 5), (200, 4)):
            with self.subTest(steps_per_turn=steps_per_turn, scan_steps=scan_steps):
                table = self.Table(steps_per_turn)
                photos = self.turn(table, scan_steps)
                self.assertEqual(len(photos), scan_steps)
                self.assertEqual(sum(self.firmware_steps(t, steps_per_turn) for t in table.sent), steps_per_turn)

    def test_a_table_that_does_not_report_its_steps_gets_equal_moves(self):
        class Plain:
            def __init__(self):
                self.sent = []

            def rotate(self, degrees):
                self.sent.append(degrees)

        table = Plain()
        self.turn(table)
        self.assertEqual(table.sent, [60.0] * 6)


@unittest.skipIf(ts is None, "pyserial is not installed")
class LateModelStatusTests(unittest.TestCase):
    """capture-10: a late Tripo model must not put "3D model (Tripo): N %" over READY or the next scan."""

    def test_the_progress_stops_after_scan_has_returned(self):
        import threading

        class View:
            def __init__(self):
                self.statuses = []

            def set_status(self, text):
                self.statuses.append(text)

        ready, returned, view = threading.Event(), threading.Event(), View()
        model = {"progress": 40}
        ticks = []

        def wait(seconds):  # one fake second per call: scan() returns after the second one
            ticks.append(seconds)
            if len(ticks) == 2:
                returned.set()
            if len(ticks) == 4:
                ready.set()
            return ready.is_set()

        fake_ready = types.SimpleNamespace(wait=wait)
        ts.wait_for_model(fake_ready, model, view, returned)
        self.assertEqual(view.statuses, ["3D model (Tripo): 40%"] * 1, view.statuses)

    def test_the_progress_is_shown_while_scan_runs(self):
        import threading

        class View:
            statuses = []

            def set_status(self, text):
                self.statuses.append(text)

        count = []

        def wait(seconds):
            count.append(1)
            return len(count) > 3

        view = View()
        ts.wait_for_model(types.SimpleNamespace(wait=wait), {"progress": 7}, view, threading.Event())
        self.assertEqual(view.statuses, ["3D model (Tripo): 7%"] * 3)


@unittest.skipIf(ts is None, "pyserial is not installed")
class RawDiskGuardTests(unittest.TestCase):
    """capture-12: the optional raw copy (25-40 MB a scan) must not fill the SD card of the Pi."""

    def shots(self):
        import numpy as np
        return [types.SimpleNamespace(jpeg=b"\xff\xd8\xff", depth=np.zeros((4, 4), np.uint16),
                                      intrinsics=np.eye(3), up=np.array([0.0, -1.0, 0.0])) for _ in range(2)]

    def usage(self, free_gb):
        return lambda path: types.SimpleNamespace(total=64 << 30, used=0, free=int(free_gb * (1 << 30)))

    def test_nothing_is_written_when_the_disk_is_nearly_full(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch.object(ts.shutil, "disk_usage", self.usage(1)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            os.environ.pop("SCAN_RAW_MIN_FREE_GB", None)
            self.assertFalse(ts.save_raw_shots(self.shots(), os.path.join(folder, "scan")))
            self.assertEqual(os.listdir(folder), [])
        self.assertIn("NOT saved", out.getvalue())

    def test_the_photos_are_saved_with_enough_space_and_the_limit_is_a_setting(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(ts.shutil, "disk_usage", self.usage(1)), \
                mock.patch.dict(os.environ, {"SCAN_RAW_MIN_FREE_GB": "0.5"}):
            self.assertTrue(ts.save_raw_shots(self.shots(), os.path.join(folder, "scan")))
            self.assertEqual(sorted(os.listdir(os.path.join(folder, "scan", "raw"))),
                             ["view_0.jpg", "view_0.npz", "view_1.jpg", "view_1.npz"])

    def test_a_scans_folder_that_does_not_exist_yet_is_measured_on_its_parent(self):
        seen = []

        def usage(path):
            seen.append(path)
            return types.SimpleNamespace(total=1, used=0, free=10 << 30)

        with mock.patch.object(ts.shutil, "disk_usage", usage):
            self.assertTrue(ts.raw_space_ok("/nonexistent-folder/scans/x"))
        self.assertTrue(os.path.exists(seen[0]), seen)


@unittest.skipIf(ts is None, "pyserial is not installed")
class ShutdownTests(unittest.TestCase):
    """capture-14: an error while main() waits for a late save must not skip the clean-up (the
    stepper would stay energised, the camera and the button open)."""

    def run_main(self, update_fails):
        import threading
        calls = []
        release = threading.Event()

        class Table:
            port, hello = "/dev/test", "hello"

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                calls.append("table.close")

            def off(self):
                calls.append("table.off")

        class Cap:
            def release(self):
                calls.append("cap.release")

        class View:
            window_open = False

            def __init__(self, *args, **kwargs):
                self.updates = 0

            def update(self):
                self.updates += 1
                if self.updates > 1:  # the live loop worked; now main() is waiting for the late save
                    if update_fails:
                        raise RuntimeError("camera window error")
                    release.set()  # the late save ends

            def poll_key(self):
                return None

            def set_status(self, text):
                pass

            def drop_keys(self):
                pass

            def close(self):
                calls.append("view.close")

        class Button:
            description = "button"

            def close(self):
                calls.append("button.close")

            def poll(self):
                return None

            def drop_pending(self):
                pass

        class Keys:
            closed = False

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def poll(self):
                return "q"

            def drop_pending(self):
                pass

        late = threading.Thread(target=release.wait, daemon=True)  # a save that still waits for Tripo
        late.start()
        self.addCleanup(release.set)
        with mock.patch.object(ts, "Turntable", Table), mock.patch.object(ts, "open_camera", lambda: Cap()), \
                mock.patch.object(ts, "CameraView", View), mock.patch.object(ts, "preview_wanted", lambda: False), \
                mock.patch.object(ts.scan_button, "open_button", lambda: Button()), \
                mock.patch.object(ts, "start_outbox_sender", lambda: None), mock.patch.object(ts, "KeyReader", Keys), \
                mock.patch.object(ts, "LATE_SAVES", [late]), contextlib.redirect_stdout(io.StringIO()):
            try:
                ts.main()
            finally:
                release.set()
        return calls

    def test_an_error_while_waiting_does_not_skip_the_cleanup(self):
        calls = self.run_main(update_fails=True)
        for step in ("button.close", "view.close", "cap.release", "table.off"):
            self.assertIn(step, calls)

    def test_the_normal_exit_cleans_up_too(self):
        calls = self.run_main(update_fails=False)
        self.assertEqual(calls[:4], ["button.close", "view.close", "cap.release", "table.off"])


@unittest.skipIf(ts is None, "pyserial is not installed")
class ModelViewAfterScanTests(unittest.TestCase):
    """After a scan the window shows its 3D model: once, when the scan is over and the model is there,
    never over a newer scan."""

    class View:
        window_open = True

        def __init__(self):
            self.shown, self.hidden = [], 0

        def set_info(self, *args):
            pass

        def show_model(self, preview, caption):
            self.shown.append((preview, caption))

        def hide_model(self):
            self.hidden += 1

    def setUp(self):
        self.loaded = []
        for patch in (mock.patch.object(ts, "_last_scan", {"number": 0, "over": 0, "model": None}),
                      mock.patch.object(ts, "MODEL_PREVIEW", True),
                      mock.patch.object(ts.model_preview, "load", self.load)):
            patch.start()
            self.addCleanup(patch.stop)
        self.view = self.View()

    def load(self, glb):
        self.loaded.append(glb)
        return None if glb == b"unreadable" else f"preview of {glb.decode()}"

    def test_a_model_ready_before_the_scan_ends_is_shown_when_it_ends(self):
        number = ts.new_scan_number(self.view)
        ts.offer_model(self.view, number, b"pot", "caption")
        self.assertEqual(self.view.shown, [], "the scan still runs: its window shows the scan")
        ts.scan_over(self.view, number)
        self.assertEqual(self.view.shown, [("preview of pot", "caption")])

    def test_a_model_after_the_scan_ended_is_shown_when_it_comes(self):
        number = ts.new_scan_number(self.view)
        ts.scan_over(self.view, number)  # Tripo was late: the scan returned at the time limit
        self.assertEqual(self.view.shown, [])
        ts.offer_model(self.view, number, b"pot", "caption")
        self.assertEqual(self.view.shown, [("preview of pot", "caption")])

    def test_a_late_model_does_not_cover_a_newer_scan(self):
        old = ts.new_scan_number(self.view)
        ts.scan_over(self.view, old)
        new = ts.new_scan_number(self.view)
        ts.offer_model(self.view, old, b"old pot", "caption")
        ts.scan_over(self.view, new)
        self.assertEqual(self.view.shown, [])

    def test_a_model_is_shown_once(self):
        number = ts.new_scan_number(self.view)
        ts.offer_model(self.view, number, b"pot", "caption")
        ts.scan_over(self.view, number)
        ts.scan_over(self.view, number)  # the scan's end reported twice
        self.assertEqual(len(self.view.shown), 1)
        later = ts.new_scan_number(self.view)
        ts.scan_over(self.view, later)  # the next scan, Tripo still busy
        self.assertEqual(len(self.view.shown), 1, "the previous scan's model is not shown again")

    def test_a_new_scan_takes_the_window_back_from_a_model(self):
        # The model of the previous scan can arrive between the key press (main() hides the model view)
        # and the start of the new scan: starting a scan hides it again (review finding).
        number = ts.new_scan_number(self.view)
        ts.scan_over(self.view, number)
        ts.offer_model(self.view, number, b"pot", "caption")
        self.assertEqual(len(self.view.shown), 1)
        hidden = self.view.hidden
        ts.new_scan_number(self.view)
        self.assertEqual(self.view.hidden, hidden + 1)

    def test_nothing_is_built_without_a_window_a_model_or_when_turned_off(self):
        number = ts.new_scan_number(self.view)
        ts.scan_over(self.view, number)
        self.view.window_open = False
        ts.offer_model(self.view, number, b"pot", "caption")
        self.view.window_open = True
        ts.offer_model(self.view, number, None, "caption")  # Tripo failed: no model
        with mock.patch.object(ts, "MODEL_PREVIEW", False):
            ts.offer_model(self.view, number, b"pot", "caption")
        self.assertEqual(self.loaded, [])
        ts.offer_model(self.view, number, b"unreadable", "caption")
        self.assertEqual(self.view.shown, [], "a model that cannot be drawn is not shown")

    def test_the_setting(self):
        for value, on in (("", True), ("1", True), ("0", False), ("off", False), (" No ", False), ("yes", True)):
            with mock.patch.dict(os.environ, {"SCAN_MODEL_PREVIEW": value}):
                self.assertEqual(load_turntable_scan().MODEL_PREVIEW, on, repr(value))

    def test_caption_with_the_measured_height(self):
        self.assertEqual(ts.model_caption(0.1163), "3D model of the last scan, 116 mm tall")
        self.assertEqual(ts.model_caption(None), "3D model of the last scan")

    def test_run_scan_ends_the_scan_also_when_it_fails(self):
        def failing(table, view, camera=None):
            ts.new_scan_number(view)
            ts.offer_model(view, ts._last_scan["number"], b"pot", "caption")
            raise RuntimeError("camera gone")

        with mock.patch.object(ts, "scan", failing), contextlib.redirect_stdout(io.StringIO()):
            ts.run_scan(None, self.view)
        self.assertEqual(ts._last_scan["over"], ts._last_scan["number"])
        self.assertEqual(self.view.shown, [("preview of pot", "caption")], "the model Tripo delivered is shown")


@unittest.skipIf(ts is None, "pyserial is not installed")
class KeyStartTests(unittest.TestCase):
    """A scan started from the terminal takes the window back from the 3D model before it starts (the
    button path is checked in test_turntable_headless.py, the window keys in test_camera_view.py)."""

    def test_r_in_the_terminal_hides_the_model_before_the_scan_starts(self):
        calls = []

        class Table:
            port, hello = "/dev/test", "hello"

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                pass

            def off(self):
                pass

        class View:
            window_open = False

            def __init__(self, *args, **kwargs):
                pass

            def update(self):
                pass

            def poll_key(self):
                return None

            def set_status(self, text):
                pass

            def drop_keys(self):
                pass

            def hide_model(self):
                calls.append("hide_model")

            def close(self):
                pass

        class Button:
            description = "button"

            def close(self):
                pass

            def poll(self):
                return None

            def drop_pending(self):
                pass

        class Keys:
            closed = False
            presses = ["r"]

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def poll(self):
                return Keys.presses.pop(0) if Keys.presses else "q"

            def drop_pending(self):
                pass

        def run_scan(table, view, camera=None):
            calls.append("run_scan")

        camera = types.SimpleNamespace(release=lambda: None)
        with mock.patch.object(ts, "Turntable", Table), mock.patch.object(ts, "open_camera", lambda: camera), \
                mock.patch.object(ts, "CameraView", View), mock.patch.object(ts, "preview_wanted", lambda: False), \
                mock.patch.object(ts.scan_button, "open_button", lambda: Button()), \
                mock.patch.object(ts, "start_outbox_sender", lambda: None), mock.patch.object(ts, "KeyReader", Keys), \
                mock.patch.object(ts, "run_scan", run_scan), mock.patch.object(ts, "LATE_SAVES", []), \
                contextlib.redirect_stdout(io.StringIO()):
            ts.main()
        self.assertEqual(calls, ["hide_model", "run_scan"])


if __name__ == "__main__":
    unittest.main()
