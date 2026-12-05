"""The "camera" step of server/check_all.sh with an OAK-D Lite: OakCamera.averaged_depth() returns
(depth, stale) since the stale-depth fix, and the step must unpack it (a tuple compared with 0 is a
TypeError). The test runs the Python part of the step against a fake oak_camera module.

    scripts/scripts/venv/bin/python -m pytest server/tests/test_check_all_oak.py -v
"""
import importlib.util
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_check_all_camera import camera_step  # noqa: E402

FAKE_OAK = '''
import numpy as np

def oak_available():
    return True

class OakCamera:
    usb_speed = "SUPER"
    def __init__(self):
        pass
    def read(self):
        return True, np.zeros((480, 640, 3), np.uint8)
    def averaged_depth(self, after, frames=3):
        depth = np.full((400, 640), 800, np.uint16)
        return depth, STALE
    def release(self):
        pass
'''


@unittest.skipUnless(importlib.util.find_spec("cv2") and importlib.util.find_spec("dotenv") and importlib.util.find_spec("numpy"),
                     "needs opencv, numpy and python-dotenv (scripts/scripts/venv)")
class OakStepTests(unittest.TestCase):

    def run_step(self, stale):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp)
            (repo / "archoai_app").mkdir()
            (repo / "archoai_app" / ".env").write_text("SUPABASE_URL=http://127.0.0.1:54321\n")
            (repo / "scripts" / "scripts").mkdir(parents=True)
            (repo / "scripts" / "scripts" / "oak_camera.py").write_text(FAKE_OAK.replace("STALE", str(stale)))
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            done = subprocess.run([sys.executable, "-", str(repo)], input=camera_step(), text=True,
                                  capture_output=True, env=env, timeout=120)
        return done.returncode, done.stdout + done.stderr

    def test_a_fresh_depth_frame_passes(self):
        code, output = self.run_step(False)
        self.assertEqual(code, 0, output)
        self.assertIn("OAK-D Lite", output)

    def test_a_stale_depth_frame_fails(self):
        code, output = self.run_step(True)
        self.assertEqual(code, 1, output)
        self.assertIn("no picture or no depth", output)


if __name__ == "__main__":
    unittest.main()
