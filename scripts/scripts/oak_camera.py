"""OAK-D Lite (Luxonis) for the turntable scanner: 12 MP stills (4000 x 3000, from the 13 MP sensor), live preview, depth and gravity.

One pipeline runs on the camera:
  * preview: 1024 x 768 colour frames (NV12 on the wire) for the live window: ``read()`` has the
    interface of an OpenCV VideoCapture, so CameraView uses it like the webcam;
  * stills: full-resolution 4000 x 3000 frames, JPEG-encoded on the camera (fits USB 2);
  * depth: stereo depth aligned to the colour camera (640 x 480, millimetres);
  * accelerometer: which way is up, for the artifact's height and the camera tilt.

``lock_exposure()`` focuses on the centre and then fixes focus, exposure and white balance, so all
photos of one turn look the same; ``unlock()`` returns to automatic. ``shot()`` returns a 12 MP
JPEG exposed after the call with the depth averaged over the next frames and the "up" vector.
The live window (main thread) calls ``read()``; ``shot()`` and ``lock_exposure()`` run in the scan
thread. Depth and IMU packets are collected by whichever call comes first, under a lock.
"""
import collections
import os
import threading
import time
from dataclasses import dataclass

import numpy as np

try:
    import depthai as dai
except ImportError:  # the scanner then uses the USB webcam
    dai = None

PREVIEW_SIZE = (1024, 768)
DEPTH_SIZE = (640, 480)
# One rate for every colour output: the sensor runs at a single rate (a slower full-resolution
# request slowed the preview to 0.4 fps). 8 fps of 12 MP JPEG (~2.5 MB each) fits USB 2.
FPS = 8.0
# focus() reads frames itself (at the frame rate, one every 0.125 s) only when no other thread has read
# for this long: while the live window reads, the sweep must not steal frames, or the window sees failed
# reads and reports a lost camera. Without a window (start-up, scan_accuracy.py) it reads every frame.
FOCUS_OWN_READ_AFTER = 0.4
DEPTH_FRAMES = 5  # depth frames averaged (median) for one shot: less noise, fewer holes


DEFAULT_WB_KELVIN = 6500


def white_balance_kelvin():
    """The fixed white balance of the colour camera in kelvin (SCAN_WB_KELVIN, default 6500), or None
    for the camera's automatic one (SCAN_WB_KELVIN=auto). The automatic one, fooled by the green
    turntable and a cool LED light, made a white sheet of paper read R 29 / B 253 and a maroon jar
    blue; at 5000 K and above the paper had four times more red. What is left is taken out with the
    white sheet calibration (white_card.py)."""
    value = (os.getenv("SCAN_WB_KELVIN") or str(DEFAULT_WB_KELVIN)).strip().lower()
    if value in ("auto", "0", "off", "none"):
        return None
    try:
        return int(min(12000, max(1000, float(value))))
    except ValueError:
        return DEFAULT_WB_KELVIN


@dataclass
class Shot:
    jpeg: bytes
    depth: np.ndarray       # uint16 mm, DEPTH_SIZE, 0 = unknown
    intrinsics: np.ndarray  # 3 x 3 colour camera matrix at DEPTH_SIZE
    up: np.ndarray          # unit vector, camera coordinates (x right, y down, z forward)
    depth_stale: bool = False  # no depth frame arrived after the photo: depth is older than the view
    up_assumed: bool = False   # the IMU is present but gave no reading: "up" is a guess


def oak_available():
    if dai is None:
        return False
    try:
        return len(dai.Device.getAllAvailableDevices()) > 0
    except Exception:
        return False


def median_depth(frames):
    """Per-pixel median of the valid (non-zero) values of several depth frames."""
    stack = np.stack(frames).astype(np.float32)
    stack[stack == 0] = np.nan
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            med = np.nanmedian(stack, axis=0)
    # a pixel seen in fewer than half of the frames is unreliable
    seen = np.isfinite(stack).sum(axis=0) * 2 >= len(frames)
    return np.where(seen & np.isfinite(med), med, 0).astype(np.uint16)


def best_focus(samples, bin_width=0.05):
    """Lens position with the sharpest frames from (lens, sharpness) samples: frames are grouped in
    bins of ``bin_width``, the median of each bin is smoothed with its neighbours, and the peak is
    refined by a parabola through the best bin and its neighbours."""
    if not samples:
        return None
    bins = {}
    for lens, value in samples:
        bins.setdefault(int(round(lens / bin_width)), []).append(value)
    keys = list(range(min(bins), max(bins) + 1))
    medians = np.array([np.median(bins[k]) if k in bins else np.nan for k in keys], float)
    if np.all(np.isnan(medians)):
        return None
    filled = np.where(np.isnan(medians), np.nanmin(medians), medians)
    padded = np.concatenate([[filled[0]], filled, [filled[-1]]])
    smooth = 0.25 * padded[:-2] + 0.5 * padded[1:-1] + 0.25 * padded[2:]
    i = int(np.argmax(smooth))
    offset = 0.0
    if 0 < i < len(smooth) - 1:
        a, b, c = smooth[i - 1], smooth[i], smooth[i + 1]
        denom = a - 2 * b + c
        if denom < 0:
            offset = float(np.clip(0.5 * (a - c) / denom, -0.5, 0.5))
    return float(np.clip((keys[i] + offset) * bin_width, 0.0, 1.0))


def sharpness(image, box=None):
    """Focus measure: variance of the Laplacian inside box (fractions of the picture)."""
    h, w = image.shape[:2]
    x0, y0, x1, y1 = box or (0.0, 0.0, 1.0, 1.0)
    roi = image[int(y0 * h):max(int(y1 * h), int(y0 * h) + 2), int(x0 * w):max(int(x1 * w), int(x0 * w) + 2)]
    gray = roi if roi.ndim == 2 else roi.mean(axis=2).astype(np.uint8)
    import cv2
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


class OakCamera:
    def __init__(self):
        if dai is None:
            raise RuntimeError("depthai is not installed (pip install depthai)")
        try:
            self.device = dai.Device()
        except Exception as exc:
            raise RuntimeError(f"The OAK-D does not open: {exc}") from None
        self.usb_speed = str(self.device.getUsbSpeed()).split(".")[-1]
        self.pipeline = dai.Pipeline(self.device)
        p = self.pipeline
        rgb = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
        self._q_preview = rgb.requestOutput(PREVIEW_SIZE, type=dai.ImgFrame.Type.NV12,
                                            fps=FPS).createOutputQueue(maxSize=2, blocking=False)
        full = rgb.requestFullResolutionOutput(type=dai.ImgFrame.Type.NV12, fps=FPS)
        encoder = p.create(dai.node.VideoEncoder)
        encoder.setDefaultProfilePreset(FPS, dai.VideoEncoderProperties.Profile.MJPEG)
        encoder.setQuality(95)
        full.link(encoder.input)
        self._q_still = encoder.out.createOutputQueue(maxSize=2, blocking=False)

        left = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
        right = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
        stereo = p.create(dai.node.StereoDepth)
        # ROBOTICS: densest depth on smooth clay in tests (73 % of the cup vs 49 % HIGH_DETAIL; the
        # DEFAULT and DENSITY presets gave none at 25 cm with extended disparity)
        stereo.setDefaultProfilePreset(dai.node.StereoDepth.PresetMode.ROBOTICS)
        stereo.setLeftRightCheck(True)
        stereo.setExtendedDisparity(True)  # depth from ~18 cm (without it from ~36 cm)
        stereo.setDepthAlign(dai.CameraBoardSocket.CAM_A)
        stereo.setOutputSize(*DEPTH_SIZE)
        left.requestOutput((640, 400), fps=FPS).link(stereo.left)
        right.requestOutput((640, 400), fps=FPS).link(stereo.right)
        self._q_depth = stereo.depth.createOutputQueue(maxSize=4, blocking=False)
        self._control = rgb.inputControl.createInputQueue()

        self._q_imu = None
        calibration = self.device.readCalibration()
        try:
            imu = p.create(dai.node.IMU)
            imu.enableIMUSensor(dai.IMUSensor.ACCELEROMETER_RAW, 100)
            imu.setBatchReportThreshold(5)
            imu.setMaxBatchReports(20)
            self._q_imu = imu.out.createOutputQueue(maxSize=20, blocking=False)
            self._imu_to_camera = np.array(calibration.getImuToCameraExtrinsics(dai.CameraBoardSocket.CAM_A, True))
        except Exception:
            self._q_imu = None
        self.intrinsics = np.array(calibration.getCameraIntrinsics(dai.CameraBoardSocket.CAM_A, *DEPTH_SIZE))

        self._lock = threading.Lock()
        self._depths = collections.deque(maxlen=DEPTH_FRAMES * 2)  # (time, frame)
        self._accel = collections.deque(maxlen=100)
        self._lens = None
        self._lens_time = 0.0
        self._focus_thread = None  # the thread that last read frames for focus()
        self._others_read_at = 0.0  # when another thread (the live window) last called read()
        self._sweep = None  # [(lens, sharpness)] while focus() sweeps the lens
        self._focus_lock = threading.Lock()
        self.focused_lens = None
        self._sweep_box = None
        p.start()
        self.wb_kelvin = white_balance_kelvin()
        if self.wb_kelvin is not None:  # the live window shows the colours the scan will have
            control = dai.CameraControl()
            control.setManualWhiteBalance(self.wb_kelvin)
            self._control.send(control)
        threading.Thread(target=self._focus_quietly, daemon=True).start()  # a sharp preview from the start

    # --- VideoCapture-like interface for the live window -------------------------------------------

    def isOpened(self):
        return self.pipeline.isRunning()

    def read(self):
        if threading.get_ident() != getattr(self, "_focus_thread", None):
            self._others_read_at = time.monotonic()  # failed reads count too: the window wants frames
        self._pump()
        frame = self._q_preview.tryGet()
        if frame is None:
            time.sleep(0.02)
            frame = self._q_preview.tryGet()
            if frame is None:
                return False, None
        # Raw lens position (0..1). getLensPosition() reads 0 on this camera, and in continuous
        # autofocus the lens stays at infinity: focusing is triggered explicitly (see focus()).
        if hasattr(frame, "getLensPositionRaw"):
            self._lens = round(float(frame.getLensPositionRaw()), 4)
            self._lens_time = time.monotonic()
        image = frame.getCvFrame()
        sweep = self._sweep
        if sweep is not None and self._lens is not None:
            sweep.append((self._lens, sharpness(image, self._sweep_box)))
        return True, image

    def release(self):
        try:
            self.pipeline.stop()
        except Exception:
            pass
        try:
            self.device.close()
        except Exception:
            pass

    # --- depth and gravity ---------------------------------------------------------------------------

    def _pump(self):
        """Moves waiting depth and accelerometer packets into the buffers."""
        with self._lock:
            while True:
                packet = self._q_depth.tryGet()
                if packet is None:
                    break
                self._depths.append((time.monotonic(), packet.getFrame()))
            if self._q_imu is not None:
                while True:
                    packet = self._q_imu.tryGet()
                    if packet is None:
                        break
                    for item in packet.packets:
                        a = item.acceleroMeter
                        self._accel.append((a.x, a.y, a.z))

    def latest_depth(self):
        self._pump()
        with self._lock:
            return None if not self._depths else self._depths[-1][1].copy()

    def up(self):
        """Unit "up" vector in camera coordinates (from the accelerometer), or None without an IMU."""
        self._pump()
        with self._lock:
            if not self._accel:
                return None
            mean = np.mean(np.array(self._accel), axis=0)
        from depth_scan import up_from_accelerometer
        return up_from_accelerometer(mean, self._imu_to_camera)

    def averaged_depth(self, after, frames=DEPTH_FRAMES, timeout=3.0):
        """(depth, stale): the median of the first ``frames`` depth frames received after ``after``
        (time.monotonic()). stale is True when none arrived in time and older frames (or zeros) are
        returned instead: they may show the table before the last turn."""
        deadline = time.monotonic() + timeout
        while True:
            self._pump()
            with self._lock:
                fresh = [f for t, f in self._depths if t > after]
            if len(fresh) >= frames or time.monotonic() > deadline:
                break
            time.sleep(0.03)
        stale = not fresh
        if stale:
            with self._lock:
                fresh = [f for _, f in list(self._depths)[-frames:]]
        return (median_depth(fresh) if fresh else np.zeros(DEPTH_SIZE[::-1], np.uint16)), stale

    # --- focus and exposure --------------------------------------------------------------------------

    def focus(self, box=None):
        """Contrast autofocus on the artifact: sweeps the lens and keeps the position where ``box``
        (x0, y0, x1, y1 as fractions of the picture; default the middle) is sharpest. The camera's own
        autofocus often picked the bright room behind the artifact. Returns the raw lens position.
        Frames are read here when nobody else reads them (the live window normally does)."""
        with self._focus_lock:
            self._sweep_box = box or self.artifact_box() or (0.3, 0.25, 0.7, 0.75)
            near = self.focused_lens
            if near is not None:  # already focused once (start-up): check only around it
                positions = [min(1.0, max(0.0, round(near + d / 100, 2))) for d in range(-15, 16, 5)]
                best = self._sweep_lens(positions, 0.15, tail=0.8)
                if best is not None and min(abs(best - p) for p in (positions[0], positions[-1])) < 0.01:
                    best = self._sweep_lens([i / 20 for i in range(21)], 0.15)  # at the edge: full sweep
            else:
                best = self._sweep_lens([i / 20 for i in range(21)], 0.15)
            if best is not None:
                control = dai.CameraControl()
                control.setManualFocusRaw(float(best))
                self._control.send(control)
                self._wait_for_lens(best)
            self.focused_lens = best
            return best

    def _read_if_idle(self):
        """Reads a frame for focus() unless another thread (the live window) read in the last
        FOCUS_OWN_READ_AFTER seconds: its frames feed the sweep then. Alone, it keeps the frame rate."""
        self._focus_thread = threading.get_ident()
        now = time.monotonic()
        if now - getattr(self, "_others_read_at", 0.0) < FOCUS_OWN_READ_AFTER:
            return
        if now - self._lens_time > 0.06:
            self.read()

    def _wait_for_lens(self, target, timeout=2.5):
        """Waits until frames show the lens at ``target`` (it lags the command by ~1 s), then a bit."""
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self._read_if_idle()
            if self._lens is not None and abs(self._lens - target) < 0.015:
                break
            time.sleep(0.02)
        time.sleep(0.3)

    def artifact_box(self, margin=0.02):
        """Where the artifact is (fractions of the picture), from the depth map, or None."""
        depth = self.latest_depth()
        if depth is None:
            return None
        from depth_scan import find_object
        det = find_object(depth, up=self.up())
        if det is None:
            return None
        h, w = depth.shape
        x0, y0, x1, y1 = det.box
        return (max(0.0, x0 / w - margin), max(0.0, y0 / h - margin), min(1.0, x1 / w + margin), min(1.0, y1 / h + margin))

    def _sweep_lens(self, positions, step, tail=0.9):
        """Moves the lens through ``positions`` (``step`` seconds each) and scores every frame by its
        own lens position (frame metadata: the picture arrives ~0.7 s after the command, so the
        commanded position cannot be used). Returns the sharpest position, or None."""
        self._sweep = []
        try:
            for lens in list(positions) + [None]:
                if lens is not None:
                    control = dai.CameraControl()
                    control.setManualFocusRaw(float(lens))
                    self._control.send(control)
                until = time.monotonic() + (step if lens is not None else tail)
                while time.monotonic() < until:
                    self._read_if_idle()
                    time.sleep(0.01)
            samples = list(self._sweep)
        finally:
            self._sweep = None
        return best_focus(samples, bin_width=0.05)

    def lock_exposure(self, box=None):
        """Focus on ``box`` (the artifact), then fix focus, exposure and white balance: all photos of
        one turn look the same."""
        lens = self.focus(box)
        control = dai.CameraControl()
        if lens is not None:
            control.setManualFocusRaw(float(lens))
        control.setAutoExposureLock(True)
        if getattr(self, "wb_kelvin", None) is None:
            control.setAutoWhiteBalanceLock(True)
        else:
            control.setManualWhiteBalance(self.wb_kelvin)
        self._control.send(control)
        time.sleep(0.3)
        return self._lens

    def _focus_quietly(self):
        time.sleep(1.0)
        try:
            self.focus()
        except Exception:
            pass

    def unlock(self):
        control = dai.CameraControl()
        control.setAutoExposureLock(False)
        if getattr(self, "wb_kelvin", None) is None:
            control.setAutoWhiteBalanceLock(False)
        self._control.send(control)

    def set_exposure(self, microseconds=None, iso=100):
        """Fixed exposure (white_card.py), or the automatic one again with microseconds=None."""
        control = dai.CameraControl()
        if microseconds is None:
            control.setAutoExposureEnable()
        else:
            control.setManualExposure(int(microseconds), int(iso))
        self._control.send(control)

    # --- stills --------------------------------------------------------------------------------------

    def still(self, timeout=10.0):
        """JPEG bytes of a 12 MP (4000 x 3000) frame exposed after this call."""
        while self._q_still.tryGet() is not None:  # drop frames exposed before the call
            pass
        deadline = time.monotonic() + timeout
        got = 0
        while time.monotonic() < deadline:
            packet = self._q_still.tryGet()
            if packet is None:
                time.sleep(0.02)
                continue
            got += 1
            if got == 2:  # the first one may have started exposing before the call
                return bytes(packet.getData())
        raise RuntimeError("The OAK-D returned no 12 MP frame")

    def shot(self):
        """A 12 MP photo with the depth (median of the next frames) and "up" at that moment."""
        start = time.monotonic()
        jpeg = self.still()
        depth, stale = self.averaged_depth(after=start)
        up = self.up()
        # Without an IMU at all the camera is assumed level (as before); an IMU that is there but
        # silent is a fault: the size of this view is then not trusted (see scan_views.prepare).
        assumed = up is None and self._q_imu is not None
        if stale:
            print("  WARNING: no new depth frame after the photo: this view gets no size.")
        if assumed:
            print("  WARNING: the IMU gave no reading: this view gets no size.")
        return Shot(jpeg=jpeg, depth=depth, intrinsics=self.intrinsics.copy(),
                    up=up if up is not None else np.array([0.0, -1.0, 0.0]),
                    depth_stale=stale, up_assumed=assumed)
