"""End-to-end test of the scanner scripts against the ArchoAI server on the Pi.

withbutton.py and withbutton_manual.py run one complete scan each (scan_harness.py fakes the
camera and the Tripo / Gemini APIs; DeepCrack, the database and the storage are real). Then the
test checks what a phone would see: the artifact row, the crack-marked photo and the 3D model,
all served by the Pi. Everything the scan created is removed afterwards.

    scripts/scripts/venv/bin/python -m unittest discover -s server/tests -v
"""
import os
import pathlib
import pty
import re
import shutil
import subprocess
import sys
import threading
import time
import unittest
import uuid

import requests

from test_server_api import BASE, PUBLISHABLE, ROOT, TIMEOUT, ServerTestCase, admin_headers

SCRIPTS = ROOT / "scripts" / "scripts"
HARNESS = pathlib.Path(__file__).resolve().parent / "scan_harness.py"
VENV_PYTHON = SCRIPTS / "venv" / "bin" / "python"
PUBLIC = f"{BASE}/storage/v1/object/public/"


class ScanPipelineTests(ServerTestCase):

    def run_scan(self, script_name, keys=None, **extra_env):
        if not (SCRIPTS / "pretrained_net_G.pth").exists():
            self.skipTest("DeepCrack weights pretrained_net_G.pth are missing")
        name = f"Selftest scan {uuid.uuid4().hex[:8]}"
        done = subprocess.run([self.python(), str(HARNESS), str(SCRIPTS / script_name)], env=self.scan_env(name, **extra_env),
                              input=keys, capture_output=True, text=True, encoding="utf-8", timeout=900)
        output = done.stdout + done.stderr
        rows = self.collect_scan_rows(name, output)
        self.assertEqual(done.returncode, 0, output[-3000:])
        self.assertIn("HARNESS_RESULT", output, output[-3000:])
        self.assertTrue("УСПЕХ" in output or "SUCCESS" in output,
                        "the script did not report a successful save:\n" + output[-3000:])
        return name, rows, output

    @staticmethod
    def python():
        return str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable

    @staticmethod
    def scan_env(name, **extra_env):
        env = dict(os.environ, SUPABASE_URL=BASE, SUPABASE_KEY=PUBLISHABLE, HARNESS_ARTIFACT_NAME=name,
                   PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
                   # Only the Pi: a second server from archoai_app/.env (the cloud) must not get test data.
                   SUPABASE_FALLBACK_URL="", SUPABASE_FALLBACK_KEY="", SUPABASE_SERVER="primary",
                   SCAN_PREVIEW="0",  # no camera window on the desktop during tests
                   SCAN_BUTTON_GPIO="off")  # a press of the real start button must not start a test scan
        env.update(extra_env)
        env.pop("SUPABASE_PROJECT_REF", None)
        return env

    def collect_scan_rows(self, name, output):
        """The artifact rows of a test scan: the ones with its unique name, and the ones whose id
        scan_harness.py reported (a scan saved without Gemini is named "Scan <time> (not analyzed)",
        like the real scans of the collection, so only its id tells it apart). Their rows, files and
        raw folders are removed after the test; nothing else is touched."""
        scan_ids = re.findall(r"Raw photos and depth: scans/(\S+)/raw", output)
        for scan_dir in scan_ids:
            self.addCleanup(shutil.rmtree, SCRIPTS / "scans" / scan_dir, True)
        # A scan no server took stays in scans/outbox/<scan id> for the next start of the real scanner:
        # a test scan must not be sent to the real servers later.
        for scan_id in set(scan_ids) | set(re.findall(r"scans/outbox/([0-9A-Za-z_-]+)", output)):
            self.addCleanup(shutil.rmtree, SCRIPTS / "scans" / "outbox" / scan_id, True)
            self.addCleanup(shutil.rmtree, SCRIPTS / "scans" / "outbox" / (scan_id + ".part"), True)
        found = {row["id"]: row for row in self.admin_select(f"artifacts?name=eq.{requests.utils.quote(name)}&select=*")}
        for art_id in re.findall(r"HARNESS_ARTIFACT ([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", output):
            if art_id not in found:
                found.update((row["id"], row) for row in self.admin_select(f"artifacts?id=eq.{art_id}&select=*"))
        rows = list(found.values())
        for row in rows:  # clean-ups run in reverse order: artifact, model_files, then the files
            for url in [row.get("image_path"), row.get("model_url"), *(row.get("photo_urls") or [])]:
                if url and url.startswith(PUBLIC):
                    bucket, path = url[len(PUBLIC):].split("/", 1)
                    self.delete_object(bucket, path)
        self.addCleanup(lambda: self.rest("DELETE", f"model_files?tripo_task_id=eq.task-e2e-{name.split()[-1]}",
                                          admin_headers()))
        for row in rows:
            self.delete_rows("artifacts", "id", row["id"])
        self.delete_rows("artifacts", "name", requests.utils.quote(name))
        return rows

    def check_scan(self, name, rows, output, webcam=True):
        self.assertEqual(len(rows), 1, f"expected one artifact named {name!r}:\n{output[-2000:]}")
        row = rows[0]
        self.assertEqual(row["status"], "complete")
        self.assertEqual((row["type"], row["era"], row["crack_percentage"]), ("Domestic", "Iron Age", 12.5))

        # withbutton*.py: artifact_analyzed_<time>.jpg; turntable_scan.py: scans/<scan id>/analyzed.jpg
        self.assertTrue(row["image_path"].startswith(PUBLIC + "artifact-images/artifact_analyzed_")
                        or (row["image_path"].startswith(PUBLIC + "artifact-images/scans/")
                            and row["image_path"].endswith("/analyzed.jpg")), row["image_path"])
        photo = requests.get(row["image_path"], timeout=TIMEOUT)
        self.assertEqual(photo.status_code, 200)
        self.assertTrue(photo.content.startswith(b"\xff\xd8\xff"), "the stored photo is not a JPEG")

        self.assertTrue(row["model_url"].startswith(PUBLIC + "models-0"), row["model_url"])
        model = requests.get(row["model_url"], timeout=TIMEOUT)
        self.assertEqual(model.status_code, 200)
        self.assertTrue(model.content.startswith(b"glTF"), "the stored model is not a GLB")

        files = self.admin_select(f"model_files?tripo_task_id=eq.task-e2e-{name.split()[-1]}&select=source,size_bytes")
        self.assertEqual(files, [{"source": "tripo", "size_bytes": len(model.content)}])

        result = output.split("HARNESS_RESULT ", 1)[1].splitlines()[0]
        for call in ('"POST", "/v3/files"', '"/v3/generation/multiview-to-model"', '"GET", "/model.glb"',
                     ':generateContent"'):
            self.assertIn(call, result, f"the scan did not call {call}")
        self.assertEqual(result.count('"POST", "/v3/files"'), 4, "four photos go to Tripo")
        if webcam:
            self.assertIn('"camera_indexes": [0]', result, "CAMERA_INDEX from the environment was not used")

    def test_withbutton_scan_is_stored_on_the_pi(self):
        self.check_scan(*self.run_scan("withbutton.py"))

    def test_withbutton_manual_scan_is_stored_on_the_pi(self):
        self.check_scan(*self.run_scan("withbutton_manual.py"))

    def test_turntable_scan_is_stored_on_the_pi(self):
        # One line on stdin starts one scan (as ENTER does in a terminal), the end of input quits.
        name, rows, output = self.run_scan("turntable_scan.py", keys="scan\n")
        self.check_scan(name, rows, output)
        result = output.split("HARNESS_RESULT ", 1)[1].splitlines()[0]
        self.assertIn('"rotations": [60.0, 60.0, 60.0, 60.0, 60.0, 60.0]', result,
                      "the table must turn 6 x 60 degrees, one full turn back to the start")
        photos = rows[0]["photo_urls"]
        self.assertEqual(len(photos), 6)
        self.assertTrue(rows[0]["image_path"].endswith("/analyzed.jpg"))
        for degrees, url in zip(range(0, 360, 60), photos):
            self.assertTrue(url.startswith(PUBLIC + "artifact-images/scans/") and url.endswith(f"angle_{degrees:03d}.jpg"), url)
            photo = requests.get(url, timeout=TIMEOUT)
            self.assertEqual(photo.status_code, 200, url)
            self.assertTrue(photo.content.startswith(b"\xff\xd8\xff"), f"{url} is not a JPEG")


    def test_turntable_scan_starts_only_on_enter_r_or_the_start_button(self):
        # The real terminal path: a pty, single key presses. SPACE and other keys start nothing, ENTER
        # starts a scan. On a Pi the second scan comes from the real start button on GPIO17: pinctrl
        # switches its pull-up to pull-down for 0.15 s, the same level change as a press. Elsewhere
        # (or with GPIO17 busy) R starts the second scan.
        if not (SCRIPTS / "pretrained_net_G.pth").exists():
            self.skipTest("DeepCrack weights pretrained_net_G.pth are missing")
        name = f"Selftest scan {uuid.uuid4().hex[:8]}"
        pinctrl = shutil.which("pinctrl")
        master, slave = pty.openpty()
        proc = subprocess.Popen([self.python(), str(HARNESS), str(SCRIPTS / "turntable_scan.py")],
                                env=self.scan_env(name, SCAN_BUTTON_GPIO="17" if pinctrl else "off"),
                                stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        os.close(slave)
        chunks = []
        reader = threading.Thread(target=lambda: chunks.extend(iter(lambda: proc.stdout.read1(4096).decode("utf-8", "replace"), "")),
                                  daemon=True)
        reader.start()

        def output():
            return "".join(chunks)

        def wait_for(text, count, timeout):
            deadline = time.monotonic() + timeout
            while output().count(text) < count:
                if proc.poll() is not None or time.monotonic() > deadline:
                    self.fail(f"waited for {count} x {text!r}:\n" + output()[-3000:])
                time.sleep(0.1)

        prompt, scanned = "press ENTER, R or the start button", "capture done"
        try:
            wait_for(prompt, 1, 180)
            os.write(master, b" x")
            time.sleep(3)
            self.assertNotIn(scanned, output(), "SPACE or another key must not start a scan")
            os.write(master, b"\r")
            wait_for(prompt, 2, 600)
            self.assertEqual(output().count(scanned), 1, output()[-3000:])
            if "Start button: GPIO17" in output():
                try:
                    subprocess.run([pinctrl, "set", "17", "pd"], check=True)
                    time.sleep(0.15)
                finally:
                    subprocess.run([pinctrl, "set", "17", "pu"], check=True)
            else:
                os.write(master, b"r")
            wait_for(prompt, 3, 600)
            self.assertEqual(output().count(scanned), 2, output()[-3000:])
            os.write(master, b"q")
            proc.wait(timeout=300)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            os.close(master)
            reader.join(timeout=5)
            proc.stdout.close()
        text = output()
        rows = self.collect_scan_rows(name, text)
        self.assertEqual(proc.returncode, 0, text[-3000:])
        self.assertEqual(text.count("SUCCESS"), 2, text[-3000:])
        self.assertEqual(len(rows), 2, "two scans, two artifacts")

    def test_turntable_scan_with_the_oak_d(self):
        # A fake OAK-D (synthetic cylinder 70 x 70 x 100 mm with its depth): cut-outs, sizes, real scale.
        name, rows, output = self.run_scan("turntable_scan.py", keys="scan\n", HARNESS_OAK="1")
        self.check_scan(name, rows, output, webcam=False)
        row = rows[0]
        self.assertIn("Background removed in 6 of 6", output, output[-3000:])
        self.assertAlmostEqual(row["height_mm"], 100, delta=8, msg=output[-1500:])
        self.assertAlmostEqual(row["length_mm"], 70, delta=8)
        self.assertAlmostEqual(row["width_mm"], 70, delta=8)
        self.assertIn("scaled to real size", output)
        result = output.split("HARNESS_RESULT ", 1)[1].splitlines()[0]
        self.assertEqual(result.count('["UPLOAD", "png"]'), 4, "Tripo gets the four cut-outs as PNG")
        model = requests.get(row["model_url"], timeout=TIMEOUT).content
        self.assertIn(b'"archoai_height_m"', model, "the stored model is scaled to the measured height")
        self.assertEqual(len(row["photo_urls"]), 6)
        for url in row["photo_urls"][:2]:
            photo = requests.get(url, timeout=TIMEOUT).content
            self.assertTrue(photo.startswith(b"\xff\xd8\xff"))
        self.assertIn(" mm", output)
        self.assertNotRegex(output, "[А-Яа-яЁё]", "the turntable scanner prints English only")
        scan_dir = SCRIPTS / "scans" / re.search(r"scans/(\S+)/raw", output).group(1)
        self.assertEqual(sorted(p.name for p in (scan_dir / "raw").iterdir()),
                         sorted([f"view_{i}.{ext}" for i in range(6) for ext in ("jpg", "npz")]))
        self.assertTrue((scan_dir / "model.glb").read_bytes().startswith(b"glTF"))

    def test_late_3d_model_is_added_to_the_saved_artifact(self):
        # Tripo slower than the time limit: the scan returns and the row gets the model later. The row is
        # in the app before the model (finish_scan_artifact, or the Pi's own key from supabase/.env), or,
        # on a server that allows neither, written together with the model.
        name, rows, output = self.run_scan("turntable_scan.py", keys="scan\n", HARNESS_OAK="1",
                                           SCAN_TIME_LIMIT="1", HARNESS_TRIPO_POLLS="20")
        self.assertTrue("the find is already in the app" in output or "will be added together with the model" in output,
                        output[-2500:])
        self.assertIn("Waiting for the Tripo 3D model", output, output[-2500:])
        self.check_scan(name, rows, output, webcam=False)

    def test_turntable_scan_survives_a_busy_gemini(self):
        # Two 503 answers ("high demand"), then Gemini answers: retries keep the analysis.
        name, rows, output = self.run_scan("turntable_scan.py", keys="scan\n", HARNESS_GEMINI_BUSY="2")
        self.check_scan(name, rows, output)
        self.assertIn("busy", output)

    def test_turntable_scan_is_kept_when_gemini_stays_down(self):
        # Every Gemini call answers 503: the photos and the model are still saved, named
        # "Scan <time> (not analyzed)" (status complete once the model is stored).
        name, rows, output = self.run_scan("turntable_scan.py", keys="scan\n", HARNESS_GEMINI_BUSY="99",
                                           GEMINI_FALLBACK_MODELS="gemini-2.5-flash-lite")
        self.assertIn("not analyzed", output, output[-2000:])
        self.assertEqual(len(rows), 1, output[-2000:])
        row = rows[0]
        self.assertEqual(row["status"], "complete" if row.get("model_url") else "pending")
        self.assertEqual(len(row["photo_urls"]), 6)
        self.assertTrue(row["model_url"], "the 3D model must still be saved")
        self.assertEqual(requests.get(row["photo_urls"][0], timeout=TIMEOUT).status_code, 200)


if __name__ == "__main__":
    unittest.main()
