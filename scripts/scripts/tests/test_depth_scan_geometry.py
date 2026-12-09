"""Geometry of depth_scan.py swept over artifact shape, size, distance and camera tilt: which plane is
the turntable top (table_plane, finding prop-1) and the size of one view when the camera looks down
steeply (measure, finding prop-5). Synthetic OAK-D depth maps (perfect or with stereo-like noise) of an
upright cylinder or a ball standing on a flat table, plus the real OAK-D views in docs/evidence when
they are there. Plain sweeps instead of hypothesis: CI installs only requirements-scanner.txt.

Run from scripts/scripts:  python -m pytest tests/test_depth_scan_geometry.py -q
"""
import os
os.environ["SCAN_WHITE_CARD"] = "/nonexistent/white_balance.json"  # tests never use the Pi's own calibration
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import depth_scan as ds  # noqa: E402
import scan_views  # noqa: E402
from oak_camera import Shot  # noqa: E402

FX = 466.0
K = np.array([[FX, 0, 320.0], [0, FX, 240.0], [0, 0, 1.0]])
_YS, _XS = np.mgrid[0:480, 0:640]
RAYS = np.stack([(_XS - 320) / FX, (_YS - 240) / FX, np.ones((480, 640))], axis=-1)
EVIDENCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
                        "docs", "evidence", "2026-12-03-oak-turntable")


def up_vector(tilt_deg):
    """"Up" in camera coordinates (x right, y down, z forward) when the camera looks down by tilt_deg."""
    t = np.radians(tilt_deg)
    return np.array([0.0, -np.cos(t), -np.sin(t)])


def scene(shape, size, distance, tilt, table_depth):
    """(depth in mm, silhouette, up, real height in mm) of an upright cylinder (radius ``size``, three
    times as tall) or a ball (radius ``size``) standing on a flat table, its middle on the optical axis
    ``distance`` mm away. table_depth=False: a plain table top that gives the stereo no depth at all."""
    up = up_vector(tilt)
    along_up = RAYS @ up
    centre = np.array([0.0, 0.0, float(distance)])
    with np.errstate(divide="ignore", invalid="ignore"):
        if shape == "cylinder":
            height = 3 * size
            base = centre - 0.5 * height * up
            # side: distance from the axis (through base, along up) is the radius, 0..height above base
            across = RAYS - along_up[..., None] * up
            base_across = -base - (-base @ up) * up
            a = (across * across).sum(-1)
            b = 2 * (across @ base_across)
            disc = b * b - 4 * a * (base_across @ base_across - size ** 2)
            hit = (disc >= 0) & (a > 1e-12)
            s = np.where(hit, (-b - np.sqrt(np.where(hit, disc, 0))) / np.where(hit, 2 * a, 1), np.inf)
            level = s * along_up - base @ up
            s_side = np.where(hit & (s > 0) & (level >= 0) & (level <= height), s, np.inf)
            s_top = (base @ up + height) / along_up  # the flat top
            rel = RAYS * s_top[..., None] - base
            on_top = (s_top > 0) & ((rel * rel).sum(-1) - (rel @ up) ** 2 <= size ** 2)
            s_art = np.minimum(s_side, np.where(on_top, s_top, np.inf))
        else:
            height = 2 * size
            base = centre - size * up
            a = (RAYS * RAYS).sum(-1)
            b = -2 * (RAYS @ centre)
            disc = b * b - 4 * a * (centre @ centre - size ** 2)
            s_art = np.where(disc >= 0, (-b - np.sqrt(np.maximum(disc, 0))) / (2 * a), np.inf)
        silhouette = np.isfinite(s_art)
        depth = np.zeros(along_up.shape)
        if table_depth:
            s_table = (base @ up) / along_up
            depth = np.where((s_table > 0) & (s_table < 1500), s_table, 0.0)
    depth = np.where(silhouette, s_art, depth)
    return np.clip(np.round(depth), 0, 65535).astype(np.uint16), silhouette, up, height


def noisy(depth, seed, sigma=2.0, holes=0.2):
    """Stereo-like depth: Gaussian noise and a share of pixels without depth."""
    rng = np.random.default_rng(seed)
    d = depth.astype(float)
    m = d > 0
    d[m] += rng.normal(0, sigma, m.sum())
    d[m & (rng.random(d.shape) < holes)] = 0
    return np.clip(np.round(d), 0, 65535).astype(np.uint16)


# shape, size (mm), distance (mm), tilt (degrees): the artifact is in view and in the stereo range
CASES = [(shape, size, distance, tilt) for shape in ("cylinder", "ball") for size in (40, 60)
         for distance in (300, 450) for tilt in (0, 10, 20, 30)]


class PlainTableTests(unittest.TestCase):
    """prop-1: a plain turntable top gives no depth, so the artifact is the only depth in the middle.
    A horizontal slice of it (its flat top, a band of its wall, the bottom of a round body) holds as
    many depth points as a table would and was taken for the table: everything below it was cut off."""

    def test_no_slice_of_the_artifact_is_taken_for_the_table(self):
        for case in CASES + [("cylinder", 40, 250, 25), ("ball", 50, 300, 20)]:
            with self.subTest(case=case):
                depth, silhouette, up, _ = scene(*case, table_depth=False)
                det = ds.find_object(depth, K, up)
                self.assertIsNotNone(det, "artifact not found")
                self.assertIsNone(det.plane, "the table gives no depth: this plane is a slice of the artifact")
                kept = (det.mask & silhouette).sum() / silhouette.sum()
                self.assertGreater(kept, 0.97, "part of the artifact was cut off")

    def test_noisy_depth_on_a_plain_table(self):
        for case in CASES[::3]:
            with self.subTest(case=case):
                depth, silhouette, up, _ = scene(*case, table_depth=False)
                det = ds.find_object(noisy(depth, seed=sum(case[1:])), K, up)
                self.assertIsNotNone(det, "artifact not found")
                self.assertIsNone(det.plane, "the table gives no depth: this plane is a slice of the artifact")

    def test_height_on_a_plain_table(self):
        for case in CASES:
            with self.subTest(case=case):
                depth, silhouette, up, real = scene(*case, table_depth=False)
                det = ds.find_object(depth, K, up)
                self.assertIsNotNone(det, "artifact not found")
                height, _ = ds.measure(ds.with_mask(det, silhouette), depth, K, up)
                if case[0] == "cylinder":
                    self.assertAlmostEqual(height, real, delta=0.06 * real)
                else:
                    # the bottom of a ball is hidden from a camera that looks down, and without depth on
                    # the table there is nothing to measure it from: up to ~20 % short at 30 degrees
                    self.assertTrue(0.75 * real < height < 1.02 * real, f"height {height:.1f} of {real} mm")


class TablePlaneTests(unittest.TestCase):
    """The turntable top that does give depth (texture, a mat) is still found, also with stereo noise."""

    def test_table_with_depth_is_found_and_the_height_measured_from_it(self):
        for case in CASES[::2]:
            for seed in (None, 7):
                with self.subTest(case=case, seed=seed):
                    depth, silhouette, up, real = scene(*case, table_depth=True)
                    if seed is not None:
                        depth = noisy(depth, seed)
                    det = ds.find_object(depth, K, up)
                    self.assertIsNotNone(det, "artifact not found")
                    self.assertIsNotNone(det.plane, "the table was not found")
                    normal, offset = det.plane
                    shape, size, distance, _ = case
                    base = np.array([0.0, 0.0, distance]) - (1.5 if shape == "cylinder" else 1.0) * size * up
                    self.assertGreater(normal @ up, np.cos(np.radians(1.0)), "the plane is not level")
                    self.assertAlmostEqual(offset, base @ up, delta=3, msg="the plane is not the table top")
                    height, _ = ds.measure(ds.with_mask(det, silhouette), depth, K, up)
                    self.assertAlmostEqual(height, real, delta=max(4, 0.06 * real))

    def test_points_of_the_artifact_alone_give_no_table(self):
        # the flat top of a cylinder seen from above, or a band of its wall seen from the side, holds
        # more than MIN_TABLE_SHARE of its depth points; the artifact goes on below both
        for tilt in (0, 15, 30):
            with self.subTest(tilt=tilt):
                depth, silhouette, up, _ = scene("cylinder", 50, 350, tilt, table_depth=False)
                ys, xs = np.nonzero(depth)
                z = depth[ys, xs].astype(float)
                points = np.stack([(xs - 320) * z / FX, (ys - 240) * z / FX, z], axis=1)
                self.assertIsNone(ds.table_plane(points, up, artifact=points))


@unittest.skipUnless(os.path.isdir(EVIDENCE), "docs/evidence with the real OAK-D views is not here")
class RealTurntableTests(unittest.TestCase):
    """The real OAK-D views of a pot on the turntable (docs/evidence/2026-12-03-oak-turntable): its top
    gives depth and must stay the table in every view (ruler: height 99 mm)."""

    def test_the_turntable_top_is_found_in_every_view(self):
        for turn in ("scan_pot", "accuracy_fresh_turn"):
            measurements = []
            for i in range(6):
                with self.subTest(turn=turn, view=i):
                    raw = np.load(os.path.join(EVIDENCE, turn, "raw", f"view_{i}_depth.npz"))
                    depth, k, up = raw["depth"], raw["K"], np.asarray(raw["up"], float)
                    det = ds.find_object(depth, k, up)
                    self.assertIsNotNone(det)
                    self.assertIsNotNone(det.plane, "the turntable top was not found")
                    self.assertGreater(det.plane[0] @ (up / np.linalg.norm(up)), np.cos(np.radians(10)))
                    measurements.append(ds.measure(det, depth, k, up))
            height = ds.combine(measurements)[2]
            self.assertTrue(99 <= height <= 119, f"{turn}: height {height} mm (ruler 99 mm)")


class SteepViewTests(unittest.TestCase):
    """prop-5: looking (nearly) straight down, the vertical plane that measure() puts the outline on is
    seen edge-on: rays that hardly meet it made the width kilometres (85 degrees) or zero (90)."""

    def size_at(self, tilt, distance=300):
        depth, silhouette, up, _ = scene("cylinder", 40, distance, tilt, table_depth=True)
        det = ds.find_object(depth, K, up)
        self.assertIsNotNone(det, f"artifact not found at {tilt} degrees")
        return ds.measure(ds.with_mask(det, silhouette), depth, K, up)

    def test_views_steeper_than_the_limit_are_not_measured(self):
        for tilt in (61, 65, 70, 75, 80, 85, 88, 90):
            for distance in (250, 350):
                with self.subTest(tilt=tilt, distance=distance):
                    self.assertIsNone(self.size_at(tilt, distance))

    def test_size_is_right_or_refused_at_every_tilt(self):
        for tilt in range(0, 91, 5):
            with self.subTest(tilt=tilt):
                size = self.size_at(tilt)
                if tilt <= 60:  # the limit (MAX_MEASURE_TILT_DEG); the guide asks for 10..40 degrees
                    self.assertIsNotNone(size)
                if size is not None:
                    height, width = size
                    self.assertAlmostEqual(height, 120, delta=0.06 * 120)
                    self.assertAlmostEqual(width, 80, delta=0.06 * 80)

    def test_scan_says_why_a_steep_view_has_no_size(self):
        ok, jpeg = cv2.imencode(".jpg", np.full((480, 640, 3), 200, np.uint8))
        depth, _, up, _ = scene("cylinder", 40, 300, 85, table_depth=True)
        shots = [Shot(jpeg=jpeg.tobytes(), depth=depth, intrinsics=K, up=up) for _ in range(2)]
        lines = []
        views = scan_views.prepare(shots, log=lines.append)
        self.assertIsNone(views.dimensions)
        self.assertEqual(views.row_fields(), {})
        note = "view 1: no size (the camera looks down 85 degrees, sizes need 60 or less)"
        self.assertIn(note, views.notes)
        self.assertIn("  " + note, lines)


if __name__ == "__main__":
    unittest.main()
