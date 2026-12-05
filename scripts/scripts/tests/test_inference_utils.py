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


if __name__ == "__main__":
    unittest.main()
