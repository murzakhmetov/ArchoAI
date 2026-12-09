import os
import sys
import unittest

os.environ["SCAN_WHITE_CARD"] = "/nonexistent/white_balance.json"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np

import depth_scan as ds
import turntable_axis


class Shot:
    def __init__(self, depth, intrinsics, up):
        self.depth, self.intrinsics, self.up = depth, intrinsics, up


class TurntableAxisTests(unittest.TestCase):
    def test_the_circle_through_the_rim_ignores_stray_points(self):
        rng = np.random.default_rng(0)
        a = rng.uniform(0.3, 2.8, 400)
        points = np.c_[12 + 123.5 * np.cos(a), -268 + 123.5 * np.sin(a)] + rng.normal(0, 0.4, (400, 2))
        points[:40] += rng.uniform(15, 40, (40, 2))  # the artifact's shadow at the rim
        centre, radius, residual = turntable_axis._fit_circle(points)
        self.assertAlmostEqual(radius, 123.5, delta=0.5)
        self.assertLess(np.abs(centre - [12, -268]).max(), 0.6)
        self.assertLess(residual, 1.0)

    def test_no_coloured_turntable_no_size(self):
        image = np.full((300, 400, 3), 200, np.uint8)          # a grey table: no rim to find
        mask = np.zeros((300, 400), bool)
        mask[80:220, 150:250] = True
        shot = Shot(np.full((48, 64), 300, np.uint16), [[46, 0, 32], [0, 46, 24], [0, 0, 1]], [0.0, -0.86, -0.5])
        self.assertIsNone(turntable_axis.sizes([shot] * 4, [image] * 4, [mask] * 4))

    def test_too_few_views_no_size(self):
        self.assertIsNone(turntable_axis.sizes([], [], []))

    def test_the_outline_height_when_no_depth_reached_the_top(self):
        views = [ds.Measurement(95, 90, top_missing=True, outline=125) for _ in range(6)]
        self.assertEqual(ds.combine(views)[2], 125)
        views[0] = ds.Measurement(118, 90, top_missing=False, outline=125)
        self.assertEqual(ds.combine(views)[2], 118)


if __name__ == "__main__":
    unittest.main()
