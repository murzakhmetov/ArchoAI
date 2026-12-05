"""How accurate is the crack-outlining AI (DeepCrack)? Runs the scanner's own crack step on public
crack datasets that have pixel-level ground truth and measures how well the outlined pixels match.

    ./venv/bin/python crack_accuracy.py --data-dir DATA --out DIR [--preds DIR]   # every number
    ./venv/bin/python crack_accuracy.py --dataset deepcrack --root DATA/DeepCrack --out DIR
    ./venv/bin/python crack_accuracy.py --dataset cfd --root DATA/CrackForest-dataset --out DIR
    ./venv/bin/python crack_accuracy.py --dataset folder --images DIR --masks DIR \\
        --mask-suffix _mask.png --name crack500 --out DIR       # e.g. the CRACK500 testcrop folder
    ./venv/bin/python crack_accuracy.py --recompute PREDS/deepcrack --name deepcrack --out DIR
                                  # the metrics again from saved maps: no model, no torch needed

DATA for --data-dir holds DeepCrack/ (test_img, test_lab from dataset/DeepCrack.zip of
github.com/yhlleo/DeepCrack) and CrackForest-dataset/ (image, groundTruth of
github.com/cuilimeng/CrackForest-dataset). --data-dir also measures the time per photo, runs the
team's own artifact photos (docs/evidence/2026-12-03-oak-turntable/scan_pot, no ground truth) and,
unless --no-extra-runs, two more runs of both datasets: at 256 x 256, the size every other caller
uses (withbutton.py, withbutton_manual.py, main.py for the web UI, and turntable_scan.py when the
OAK-D gave no size), and a diagnostic that no caller runs (the checkpoint's BatchNorm layers loaded).

The scanner's crack step is used as it is, nothing is re-implemented: the network is built the way
withbutton.py builds it (main.Parameters(), gpu_ids [], util.inference_utils.create_model with the
committed pretrained_net_G.pth) and every photo goes through util.inference_utils.inference() at
scan_views.CRACK_SIZE (512 x 512, the turntable scanner). inference() decodes the image bytes with
OpenCV (BGR -> RGB), resizes to 512 x 512 (bicubic; the aspect ratio is not kept), scales to [-1, 1]
and runs DeepCrack. Of its six outputs (five side outputs and the fused one) only the fused output
is used: sigmoid, an 8-bit map (tensor2im: floor(255 * p)), and every pixel >= 90 is crack
(p >= 90/255 = 0.353). That mask is what is outlined in green on the stored photo. This tool takes
that 8-bit map, reads the threshold from inference_utils.py itself, and maps the 512 x 512 map back
onto the photo's own pixel grid to compare it with the ground truth: every photo pixel takes the map
pixel under its centre (pixel-centre-aligned nearest neighbour, the same geometry as the INTER_CUBIC
resize in read_image(); see to_photo_grid: cv2.INTER_NEAREST is not used, it shifts the map).

Metrics (crack = the positive class):
  * strict: a predicted pixel counts only on a ground-truth crack pixel. Precision, recall,
    F1 (= Dice), IoU of the crack class, pixel accuracy (inflated: most pixels are background,
    compare 'all_background_accuracy', the score of a model that never marks anything).
  * tolerant, 2 px: a predicted pixel is correct when a ground-truth crack pixel lies within 2 px
    (Euclidean distance <= 2: a 13-pixel disk); a ground-truth pixel is found when a predicted pixel
    lies within 2 px. Precision = correct predictions / predictions, recall = found ground truth /
    ground truth, F1 = their harmonic mean; 'iou_from_f1' = F1 / (2 - F1) (for strict matching that
    is exactly the IoU) and pixel accuracy = 1 - (wrong predictions + missed ground truth) / pixels.
  * dataset level: pixel counts summed over all images, then the ratios. Per-image mean: the
    ratios of each image, then their mean (an image without predicted pixels has no precision).
  * ODS / OIS, as in crack-detection papers: the threshold is swept over every level of the 8-bit
    map, t = 1..255 (crack = map >= t). ODS = the best dataset-level F1 with one threshold for all
    images (and that threshold), OIS = the mean of every image's own best F1.
"""
import argparse
import csv
import dataclasses
import hashlib
import json
import os
import platform
import re
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
WEIGHTS = os.path.join(HERE, "pretrained_net_G.pth")
SCAN_DIR = os.path.join(REPO, "docs", "evidence", "2026-12-03-oak-turntable", "scan_pot")
TOLERANCE_PX = 2
LEVELS = np.arange(1, 256)  # thresholds on the 8-bit crack map: crack = map >= t
CFD_CRACK_LABELS = (2, 4)    # CrackForest label maps: 2 = crack network, 4 = separate crack pieces (cfd_crack)
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff")
HIST_ROWS = ("gt", "background", "near_gt", "all", "gt_by_max_near")
DATASET_SOURCES = {
    "deepcrack": {"name": "DeepCrack dataset (Liu et al., Neurocomputing 2019), test split",
                  "source": "https://github.com/yhlleo/DeepCrack, dataset/DeepCrack.zip: test_img/, test_lab/",
                  "licence": "no licence file; the README restricts use to non-commercial research and educational "
                             "purposes (the authors own part of the photos and all annotations)"},
    "cfd": {"name": "CrackForest dataset CFD (Shi et al., IEEE T-ITS 2016)",
            "source": "https://github.com/cuilimeng/CrackForest-dataset: image/*.jpg, groundTruth/*.mat",
            "licence": "README: 'made available for non-commercial research purposes only'"},
}


# --- metrics (numpy only) ------------------------------------------------------------------------

def disk_offsets(radius=TOLERANCE_PX):
    """(dy, dx) of every pixel within Euclidean distance `radius` of the centre (13 for radius 2)."""
    r = int(np.floor(radius))
    return [(dy, dx) for dy in range(-r, r + 1) for dx in range(-r, r + 1) if dy * dy + dx * dx <= radius * radius]


def disk_max(a, radius=TOLERANCE_PX):
    """Maximum of `a` (bool or unsigned integer image) over the disk of `radius` pixels around every
    pixel; pixels outside the image do not count. For a bool mask: dilation with that disk."""
    a = np.asarray(a)
    r = int(np.floor(radius))
    if r <= 0:
        return a.copy()
    low = False if a.dtype == bool else np.iinfo(a.dtype).min
    padded = np.pad(a, r, mode="constant", constant_values=low)
    h, w = a.shape
    out = np.full_like(a, low)
    for dy, dx in disk_offsets(radius):
        np.maximum(out, padded[r + dy:r + dy + h, r + dx:r + dx + w], out=out)
    return out


def ratio(num, den):
    return float(num) / float(den) if den else float("nan")


def confusion(pred, gt):
    """Pixel counts of the crack class: tp, fp, fn, tn."""
    pred, gt = np.asarray(pred, bool), np.asarray(gt, bool)
    tp = int(np.count_nonzero(pred & gt))
    fp = int(np.count_nonzero(pred & ~gt))
    fn = int(np.count_nonzero(gt & ~pred))
    return {"tp": tp, "fp": fp, "fn": fn, "tn": int(pred.size) - tp - fp - fn}


def strict_scores(tp, fp, fn, tn):
    return {"precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn), "f1": ratio(2 * tp, 2 * tp + fp + fn),
            "iou": ratio(tp, tp + fp + fn), "pixel_accuracy": ratio(tp + tn, tp + fp + fn + tn)}


def to_photo_grid(score, shape):
    """The network-size map on the photo's own pixel grid `shape` (rows, columns): every photo pixel
    takes the map pixel that contains its centre. Photo pixel x has its centre at x + 0.5, which is
    (x + 0.5) * n_map / n_photo on the map, so it takes map pixel floor((2x + 1) * n_map / (2 n_photo))
    (exact integer arithmetic; a centre exactly on a border takes the pixel to the right / below).
    This is the geometry of the INTER_CUBIC resize in read_image(), which also aligns pixel centres.
    cv2.INTER_NEAREST is not used: it takes floor(x * n_map / n_photo), up to one map pixel above and
    to the left of the one under the centre, which moves the map's content about half a photo pixel
    down and to the right, so even a perfect map would lose F1 on thin cracks."""
    score = np.asarray(score)
    h, w = int(shape[0]), int(shape[1])
    rows = (2 * np.arange(h, dtype=np.int64) + 1) * score.shape[0] // (2 * h)
    cols = (2 * np.arange(w, dtype=np.int64) + 1) * score.shape[1] // (2 * w)
    return score[rows[:, None], cols[None, :]]


def tolerant_counts(pred, gt, radius=TOLERANCE_PX):
    """Predicted pixels with a ground-truth pixel within `radius`, ground-truth pixels with a
    predicted pixel within `radius`, and the totals."""
    pred, gt = np.asarray(pred, bool), np.asarray(gt, bool)
    return {"pred": int(np.count_nonzero(pred)), "pred_matched": int(np.count_nonzero(pred & disk_max(gt, radius))),
            "gt": int(np.count_nonzero(gt)), "gt_matched": int(np.count_nonzero(gt & disk_max(pred, radius)))}


def tolerant_scores(pred, pred_matched, gt, gt_matched, pixels):
    precision, recall = ratio(pred_matched, pred), ratio(gt_matched, gt)
    if pred == 0 and gt == 0:
        f1 = float("nan")
    elif pred == 0 or gt == 0 or precision + recall == 0:
        f1 = 0.0  # nothing found, or only false alarms
    else:
        f1 = 2 * precision * recall / (precision + recall)
    errors = (pred - pred_matched) + (gt - gt_matched)  # disjoint: a pixel in both masks is matched
    return {"precision": precision, "recall": recall, "f1": f1,
            "iou_from_f1": f1 / (2 - f1) if np.isfinite(f1) else float("nan"),
            "pixel_accuracy": 1.0 - ratio(errors, pixels)}


def level_histograms(score, gt, radius=TOLERANCE_PX):
    """Pixel counts of one image per level (0..255) of the 8-bit crack map, rows HIST_ROWS:
    ground-truth pixels, background pixels, pixels within `radius` of the ground truth, all pixels,
    ground-truth pixels by the highest level within `radius`. The counts at any threshold t
    (crack = map >= t) are sums over the levels >= t (counts_at, sweep)."""
    score, gt = np.asarray(score, np.uint8), np.asarray(gt, bool)
    groups = (score[gt], score[~gt], score[disk_max(gt, radius)], score.ravel(), disk_max(score, radius)[gt])
    return np.stack([np.bincount(g.ravel(), minlength=256) for g in groups]).astype(np.int64)


def counts_at(hist, t):
    """Strict and tolerant pixel counts at threshold t from level_histograms (or a sum of them)."""
    above = hist[:, t:].sum(axis=1)
    gt, bg = int(hist[0].sum()), int(hist[1].sum())
    tp, fp = int(above[0]), int(above[1])
    return {"tp": tp, "fp": fp, "fn": gt - tp, "tn": bg - fp,
            "pred": int(above[3]), "pred_matched": int(above[2]), "gt": gt, "gt_matched": int(above[4])}


def sweep(hist, levels=LEVELS):
    """Scores at every threshold in `levels` (arrays) from level_histograms (one image or a sum)."""
    above = np.cumsum(hist[:, ::-1], axis=1)[:, ::-1][:, levels].astype(np.float64)
    tp, fp, near, pred, found = above
    gt, bg = float(hist[0].sum()), float(hist[1].sum())
    fn, tn = gt - tp, bg - fp
    with np.errstate(divide="ignore", invalid="ignore"):
        precision = np.where(tp + fp > 0, tp / (tp + fp), np.nan)
        recall = tp / gt if gt else np.full(len(levels), np.nan)
        f1 = np.where(2 * tp + fp + fn > 0, 2 * tp / (2 * tp + fp + fn), np.nan)
        iou = np.where(tp + fp + fn > 0, tp / (tp + fp + fn), np.nan)
        accuracy = (tp + tn) / (gt + bg)
        p_tol = np.where(pred > 0, near / pred, np.nan)
        r_tol = found / gt if gt else np.full(len(levels), np.nan)
        f1_tol = np.where(p_tol + r_tol > 0, 2 * p_tol * r_tol / (p_tol + r_tol), 0.0)
    f1_tol = np.where(pred == 0, 0.0 if gt else np.nan, f1_tol)
    if not gt:
        f1_tol = np.where(pred > 0, 0.0, np.nan)
    return {"threshold": np.asarray(levels), "precision": precision, "recall": recall, "f1": f1, "iou": iou,
            "pixel_accuracy": accuracy, "precision_tol": p_tol, "recall_tol": r_tol, "f1_tol": f1_tol}


def _best(values):
    values = np.asarray(values, float)
    if not np.isfinite(values).any():
        return float("nan"), None
    i = int(np.nanargmax(values))  # the lowest threshold among equal best values
    return float(values[i]), i


def ods_ois(hists, levels=LEVELS):
    """hists: (images, 5, 256). ODS: best dataset-level F1 with one threshold (and that threshold);
    OIS: mean over images of each image's best F1. Strict ('f1') and 2-px tolerant ('f1_tol')."""
    total = sweep(hists.sum(axis=0), levels)
    per_image = [sweep(h, levels) for h in hists]
    out = {}
    for key in ("f1", "f1_tol"):
        ods, i = _best(total[key])
        best = [_best(s[key])[0] for s in per_image]
        out[key] = {"ods": ods, "ods_threshold": None if i is None else int(levels[i]),
                    "ois": float(np.nanmean(best)) if np.isfinite(best).any() else float("nan")}
    return out, total, per_image


def image_metrics(score, gt, threshold, radius=TOLERANCE_PX):
    """Everything for one image: counts and scores at the production threshold, its best threshold,
    and its level histograms. Checks that the histogram counts equal the direct pixel count."""
    pred = np.asarray(score, np.uint8) >= threshold
    c = confusion(pred, gt)
    t = tolerant_counts(pred, gt, radius)
    hist = level_histograms(score, gt, radius)
    via_hist = counts_at(hist, threshold)
    if any(via_hist[k] != v for k, v in {**c, **t}.items()):
        raise AssertionError(f"threshold sweep and direct count disagree: {via_hist} vs {c} {t}")
    s = sweep(hist)
    best_f1, i = _best(s["f1"])
    best_tol, j = _best(s["f1_tol"])
    row = {**c, **t, **strict_scores(c["tp"], c["fp"], c["fn"], c["tn"])}
    row.update({k + "_tol": v for k, v in tolerant_scores(t["pred"], t["pred_matched"], t["gt"], t["gt_matched"],
                                                          pred.size).items()})
    row.update({"best_f1": best_f1, "best_threshold": None if i is None else int(LEVELS[i]),
                "best_f1_tol": best_tol, "best_threshold_tol": None if j is None else int(LEVELS[j])})
    return row, hist


def summarize(rows, hists, threshold):
    """Dataset-level scores (pixel counts summed over the images), per-image means, ODS / OIS."""
    hists = np.asarray(hists)
    total = hists.sum(axis=0)
    c = counts_at(total, threshold)
    pixels = c["tp"] + c["fp"] + c["fn"] + c["tn"]
    strict = strict_scores(c["tp"], c["fp"], c["fn"], c["tn"])
    tolerant = tolerant_scores(c["pred"], c["pred_matched"], c["gt"], c["gt_matched"], pixels)
    means = {}
    for key in ("precision", "recall", "f1", "iou", "pixel_accuracy",
                "precision_tol", "recall_tol", "f1_tol", "pixel_accuracy_tol"):
        values = np.array([r[key] for r in rows], float)
        means[key] = float(np.nanmean(values)) if np.isfinite(values).any() else float("nan")
        means[key + "_images"] = int(np.isfinite(values).sum())
    best, total_sweep, _ = ods_ois(hists)

    def at_ods(key):
        t = best[key]["ods_threshold"]
        if t is None:
            return {"ods_f1": best[key]["ods"], "ods_threshold": None, "ois_f1": best[key]["ois"]}
        i = int(np.searchsorted(LEVELS, t))
        p, r = ("precision", "recall") if key == "f1" else ("precision_tol", "recall_tol")
        return {"ods_f1": best[key]["ods"], "ods_threshold": t, "ods_threshold_probability": t / 255,
                "ods_precision": float(total_sweep[p][i]), "ods_recall": float(total_sweep[r][i]),
                "ois_f1": best[key]["ois"]}
    return {
        "images": len(rows),
        "pixels": pixels,
        "gt_crack_pixels": c["gt"],
        "gt_crack_fraction": ratio(c["gt"], pixels),
        "all_background_accuracy": ratio(pixels - c["gt"], pixels),
        "predicted_crack_pixels": c["pred"],
        "images_without_prediction": sum(1 for r in rows if r["pred"] == 0),
        "counts": c,
        "dataset_level": {"strict": strict, "tolerant_2px": tolerant},
        "per_image_mean": means,
        "threshold_sweep": {"levels": "1..255 (crack = map >= t; p >= t/255)",
                            "strict": at_ods("f1"), "tolerant_2px": at_ods("f1_tol")},
    }


def rounded(value, digits=4):
    """JSON-ready copy: floats rounded, NaN -> None."""
    if isinstance(value, dict):
        return {k: rounded(v, digits) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [rounded(v, digits) for v in value]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return round(float(value), digits) if np.isfinite(value) else None
    return value


# --- ground truth ----------------------------------------------------------------------------------

def cfd_crack(segmentation, labels=CFD_CRACK_LABELS):
    """Crack mask of a CrackForest label map. The maps hold BSDS-style segment numbers whose meaning
    the dataset does not state; in all 118 maps 1 is the background and 2 the crack network, 4 (in 5
    maps) small separate crack pieces, and 3 (in 22 maps) almost only wide areas enclosed by crack
    loops. So 2 and 4 count as crack; cfd_label_sensitivity() gives the scores with (2,) and (2, 3, 4)."""
    return np.isin(np.asarray(segmentation), labels)


@dataclasses.dataclass
class Sample:
    name: str   # file stem, also the name of the saved map
    image: str  # photo
    truth: str  # ground truth: a mask image (crack = > 127) or a CrackForest .mat
    kind: str   # "mask" or "cfd"


def deepcrack_samples(root):
    images, labels = os.path.join(root, "test_img"), os.path.join(root, "test_lab")
    out = []
    for f in sorted(os.listdir(images)):
        stem, ext = os.path.splitext(f)
        if ext.lower() in IMAGE_EXT:
            truth = os.path.join(labels, stem + ".png")
            if not os.path.exists(truth):
                raise FileNotFoundError(truth)
            out.append(Sample(stem, os.path.join(images, f), truth, "mask"))
    return out


def cfd_samples(root):
    out = []
    for f in sorted(os.listdir(os.path.join(root, "groundTruth"))):
        stem, ext = os.path.splitext(f)
        if ext == ".mat":
            image = os.path.join(root, "image", stem + ".jpg")
            if not os.path.exists(image):
                raise FileNotFoundError(image)
            out.append(Sample(stem, image, os.path.join(root, "groundTruth", f), "cfd"))
    return out


def folder_samples(images, masks, suffix=".png"):
    """Photos in `images`, each with the mask `masks/<stem><suffix>` (CRACK500: '_mask.png')."""
    out = []
    for f in sorted(os.listdir(images)):
        stem, ext = os.path.splitext(f)
        if ext.lower() not in IMAGE_EXT or f.endswith(suffix) and os.path.abspath(images) == os.path.abspath(masks):
            continue
        truth = os.path.join(masks, stem + suffix)
        if os.path.exists(truth):
            out.append(Sample(stem, os.path.join(images, f), truth, "mask"))
    return out


def load_truth(sample, cfd_labels=CFD_CRACK_LABELS):
    if sample.kind == "cfd":
        from scipy.io import loadmat
        return cfd_crack(loadmat(sample.truth)["groundTruth"][0, 0]["Segmentation"], cfd_labels)
    import cv2
    mask = cv2.imread(sample.truth, cv2.IMREAD_GRAYSCALE)
    if mask is None:
        raise ValueError(f"cannot read {sample.truth}")
    return mask > 127


# --- the production crack step ---------------------------------------------------------------------

def production_threshold(text=None):
    """The level of the 8-bit crack map at which inference() turns it into the drawn mask, read from
    util/inference_utils.py itself ('mask[mask < N] = 0', 'mask[mask >= N] = 255')."""
    if text is None:
        with open(os.path.join(HERE, "util", "inference_utils.py"), encoding="utf-8") as f:
            text = f.read()
    body = text[text.index("def inference("):]
    low = re.search(r"mask\[mask\s*<\s*(\d+)\]\s*=\s*0\b", body)
    high = re.search(r"mask\[mask\s*>=\s*(\d+)\]\s*=\s*255\b", body)
    if not (low and high) or low.group(1) != high.group(1):
        raise RuntimeError("inference() no longer thresholds the crack map as 'mask[mask < N] = 0; "
                           "mask[mask >= N] = 255': update crack_accuracy.py")
    return int(high.group(1))


def production_size():
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import scan_views
    return tuple(int(v) for v in scan_views.CRACK_SIZE)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_model(norm=None):
    """The crack model as withbutton.py builds it (Parameters(), gpu_ids [], create_model).
    `norm` overrides main.Parameters.norm: for the diagnostic run only, the scanner never does it.
    Returns the model and which checkpoint tensors it holds (create_model loads with strict=False)."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import torch
    from main import Parameters
    from util.inference_utils import create_model
    params = Parameters()
    params.gpu_ids = []
    if norm:
        params.norm = norm
    model = create_model(params)
    checkpoint = torch.load(WEIGHTS, map_location="cpu")
    own = model.netG.state_dict()
    skipped = sorted(k for k in checkpoint if k not in own)
    info = {"norm": params.norm, "checkpoint_tensors": len(checkpoint), "loaded_tensors": len(checkpoint) - len(skipped),
            "skipped_tensors": len(skipped), "skipped_kinds": sorted({k.rsplit(".", 1)[-1] for k in skipped}),
            "model_parameters": int(sum(p.numel() for p in model.netG.parameters()))}
    return model, info


def predict(model, image_bytes, size, real_size=None):
    """One photo through util.inference_utils.inference(), called as withbutton.analyze_cracks_with_ml
    calls it. Returns the picture the scanner stores (RGB, crack outlines drawn), the 8-bit crack
    map inference() thresholds, and the sigmoid probability (float32), all at `size`."""
    import cv2
    import torch
    from util.inference_utils import inference
    dim, unit = (tuple(real_size), "mm") if real_size else ((256, 256), "px")
    drawn, visuals = inference(model, image_bytes, dim, unit, tuple(size))
    score = cv2.cvtColor(visuals["fused"], cv2.COLOR_BGR2GRAY)  # inference_utils.py:245
    prob = torch.sigmoid(model.outputs[-1])[0, 0].float().cpu().numpy()
    return drawn, score, prob


# --- running a dataset -------------------------------------------------------------------------------

PER_IMAGE_COLUMNS = ["image", "height", "width", "gt", "pred", "tp", "fp", "fn", "tn", "precision", "recall", "f1",
                     "iou", "pixel_accuracy", "pred_matched", "gt_matched", "precision_tol", "recall_tol", "f1_tol",
                     "pixel_accuracy_tol", "best_f1", "best_threshold", "best_f1_tol", "best_threshold_tol",
                     "max_probability", "seconds"]


def evaluate(samples, model, size, threshold, preds_dir=None, save_prob=True, cfd_labels=CFD_CRACK_LABELS,
             log=print):
    """Runs every sample through the production crack step. Returns per-image rows, histograms and
    the maps at the ground truth's resolution (for example pictures)."""
    import cv2
    if preds_dir:
        os.makedirs(preds_dir, exist_ok=True)
    rows, hists, maps = [], [], {}
    started = time.monotonic()
    for i, s in enumerate(samples):
        with open(s.image, "rb") as f:
            data = f.read()
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)  # as read_image() decodes it
        gt = load_truth(s, cfd_labels)
        if image is None or image.shape[:2] != gt.shape:
            raise ValueError(f"{s.name}: photo {None if image is None else image.shape[:2]}, ground truth {gt.shape}")
        t0 = time.perf_counter()
        _, score, prob = predict(model, data, size)
        seconds = time.perf_counter() - t0
        score_gt = to_photo_grid(score, gt.shape)  # pixel-centre aligned, see to_photo_grid
        if preds_dir:
            extra = {"prob": prob} if save_prob else {}
            np.savez_compressed(os.path.join(preds_dir, s.name + ".npz"), score_u8=score, score_u8_gt=score_gt, gt=gt,
                                threshold=np.int32(threshold), size=np.asarray(size, np.int32),
                                image=np.str_(os.path.basename(s.image)), **extra)
        row, hist = image_metrics(score_gt, gt, threshold)
        row.update({"image": os.path.basename(s.image), "height": gt.shape[0], "width": gt.shape[1],
                    "max_probability": float(prob.max()), "seconds": seconds})
        rows.append(row)
        hists.append(hist)
        maps[s.name] = (s, score_gt, gt)
        if (i + 1) % 25 == 0 or i + 1 == len(samples):
            log(f"  {i + 1}/{len(samples)} images, {time.monotonic() - started:.0f} s")
    return rows, np.array(hists), maps


def recompute(preds_dir):
    """Rows and histograms again from the saved .npz maps (score_u8_gt, gt): no model, no torch."""
    rows, hists, threshold = [], [], None
    for f in sorted(os.listdir(preds_dir)):
        if not f.endswith(".npz"):
            continue
        with np.load(os.path.join(preds_dir, f), allow_pickle=False) as z:
            t = int(z["threshold"])
            if threshold is not None and t != threshold:
                raise ValueError(f"{f}: threshold {t}, the others {threshold}")
            threshold = t
            score_gt, gt = z["score_u8_gt"], z["gt"]
            row, hist = image_metrics(score_gt, gt, threshold)
            row.update({"image": str(z["image"]), "height": gt.shape[0], "width": gt.shape[1],
                        "max_probability": float(z["prob"].max()) if "prob" in z.files else float("nan"),
                        "seconds": float("nan")})
        rows.append(row)
        hists.append(hist)
    if not rows:
        raise FileNotFoundError(f"no .npz maps in {preds_dir}")
    return rows, np.array(hists), threshold


def write_csvs(out_dir, name, rows, hists):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, f"per_image_{name}.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(PER_IMAGE_COLUMNS)
        for r in rows:
            w.writerow(["" if rounded(r[c]) is None else rounded(r[c]) for c in PER_IMAGE_COLUMNS])
    total = sweep(np.asarray(hists).sum(axis=0))
    keys = ["precision", "recall", "f1", "iou", "pixel_accuracy", "precision_tol", "recall_tol", "f1_tol"]
    with open(os.path.join(out_dir, f"threshold_sweep_{name}.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["threshold_u8", "threshold_probability"] + keys)
        for i, t in enumerate(total["threshold"]):
            w.writerow([int(t), round(t / 255, 4)] + ["" if rounded(total[k][i]) is None else rounded(total[k][i])
                                                    for k in keys])


def _text_row(text, width):
    """A white strip of `width` pixels with `text` in black (smaller type if it would not fit)."""
    import cv2
    scale = 0.4
    while scale > 0.25 and cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)[0][0] > width - 6:
        scale -= 0.05
    row = np.full((18, width, 3), 255, np.uint8)
    cv2.putText(row, text, (3, 13), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 1, cv2.LINE_AA)
    return row


def example_picture(image, gt, pred, with_photo=True, height=192):
    """photo | ground truth | prediction | comparison, with the colour legend underneath (green: hit,
    red: false alarm, blue: missed); with_photo=False leaves out the dataset's own photo and ground truth."""
    import cv2
    compare = np.full(image.shape, 255, np.uint8)
    compare[pred & gt] = (40, 170, 40)
    compare[pred & ~gt] = (40, 40, 230)
    compare[gt & ~pred] = (230, 120, 30)
    as_bgr = lambda m: cv2.cvtColor(np.where(m, 255, 0).astype(np.uint8), cv2.COLOR_GRAY2BGR)  # noqa: E731
    panels = ([("photo", image), ("ground truth", as_bgr(gt))] if with_photo else []) + \
        [("AI (production)", as_bgr(pred)), ("comparison", compare)]
    scale = height / image.shape[0]
    tiles = []
    for label, p in panels:
        tile = cv2.resize(p, (max(1, round(p.shape[1] * scale)), height), interpolation=cv2.INTER_AREA)
        tiles += [np.vstack([_text_row(label, tile.shape[1]), tile]), np.full((height + 18, 4, 3), 255, np.uint8)]
    pic = np.hstack(tiles[:-1])
    return np.vstack([pic, _text_row("comparison: green = hit, red = false alarm, blue = missed", pic.shape[1])])


def save_examples(out_dir, name, rows, maps, threshold, with_photo, log=print):
    """The worst image and those at the 10th, 50th and 90th percentile of per-image F1 (a fixed rule,
    no hand-picking)."""
    import cv2
    order = sorted(range(len(rows)), key=lambda i: (rows[i]["f1"], rows[i]["image"]))
    picks = []
    for label, q in (("worst", 0.0), ("p10", 0.1), ("median", 0.5), ("p90", 0.9)):
        i = order[min(len(order) - 1, int(round(q * (len(order) - 1))))]
        if i not in [p for _, p in picks]:
            picks.append((label, i))
    files = []
    for label, i in picks:
        s, score_gt, gt = maps[os.path.splitext(rows[i]["image"])[0]]
        image = cv2.imread(s.image, cv2.IMREAD_COLOR)
        pic = example_picture(image, gt, score_gt >= threshold, with_photo)
        path = os.path.join(out_dir, f"example_{name}_{label}_{os.path.splitext(rows[i]['image'])[0]}.jpg")
        cv2.imwrite(path, pic, [cv2.IMWRITE_JPEG_QUALITY, 82])
        files.append({"file": os.path.basename(path), "image": rows[i]["image"], "f1": rows[i]["f1"], "rank": label})
        log(f"  example {label}: {rows[i]['image']} F1 {rows[i]['f1']:.3f}")
    return files


# --- timing and the team's own photos ------------------------------------------------------------------

def cpu_name():
    """'model name' on x86, 'Model' (e.g. Raspberry Pi 5) or 'Hardware' on ARM."""
    fields = {}
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                key, sep, value = line.partition(":")
                if sep:
                    fields.setdefault(key.strip(), value.strip())
    except OSError:
        pass
    return fields.get("model name") or fields.get("Model") or fields.get("Hardware") or platform.processor() \
        or platform.machine()


def measure_timing(model, image_path, size, runs=20, warmup=3):
    """Median time of the whole inference() call (decode, resize, network, mask, outlines) and of the
    network alone, on this computer."""
    import torch
    from util.inference_utils import read_image
    with open(image_path, "rb") as f:
        data = f.read()
    x = read_image(data, tuple(size)).unsqueeze(0)

    def network():
        with torch.no_grad():
            model.netG(x)

    def whole():
        predict(model, data, size)

    out = {}
    for name, fn in (("inference_call", whole), ("network_only", network)):
        for _ in range(warmup):
            fn()
        times = []
        for _ in range(runs):
            t0 = time.perf_counter()
            fn()
            times.append(time.perf_counter() - t0)
        out[name] = {"median_s": float(np.median(times)), "min_s": float(np.min(times)), "max_s": float(np.max(times))}
    out.update({"runs": runs, "warmup_runs": warmup, "image": os.path.relpath(image_path, REPO), "input_size": list(size),
                "cpu": cpu_name(), "logical_cpus": os.cpu_count(), "torch_threads": torch.get_num_threads(),
                "torch": torch.__version__, "python": platform.python_version(), "machine": platform.machine()})
    return out


def artifact_check(model, size, threshold, out_dir, scan_dir=SCAN_DIR, log=print):
    """The team's vessel photos through the same crack step (no ground truth: no accuracy, only what
    is marked). crack_input.jpg is the photo the scanner gave DeepCrack (view 0, background
    flattened, cropped); the result is compared with the picture the Raspberry Pi stored for it
    (crack_marked_deepcrack.jpg). The angle photos never go to DeepCrack in the scanner: they are run
    only to show the model on other views (with the turntable and the room), sizes in pixels."""
    import cv2
    real = None
    measurement = os.path.join(scan_dir, "measurement.json")
    if os.path.exists(measurement):
        with open(measurement) as f:
            real = json.load(f).get("crack_real_size_mm")
    photos = [("crack_input", os.path.join(scan_dir, "crack_input.jpg"))]
    photos += [(f"angle_{a:03d}", os.path.join(scan_dir, "photos", f"angle_{a:03d}.jpg")) for a in range(0, 360, 60)]
    result = {"scan_dir": os.path.relpath(scan_dir, REPO), "real_size_mm": real, "photos": {}}
    stored = {}
    for name, path in photos:
        if not os.path.exists(path):
            continue
        with open(path, "rb") as f:
            data = f.read()
        # the millimetre scale (measurement.json) belongs to crack_input.jpg only
        drawn, score, prob = predict(model, data, size, real_size=real if name == "crack_input" else None)
        mask = score >= threshold
        components = cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)[0] - 1
        bgr = cv2.cvtColor(drawn, cv2.COLOR_RGB2BGR)  # what withbutton.py:110 stores (JPEG quality 92)
        heat = cv2.applyColorMap(np.clip(prob * 255, 0, 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
        pic = np.hstack([bgr, np.full((bgr.shape[0], 4, 3), 255, np.uint8), heat])
        pic = cv2.resize(pic, (pic.shape[1] * 3 // 4, pic.shape[0] * 3 // 4), interpolation=cv2.INTER_AREA)
        cv2.imwrite(os.path.join(out_dir, f"artifact_{name}.jpg"), pic, [cv2.IMWRITE_JPEG_QUALITY, 82])
        stored[name] = bgr
        result["photos"][name] = {"file": f"artifact_{name}.jpg", "source": os.path.relpath(path, REPO),
                                  "deepcrack_input_in_scanner": name == "crack_input",
                                  "marked_percent": 100.0 * float(mask.mean()), "marked_regions": int(components),
                                  "max_probability": float(prob.max())}
        log(f"  {name}: {100 * mask.mean():.2f} % marked, {components} regions, max p {prob.max():.3f}")
    pi_path = os.path.join(scan_dir, "crack_marked_deepcrack.jpg")
    if "crack_input" in stored and os.path.exists(pi_path):
        pi = cv2.imread(pi_path, cv2.IMREAD_COLOR)
        ours = cv2.imdecode(cv2.imencode(".jpg", stored["crack_input"], [cv2.IMWRITE_JPEG_QUALITY, 92])[1],
                            cv2.IMREAD_COLOR)
        if pi is not None and pi.shape == ours.shape:
            green = lambda im: (im[..., 1] > 180) & (im[..., 0] < 120) & (im[..., 2] < 120)  # noqa: E731
            g_pi, g_ours = green(pi), green(ours)
            result["same_as_raspberry_pi"] = {
                "file": os.path.relpath(pi_path, REPO),
                "mean_abs_difference_0_255": float(np.abs(pi.astype(int) - ours.astype(int)).mean()),
                "green": "pixels of the green crack outlines and the green label line",
                "green_pixels_pi": int(g_pi.sum()), "green_pixels_here": int(g_ours.sum()),
                "green_pixels_iou": ratio(int((g_pi & g_ours).sum()), int((g_pi | g_ours).sum()))}
            side = np.hstack([pi, np.full((pi.shape[0], 4, 3), 255, np.uint8), ours])
            side = cv2.resize(side, (side.shape[1] * 3 // 4, side.shape[0] * 3 // 4), interpolation=cv2.INTER_AREA)
            cv2.imwrite(os.path.join(out_dir, "artifact_pi_vs_here.jpg"), side, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return result


# --- command line ------------------------------------------------------------------------------------

def library_versions():
    out = {"python": platform.python_version(), "numpy": np.__version__}
    for mod in ("torch", "torchvision", "cv2", "scipy"):
        try:
            out[mod] = __import__(mod).__version__
        except Exception:  # noqa: BLE001 - only informative
            pass
    return out


def cfd_label_sensitivity(maps, threshold, label_sets=((2,), (2, 3, 4))):
    """The CrackForest scores again with other label sets as 'crack' (same predictions)."""
    from scipy.io import loadmat
    out = {}
    for labels in label_sets:
        rows, hists = [], []
        for s, score_gt, _ in maps.values():
            gt = cfd_crack(loadmat(s.truth)["groundTruth"][0, 0]["Segmentation"], labels)
            row, hist = image_metrics(score_gt, gt, threshold)
            rows.append(row)
            hists.append(hist)
        summary = summarize(rows, np.array(hists), threshold)
        out[",".join(str(v) for v in labels)] = {
            "gt_crack_pixels": summary["gt_crack_pixels"],
            "strict": summary["dataset_level"]["strict"], "tolerant_2px": summary["dataset_level"]["tolerant_2px"],
            "ods_f1": summary["threshold_sweep"]["strict"]["ods_f1"],
            "ods_f1_tolerant_2px": summary["threshold_sweep"]["tolerant_2px"]["ods_f1"]}
    return out


def write_manifest(out_dir, name, samples, root):
    """inputs_<name>.sha256 (sha256sum format): every photo and ground-truth file that was used."""
    lines = sorted(f"{sha256_of(path)}  {os.path.relpath(path, root)}\n" for s in samples for path in (s.image, s.truth))
    text = "".join(lines)
    with open(os.path.join(out_dir, f"inputs_{name}.sha256"), "w", newline="\n") as f:
        f.write(text)
    return {"file": f"inputs_{name}.sha256", "files": len(lines), "sha256": hashlib.sha256(text.encode()).hexdigest()}


def run_dataset(name, samples, model, size, threshold, out_dir, preds_root, with_photo, csv_dir=None,
                examples=True, save_prob=True, cfd_labels=CFD_CRACK_LABELS, log=print, keep=None, root=None):
    log(f"\n{name}: {len(samples)} images at {size[0]} x {size[1]}")
    preds_dir = os.path.join(preds_root, name) if preds_root else None
    rows, hists, maps = evaluate(samples, model, size, threshold, preds_dir, save_prob, cfd_labels, log)
    if keep is not None:
        keep.update(maps)
    write_csvs(csv_dir or out_dir, name, rows, hists)
    summary = summarize(rows, hists, threshold)
    summary["seconds_per_image_mean"] = float(np.mean([r["seconds"] for r in rows]))
    if root:
        summary["inputs"] = write_manifest(out_dir, name, samples, root)
    if name in DATASET_SOURCES:
        summary["dataset"] = DATASET_SOURCES[name]
    if examples:
        summary["examples"] = save_examples(out_dir, name, rows, maps, threshold, with_photo, log)
    d, t = summary["dataset_level"]["strict"], summary["dataset_level"]["tolerant_2px"]
    log(f"  strict F1 {d['f1']:.4f} (P {d['precision']:.4f}, R {d['recall']:.4f}, IoU {d['iou']:.4f}), "
        f"2-px F1 {t['f1']:.4f}, ODS {summary['threshold_sweep']['strict']['ods_f1']:.4f} "
        f"at {summary['threshold_sweep']['strict']['ods_threshold']}")
    return summary


def base_metrics(size, threshold, info):
    return {"tool": "scripts/scripts/crack_accuracy.py",
            "date": time.strftime("%Y-%m-%d"),
            "weights": {"file": "scripts/scripts/pretrained_net_G.pth", "sha256": sha256_of(WEIGHTS),
                        "bytes": os.path.getsize(WEIGHTS), **(info or {})},
            "production": {"input_size": list(size), "threshold_u8": threshold, "threshold_probability": threshold / 255,
                           "output_used": "fused (sigmoid); the five side outputs are not used",
                           "tolerance_px": TOLERANCE_PX, "tolerance": "Euclidean distance <= 2 px (13-pixel disk)"},
            "libraries": library_versions(), "runs": {}}


def merge_existing(metrics, metrics_path):
    """Adds a run to an existing metrics.json: keeps its runs and every other section the earlier
    runs wrote (timing, the artifact check, the 256 px and BatchNorm runs), not only "runs"; the
    keys of `metrics` (tool, date, weights, production, libraries) are the new ones."""
    if os.path.exists(metrics_path):
        with open(metrics_path) as f:
            old = json.load(f)
        metrics["runs"] = old.get("runs", {})
        for key, value in old.items():
            metrics.setdefault(key, value)
    return metrics


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data-dir", help="DeepCrack/ and CrackForest-dataset/ inside: every run")
    ap.add_argument("--dataset", choices=("deepcrack", "cfd", "folder"))
    ap.add_argument("--root", help="dataset folder (deepcrack, cfd)")
    ap.add_argument("--images", help="--dataset folder: photos")
    ap.add_argument("--masks", help="--dataset folder: masks (default: next to the photos)")
    ap.add_argument("--mask-suffix", default=".png", help="--dataset folder: mask = <stem><suffix>")
    ap.add_argument("--recompute", help="folder of saved .npz maps: the metrics without the model")
    ap.add_argument("--name", help="name of the run in metrics.json and the CSV files")
    ap.add_argument("--out", required=True, help="output folder (metrics.json, CSV, pictures)")
    ap.add_argument("--preds", help="save every map as .npz in PREDS/<name>/")
    ap.add_argument("--size", type=int, nargs=2, help="network input W H (default: scan_views.CRACK_SIZE)")
    ap.add_argument("--norm", choices=("batch",), help="diagnostic only: BatchNorm instead of the scanner's setting")
    ap.add_argument("--cfd-labels", default="2,4", help="CrackForest labels that are crack")
    ap.add_argument("--no-photos", action="store_true", help="example pictures without the dataset's photo")
    ap.add_argument("--no-extra-runs", action="store_true", help="--data-dir: skip the 256 px and BatchNorm runs")
    ap.add_argument("--timing-runs", type=int, default=20)
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    cfd_labels = tuple(int(v) for v in args.cfd_labels.split(","))
    metrics_path = os.path.join(args.out, "metrics.json")

    if args.recompute:
        name = args.name or os.path.basename(os.path.normpath(args.recompute))
        rows, hists, threshold = recompute(args.recompute)
        write_csvs(args.out, name, rows, hists)
        summary = summarize(rows, hists, threshold)
        metrics = {"tool": "scripts/scripts/crack_accuracy.py --recompute", "threshold_u8": threshold,
                   "runs": {name: summary}}
        with open(os.path.join(args.out, f"recomputed_{name}.json"), "w") as f:
            json.dump(rounded(metrics), f, indent=1)
        s, t = summary["dataset_level"]["strict"], summary["dataset_level"]["tolerant_2px"]
        print(f"{name}: {summary['images']} images, strict F1 {s['f1']:.4f}, 2-px F1 {t['f1']:.4f}, "
              f"ODS {summary['threshold_sweep']['strict']['ods_f1']:.4f}")
        return 0

    size = tuple(args.size) if args.size else production_size()
    threshold = production_threshold()
    with_photo = not args.no_photos

    if args.data_dir:
        model, info = load_model()
        metrics = base_metrics(size, threshold, info)
        roots = {"deepcrack": os.path.join(args.data_dir, "DeepCrack"),
                 "cfd": os.path.join(args.data_dir, "CrackForest-dataset")}
        datasets = [("deepcrack", deepcrack_samples(roots["deepcrack"]), True),  # licence: examples allowed
                    ("cfd", cfd_samples(roots["cfd"]), False)]                   # research only: no photos
        for name, samples, photos_allowed in datasets:
            maps = {}
            metrics["runs"][name] = run_dataset(name, samples, model, size, threshold, args.out, args.preds,
                                                with_photo and photos_allowed, cfd_labels=cfd_labels, keep=maps,
                                                root=roots[name])
            metrics["runs"][name]["input_size"] = list(size)
            if name == "cfd":
                metrics["runs"][name]["crack_labels"] = list(cfd_labels)
                metrics["runs"][name]["label_sensitivity"] = cfd_label_sensitivity(maps, threshold)
            del maps
        print("\ntiming")
        metrics["timing_this_computer"] = measure_timing(model, os.path.join(SCAN_DIR, "crack_input.jpg"), size,
                                                         args.timing_runs)
        print(f"  inference() median {metrics['timing_this_computer']['inference_call']['median_s']:.3f} s")
        print("\nthe team's artifact photos (no ground truth)")
        metrics["artifact_check"] = artifact_check(model, size, threshold, args.out)
        if not args.no_extra_runs:
            extra = os.path.join(args.out, "other_runs")
            bn_model, bn_info = load_model(norm="batch")
            variants = [("other_callers_256", "256", (256, 256), model, None),
                        ("diagnostic_batchnorm", "batchnorm", size, bn_model, bn_info)]
            for group, label, vsize, vmodel, vinfo in variants:
                metrics[group] = {}
                for name, samples, _ in datasets:
                    run = f"{name}_{label}"
                    summary = run_dataset(run, samples, vmodel, vsize, threshold, args.out, args.preds, False,
                                          csv_dir=extra, examples=False, save_prob=False, cfd_labels=cfd_labels)
                    summary["input_size"] = list(vsize)
                    if vinfo:
                        summary["weights_loaded"] = vinfo
                    metrics[group][run] = summary
        with open(metrics_path, "w") as f:
            json.dump(rounded(metrics), f, indent=1)
        print(f"\nwritten: {metrics_path}")
        return 0

    if args.dataset == "deepcrack":
        samples = deepcrack_samples(args.root)
    elif args.dataset == "cfd":
        samples = cfd_samples(args.root)
    elif args.dataset == "folder":
        samples = folder_samples(args.images, args.masks or args.images, args.mask_suffix)
    else:
        ap.error("--data-dir, --dataset or --recompute")
    if not samples:
        ap.error("no photo with ground truth found")
    name = args.name or args.dataset
    model, info = load_model(norm=args.norm)
    metrics = merge_existing(base_metrics(size, threshold, info), metrics_path)
    summary = run_dataset(name, samples, model, size, threshold, args.out, args.preds, with_photo,
                          cfd_labels=cfd_labels, root=args.root or args.images)
    summary["input_size"] = list(size)
    metrics["runs"][name] = summary
    with open(metrics_path, "w") as f:
        json.dump(rounded(metrics), f, indent=1)
    print(f"\nwritten: {metrics_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
