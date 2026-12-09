"""Size of the artifact from its outlines and the turntable's axis (OAK-D scans on a coloured turntable).

The depth camera's height misses a glossy top: one jar measured 115 mm in one turn and 95 mm in the
next (the camera had been moved), its outline 121-130 mm. Here the vase's own depth is not used:
  * the turntable's rim (its colour, table_like) in every photo, put on the turntable top (depth of the
    matte top only, inside the rim and away from the artifact), gives a circle: the axis. One table
    measured 123.8 / 123.1 mm radius in two turns, rim points within 0.6 mm of the circle.
  * an outline pixel's ray passes the axis at the artifact's radius (its closest approach); its height
    there is the height at that radius. The top outline is the far side of the mouth: one mouth radius
    behind the axis, so the ray is that much lower there.
The same jar: 119.0 and 118.9 mm tall, 97.3 and 97.2 mm wide in the two turns.
sizes() returns None (the caller keeps the depth measurement) when there is no coloured rim, too little
of it, a poor circle or too little depth on the top.
"""
import cv2
import numpy as np

import depth_scan as ds

WORK_WIDTH = 1000
MIN_RIM_POINTS = 300      # rim pixels over all views
MAX_RIM_RESIDUAL = 2.0    # mm: median distance of the rim points from the fitted circle
MIN_TOP_POINTS = 500      # depth points on the turntable top over all views
ARTIFACT_MARGIN = 0.24    # of the work width: rim pixels this close to the artifact are left out


def _lit_table(small):
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    colour = ds.table_colour(small, lab)
    if colour is None:
        return None
    a, b = lab[..., 1] - 128, lab[..., 2] - 128
    near = np.hypot(a - (colour[1] - 128), b - (colour[2] - 128)) < ds.TABLE_CHROMA_DISTANCE
    return near & (lab[..., 0] >= colour[0] - ds.TABLE_SHADOW_DARKER)


def _fit_circle(points):
    """Centre, radius and median residual of a circle through 2D points (outliers dropped)."""
    a = np.c_[2 * points, np.ones(len(points))]
    b = (points ** 2).sum(1)
    for _ in range(5):
        sol = np.linalg.lstsq(a, b, rcond=None)[0]
        centre = sol[:2]
        radius = float(np.sqrt(max(sol[2] + centre @ centre, 0.0)))
        off = np.abs(np.linalg.norm(points - centre, axis=1) - radius)
        keep = off < max(2.0, 2.5 * np.median(off))
        if keep.sum() < 10:
            break
        a, b, points = a[keep], b[keep], points[keep]
    return centre, radius, float(np.median(off))


def _view_rim_and_top(image, mask, shot):
    """(rim pixels at the work width, intrinsics there, turntable-top depth heights along up) or None."""
    h, w = image.shape[:2]
    hs = int(round(h * WORK_WIDTH / w))
    small = cv2.resize(image, (WORK_WIDTH, hs), interpolation=cv2.INTER_AREA)
    art = cv2.resize(mask.astype(np.uint8), (WORK_WIDTH, hs), interpolation=cv2.INTER_NEAREST)
    lit = _lit_table(small)
    if lit is None or not lit.any():
        return None
    lit = cv2.morphologyEx(lit.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(lit)
    if count < 2:
        return None
    table = (labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))).astype(np.uint8)
    contour = max(cv2.findContours(table, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=len)[:, 0, :]
    k = int(ARTIFACT_MARGIN * WORK_WIDTH) | 1
    near_art = cv2.dilate(art, np.ones((k, k), np.uint8)) > 0
    keep = ((contour[:, 0] > 3) & (contour[:, 0] < WORK_WIDTH - 4) & (contour[:, 1] > 3)
            & (contour[:, 1] < hs - 4) & ~near_art[contour[:, 1], contour[:, 0]])
    scale = WORK_WIDTH / shot.depth.shape[1]
    k_work = np.array(shot.intrinsics, float) * [[scale], [scale], [1]]
    hull = np.zeros_like(table)
    cv2.drawContours(hull, [cv2.convexHull(cv2.findNonZero(table))], -1, 1, -1)
    hull = cv2.erode(hull, np.ones((15, 15), np.uint8)) & (cv2.dilate(art, np.ones((41, 41), np.uint8)) == 0)
    top = cv2.resize(hull, shot.depth.shape[::-1], interpolation=cv2.INTER_NEAREST) > 0
    depth = shot.depth.astype(float)
    kd = np.array(shot.intrinsics, float)
    ys, xs = np.nonzero(top & (depth > ds.MIN_DEPTH_MM))
    z = depth[ys, xs]
    points = np.c_[(xs - kd[0, 2]) / kd[0, 0] * z, (ys - kd[1, 2]) / kd[1, 1] * z, z]
    return contour[keep].astype(float), k_work, points


def sizes(shots, images, masks):
    """(heights, widths) per view in mm (lists, None where a view has no mask), or None. widths: the
    artifact's extent across the view at its widest, measured at the axis."""
    views = [i for i, m in enumerate(masks) if m is not None and getattr(shots[i], "up", None) is not None
             and getattr(shots[i], "depth", None) is not None]
    if len(views) < 3:
        return None
    up = np.mean([np.asarray(shots[i].up, float) / np.linalg.norm(shots[i].up) for i in views], axis=0)
    up /= np.linalg.norm(up)
    rims, tops = [], []
    for i in views:
        found = _view_rim_and_top(images[i], masks[i], shots[i])
        if found is not None:
            rims.append(found[:2])
            tops.append(found[2] @ up)
    if not rims or sum(len(r[0]) for r in rims) < MIN_RIM_POINTS or sum(len(t) for t in tops) < MIN_TOP_POINTS:
        return None
    level = float(np.median([np.median(t) for t in tops if len(t)]))
    across = np.cross(up, [0.0, 0.0, 1.0])
    if np.linalg.norm(across) < 1e-6:
        return None
    across /= np.linalg.norm(across)
    other = np.cross(up, across)
    on_top = []
    for pixels, k in rims:
        rays = np.c_[(pixels[:, 0] - k[0, 2]) / k[0, 0], (pixels[:, 1] - k[1, 2]) / k[1, 1], np.ones(len(pixels))]
        along = rays @ up
        ok = np.abs(along) > 1e-3
        on_top.append(rays[ok] * (level / along[ok])[:, None])
    on_top = np.vstack(on_top)
    if len(on_top) < MIN_RIM_POINTS:
        return None
    centre2, radius, residual = _fit_circle(np.c_[on_top @ across, on_top @ other])
    if residual > MAX_RIM_RESIDUAL or not 30 < radius < 1000:
        return None
    centre = centre2[0] * across + centre2[1] * other + level * up

    def past_axis(u, v, k):
        """Distance of the pixel's ray from the axis where it passes closest, the height above the
        turntable there and the ray direction."""
        d = np.array([(u - k[0, 2]) / k[0, 0], (v - k[1, 2]) / k[1, 1], 1.0])
        d /= np.linalg.norm(d)
        b = d @ up
        den = 1.0 - b * b
        if den < 1e-6:
            return None
        dd, e = d @ -centre, up @ -centre
        s = (b * e - dd) / den
        t = (e - b * dd) / den
        return float(np.linalg.norm(s * d - (centre + t * up))), float(t), d

    heights, widths = [None] * len(masks), [None] * len(masks)
    for i in views:
        mask = masks[i]
        h, w = mask.shape
        k = np.array(shots[i].intrinsics, float) * [[w / shots[i].depth.shape[1]], [w / shots[i].depth.shape[1]], [1]]
        rows = np.nonzero(mask.any(axis=1))[0]
        if rows.size < 20:
            continue
        spans = []
        for y in range(rows[0] + 2, rows[-1] - 1, 8):
            xs = np.nonzero(mask[y])[0]
            left, right = past_axis(xs[0] - 0.5, y, k), past_axis(xs[-1] + 0.5, y, k)
            if left is None or right is None:
                continue
            spans.append((left[0], right[0]))
        if len(spans) < 5:
            continue
        spans = np.array(spans)
        top_row = rows[0]
        xs = np.nonzero(mask[top_row])[0]
        at_top = past_axis(xs.mean(), top_row, k)
        if at_top is None:
            continue
        mouth = float(np.median(spans[:4].mean(axis=1)))
        below = np.arcsin(min(1.0, abs(at_top[2] @ up)))
        heights[i] = at_top[1] - mouth * np.tan(below)
        # the widest part over ~50 rows (a median along the outline): a strip of the backdrop stuck to
        # one shoulder for a few rows does not widen it
        across_rows = spans.sum(axis=1)
        half = min(3, (len(across_rows) - 1) // 2)
        smooth = [np.median(across_rows[max(0, j - half):j + half + 1]) for j in range(len(across_rows))]
        widths[i] = float(max(smooth))
    if sum(x is not None for x in heights) < 3:
        return None
    return heights, widths
