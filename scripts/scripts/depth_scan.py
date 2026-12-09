"""Artifact segmentation and measurement from the OAK-D Lite depth map (pure numpy / OpenCV).

The turntable top is plain plastic: the passive stereo of the OAK-D Lite sees no texture there and
returns no depth for it, so nothing here relies on the table. The artifact is found as the nearest
depth region at the centre of the picture; the colour photo refines its outline (GrabCut, which
also separates it from the table by colour). "Up" comes from the camera's accelerometer.

  find_object(depth, K)            -> Detection (mask at depth size, distance) or None
  measure(detection, depth, K, up) -> height and visible width in mm for one view (None: too steep)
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
    background: np.ndarray = None  # bool, depth size: surely not the artifact (table top, far away)
    table: np.ndarray = None       # bool, depth size: the turntable top (plane found in the depth)
    depth_mask: np.ndarray = None  # bool: the pixels the depth itself found (set by with_mask)
    plane: tuple = None            # (normal, offset) of the turntable top in camera space, if seen

    def fraction(self):
        """Share of the picture height and width the artifact takes."""
        h, w = self.mask.shape
        x0, y0, x1, y1 = self.box
        return (y1 - y0) / h, (x1 - x0) / w


DEFAULT_K = np.array([[466.0, 0, 320], [0, 466.0, 240], [0, 0, 1]])  # OAK-D Lite colour camera at 640 x 480
TABLE_TOLERANCE_MM = 7    # depth points this close to the table plane belong to the table
MAX_TABLE_TILT_DEG = 20   # the table plane is (nearly) horizontal: its normal is within this of "up"
MIN_TABLE_SHARE = 0.08    # the table holds at least this share of the depth points
# A horizontal slice of the artifact (its flat top, a band of its wall, the bottom of a round body)
# can hold as many depth points as the table, and a plain table top holds none (_table_or_none):
BELOW_TABLE_MM = 2 * TABLE_TOLERANCE_MM  # nothing of the artifact is further below its table than this
MAX_BELOW_SHARE = 0.05    # ... a plane with more of the middle of the picture that far below cuts it
WALL_CELL_MM = 6          # horizontal cells for "is there depth straight above this point"
WALL_CHECK_MM = 60        # ... looked for up to this height above the plane
MAX_WALL_SHARE = 0.6      # a "table" with depth straight above more of its points is a band of a wall
MAX_REFIT_TURN_DEG = 5    # the least-squares fit of a flat table turns its plane by less than this


def _horizontal_axes(up):
    """Two unit vectors that span the plane perpendicular to ``up``."""
    a = np.cross(up, [1.0, 0.0, 0.0])
    if np.linalg.norm(a) < 0.5:
        a = np.cross(up, [0.0, 0.0, 1.0])
    a /= np.linalg.norm(a)
    return a, np.cross(up, a)


def _table_or_none(normal, offset, sample, height, column, up, artifact):
    """The plane refined by least squares over its inliers, or None when it is a slice of the artifact
    rather than the table it stands on (seen on the real turntable: none of these comes near its limit):
    * the artifact cannot reach below its table: a real share of the depth in the middle of the picture
      far below the plane means that the plane cuts through the artifact (its flat top, a round body);
    * a table top has nothing straight above most of its visible points, while a band of the artifact's
      upright wall has the rest of the wall straight above it (``column``: the vertical column of space,
      along gravity, that each sample point is in);
    * the table is flat: around the bottom of a round body the refined plane turns away."""
    if artifact is not None and len(artifact):
        if np.mean(artifact @ normal - offset < -BELOW_TABLE_MM) > MAX_BELOW_SHARE:
            return None
    inliers = np.abs(height) < TABLE_TOLERANCE_MM
    above = (height > TABLE_TOLERANCE_MM + 3) & (height < WALL_CHECK_MM)
    if above.any() and np.isin(column[inliers], column[above]).mean() > MAX_WALL_SHARE:
        return None
    points = sample[inliers]
    centre = points.mean(0)
    _, _, vt = np.linalg.svd(points - centre, full_matrices=False)
    refined = vt[2] if vt[2] @ up > 0 else -vt[2]
    if refined @ normal < np.cos(np.radians(MAX_REFIT_TURN_DEG)):
        return None
    return refined, float(refined @ centre)


def table_plane(points, up, iterations=300, seed=0, artifact=None):
    """(unit normal pointing up, offset) of the turntable top: the plane with the most depth points
    whose normal is within MAX_TABLE_TILT_DEG of ``up`` (RANSAC), or None when the table shows no
    depth (plain top seen from the side). Signed height of a point p above it: p @ normal - offset.
    ``artifact``: depth points in the middle of the picture, where the artifact stands; planes that
    are a slice of the artifact instead of the table are skipped (_table_or_none)."""
    up = np.asarray(up, float) / np.linalg.norm(up)
    if len(points) < 300 or not np.all(np.isfinite(up)):
        return None
    rng = np.random.default_rng(seed)
    sample = points[rng.choice(len(points), size=min(len(points), 6000), replace=False)]
    if artifact is not None and len(artifact) > 2000:  # own generator: the plane search draws as before
        artifact = artifact[np.random.default_rng(seed + 1).choice(len(artifact), size=2000, replace=False)]
    a_axis, b_axis = _horizontal_axes(up)
    cells = np.floor(np.stack([sample @ a_axis, sample @ b_axis], axis=1) / WALL_CELL_MM).astype(np.int64)
    column = cells[:, 0] * 1_000_003 + cells[:, 1]  # one number per cell (|cells| stay far below 10^6)
    best, best_count = None, int(np.ceil(MIN_TABLE_SHARE * len(sample))) - 1
    cos_limit = np.cos(np.radians(MAX_TABLE_TILT_DEG))
    for _ in range(iterations):
        a, b, c = sample[rng.choice(len(sample), 3, replace=False)]
        normal = np.cross(b - a, c - a)
        norm = np.linalg.norm(normal)
        if norm < 1e-6:
            continue
        normal /= norm
        if normal @ up < 0:
            normal = -normal
        if normal @ up < cos_limit:
            continue
        offset = normal @ a
        height = sample @ normal - offset
        count = int((np.abs(height) < TABLE_TOLERANCE_MM).sum())
        if count > best_count:
            plane = _table_or_none(normal, offset, sample, height, column, up, artifact)
            if plane is not None:
                best, best_count = plane, count
    return best


def find_object(depth, K=None, up=None, centre=CENTRE):
    """The artifact in a depth map (uint16 millimetres, 0 = unknown), or None.

    With ``up`` (camera coordinates, from the accelerometer) the turntable top is found as a plane
    and everything on or below it is ignored: looking down at the table, its near edge is as close
    as the artifact. Without a plane (plain table seen from the side: no depth on it) the nearest
    region in the middle of the picture is the artifact."""
    depth = np.asarray(depth)
    h, w = depth.shape
    K = DEFAULT_K if K is None else np.asarray(K, float)
    valid = (depth > MIN_DEPTH_MM) & (depth < MAX_DEPTH_MM)
    measured = valid.copy()
    table = np.zeros_like(valid)
    plane = None
    cy0, cy1 = int(h * centre[0]), int(h * centre[1])
    cx0, cx1 = int(w * centre[0]), int(w * centre[1])
    if up is not None and valid.sum() > 300:
        ys, xs = np.nonzero(valid)
        z = depth[ys, xs].astype(float)
        points = np.stack([(xs - K[0][2]) * z / K[0][0], (ys - K[1][2]) * z / K[1][1], z], axis=1)
        in_middle = (ys >= cy0) & (ys < cy1) & (xs >= cx0) & (xs < cx1)
        artifact = None
        if in_middle.any():  # the nearest depth in the middle of the picture: the artifact (and table)
            artifact = points[in_middle & (z < np.percentile(z[in_middle], 5) + BACKGROUND_GAP_MM)]
        plane = table_plane(points[z < 1000], up, artifact=artifact)
        if plane is not None:
            normal, offset = plane
            height = points @ normal - offset
            keep = (height > TABLE_TOLERANCE_MM + 3) & (height < 500)
            above = np.zeros_like(valid)
            above[ys[keep], xs[keep]] = True
            table[ys[height <= TABLE_TOLERANCE_MM], xs[height <= TABLE_TOLERANCE_MM]] = True
            valid = above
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
    distance = float(np.median(depth[mask & (depth > 0)]))
    background = (table | (measured & (depth > front + BACKGROUND_GAP_MM))) & ~mask
    return Detection(mask=mask, front_mm=front, distance_mm=distance, box=(int(x), int(y), int(x + bw), int(y + bh)),
                     background=background, table=table & ~mask, plane=plane)


def with_mask(det, mask):
    """The detection with a finer outline (e.g. refine_mask at the photo size), brought to the depth
    size: the stereo misses edges and the bottom of the artifact, the colour outline does not."""
    h, w = det.mask.shape
    small = cv2.resize(mask.astype(np.uint8), (w, h), interpolation=cv2.INTER_AREA) > 0
    if small.sum() < 0.5 * det.mask.sum():  # implausible: keep the depth outline
        return det
    return replace(det, mask=small, depth_mask=det.mask if det.depth_mask is None else det.depth_mask)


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


MAX_MEASURE_TILT_DEG = 60  # measure() refuses steeper views (the guide asks for 10..40 degrees)
MIN_RAY_FORWARD = 0.1      # rays closer than ~84 degrees to the axis plane hardly meet it


def axis_offset(points, up, across, forward, bins=12):
    """Where the vertical axis of a round artifact is, along the horizontal viewing direction
    (``forward``), from its visible front surface: circles with one common centre and a radius per
    height band are fitted (linear least squares). None for flat or irregular surfaces."""
    if len(points) < 200:
        return None
    a, b, h = points @ across, points @ forward, points @ up
    edges = np.quantile(h, np.linspace(0, 1, bins + 1))
    band = np.clip(np.searchsorted(edges, h, side="right") - 1, 0, bins - 1)
    rows = np.zeros((len(points), 2 + bins))
    rows[:, 0], rows[:, 1] = 2 * a, 2 * b
    rows[np.arange(len(points)), 2 + band] = 1.0  # per band: r^2 - a0^2 - b0^2
    try:
        sol, *_ = np.linalg.lstsq(rows, a * a + b * b, rcond=None)
    except np.linalg.LinAlgError:
        return None
    a0, b0 = sol[0], sol[1]
    radii_sq = sol[2:] + a0 * a0 + b0 * b0
    if np.any(radii_sq <= 0):
        return None
    radii = np.sqrt(radii_sq)
    radius = float(np.median(radii))
    half_width = 0.5 * float(np.percentile(a, 99) - np.percentile(a, 1))
    front = float(np.median(b))
    # a round surface: the centre is behind the front, the radius about the half width
    if not (front < b0 < front + 1.5 * half_width + 5) or radius > 2.5 * half_width + 5:
        return None
    return float(b0), np.minimum(radii, 2 * half_width)


def measure(det, depth, K, up=None):
    """(height_mm, visible_width_mm) of the artifact in one view, or None.

    The outline of a round artifact is not where its front surface is: the sides that form it lie
    in the plane of the turntable axis, behind the front. That axis is found by fitting circles to
    the front surface (axis_offset); outline pixels and pixels without stereo depth are placed in
    the axis plane. For a flat front (no circle fits) they are placed at the front's depth.
    Height is the extent along "up", width along the horizontal direction across the view.
    None when the camera looks down (or up) more steeply than MAX_MEASURE_TILT_DEG: the axis plane is
    then seen nearly edge-on, and rays that hardly meet it made the width kilometres (or zero)."""
    up = np.array([0.0, -1.0, 0.0]) if up is None else np.asarray(up, float)
    up = up / np.linalg.norm(up)
    if not np.all(np.isfinite(up)) or abs(tilt_degrees(up)) > MAX_MEASURE_TILT_DEG:
        return None
    ys, xs = np.nonzero(det.mask)
    if xs.size < 20:
        return None
    z = depth[ys, xs].astype(float)
    good = (z >= MIN_DEPTH_MM) & (z <= det.front_mm + BACKGROUND_GAP_MM)
    # for the height only depth the detection itself gave to the artifact: at its lower edge the
    # table's depth reaches under the outline
    own = good & det.depth_mask[ys, xs] if det.depth_mask is not None else good
    fx, fy, cx, cy = K[0][0], K[1][1], K[0][2], K[1][2]
    rays = np.stack([(xs - cx) / fx, (ys - cy) / fy, np.ones_like(xs, float)], axis=1)
    across = np.cross(up, [0.0, 0.0, 1.0])  # horizontal, perpendicular to the viewing direction
    if np.linalg.norm(across) < 1e-6:        # looking straight down: use the image x axis
        across = np.array([1.0, 0.0, 0.0])
    across /= np.linalg.norm(across)
    forward = np.cross(across, up)
    forward /= np.linalg.norm(forward)
    if forward[2] < 0:
        forward = -forward
    front_points = rays[good] * z[good][:, None]
    fit = axis_offset(front_points, up, across, forward)
    if fit is None:  # flat or unknown: the outline is at the front's depth
        plane = float(np.median(front_points @ forward)) if good.any() else det.distance_mm * forward[2]
        r_low = r_high = 0.0
    else:
        plane, radii = fit
        r_low, r_high = float(radii[0]), float(radii[-1])
    # every ray meets the axis plane (points with p . forward = plane), unless it runs (nearly) along
    # it: such rays would put their pixel any distance away, so they are left out
    along = rays @ forward
    usable = along > MIN_RAY_FORWARD
    if usable.sum() < 20:
        return None
    on_plane = rays[usable] * (plane / along[usable])[:, None]
    widths = on_plane @ across
    width = float(np.percentile(widths, 99.5) - np.percentile(widths, 0.5))
    # The lowest outline is the front of the base (one base radius before the axis), the highest the
    # back of the top (one top radius behind it); seen from above, putting them on the axis plane
    # would stretch the height.
    offset = np.zeros(len(xs))
    if fit is not None:
        image_low = ys >= np.percentile(ys, 97)
        image_high = ys <= np.percentile(ys, 3)
        offset[image_low] = -r_low
        offset[image_high] = r_high
    t_contour = (plane + offset) / np.maximum(along, MIN_RAY_FORWARD)
    on_contour = rays * t_contour[:, None]
    points = np.where(good[:, None], rays * z[:, None], on_contour)[good | usable]
    heights = points @ up
    outline_height = float(np.percentile(heights, 99.5) - np.percentile(heights, 0.5))
    if det.plane is not None and own.sum() > 100:
        # the artifact stands on the turntable top: its height is how far its highest depth points
        # are above that plane (no guess about the outline needed)
        normal, level = det.plane
        height = float(np.percentile(rays[own] * z[own][:, None] @ normal - level, 99.5))
        # A glossy thin neck often has no stereo depth: then the highest depth point is its shoulder.
        # One jar gave 98 mm in five views of a turn and 117 mm in the sixth (and 117 mm in every view
        # of the turn before); the outline said 121-129 mm in all of them. combine() leaves such a view
        # out of the height.
        return Measurement(height, width, top_missing=height < TOP_SEEN_SHARE * outline_height,
                           outline=outline_height)
    return Measurement(outline_height, width)


TOP_SEEN_SHARE = 0.9  # depth height below this share of the outline height: the depth missed the top


class Measurement(tuple):
    """(height_mm, visible_width_mm) of one view; top_missing: its height comes from depth that did
    not reach the artifact's top (see measure)."""

    def __new__(cls, height, width, top_missing=False, outline=None):
        self = super().__new__(cls, (height, width))
        self.top_missing = bool(top_missing)
        self.outline = outline  # the height from the outline (see measure)
        return self


def combine(measurements):
    """(length, width, height) in mm from the per-view (height, visible width) of one turn.

    Views half a turn apart (i and i + n/2) see the same width: the smaller of the two is kept,
    because a bad outline (shadow, background caught by the cut-out) only makes a view wider. Of
    those directions the largest is the length, the smallest the width; height is the median."""
    n = len(measurements)
    heights = [m[0] for m in measurements if m is not None]
    if not heights:
        return None
    seen = [m[0] for m in measurements if m is not None and not getattr(m, "top_missing", False)]
    outlines = [m.outline for m in measurements if m is not None and getattr(m, "outline", None)]
    if not seen and outlines:
        # No view's depth reached the glossy top (a jar 115-120 mm tall came out 95 mm from depth after
        # the camera was moved closer): the outline's height is far nearer.
        heights = outlines
    heights = seen or heights  # views whose depth missed the top only when no other view has it
    widths = []
    if n % 2 == 0:
        for i in range(n // 2):
            pair = [m[1] for m in (measurements[i], measurements[i + n // 2]) if m is not None]
            if pair:
                widths.append(min(pair))
    else:
        widths = [m[1] for m in measurements if m is not None]
    return round(max(widths), 1), round(min(widths), 1), round(float(np.median(heights)), 1)


TABLE_CHROMA_DISTANCE = 18  # a pixel this close to the table colour (Lab a/b, lightness ignored) is table
TABLE_HUE_MIN_CHROMA = 20    # a table this colourful also claims its shadow by hue angle (see table_like)
TABLE_HUE_DEGREES = 20       # ... pixels within this of the table's hue angle (Lab a/b) ...
TABLE_SHADOW_MIN_CHROMA = 8  # ... that still have this much colour
TABLE_SHADOW_DARKER = 12     # ... and are this much darker (Lab L) than the table


def table_colour(small, lab=None):
    """Lab colour (OpenCV 0..255 scale) of the turntable top, or None when the table is grey / white
    or not found: the most common saturated hue in the lower part of the picture (see table_like)."""
    sh, sw = small.shape[:2]
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    lower = hsv[int(sh * 0.4):]
    saturated = (lower[:, :, 1] > 70) & (lower[:, :, 2] > 40)
    if saturated.sum() < 0.03 * lower.shape[0] * lower.shape[1]:
        return None
    # A desk lit by a tinted lamp is "saturated" too, in nearly the turntable's hue (a cyan room light:
    # desk hue 99, S 176; green turntable hue 91, S 250): the median of both is neither colour, and the
    # table was then ignored. A painted turntable is far more saturated: use only that when it is there.
    vivid = saturated & (lower[:, :, 1] > 210) & (lower[:, :, 2] > 90)
    if vivid.sum() >= 0.03 * lower.shape[0] * lower.shape[1]:
        saturated = vivid
    hue = lower[:, :, 0].astype(int)
    hist = np.bincount(hue[saturated], minlength=180).astype(float)
    smooth = np.convolve(np.concatenate([hist[-15:], hist, hist[:15]]), np.ones(31), mode="same")[15:-15]
    peak = int(np.argmax(smooth))  # hue is circular (0..179); the window is +-15
    in_peak = saturated & (np.abs((hue - peak + 90) % 180 - 90) <= 15)
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32) if lab is None else lab
    colour = np.median(lab[int(sh * 0.4):][in_peak], axis=0)
    if np.hypot(colour[1] - 128, colour[2] - 128) < 12:  # a grey / white table: colour says nothing
        return None
    return colour


def table_like(small, seed=None):
    """Pixels of the turntable's colour (bool, size of ``small``), or none when the table is grey /
    white or has the artifact's colour. The table colour is the most common saturated hue in the
    lower part of the picture (the turntable top fills it); only the colour (Lab a, b) counts, not the
    lightness, so the artifact's shadow on the table is still table."""
    sh, sw = small.shape[:2]
    none = np.zeros((sh, sw), bool)
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    colour = table_colour(small, lab)
    if colour is None:
        return none
    if seed is not None and seed.any():
        art = np.median(lab[seed > 0], axis=0)
        if np.hypot(art[1] - colour[1], art[2] - colour[2]) < 2 * TABLE_CHROMA_DISTANCE:
            return none  # the artifact has the table's colour: no help from colour
    a, b = lab[:, :, 1] - 128, lab[:, :, 2] - 128
    near = np.hypot(a - (colour[1] - 128), b - (colour[2] - 128)) < TABLE_CHROMA_DISTANCE
    table_chroma = np.hypot(colour[1] - 128, colour[2] - 128)
    if table_chroma >= TABLE_HUE_MIN_CHROMA:
        # The artifact's shadow on the table is darker and greyer: its chroma falls out of the
        # distance above, and GrabCut gave the artifact a "skirt" of shadowed table that Tripo built
        # into a wider foot. The shadow keeps the table's hue angle (Lab a/b direction), which a
        # dark artifact does not share; only darker pixels with some colour left count (the blend
        # of a light artifact's edge with the table is not shadow: it cost ~1 mm of height).
        hue = np.degrees(np.arctan2(colour[2] - 128, colour[1] - 128))
        turn = np.abs((np.degrees(np.arctan2(b, a)) - hue + 180) % 360 - 180)
        shadow = lab[:, :, 0] < colour[0] - TABLE_SHADOW_DARKER  # a shadow is darker than the table
        near |= shadow & (turn < TABLE_HUE_DEGREES) & (np.hypot(a, b) > TABLE_SHADOW_MIN_CHROMA)
    return near & ~mirrored_table(lab, near, colour)


TABLE_EDGE_STEP = 4.0  # Lab lightness per pixel (smoothed, at ~1000 px width): an outline, not a shadow


def mirrored_table(lab, near, colour):
    """The part of ``near`` (table colour) that is the table mirrored on the artifact, not the table:
    darker than the table and cut off from the lit table top by a sharp lightness edge. A glaze mirrors
    the table at its lower edge, so that band has the table's hue; it was taken for the table's shadow
    and a jar came out ~50 px (full photo) too narrow at its foot, with a step under its shoulder, and
    Tripo modelled that. The artifact's outline there is a sharp edge (~13 lightness per pixel); a shadow
    on the table fades into the lit top (~1-2 per pixel) and stays table, so does a lit table part
    behind an edge (the floor around the turntable may have its colour too)."""
    light = lab[:, :, 0]
    smooth = cv2.GaussianBlur(light, (0, 0), 1.0)
    step = np.hypot(cv2.Sobel(smooth, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(smooth, cv2.CV_32F, 0, 1, ksize=3)) / 8
    edge = cv2.dilate((step > TABLE_EDGE_STEP).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    darker = light < colour[0] - TABLE_SHADOW_DARKER
    lit = near & ~darker & ~edge
    if not lit.any():
        return np.zeros_like(near)
    count, labels = cv2.connectedComponents((near & ~edge).astype(np.uint8))
    reached = np.unique(labels[lit])
    reached = reached[reached > 0]
    return near & darker & ~np.isin(labels, reached)


def drop_thin_parts(mask, keep_touching=None, share=0.2, protect=None, protect_share=0.3):
    """``mask`` (uint8 0/1) without pieces stuck to its side: a window sill, a cable or the room behind
    the artifact that GrabCut took for it (Tripo then models "ears" or a "handle"). An opening with a
    kernel of ``share`` of the mask's width cuts off what is thinner than that; the part connected
    to ``keep_touching`` (or the biggest part) is kept. A cut-off piece that the depth camera saw at
    the artifact's distance (at least ``protect_share`` of it in ``protect``, the depth seed) is
    real, a handle or a spout, and is given back."""
    rows = np.count_nonzero(mask, axis=1)
    if not rows.any():
        return mask
    # the artifact's own width: the median over its rows (strips stuck to its side make the outline
    # much wider in a few rows only, and a kernel sized by those ate the neck)
    k = int(np.median(rows[rows > 0]) * share)
    if k < 3:
        return mask
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(opened)
    if count < 2:
        return mask
    ids = None
    if keep_touching is not None:
        ids = np.unique(labels[(keep_touching > 0) & (opened > 0)])
        ids = ids[ids > 0]
    if ids is None or not ids.size:
        ids = [1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))]
    body = np.isin(labels, ids).astype(np.uint8)
    # give back the original outline right at the body (the opening also rounds real corners a
    # little), but not the stumps of what was cut off
    r = max(3, k // 6)
    near = cv2.dilate(body, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r, r)))
    result = (mask & near).astype(np.uint8)
    if protect is not None:
        cut = ((mask > 0) & (result == 0)).astype(np.uint8)
        count, labels = cv2.connectedComponents(cut)
        if count > 1:
            seen = np.bincount(labels[protect > 0].ravel(), minlength=count)
            size = np.bincount(labels.ravel(), minlength=count)
            real = [i for i in range(1, count) if seen[i] >= protect_share * size[i]]
            if real:
                result[np.isin(labels, real)] = 1
    return result


def refine_mask(image, coarse, work_width=1000, iterations=5, background=None, grow=0.6, table=None):
    """Artifact mask at the photo size: the coarse depth mask (any size, same field of view) seeds
    GrabCut, which follows the colour edges of the photo. The stereo often sees only part of the
    artifact (glossy or dark parts have no depth), so GrabCut may grow the mask by colour inside the
    seed's box enlarged by ``grow``; only what depth knows to be background (``background``: table top,
    far away) and the area outside that box are sure background. Falls back to the coarse mask."""
    h, w = image.shape[:2]
    scale = work_width / w
    small = cv2.resize(image, (work_width, int(round(h * scale))), interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    seed = cv2.resize(coarse.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST)
    k = max(3, sw // 80)
    sure_fg = cv2.erode(seed, np.ones((k, k), np.uint8), iterations=2)
    gc = np.full((sh, sw), cv2.GC_BGD, np.uint8)
    ys, xs = np.nonzero(seed)
    if xs.size:
        x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
        gx, gy = int((x1 - x0) * grow), int((y1 - y0) * grow)
        gc[max(0, y0 - gy):min(sh, y1 + gy + 1), max(0, x0 - gx):min(sw, x1 + gx + 1)] = cv2.GC_PR_BGD
    if background is not None:
        bg = cv2.resize(background.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST)
        bg = cv2.erode(bg, np.ones((3, 3), np.uint8))  # depth edges are a little wider than the object
        gc[(bg > 0) & (gc == cv2.GC_PR_BGD)] = cv2.GC_BGD
    # The turntable top has one colour: inside its outline, what is not table-coloured and touches
    # the depth seed is the artifact (its dark or glossy parts often have no depth).
    on_table = table_like(small, seed)
    if on_table.any():
        count, labels, stats, _ = cv2.connectedComponentsWithStats(on_table.astype(np.uint8))
        if count > 1:
            biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
            hull = cv2.convexHull(np.argwhere(labels == biggest)[:, ::-1].astype(np.int32))
            inside = np.zeros((sh, sw), np.uint8)
            cv2.fillConvexPoly(inside, hull, 1)
            candidate = ((inside > 0) & ~on_table) | (seed > 0)
            count, labels = cv2.connectedComponents(candidate.astype(np.uint8))
            touching = np.unique(labels[(seed > 0)])
            body = np.isin(labels, touching[touching > 0]) & (inside > 0) & ~on_table
            gc[body & (gc != cv2.GC_BGD)] = cv2.GC_PR_FGD
            gc[cv2.erode(body.astype(np.uint8), np.ones((k, k), np.uint8)) > 0] = cv2.GC_FGD
        gc[on_table] = cv2.GC_BGD
    gc[seed > 0] = np.where(gc[seed > 0] == cv2.GC_FGD, cv2.GC_FGD, cv2.GC_PR_FGD)
    gc[sure_fg > 0] = cv2.GC_FGD
    result = seed
    if sure_fg.any() and (gc == cv2.GC_BGD).any():
        try:
            bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
            cv2.setRNGSeed(0)  # GrabCut seeds its colour models at random: same photo, same mask
            cv2.grabCut(small, gc, None, bgd, fgd, iterations, cv2.GC_INIT_WITH_MASK)
            refined = np.isin(gc, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8)
            # the depth seed bleeds onto the table at the artifact's foot (and overrides the table
            # marks above): what has the table's colour is table in the end
            refined[on_table] = 0
            # keep the part connected to the depth seed (no stray background islands)
            count, labels = cv2.connectedComponents(refined)
            keep = np.unique(labels[(sure_fg > 0) & (refined > 0)])
            refined = np.isin(labels, keep[keep > 0]).astype(np.uint8)
            # fill holes (highlights, glaze stripes)
            found = cv2.findContours(refined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            filled = np.zeros_like(refined)
            cv2.drawContours(filled, found[0] if len(found) == 2 else found[1], -1, 1, -1)
            filled = drop_thin_parts(filled, sure_fg, protect=seed)
            if 0.3 < filled.sum() / max(1, seed.sum()) < 4.0:  # a sane result, else keep the seed
                result = filled
        except cv2.error:
            pass
    result = cv2.morphologyEx(result, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    full = cv2.resize(result * 255, (w, h), interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(full, (0, 0), max(1.0, w / 2000)) > 127


SNAP_WORK_WIDTH = 700   # second GrabCut pass: the artifact's own crop at this width (~2.5 s on the Pi 5)
SNAP_BAND_SHARE = 0.08  # ... the edge of the first mask may move by this share of that width
SNAP_HAIRLINE = 5       # ... and lines thinner than this many pixels there are taken off


def snap_edges(image, mask, work_width=SNAP_WORK_WIDTH, iterations=3, band_share=SNAP_BAND_SHARE, seed=None):
    """mask with its edge moved to the colour edge of the photo, by a second GrabCut on a crop around
    the artifact (about three times the detail of refine_mask, which works on the whole photo). The
    depth seed of refine_mask is sure foreground there, and at a thin neck the stereo leaks beside it
    into the backdrop: on a jar it added backdrop on one side of the neck and missed the lip on the
    other, and Tripo built a crooked neck. Here only the inside of the mask (shrunk by the band) is
    sure; table colour and everything beyond the band are background. Returns mask itself when the
    result is not sane (area off by more than a quarter) or GrabCut fails. seed: the depth seed (any
    size): only a thin part it saw survives the cleanup (without it, anything inside mask does)."""
    if mask is None or not mask.any():
        return mask
    h, w = image.shape[:2]
    step = 4 if min(h, w) >= 400 else 1
    ys, xs = np.nonzero(mask[:: step, :: step])
    if xs.size < 20:
        return mask
    x0, x1, y0, y1 = xs.min() * step, xs.max() * step + step, ys.min() * step, ys.max() * step + step
    mx, my = int((x1 - x0) * 0.12), int((y1 - y0) * 0.12)
    x0, y0, x1, y1 = max(0, x0 - mx), max(0, y0 - my), min(w, x1 + mx), min(h, y1 + my)
    crop_img = image[y0:y1, x0:x1]
    scale = min(1.0, work_width / crop_img.shape[1])
    size = (max(1, round(crop_img.shape[1] * scale)), max(1, round(crop_img.shape[0] * scale)))
    small = cv2.resize(crop_img, size, interpolation=cv2.INTER_AREA)
    inside = cv2.resize(mask[y0:y1, x0:x1].astype(np.uint8), size, interpolation=cv2.INTER_NEAREST)
    band = max(3, int(band_share * size[0]))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * band + 1, 2 * band + 1))
    sure = cv2.erode(inside, kernel)
    if not sure.any():
        return mask
    gc = np.where(cv2.dilate(inside, kernel) > 0, np.where(inside > 0, cv2.GC_PR_FGD, cv2.GC_PR_BGD),
                  cv2.GC_BGD).astype(np.uint8)
    gc[sure > 0] = cv2.GC_FGD
    # In front of the turntable the edge stays as refine_mask found it: a glaze there mirrors the table,
    # most at the outline, and its colour edge is no outline (the jar's foot came out narrow). Only
    # where the backdrop is behind it (above the table's far edge) may the edge move.
    table_rows = np.nonzero(table_like(small, inside).sum(1) > 0.05 * size[0])[0]
    if table_rows.size:
        below = np.zeros_like(inside, dtype=bool)
        below[table_rows[0]:] = True
        gc[below & (inside > 0)] = cv2.GC_FGD
        gc[below & (inside == 0)] = cv2.GC_BGD
    try:
        bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
        cv2.setRNGSeed(0)  # GrabCut seeds its colour models at random: same photo, same mask
        cv2.grabCut(small, gc, None, bgd, fgd, iterations, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return mask
    out = np.isin(gc, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8)
    count, labels = cv2.connectedComponents(out)
    keep = np.unique(labels[(sure > 0) & (out > 0)])
    out = np.isin(labels, keep[keep > 0]).astype(np.uint8)
    found = cv2.findContours(out, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(out)
    cv2.drawContours(filled, found[0] if len(found) == 2 else found[1], -1, 1, -1)  # highlights, stripes
    protect = inside
    if seed is not None and np.any(seed):
        # A white box behind a jar's shoulder came back as a flag on every view (it was in the first mask)
        # and Tripo built white fins: only what the depth camera saw at the artifact is a real thin part.
        full_seed = cv2.resize(seed.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)
        protect = cv2.resize(full_seed[y0:y1, x0:x1], size, interpolation=cv2.INTER_NEAREST)
    filled = drop_thin_parts(filled, sure, protect=protect).astype(np.uint8)  # backdrop strips beside it
    # A hairline left along a shelf edge (given back above when the first mask had the strip there):
    # Tripo made a thin fin of it. Nothing of an artifact is this thin (~1 mm), so it goes; the outline
    # right at the body is kept.
    hair = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (SNAP_HAIRLINE, SNAP_HAIRLINE))
    body = cv2.morphologyEx(filled, cv2.MORPH_OPEN, hair)
    filled = filled & cv2.dilate(body, np.ones((3, 3), np.uint8))
    if not 0.75 < filled.sum() / max(1, inside.sum()) < 1.25:
        return mask
    full = cv2.resize(filled * 255, (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR)
    full = cv2.GaussianBlur(full, (0, 0), max(1.0, (x1 - x0) / 1500)) > 127
    result = np.zeros_like(mask, dtype=bool)
    result[y0:y1, x0:x1] = full
    return result


BACKDROP_WORK_WIDTH = 1000  # the views of one turn compared at this width
BACKDROP_SAME = 8.0         # Lab distance (after a slight blur): the same backdrop in two photos of a turn
BACKDROP_MIN_SHARE = 0.002  # of the mask: smaller pieces along the outline are noise
BACKDROP_MAX_SHARE = 0.10   # more would be no leak but wrong masks in other views: then nothing is taken
BACKDROP_FOOT_FROM = 0.75   # the lowest quarter of the artifact (its foot) is never taken


def table_far_edge(small, mask):
    """The row of the turntable's far edge in every column of ``small`` (float array), or None. Taken
    from the table colour (table_like) left and right of the artifact, which hides the edge's middle:
    a parabola through it (the edge of a round top is an ellipse in the photo)."""
    near = table_like(small, mask)
    if not near.any():
        return None
    near = cv2.morphologyEx(near.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(near)
    if count < 2:
        return None
    top = labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    h, w = top.shape
    first = np.argmax(top, axis=0)
    hidden = cv2.dilate(mask.astype(np.uint8), np.ones((1, 2 * (w // 50) + 1), np.uint8)).any(axis=0)
    use = top.any(axis=0) & ~hidden & (first > 0)  # an edge at row 0 is the photo's edge, not the table's
    if use.sum() < 0.1 * w:
        return None
    x, y = np.nonzero(use)[0].astype(np.float64), first[use].astype(np.float64)
    for _ in range(3):
        coef = np.polyfit(x, y, 2)
        off = np.abs(np.polyval(coef, x) - y)
        keep = off <= max(2.0, 3 * np.median(off))
        x, y = x[keep], y[keep]
    if len(x) < 0.1 * w or np.median(np.abs(np.polyval(coef, x) - y)) > 3:
        return None
    return np.polyval(coef, np.arange(w))


def backdrop_leaks(images, masks, seeds=None, views=None, work_width=BACKDROP_WORK_WIDTH):
    """For views of one turn (fixed camera and exposure, the room standing still, only the turntable
    turning): the part of every view's mask that is the room behind the turntable (bool, photo size;
    None when nothing is). GrabCut sometimes takes a light strip of the room at the artifact's side
    for a light part of the artifact (a maroon jar with light rings: a "handle" from a shelf edge, and
    Tripo modelled it). Where other views see that pixel outside their mask, with the same colour,
    it is backdrop in this view too; a handle that only this view sees sideways has its own colour
    there and stays. Safe guards: only above the turntable's far edge (in front of the table a round
    artifact looks the same in every view, and a view whose mask lost the artifact's foot would take
    it from the others too); only what all views that leave it out see alike, and at least three of
    them for some of it (two wrong masks are not enough); never the depth seed; nothing if the result
    would be large. seeds: the depth seed of every view (any size) or None; views: indexes to look
    at (default all)."""
    n = len(images)
    present = [i for i in range(n) if images[i] is not None and masks[i] is not None]
    result = [None] * n
    if len(present) < 3:
        return result
    h, w = images[present[0]].shape[:2]
    sh = int(round(h * work_width / w))
    labs, smalls, small_masks, outs = {}, {}, {}, {}
    for i in present:
        if images[i].shape[:2] != (h, w) or masks[i].shape[:2] != (h, w):
            return result  # not one turn of one camera
        small = cv2.resize(images[i], (work_width, sh), interpolation=cv2.INTER_AREA)
        smalls[i] = small
        labs[i] = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32), (0, 0), 1.5)
        small_masks[i] = cv2.resize(masks[i].astype(np.uint8), (work_width, sh), interpolation=cv2.INTER_NEAREST) > 0
        outs[i] = cv2.dilate(small_masks[i].astype(np.uint8), np.ones((5, 5), np.uint8)) == 0
    for i in present if views is None else [v for v in views if v in labs]:
        mask = small_masks[i]
        area = int(mask.sum())
        if not area:
            continue
        # Not at the foot: a glaze mirrors the turntable there the same way in every view, and a view
        # whose mask lost the foot would take it from the others. Above the table's far edge (when it
        # is seen) or above the lowest quarter of the artifact, whichever reaches lower: the camera
        # may look so flat that the shoulder is level with the far edge.
        mask_rows = np.nonzero(mask.any(axis=1))[0]
        limit = np.full(work_width, mask_rows[0] + BACKDROP_FOOT_FROM * (mask_rows[-1] - mask_rows[0]))
        edge = table_far_edge(smalls[i], mask)
        if edge is not None:
            limit = np.maximum(limit, edge - 2)
        rows = np.arange(sh)[:, None]
        candidate = mask & (rows < limit[None, :])
        if seeds is not None and seeds[i] is not None:
            seed = cv2.resize(seeds[i].astype(np.uint8), (work_width, sh), interpolation=cv2.INTER_NEAREST) > 0
            candidate &= ~seed
        if not candidate.any():
            continue
        n_out = np.zeros((sh, work_width), np.int32)
        n_same = np.zeros_like(n_out)
        for j in present:
            if j == i:
                continue
            same = np.linalg.norm(labs[i] - labs[j], axis=2) < BACKDROP_SAME
            n_out += outs[j]
            n_same += outs[j] & same
        alike = candidate & (n_out >= 2) & (n_same == n_out)
        alike = cv2.morphologyEx(alike.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        sure = (alike > 0) & (n_out >= 3)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(alike, connectivity=8)
        ids = np.unique(labels[sure])
        ids = [k for k in ids[ids > 0] if stats[k, cv2.CC_STAT_AREA] >= BACKDROP_MIN_SHARE * area]
        if not ids:
            continue
        leak = np.isin(labels, ids)
        if leak.sum() > BACKDROP_MAX_SHARE * area:
            continue
        full = cv2.resize(leak.astype(np.uint8) * 255, (w, h), interpolation=cv2.INTER_LINEAR) > 127
        result[i] = full & masks[i]
    return result


def without_leak(mask, leak, seed=None):
    """``mask`` without ``leak`` (backdrop_leaks): what is left connected to the depth seed (else the
    biggest part), thin rests at the cut taken off too."""
    if leak is None or not leak.any():
        return mask
    left = (mask & ~leak).astype(np.uint8)
    h, w = left.shape
    ys, xs = np.nonzero(leak)
    k = max(3, int(round(0.01 * w)) | 1)  # a sliver of a few pixels along the cut
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    zone = cv2.dilate(leak.astype(np.uint8), kernel, iterations=3) > 0
    opened = cv2.morphologyEx(left, cv2.MORPH_OPEN, kernel) > 0
    left[zone & ~opened] = 0
    count, labels, stats, _ = cv2.connectedComponentsWithStats(left)
    if count < 2:
        return mask
    ids = None
    if seed is not None:
        seed = cv2.resize(seed.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
        ids = np.unique(labels[seed & (left > 0)])
        ids = ids[ids > 0]
    if ids is None or not len(ids):
        ids = [1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))]
    return np.isin(labels, ids)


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
    step = 4
    ys, xs = np.nonzero(union[:: step, :: step])
    if not xs.size:
        # a tiny mask that misses the sampling grid: look at every pixel
        step = 1
        ys, xs = np.nonzero(union)
    x0, x1, y0, y1 = xs.min() * step, xs.max() * step + step, ys.min() * step, ys.max() * step + step
    side = int(max(x1 - x0, y1 - y0) * (1 + 2 * margin))
    side = min(side, h, w)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    bx0 = int(np.clip(cx - side // 2, 0, w - side))
    by0 = int(np.clip(cy - side // 2, 0, h - side))
    return bx0, by0, bx0 + side, by0 + side


def crop(image, box):
    """image[box]; a box that reaches past the photo (centred_box) is filled with zeros there."""
    x0, y0, x1, y1 = box
    h, w = image.shape[:2]
    if x0 >= 0 and y0 >= 0 and x1 <= w and y1 <= h:
        return image[y0:y1, x0:x1]
    out = np.zeros((y1 - y0, x1 - x0) + image.shape[2:], image.dtype)
    sx0, sy0, sx1, sy1 = max(x0, 0), max(y0, 0), min(x1, w), min(y1, h)
    if sx1 > sx0 and sy1 > sy0:
        out[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = image[sy0:sy1, sx0:sx1]
    return out


def centred_box(mask, box):
    """box (same size) moved so the artifact is in its middle. The artifact seldom stands exactly on
    the turntable's axis, so in one shared box it shifts left and right from view to view (by ~6 %
    of the picture between the left and the right view of a jar). Tripo takes every view as the
    artifact seen from the middle, and such shifts made the model a little crooked. The 1st-99th
    percentile of the mask ignores a stray speck. The box may reach past the photo (crop() pads)."""
    if mask is None or not mask.any():
        return box
    step = 4 if min(mask.shape) >= 400 else 1
    ys, xs = np.nonzero(mask[:: step, :: step])
    if xs.size < 20:
        return box
    cx = (np.percentile(xs, 1) + np.percentile(xs, 99)) / 2 * step
    cy = (np.percentile(ys, 1) + np.percentile(ys, 99)) / 2 * step
    side_x, side_y = box[2] - box[0], box[3] - box[1]
    x0, y0 = int(round(cx - side_x / 2)), int(round(cy - side_y / 2))
    return x0, y0, x0 + side_x, y0 + side_y


TINT_OWN_SHARE = 0.15  # an artifact with more of its upper part in the table's hue keeps its colour
TINT_MIN_CHROMA = 8    # ... (Lab a/b units toward the table colour)


def remove_table_tint(image, mask):
    """image with the turntable's colour taken out of the artifact where it stands in front of the
    table. A glaze mirrors the table below it: the lower half of a maroon jar came out teal on a
    green-cyan table, and so did its 3D model. Only the part of each pixel's colour (Lab a/b) that
    points toward the table colour is removed, with a soft start at the table's far edge; other colours
    stay. Nothing changes when the table is grey, not found, or when the artifact's upper part already
    has the table's hue (a green bronze on a green table keeps its green)."""
    if mask is None or not mask.any():
        return image
    h, w = image.shape[:2]
    width = min(600, w)
    small = cv2.resize(image, (width, max(1, round(h * width / w))), interpolation=cv2.INTER_AREA)
    colour = table_colour(small)
    if colour is None:
        return image
    rows = np.nonzero(table_like(small).sum(1) > 0.05 * width)[0]
    if not rows.size:
        return image
    edge = int(rows[0] * h / small.shape[0])
    step = 4 if min(h, w) >= 400 else 1
    ys, xs = np.nonzero(mask[:: step, :: step])
    if xs.size < 20:
        return image
    x0, x1 = xs.min() * step, min(w, xs.max() * step + step)
    y0, y1 = ys.min() * step, min(h, ys.max() * step + step)
    if edge >= y1:
        return image
    direction = np.array([colour[1] - 128, colour[2] - 128], np.float32)
    direction /= np.linalg.norm(direction)
    region = image[y0:y1, x0:x1]
    inside = mask[y0:y1, x0:x1]
    lab = cv2.cvtColor(region, cv2.COLOR_BGR2LAB).astype(np.float32)
    toward = (lab[:, :, 1] - 128) * direction[0] + (lab[:, :, 2] - 128) * direction[1]
    split = edge - y0 if edge - y0 > 0.15 * (y1 - y0) else int(0.4 * (y1 - y0))
    upper = inside.copy()
    upper[split:] = False
    if upper.sum() < 100 or (toward[upper] > TINT_MIN_CHROMA).mean() > TINT_OWN_SHARE:
        return image
    ramp = max(1, int(0.05 * (y1 - y0)))
    weight = np.clip((np.arange(y1 - y0, dtype=np.float32) - (edge - y0 - ramp)) / (2 * ramp), 0, 1)[:, None]
    remove = np.maximum(toward, 0) * weight * inside
    lab[:, :, 1] -= remove * direction[0]
    lab[:, :, 2] -= remove * direction[1]
    fixed = cv2.cvtColor(np.clip(lab + 0.5, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
    out = image.copy()
    target = out[y0:y1, x0:x1]
    changed = remove > 0
    target[changed] = fixed[changed]
    return out


WB_MAX_GAIN = 2.0  # a backdrop that needs more than this per colour channel is no grey backdrop


def white_balance_gains(image, mask, max_gain=WB_MAX_GAIN):
    """(B, G, R) gains that make the backdrop above the artifact grey, or None (no usable backdrop).
    The OAK-D's automatic white balance, locked for the turn, left a venue's cool LED light and the
    green table strongly blue: a white wall at B 230 / R 119, a maroon jar at B 117 / R 60, and
    Tripo made the jar blue. Its manual setting goes to 6500 K at most, still blue. The backdrop
    above the artifact is used, not the floor: the floor around the table is green from the table.
    The brighter half of the backdrop is taken (no dark cables or gaps, nothing clipped)."""
    if mask is None or not mask.any():
        return None
    top = int(np.argmax(mask.any(1)))
    h, w = image.shape[:2]
    if top < h * 0.05:
        return None
    region = image[:top]
    width = min(400, w)
    small = cv2.resize(region, (width, max(1, round(top * width / w))), interpolation=cv2.INTER_AREA)
    pixels = small.reshape(-1, 3).astype(np.float32)
    brightest = pixels.max(1)
    ok = (brightest < 250) & (brightest > 60)
    if ok.sum() < 0.1 * len(pixels):
        return None
    light = pixels.mean(1)
    ok &= light >= np.percentile(light[ok], 50)
    grey = pixels[ok].mean(0)
    gains = grey[1] / np.maximum(grey, 1.0)
    if gains.max() > max_gain or gains.min() < 1.0 / max_gain:
        return None
    return gains


HIGHLIGHT_FROM = 235  # a channel above this is near clipping: the white balance fades into plain white


def apply_gains(image, gains):
    """image with its B, G and R multiplied by gains (clipped at 255); image itself when gains is None.
    A clipped highlight (255, 255, 255) is white whatever the light's colour was; the gains would make
    it coloured (blue x0.67: yellow, and Tripo painted a glaze's shine as yellow specks). From
    HIGHLIGHT_FROM to 255 in the brightest channel the pixel goes over into grey of that brightness."""
    if gains is None:
        return image
    table = np.stack([np.clip(np.arange(256) * g + 0.5, 0, 255) for g in gains], 1).astype(np.uint8)
    out = cv2.LUT(image, table.reshape(1, 256, 3))
    peak = image.max(axis=2)
    ys, xs = np.nonzero(peak > HIGHLIGHT_FROM)
    if ys.size:
        top = peak[ys, xs].astype(np.float32)
        share = ((top - HIGHLIGHT_FROM) / (255 - HIGHLIGHT_FROM))[:, None]
        out[ys, xs] = np.clip(out[ys, xs] * (1 - share) + top[:, None] * share + 0.5, 0, 255).astype(np.uint8)
    return out


def cutout_webp(image, mask, box, max_side=1024, quality=92):
    """WebP (lossy, with alpha) of the artifact like cutout_png: ~15-20 times smaller than the PNG
    (about 80 KB instead of 1.4 MB at 1024 px), so four views reach Tripo even over a venue Wi-Fi
    that uploads only ~10 KB/s."""
    return cutout_png(image, mask, box, max_side=max_side, fmt=".webp", params=[cv2.IMWRITE_WEBP_QUALITY, quality])


def cutout_png(image, mask, box, max_side=2048, fmt=".png", params=None):
    """PNG (RGBA) of the artifact in the crop box, transparent around it, at most max_side pixels."""
    rgb = crop(image, box)
    alpha = crop(mask.astype(np.uint8) * 255, box)
    alpha = cv2.GaussianBlur(alpha, (0, 0), max(0.8, rgb.shape[1] / 1500))  # soft edge, no halo steps
    rgba = np.dstack([rgb, alpha])
    if rgba.shape[0] > max_side:
        rgba = cv2.resize(rgba, (max_side, max_side), interpolation=cv2.INTER_AREA)
    ok, buffer = cv2.imencode(fmt, rgba, params if params is not None else [cv2.IMWRITE_PNG_COMPRESSION, 6])
    if not ok:
        raise RuntimeError(f"could not encode the {fmt[1:].upper()}")
    return buffer.tobytes()


def jpeg(image, quality=93):
    ok, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("could not encode the JPEG")
    return buffer.tobytes()


# Placement that gives right sizes (measured 2026-12-08 on a 99 mm vessel): at 35 degrees down and
# 23 cm the turntable top was found in 6 of 6 views and the heights agreed (108-110 mm); at 15 degrees
# and 21 cm it was found in 1-2 views and the heights ran from 40 to 164 mm.
GOOD_TILT_DEG = 25
GOOD_FRONT_MM = 220


def guide(det, up, fraction_ok=(0.3, 0.75)):
    """Short hints for placing the camera: list of (text, ok)."""
    hints = []
    if det is None:
        return [("No artifact found: put it in the middle of the table", False)]
    cm = det.distance_mm / 10
    tall, _ = det.fraction()
    if det.front_mm < GOOD_FRONT_MM:
        hints.append((f"{cm:.0f} cm: too close, move the camera back to ~24 cm", False))
    elif tall > fraction_ok[1]:
        hints.append((f"{cm:.0f} cm: does not fit, move the camera back", False))
    elif tall < fraction_ok[0] and det.front_mm > 260:
        hints.append((f"{cm:.0f} cm: far, move the camera closer", False))
    else:
        hints.append((f"{cm:.0f} cm: distance OK", True))
    h, w = det.mask.shape
    x0, y0, x1, y1 = det.box
    off = ((x0 + x1) / 2 - w / 2) / w
    if abs(off) > 0.12:
        hints.append(("move the camera " + ("right" if off > 0 else "left"), False))
    if y0 < 0.04 * h:
        hints.append(("top not visible: raise the camera", False))
    if up is not None:
        tilt = tilt_degrees(up)
        if tilt < GOOD_TILT_DEG:
            hints.append((f"tilt {tilt:.0f}°: tilt down to 30-35°", False))
        elif tilt > 40:
            hints.append((f"tilt {tilt:.0f}°: too steep", False))
        else:
            hints.append((f"tilt {tilt:.0f}°", True))
    return hints
