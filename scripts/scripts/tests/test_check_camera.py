"""capture-13: check_camera.py writes its test photos to scans/camera_check (git-ignored), never to
camera_test_photos (tracked files that the server tests use).

cv2.VideoCapture is a stand-in: no camera is used.

Run from scripts/scripts:  python -m pytest tests/test_check_camera.py -v
"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

import check_camera  # noqa: E402


class FakeCapture:
    def __init__(self, index, *args):
        self.index = index

    def isOpened(self):
        return self.index == 0  # one camera

    def read(self):
        return True, np.full((48, 64, 3), 90, np.uint8)

    def release(self):
        pass


class CheckCameraTests(unittest.TestCase):

    def run_check(self, **options):
        out = io.StringIO()
        with mock.patch.object(check_camera.cv2, "VideoCapture", FakeCapture), contextlib.redirect_stdout(out):
            check_camera.check_cameras(2, **options)
        return out.getvalue()

    def test_the_default_folder_is_inside_scans_and_not_camera_test_photos(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.assertEqual(check_camera.OUTPUT_DIR, os.path.join(here, "scans", "camera_check"))

    def test_photos_land_in_the_given_folder_and_the_path_is_printed(self):
        with tempfile.TemporaryDirectory() as folder:
            output = self.run_check(output_dir=os.path.join(folder, "camera_check"))
            self.assertEqual(os.listdir(os.path.join(folder, "camera_check")), ["camera_index_0.jpg"])
            self.assertIn(os.path.join(folder, "camera_check"), output)

    def test_the_tracked_test_photos_are_not_touched(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        tracked = os.path.join(here, "camera_test_photos")
        before = {name: os.path.getmtime(os.path.join(tracked, name)) for name in os.listdir(tracked)}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(check_camera, "OUTPUT_DIR", folder):
            self.run_check(output_dir=folder)
        after = {name: os.path.getmtime(os.path.join(tracked, name)) for name in os.listdir(tracked)}
        self.assertEqual(before, after)

    def test_without_arguments_the_photos_go_to_scans_camera_check(self):
        with mock.patch.object(check_camera.cv2, "imwrite", mock.Mock(return_value=True)) as write, \
                mock.patch.object(check_camera.os, "makedirs") as makedirs:
            out = io.StringIO()
            with mock.patch.object(check_camera.cv2, "VideoCapture", FakeCapture), contextlib.redirect_stdout(out):
                check_camera.check_cameras(1)
        written = write.call_args[0][0]
        self.assertIn(os.path.join("scans", "camera_check"), written)
        self.assertNotIn("camera_test_photos", written)
        self.assertIn(os.path.join("scans", "camera_check"), out.getvalue())
        makedirs.assert_called_once()


if __name__ == "__main__":
    unittest.main()
