"""Live webcam view for the turntable scanner.

CameraView owns the webcam: the main loop calls ``update()`` all the time, which reads the newest
frame and, when a desktop is available, shows it in a window with the current status (ready,
photo 3/6, turning, processing...). Photos for a scan are taken from the same feed with
``photo(after=...)``, so the window keeps running while the scan works in another thread.
Keys pressed in the window (ENTER, R, Q) are returned by ``poll_key()``.

After a scan, ``show_model()`` puts the artifact's 3D model in the window instead of the camera
picture, turning around its vertical axis (model_preview.py draws it). Any key in the window or
closing the window brings the camera picture back, as before.

Qt (the OpenCV window toolkit here) must be driven from the main thread: only ``update()`` touches
the window. Without a desktop (SSH, tests) or with SCAN_PREVIEW=0 no window is opened.
"""
import math
import os
import threading
import time

import cv2
import numpy as np

WINDOW = "ArchoAI camera"
LOST_AFTER_SECONDS = 1.0  # reads that fail for this long mean the camera is gone
CAMERA_LOST = "Camera lost: reconnect it and restart the scanner"
CAMERA_BACK = "Camera is back"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MODEL_CAPTION = "3D model of the last scan"
MODEL_HINT = "Any key or closing the window: back to the camera"
MODEL_TURN_DEGREES_PER_SECOND = 40  # one turn in 9 s
MODEL_FPS = 25  # model frames per second at most (the camera is still read every loop), see _draw_model
MODEL_MAX_WIDTH = 800  # the model picture is drawn at most this wide; the window scales it
FONT_DIR = os.path.dirname(FONT)

# The Qt bundled with opencv-python ships no fonts, and importing cv2 points QT_QPA_FONTDIR at its
# empty font folder (a warning on every start). Use the system fonts instead; Qt reads the variable
# only when the first window opens, so setting it after the import is in time.
if os.path.isdir(FONT_DIR) and not os.path.isdir(os.environ.get("QT_QPA_FONTDIR", "")):
    os.environ["QT_QPA_FONTDIR"] = FONT_DIR
# The bundled Qt has only the X11 (xcb) plugin; on the Pi's Wayland desktop XWayland provides it.
# Choosing it directly avoids a "could not find the Qt platform plugin wayland" message.
if os.environ.get("DISPLAY") and not os.environ.get("QT_QPA_PLATFORM"):
    os.environ["QT_QPA_PLATFORM"] = "xcb"


def preview_wanted(env=None):
    """A window only when asked (default yes) and a desktop is reachable."""
    env = os.environ if env is None else env
    if (env.get("SCAN_PREVIEW") or "1").strip().lower() in ("0", "false", "no", "off"):
        return False
    return bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))


class CameraView:
    def __init__(self, cap, show=True, title=WINDOW, annotate=None):
        self.cap = cap
        # annotate(frame) -> list of (text, ok): hints shown at the bottom (the OAK-D distance guide)
        self.annotate = annotate
        self.title = title
        self.show = show
        self._lock = threading.Lock()
        self._frame = None
        self._frame_time = 0.0
        self._status = ""
        self._info = {}  # key -> (text, RGB colour): extra lines under the status (the Gemini result)
        self._keys = []
        self._window_open = False
        self._font = None
        self._failing_since = None  # when the reads started to fail (time.monotonic()), or None
        self._model = None  # (preview, caption, shown since) while the 3D model is shown
        self._model_next = 0.0  # time.monotonic() from which the next model frame may be drawn
        if show:
            self._open_window()

    # --- called from any thread -------------------------------------------------------------------

    def set_status(self, text):
        with self._lock:
            self._status = text

    def set_info(self, key, text, color=(255, 255, 255)):
        """An extra line under the status, kept until changed; empty text removes it. Lines are ordered by key."""
        with self._lock:
            if text:
                self._info[key] = (text, color)
            else:
                self._info.pop(key, None)

    def info(self):
        with self._lock:
            return [self._info[k] for k in sorted(self._info)]

    def show_model(self, preview, caption=MODEL_CAPTION):
        """Shows ``preview`` (model_preview.ModelPreview) turning in the window instead of the camera
        picture until a key is pressed in the window or the window is closed. Nothing without a window."""
        if self._window_open:
            with self._lock:
                self._model = (preview, caption, time.monotonic())

    def hide_model(self):
        """The camera picture again (a scan started from the terminal or the button needs it)."""
        with self._lock:
            self._model = None

    @property
    def showing_model(self):
        with self._lock:
            return self._model is not None

    def photo(self, after, timeout=5.0):
        """JPEG bytes of the first frame read after ``after`` (time.monotonic()); waits for it."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if self._frame is not None and self._frame_time > after:
                    frame = self._frame.copy()
                    break
            time.sleep(0.01)
        else:
            raise RuntimeError("The camera returned no frame")
        ok, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
        if not ok:
            raise RuntimeError("Could not encode the frame as JPEG")
        return buffer.tobytes()

    # --- called from the main thread only ---------------------------------------------------------

    def update(self):
        """Reads one frame and refreshes the window. Paces the main loop (one camera frame)."""
        ok, frame = self.cap.read()
        got = ok and frame is not None
        if got:
            with self._lock:
                self._frame, self._frame_time = frame, time.monotonic()
                if self._failing_since is not None and self._status == CAMERA_LOST:
                    self._status = CAMERA_BACK
            self._failing_since = None
        else:
            now = time.monotonic()
            if self._failing_since is None:
                self._failing_since = now
            elif now - self._failing_since >= LOST_AFTER_SECONDS:
                with self._lock:
                    if self._status != CAMERA_LOST:  # said once: a frozen picture needs a message
                        self._status = CAMERA_LOST
                        print(f"\n{CAMERA_LOST}", flush=True)
            if not self._window_open:
                time.sleep(0.03)
        if not self._window_open:
            return
        with self._lock:
            model = self._model
        try:
            if model is not None:
                self._draw_model(model)
            elif frame is not None:
                cv2.imshow(self.title, self._decorate(frame))
            key = cv2.waitKey(1) & 0xFF
            # Closed with the mouse. OpenCV's Qt raises for a window that is gone instead of answering -1.
            closed = cv2.getWindowProperty(self.title, cv2.WND_PROP_VISIBLE) < 1
        except cv2.error:
            key, closed = 255, True
        if key != 255:
            if model is None:
                self._keys.append(chr(key).lower())
            else:  # any key only closes the model view: ENTER must not start a scan of the same artifact
                self.hide_model()
        if closed:
            if model is None:
                self._window_open = False
            else:  # only the model view is closed: the camera window comes back as usual
                self.hide_model()
                self._reopen_window()
        elif model is not None and not got:
            time.sleep(0.02)  # no camera frames to wait for: the model view must not spin the loop

    def poll_key(self):
        """A key pressed in the window since the last call ('r' for ENTER/R, 'q' for Q/Esc), or None."""
        while self._keys:
            key = self._keys.pop(0)
            if key in ("\r", "\n", "r"):  # ENTER or R
                return "r"
            if key in ("q", "\x1b"):
                return "q"
        return None

    def drop_keys(self):
        self._keys.clear()

    def close(self):
        if self._window_open:
            try:
                cv2.destroyWindow(self.title)
                cv2.waitKey(1)
            except cv2.error:
                pass
            self._window_open = False

    @property
    def window_open(self):
        return self._window_open

    # --- drawing ----------------------------------------------------------------------------------

    def _open_window(self):
        try:
            cv2.namedWindow(self.title, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(self.title, 720, 540)  # fits a 1024 x 768 screen; drag to resize
            cv2.moveWindow(self.title, 290, 40)
            self._window_open = True
        except cv2.error:
            self._window_open = False

    def _reopen_window(self):
        try:
            cv2.destroyWindow(self.title)  # usually gone already
        except cv2.error:
            pass
        self._open_window()

    def _draw_model(self, model):
        """One frame of the turning model; the last one stays up between frames. At most MODEL_FPS frames
        a second, and after each frame a pause at least as long as the frame took: the model never takes
        more than half a core from the scanner's other threads (Tripo, the saves, the outbox)."""
        started = time.monotonic()
        if started < self._model_next:
            return
        preview, caption, since = model
        h, w = self._frame.shape[:2] if self._frame is not None else (480, 640)  # the camera picture's shape
        scale = min(1.0, MODEL_MAX_WIDTH / w)
        w, h = max(64, round(w * scale)), max(48, round(h * scale))
        info, bar = self.info(), bar_height(h)
        with self._lock:
            status = self._status
        if status in (CAMERA_LOST, CAMERA_BACK):  # the camera picture is hidden: say what happened to it
            info.append((status, (255, 120, 120) if status == CAMERA_LOST else (140, 255, 140)))
        try:  # the model goes between the caption and info lines at the top and the hint at the bottom
            image = preview.render(math.radians(MODEL_TURN_DEGREES_PER_SECOND * (started - since)), w, h,
                                   top=(1 + len(info)) * bar, bottom=bar)
        except Exception as exc:  # a model that cannot be drawn must not stop the scanner
            print(f"\nThe 3D model cannot be shown: {exc}", flush=True)
            self.hide_model()
            return
        font = self._get_font(h)
        image = draw_text_bar(image, caption, font)
        for row, (text, color) in enumerate(info, start=1):
            image = draw_text_bar(image, text, font, color=color, row=row)
        cv2.imshow(self.title, draw_text_bar(image, MODEL_HINT, font, bottom=True, color=(200, 200, 200)))
        ended = time.monotonic()
        self._model_next = ended + max(1.0 / MODEL_FPS - (ended - started), ended - started)

    def _decorate(self, frame):
        """The frame with the status line on top and the hints at the bottom (no lines drawn on the picture)."""
        out = frame.copy()
        h, w = out.shape[:2]
        hints = []
        if self.annotate is not None:
            try:
                hints = self.annotate(out) or []
            except Exception as exc:  # a broken hint must not stop the live picture
                hints = [(f"hints: {exc}", False)]
        with self._lock:
            status = self._status
        if status:
            out = draw_text_bar(out, status, self._get_font(h))
        for row, (text, color) in enumerate(self.info(), start=1):
            out = draw_text_bar(out, text, self._get_font(h), color=color, row=row)
        if hints:
            out = draw_text_bar(out, "  |  ".join(("✓ " if ok else "! ") + text for text, ok in hints),
                                self._get_font(h), bottom=True,
                                color=(140, 255, 140) if all(ok for _, ok in hints) else (255, 210, 90))
        return out

    def _get_font(self, height):
        size = max(14, height // 28)
        if self._font is None or self._font[0] != size:
            try:
                from PIL import ImageFont
                self._font = (size, ImageFont.truetype(FONT, size))
            except (ImportError, OSError):
                self._font = (size, None)
        return self._font[1]


def bar_height(height):
    """Height of one text bar in a picture ``height`` pixels high."""
    return min(height, max(28, height // 16))


def draw_text_bar(frame, text, font, bottom=False, color=(255, 255, 255), row=0):
    """A dark bar with ``text`` at the top (or bottom) of the frame; ``row`` stacks bars from the top.
    ``color`` is RGB. Pillow draws Cyrillic; OpenCV only ASCII. The frame is changed and returned; only
    the bar goes through Pillow (the whole frame took several ms per bar on the Pi)."""
    h, w = frame.shape[:2]
    bar = bar_height(h)
    top = h - bar if bottom else min(row * bar, h - bar)
    strip = frame[top:top + bar]
    strip[:] = (strip * 0.35).astype(np.uint8)
    if font is not None:
        from PIL import Image, ImageDraw
        image = Image.fromarray(cv2.cvtColor(strip, cv2.COLOR_BGR2RGB))
        ImageDraw.Draw(image).text((10, (bar - font.size) // 2), text, font=font, fill=tuple(color))
        strip[:] = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
        return frame
    ascii_text = text.encode("ascii", "replace").decode()
    cv2.putText(frame, ascii_text, (10, top + bar - 9), cv2.FONT_HERSHEY_SIMPLEX, 0.6, tuple(color[::-1]), 1, cv2.LINE_AA)
    return frame
