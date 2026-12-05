"""Unit tests for the metric functions of crack_accuracy.py on tiny synthetic masks whose answers are
worked out by hand. They need numpy only: no torch, no model, no dataset.

Run from scripts/scripts:  python -m pytest tests/test_crack_accuracy.py -q
"""
import hashlib
import math
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SCRIPTS_DIR)

import numpy as np  # noqa: E402

import crack_accuracy as ca  # noqa: E402


def mask(rows):
    return np.array(rows, bool)


class ToleranceDiskTests(unittest.TestCase):

    def test_radius_two_is_a_13_pixel_disk(self):
        offsets = set(ca.disk_offsets(2))
        self.assertEqual(len(offsets), 13)
        for inside in [(0, 0), (0, 2), (2, 0), (-2, 0), (0, -2), (1, 1), (-1, 1)]:
            self.assertIn(inside, offsets)
        for outside in [(2, 1), (1, 2), (2, 2), (-2, -1)]:  # distance sqrt(5) or more
            self.assertNotIn(outside, offsets)

    def test_dilation_of_one_pixel(self):
        a = np.zeros((7, 7), bool)
        a[3, 3] = True
        d = ca.disk_max(a, 2)
        self.assertEqual(int(d.sum()), 13)
        self.assertTrue(d[3, 1] and d[1, 3] and d[2, 2])
        self.assertFalse(d[1, 2] or d[2, 1] or d[1, 1])

    def test_dilation_stops_at_the_border(self):
        a = np.zeros((5, 5), bool)
        a[0, 0] = True
        self.assertEqual(int(ca.disk_max(a, 2).sum()), 6)  # (0,0) (0,1) (0,2) (1,0) (2,0) (1,1)

    def test_max_of_levels(self):
        s = np.zeros((5, 5), np.uint8)
        s[2, 2], s[0, 4] = 200, 90
        m = ca.disk_max(s, 2)
        self.assertEqual(m[2, 0], 200)   # distance 2 from (2,2)
        self.assertEqual(m[0, 3], 90)    # sqrt(5) from (2,2), 1 from (0,4)
        self.assertEqual(m[4, 4], 0)     # sqrt(8) from (2,2), 4 from (0,4)


class StrictScoreTests(unittest.TestCase):
    gt = mask([[1, 1, 0, 0],
               [1, 1, 0, 0],
               [0, 0, 0, 0],
               [0, 0, 0, 0]])
    pred = mask([[1, 0, 0, 0],
                 [0, 1, 0, 1],
                 [0, 0, 0, 0],
                 [0, 0, 0, 0]])

    def test_counts(self):
        self.assertEqual(ca.confusion(self.pred, self.gt), {"tp": 2, "fp": 1, "fn": 2, "tn": 11})

    def test_scores(self):
        s = ca.strict_scores(2, 1, 2, 11)
        self.assertAlmostEqual(s["precision"], 2 / 3)
        self.assertAlmostEqual(s["recall"], 1 / 2)
        self.assertAlmostEqual(s["f1"], 4 / 7)        # = harmonic mean of 2/3 and 1/2
        self.assertAlmostEqual(s["iou"], 2 / 5)
        self.assertAlmostEqual(s["pixel_accuracy"], 13 / 16)
        self.assertAlmostEqual(s["iou"], s["f1"] / (2 - s["f1"]))

    def test_nothing_predicted(self):
        s = ca.strict_scores(0, 0, 4, 12)
        self.assertTrue(math.isnan(s["precision"]))
        self.assertEqual(s["recall"], 0.0)
        self.assertEqual(s["f1"], 0.0)
        self.assertEqual(s["pixel_accuracy"], 12 / 16)


class TolerantScoreTests(unittest.TestCase):

    @staticmethod
    def line(col, shape=(10, 10)):
        m = np.zeros(shape, bool)
        m[2:8, col] = True
        return m

    def test_two_pixels_off_is_found(self):
        gt, pred = self.line(3), self.line(5)
        self.assertEqual(ca.confusion(pred, gt)["tp"], 0)
        c = ca.tolerant_counts(pred, gt, 2)
        self.assertEqual(c, {"pred": 6, "pred_matched": 6, "gt": 6, "gt_matched": 6})
        s = ca.tolerant_scores(c["pred"], c["pred_matched"], c["gt"], c["gt_matched"], 100)
        self.assertEqual((s["precision"], s["recall"], s["f1"], s["iou_from_f1"], s["pixel_accuracy"]),
                         (1.0, 1.0, 1.0, 1.0, 1.0))

    def test_three_pixels_off_is_missed(self):
        gt, pred = self.line(3), self.line(6)
        c = ca.tolerant_counts(pred, gt, 2)
        self.assertEqual(c, {"pred": 6, "pred_matched": 0, "gt": 6, "gt_matched": 0})
        s = ca.tolerant_scores(c["pred"], c["pred_matched"], c["gt"], c["gt_matched"], 100)
        self.assertEqual(s["f1"], 0.0)
        self.assertAlmostEqual(s["pixel_accuracy"], 1 - 12 / 100)

    def test_diagonal_distance_is_euclidean(self):
        gt = np.zeros((10, 10), bool)
        gt[5, 5] = True
        for (r, c), matched in [((5, 7), 1), ((6, 6), 1), ((6, 7), 0), ((7, 7), 0)]:
            pred = np.zeros_like(gt)
            pred[r, c] = True
            self.assertEqual(ca.tolerant_counts(pred, gt, 2)["pred_matched"], matched, (r, c))

    def test_half_found(self):
        gt = np.zeros((10, 10), bool)
        gt[1, 1:9] = True                       # 8 ground-truth pixels
        pred = np.zeros_like(gt)
        pred[2, 1:5] = True                     # 4 predictions, 1 px below the left half
        pred[9, 9] = True                       # 1 false alarm
        c = ca.tolerant_counts(pred, gt, 2)
        # gt (1, c) is found when a prediction (2, c') has (c - c')^2 + 1 <= 4, i.e. |c - c'| <= 1:
        # c = 1..5 are found, c = 6..8 are not (sqrt(5) > 2)
        self.assertEqual(c, {"pred": 5, "pred_matched": 4, "gt": 8, "gt_matched": 5})
        s = ca.tolerant_scores(5, 4, 8, 5, 100)
        self.assertAlmostEqual(s["precision"], 0.8)
        self.assertAlmostEqual(s["recall"], 0.625)
        self.assertAlmostEqual(s["f1"], 2 * 0.8 * 0.625 / (0.8 + 0.625))
        self.assertAlmostEqual(s["pixel_accuracy"], 1 - (1 + 3) / 100)


class ThresholdSweepTests(unittest.TestCase):
    score = np.array([[10, 200], [90, 89]], np.uint8)
    gt = mask([[0, 1], [1, 0]])

    def test_counts_at_hand_checked_thresholds(self):
        h = ca.level_histograms(self.score, self.gt, 0)
        expected = {90: (2, 0, 0, 2), 91: (1, 0, 1, 2), 11: (2, 1, 0, 1), 201: (0, 0, 2, 2), 1: (2, 2, 0, 0)}
        for t, (tp, fp, fn, tn) in expected.items():
            c = ca.counts_at(h, t)
            self.assertEqual((c["tp"], c["fp"], c["fn"], c["tn"]), (tp, fp, fn, tn), t)

    def test_histograms_agree_with_direct_counts(self):
        rng = np.random.default_rng(7)
        score = rng.integers(0, 256, (23, 31)).astype(np.uint8)
        gt = rng.random((23, 31)) < 0.1
        h = ca.level_histograms(score, gt, 2)
        for t in (1, 50, 90, 128, 255):
            pred = score >= t
            direct = {**ca.confusion(pred, gt), **ca.tolerant_counts(pred, gt, 2)}
            self.assertEqual(ca.counts_at(h, t), direct, t)

    def test_production_row_of_the_sweep(self):
        row, h = ca.image_metrics(self.score, self.gt, 90, radius=0)
        s = ca.sweep(h)
        i = int(np.where(s["threshold"] == 90)[0][0])
        self.assertEqual(row["f1"], 1.0)
        self.assertEqual(s["f1"][i], row["f1"])
        self.assertEqual(row["best_f1"], 1.0)
        self.assertEqual(row["best_threshold"], 90)  # only t = 90 keeps 90 and drops 89

    def test_ods_and_ois(self):
        # A: crack levels 200 and 100, one background pixel at 30. B: crack 150, background 120.
        a_score, a_gt = np.array([[200, 100], [30, 0]], np.uint8), mask([[1, 1], [0, 0]])
        b_score, b_gt = np.array([[150, 0], [0, 120]], np.uint8), mask([[1, 0], [0, 0]])
        hists = np.array([ca.level_histograms(a_score, a_gt, 0), ca.level_histograms(b_score, b_gt, 0)])
        best, total, _ = ca.ods_ois(hists)
        # pooled F1: t 1-30: 6/8, t 31-100: 6/7, t 101-120: 4/6, t 121-150: 4/5, t 151-200: 2/4
        f1 = dict(zip(total["threshold"].tolist(), total["f1"].tolist()))
        for t, value in [(1, 6 / 8), (30, 6 / 8), (31, 6 / 7), (100, 6 / 7), (101, 4 / 6), (121, 4 / 5), (151, 2 / 4)]:
            self.assertAlmostEqual(f1[t], value, msg=t)
        self.assertAlmostEqual(best["f1"]["ods"], 6 / 7)
        self.assertEqual(best["f1"]["ods_threshold"], 31)
        self.assertAlmostEqual(best["f1"]["ois"], 1.0)  # A is perfect at 31..100, B at 121..150


class SummaryTests(unittest.TestCase):

    def two_images(self):
        s1, g1 = np.zeros((5, 5), np.uint8), np.zeros((5, 5), bool)
        g1[0:2, :] = True
        s1[g1] = 255                            # image 1: 10 crack pixels, all found
        s2, g2 = np.zeros((5, 5), np.uint8), np.zeros((5, 5), bool)
        g2[4, 0:2] = True                       # image 2: 2 crack pixels, nothing marked
        rows, hists = [], []
        for s, g in ((s1, g1), (s2, g2)):
            row, h = ca.image_metrics(s, g, 90)
            rows.append(row)
            hists.append(h)
        return rows, np.array(hists)

    def test_dataset_level_and_per_image_mean(self):
        rows, hists = self.two_images()
        out = ca.summarize(rows, hists, 90)
        strict = out["dataset_level"]["strict"]
        self.assertEqual(out["counts"]["tp"], 10)
        self.assertEqual(out["counts"]["fn"], 2)
        self.assertAlmostEqual(strict["f1"], 20 / 22)         # pooled pixels
        self.assertAlmostEqual(out["per_image_mean"]["f1"], 0.5)  # (1 + 0) / 2
        self.assertEqual(out["per_image_mean"]["precision"], 1.0)  # image 2 has no precision
        self.assertEqual(out["per_image_mean"]["precision_images"], 1)
        self.assertEqual(out["images_without_prediction"], 1)
        self.assertAlmostEqual(strict["pixel_accuracy"], 48 / 50)
        self.assertAlmostEqual(out["all_background_accuracy"], 38 / 50)
        self.assertAlmostEqual(out["dataset_level"]["tolerant_2px"]["recall"], 10 / 12)

    def test_best_threshold_of_the_summary(self):
        rows, hists = self.two_images()
        ods = ca.summarize(rows, hists, 90)["threshold_sweep"]["strict"]
        # every threshold 1..255 marks the same 10 pixels: F1 20/22 everywhere, the lowest one is reported
        self.assertEqual(ods["ods_threshold"], 1)
        self.assertAlmostEqual(ods["ods_threshold_probability"], 1 / 255)
        self.assertAlmostEqual(ods["ods_f1"], 20 / 22)
        self.assertAlmostEqual(ods["ods_precision"], 1.0)
        self.assertAlmostEqual(ods["ods_recall"], 10 / 12)
        self.assertAlmostEqual(ods["ois_f1"], 0.5)  # image 2 never finds its crack: best F1 0

    def test_rounded_json(self):
        r = ca.rounded({"a": float("nan"), "b": [1 / 3, np.int64(4)], "c": np.float32(0.123456)})
        self.assertEqual(r, {"a": None, "b": [0.3333, 4], "c": 0.1235})

    def test_input_manifest(self):
        with tempfile.TemporaryDirectory() as root:
            for name, data in (("a.jpg", b"photo"), ("a.png", b"mask")):
                with open(os.path.join(root, name), "wb") as f:
                    f.write(data)
            sample = ca.Sample("a", os.path.join(root, "a.jpg"), os.path.join(root, "a.png"), "mask")
            out = ca.write_manifest(root, "x", [sample], root)
            with open(os.path.join(root, "inputs_x.sha256")) as f:
                text = f.read()
        expected = "".join(sorted(f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in (("a.jpg", b"photo"),
                                                                                       ("a.png", b"mask"))))
        self.assertEqual(text, expected)  # the format of sha256sum: 'sha256sum -c' can check the files
        self.assertEqual(out, {"file": "inputs_x.sha256", "files": 2,
                               "sha256": hashlib.sha256(expected.encode()).hexdigest()})


class PhotoGridTests(unittest.TestCase):
    """The 512 x 512 map is compared with the ground truth on the photo's own pixel grid."""

    def test_pixel_centres_by_hand(self):
        # 4 map pixels onto 3 photo pixels: the photo centres 0.5, 1.5, 2.5 lie at 0.67, 2.0, 3.33 on the map
        self.assertEqual(ca.to_photo_grid(np.arange(4)[None, :], (1, 3)).tolist(), [[0, 2, 3]])
        # 3 map pixels onto 4 photo pixels: the centres lie at 0.375, 1.125, 1.875, 2.625
        self.assertEqual(ca.to_photo_grid(np.arange(3)[None, :], (1, 4)).tolist(), [[0, 1, 1, 2]])
        # rows and columns independently: 512 x 512 onto a 384 x 544 DeepCrack photo
        m = np.arange(512)
        out = ca.to_photo_grid(np.add.outer(m * 1000, m), (384, 544))
        self.assertEqual(out.shape, (384, 544))
        self.assertEqual(out[0, 0], 0)               # centres (0.5, 0.5) -> (0.67, 0.47)
        self.assertEqual(out[1, 8], 2 * 1000 + 8)    # row centre 1.5 -> 2.0, column 8.5 -> 8.0 (on a border)
        self.assertEqual(out[383, 543], 511 * 1000 + 511)

    def test_a_perfect_map_scores_f1_one(self):
        """A map that is exactly the ground truth on the network grid scores F1 = 1 on the photo grid.
        cv2.INTER_NEAREST (map pixel floor(x * 512 / 384)) would not: it shifts the map by up to one
        map pixel, so the 1-pixel line below would be partly missed."""
        gt = np.zeros((384, 544), bool)
        gt[100, :] = True        # a 1-pixel crack
        gt[200:203, :] = True    # a 3-pixel crack
        # the network grid: each of its 512 x 512 pixels holds the photo pixel under its centre
        rows = (2 * np.arange(512) + 1) * 384 // 1024
        cols = (2 * np.arange(512) + 1) * 544 // 1024
        on_net = np.where(gt[rows][:, cols], 255, 0).astype(np.uint8)
        back = ca.to_photo_grid(on_net, gt.shape) >= 90
        self.assertEqual(ca.strict_scores(**ca.confusion(back, gt))["f1"], 1.0)
        shifted = on_net[np.arange(384) * 512 // 384][:, np.arange(544) * 512 // 544] >= 90  # INTER_NEAREST
        self.assertLess(ca.strict_scores(**ca.confusion(shifted, gt))["f1"], 0.9)

    def test_adding_a_run_keeps_the_other_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "metrics.json")
            with open(path, "w") as f:
                f.write('{"date": "old", "runs": {"deepcrack": {"images": 237}}, "timing_this_computer": {"runs": 20},'
                        ' "artifact_check": {"photos": {}}, "other_callers_256": {"x": 1}}')
            merged = ca.merge_existing({"date": "new", "runs": {}}, path)
        self.assertEqual(merged["date"], "new")
        self.assertEqual(merged["runs"], {"deepcrack": {"images": 237}})
        for key in ("timing_this_computer", "artifact_check", "other_callers_256"):
            self.assertIn(key, merged)


class GroundTruthAndCodeTests(unittest.TestCase):

    def test_crackforest_labels(self):
        seg = np.array([[1, 2, 3, 4]], np.uint8)
        self.assertEqual(ca.cfd_crack(seg).tolist(), [[False, True, False, True]])
        self.assertEqual(ca.cfd_crack(seg, (2,)).tolist(), [[False, True, False, False]])

    def test_threshold_is_read_from_the_code(self):
        text = "def other():\n    mask[mask < 40] = 0\n\ndef inference(m):\n    mask[mask < 77] = 0\n" \
               "    mask[mask >= 77] = 255\n"
        self.assertEqual(ca.production_threshold(text), 77)
        with self.assertRaises(RuntimeError):
            ca.production_threshold("def inference(m):\n    mask[mask < 70] = 0\n    mask[mask >= 77] = 255\n")

    def test_threshold_of_the_scanner(self):
        """The scanner outlines crack pixels at 90/255; if this changes, the evidence must be re-run."""
        path = os.path.join(SCRIPTS_DIR, "util", "inference_utils.py")
        if not os.path.exists(path):
            self.skipTest("util/inference_utils.py not found")
        self.assertEqual(ca.production_threshold(), 90)

    def test_recompute_from_saved_maps(self):
        rng = np.random.default_rng(3)
        with tempfile.TemporaryDirectory() as tmp:
            expected = []
            for k in range(2):
                score = rng.integers(0, 256, (12, 9)).astype(np.uint8)
                gt = rng.random((12, 9)) < 0.2
                np.savez_compressed(os.path.join(tmp, f"img{k}.npz"), score_u8_gt=score, gt=gt,
                                    threshold=np.int32(90), image=np.str_(f"img{k}.jpg"))
                expected.append(ca.image_metrics(score, gt, 90)[0]["f1"])
            rows, hists, threshold = ca.recompute(tmp)
        self.assertEqual(threshold, 90)
        self.assertEqual([r["f1"] for r in rows], expected)
        self.assertEqual(hists.shape, (2, 5, 256))

    def test_importing_does_not_load_torch(self):
        code = "import sys; sys.path.insert(0, sys.argv[1]); import crack_accuracy; print('torch' in sys.modules)"
        out = subprocess.run([sys.executable, "-c", code, SCRIPTS_DIR], capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "False")


if __name__ == "__main__":
    unittest.main()
