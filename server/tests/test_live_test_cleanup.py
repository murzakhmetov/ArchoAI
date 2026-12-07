"""The clean-ups of the live tests remove only what the tests themselves made: they run on the
production Pi (server/check_all.sh), where the collection is real.

  * test_scan_pipeline.py: a scan saved without Gemini is named "Scan <time> (not analyzed)", like the
    real scans saved while Gemini was down, so its row is found by the id scan_harness.py reports;
  * test_backup.py: the rolled-back restore check must not set the live sensor_data id sequence back
    (setval is not undone by a rollback; the next ESP32 readings would get used ids).

No server is needed: the HTTP and SQL calls of the tests are replaced by fakes.

    scripts/scripts/venv/bin/python -m pytest server/tests/test_live_test_cleanup.py -v
"""
import fnmatch
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import test_backup
import test_scan_pipeline

PUBLIC = test_scan_pipeline.PUBLIC
REAL_SCAN = {"id": "11111111-1111-4111-8111-111111111111", "name": "Scan 20261201_093000 (not analyzed)",
             "image_path": PUBLIC + "artifact-images/scans/20261201_093000_aa11bb/analyzed.jpg",
             "model_url": PUBLIC + "models-01/artifact_model_1764581400_deadbeef.glb",
             "photo_urls": [PUBLIC + "artifact-images/scans/20261201_093000_aa11bb/angle_000.jpg"]}
TEST_SCAN = {"id": "22222222-2222-4222-8222-222222222222", "name": "Scan 20261204_101500 (not analyzed)",
             "image_path": PUBLIC + "artifact-images/scans/20261204_101500_cc22dd/analyzed.jpg",
             "model_url": PUBLIC + "models-02/artifact_model_1764843300_0badf00d.glb",
             "photo_urls": [PUBLIC + "artifact-images/scans/20261204_101500_cc22dd/angle_000.jpg"]}
NAMED_SCAN = {"id": "33333333-3333-4333-8333-333333333333", "name": "Selftest scan 1a2b3c4d",
              "image_path": PUBLIC + "artifact-images/artifact_analyzed_1764843300.jpg", "model_url": None,
              "photo_urls": []}
# What turntable_scan.py prints when Gemini stays down (webcam: no "Raw photos and depth" line).
GEMINI_DOWN = ("  Gemini unavailable (503 UNAVAILABLE).\n"
               "  The scan is saved without a description, named 'Scan 20261204_101500 (not analyzed)'.\n"
               "[5/5] Saving: Scan 20261204_101500 (not analyzed) (photos upload while Tripo builds the model)\n")


class ScanCleanupTests(unittest.TestCase):
    """collect_scan_rows() against a fake PostgREST (eq. and like. filters) holding real and test rows."""

    def collect(self, output, rows=(REAL_SCAN, TEST_SCAN)):
        case = test_scan_pipeline.ScanPipelineTests("test_turntable_scan_is_kept_when_gemini_stays_down")
        deleted_rows, deleted_files = [], []

        def admin_select(path):
            table, _, query = path.partition("?")
            self.assertEqual(table, "artifacts")
            found = list(rows)
            for column, condition in urllib.parse.parse_qsl(query):
                op, _, value = condition.partition(".")
                if op == "eq":
                    found = [row for row in found if str(row.get(column)) == value]
                elif op == "like":
                    found = [row for row in found if fnmatch.fnmatchcase(str(row.get(column)), value)]
            return [dict(row) for row in found]

        with mock.patch.object(case, "admin_select", side_effect=admin_select), \
                mock.patch.object(case, "delete_rows", side_effect=lambda *args: deleted_rows.append(args)), \
                mock.patch.object(case, "delete_object", side_effect=lambda *args: deleted_files.append("/".join(args))), \
                mock.patch.object(case, "addCleanup"):
            found = case.collect_scan_rows("Selftest scan 1a2b3c4d", output)
        return [row["id"] for row in found], deleted_rows, deleted_files

    def test_a_scan_saved_without_gemini_removes_only_its_own_row_and_files(self):
        found, deleted_rows, deleted_files = self.collect(GEMINI_DOWN + f"HARNESS_ARTIFACT {TEST_SCAN['id']}\n")
        self.assertNotIn(("artifacts", "id", REAL_SCAN["id"]), deleted_rows, "a real scan of the collection is deleted")
        self.assertEqual(found, [TEST_SCAN["id"]])
        self.assertIn(("artifacts", "id", TEST_SCAN["id"]), deleted_rows)
        self.assertEqual(sorted(deleted_files), sorted(
            ["artifact-images/scans/20261204_101500_cc22dd/analyzed.jpg",
             "artifact-images/scans/20261204_101500_cc22dd/angle_000.jpg",
             "models-02/artifact_model_1764843300_0badf00d.glb"]))

    def test_without_a_reported_id_no_row_or_file_of_the_collection_is_touched(self):
        found, deleted_rows, deleted_files = self.collect(GEMINI_DOWN)
        self.assertEqual(found, [])  # the test then fails on its own row count instead
        self.assertEqual([args for args in deleted_rows if args[1] != "name"], [])
        self.assertEqual(deleted_files, [])

    def test_an_analyzed_scan_is_found_by_its_unique_name(self):
        found, deleted_rows, _ = self.collect("[5/5] Saving: Selftest scan 1a2b3c4d\n", rows=(REAL_SCAN, NAMED_SCAN))
        self.assertEqual(found, [NAMED_SCAN["id"]])
        self.assertIn(("artifacts", "id", NAMED_SCAN["id"]), deleted_rows)


def harness_can_run():
    return all(importlib.util.find_spec(name) for name in ("cv2", "numpy", "serial", "requests"))


@unittest.skipUnless(harness_can_run(), "scan_harness.py needs opencv, numpy and pyserial (scripts/scripts/venv)")
class ScanHarnessReportTests(unittest.TestCase):
    def test_the_harness_reports_the_id_of_every_artifact_row_the_script_inserts(self):
        posted = []

        class Server(BaseHTTPRequestHandler):
            def do_POST(self):
                posted.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(201)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as tmp:
            script = pathlib.Path(tmp) / "fake_scanner.py"
            script.write_text(
                "import os, requests\n"
                "base = os.environ['SUPABASE_URL'] + '/rest/v1/artifacts'\n"
                "requests.post(base, json={'id': '44444444-4444-4444-8444-444444444444', 'name': 'Scan x (not analyzed)'})\n"
                "requests.post(base, json={'name': 'withbutton.py sends no id'})\n")
            env = dict(os.environ, SUPABASE_URL=f"http://127.0.0.1:{server.server_port}",
                       HARNESS_ARTIFACT_NAME="Selftest scan 5e6f7a8b", PYTHONDONTWRITEBYTECODE="1",
                       PYTHONPATH=str(test_scan_pipeline.SCRIPTS))  # turntable.py and oak_camera.py
            done = subprocess.run([sys.executable, str(test_scan_pipeline.HARNESS), str(script)], env=env,
                                  capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(posted), 2)
        reported = [line for line in done.stdout.splitlines() if line.startswith("HARNESS_ARTIFACT ")]
        self.assertEqual(reported, ["HARNESS_ARTIFACT 44444444-4444-4444-8444-444444444444"])


class RestoreCheckTests(unittest.TestCase):
    """test_data_sql_rebuilds_every_row with a fake psql that records what would run on the live database."""

    DATA_SQL = ("SET session_replication_role = replica;\n"
                "INSERT INTO public.sensor_data (id, created_at, temperature, humidity, air_quality) VALUES\n"
                "\t(1, '2026-12-01 10:00:00+00', 21.5, 40, 500),\n\t(2, '2026-12-01 10:00:05+00', 21.6, 40, 501);\n"
                "SELECT pg_catalog.setval('public.sensor_data_id_seq', 2, true);\n"
                "RESET session_replication_role;\n")
    COUNTS = {"artifacts": 0, "sensor_data": 2, "model_files": 0, "users": 0}

    def run_check(self, data_sql):
        scripts = []

        def psql(sql):
            scripts.append(sql)
            return json.dumps(self.COUNTS) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            case = test_backup.BackupTests("test_data_sql_rebuilds_every_row")
            case.dest = pathlib.Path(tmp)
            (case.dest / "data.sql").write_text(data_sql)
            (case.dest / "counts.json").write_text(json.dumps(self.COUNTS))
            with mock.patch.object(test_backup, "psql", side_effect=psql):
                case.test_data_sql_rebuilds_every_row()
        return scripts

    def test_the_rolled_back_check_never_moves_the_live_sequence(self):
        [script] = self.run_check(self.DATA_SQL)
        self.assertNotIn("setval", script)  # setval survives the rollback
        self.assertIn("(2, '2026-12-01 10:00:05+00', 21.6, 40, 501);", script)  # the rows are still loaded
        self.assertTrue(script.startswith("begin;\n") and script.endswith("rollback;\n"))

    def test_a_backup_without_the_sequence_value_fails(self):
        data_sql = self.DATA_SQL.replace("SELECT pg_catalog.setval('public.sensor_data_id_seq', 2, true);\n", "")
        with self.assertRaises(AssertionError):  # a restore would leave the sequence at 1: duplicate ids
            self.run_check(data_sql)


if __name__ == "__main__":
    unittest.main()
