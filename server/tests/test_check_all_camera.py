"""The "camera" step of server/check_all.sh reads CAMERA_INDEX like the scanner (withbutton.py, used by
turntable_scan.py): a number or a device path such as /dev/v4l/by-id/usb-...-video-index0 (it survives
replugging), from the environment or archoai_app/.env, and 1 when unset.

The test runs the Python part of that step with a temporary repo. There is no camera here, so the right
outcome is exit 77 ("no camera at index ..."), which check_all.sh reports as SKIP.

    scripts/scripts/venv/bin/python -m pytest server/tests/test_check_all_camera.py -v
"""
import importlib.util
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def camera_step():
    text = (ROOT / "server" / "check_all.sh").read_text()
    body = re.search(r"^camera\(\) \{\n.*?<<'EOF'\n(.*?)\nEOF\n\}", text, re.S | re.M)
    if not body:
        raise AssertionError("camera() heredoc not found in server/check_all.sh")
    return body.group(1)


@unittest.skipUnless(importlib.util.find_spec("cv2") and importlib.util.find_spec("dotenv"),
                     "needs opencv and python-dotenv (scripts/scripts/venv)")
class CameraStepTests(unittest.TestCase):

    def run_step(self, env_file_line, **environ):
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp)
            (repo / "archoai_app").mkdir()
            (repo / "archoai_app" / ".env").write_text(env_file_line + "\n")
            (repo / "scripts").mkdir()
            (repo / "scripts" / "scripts").symlink_to(ROOT / "scripts" / "scripts")  # oak_camera.py
            env = {key: value for key, value in os.environ.items() if key != "CAMERA_INDEX"}
            env.update(environ, PYTHONDONTWRITEBYTECODE="1")
            done = subprocess.run([sys.executable, "-", str(repo)], input=camera_step(), text=True,
                                  capture_output=True, env=env, timeout=120)
        return done.returncode, done.stdout + done.stderr

    def test_a_device_path_is_opened_like_the_scanner_does(self):
        code, output = self.run_step("CAMERA_INDEX=/dev/v4l/by-id/usb-Test_Cam-video-index0")
        self.assertNotIn("ValueError", output)
        self.assertEqual(code, 77, output)
        self.assertIn("no camera at index /dev/v4l/by-id/usb-Test_Cam-video-index0", output)

    def test_without_a_setting_the_scanners_default_camera_is_checked(self):
        code, output = self.run_step("SUPABASE_URL=http://127.0.0.1:54321")
        self.assertEqual(code, 77, output)
        self.assertIn("no camera at index 1", output)

    def test_the_environment_wins_over_the_env_file(self):
        code, output = self.run_step("CAMERA_INDEX=5", CAMERA_INDEX="7")
        self.assertEqual(code, 77, output)
        self.assertIn("no camera at index 7", output)

    def test_a_number_is_used_as_the_index(self):
        code, output = self.run_step("CAMERA_INDEX=5")
        self.assertEqual(code, 77, output)
        self.assertIn("no camera at index 5", output)


if __name__ == "__main__":
    unittest.main()
