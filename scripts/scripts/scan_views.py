"""What the turntable scanner makes of the photos of one turn.

With the OAK-D Lite every view is a Shot (13 MP JPEG + depth + "up"): the artifact is cut out with
the depth map (GrabCut follows its colour edges), measured in millimetres, and cropped to one square
that holds it in every view. Without it (USB webcam) the photos are used as they are.

  prepare(shots) -> ScanViews: the photos to store, the inputs for Tripo, DeepCrack and Gemini,
                    and the real size of the artifact.
"""
from dataclasses import dataclass, field

import cv2
import numpy as np

import depth_scan as ds

CRACK_SIZE = (512, 512)  # DeepCrack resolution for a square crop of the artifact (3.5 s on the Pi 5)
TRIPO_MAX_BYTES = 19_000_000  # Tripo accepts up to 20 MB per photo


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
        return None if not self.dimensions else self.dimensions[2] / 1000.0

    def gemini_note(self):
        if not self.dimensions:
            return None
        length, width, height = self.dimensions
        return (f"measured with a depth camera: height {height:.0f} mm, largest horizontal size {length:.0f} mm, "
                f"smallest horizontal size {width:.0f} mm")

    def row_fields(self):
        if not self.dimensions:
            return {}
        length, width, height = self.dimensions
        return {"length_mm": length, "width_mm": width, "height_mm": height}


def from_webcam(photos):
    return ScanViews(photos=list(photos), tripo=[(p, f"view_{i + 1}.jpg", "image/jpeg") for i, p in enumerate(photos)],
                     crack_input=photos[0], gemini_input=photos[0])


def prepare(shots, log=print):
    """ScanViews from OAK-D shots (or plain JPEG bytes from the webcam)."""
    if not shots or isinstance(shots[0], (bytes, bytearray)):
        return from_webcam(shots)
    images = [cv2.imdecode(np.frombuffer(s.jpeg, np.uint8), cv2.IMREAD_COLOR) for s in shots]
    detections, masks, measurements, notes = [], [], [], []
    for i, (shot, image) in enumerate(zip(shots, images)):
        det = ds.find_object(shot.depth, shot.intrinsics, shot.up)
        detections.append(det)
        if det is not None:
            mask = ds.refine_mask(image, det.mask, background=det.background, table=det.table)
            measurements.append(ds.measure(ds.with_mask(det, mask), shot.depth, shot.intrinsics, shot.up))
        else:
            mask = ds.colour_mask(image)
            measurements.append(None)
            notes.append(f"view {i + 1}: no depth (camera closer than 20 cm or the artifact out of view)")
        masks.append(mask)
    found = [m for m in masks if m is not None]
    box = ds.square_box(found, images[0].shape)
    photos = [ds.jpeg(ds.crop(image, box)) for image in images]

    tripo = []
    for i, (image, mask) in enumerate(zip(images, masks)):
        if mask is not None:
            png = ds.cutout_png(image, mask, box)
            if len(png) <= TRIPO_MAX_BYTES:
                tripo.append((png, f"view_{i + 1}.png", "image/png"))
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
    cut = sum(1 for m in masks if m is not None)
    log(f"  Background removed in {cut} of {len(masks)} views; crop {box[2] - box[0]} x {box[3] - box[1]} pixels.")
    if dimensions:
        log(f"  Size: length {dimensions[0]:.0f} mm, width {dimensions[1]:.0f} mm, height {dimensions[2]:.0f} mm.")
    for note in notes:
        log("  " + note)
    return ScanViews(photos=photos, tripo=tripo, crack_input=ds.jpeg(crack_image), crack_real_size=crack_real_size,
                     gemini_input=photos[0], dimensions=dimensions, notes=notes)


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
