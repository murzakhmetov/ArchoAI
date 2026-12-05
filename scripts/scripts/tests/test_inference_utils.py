"""Unit tests for the drawing part of util/inference_utils.py (the crack box and its label) on
synthetic DeepCrack maps. torch, torchvision and the DeepCrack model are replaced by stand-ins: these
functions only use OpenCV and numpy.

Run from scripts/scripts:  python -m unittest discover -s tests -v
"""
import importlib
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

GREEN = (0, 255, 0)


def load_inference_utils():
    """util.inference_utils with stand-ins for torch, torchvision and the DeepCrack model module;
    sys.modules is restored afterwards."""
    torch = types.ModuleType("torch")
    torch.Tensor = type("Tensor", (), {})
    transforms = types.ModuleType("torchvision.transforms")
    torchvision = types.ModuleType("torchvision")
    torchvision.transforms = transforms
    deepcrack = types.ModuleType("util.models.deepcrack_model")
    deepcrack.DeepCrackModel = object
    stubs = {"torch": torch, "torchvision": torchvision, "torchvision.transforms": transforms,
             "util.models.deepcrack_model": deepcrack}
    saved = {name: sys.modules.get(name) for name in [*stubs, "util.inference_utils"]}
    sys.modules.update(stubs)
    sys.modules.pop("util.inference_utils", None)
    try:
        return importlib.import_module("util.inference_utils")
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


try:
    import imutils  # noqa: F401  (scripts/scripts/requirements.txt; not in every test environment)
    import PIL  # noqa: F401
    import scipy  # noqa: F401
except ImportError:  # skip instead of failing the whole suite
    iu = None
else:
    iu = load_inference_utils()


def crack_map(width, height=None):
    """A black 'fused' map (3 channels, like DeepCrack's output) with one white diagonal crack from
    (60, 70) to (190, 160) at 256 px, scaled to the map's size."""
    height = height or width
    fused = np.zeros((height, width, 3), np.uint8)
    sx, sy = width / 256, height / 256
    cv2.line(fused, (int(60 * sx), int(70 * sy)), (int(190 * sx), int(160 * sy)), (255, 255, 255),
             max(2, int(4 * min(sx, sy))))
    return fused


@unittest.skipIf(iu is None, "imutils, Pillow or scipy is not installed")
class CrackBoxTests(unittest.TestCase):
    """static-4: the turntable scanner runs DeepCrack at 512 x 512 (scan_views.CRACK_SIZE)."""

    def test_box_around_the_crack_at_every_map_size(self):
        for width, height in ((256, 256), (512, 512), (512, 384)):
            with self.subTest(size=(width, height)):
                y1, x1, y2, x2 = iu.extract_bboxes(crack_map(width, height))[0]
                sx, sy = width / 256, height / 256
                self.assertAlmostEqual(x1, 60 * sx, delta=4 * sx)
                self.assertAlmostEqual(y1, 70 * sy, delta=4 * sy)
                self.assertAlmostEqual(x2, 190 * sx, delta=4 * sx)
                self.assertAlmostEqual(y2, 160 * sy, delta=4 * sy)

    def test_crack_box_is_drawn_on_the_picture(self):
        for size in (256, 512):
            with self.subTest(size=size):
                fused = crack_map(size)
                out = iu.getContours(fused, np.zeros_like(fused), 40.0, 40.0, "mm", np.float64(0.42))
                s = size / 256
                # the box starts at the crack's top left end, (60, 70) at 256 px: its corner is green
                corner = out[int(70 * s) - 3:int(70 * s) + 4, int(60 * s) - 3:int(60 * s) + 4]
                self.assertTrue((corner == GREEN).all(axis=-1).any(), f"no crack box drawn at {size} px")


def band(fused, length, width, angle, centre=None):
    """Draws one straight slanted crack on a crack map: a white band ``length`` x ``width`` px, turned
    by ``angle`` degrees from the horizontal (positive: rising to the right, "/")."""
    h, w = fused.shape[:2]
    c = np.array(centre if centre is not None else (w / 2, h / 2), float)
    a = np.radians(angle)
    along, across = np.array([np.cos(a), -np.sin(a)]) * length / 2, np.array([np.sin(a), np.cos(a)]) * width / 2
    corners = np.array([c - along - across, c + along - across, c + along + across, c - along + across])
    cv2.fillPoly(fused, [np.rint(corners * 16).astype(np.int32)], (255, 255, 255), shift=4)
    return fused


def blank(width=256, height=None):
    return np.zeros((height or width, width, 3), np.uint8)


def horizontal(fused=None, x=28, y=126, length=200, width=4):
    fused = blank() if fused is None else fused
    fused[y:y + width, x:x + length] = 255
    return fused


def vertical(fused=None, x=126, y=28, length=200, width=4):
    fused = blank() if fused is None else fused
    fused[y:y + length, x:x + width] = 255
    return fused


def measured(fused, real_width=None, real_height=None, confidence=0.5):
    """(texts written on the picture, the picture) of getContours for a crack map whose picture is
    real_width x real_height mm (default: 1 mm per pixel)."""
    h, w = fused.shape[:2]
    with mock.patch.object(cv2, "putText", wraps=cv2.putText) as put_text:
        out = iu.getContours(fused, np.zeros_like(fused), real_height or h, real_width or w, "mm",
                             np.float64(confidence))
    return [call.args[1] for call in put_text.call_args_list], out


def number(texts, key):
    (text,) = [t for t in texts if t.startswith(key + "=")]
    return float(text[len(key) + 1:].replace("mm", ""))


def category(texts):
    (text,) = [t for t in texts if t.startswith("cat=")]
    return text[4:6]


@unittest.skipIf(iu is None, "imutils, Pillow or scipy is not installed")
class CrackMeasureTests(unittest.TestCase):
    """capture-3: the main crack's length along it, its width across it and its type (H/V, L/R) on
    synthetic crack maps of known size. The width was the count of the whole map row through the
    crack's middle (a horizontal crack's length), only the left-most crack was measured, and every
    horizontal crack was called 'V'."""

    def test_horizontal_crack(self):
        texts, _ = measured(horizontal(length=200, width=4))
        self.assertAlmostEqual(number(texts, "L"), 200, delta=4)
        self.assertAlmostEqual(number(texts, "W"), 4, delta=0.5)
        self.assertEqual(category(texts), "HR")
        self.assertAlmostEqual(number(texts, "angle"), 0, delta=1)

    def test_vertical_crack(self):
        texts, _ = measured(vertical(length=200, width=4))
        self.assertAlmostEqual(number(texts, "L"), 200, delta=4)
        self.assertAlmostEqual(number(texts, "W"), 4, delta=0.5)
        self.assertEqual(category(texts), "VR")
        self.assertAlmostEqual(number(texts, "angle"), 90, delta=1)

    def test_wide_and_thin_cracks(self):
        for width in (2, 8, 20):
            with self.subTest(width=width):
                texts, _ = measured(horizontal(y=118, width=width))
                self.assertAlmostEqual(number(texts, "L"), 200, delta=4)
                self.assertAlmostEqual(number(texts, "W"), width, delta=0.5)

    def test_slanted_cracks(self):
        for angle in (-80, -60, -45, -20, -10, 10, 20, 45, 60, 80):
            for width in (3, 8):
                with self.subTest(angle=angle, width=width):
                    fused = band(blank(), 180, width, angle)
                    texts, _ = measured(fused)
                    thickness = np.count_nonzero(fused[:, :, 0]) / 180  # of the drawn (pixelated) band
                    self.assertAlmostEqual(number(texts, "L"), 180, delta=0.03 * 180)
                    self.assertAlmostEqual(number(texts, "W"), thickness, delta=0.5)
                    self.assertAlmostEqual(number(texts, "angle"), abs(angle), delta=1.5)
                    self.assertEqual(category(texts), ("H" if abs(angle) < 30 else "V") + ("L" if angle > 0 else "R"))

    def test_the_longest_crack_is_measured(self):
        fused = vertical(x=28, y=50, length=60)  # short, on the left
        horizontal(fused, x=40, y=178, length=200)
        texts, _ = measured(fused)
        self.assertAlmostEqual(number(texts, "L"), 200, delta=4)
        self.assertEqual(category(texts), "HR")

    def test_other_cracks_in_the_row_do_not_widen_the_crack(self):
        fused = vertical(x=78, length=200, width=4)
        vertical(fused, x=187, y=68, length=120, width=6)
        texts, _ = measured(fused)
        self.assertAlmostEqual(number(texts, "L"), 200, delta=4)
        self.assertAlmostEqual(number(texts, "W"), 4, delta=0.5)

    def test_each_direction_at_its_own_scale(self):
        # the picture is 256 mm wide and 512 mm tall: 1 mm per pixel across, 2 mm per pixel down
        texts, _ = measured(vertical(length=200, width=4), real_width=256, real_height=512)
        self.assertAlmostEqual(number(texts, "L"), 400, delta=8)
        self.assertAlmostEqual(number(texts, "W"), 4, delta=0.5)
        texts, _ = measured(horizontal(length=200, width=4), real_width=256, real_height=512)
        self.assertAlmostEqual(number(texts, "L"), 200, delta=4)
        self.assertAlmostEqual(number(texts, "W"), 8, delta=1)

    def test_turntable_map_in_millimetres(self):
        # scan_views.CRACK_SIZE: 512 x 512 px for the square crop, here 128 mm wide (0.25 mm per pixel)
        fused = band(blank(512), 400, 8, angle=-20)
        texts, _ = measured(fused, real_width=128, real_height=128)
        thickness = np.count_nonzero(fused[:, :, 0]) / 400
        self.assertAlmostEqual(number(texts, "L"), 100, delta=3)
        self.assertAlmostEqual(number(texts, "W"), 0.25 * thickness, delta=0.15)
        self.assertEqual(category(texts), "HR")

    def test_length_is_drawn_along_the_crack_in_the_stored_style(self):
        texts, out = measured(vertical(length=200, width=4))
        blue = np.nonzero((out == (255, 0, 0)).all(axis=-1))
        self.assertGreater(np.ptp(blue[0]), 150, "the blue length line runs along the vertical crack")
        for colour in ((0, 255, 0), (0, 0, 255), (36, 255, 12)):  # box, measurements, label
            self.assertTrue((out == colour).all(axis=-1).any(), colour)
        self.assertTrue(any(t.startswith("angle=") for t in texts))

    def test_no_crack_no_drawing(self):
        texts, out = measured(blank())
        self.assertEqual(texts, [])
        self.assertFalse(out.any())


@unittest.skipIf(iu is None, "imutils, Pillow or scipy is not installed")
class CrackLabelTests(unittest.TestCase):
    """capture-2: the label said "Crack percentage=0.52", but the number is not a share of anything:
    DeepCrack's fused output is 2p - 1 of its highest crack probability p (here p = 0.76)."""

    def test_label_gives_the_crack_confidence(self):
        texts, _ = measured(horizontal(), confidence=0.52)
        (label,) = [t for t in texts if t.startswith("cat=")]
        self.assertEqual(label, "cat=HR Crack confidence=0.76")
        self.assertFalse(any("percentage" in t for t in texts))


@unittest.skipIf(iu is None, "imutils, Pillow or scipy is not installed")
class UploadSizeTests(unittest.TestCase):
    """capture-11: a huge picture is refused before cv2.imdecode allocates it."""

    def png(self, width, height):
        from io import BytesIO
        from PIL import Image
        out = BytesIO()
        Image.new("L", (width, height)).save(out, format="PNG")  # blank: tiny file, huge picture
        return out.getvalue()

    def test_the_limit_is_far_above_a_13_mp_photo_of_the_oak(self):
        self.assertGreaterEqual(iu.MAX_IMAGE_PIXELS, 40_000_000)
        iu.check_image_size(4208, 3120)  # 13 MP
        iu.check_image_size(8000, 6000)  # 48 MP

    def test_more_pixels_than_the_limit_are_refused(self):
        with self.assertRaises(iu.ImageTooLargeError):
            iu.check_image_size(10000, 10000)

    def test_the_header_is_read_without_decoding_the_picture(self):
        iu.check_upload_size(self.png(4000, 3000))
        with self.assertRaises(iu.ImageTooLargeError):
            iu.check_upload_size(self.png(9000, 9000))  # 81 MP, a few hundred bytes of PNG

    def test_a_decompression_bomb_is_refused_too(self):
        with self.assertRaises(iu.ImageTooLargeError):
            iu.check_upload_size(self.png(20000, 10000))  # 200 MP: Pillow's own error

    def test_bytes_that_are_no_image_are_left_to_the_decoder(self):
        iu.check_upload_size(b"not an image")
        iu.check_upload_size(b"")


if __name__ == "__main__":
    unittest.main()
