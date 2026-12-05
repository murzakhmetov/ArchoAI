"""Unit tests for camera_view.py (live camera window of the turntable scanner). No window is opened
and no camera is used: a fake capture returns numbered frames.

Run from scripts/scripts:  python -m unittest discover -s tests -v
"""
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import camera_view  # noqa: E402


class FakeCapture:
    """Frame n is filled with the value n (mod 256), so a photo shows which frame it came from."""

    def __init__(self):
        self.n = 0

    def read(self):
        self.n += 1
        return True, np.full((48, 64, 3), self.n % 256, np.uint8)


class CameraViewTests(unittest.TestCase):

    def view(self):
        return camera_view.CameraView(FakeCapture(), show=False)

    def test_photo_is_a_jpeg_of_a_frame_read_after_the_request(self):
        view = self.view()
        view.update()  # frame 1, before the request
        requested = time.monotonic()
        threading.Timer(0.05, view.update).start()  # frame 2 arrives later, like the live loop
        jpeg = view.photo(after=requested, timeout=2)
        self.assertEqual(jpeg[:3], b"\xff\xd8\xff")
        pixel = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)[24, 32, 0]
        self.assertAlmostEqual(int(pixel), 2, delta=2, msg="the photo must be the frame read after the request")

    def test_photo_without_a_new_frame_times_out(self):
        view = self.view()
        view.update()
        with self.assertRaisesRegex(RuntimeError, "no frame"):
            view.photo(after=time.monotonic(), timeout=0.2)

    def test_keys_from_the_window(self):
        view = self.view()
        view._keys.extend(["x", " "])  # SPACE no longer starts a scan
        self.assertIsNone(view.poll_key())
        view._keys.append("\r")  # ENTER
        self.assertEqual(view.poll_key(), "r")
        view._keys.extend(["r", "q", "\x1b"])
        self.assertEqual([view.poll_key(), view.poll_key(), view.poll_key()], ["r", "q", "q"])
        self.assertIsNone(view.poll_key())
        view._keys.append("\r")
        view.drop_keys()
        self.assertIsNone(view.poll_key())

    def test_no_window_without_a_desktop(self):
        view = self.view()
        self.assertFalse(view.window_open)
        view.close()  # harmless

    def test_status_bar_with_russian_text(self):
        frame = np.full((480, 640, 3), 200, np.uint8)
        font = camera_view.CameraView(FakeCapture(), show=False)._get_font(480)
        out = camera_view.draw_text_bar(frame.copy(), "Фото 3/6 (120°)", font)
        self.assertEqual(out.shape, frame.shape)
        bar = out[: max(28, 480 // 16)]
        self.assertLess(bar.mean(), 200, "the bar is darkened")
        self.assertGreater(bar.max(), 230, "the text is drawn in white")
        self.assertTrue((out[100:] == 200).all(), "the rest of the picture is untouched")

    def test_status_bar_without_a_font_falls_back_to_ascii(self):
        out = camera_view.draw_text_bar(np.full((480, 640, 3), 200, np.uint8), "Ready 3/6", None)
        self.assertGreater(out[:30].max(), 230)

    def test_no_lines_are_drawn_on_the_picture(self):
        view = self.view()
        out = view._decorate(np.zeros((480, 640, 3), np.uint8))
        self.assertFalse(out.any(), "without a status or hints the picture is unchanged (no cross, no outline)")

    def test_hints_bar_at_the_bottom(self):
        view = camera_view.CameraView(FakeCapture(), show=False, annotate=lambda frame: [("30 cm: distance OK", True)])
        out = view._decorate(np.zeros((480, 640, 3), np.uint8))
        self.assertTrue(out[-20:].any(), "the hint text is at the bottom")
        self.assertFalse(out[100:400].any(), "nothing is drawn in the middle")

    def test_window_only_with_a_desktop_and_not_disabled(self):
        wanted = camera_view.preview_wanted
        self.assertTrue(wanted({"DISPLAY": ":0"}))
        self.assertTrue(wanted({"WAYLAND_DISPLAY": "wayland-0"}))
        self.assertFalse(wanted({}))
        for off in ("0", "false", "no", "off"):
            self.assertFalse(wanted({"DISPLAY": ":0", "SCAN_PREVIEW": off}))


class LostCamera:
    """A camera that stops giving frames (cable pulled, USB glitch), after `good` good frames."""

    def __init__(self, good=1):
        self.good = good

    def read(self):
        if self.good > 0:
            self.good -= 1
            return True, np.full((48, 64, 3), 7, np.uint8)
        return False, None


class LostCameraTests(unittest.TestCase):
    """capture-14: a frozen preview must say that the camera is gone."""

    def run_view(self, cap, seconds):
        import contextlib
        import io
        view = camera_view.CameraView(cap, show=False)
        out = io.StringIO()
        end = time.monotonic() + seconds
        with contextlib.redirect_stdout(out):
            while time.monotonic() < end:
                view.update()
        return view, out.getvalue()

    def test_failed_reads_for_a_second_set_the_status_once(self):
        view = camera_view.CameraView(LostCamera(), show=False)
        view.update()  # one good frame
        with mock.patch.object(camera_view.time, "monotonic", side_effect=[10.0, 10.5, 11.2, 11.3, 11.4]), \
                mock.patch.object(camera_view.time, "sleep"):
            view.update()
            self.assertEqual(view._status, "", "not yet: the picture may only be late")
            view.update()
            self.assertEqual(view._status, "", "0.5 s")
            with mock.patch("builtins.print") as shown:
                view.update()
                self.assertEqual(view._status, camera_view.CAMERA_LOST)
                view.update()
                view.update()
                self.assertEqual(shown.call_count, 1, "said once")

    def test_a_working_camera_never_shows_the_message(self):
        view, printed = self.run_view(FakeCapture(), 0.1)
        self.assertEqual(view._status, "")
        self.assertEqual(printed, "")

    def test_the_message_goes_when_frames_come_back(self):
        view = camera_view.CameraView(LostCamera(good=0), show=False)
        view._failing_since = time.monotonic() - 5
        view.update()
        self.assertEqual(view._status, camera_view.CAMERA_LOST)
        view.cap = FakeCapture()
        view.update()
        self.assertEqual(view._status, camera_view.CAMERA_BACK)


if __name__ == "__main__":
    unittest.main()
