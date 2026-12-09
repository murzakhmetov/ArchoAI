"""What the turntable scanner makes of the photos of one turn.

With the OAK-D Lite every view is a Shot (13 MP JPEG + depth + "up"): the artifact is cut out with
the depth map (GrabCut follows its colour edges), measured in millimetres, and cropped to one square
that holds it in every view. Without it (USB webcam) the photos are used as they are.

  prepare(shots) -> ScanViews: the photos to store, the inputs for Tripo, DeepCrack and Gemini,
                    and the real size of the artifact.
  analyze_shot(shot) -> ViewResult: the work of one view (most of the time), so the scanner can run it
                    while the turntable moves to the next view; prepare(shots, analyzed=[...]) then
                    only crops and encodes.
"""
import math
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import cv2
import numpy as np

import depth_scan as ds
import turntable_axis
import white_card
from oak_camera import white_balance_kelvin

CRACK_SIZE = (512, 512)  # DeepCrack resolution for a square crop of the artifact (3.5 s on the Pi 5)
TRIPO_MAX_BYTES = 19_000_000  # Tripo accepts up to 20 MB per photo
# Longest side of the cut-outs sent to Tripo (TRIPO_MAX_SIDE, default 1024): Tripo works at about that
# size anyway, and 2048 px PNGs (~3.5 MB each) broke the upload on a phone hotspot; 1024 px is ~4x less.
try:
    TRIPO_MAX_SIDE = max(256, int(os.getenv("TRIPO_MAX_SIDE") or 1024))
except ValueError:
    TRIPO_MAX_SIDE = 1024
# TRIPO_IMAGE_FORMAT: webp (default) or png. A 1024 px WebP cut-out is ~80 KB, the PNG ~1.4 MB: on a
# busy venue Wi-Fi (measured 9 KB/s upload) the four PNGs took >10 minutes and Tripo gave up.
TRIPO_IMAGE_FORMAT = "png" if (os.getenv("TRIPO_IMAGE_FORMAT") or "").strip().lower() == "png" else "webp"
SIZE_COLUMNS = ("length_mm", "width_mm", "height_mm")
# Longest side of the photo Gemini analyses (GEMINI_MAX_SIDE, default 1280). Gemini scales every image
# down to about that size itself, so a bigger one only costs upload time: the 1711 px crop (~670 KB)
# needed >45 s on a venue Wi-Fi with ~9 KB/s upload and Gemini timed out; 1280 px is ~300 KB. Crack
# detection (DeepCrack) and the stored photos keep the full resolution.
try:
    GEMINI_MAX_SIDE = max(512, int(os.getenv("GEMINI_MAX_SIDE") or 1280))
except ValueError:
    GEMINI_MAX_SIDE = 1280


def size_ok(value):
    """True for a size in mm that the database stores: more than 0 and less than 5000
    (artifacts_dimensions_range_check, supabase/migrations/20261203000001_artifact_dimensions.sql).
    One size outside that range would make it refuse the whole artifact row."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(value) and 0 < value < 5000


@dataclass
class ScanViews:
    photos: list                       # JPEG per view, stored as the angle photos
    tripo: list                        # (bytes, filename, mime) per view
    crack_input: bytes                 # main view for DeepCrack
    crack_real_size: tuple = None      # (width, height) of crack_input in mm, or None
    gemini_input: bytes = b""
    dimensions: tuple = None           # (length, width, height) in mm, or None
    notes: list = field(default_factory=list)

    @property
    def height_m(self):
        """The measured height in metres for scaling the 3D model, None when there is none or the
        database would not store it (size_ok): e.g. 0.0 or NaN for a flat sherd."""
        if not self.dimensions or not size_ok(self.dimensions[2]):
            return None
        return self.dimensions[2] / 1000.0

    def gemini_note(self):
        if not self.dimensions:
            return None
        length, width, height = self.dimensions
        return (f"measured with a depth camera: height {height:.0f} mm, largest horizontal size {length:.0f} mm, "
                f"smallest horizontal size {width:.0f} mm")

    def row_fields(self):
        """length_mm / width_mm / height_mm for the artifacts row. A size the database would refuse
        (size_ok) is left out, so that column stays empty and the rest of the row is stored."""
        if not self.dimensions:
            return {}
        return {column: value for column, value in zip(SIZE_COLUMNS, self.dimensions) if size_ok(value)}


def from_webcam(photos):
    return ScanViews(photos=list(photos), tripo=[(p, f"view_{i + 1}.jpg", "image/jpeg") for i, p in enumerate(photos)],
                     crack_input=photos[0], gemini_input=photos[0])


TILTED_DEG = 10  # a camera looking down more than this must see the turntable top for a size


@dataclass
class ViewResult:
    """One view analysed (analyze_shot): the decoded photo, the depth detection, the artifact mask,
    its measurement and a note for the log (or None)."""
    image: np.ndarray
    detection: object = None
    mask: np.ndarray = None
    measurement: object = None
    note: str = None


def analyze_shot(shot, index=0, sharp=True):
    """Decode, find, cut out and measure one OAK-D view (~2.5 s on the Pi 5, GrabCut most of it).
    sharp: also the second GrabCut pass on the edge (depth_scan.snap_edges, ~2.3 s): needed only for
    the views Tripo gets."""
    image = cv2.imdecode(np.frombuffer(shot.jpeg, np.uint8), cv2.IMREAD_COLOR)
    unsure = getattr(shot, "depth_stale", False) or getattr(shot, "up_assumed", False)
    # A depth frame older than the photo, or a guessed gravity axis, would give a wrong size: none.
    det = None if unsure else ds.find_object(shot.depth, shot.intrinsics, shot.up)
    if det is not None:
        mask = ds.refine_mask(image, det.mask, background=det.background, table=det.table)
        if sharp:
            mask = ds.snap_edges(image, mask, seed=det.mask)  # a sharper edge (a thin neck); see there
        measurement = ds.measure(ds.with_mask(det, mask), shot.depth, shot.intrinsics, shot.up)
        note = None
        if measurement is None:
            tilt = 0.0 if shot.up is None else ds.tilt_degrees(shot.up)
            reason = (f"the camera looks down {tilt:.0f} degrees, sizes need {ds.MAX_MEASURE_TILT_DEG} or less"
                      if abs(tilt) > ds.MAX_MEASURE_TILT_DEG else "too little of the artifact in view")
            note = f"view {index + 1}: no size ({reason})"
        return ViewResult(image, det, mask, measurement, note)
    return ViewResult(image, None, ds.colour_mask(image), None,
                      f"view {index + 1}: depth/IMU not fresh, no size" if unsure else
                      f"view {index + 1}: no depth (camera closer than 20 cm or the artifact out of view)")


def table_tint_on():
    """SCAN_TABLE_TINT=0 keeps the turntable's reflection on the artifact (depth_scan.remove_table_tint)."""
    return (os.getenv("SCAN_TABLE_TINT") or "1").strip().lower() not in ("0", "false", "no", "off")


def white_balance(images, masks, log=None):
    """Gains for every view of one turn (one light, one fixed camera setting): the white sheet
    calibration (white_card.py) when there is one for the camera's white balance setting, else the
    median of the views' backdrop gains (depth_scan.white_balance_gains), or None.
    SCAN_WHITE_BALANCE=0: None."""
    if (os.getenv("SCAN_WHITE_BALANCE") or "1").strip().lower() in ("0", "false", "no", "off"):
        return None
    calibrated = white_card.load(white_balance_kelvin())
    if calibrated is not None:
        if log is not None:
            log(f"  Colour: white sheet calibration (red x{calibrated[2]:.2f}, blue x{calibrated[0]:.2f}).")
        return calibrated
    found = [ds.white_balance_gains(image, mask) for image, mask in zip(images, masks) if mask is not None]
    found = [g for g in found if g is not None]
    if not found:
        return None
    gains = np.median(np.array(found), axis=0)
    if np.all(np.abs(gains - 1.0) < 0.04):
        return None  # already grey: leave the photos as the camera took them
    if log is not None:
        log(f"  Colour: white balance from the backdrop (red x{gains[2]:.2f}, blue x{gains[0]:.2f}); "
            f"a white sheet calibration (white_card.py) is more exact.")
    return gains


def without_backdrop(shots, images, detections, masks, measurements, tripo_indexes=None, log=None):
    """Masks (and sizes) with the room behind the turntable taken out where GrabCut caught it
    (depth_scan.backdrop_leaks: the other views of the turn show that pixel as unchanged backdrop).
    Only the views Tripo gets are corrected; all views serve as reference. SCAN_BACKDROP_CHECK=0: off."""
    if (os.getenv("SCAN_BACKDROP_CHECK") or "1").strip().lower() in ("0", "false", "no", "off"):
        return masks, measurements
    seeds = [None if det is None else det.mask for det in detections]
    views = [i for i in range(len(masks)) if detections[i] is not None
             and (tripo_indexes is None or i in tripo_indexes)]
    try:
        leaks = ds.backdrop_leaks(images, masks, seeds, views=views)
    except (cv2.error, ValueError) as error:  # a check, never a reason to lose the scan
        if log is not None:
            log(f"  Backdrop check skipped: {error}")
        return masks, measurements
    masks, measurements = list(masks), list(measurements)
    for i, leak in enumerate(leaks):
        if leak is None:
            continue
        before = int(masks[i].sum())
        masks[i] = ds.without_leak(masks[i], leak, seeds[i])
        shot = shots[i]
        measurements[i] = ds.measure(ds.with_mask(detections[i], masks[i]), shot.depth, shot.intrinsics, shot.up)
        if log is not None:
            log(f"  View {i + 1}: {100 * (before - int(masks[i].sum())) / max(1, before):.1f}% of the cut-out was "
                f"the room behind the turntable (the other views show it there), taken out.")
    return masks, measurements


def axis_dimensions(shots, images, masks, dimensions, log=None):
    """dimensions from the outlines around the turntable's axis (turntable_axis.sizes: no depth of the
    artifact itself, which misses a glossy top) instead of the depth measurement, when the turntable's
    rim is found and the result is not far off the depth's. SCAN_AXIS_SIZE=0: depth only."""
    if (os.getenv("SCAN_AXIS_SIZE") or "1").strip().lower() in ("0", "false", "no", "off"):
        return dimensions
    try:
        found = turntable_axis.sizes(shots, images, masks)
    except (cv2.error, ValueError, np.linalg.LinAlgError) as error:
        if log is not None:
            log(f"  Size from the turntable axis skipped: {error}")
        return dimensions
    if found is None:
        return dimensions
    views = [(h, w) for h, w in zip(*found)]
    axis = ds.combine([None if h is None or w is None else (h, w) for h, w in views])
    if axis is None:
        return dimensions
    if dimensions and not 0.7 < axis[2] / max(dimensions[2], 1e-6) < 1.5:
        if log is not None:
            log(f"  Size from the turntable axis ({axis[2]:.0f} mm tall) too far from the depth's "
                f"({dimensions[2]:.0f} mm): the depth's is kept.")
        return dimensions
    if log is not None and dimensions:
        log(f"  Size from the outlines around the turntable axis: height {axis[2]:.0f} mm "
            f"(depth alone: {dimensions[2]:.0f} mm).")
    return axis


def gemini_jpeg(image, box):
    """The square crop for Gemini, at most GEMINI_MAX_SIDE pixels (see there)."""
    square = ds.crop(image, box)
    if square.shape[0] > GEMINI_MAX_SIDE:
        square = cv2.resize(square, (GEMINI_MAX_SIDE, GEMINI_MAX_SIDE), interpolation=cv2.INTER_AREA)
    return ds.jpeg(square, quality=90)


def prepare(shots, log=print, analyzed=None, tripo_indexes=None):
    """ScanViews from OAK-D shots (or plain JPEG bytes from the webcam). analyzed: the ViewResult of
    every shot when analyze_shot already ran (during the capture); tripo_indexes: only these views
    need a cut-out for Tripo (the others get their plain photo, no encoding time spent)."""
    if not shots or isinstance(shots[0], (bytes, bytearray)):
        return from_webcam(shots)
    if analyzed is None:
        analyzed = [analyze_shot(shot, i, sharp=True)  # every view: the outline sizes use all (see run_scan)
                    for i, shot in enumerate(shots)]
    images = [r.image for r in analyzed]
    detections = [r.detection for r in analyzed]
    masks = [r.mask for r in analyzed]
    measurements = [r.measurement for r in analyzed]
    masks, measurements = without_backdrop(shots, images, detections, masks, measurements, tripo_indexes, log)
    notes = [r.note for r in analyzed if r.note]
    found = [m for m in masks if m is not None]
    gains = white_balance(images, masks, log)
    tint = table_tint_on()
    if gains is not None or tint:
        def colour(pair):
            image, mask = pair
            image = ds.apply_gains(image, gains)
            return ds.remove_table_tint(image, mask) if tint else image
        with ThreadPoolExecutor(max_workers=3) as pool:  # OpenCV leaves the GIL: ~0.3 s a view at once
            images = list(pool.map(colour, zip(images, masks)))
    box = ds.square_box(found, images[0].shape)
    photos = [ds.jpeg(ds.crop(image, box)) for image in images]

    tripo = []
    for i, (image, mask) in enumerate(zip(images, masks)):
        if mask is not None and (tripo_indexes is None or i in tripo_indexes):
            own = ds.centred_box(mask, box)  # the artifact in the middle of every view (see there)
            if TRIPO_IMAGE_FORMAT == "webp":
                cut = ds.cutout_webp(image, mask, own, max_side=TRIPO_MAX_SIDE)
            else:
                cut = ds.cutout_png(image, mask, own, max_side=TRIPO_MAX_SIDE)
            if len(cut) <= TRIPO_MAX_BYTES:
                tripo.append((cut, f"view_{i + 1}.{TRIPO_IMAGE_FORMAT}", f"image/{TRIPO_IMAGE_FORMAT}"))
                continue
        tripo.append((photos[i], f"view_{i + 1}.jpg", "image/jpeg"))

    main_mask = masks[0]
    if main_mask is not None:
        # the outline itself (and the shadow line where the artifact meets the table) is no crack:
        # DeepCrack sees the artifact a little inside its edge
        k = max(3, (box[2] - box[0]) // 50)
        main_mask = cv2.erode(main_mask.astype(np.uint8), np.ones((k, k), np.uint8)) > 0
    crack_image = ds.crop(ds.flatten_background(images[0], main_mask), box)
    crack_real_size = None
    if detections[0] is not None:
        # millimetres per pixel at the artifact's distance; the intrinsics are at the depth size
        fx = shots[0].intrinsics[0][0] * images[0].shape[1] / shots[0].depth.shape[1]
        side_mm = (box[2] - box[0]) * detections[0].distance_mm / fx
        crack_real_size = (round(side_mm, 1), round(side_mm, 1))

    dimensions = ds.combine(measurements)
    dimensions = axis_dimensions(shots, images, masks, dimensions, log)
    on_table = sum(1 for det in detections if det is not None and det.plane is not None)
    tilts = [ds.tilt_degrees(s.up) for s in shots if getattr(s, "up", None) is not None]
    tilt = float(np.median(tilts)) if tilts else None
    if dimensions and tilt is not None and tilt > TILTED_DEG and on_table * 2 < len(shots):
        # A camera that looks down sees the turntable top; when it is not found in most views the height
        # is a guess from the outline: 40 to 164 mm for one 99 mm vessel at 15 degrees and 21 cm. No size
        # is better than a wrong one (it would also scale the 3D model). A level camera (no table in
        # view) measures from the outline by design.
        notes.append(f"no size: the turntable top was seen in only {on_table} of {len(shots)} views"
                     + (f" (camera tilt {tilt:.0f} degrees)" if tilt is not None else "")
                     + "; place the camera ~24 cm away, tilted 30-35 degrees down")
        dimensions = None
    cut = sum(1 for m in masks if m is not None)
    log(f"  Background removed in {cut} of {len(masks)} views; crop {box[2] - box[0]} x {box[3] - box[1]} pixels.")
    if dimensions:
        log(f"  Size: length {dimensions[0]:.0f} mm, width {dimensions[1]:.0f} mm, height {dimensions[2]:.0f} mm.")
        refused = [f"{column[:-3]} {value} mm" for column, value in zip(SIZE_COLUMNS, dimensions) if not size_ok(value)]
        if refused:
            log(f"  Not stored (the database accepts more than 0 and less than 5000 mm): {', '.join(refused)}.")
    for note in notes:
        log("  " + note)
    return ScanViews(photos=photos, tripo=tripo, crack_input=ds.jpeg(crack_image), crack_real_size=crack_real_size,
                     gemini_input=gemini_jpeg(images[0], box), dimensions=dimensions, notes=notes)


class OakGuide:
    """Hints in the live window: distance, centring and tilt (text only, nothing is drawn on the picture)."""

    def __init__(self, camera, every=0.35):
        self.camera = camera
        self.every = every
        self._last = 0.0
        self._hints = []

    def __call__(self, frame):
        import time
        now = time.monotonic()
        if now - self._last >= self.every:
            self._last = now
            depth = self.camera.latest_depth()
            if depth is None:
                self._hints = [("waiting for depth...", False)]
            else:
                up = self.camera.up()
                self._hints = ds.guide(ds.find_object(depth, up=up), up)
        return self._hints
