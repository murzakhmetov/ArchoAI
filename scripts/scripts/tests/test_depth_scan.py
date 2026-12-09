"""Unit tests for the OAK-D Lite part of the turntable scanner: depth_scan.py (segmentation and size),
glb_scale.py (real-scale 3D model), scan_views.py and oak_camera.median_depth. No camera is used:
synthetic depth maps and photos of a cylinder on a green table.

Run from scripts/scripts:  python -m unittest discover -s tests -v
"""
import json
import os
os.environ["SCAN_WHITE_CARD"] = "/nonexistent/white_balance.json"  # tests never use the Pi's own calibration
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import depth_scan as ds  # noqa: E402
import glb_scale  # noqa: E402
import scan_views  # noqa: E402
from oak_camera import Shot, median_depth  # noqa: E402

FX = 466.0
K = np.array([[FX, 0, 320], [0, FX, 240], [0, 0, 1]])


def cylinder_depth(width_mm=70, height_mm=100, distance=300, shift_x=0, background=None):
    """Depth (640 x 480) of an upright box-like artifact in the middle; optional far background."""
    depth = np.zeros((480, 640), np.uint16)
    if background:
        depth[:200] = background
    half_w = int(round(width_mm / 2 * FX / distance))
    half_h = int(round(height_mm / 2 * FX / distance))
    depth[240 - half_h:240 + half_h, 320 + shift_x - half_w:320 + shift_x + half_w] = distance
    return depth


def scene(width, height, half_w=54, half_h=77):
    image = np.full((height, width, 3), (205, 190, 180), np.uint8)
    s = width / 640
    cv2.ellipse(image, (width // 2, int(410 * s)), (int(330 * s), int(110 * s)), 0, 0, 360, (60, 190, 40), -1)
    cv2.rectangle(image, (width // 2 - int(half_w * s), int((240 - half_h) * s)),
                  (width // 2 + int(half_w * s), int((240 + half_h) * s)), (70, 110, 180), -1)
    return image


class FindAndMeasureTests(unittest.TestCase):

    def test_finds_the_artifact_in_front_of_a_far_background(self):
        det = ds.find_object(cylinder_depth(background=1400), K)
        self.assertIsNotNone(det)
        self.assertAlmostEqual(det.distance_mm, 300)
        x0, y0, x1, y1 = det.box
        self.assertTrue(x0 < 320 < x1 and y0 < 240 < y1)
        self.assertFalse(det.mask[:100].any(), "the background is not part of the artifact")

    def test_size_of_one_view(self):
        det = ds.find_object(cylinder_depth(80, 120), K)
        height, width = ds.measure(det, cylinder_depth(80, 120), K)
        self.assertAlmostEqual(height, 120, delta=3)
        self.assertAlmostEqual(width, 80, delta=3)

    def test_size_does_not_depend_on_the_distance(self):
        for distance in (250, 400, 600):
            depth = cylinder_depth(70, 100, distance)
            height, width = ds.measure(ds.find_object(depth, K), depth, K)
            self.assertAlmostEqual(height, 100, delta=4, msg=distance)
            self.assertAlmostEqual(width, 70, delta=4, msg=distance)

    def test_too_close_or_empty_gives_nothing(self):
        self.assertIsNone(ds.find_object(np.zeros((480, 640), np.uint16), K))
        self.assertIsNone(ds.find_object(cylinder_depth(distance=150), K), "closer than the stereo works")

    def test_object_off_centre_is_still_found_when_it_touches_the_middle(self):
        self.assertIsNotNone(ds.find_object(cylinder_depth(shift_x=60), K))

    def test_views_whose_depth_missed_the_top_leave_the_height_to_the_others(self):
        # a glossy neck without depth: 98 mm in five views, 117 mm in the one that saw it
        views = [ds.Measurement(98, 90, top_missing=True)] * 5 + [ds.Measurement(117, 89)]
        self.assertEqual(ds.combine(views)[2], 117)
        self.assertEqual(ds.combine([ds.Measurement(98, 90, top_missing=True)] * 2)[2], 98,
                         "no view saw the top: the depth heights are still better than none")
        self.assertEqual(ds.combine([(100, 80), None, (110, 80), None])[2], 105, "plain tuples still work")
        h, w = ds.Measurement(1.0, 2.0)
        self.assertEqual((h, w), (1.0, 2.0))

    def test_combine_views_of_one_turn(self):
        # an oval artifact: 90 mm one way, 60 mm the other, 100 mm tall
        views = [(100, 90), (101, 75), (99, 62), (100, 90), (100, 76), (100, 60)]
        self.assertEqual(ds.combine(views), (90, 60, 100))
        self.assertEqual(ds.combine([None, (50, 40)]), (40, 40, 50))
        # one view caught some background (130 mm): its opposite view (90 mm) wins
        views[0] = (100, 130)
        self.assertEqual(ds.combine(views), (90, 60, 100))
        self.assertIsNone(ds.combine([None, None]))

    def test_table_seen_from_above_is_not_the_artifact(self):
        # camera 35 degrees down: the table top is as close as the artifact's front (real case: a pot)
        t = np.radians(35)
        up = np.array([0.0, -np.cos(t), -np.sin(t)])
        h, w = 480, 640
        ys, xs = np.mgrid[0:h, 0:w]
        rays = np.stack([(xs - 320) / FX, (ys - 240) / FX, np.ones((h, w))], axis=-1)
        table_point = np.array([0.0, 0.0, 300.0])  # the table plane passes 300 mm in front of the camera
        scale = (table_point @ up) / (rays @ up)  # ray-plane intersection, plane normal = up
        depth = np.where((scale > 0) & (scale < 1500), scale, 0).astype(np.uint16)
        # an artifact 80 mm wide, standing on the table in the middle, closer than the table behind it
        art = (abs(xs - 320) < 60) & (ys > 150) & (ys < 260)
        depth[art] = 260
        det = ds.find_object(depth, K, up)
        self.assertIsNotNone(det)
        x0, y0, x1, y1 = det.box
        self.assertTrue(255 <= x0 and x1 <= 385 and y1 <= 270, det.box)
        self.assertAlmostEqual(det.distance_mm, 260, delta=1)
        plain = ds.find_object(depth, K)  # without "up" the table would be picked as well
        self.assertGreater(plain.mask.sum(), det.mask.sum())

    def test_up_and_tilt(self):
        imu_to_camera = np.diag([1.0, -1.0, -1.0, 1.0])  # as read from this OAK-D Lite
        up = ds.up_from_accelerometer([0.0, 9.81, 0.0], imu_to_camera)
        np.testing.assert_allclose(up, [0, -1, 0], atol=1e-9)
        self.assertAlmostEqual(ds.tilt_degrees(up), 0, places=6)
        t = np.radians(20)
        self.assertAlmostEqual(ds.tilt_degrees([0, -np.cos(t), -np.sin(t)]), 20, places=6)

    def test_height_uses_the_up_direction(self):
        # camera looking down 30 degrees: the measured height must still be the real height
        depth = cylinder_depth(70, 100)
        det = ds.find_object(depth, K)
        t = np.radians(30)
        level, _ = ds.measure(det, depth, K, [0, -1, 0])
        tilted, _ = ds.measure(det, depth, K, [0, -np.cos(t), -np.sin(t)])
        self.assertAlmostEqual(tilted, level * np.cos(t), delta=2)

    def test_guide_hints(self):
        ok = ds.guide(ds.find_object(cylinder_depth(70, 100, 300), K), [0, -np.cos(0.55), -np.sin(0.55)])
        self.assertTrue(all(good for _, good in ok), ok)
        far = ds.guide(ds.find_object(cylinder_depth(70, 100, 900), K), None)
        self.assertIn("closer", far[0][0])
        flat = ds.guide(ds.find_object(cylinder_depth(), K), [0, -1, 0])
        self.assertTrue(any("tilt down" in text for text, _ in flat))
        self.assertFalse(ds.guide(None, None)[0][1])


class CutoutTests(unittest.TestCase):

    def test_refined_mask_follows_the_artifact(self):
        image = scene(1600, 1200)
        coarse = ds.find_object(cylinder_depth(), K).mask
        mask = ds.refine_mask(image, coarse)
        self.assertEqual(mask.shape, (1200, 1600))
        self.assertTrue(mask[600, 800], "the middle of the artifact")
        self.assertFalse(mask[1100, 800], "the green table is background")
        self.assertFalse(mask[50, 50], "the room is background")

    def test_thin_strips_beside_the_artifact_are_cut_off(self):
        # a window sill behind the artifact, stuck to its side, made Tripo model "ears"
        mask = np.zeros((400, 400), np.uint8)
        mask[100:380, 120:280] = 1          # the artifact
        mask[60:100, 185:215] = 1           # its neck (depth saw it)
        mask[180:190, 0:120] = 1            # a sill strip, no depth
        seed = np.zeros_like(mask)
        seed[150:350, 150:250] = 1
        seed[60:100, 185:215] = 1
        out = ds.drop_thin_parts(mask, seed, protect=seed)
        self.assertFalse(out[185, 40], "the strip is gone")
        self.assertTrue(out[80, 200], "the neck stays")
        self.assertTrue(out[240, 200] and out[240, 125], "the body keeps its outline")

    def test_the_shadow_on_a_coloured_turntable_is_table(self):
        # a green turntable under a cyan room light; the dark-red artifact's shadow on it is a darker,
        # greyer green that the plain colour distance missed (the cut-out got a "skirt")
        small = np.zeros((300, 400, 3), np.uint8)
        small[:] = (235, 225, 170)                 # bluish-white desk (saturated a little)
        cv2.ellipse(small, (200, 220), (190, 70), 0, 0, 360, (150, 165, 0), -1)  # green-cyan turntable
        cv2.ellipse(small, (200, 215), (60, 15), 0, 0, 360, (75, 85, 20), -1)    # its shadow
        small[60:210, 150:250] = (60, 40, 90)      # dark red artifact
        seed = np.zeros((300, 400), np.uint8)
        seed[80:150, 170:230] = 1
        table = ds.table_like(small, seed)
        self.assertTrue(table[260, 200], "the turntable")
        self.assertTrue(table[215, 135], "the shadow on it")
        self.assertFalse(table[180, 200], "the artifact")
        self.assertFalse(table[20, 20], "the desk")

    def test_the_table_mirrored_on_a_glaze_is_the_artifact_not_the_table(self):
        # measured on a maroon jar: table L 160 a -41; its shadow L 102-125, the same green; the jar's
        # lower edge L 80-112, a -12..-26 (the table mirrored), behind a sharp step from the lit table
        small = np.zeros((300, 400, 3), np.uint8)
        small[:] = (200, 200, 205)                                                   # grey room
        cv2.ellipse(small, (200, 220), (190, 70), 0, 0, 360, (146, 172, 19), -1)    # lit turntable
        shadow = np.zeros((300, 400), np.uint8)
        cv2.ellipse(shadow, (200, 262), (70, 18), 0, 0, 360, 255, -1)
        shadow = cv2.GaussianBlur(shadow, (0, 0), 8) / 255.0                         # a soft shadow
        small[:] = (small * (1 - 0.35 * shadow[..., None])).astype(np.uint8)
        small[70:250, 140:260] = (70, 51, 44)                                        # the dark jar
        small[150:250, 140:156] = (96, 100, 34)                                      # its edges mirror
        small[150:250, 244:260] = (96, 100, 34)                                      # the table
        seed = np.zeros((300, 400), np.uint8)
        seed[90:230, 165:235] = 1
        table = ds.table_like(small, seed)
        self.assertTrue(table[200, 60], "the lit turntable")
        self.assertTrue(table[262, 200], "the soft shadow in front of the jar")
        self.assertFalse(table[200, 147] or table[200, 252], "the mirrored band is the jar")
        self.assertFalse(table[200, 200], "the jar")
        mask = ds.refine_mask(cv2.resize(small, (1000, 750), interpolation=cv2.INTER_NEAREST),
                              seed.astype(bool))
        width = np.count_nonzero(mask[int(200 * 2.5)])
        self.assertGreater(width, 0.9 * 120 * 2.5, "the cut-out keeps the jar's full width at its foot")

    def test_a_lit_floor_of_the_table_colour_behind_the_table_stays_background(self):
        small = np.zeros((300, 400, 3), np.uint8)
        small[:] = (235, 225, 170)                                                   # cyan floor
        small[:60] = (240, 235, 235)
        cv2.ellipse(small, (200, 220), (190, 70), 0, 0, 360, (150, 165, 0), -1)
        cv2.ellipse(small, (200, 220), (190, 70), 0, 0, 360, (60, 70, 0), 2)         # its rim: an edge
        small[255:285, 20:70] = (150, 165, 0)       # floor in the table's colour, beyond the rim, as light
        small[60:210, 150:250] = (60, 40, 90)
        seed = np.zeros((300, 400), np.uint8)
        seed[80:200, 170:230] = 1
        table = ds.table_like(small, seed)
        self.assertTrue(table[240, 60], "the turntable")
        self.assertTrue(table[270, 45], "as light as the table: still the table's colour, not the artifact")

    @staticmethod
    def turn_scene(views=6, noise_seed=0):
        """One turn of a round maroon jar with light rings on a green turntable, a light shelf edge in
        the room behind it at the jar's shoulder: the same photo every view (a round jar), sensor noise."""
        rng = np.random.default_rng(noise_seed)
        base = np.full((750, 1000, 3), (200, 200, 205), np.uint8)
        base[300:340] = (236, 230, 238)                                               # the shelf edge
        cv2.ellipse(base, (500, 600), (480, 160), 0, 0, 360, (146, 172, 19), -1)      # the turntable
        base[150:620, 400:600] = (70, 51, 44)                                         # the jar
        base[250:270, 400:600] = (225, 215, 228)                                      # its light rings
        base[350:370, 400:600] = (225, 215, 228)
        images = [np.clip(base + rng.normal(0, 1.5, base.shape), 0, 255).astype(np.uint8) for _ in range(views)]
        jar = np.zeros((750, 1000), bool)
        jar[150:620, 400:600] = True
        seed = np.zeros((750, 1000), bool)
        seed[200:580, 430:570] = True
        return images, jar, seed

    def test_the_room_caught_in_one_view_is_taken_out(self):
        images, jar, seed = self.turn_scene()
        masks = [jar.copy() for _ in images]
        masks[2][300:340, 600:700] = True   # GrabCut took the shelf edge for a light ring: a "handle"
        leaks = ds.backdrop_leaks(images, masks, [seed] * len(images))
        self.assertEqual([i for i, leak in enumerate(leaks) if leak is not None], [2])
        self.assertGreater(leaks[2][300:340, 610:700].mean(), 0.9)
        self.assertFalse(leaks[2][jar].any(), "nothing of the jar")
        fixed = ds.without_leak(masks[2], leaks[2], seed)
        self.assertLess(np.count_nonzero(fixed ^ jar), 0.01 * jar.sum())

    def test_a_part_only_one_view_sees_sideways_stays(self):
        images, jar, seed = self.turn_scene()
        masks = [jar.copy() for _ in images]
        images[0][280:360, 600:680] = (40, 60, 90)   # a handle, turned toward the camera in the others
        masks[0][280:360, 600:680] = True
        leaks = ds.backdrop_leaks(images, masks, [seed] * len(images))
        self.assertTrue(all(leak is None for leak in leaks))

    def test_wrong_masks_in_a_few_views_take_nothing_from_the_others(self):
        images, jar, seed = self.turn_scene()
        masks = [jar.copy() for _ in images]
        for i in (4, 5):
            masks[i][150:300, 520:600] = False   # two views lost the jar's shoulder
        for i in (3, 4, 5):
            masks[i][540:620] = False            # three lost its foot (in front of the table)
        leaks = ds.backdrop_leaks(images, masks, [seed] * len(images), views=[0, 1, 2])
        self.assertTrue(all(leak is None for leak in leaks))

    def test_a_clipped_highlight_stays_white_after_the_white_balance(self):
        image = np.full((40, 40, 3), (200, 120, 110), np.uint8)   # a cool light on a maroon glaze
        image[10:20, 10:20] = 255                                  # its shine, clipped
        image[25:30, 25:30] = (250, 248, 246)                      # almost clipped
        fixed = ds.apply_gains(image, (0.67, 1.0, 1.06))
        self.assertEqual(fixed[15, 15].tolist(), [255, 255, 255], "no yellow speck")
        near = fixed[27, 27].astype(int)
        self.assertLess(near.max() - near.min(), 30, "nearly clipped: nearly grey")
        self.assertEqual(fixed[35, 35].tolist(), [134, 120, 117], "the rest as before")

    def test_colour_mask_without_depth(self):
        mask = ds.colour_mask(scene(1600, 1200))
        self.assertIsNotNone(mask)
        self.assertTrue(mask[600, 800])
        self.assertFalse(mask[50, 50])

    def test_square_crop_and_png(self):
        image = scene(1600, 1200)
        mask = ds.refine_mask(image, ds.find_object(cylinder_depth(), K).mask)
        box = ds.square_box([mask], image.shape)
        x0, y0, x1, y1 = box
        self.assertEqual(x1 - x0, y1 - y0)
        self.assertTrue(0 <= x0 and x1 <= 1600 and 0 <= y0 and y1 <= 1200)
        png = ds.cutout_png(image, mask, box)
        rgba = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)
        self.assertEqual(rgba.shape[2], 4)
        self.assertEqual(rgba[rgba.shape[0] // 2, rgba.shape[1] // 2, 3], 255, "the artifact is opaque")
        self.assertEqual(rgba[2, 2, 3], 0, "the corner is transparent")

    def test_webp_cutout_is_small_and_keeps_the_transparency(self):
        image = scene(1600, 1200)
        mask = ds.refine_mask(image, ds.find_object(cylinder_depth(), K).mask)
        box = ds.square_box([mask], image.shape)
        webp = ds.cutout_webp(image, mask, box)
        self.assertEqual(webp[:4] + webp[8:12], b"RIFFWEBP")
        rgba = cv2.imdecode(np.frombuffer(webp, np.uint8), cv2.IMREAD_UNCHANGED)
        self.assertEqual(rgba.shape[2], 4)
        self.assertLessEqual(max(rgba.shape[:2]), 1024)
        self.assertGreater(rgba[rgba.shape[0] // 2, rgba.shape[1] // 2, 3], 250, "the artifact is opaque")
        self.assertLess(rgba[2, 2, 3], 5, "the corner is transparent")
        self.assertLess(len(webp), len(ds.cutout_png(image, mask, box, max_side=1024)))

    def test_square_box_of_a_mask_off_the_sampling_grid(self):
        # prop-8: no pixel of the mask on the 4-pixel grid used to raise ValueError (zero-size minimum)
        for y, x in ((1, 1), (3, 5), (479, 639), (2, 2)):
            with self.subTest(pixel=(y, x)):
                mask = np.zeros((480, 640), bool)
                mask[y, x] = True
                x0, y0, x1, y1 = ds.square_box([mask], mask.shape)
                self.assertEqual(x1 - x0, y1 - y0)
                self.assertTrue(0 <= x0 <= x <= x1 <= 640 and 0 <= y0 <= y <= y1 <= 480)

    def test_each_tripo_view_has_the_artifact_in_its_middle(self):
        # an artifact off the turntable's axis moved left and right in the shared box: crooked models
        mask = np.zeros((300, 400), bool)
        mask[100:200, 310:390] = True
        box = (100, 50, 300, 250)
        x0, y0, x1, y1 = ds.centred_box(mask, box)
        self.assertEqual((x1 - x0, y1 - y0), (200, 200), "the same size")
        self.assertAlmostEqual((x0 + x1) / 2, 350, delta=2)
        self.assertAlmostEqual((y0 + y1) / 2, 150, delta=2)
        image = np.full((300, 400, 3), 200, np.uint8)
        part = ds.crop(image, (x0, y0, x1, y1))
        self.assertEqual(part.shape, (200, 200, 3), "a box past the photo is padded")
        self.assertEqual(int(part[100, 199, 0]), 0, "with zeros (transparent in a cut-out)")
        self.assertEqual(int(part[100, 0, 0]), 200)
        self.assertEqual(ds.centred_box(np.zeros((300, 400), bool), box), box)

    def test_white_balance_from_the_backdrop(self):
        # a cool LED light: white wall B 230 / R 119, and Tripo made a maroon jar blue
        image = np.full((400, 400, 3), (230, 173, 119), np.uint8)
        image[150:380, 150:250] = (117, 62, 60)      # the jar
        image[300:400, :150] = (150, 165, 0)        # green table below (not used)
        mask = np.zeros((400, 400), bool)
        mask[150:380, 150:250] = True
        gains = ds.white_balance_gains(image, mask)
        self.assertIsNotNone(gains)
        fixed = ds.apply_gains(image, gains)
        b, g, r = (int(v) for v in fixed[50, 50])
        self.assertLessEqual(max(abs(b - g), abs(r - g)), 2, "the wall is grey")
        self.assertGreater(int(fixed[200, 200, 2]), int(image[200, 200, 2]), "the jar is redder")
        self.assertIsNone(ds.white_balance_gains(image, np.zeros((400, 400), bool)))
        top = np.zeros((400, 400), bool)
        top[2:300, 150:250] = True
        self.assertIsNone(ds.white_balance_gains(image, top), "no backdrop above the artifact")
        dark = np.full((400, 400, 3), 20, np.uint8)
        self.assertIsNone(ds.white_balance_gains(dark, mask), "a dark backdrop says nothing")

    def test_white_balance_of_a_turn_is_one_setting(self):
        image = np.full((400, 400, 3), (230, 173, 119), np.uint8)
        mask = np.zeros((400, 400), bool)
        mask[150:380, 150:250] = True
        gains = scan_views.white_balance([image, image, image], [mask, None, mask])
        self.assertAlmostEqual(float(gains[2]), 173 / 119, places=2)
        grey = np.full((400, 400, 3), 180, np.uint8)
        self.assertIsNone(scan_views.white_balance([grey], [mask]), "a grey backdrop: photos stay")
        with mock.patch.dict(os.environ, {"SCAN_WHITE_BALANCE": "0"}):
            self.assertIsNone(scan_views.white_balance([image], [mask]))

    def test_a_white_sheet_calibration_comes_first(self):
        import tempfile
        import white_card
        image = np.full((400, 400, 3), (230, 173, 119), np.uint8)
        mask = np.zeros((400, 400), bool)
        mask[150:380, 150:250] = True
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "white_balance.json")
            sheet = np.array([209.0, 139.0, 131.0])     # a sheet under a cool LED light at 6500 K
            gains = white_card.gains_of(sheet)
            self.assertAlmostEqual(float(gains[0]), 139 / 209, places=3)
            white_card.save(gains, 6500, sheet, 16000, path=path)
            with mock.patch.dict(os.environ, {"SCAN_WHITE_CARD": path, "SCAN_WB_KELVIN": "6500"}):
                lines = []
                used = scan_views.white_balance([image], [mask], lines.append)
                np.testing.assert_allclose(used, gains, atol=1e-3)
                self.assertIn("white sheet", lines[0])
            with mock.patch.dict(os.environ, {"SCAN_WHITE_CARD": path, "SCAN_WB_KELVIN": "5000"}):
                used = scan_views.white_balance([image], [mask])
                self.assertAlmostEqual(float(used[2]), 173 / 119, places=2, msg="another setting: the backdrop")
            self.assertIsNone(white_card.load(6500, path=os.path.join(folder, "none.json")))
            with open(path, "w") as f:
                f.write("{broken")
            self.assertIsNone(white_card.load(6500, path=path))
        self.assertIsNone(white_card.gains_of(np.array([250.0, 50.0, 10.0])), "no sheet is that coloured")
        even = np.full((300, 400, 3), (200, 140, 130), np.uint8)
        np.testing.assert_allclose(white_card.sheet_colour(even), (200, 140, 130))
        busy = np.random.default_rng(0).integers(0, 255, (300, 400, 3), dtype=np.uint8)
        self.assertIsNone(white_card.sheet_colour(busy), "no even surface: no sheet")

    def test_the_camera_white_balance_setting(self):
        from oak_camera import white_balance_kelvin
        for value, expected in (("", 6500), ("auto", None), ("5000", 5000), ("99999", 12000), ("x", 6500)):
            with mock.patch.dict(os.environ, {"SCAN_WB_KELVIN": value}):
                self.assertEqual(white_balance_kelvin(), expected, value)

    def table_scene(self, artifact_top):
        image = np.full((400, 600, 3), (200, 200, 200), np.uint8)
        cv2.ellipse(image, (300, 330), (290, 100), 0, 0, 360, (150, 165, 0), -1)  # green-cyan turntable
        image[100:250, 250:350] = artifact_top
        image[250:340, 250:350] = (90, 110, 60)        # its part in front of the table, tinted by it
        mask = np.zeros((400, 600), bool)
        mask[100:340, 250:350] = True
        return image, mask

    def test_the_table_reflection_is_taken_out_of_the_artifact(self):
        image, mask = self.table_scene((60, 40, 90))        # a dark red jar
        out = ds.remove_table_tint(image, mask)
        lab_in = cv2.cvtColor(image, cv2.COLOR_BGR2LAB).astype(int)
        lab_out = cv2.cvtColor(out, cv2.COLOR_BGR2LAB).astype(int)
        self.assertGreater(lab_out[320, 300, 1], lab_in[320, 300, 1] + 10, "the lower part is less green")
        np.testing.assert_array_equal(out[150, 300], image[150, 300], "the upper part keeps its colour")
        np.testing.assert_array_equal(out[380, 20], image[380, 20], "outside the artifact nothing changes")

    def test_an_artifact_of_the_table_colour_keeps_it(self):
        image, mask = self.table_scene((120, 140, 30))      # a green bronze
        np.testing.assert_array_equal(ds.remove_table_tint(image, mask), image)
        grey = np.full((400, 600, 3), 150, np.uint8)
        np.testing.assert_array_equal(ds.remove_table_tint(grey, mask), grey, "a grey table: no colour")

    def test_the_second_pass_moves_a_leaked_edge_to_the_outline(self):
        # the stereo leaked beside a thin neck into the backdrop and was sure foreground for GrabCut
        image = np.full((600, 600, 3), (200, 190, 185), np.uint8)
        image[250:560, 180:420] = (60, 40, 110)          # body
        image[120:250, 270:330] = (60, 40, 110)          # neck
        image[100:130, 250:340] = (60, 40, 110)          # lip
        mask = np.zeros((600, 600), bool)
        mask[250:560, 180:420] = True
        mask[130:250, 270:360] = True                    # neck + backdrop on its right
        mask[100:130, 250:330] = True                    # lip without its right end
        out = ds.snap_edges(image, mask)
        self.assertFalse(out[190, 350], "the backdrop beside the neck is gone")
        self.assertTrue(out[115, 329] and out[115, 252], "the lip stays (its last few pixels may go with the stumps)")
        self.assertTrue(out[400, 300] and out[180, 300], "body and neck stay")
        cv2.setRNGSeed(123)
        np.testing.assert_array_equal(ds.snap_edges(image, mask), out, "the same photo gives the same mask")
        self.assertIs(ds.snap_edges(image, np.zeros((600, 600), bool)).any(), np.False_)

    def test_flatten_background(self):
        image = scene(640, 480)
        mask = np.zeros((480, 640), bool)
        mask[200:280, 300:340] = True
        out = ds.flatten_background(image, mask)
        np.testing.assert_array_equal(out[0, 0], out[470, 10])
        np.testing.assert_array_equal(out[240, 320], image[240, 320])


class ScanViewsTests(unittest.TestCase):

    def shots(self):
        ok, jpeg = cv2.imencode(".jpg", scene(1600, 1200))
        return [Shot(jpeg=jpeg.tobytes(), depth=cylinder_depth(), intrinsics=K, up=np.array([0, -1.0, 0]))
                for _ in range(6)]

    def test_a_tilted_camera_without_the_turntable_top_gives_no_size(self):
        # 15 degrees down, table not found: the outline guess gave 40-164 mm for a 99 mm vessel
        t = np.radians(15)
        shots = self.shots()
        for s in shots:
            s.up = np.array([0, -np.cos(t), -np.sin(t)])
        lines = []
        views = scan_views.prepare(shots, log=lines.append)
        self.assertIsNone(views.dimensions)
        self.assertEqual(views.row_fields(), {})
        self.assertIsNone(views.height_m, "the 3D model must not be scaled by a guessed height")
        self.assertTrue(any("tilted 30-35 degrees" in line for line in lines), lines)

    def test_views_analysed_during_the_capture_give_the_same_result(self):
        shots = self.shots()
        whole = scan_views.prepare(shots, log=lambda line: None)
        analyzed = [scan_views.analyze_shot(shot, i) for i, shot in enumerate(shots)]
        early = scan_views.prepare(shots, log=lambda line: None, analyzed=analyzed, tripo_indexes={0, 1, 3, 4})
        self.assertEqual(early.dimensions, whole.dimensions)
        self.assertEqual(early.photos, whole.photos)
        self.assertEqual([early.tripo[i] for i in (0, 1, 3, 4)], [whole.tripo[i] for i in (0, 1, 3, 4)])
        # a view Tripo does not get is not encoded as a cut-out (time), it keeps its photo
        self.assertEqual(early.tripo[2][2], "image/jpeg")

    def test_the_gemini_photo_is_small(self):
        # Gemini scales images down itself; a full crop only cost upload time on a slow Wi-Fi
        image = scene(4000, 3000)
        jpeg = scan_views.gemini_jpeg(image, (500, 0, 3500, 3000))
        decoded = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(decoded.shape[:2], (scan_views.GEMINI_MAX_SIDE, scan_views.GEMINI_MAX_SIDE))

    def test_oak_views(self):
        views = scan_views.prepare(self.shots(), log=lambda line: None)
        self.assertEqual(len(views.photos), 6)
        self.assertTrue(all(p.startswith(b"\xff\xd8\xff") for p in views.photos))
        # cut-outs with transparency, as WebP (~15x smaller than PNG: they reach Tripo over a slow Wi-Fi)
        self.assertEqual([mime for _, _, mime in views.tripo], ["image/webp"] * 6)
        length, width, height = views.dimensions
        self.assertAlmostEqual(height, 100, delta=5)
        self.assertAlmostEqual(length, 70, delta=5)
        self.assertEqual(views.row_fields(), {"length_mm": length, "width_mm": width, "height_mm": height})
        # the note carries the measured height (99-100 mm for this 100 mm cylinder: its dark foot's
        # edge pixels blend into the green table and count as its shadow, see ds.table_like)
        self.assertIn(f"height {height:.0f} mm", views.gemini_note())
        self.assertGreaterEqual(height, 99)
        side = views.crack_real_size[0]
        self.assertTrue(100 < side < 200, side)  # the square crop around a 100 mm artifact, with margin

    def test_views_without_fresh_depth_or_a_real_up_get_no_size(self):
        # capture-9: a stale depth frame or a guessed gravity axis must not give a (wrong) size
        for field in ("depth_stale", "up_assumed"):
            with self.subTest(field):
                shots = self.shots()
                for shot in shots:
                    setattr(shot, field, True)
                lines = []
                views = scan_views.prepare(shots, log=lines.append)
                self.assertIsNone(views.dimensions)
                self.assertEqual(views.row_fields(), {})
                self.assertEqual(len([n for n in views.notes if "not fresh" in n]), 6, views.notes)
                self.assertEqual(len(views.photos), 6)  # photos and the model are still made

    def test_one_stale_view_leaves_the_others_to_give_the_size(self):
        shots = self.shots()
        shots[2].depth_stale = True
        views = scan_views.prepare(shots, log=lambda line: None)
        self.assertEqual([n for n in views.notes if "view 3" in n], ["view 3: depth/IMU not fresh, no size"])
        self.assertAlmostEqual(views.dimensions[2], 100, delta=5)

    def test_shots_default_to_fresh(self):
        shot = self.shots()[0]
        self.assertFalse(shot.depth_stale or shot.up_assumed)

    def test_webcam_views_are_unchanged(self):
        photos = [b"\xff\xd8\xff1", b"\xff\xd8\xff2"]
        views = scan_views.prepare(photos)
        self.assertEqual(views.photos, photos)
        self.assertEqual(views.tripo[0], (photos[0], "view_1.jpg", "image/jpeg"))
        self.assertIsNone(views.dimensions)
        self.assertEqual(views.row_fields(), {})
        self.assertIsNone(views.gemini_note())

    def test_sizes_the_database_refuses_are_left_out_of_the_row(self):
        # supabase-4: artifacts_dimensions_range_check takes null or more than 0 and less than 5000 mm,
        # and one size outside it makes the database refuse the whole row on every server
        def fields(dimensions):
            return scan_views.ScanViews(photos=[], tripo=[], crack_input=b"", dimensions=dimensions).row_fields()

        self.assertEqual(fields((81.2, 60.4, 35.5)), {"length_mm": 81.2, "width_mm": 60.4, "height_mm": 35.5})
        self.assertEqual(fields((81.2, 60.4, 0.0)), {"length_mm": 81.2, "width_mm": 60.4})  # a flat sherd
        self.assertEqual(fields((-3.0, 10.0, 10.0)), {"width_mm": 10.0, "height_mm": 10.0})
        self.assertEqual(fields((float("nan"), 1.0, float("inf"))), {"width_mm": 1.0})
        self.assertEqual(fields((6000.0, 5000.0, 4999.9)), {"height_mm": 4999.9})
        self.assertEqual(fields((0.1, 0.0, -0.1)), {"length_mm": 0.1})

    def test_refused_height_does_not_scale_the_model(self):
        for height in (0.0, -2.0, float("nan"), 5000.0):
            with self.subTest(height=height):
                views = scan_views.ScanViews(photos=[], tripo=[], crack_input=b"", dimensions=(81.2, 60.4, height))
                self.assertIsNone(views.height_m)
        views = scan_views.ScanViews(photos=[], tripo=[], crack_input=b"", dimensions=(81.2, 60.4, 35.5))
        self.assertAlmostEqual(views.height_m, 0.0355)

    def test_refused_size_is_logged_once_when_measured(self):
        lines = []
        with mock.patch.object(scan_views.ds, "combine", return_value=(81.2, 60.4, 0.0)):
            views = scan_views.prepare(self.shots(), log=lines.append)
        refused = [line for line in lines if "Not stored" in line]
        self.assertEqual(len(refused), 1, lines)
        self.assertIn("height 0.0 mm", refused[0])
        self.assertEqual(views.row_fields(), {"length_mm": 81.2, "width_mm": 60.4})

    def test_guide_draws_nothing_on_the_picture(self):
        class Cam:
            def latest_depth(self):
                return cylinder_depth()

            def up(self):
                return np.array([0, -np.cos(0.55), -np.sin(0.55)])

        frame = np.zeros((768, 1024, 3), np.uint8)
        hints = scan_views.OakGuide(Cam())(frame)
        self.assertTrue(hints and all(ok for _, ok in hints), hints)
        self.assertFalse(frame.any(), "no outline is drawn")


class OakShotFlagsTests(unittest.TestCase):
    """capture-9: OakCamera.shot() says when the depth or "up" is not fresh. The camera itself is a
    stand-in (no depthai): only the buffers and the timing are real."""

    def camera(self, depths, imu_present, up):
        import collections
        import threading
        import oak_camera
        cam = object.__new__(oak_camera.OakCamera)
        cam._lock = threading.Lock()
        cam._depths = collections.deque(depths, maxlen=10)
        cam._q_imu = object() if imu_present else None
        cam.intrinsics = K
        cam._pump = lambda: None
        cam.still = lambda: b"\xff\xd8\xff jpeg"
        cam.up = lambda: up
        return cam

    def shot(self, cam):
        import oak_camera
        with mock.patch.object(oak_camera.time, "sleep", lambda s: None), \
                mock.patch.object(oak_camera, "DEPTH_FRAMES", 2), \
                mock.patch("builtins.print"):
            # the default timeout is 3 s: shorten it so that a stalled stream is quick to detect
            original = cam.averaged_depth
            cam.averaged_depth = lambda after: original(after, frames=2, timeout=0.05)
            return cam.shot()

    def test_a_stalled_depth_stream_is_flagged(self):
        import time
        old = [(time.monotonic() - 100, cylinder_depth())] * 3
        shot = self.shot(self.camera(old, imu_present=True, up=np.array([0, -1.0, 0])))
        self.assertTrue(shot.depth_stale)
        self.assertFalse(shot.up_assumed)

    def test_an_empty_depth_buffer_is_flagged(self):
        shot = self.shot(self.camera([], imu_present=True, up=np.array([0, -1.0, 0])))
        self.assertTrue(shot.depth_stale)
        self.assertFalse(shot.depth.any())

    def test_a_silent_imu_is_flagged_but_no_imu_at_all_is_not(self):
        import time
        fresh = [(time.monotonic() + 100, cylinder_depth())] * 3  # "after" the photo
        silent = self.shot(self.camera(fresh, imu_present=True, up=None))
        self.assertFalse(silent.depth_stale)
        self.assertTrue(silent.up_assumed)
        np.testing.assert_array_equal(silent.up, [0, -1.0, 0])
        none_at_all = self.shot(self.camera(fresh, imu_present=False, up=None))
        self.assertFalse(none_at_all.up_assumed)  # such a camera is assumed level, as before


class MedianDepthTests(unittest.TestCase):

    def test_median_ignores_holes_and_rare_pixels(self):
        a = np.full((2, 2), 300, np.uint16)
        b = a.copy(); b[0, 0] = 0
        c = a.copy(); c[0, 0] = 0; c[1, 1] = 310
        d = np.zeros((2, 2), np.uint16); d[0, 1] = 999; d[0, 0] = 300
        out = median_depth([a, b, c, d])
        self.assertEqual(out[0, 0], 300)  # seen in 2 of 4 frames: kept
        self.assertEqual(out[1, 1], 300)
        self.assertEqual(out[0, 1], 300, "one outlier does not move the median")
        out = median_depth([b, c, np.zeros((2, 2), np.uint16)])
        self.assertEqual(out[0, 0], 0, "seen in no frame")


def tiny_glb(height=1.0, node=None):
    vertices = struct.pack("<9f", -0.5, 0, 0, 0.5, 0, 0, 0, height, 0)
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [node or {"mesh": 0}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                          "min": [-0.5, 0, 0], "max": [0.5, height, 0]}],
           "bufferViews": [{"buffer": 0, "byteLength": 36}], "buffers": [{"byteLength": 36}]}
    body = json.dumps(doc).encode()
    body += b" " * (-len(body) % 4)
    chunks = struct.pack("<I4s", len(body), b"JSON") + body + struct.pack("<I4s", 36, b"BIN\x00") + vertices
    return b"glTF" + struct.pack("<II", 2, 12 + len(chunks)) + chunks


class GlbScaleTests(unittest.TestCase):

    def test_scaled_to_the_measured_height(self):
        out, factor = glb_scale.scale_glb_to_height(tiny_glb(2.0), 0.1)
        self.assertAlmostEqual(factor, 0.05)
        doc, rest = glb_scale._split(out)
        lo, hi = glb_scale.bounds(doc)
        self.assertAlmostEqual(hi[1] - lo[1], 0.1, places=6)
        self.assertEqual(doc["asset"]["extras"]["archoai_height_m"], 0.1)
        self.assertEqual(rest[0][1][:36], tiny_glb(2.0)[-36:], "the mesh data is untouched")
        self.assertEqual(struct.unpack_from("<I", out, 8)[0], len(out), "the GLB length field is right")

    def test_node_transforms_are_respected(self):
        # the mesh node is already scaled x3 and rotated 90 degrees about X (Y becomes Z)
        node = {"mesh": 0, "scale": [3, 3, 3], "rotation": [0.7071068, 0, 0, 0.7071068]}
        doc, _ = glb_scale._split(tiny_glb(1.0, node))
        lo, hi = glb_scale.bounds(doc)
        self.assertAlmostEqual(hi[2] - lo[2], 3.0, places=4)
        self.assertAlmostEqual(hi[1] - lo[1], 0.0, places=4)

    def test_not_a_glb(self):
        with self.assertRaises(ValueError):
            glb_scale.scale_glb_to_height(b"nope", 0.1)


if __name__ == "__main__":
    unittest.main()


class FocusTests(unittest.TestCase):

    def test_best_focus_finds_the_peak_between_samples(self):
        from oak_camera import best_focus
        rng = np.random.default_rng(1)
        samples = [(l, 100 * np.exp(-((l - 0.37) / 0.05) ** 2) + 20 + rng.normal(0, 2))
                   for l in np.repeat(np.linspace(0, 1, 21), 2)]
        self.assertAlmostEqual(best_focus(samples), 0.37, delta=0.02)
        self.assertIsNone(best_focus([]))

    def test_one_noisy_frame_does_not_win(self):
        from oak_camera import best_focus
        samples = [(l, 50 - 100 * abs(l - 0.6)) for l in np.linspace(0, 1, 41)]
        samples.append((0.1, 500))  # a single outlier frame
        samples += [(0.1, 40), (0.1, 41)]
        self.assertAlmostEqual(best_focus(samples), 0.6, delta=0.03)

    def test_sharpness_box(self):
        from oak_camera import sharpness
        image = np.zeros((100, 100, 3), np.uint8)
        image[::2, 50:] = 255  # stripes only on the right half
        self.assertGreater(sharpness(image, (0.5, 0, 1, 1)), 100 * max(1.0, sharpness(image, (0, 0, 0.5, 1))))
