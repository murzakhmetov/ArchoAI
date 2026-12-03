"""Artifact segmentation and measurement from the OAK-D Lite depth map (pure numpy / OpenCV).

The turntable top is plain plastic: the passive stereo of the OAK-D Lite sees no texture there and
returns no depth for it, so nothing here relies on the table. The artifact is found as the nearest
depth region at the centre of the picture; the colour photo refines its outline (GrabCut, which
also separates it from the table by colour). "Up" comes from the camera's accelerometer.

  find_object(depth, K)            -> Detection (mask at depth size, distance) or None
  measure(detection, depth, K, up) -> height and visible width in mm for one view
  combine(measurements)            -> (length, width, height) mm over all views of one turn
  refine_mask(image, coarse)       -> mask at the photo size (GrabCut seeded by depth)
  square_box(masks, shape, margin) -> one square crop that holds the artifact in every view
  cutout_png(image, mask, box)     -> RGBA PNG of the artifact without the background
"""
from dataclasses import dataclass, replace

import cv2
import numpy as np

MIN_DEPTH_MM = 185       # the stereo of the OAK-D Lite (extended disparity) ends at ~18 cm: closer is noise
MAX_DEPTH_MM = 1500
BACKGROUND_GAP_MM = 150  # what is this much behind the artifact's front is background
CENTRE = (0.3, 0.7)      # the artifact stands in the middle of the picture (x and y range)


@dataclass
class Detection:
    mask: np.ndarray      # bool, depth size
    front_mm: float       # nearest part of the artifact
    distance_mm: float    # median distance of the artifact
    box: tuple            # x0, y0, x1, y1 at depth size

    def fraction(self):
        """Share of the picture height and width the artifact takes."""
        h, w = self.mask.shape
        x0, y0, x1, y1 = self.box
        return (y1 - y0) / h, (x1 - x0) / w


def find_object(depth, K=None, centre=CENTRE):
    """The artifact in a depth map (uint16 millimetres, 0 = unknown), or None."""
    depth = np.asarray(depth)
    h, w = depth.shape
    valid = (depth > MIN_DEPTH_MM) & (depth < MAX_DEPTH_MM)
    cy0, cy1 = int(h * centre[0]), int(h * centre[1])
    cx0, cx1 = int(w * centre[0]), int(w * centre[1])
    middle = depth[cy0:cy1, cx0:cx1][valid[cy0:cy1, cx0:cx1]]
    if middle.size < 0.02 * (cy1 - cy0) * (cx1 - cx0):
        return None
    front = float(np.percentile(middle, 5))
    near = (valid & (depth < front + BACKGROUND_GAP_MM)).astype(np.uint8)
    # Stereo streaks along the plain table edge are thin horizontal lines at the artifact's distance:
    # a vertical opening removes them before the holes in the (sparse) artifact are closed.
    near = cv2.morphologyEx(near, cv2.MORPH_OPEN, np.ones((5, 1), np.uint8))
    near = cv2.morphologyEx(near, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    near = cv2.morphologyEx(near, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(near, connectivity=8)
    best, best_overlap = 0, 0
    for label in range(1, count):
        overlap = int((labels[cy0:cy1, cx0:cx1] == label).sum())
        if overlap > best_overlap:
            best, best_overlap = label, overlap
    if best == 0 or stats[best, cv2.CC_STAT_AREA] < 0.003 * h * w:
        return None
    mask = labels == best
    x, y, bw, bh = stats[best, :4]
    distance = float(np.median(depth[mask & valid]))
    return Detection(mask=mask, front_mm=front, distance_mm=distance, box=(int(x), int(y), int(x + bw), int(y + bh)))


def with_mask(det, mask):
    """The detection with a finer outline (e.g. refine_mask at the photo size), brought to the depth
    size: the stereo misses edges and the bottom of the artifact, the colour outline does not."""
    h, w = det.mask.shape
    small = cv2.resize(mask.astype(np.uint8), (w, h), interpolation=cv2.INTER_AREA) > 0
    if small.sum() < 0.5 * det.mask.sum():  # implausible: keep the depth outline
        return det
    return replace(det, mask=small)


def up_from_accelerometer(accel_imu, imu_to_camera):
    """Unit "up" vector in camera coordinates (x right, y down, z forward) from the accelerometer
    reading at rest (which points up) and the IMU-to-camera rotation."""
    up = np.asarray(imu_to_camera, float)[:3, :3] @ np.asarray(accel_imu, float)
    norm = np.linalg.norm(up)
    return up / norm if norm > 1e-6 else np.array([0.0, -1.0, 0.0])


def tilt_degrees(up):
    """How far the camera looks down (positive) or up (negative), in degrees. Looking down by t,
    "up" in camera coordinates is (0, -cos t, -sin t)."""
    up = np.asarray(up, float)
    return float(np.degrees(np.arcsin(np.clip(-up[2], -1, 1))))


def measure(det, depth, K, up=None):
    """(height_mm, visible_width_mm) of the artifact in one view.

    Every pixel of the artifact is placed in 3D with its own depth, or with the artifact's median
    distance where the stereo has none (edges, plain surfaces). Height is the extent along "up";
    width the extent along the horizontal direction across the view."""
    up = np.array([0.0, -1.0, 0.0]) if up is None else np.asarray(up, float)
    up = up / np.linalg.norm(up)
    ys, xs = np.nonzero(det.mask)
    if xs.size < 20:
        return None
    z = depth[ys, xs].astype(float)
    bad = (z < MIN_DEPTH_MM) | (z > det.front_mm + BACKGROUND_GAP_MM)
    z[bad] = det.distance_mm
    fx, fy, cx, cy = K[0][0], K[1][1], K[0][2], K[1][2]
    points = np.stack([(xs - cx) * z / fx, (ys - cy) * z / fy, z], axis=1)
    across = np.cross(up, [0.0, 0.0, 1.0])  # horizontal, perpendicular to the viewing direction
    if np.linalg.norm(across) < 1e-6:        # looking straight down: use the image x axis
        across = np.array([1.0, 0.0, 0.0])
    across /= np.linalg.norm(across)
    heights = points @ up
    widths = points @ across
    height = float(np.percentile(heights, 99.5) - np.percentile(heights, 0.5))
    width = float(np.percentile(widths, 99.5) - np.percentile(widths, 0.5))
    return height, width


def combine(measurements):
    """(length, width, height) in mm from the per-view (height, visible width) of one turn.

    Views half a turn apart (i and i + n/2) see the same width: the smaller of the two is kept,
    because a bad outline (shadow, background caught by the cut-out) only makes a view wider. Of
    those directions the largest is the length, the smallest the width; height is the median."""
    n = len(measurements)
    heights = [m[0] for m in measurements if m is not None]
    if not heights:
        return None
    widths = []
    if n % 2 == 0:
        for i in range(n // 2):
            pair = [m[1] for m in (measurements[i], measurements[i + n // 2]) if m is not None]
            if pair:
                widths.append(min(pair))
    else:
        widths = [m[1] for m in measurements if m is not None]
    return round(max(widths), 1), round(min(widths), 1), round(float(np.median(heights)), 1)


def refine_mask(image, coarse, work_width=1000, iterations=4):
    """Artifact mask at the photo size: the coarse depth mask (any size, same field of view) seeds
    GrabCut, which follows the colour edges of the photo. Falls back to the coarse mask."""
    h, w = image.shape[:2]
    scale = work_width / w
    small = cv2.resize(image, (work_width, int(round(h * scale))), interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    seed = cv2.resize(coarse.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST)
    k = max(3, sw // 80)
    sure_fg = cv2.erode(seed, np.ones((k, k), np.uint8), iterations=2)
    maybe = cv2.dilate(seed, np.ones((k, k), np.uint8), iterations=3)
    gc = np.full((sh, sw), cv2.GC_BGD, np.uint8)
    gc[maybe > 0] = cv2.GC_PR_BGD
    gc[seed > 0] = cv2.GC_PR_FGD
    gc[sure_fg > 0] = cv2.GC_FGD
    result = seed
    if sure_fg.any() and (gc == cv2.GC_BGD).any():
        try:
            bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
            cv2.grabCut(small, gc, None, bgd, fgd, iterations, cv2.GC_INIT_WITH_MASK)
            refined = np.isin(gc, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8)
            # keep the part connected to the depth seed (no stray background islands)
            count, labels = cv2.connectedComponents(refined)
            keep = np.unique(labels[(sure_fg > 0) & (refined > 0)])
            refined = np.isin(labels, keep[keep > 0]).astype(np.uint8)
            if 0.3 < refined.sum() / max(1, seed.sum()) < 3.0:  # a sane result, else keep the seed
                result = refined
        except cv2.error:
            pass
    result = cv2.morphologyEx(result, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    full = cv2.resize(result * 255, (w, h), interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(full, (0, 0), max(1.0, w / 2000)) > 127


def colour_mask(image, work_width=1000, iterations=5):
    """Artifact mask without depth (too close, plain surface): GrabCut from a rectangle in the middle
    of the picture, where the artifact stands. None when the result is implausible."""
    h, w = image.shape[:2]
    scale = work_width / w
    small = cv2.resize(image, (work_width, int(round(h * scale))), interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    rect = (int(sw * 0.2), int(sh * 0.05), int(sw * 0.6), int(sh * 0.9))
    gc = np.zeros((sh, sw), np.uint8)
    try:
        bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
        cv2.grabCut(small, gc, rect, bgd, fgd, iterations, cv2.GC_INIT_WITH_RECT)
    except cv2.error:
        return None
    fg = np.isin(gc, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(fg)
    if count < 2:
        return None
    best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    fg = (labels == best).astype(np.uint8)
    share = fg.mean()
    if not 0.01 < share < 0.6:
        return None
    full = cv2.resize(fg * 255, (w, h), interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(full, (0, 0), max(1.0, w / 2000)) > 127


def flatten_background(image, mask):
    """The photo with everything outside the artifact painted in the artifact's median colour:
    DeepCrack then finds no "cracks" in the room behind it."""
    out = image.copy()
    if mask is None or not mask.any():
        return out
    colour = np.median(image[mask], axis=0).astype(np.uint8)
    out[~mask] = colour
    return out


def square_box(masks, shape, margin=0.12):
    """(x0, y0, x1, y1): one square around the artifact in all views, with a margin, inside the photo."""
    h, w = shape[:2]
    union = np.zeros((h, w), bool)
    for m in masks:
        if m is not None and m.shape == (h, w):
            union |= m
    if not union.any():
        side = min(h, w)
        return (w - side) // 2, (h - side) // 2, (w + side) // 2, (h + side) // 2
    ys, xs = np.nonzero(union[:: 4, :: 4])
    x0, x1, y0, y1 = xs.min() * 4, xs.max() * 4 + 4, ys.min() * 4, ys.max() * 4 + 4
    side = int(max(x1 - x0, y1 - y0) * (1 + 2 * margin))
    side = min(side, h, w)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    bx0 = int(np.clip(cx - side // 2, 0, w - side))
    by0 = int(np.clip(cy - side // 2, 0, h - side))
    return bx0, by0, bx0 + side, by0 + side


def crop(image, box):
    x0, y0, x1, y1 = box
    return image[y0:y1, x0:x1]


def cutout_png(image, mask, box, max_side=2048):
    """PNG (RGBA) of the artifact in the crop box, transparent around it, at most max_side pixels."""
    rgb = crop(image, box)
    alpha = crop(mask.astype(np.uint8) * 255, box)
    alpha = cv2.GaussianBlur(alpha, (0, 0), max(0.8, rgb.shape[1] / 1500))  # soft edge, no halo steps
    rgba = np.dstack([rgb, alpha])
    if rgba.shape[0] > max_side:
        rgba = cv2.resize(rgba, (max_side, max_side), interpolation=cv2.INTER_AREA)
    ok, buffer = cv2.imencode(".png", rgba, [cv2.IMWRITE_PNG_COMPRESSION, 6])
    if not ok:
        raise RuntimeError("не удалось сохранить PNG")
    return buffer.tobytes()


def jpeg(image, quality=93):
    ok, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("не удалось сжать JPEG")
    return buffer.tobytes()


def guide(det, up, fraction_ok=(0.3, 0.75)):
    """Short hints for placing the camera: list of (text, ok)."""
    hints = []
    if det is None:
        return [("Артефакт не найден: поставьте его в центр стола", False)]
    cm = det.distance_mm / 10
    tall, _ = det.fraction()
    if det.front_mm < 200:
        hints.append((f"{cm:.0f} см: слишком близко, отодвиньте камеру", False))
    elif tall > fraction_ok[1]:
        hints.append((f"{cm:.0f} см: не помещается, отодвиньте камеру", False))
    elif tall < fraction_ok[0] and det.front_mm > 260:
        hints.append((f"{cm:.0f} см: далеко, придвиньте камеру", False))
    else:
        hints.append((f"{cm:.0f} см: расстояние хорошее", True))
    h, w = det.mask.shape
    x0, y0, x1, y1 = det.box
    off = ((x0 + x1) / 2 - w / 2) / w
    if abs(off) > 0.12:
        hints.append(("сдвиньте камеру " + ("вправо" if off > 0 else "влево"), False))
    if y0 < 0.04 * h:
        hints.append(("верх не виден: поднимите камеру", False))
    if up is not None:
        tilt = tilt_degrees(up)
        if tilt < 10:
            hints.append((f"наклон {tilt:.0f}°: наклоните вниз на 15-25°", False))
        elif tilt > 40:
            hints.append((f"наклон {tilt:.0f}°: слишком сверху", False))
        else:
            hints.append((f"наклон {tilt:.0f}°", True))
    return hints
