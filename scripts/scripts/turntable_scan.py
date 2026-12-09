"""Turntable scan: press ENTER (or R, or the start button on GPIO17), the NEMA 17 turns the artifact once and the camera takes
6 photos on the way (0, 90, 135, 180, 270, 315 degrees: see SCAN_ANGLES). Then everything goes to the ArchoAI server on the
Raspberry Pi AND to the Supabase cloud project (each gets its own copy, same artifact id), ready for
the mobile app. The find is in the app right after the Gemini analysis; its 3D model is added to it
when Tripo delivers it (the app loads it by itself):

  * the crack-marked main photo (DeepCrack) -> artifacts.image_path,
  * all 6 angle photos -> artifacts.photo_urls,
  * a 3D model from 4 of the views (Tripo, needs TRIPO_API_KEY) -> artifacts.model_url,
  * name, type, material, era, purpose, condition, crack percentage (Gemini) -> the other columns.

    cd scripts/scripts && ./venv/bin/python turntable_scan.py

A window shows the live camera picture and the scan progress (SCAN_PREVIEW=0: no window; without a
desktop, e.g. over SSH, none is opened). After a scan it shows the artifact's 3D model turning around
its axis (SCAN_MODEL_PREVIEW=0: not shown); any key in the window or closing it brings the camera
picture back. A scan starts only on ENTER or R (in the terminal or in that window) or on the start
button: a push button from GPIO17 (physical pin 11) to GND (physical pin 9), see scan_button.py
(SCAN_BUTTON_GPIO: another pin, or off). A scan is the whole chain: 6 photos on the turntable, crack
detection, upload, Tripo 3D model, Gemini analysis, database. Q (or Ctrl+C) ends the script.
Settings (archoai_app/.env or the environment): SUPABASE_URL, SUPABASE_KEY (the Pi),
SUPABASE_FALLBACK_URL, SUPABASE_FALLBACK_KEY (the cloud; empty: the Pi only), GEMINI_API_KEY,
TRIPO_API_KEY, CAMERA_INDEX, TURNTABLE_PORT (default: the Arduino found on USB),
SCAN_ANGLES (photo angles, default 0,90,135,180,270,315: 6 photos with exactly front, left, back, right
for Tripo), SCAN_STEPS (instead: that many photos at equal angles), SCAN_SETTLE_SECONDS (pause after each move, default 0.8),
SCAN_TIME_LIMIT (whole scan, default 240 s: a model Tripo delivers later is added to the artifact then),
SCAN_SAVE_RAW (default 1: the OAK-D photos, depth maps and the model stay in scans/<scan id>/ for
scan_accuracy.py; not saved when less than SCAN_RAW_MIN_FREE_GB, default 2, is free on the disk).
A scan that no server took (network or servers down) stays on the Pi in scans/outbox/<scan id>/ and is
saved at the next start of the scanner (in the background), or at once (also while the scanner runs) with:
    ./venv/bin/python turntable_scan.py --send-outbox
Started without a terminal (a systemd service, cron @reboot, nohup), the scanner runs on the start button
(and the camera window, if there is one); it stops with Ctrl+C or systemctl stop (at once, with an error,
when there is neither a start button nor a window).
Hardware: Arduino Uno + CNC Shield V3 + NEMA 17 with the firmware turntable/turntable.ino.

Camera: an OAK-D Lite when one is connected (SCAN_CAMERA=auto, the default; oak: only it; webcam:
the USB webcam CAMERA_INDEX). With the OAK-D every view is a 13 MP photo with fixed focus, exposure
and white balance plus a depth map: the artifact is cut out (Tripo gets it without the background),
measured in mm (stored as length_mm / width_mm / height_mm, the 3D model is scaled to real size,
cracks are measured in mm) and cropped so that it fills the stored photos. The window shows the
distance and how to place the camera.
"""
import fcntl
import json
import struct
import os
import select
import shutil
import signal
import subprocess
import sys
import termios
import threading
import time
import tty
import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

# Everything this scanner prints is English, also the messages of the shared modules (lang.py).
os.environ["ARCHOAI_LANG"] = "en"

import cv2
import requests

# The scanner pipeline (DeepCrack, Tripo, Gemini, server upload) lives in withbutton.py; importing it
# loads the configuration and the models once.
import withbutton as pipeline
from backend_select import Server, follow_this_pi, load_server_config, probe_server
from gemini_call import normalize_analysis
from supabase_models import store_model
from tripo_client import TripoClient, TripoError, hint_text
from glb_shrink import model_for_server
from camera_view import MODEL_CAPTION, CameraView, preview_wanted
import model_preview
from glb_scale import scale_glb_to_height
from oak_camera import OakCamera, oak_available
import scan_views
import scan_button
from turntable import Turntable, turn_moves as turn_moves_in_steps

# Tripo multiview wants front, left, back and right: photos at exactly 0, 90, 180 and 270 degrees.
# 6 photos 60 degrees apart have no 90 and 270 (the 60 and 300 degree photos then went to Tripo as
# "left" and "right", and the model came out crooked), so the default 6 photos are those 4 plus the two
# diagonals 135 and 315.
DEFAULT_ANGLES = (0, 90, 135, 180, 270, 315)


def scan_angles():
    """Photo angles of one turn (degrees, ascending, below 360) from SCAN_ANGLES or SCAN_STEPS."""
    text = (os.getenv("SCAN_ANGLES") or "").strip()
    if text:
        try:
            angles = sorted({float(a) % 360 for a in text.replace(";", ",").split(",") if a.strip()})
            if len(angles) >= 2:
                return [int(a) if a == int(a) else a for a in angles]
        except ValueError:
            pass
        print(f"SCAN_ANGLES={text!r} is not a list of at least 2 angles: using the default.")
    steps = (os.getenv("SCAN_STEPS") or "").strip()
    if steps:
        return [i * 360.0 / int(steps) for i in range(int(steps))]
    return list(DEFAULT_ANGLES)


SCAN_ANGLES = scan_angles()
SCAN_STEPS = len(SCAN_ANGLES)
STEP_DEGREES = 360.0 / SCAN_STEPS  # the mean move (older outbox entries name photos by it)


def photo_angles(count):
    """Angles of ``count`` photos of a turn: SCAN_ANGLES, or equal steps for another count."""
    if count == len(SCAN_ANGLES) and STEP_DEGREES == 360.0 / len(SCAN_ANGLES):
        return list(SCAN_ANGLES)
    return [i * STEP_DEGREES if count == SCAN_STEPS else i * 360.0 / count for i in range(count)]
SETTLE_SECONDS = float(os.getenv("SCAN_SETTLE_SECONDS") or 0.8)
# Tripo multiview takes up to four views (front, left, back, right): the photos closest to
# 0, 90, 180 and 270 degrees are used.
TRIPO_ANGLES = {"front": 0, "left": 90, "back": 180, "right": 270}


def tripo_views(photos):
    """{view name: photo}: the photos nearest to front / left / back / right, in that order. A photo
    that is the nearest for two views (fewer than 4 photos per turn) is sent once, under the first
    name: with 3 photos 0 -> front, 120 -> left, 240 -> right, and no back."""
    chosen = {}
    angles = photo_angles(len(photos))
    for name, target in TRIPO_ANGLES.items():
        best = min(range(len(photos)), key=lambda i: abs(((angles[i] - target) + 180) % 360 - 180))
        if best not in chosen.values():
            chosen[name] = best
    return {name: photos[i] for name, i in chosen.items()}


SCAN_CAMERA = (os.getenv("SCAN_CAMERA") or "auto").strip().lower()


def open_camera():
    """The OAK-D Lite when connected (SCAN_CAMERA auto / oak), else the USB webcam."""
    if SCAN_CAMERA in ("auto", "oak"):
        if oak_available():
            try:
                camera = OakCamera()
                print(f"Camera: OAK-D Lite (13 MP + depth), USB {camera.usb_speed}"
                      + ("" if camera.usb_speed in ("SUPER", "SUPER_PLUS") else
                         " - a blue USB 3 port makes the photos faster") + ".")
                return camera
            except RuntimeError as exc:
                if SCAN_CAMERA == "oak":
                    raise
                print(f"The OAK-D did not open ({exc}); using the webcam.")
        elif SCAN_CAMERA == "oak":
            raise RuntimeError("OAK-D Lite not found (SCAN_CAMERA=oak)")
    cap = cv2.VideoCapture(pipeline.CAMERA_INDEX, cv2.CAP_V4L2)
    if not cap.isOpened():
        cap = cv2.VideoCapture(pipeline.CAMERA_INDEX)
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open webcam {pipeline.CAMERA_INDEX} (CAMERA_INDEX in .env)")
    for _ in range(15):  # warm-up: exposure and white balance settle
        cap.read()
    return cap


def turn_moves(table):
    """Degrees of each move of one turn. With the table's steps per turn known the moves are whole
    steps that add up to exactly one turn; else the plain differences of SCAN_ANGLES."""
    angles = photo_angles(SCAN_STEPS) + [360.0]
    try:
        steps_per_turn = table.steps_per_turn
    except (AttributeError, RuntimeError, ValueError, IndexError):
        return [angles[i + 1] - angles[i] for i in range(SCAN_STEPS)]
    if angles[:-1] == [i * 360.0 / SCAN_STEPS for i in range(SCAN_STEPS)]:
        return turn_moves_in_steps(steps_per_turn, SCAN_STEPS)
    # cumulative targets rounded to whole steps (see turntable.turn_moves): exactly one turn in all
    targets = [int(a * steps_per_turn / 360.0 + 0.5) for a in angles]
    return [(targets[i + 1] - targets[i]) * 360.0 / steps_per_turn for i in range(SCAN_STEPS)]


def capture_turn(table, view, camera=None, on_shot=None):
    """One full turn: photo, turn by one step, ... The table ends where it started. With the OAK-D
    (camera has shot()) every photo is a 13 MP Shot with depth, taken with focus, exposure and white
    balance fixed for the whole turn; else JPEG bytes from the live picture."""
    angles = photo_angles(SCAN_STEPS)
    print(f"\n[1/5] Capture: {SCAN_STEPS} photos at {', '.join(f'{a:g}°' for a in angles)}")
    oak = camera is not None and hasattr(camera, "shot")
    if oak:
        view.set_status("Focus and exposure...")
        lens = camera.lock_exposure()
        print(f"  Focus, exposure and white balance locked (lens {lens}).")
    photos = []
    moves = turn_moves(table)
    try:
        for i in range(SCAN_STEPS):
            angle = f"{angles[i]:g}°"
            view.set_status(f"Photo {i + 1}/{SCAN_STEPS} ({angle})")
            time.sleep(SETTLE_SECONDS)  # the table and the artifact stop shaking
            photos.append(camera.shot() if oak else view.photo(after=time.monotonic()))
            if on_shot is not None:
                on_shot(i, photos[-1])  # e.g. start its background removal while the table turns
            print(f"  Photo {i + 1}/{SCAN_STEPS} ({angle}) taken. Turning {moves[i]:g}°...")
            view.set_status(f"Photo {i + 1}/{SCAN_STEPS} taken, turning {moves[i]:.0f}°...")
            table.rotate(moves[i])
    finally:
        if oak:
            camera.unlock()
    print("  Full turn done, the table is back at its start position.")
    return photos


def servers():
    """Where every scan is saved: BOTH configured servers, the one the scripts selected first
    (SUPABASE_URL / SUPABASE_KEY, e.g. the Pi) and the second one (SUPABASE_FALLBACK_URL /
    SUPABASE_FALLBACK_KEY, e.g. the cloud project). Each gets its own copy of the photos, the 3D
    model and the artifact row under the same artifact id, so server/replicate.py (when it runs)
    sees one artifact on both sides and copies nothing twice."""
    first = this_pi(Server("primary", pipeline.SUPABASE_URL, pipeline.SUPABASE_KEY))
    targets = [("Supabase cloud" if first.is_cloud else "Raspberry Pi", first.url, first.key)]
    try:
        config = load_server_config()
    except Exception:
        return targets
    for server in (config.primary, config.fallback):
        if server is not None and server.url != pipeline.SUPABASE_URL:
            server = this_pi(server)
            if server.url != first.url:
                targets.append(("Supabase cloud" if server.is_cloud else "Raspberry Pi", server.url, server.key))
    return targets


def this_pi(server):
    """server at this Pi's current address when the address in .env is stale (another hotspot)."""
    moved = follow_this_pi(server)
    if moved.url != server.url:
        print(f"  This Pi's address changed: saving to {moved.url} (archoai_app/.env says {server.url}).")
    return moved


# glTF extensions the app's 3D viewer (model_viewer_plus) cannot load: tested with its model-viewer.min.js.
VIEWER_UNSUPPORTED_EXTENSIONS = ("EXT_meshopt_compression", "KHR_meshopt_compression")


def viewer_unsupported_extensions(glb):
    """Required glTF extensions of a GLB that the app cannot display (empty when it is fine)."""
    try:
        length, kind = struct.unpack_from("<I4s", glb, 12)
        if kind != b"JSON":
            return []
        required = json.loads(glb[20:20 + length]).get("extensionsRequired") or []
    except (struct.error, ValueError):
        return []
    return [name for name in required if name in VIEWER_UNSUPPORTED_EXTENSIONS]


class UplinkGate:
    """The Wi-Fi upload is shared: on a venue network (measured ~9 KB/s up) a cloud copy of the last
    scan (~5 MB of photos and the model) took the bandwidth from the uploads a scan waits for (Tripo
    views, the Gemini photo), and those timed out. Those uploads run inside urgent(); a copy to a
    server outside this network calls wait_idle() before each file, so it goes in the pauses."""

    def __init__(self):
        self._busy = 0
        self._lock = threading.Condition()

    def urgent(self):
        gate = self

        class _Urgent:
            def __enter__(self):
                with gate._lock:
                    gate._busy += 1

            def __exit__(self, *exc):
                with gate._lock:
                    gate._busy -= 1
                    gate._lock.notify_all()
        return _Urgent()

    def wait_idle(self, timeout=600.0):
        """Wait until no urgent upload runs (at most ``timeout`` seconds: a stuck one must not block
        the copy for ever). True when idle."""
        with self._lock:
            return self._lock.wait_for(lambda: self._busy == 0, timeout)


UPLINK = UplinkGate()


def on_this_network(url):
    """True for a server on this Pi or in the local network (its uploads do not use the internet)."""
    import ipaddress
    from urllib.parse import urlparse
    host = (urlparse(url).hostname or "").lower()
    if host == "localhost" or "." not in host or host.endswith((".local", ".lan", ".home", ".internal")):
        return True  # a name only the local network resolves (raspberrypi.local, pi.lan)
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private or address.is_loopback


SMALL_VIEW_BYTES = 512 * 1024  # views up to this size go to Tripo at the same time by default


def tripo_upload_workers(views=None):
    """TRIPO_UPLOAD_WORKERS: how many photos go to Tripo at the same time. Default: all four when every
    view is small (the ~85 KB WebP cut-outs: on a lossy venue Wi-Fi 11-16 s instead of 20-23 s one by
    one, and one stalled upload no longer holds the others), else 1 (four ~3.5 MB PNGs at once broke
    a phone hotspot's connection every time)."""
    small = views is not None and all(len(v[0] if isinstance(v, tuple) else v) <= SMALL_VIEW_BYTES for v in views)
    try:
        return max(1, int(os.getenv("TRIPO_UPLOAD_WORKERS") or (4 if small else 1)))
    except ValueError:
        return 4 if small else 1


def make_3d_model(views, timeout=None, on_progress=None, on_task=None, on_uploaded=None):
    """Tripo multiview model from up to 4 views: {view name: view} as tripo_views() gives them, or a
    list, named front, left, back, right in order. A view is JPEG bytes or (bytes, filename, mime),
    e.g. a PNG cut-out. Returns (glb bytes, task id) or (None, task id or None). timeout: seconds to
    wait for the model (default TRIPO_WAIT_TIMEOUT_SECONDS); on_task(task_id) is called once it exists,
    on_uploaded() once the photos are at Tripo."""
    if not pipeline.TRIPO_API_KEY:
        print("\n[3.5/5] TRIPO_API_KEY is not set: no 3D model.")
        return None, None
    print(f"\n[3.5/5] 3D model with Tripo ({len(views)} views)...")
    task_id = None
    # Uploads, waiting and the model download all count as urgent: on a lossy Wi-Fi a cloud copy
    # running in the background also slowed the download (UplinkGate).
    with UPLINK.urgent():
        return _make_3d_model(views, timeout, on_progress, on_task, on_uploaded)


def _make_3d_model(views, timeout, on_progress, on_task, on_uploaded):
    task_id = None
    times = [time.monotonic()]
    try:
        client = TripoClient.from_env()
        # Every photo keeps the name of the view it was picked for: named by position, a short list
        # (fewer than 4 photos per turn) would send e.g. the 240 degree photo as "back".
        names = list(views) if isinstance(views, dict) else list(pipeline.TRIPO_VIEW_ORDER)
        views = list(views.values()) if isinstance(views, dict) else list(views)
        views = [v if isinstance(v, tuple) else (v, f"view_{i + 1}.jpg", "image/jpeg") for i, v in enumerate(views)]
        # Small views (WebP cut-outs) go at the same time, big ones one by one: see tripo_upload_workers.
        with ThreadPoolExecutor(max_workers=max(1, min(len(views), tripo_upload_workers(views)))) as pool:
            tokens = list(pool.map(lambda v: client.upload_image(*v), views))
        times.append(time.monotonic())
        if on_uploaded is not None:
            on_uploaded()
        try:
            task_id = client.create_multiview_to_model(dict(zip(names, tokens)))
        except TripoError as exc:
            # Only an explicit refusal (4xx, not 429) is retried with one photo: anything else may have
            # created a paid task already.
            refused = exc.http_status is not None and 400 <= exc.http_status < 500 and exc.http_status != 429 \
                and not exc.maybe_created and exc.code not in pipeline.TRIPO_NO_FALLBACK_CODES
            if not refused:
                raise
            print(f"  Multiview refused ({exc}); trying one photo (image_to_model)...")
            task_id = client.create_image_to_model(tokens[0])
        print(f"  Tripo task: {task_id}. Generating (1-3 minutes)...")
        if on_task is not None:
            on_task(task_id)
        task = client.wait_for_task(task_id, timeout=timeout or pipeline.TRIPO_WAIT_TIMEOUT_SECONDS,
                                    on_progress=on_progress or pipeline.print_tripo_progress)
        times.append(time.monotonic())
        glb = client.download(task.model_url)  # Tripo links are temporary: keep the file itself
        times.append(time.monotonic())
        unsupported = viewer_unsupported_extensions(glb)
        if unsupported:
            print(f"\n  WARNING: the model uses {', '.join(unsupported)}; the mobile app cannot open it. "
                  "Remove TRIPO_COMPRESS from archoai_app/.env.")
        print(f"\n  3D model ready ({len(glb) / 1e6:.1f} MB; Tripo: photo upload {times[1] - times[0]:.0f} s, "
              f"generation {times[2] - times[1]:.0f} s, download {times[3] - times[2]:.0f} s).")
        return glb, task_id
    except TripoError as exc:
        print(f"\n  Tripo error: {exc}" + (f"\n  Hint: {hint_text(exc.hint)}" if exc.hint else ""))
        if task_id:
            print(f"  Task ID: {task_id} (the model can be found in the Tripo dashboard).")
        return None, task_id


def upload_photo(base_url, key, image_bytes, path):
    headers = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "image/jpeg"}
    response = requests.post(f"{base_url}/storage/v1/object/{pipeline.BUCKET_NAME}/{path}", headers=headers,
                             data=image_bytes, timeout=60)
    # Every path belongs to one scan (scans/<scan id>/...): "already exists" means an earlier attempt of
    # this scan stored the file (a scan sent again from the outbox), so it is there.
    stored_before = response.status_code == 409 or "Duplicate" in response.text
    if response.status_code not in (200, 201) and not stored_before:
        raise RuntimeError(f"upload {path}: HTTP {response.status_code} {response.text[:200]}")
    return f"{base_url}/storage/v1/object/public/{pipeline.BUCKET_NAME}/{path}"


def angle_name(i, step=None, count=None):
    """File name of the i-th photo of a turn, e.g. angle_090.jpg. step: degrees per photo (older outbox
    entries); else the angle of photo i of ``count`` (default SCAN_STEPS) photos, see photo_angles."""
    if step is not None:
        return f"angle_{int(i * step):03d}.jpg"
    angles = photo_angles(SCAN_STEPS if count is None else count)
    return f"angle_{int(angles[i] if i < len(angles) else i * STEP_DEGREES):03d}.jpg"


# The row of a scan goes in right after the Gemini analysis, before its 3D model: with this status (the
# model is being made; the app shows the find and waits for it). The scanner then finishes the row with
# the model, or without one ("pending", with the Tripo task): see row_finisher.
PROCESSING = "processing"
NIL_ID = "00000000-0000-0000-0000-000000000000"  # probe of finish_scan_artifact: no artifact has this id
# The answer of a server without that function (HTTP 404 with one of these codes; supabase_models.py
# reads its own function the same way).
RPC_MISSING = ("PGRST202", "42883")
# Requests to this machine (127.0.0.1) never go through a proxy from the environment (HTTP_PROXY and
# the like): the Pi's secret key goes to its own server only.
LOOPBACK_PROXIES = {"http": None, "https": None, "all": None}
# The Pi's own keys, written by server/setup.sh (only readable by the user that set up the server).
SUPABASE_ENV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "supabase", ".env")


class ModelWait:
    """The 3D model of the scan in progress, for its saves: ready() tells without waiting whether Tripo is
    done, wait() (or calling it) waits for (glb bytes or None, task id)."""

    def __init__(self, ready, model, wait):
        self._ready, self._model, self._wait = ready, model, wait

    def ready(self):
        return self._ready.is_set()

    @property
    def task_id(self):
        return self._model.get("task_id")

    def wait(self):
        return self._wait()

    __call__ = wait


class EarlyRows:
    """The servers that may have this scan's row still waiting for its 3D model (status 'processing'). A
    server goes in before its early row is sent (an answer that is lost still leaves the row there) and
    out once that row is finished; while a server is in, the scan is not saved there. on_change(urls)
    gets every change: the scan's copy in the outbox keeps them, so a scanner that stops (or a power cut)
    leaves no such row unfinished for good."""

    def __init__(self, urls=(), on_change=None):
        self._urls, self._on_change, self._lock = set(urls), on_change, threading.Lock()

    def _change(self, change, url):
        with self._lock:
            before = set(self._urls)
            change(url)
            if self._urls != before and self._on_change is not None:
                self._on_change(sorted(self._urls))

    def add(self, url):
        self._change(self._urls.add, url)

    def discard(self, url):
        self._change(self._urls.discard, url)

    def __contains__(self, url):
        with self._lock:
            return url in self._urls

    def urls(self):
        with self._lock:
            return sorted(self._urls)


def _json_headers(key):
    return {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}


class RowRefused(RuntimeError):
    """The server refused an artifacts row (HTTP 4xx): that row did not go in."""


class ModelLinkRefused(RuntimeError):
    """finish_scan_artifact() takes only links to the scan model buckets (models-NN, 3d1)."""


class FunctionFinisher:
    """Finishes a row with the server's finish_scan_artifact() (supabase/migrations/20261208000001): the
    scanner's key may insert rows but not change them, and the function changes nothing but a row that is
    still waiting for its model (status 'processing', no model link)."""

    def __init__(self, base_url, key):
        self.base_url, self.key = base_url, key

    def finish(self, artifact_id, model_url, task_id):
        """True when the row got its model (or, without one, its final status); False when nothing was left
        to finish (an earlier attempt finished it, or the row is gone)."""
        response = requests.post(f"{self.base_url}/rest/v1/rpc/finish_scan_artifact", headers=_json_headers(self.key),
                                 json={"p_id": artifact_id, "p_model_url": model_url, "p_tripo_task_id": task_id},
                                 timeout=60)
        if response.status_code == 400 and model_url and "not a scan model link" in response.text:
            raise ModelLinkRefused(f"finish_scan_artifact does not take the model link {model_url[:160]}")
        if response.status_code != 200:
            raise RuntimeError(f"finish_scan_artifact: HTTP {response.status_code} {response.text[:200]}")
        return response.text.strip() == "true"


class LocalKeyFinisher:
    """This Pi's own server without that function yet: the row is changed with the Pi's secret key from
    supabase/.env. The key only ever goes to 127.0.0.1 (this machine), never over the network, and the
    change has the same limits as the function."""

    def __init__(self, local_url, secret):
        self.local_url, self.secret = local_url, secret

    def finish(self, artifact_id, model_url, task_id):
        values = {"model_url": model_url, "status": "complete", "tripo_task_id": None} if model_url else \
            {"status": "pending", **({"tripo_task_id": task_id} if task_id else {})}
        params = {"id": f"eq.{artifact_id}", "status": f"eq.{PROCESSING}", "or": "(model_url.is.null,model_url.eq.)"}
        headers = dict(_json_headers(self.secret), Prefer="return=representation")

        def patch():
            return requests.patch(f"{self.local_url}/rest/v1/artifacts", params=params, headers=headers,
                                  json=values, timeout=60, proxies=LOOPBACK_PROXIES)

        response = patch()
        if response.status_code == 400 and "tripo_task_id" in response.text and "tripo_task_id" in values:
            values.pop("tripo_task_id")  # a database without that column (migration 20261113000001)
            response = patch()
        if response.status_code != 200:
            raise RuntimeError(f"artifacts row update: HTTP {response.status_code} {response.text[:200]}")
        try:
            return bool(json.loads(response.text))  # the changed rows
        except ValueError:
            return True


def env_file_values(path):
    """KEY=VALUE lines of an env file, read like server/replicate.py reads them; {} when it cannot be read."""
    values = {}
    try:
        with open(path, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    except (OSError, ValueError):  # missing, another user's file (mode 600), or not text
        return values
    for line in lines:
        line = line.strip()
        if line.startswith("export "):
            line = line[len("export "):].strip()
        name, sep, value = line.partition("=")
        if sep and not name.startswith("#"):
            values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def this_pi_secret(base_url, key):
    """(http://127.0.0.1:<port>, secret key) when base_url is this Pi's own server: it is on this network,
    supabase/.env is readable and has the same publishable key as the scanner uses for it, and the server
    on 127.0.0.1 accepts the secret key. None when it is not (or the server refuses that key). Raises
    RuntimeError when the server on 127.0.0.1 does not answer (or answers with an error): that tells
    nothing. No error text holds the key."""
    if not on_this_network(base_url):
        return None
    values = env_file_values(SUPABASE_ENV)
    secret = (values.get("ARCHOAI_SECRET_KEY") or "").strip()
    if not secret or (values.get("ARCHOAI_PUBLISHABLE_KEY") or "").strip() != key:
        return None  # not this Pi's server (or no keys)
    local = f"http://127.0.0.1:{urlsplit(base_url).port or 54321}"
    try:
        response = requests.get(f"{local}/rest/v1/artifacts", params={"select": "id", "limit": "1"},
                                headers=_json_headers(secret), timeout=10, proxies=LOOPBACK_PROXIES)
    except requests.RequestException as exc:
        raise RuntimeError(f"this Pi's server on {local} does not answer ({type(exc).__name__})") from None
    if response.status_code in (401, 403):
        return None  # e.g. a key that was rotated: the server does not take it
    if response.status_code != 200:
        raise RuntimeError(f"this Pi's server on {local}: HTTP {response.status_code}")
    return local, secret


def row_finisher(base_url, key):
    """How the scanner can finish, on this server, a row it saved before its 3D model: the server's
    finish_scan_artifact(), else (this Pi's own server) the Pi's secret key. None when the server has
    neither: then the row is written once, together with the model, as before. Raises (RuntimeError or a
    requests error) when an answer tells nothing: no answer, or an error instead of the function's answer
    (or of the function's absence)."""
    response = requests.post(f"{base_url}/rest/v1/rpc/finish_scan_artifact", headers=_json_headers(key),
                             json={"p_id": NIL_ID}, timeout=15)
    if response.status_code == 200:
        return FunctionFinisher(base_url, key)
    if not (response.status_code == 404 and any(code in response.text for code in RPC_MISSING)):
        raise RuntimeError(f"finish_scan_artifact: HTTP {response.status_code} {response.text[:200]}")
    local = this_pi_secret(base_url, key)
    return LocalKeyFinisher(*local) if local else None


def insert_row(base_url, key, row):
    """POSTs one artifacts row; columns the server lacks are left out (and removed from row). Returns (the
    left out columns, True when the server already has this artifact id). Raises RowRefused when the
    server refused the row (HTTP 4xx), RuntimeError for any other error answer."""
    headers = dict(_json_headers(key), Prefer="return=minimal")
    response = requests.post(f"{base_url}/rest/v1/artifacts", headers=headers, json=row, timeout=60)
    missing = []
    # A project without the newer migrations (tripo_task_id: 20261113000001, photo_urls: 20261128000001,
    # sizes: 20261203000001) lacks those columns: the row is stored without them (the photos are uploaded anyway).
    while response.status_code == 400 and len(missing) < len(OPTIONAL_COLUMNS):
        column = next((c for c in OPTIONAL_COLUMNS if c in row and f"'{c}'" in response.text), None)
        if column is None:
            break
        row.pop(column)
        missing.append(column)
        response = requests.post(f"{base_url}/rest/v1/artifacts", headers=headers, json=row, timeout=60)
    if response.status_code == 409 and "23505" in response.text:
        return missing, True
    if response.status_code not in (200, 201):
        # 4xx: refused, the row is not there; anything else (no answer, 5xx from a gateway) tells nothing
        error = RowRefused if 400 <= response.status_code < 500 else RuntimeError
        raise error(f"artifacts row: HTTP {response.status_code} {response.text[:200]}")
    return missing, False


def saved_text(photo_count, row, model_url, missing):
    """The result line of a save: photos, size, model, columns the server lacked."""
    note = f", without columns {', '.join(missing)} (migration needed)" if missing else ""
    if "photo_urls" in missing:
        note += ", without the list of angle photos"
    sizes = " and size" if all(column in row for column in scan_views.SIZE_COLUMNS) else ""
    return f"{photo_count} photos{sizes}, 3D model: {'yes' if model_url else 'no'}{note}"


def save_to_server(name, base_url, key, scan_id, artifact_id, analyzed, photos, glb, task_id, info, extra=None,
                   step=None, stored_models=None, on_row=None, early_rows=None):
    """Photos, model and the artifact row on one server. Returns a short result line.

    glb: the model (bytes or None), or a function returning (glb bytes or None, task id) that is called
    after the photos are uploaded, so the uploads run while Tripo is still generating. For a ModelWait whose
    model is not there yet the row goes in at once with status 'processing' (on_row() is called then): the
    app shows the find while its 3D model is being made, and the row gets the model when Tripo delivers
    it. A server that does not let the scanner finish rows (row_finisher) gets the row once, together with
    the model. step: degrees between the photos (default STEP_DEGREES). stored_models ({server: model link})
    collects the models this scan has stored, so another attempt does not upload one again. early_rows
    (EarlyRows, kept with the scan) holds the servers whose row may still wait for its model. Saving the
    same scan again is safe: the files keep their paths, an artifact id the server already has counts as
    saved, and such a row that still waits for its model gets it (the save fails while it cannot)."""
    remote = not on_this_network(base_url)
    early_rows = EarlyRows() if early_rows is None else early_rows

    def upload(image_bytes, path):
        if remote:
            UPLINK.wait_idle()  # after the uploads a scan waits for (UplinkGate)
        return upload_photo(base_url, key, image_bytes, path)

    image_url = upload(analyzed, f"scans/{scan_id}/analyzed.jpg")
    photo_urls = [upload(photo, f"scans/{scan_id}/{angle_name(i, step, len(photos))}")
                  for i, photo in enumerate(photos)]
    # Only the analysis columns of info: one extra key or a missing name would make the database
    # refuse the whole row (gemini_call.normalize_analysis).
    row = dict(normalize_analysis(info), **(extra or {}), id=artifact_id, image_path=image_url, photo_urls=photo_urls)
    finisher, missing = None, []
    if isinstance(glb, ModelWait) and not glb.ready():
        try:
            finisher = row_finisher(base_url, key)
        except (requests.RequestException, RuntimeError) as exc:
            print(f"  {name}: the find goes to the app together with its 3D model ({str(exc)[:160]}).")
        if finisher is not None:
            early = dict(row, status=PROCESSING)
            if glb.task_id:
                early["tripo_task_id"] = glb.task_id  # the app can still fetch the paid model if the scanner stops
            early_rows.add(base_url)  # before it is sent: an answer that is lost leaves the row there
            try:
                missing, _ = insert_row(base_url, key, early)
            except (requests.RequestException, RuntimeError) as exc:
                # e.g. a dropped Wi-Fi connection: the row is written with the model instead (a row that did
                # go in counts as there then, and gets its model). A refusal leaves no row to finish.
                if isinstance(exc, RowRefused):
                    early_rows.discard(base_url)
                print(f"  {name}: the find could not go to the app before its 3D model ({str(exc)[:160]}); "
                      "it goes there with the model.")
                finisher = None
            else:
                row = early
                if on_row is not None:
                    on_row()
    if callable(glb):
        glb, task_id = glb()
    if remote:
        UPLINK.wait_idle()
    stored_models = {} if stored_models is None else stored_models
    model_url = stored_models.get(base_url)
    if model_url is None and glb is not None:
        stored = store_model(glb, base_url, key, tripo_task_id=task_id, fallback_bucket=pipeline.MODEL_BUCKET_NAME,
                             log=lambda line: print("  " + line))
        model_url = stored.url if stored else None
        if model_url:
            stored_models[base_url] = model_url
    if finisher is not None:
        # A model that did not come (or reach this server) leaves the row "pending" with the Tripo task,
        # like a row written without one.
        finished, model_url = finish_row(name, base_url, finisher, artifact_id, model_url, task_id, stored_models)
        early_rows.discard(base_url)
        if not finished:
            # Nothing left to finish: another sender of this scan finished the row (a copy of it from the
            # outbox), or the row is gone (deleted in the app meanwhile).
            return "already there, an earlier attempt saved it"
        return saved_text(len(photo_urls), row, model_url, missing)
    row["status"] = "complete" if model_url else "pending"
    if model_url:
        row["model_url"] = model_url
    elif task_id:
        # Tripo made (and billed) a model that did not reach this server: with the task id the app can
        # still fetch it (the model viewer downloads it from the task).
        row["tripo_task_id"] = task_id
    missing, existed = insert_row(base_url, key, row)
    if existed and base_url in early_rows:
        # The server already has this artifact id, and this scan may have sent that row before its model
        # (its answer was lost, or the scanner stopped before the model came): the row gets the model now.
        # A server that does not answer here, or no longer lets the scanner finish rows, fails the save:
        # the scan stays kept (with the server in early_rows) and is tried again at the next start.
        finisher = row_finisher(base_url, key)
        if finisher is None:
            raise RuntimeError("its row of this scan may still wait for its 3D model, and the server no longer "
                               "lets the scanner finish rows (apply supabase/migrations/"
                               "20261208000001_finish_scan_artifact.sql there); the scan stays kept until it can")
        finish_row(name, base_url, finisher, artifact_id, model_url, task_id, stored_models)
    early_rows.discard(base_url)
    if existed:
        # An earlier attempt of this scan stored the row (its answer was lost, or the scan was sent again
        # from the outbox).
        return "already there, an earlier attempt saved it"
    return saved_text(len(photo_urls), row, model_url, missing)


def finish_row(name, base_url, finisher, artifact_id, model_url, task_id, stored_models):
    """finisher.finish() of a row saved before its model: (whether it changed the row, the model link the
    row got). A link the server does not take (a model stored in another bucket, see
    SUPABASE_MODEL_BUCKET_NAME) leaves the row without the model, with the Tripo task: the app can
    still fetch the model from there."""
    try:
        return finisher.finish(artifact_id, model_url, task_id), model_url
    except ModelLinkRefused as exc:
        print(f"  {name}: WARNING: {exc}: the row is saved without its 3D model (the app can fetch it from "
              "the Tripo task).")
        stored_models.pop(base_url, None)  # of no use for this server's rows
        return finisher.finish(artifact_id, None, task_id), None


OPTIONAL_COLUMNS = ("photo_urls", "length_mm", "width_mm", "height_mm", "tripo_task_id")


def unanalyzed_info(scan_id):
    """Artifact fields for a scan that Gemini could not analyze."""
    return {"name": f"Scan {scan_id[:15]} (not analyzed)", "type": "Unknown", "material": "Unknown",
            "era": "Unknown", "purpose": "Unknown", "condition": "Not analyzed", "crack_percentage": 0.0}


SCANS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scans")
SAVE_RAW = (os.getenv("SCAN_SAVE_RAW") or "1").strip().lower() not in ("0", "false", "no", "off")


def _min_free_bytes():
    try:
        return int(float(os.getenv("SCAN_RAW_MIN_FREE_GB") or 2) * 1024 ** 3)
    except ValueError:
        return 2 * 1024 ** 3


def raw_space_ok(path=None):
    """False when the disk holding the scans has less than SCAN_RAW_MIN_FREE_GB (default 2) free: the
    raw copy is only a debug aid, and the same SD card holds the database and the storage of the Pi."""
    path = path or SCANS_DIR
    while path and not os.path.exists(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    try:
        return shutil.disk_usage(path).free >= _min_free_bytes()
    except OSError:
        return True


def raw_skipped_line():
    return (f"  Raw photos NOT saved: less than {_min_free_bytes() / 1024 ** 3:g} GB free on the disk "
            "(SCAN_RAW_MIN_FREE_GB). Free some space: delete old folders in scans/.")


def save_raw_shots(shots, folder):
    """view_<i>.jpg (13 MP) and view_<i>.npz (depth mm, intrinsics, up) in folder/raw. Nothing is
    written when the disk is nearly full (see raw_space_ok)."""
    import numpy as np
    if not raw_space_ok(folder):
        print(raw_skipped_line())
        return False
    raw = os.path.join(folder, "raw")
    os.makedirs(raw, exist_ok=True)
    for i, shot in enumerate(shots):
        with open(os.path.join(raw, f"view_{i}.jpg"), "wb") as f:
            f.write(shot.jpeg)
        np.savez_compressed(os.path.join(raw, f"view_{i}.npz"), depth=shot.depth, K=shot.intrinsics, up=shot.up)
    return True


# A scan stays on the Pi's disk until a server has its artifact row: scans/outbox/<scan id>/ holds
# scan.json (the artifact's fields and id, the Tripo task, the models already stored, the servers whose
# row went in before its model: early_rows), analyzed.jpg, angle_<degrees>.jpg and, once Tripo delivered
# it, model.glb. It is written before the uploads start and removed when a server has the finished row
# (with the model, or for good without one) and no server has a row of it still waiting for its model,
# so a failed save, Ctrl+C or a power cut leaves the scan there. The scanner sends what it finds at its next start (start_outbox_sender); --send-outbox sends it
# at once.
OUTBOX_DIR = os.path.join(SCANS_DIR, "outbox")


def write_file(path, data):
    """Writes data to path through a temporary file and waits until it is on the disk: after a power
    cut the file is there completely or not at all."""
    temporary = path + ".tmp"
    with open(temporary, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporary, path)


def lock_folder(folder):
    """An open descriptor that holds the lock of folder/.lock, or None when another holder has it (a
    scanner still saving that scan) or the folder is gone. Closing it, or the end of the process
    (also a crash or a power cut), releases the lock."""
    try:
        fd = os.open(os.path.join(folder, ".lock"), os.O_RDWR | os.O_CREAT, 0o644)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


class OutboxEntry:
    """This scanner's copy of one scan in the outbox (OUTBOX_DIR) while it saves the scan. It holds the
    scan's lock, so send_outbox() (at the same time, or in another process) leaves the scan alone."""

    def __init__(self, scan_id, state, files):
        """Writes files ({name: bytes}) and scan.json (state); the folder appears complete or not at all."""
        self.folder = os.path.join(OUTBOX_DIR, scan_id)
        self.state = dict(state)
        self.lock = threading.Lock()
        part = self.folder + ".part"  # send_outbox() skips folders that are still being written
        shutil.rmtree(part, ignore_errors=True)
        os.makedirs(part)
        self.fd = os.open(os.path.join(part, ".lock"), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX)
            for name, data in files.items():
                write_file(os.path.join(part, name), data)
            write_file(os.path.join(part, "scan.json"), self.state_json())
            os.rename(part, self.folder)
        except BaseException:
            os.close(self.fd)
            shutil.rmtree(part, ignore_errors=True)
            raise

    def state_json(self):
        return json.dumps(self.state, indent=1, ensure_ascii=False, default=str).encode("utf-8")

    def update(self, glb=None, **fields):
        """Adds the 3D model and changed fields (tripo_task_id, models) to the kept scan. A disk error is
        reported, not raised: it must not stop the scan or the Tripo download."""
        with self.lock:
            if self.fd is None:
                return
            try:
                if glb is not None:
                    write_file(os.path.join(self.folder, "model.glb"), glb)
                    fields["model"] = "model.glb"
                self.state.update(fields)
                write_file(os.path.join(self.folder, "scan.json"), self.state_json())
            except OSError as exc:
                print(f"  WARNING: the copy of the scan in {self.folder} could not be updated: {exc}")

    def close(self, saved):
        """saved: a server has the artifact row, so the copy goes. Else it stays for send_outbox()."""
        with self.lock:
            if self.fd is None:
                return
            if saved:
                shutil.rmtree(self.folder, ignore_errors=True)
            os.close(self.fd)
            self.fd = None


def kept_scans():
    """The scan ids in the outbox, oldest first."""
    try:
        names = os.listdir(OUTBOX_DIR)
    except OSError:  # no outbox yet
        return []
    return sorted(name for name in names
                  if not name.endswith(".part") and os.path.isfile(os.path.join(OUTBOX_DIR, name, "scan.json")))


def send_kept_scan(folder, targets):
    """One scan from the outbox to every server of targets. True when a server has its row now and no
    server has a row of it still waiting for its 3D model (early_rows in scan.json)."""
    try:
        with open(os.path.join(folder, "scan.json"), encoding="utf-8") as f:
            state = json.load(f)
        files = {}
        for name in ["analyzed.jpg", *state["photos"], *([state["model"]] if state.get("model") else [])]:
            with open(os.path.join(folder, name), "rb") as f:
                files[name] = f.read()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"    It cannot be read ({exc}); it stays in {folder}.")
        return False
    glb = files.get(state.get("model"))
    photos = [files[name] for name in state["photos"]]
    models = dict(state.get("models") or {})
    # Rows of servers that are no longer configured cannot be finished from here.
    configured = {base_url for _, base_url, _ in servers()}
    early = EarlyRows(url for url in state.get("early_rows") or [] if url in configured)
    smaller, saved = {}, False
    for name, base_url, key in targets:
        try:
            line = save_to_server(name, base_url, key, state["scan_id"], state["artifact_id"], files["analyzed.jpg"],
                                  photos, model_for_server(name, glb, smaller), state.get("tripo_task_id"),
                                  state["info"], state.get("extra"), step=state.get("step"), stored_models=models,
                                  early_rows=early)
            print(f"    {name}: saved ({line}).")
            saved = True
        except Exception as exc:  # the other server may still take it
            print(f"    {name}: ERROR: {exc}")
    waiting = [name for name, base_url, _ in servers() if base_url in early]
    if saved and waiting:
        print(f"    On {', '.join(waiting)} the find is in the app WITHOUT its 3D model: it is added at the next start.")
    done = saved and not waiting
    if not done and (models != (state.get("models") or {}) or early.urls() != sorted(state.get("early_rows") or [])):
        state["models"] = models  # a model stored now is not uploaded again next time
        state["early_rows"] = early.urls()
        try:
            write_file(os.path.join(folder, "scan.json"), json.dumps(state, indent=1, ensure_ascii=False).encode("utf-8"))
        except OSError:
            pass
    return done


def send_outbox():
    """Sends the scans kept in the outbox (OUTBOX_DIR) to every server that answers. A scan leaves the
    outbox as soon as a server has its row (server/replicate.py copies it to the other one). Files and
    a row that an earlier attempt stored count as saved (same paths, same artifact id), so nothing is
    saved twice. Scans that a running scanner is still saving are left alone. Returns how many scans
    still wait."""
    locks = {}
    for name in kept_scans():
        folder = os.path.join(OUTBOX_DIR, name)
        fd = lock_folder(folder)
        if fd is None:
            continue
        if os.path.isfile(os.path.join(folder, "scan.json")):
            locks[name] = fd
        else:  # saved and removed by its scanner meanwhile: only the lock file is left
            os.close(fd)
            shutil.rmtree(folder, ignore_errors=True)
    if not locks:
        return 0
    try:
        print(f"\nOutbox: {len(locks)} scan(s) not saved on any server yet (scans/outbox), sending...")
        targets = [target for target in servers() if probe_server(Server("primary", target[1], target[2]))]
        if not targets:
            print("Outbox: no server answers; the scans stay on the Pi.")
            return len(locks)
        waiting = 0
        for name in locks:
            folder = os.path.join(OUTBOX_DIR, name)
            print(f"  Scan {name}:")
            if send_kept_scan(folder, targets):
                shutil.rmtree(folder, ignore_errors=True)
            else:
                waiting += 1
        print(f"Outbox: {len(locks) - waiting} saved, {waiting} still waiting.")
        return waiting
    finally:
        for fd in locks.values():
            os.close(fd)


def start_outbox_sender():
    """Sends the kept scans in a separate process (turntable_scan.py --send-outbox). The scanner is
    ready at once (the uploads may take minutes), and a program that runs the scanner and watches what
    it saves never sees the kept scans: server/tests/scan_harness.py reports every artifact row the
    scanner process writes, and the live tests then delete those rows."""
    if not kept_scans():
        return
    print("\nOutbox: scans that no server took are kept in scans/outbox; they are sent in the background.")
    try:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "--send-outbox"], stdin=subprocess.DEVNULL)
    except OSError as exc:
        print(f"Outbox: sending failed to start ({exc}); send them with: ./venv/bin/python turntable_scan.py --send-outbox")


def send_outbox_command():
    """turntable_scan.py --send-outbox: sends the kept scans now, also while a scanner runs (the scans it
    is saving itself are left to it). Returns the exit code: 1 when scans still wait for a server."""
    waiting = send_outbox()
    left = len(kept_scans())
    if left:
        print(f"Outbox: {left} scan(s) left in {OUTBOX_DIR}" + ("." if waiting else " (a running scanner is saving them)."))
    else:
        print("Outbox: empty, every scan is saved.")
    return 1 if waiting else 0


# Whole scan (photos, cut-outs, cracks, Gemini, 3D model, saving) in at most this many seconds.
SCAN_TIME_LIMIT = float(os.getenv("SCAN_TIME_LIMIT") or 240)
ANALYSIS_WORKERS = 2          # background removal of the views during the capture (run_scan)
TRIPO_UPLOAD_HEAD_START = 120  # seconds Gemini waits for the Tripo upload at most (UplinkGate)

# How the last scan ended, in a line under the status until the next scan starts: READY alone cannot tell
# a saved scan from a failed one. Colours are RGB, as CameraView.set_info takes them.
RESULT_LINE = "9-result"
RESULT_OK, RESULT_WARN, RESULT_BAD, RESULT_WAIT = (140, 255, 140), (255, 210, 90), (255, 120, 120), (190, 190, 190)
_last_scan = {"number": 0, "over": 0, "model": None}  # over: the last scan that has returned;
_last_scan_lock = threading.Lock()                     # model: (number, preview, caption) of its 3D model
# After a scan the window shows its 3D model turning (camera_view.CameraView.show_model).
MODEL_PREVIEW = (os.getenv("SCAN_MODEL_PREVIEW") or "1").strip().lower() not in ("0", "false", "no", "off")


def new_scan_number(view):
    """Number of the scan that starts now. The previous scan's result and artifact lines go, and its 3D
    model: one that arrived between the key press (main() hides the model) and this point must not stay."""
    with _last_scan_lock:
        _last_scan["number"] += 1
        _last_scan["model"] = None  # a late model of the previous scan must not cover this one
        view.set_info(RESULT_LINE, "")
        view.set_info("2-artifact", "")
        view.hide_model()
        return _last_scan["number"]


def show_result(view, number, line):
    """Result line of scan ``number``: ``line()`` gives its (text, colour). It runs under the lock, so a
    late save of an older scan leaves a newer scan's line alone, and of two saves that end together the
    one that writes last also sees the other's result."""
    with _last_scan_lock:
        if number == _last_scan["number"]:
            try:
                view.set_info(RESULT_LINE, *line())
            except Exception as exc:  # only a screen line: it must not fail a save or keep a saved scan
                print(f"  (the result line could not be shown: {exc})")


def model_caption(height_m):
    """Top line of the model view: with the height the OAK-D measured, if it did."""
    return f"{MODEL_CAPTION}, {height_m * 1000:.0f} mm tall" if height_m else MODEL_CAPTION


def offer_model(view, number, glb, caption):
    """The Tripo thread of scan ``number``, once the saves have its model: the turning model for the
    window, shown when the scan is over (now, or later by scan_over()), unless a newer scan has started."""
    if not (MODEL_PREVIEW and glb and view.window_open) or number != _last_scan["number"]:
        return  # (a newer scan: checked again below, under the lock)
    preview = model_preview.load(glb)  # about a second on the Pi; None (and a printed reason) if it cannot be shown
    if preview is None:
        return
    with _last_scan_lock:
        if number != _last_scan["number"]:
            return  # a newer scan has the window
        if _last_scan["over"] == number:
            view.show_model(preview, caption)
        else:
            _last_scan["model"] = (number, preview, caption)  # scan_over() shows it


def scan_over(view, number):
    """Scan ``number`` has returned (the scanner is ready again): its model is shown if it is there (once:
    it is taken out of _last_scan)."""
    with _last_scan_lock:
        _last_scan["over"] = number
        held, _last_scan["model"] = _last_scan["model"], None
        if held is not None and held[0] == number:
            view.show_model(held[1], held[2])


def saved_line(targets, saved_at, has_model):
    """(text, colour) of the result line from the servers that have the scan so far. saved_at: the
    seconds after the press when each server took it (None: not yet); has_model: whether that server's
    row got the 3D model (Tripo can deliver it and one server still fail to store it)."""
    saved = [(target[0], at, model) for target, at, model in zip(targets, saved_at, has_model) if at is not None]
    place = "all servers" if len(saved) == len(targets) > 1 else ", ".join(name for name, _, _ in saved)
    missing = [name for name, _, model in saved if not model]
    if len(missing) == len(saved):
        return f"Last scan saved WITHOUT its 3D model on {place}", RESULT_WARN
    if missing:
        return f"Last scan saved; no 3D model on {', '.join(missing)}", RESULT_WARN
    return f"Last scan saved on {place} ({max(at for _, at, _ in saved):.0f} s)", RESULT_OK


def scan(table, view, camera=None):
    """One scan. Tripo starts as soon as the photos are ready; DeepCrack, Gemini and the photo uploads
    run while it generates. Right after Gemini the find goes to the app (the artifact row, status
    'processing'), and the row gets its 3D model when Tripo delivers it (save_to_server). If Tripo is
    not done within the time limit the scan returns (the next one can start) and the model is added in
    the background. Until a server has the finished row (and no server a row of it still waiting for its
    model), the scan is kept in the outbox (OutboxEntry)."""
    started = time.monotonic()
    number = new_scan_number(view)
    # Each view's background removal (~2.5 s) runs while the table turns to the next one: the
    # photos are ready ~15 s sooner. Two workers: the camera and the turntable need a core too.
    analysis = ThreadPoolExecutor(max_workers=ANALYSIS_WORKERS)
    pending = {}
    # the second edge pass in every view: Tripo's views need it, and the size from the outlines
    # (turntable_axis) is measured in all of them (a backdrop strip left in an unsharpened view made
    # a round jar 105 x 96 mm)
    sharp = set(range(SCAN_STEPS))

    def on_shot(i, shot):
        if not isinstance(shot, (bytes, bytearray)):
            pending[i] = analysis.submit(scan_views.analyze_shot, shot, i, i in sharp)

    try:
        shots = capture_turn(table, view, camera, on_shot=on_shot)
    except BaseException:
        analysis.shutdown(wait=False, cancel_futures=True)
        raise
    scan_id = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    artifact_id = str(uuid.uuid4())  # the same id on every server
    if shots and not isinstance(shots[0], (bytes, bytearray)):
        print("\n[1.5/5] Background removal and measuring with depth...")
        view.set_status("Removing background, measuring...")
    print(f"  [{time.monotonic() - started:.0f} s] capture done")
    if shots and not isinstance(shots[0], (bytes, bytearray)) and SAVE_RAW:
        # the original photos and depth maps stay on the Pi: scan_accuracy.py --shots checks the model
        # against exactly the data it was made from
        if raw_space_ok():
            threading.Thread(target=save_raw_shots, args=(shots, os.path.join(SCANS_DIR, scan_id)), daemon=True).start()
            print(f"  Raw photos and depth: scans/{scan_id}/raw")
        else:
            print(raw_skipped_line())
    try:
        analyzed = [pending[i].result() for i in range(len(shots))] if len(pending) == len(shots) else None
    finally:
        analysis.shutdown(wait=False, cancel_futures=True)
    tripo_indexes = set(tripo_views(list(range(len(shots)))).values())
    views = scan_views.prepare(shots, analyzed=analyzed, tripo_indexes=tripo_indexes)
    photos = views.photos
    print(f"  [{time.monotonic() - started:.0f} s] photos ready, starting Tripo")

    model = {"glb": None, "task_id": None, "progress": 0}
    model_ready = threading.Event()
    tripo_uploaded = threading.Event()  # the Gemini photo waits for the Tripo views (UplinkGate)
    kept = {"entry": None}  # this scan's copy in the outbox, once written
    kept_lock = threading.Lock()

    def progress(value, status):
        model["progress"] = value

    def task_created(task_id):
        # The paid task goes into the kept copy at once: the app can fetch its model even if the scanner
        # stops before Tripo delivers.
        with kept_lock:
            model["task_id"] = task_id
            if kept["entry"] is not None:
                kept["entry"].update(tripo_task_id=task_id)

    def tripo():
        try:
            glb, task_id = make_3d_model(tripo_views(views.tripo), on_progress=progress, on_task=task_created,
                                         on_uploaded=tripo_uploaded.set)
            if glb is not None and views.height_m:
                try:
                    glb, factor = scale_glb_to_height(glb, views.height_m)
                    print(f"  Model scaled to real size: height {views.height_m * 1000:.0f} mm (x{factor:.3f}).")
                except ValueError as exc:
                    print(f"  Model scale unchanged: {exc}")
            model.update(glb=glb, task_id=task_id or model["task_id"])
            if glb is not None and SAVE_RAW and os.path.isdir(os.path.join(SCANS_DIR, scan_id)):
                with open(os.path.join(SCANS_DIR, scan_id, "model.glb"), "wb") as f:
                    f.write(glb)
            if glb is not None:
                print(f"  [{time.monotonic() - started:.0f} s] 3D model downloaded")
        finally:
            tripo_uploaded.set()
            model_ready.set()
        offer_model(view, number, model["glb"], model_caption(views.height_m))  # after the saves got it

    threading.Thread(target=tripo, daemon=True).start()  # prints [3.5/5]

    view.set_status("Crack detection (DeepCrack), 3D model in progress...")
    if views.crack_real_size:  # prints [2/5]
        analyzed = pipeline.analyze_cracks_with_ml(views.crack_input, real_size=views.crack_real_size,
                                                   size=scan_views.CRACK_SIZE)
    else:
        analyzed = pipeline.analyze_cracks_with_ml(views.crack_input)
    view.set_status("Artifact analysis (Gemini), 3D model in progress...")
    view.set_info("2-artifact", "Artifact condition (Gemini): analyzing...", (190, 190, 190))
    # The Tripo views go first: the model is what the scan waits for longest, and a shared slow upload
    # made both time out. On a normal network this wait is a second or two.
    if not tripo_uploaded.wait(TRIPO_UPLOAD_HEAD_START):
        print(f"  The Tripo upload takes more than {TRIPO_UPLOAD_HEAD_START:.0f} s: Gemini starts anyway.")
    try:
        with UPLINK.urgent():
            info = pipeline.analyze_artifact_with_gemini(views.gemini_input, views.gemini_note())  # prints [4/5]
        view.set_info("2-artifact", condition_line(info), (140, 255, 140))
    except Exception as exc:
        # Gemini stayed busy on every model: the photos and the model must not be lost. The artifact
        # is saved without a description, named "Scan <id> (not analyzed)" (its status still follows the
        # 3D model, like any scan); edit the details later in the app.
        info = unanalyzed_info(scan_id)
        print(f"  Gemini unavailable ({str(exc)[:160]}).\n"
              f"  The scan is saved without a description, named '{info['name']}'.")
        view.set_info("2-artifact", "Artifact condition (Gemini): not analyzed, scan still saved", (255, 210, 90))
    print(f"  {condition_line(info)}")
    print(f"\n[5/5] Saving: {info.get('name', '?')} (photos upload while Tripo builds the model)")
    extra = views.row_fields()
    names = [angle_name(i) for i in range(len(photos))]
    with kept_lock:
        try:
            kept["entry"] = OutboxEntry(scan_id, {
                "scan_id": scan_id, "artifact_id": artifact_id, "info": info, "extra": extra, "step": STEP_DEGREES if photo_angles(SCAN_STEPS) == [i * STEP_DEGREES for i in range(SCAN_STEPS)] else None,
                "photos": names, "tripo_task_id": model["task_id"], "model": None, "models": {},
            }, dict(zip(names, photos), **{"analyzed.jpg": analyzed}))
        except OSError as exc:
            print(f"  WARNING: the scan could not be kept on the Pi ({exc}): if no server takes it, it is lost.")
    entry = kept["entry"]

    smaller = {}
    smaller_lock = threading.Lock()

    returned = threading.Event()  # set when scan() has returned: the window belongs to the next scan then

    def model_for(name):
        def wait():
            wait_for_model(model_ready, model, view, returned)
            with smaller_lock:
                return model_for_server(name, model["glb"], smaller), model["task_id"]
        return ModelWait(model_ready, model, wait)

    targets = servers()
    results = [None] * len(targets)
    saved_at = [None] * len(targets)  # seconds after the press when each server took the scan
    has_model = [False] * len(targets)  # whether that server's row got the 3D model
    in_app_at = [None] * len(targets)  # seconds after the press when each server had the row before its model
    stored_models = {}  # {server: model link}: another attempt does not upload the model again
    # the servers whose row may still wait for its model: the kept copy records them at once
    early_rows = EarlyRows(on_change=None if entry is None else lambda urls: entry.update(early_rows=urls))

    def result_line(done=False):
        # (text, colour) of this scan's line under READY. done: no save is running any more.
        if any(at is not None for at in saved_at):
            text, color = saved_line(targets, saved_at, has_model)
            # a server whose save failed while its row may already be there (early_rows: also when the answer to
            # that row was lost): the find is there without its model, and the kept scan finishes it
            waiting = [target[0] for target, result in zip(targets, results)
                       if result is False and target[1] in early_rows]
            if waiting:
                return (f"{text}; {', '.join(waiting)}: 3D model "
                        + ("added at the next start" if entry is not None else "missing"), RESULT_WARN)
            return text, color
        in_app = [(target[0], at) for target, at in zip(targets, in_app_at) if at is not None]
        if in_app:
            where = "all servers" if len(in_app) == len(targets) > 1 else ", ".join(name for name, _ in in_app)
            if not (done or all(result is not None for result in results)):
                return (f"Last scan in the app ({where}, {min(at for _, at in in_app):.0f} s); 3D model in progress",
                        RESULT_OK)
            return (f"Last scan in the app ({where}) WITHOUT its 3D model"
                    + (": it is added at the next start" if entry is not None else ""), RESULT_WARN)
        if done or all(result is not None for result in results):
            return "Last scan NOT saved on a server" + (": kept on the Pi" if entry is not None else ""), RESULT_BAD
        if model_ready.is_set():
            return "Last scan: still being saved (see the terminal)", RESULT_WAIT
        return "Last scan: the find is added when its 3D model is ready", RESULT_WAIT

    def in_app(i, name):
        # on_row of save_to_server: the server has the row before its model, so the find is in the app.
        def mark():
            in_app_at[i] = time.monotonic() - started
            print(f"  [{in_app_at[i]:.0f} s] {name}: the find is in the app now; its 3D model follows.", flush=True)
            show_result(view, number, result_line)
        return mark

    def save(i, name, base_url, key):
        try:
            line = save_to_server(name, base_url, key, scan_id, artifact_id, analyzed, photos, model_for(name),
                                  None, info, extra, stored_models=stored_models, on_row=in_app(i, name),
                                  early_rows=early_rows)
        except Exception as exc:  # the other server still gets its copy
            print(f"  {name}: ERROR: {exc}")
            results[i] = False
            return
        seconds = time.monotonic() - started
        has_model[i] = bool(stored_models.get(base_url))
        saved_at[i] = seconds
        results[i] = True
        print(f"  {name}: saved ({line}).")
        if seconds > SCAN_TIME_LIMIT:  # saved after the scan returned (Tripo was late)
            print(f"\nSUCCESS! {name}: artifact saved {'with its 3D model' if has_model[i] else 'WITHOUT a 3D model'} "
                  f"after {seconds:.0f} s.", flush=True)
            show_result(view, number, result_line)

    def finish():
        # After the saves: the kept copy goes once a server has the scan and no server has a row of it
        # still waiting for its model. Else it also gets the paid model and stays in the outbox for
        # send_outbox().
        for thread in threads:
            thread.join()
        if returned.is_set():  # the scan ended before its saves: their outcome replaces the waiting line
            show_result(view, number, lambda: result_line(done=True))
        saved = any(results) and not early_rows.urls()
        if entry is not None:
            if not saved:
                model_ready.wait()
                entry.update(glb=model["glb"], tripo_task_id=model["task_id"], models=stored_models)
            entry.close(saved)

    threads = [threading.Thread(target=save, args=(i, *target), daemon=True) for i, target in enumerate(targets)]
    for thread in threads:
        thread.start()
    job = threading.Thread(target=finish, daemon=True)
    job.start()
    deadline = started + SCAN_TIME_LIMIT
    # The scan is done once the servers on this network (the Pi) have it: a copy over a slow internet
    # link (the cloud) goes on in the background and must not hold the next scan. Without a local
    # server every server counts.
    near = [i for i, target in enumerate(targets) if on_this_network(target[1])] or list(range(len(threads)))
    local = [threads[i] for i in near]
    for thread in local:
        thread.join(max(0.0, deadline - time.monotonic()))
    seconds = time.monotonic() - started
    if any(thread.is_alive() for thread in threads):
        if not any(thread.is_alive() for thread in local):
            # The Pi has the scan (with its model or the reason why not): only the far copy is left.
            returned.set()
            if any(results[i] for i in near):
                where = ", ".join(targets[i][0] for i in near if results[i])
                print(f"\nSUCCESS! Scan saved on {where} {'with its 3D model' if any(has_model[i] for i in near) else 'WITHOUT a 3D model'} "
                      f"in {seconds:.0f} s ({seconds / 60:.1f} min). The copy for the other server goes on in the "
                      "background. You can scan the next one.")
            else:
                print(f"\nNot saved on {targets[near[0]][0]} (see the error above), {seconds:.0f} s; the other "
                      "server is still being tried in the background. You can scan the next one.")
            show_result(view, number, result_line)
            LATE_SAVES.append(job)
            return
        # First: once returned is set, finish() writes the line when the last save ends, so the line
        # below cannot be the last word on a scan whose saves end right now.
        returned.set()
        if model_ready.is_set():
            # Tripo delivered: a slow server is still taking its copy (another one may have it already).
            print(f"\nThe scan is still being saved ({seconds:.0f} s): the rest is done in the background. "
                  "You can scan the next one.")
        elif any(at is not None for at in in_app_at):
            print(f"\nThe 3D model is still being built ({model['progress']}%, {seconds:.0f} s): the find is already in "
                  "the app, its 3D model is added to it automatically. You can scan the next one.")
        else:
            # A server that does not let the scanner finish rows (row_finisher) gets the row together with
            # the model: the photos are uploaded, the row follows as soon as Tripo delivers.
            print(f"\nThe 3D model is still being built ({model['progress']}%, {seconds:.0f} s): the photos are on the servers, the artifact "
                  "will be added together with the model automatically. You can scan the next one.")
        show_result(view, number, result_line)
        LATE_SAVES.append(job)
        return
    if any(results) or model_ready.is_set():
        job.join()  # quick: the kept copy is removed, or gets the model
    else:
        LATE_SAVES.append(job)  # the kept copy gets the model when Tripo delivers it
    show_result(view, number, lambda: result_line(done=True))
    if all(results):
        print(f"\nSUCCESS! Scan saved on all servers in {seconds:.0f} s ({seconds / 60:.1f} min).")
    elif any(results):
        where = ", ".join(target[0] for target, result in zip(targets, results) if result)
        print(f"\nScan saved on {where} only (the other server: see its error above), {seconds:.0f} s.")
        waiting = [target[0] for target in targets if target[1] in early_rows]
        if waiting:
            print(f"On {', '.join(waiting)} the find may already be in the app WITHOUT its 3D model: "
                  + (f"the scan stays in scans/outbox/{scan_id} and finishes that row at the next start."
                     if entry is not None else "it could not be kept on the Pi (see the warning above), so that "
                     "row keeps waiting; the app can still fetch the model from the Tripo task."))
    else:
        print(f"\nScan not saved on any server ({seconds:.0f} s).")
        if entry is None:
            print("It could not be kept on the Pi either (see the warning above): this scan is lost.")
        else:
            print(f"It is kept on this Pi in scans/outbox/{scan_id}"
                  + ("" if model_ready.is_set() else " (the 3D model is added when Tripo delivers it)")
                  + ". It is saved at the next start of the scanner, or now with:\n"
                  "    ./venv/bin/python turntable_scan.py --send-outbox")


def wait_for_model(model_ready, model, view, returned):
    """Waits for the Tripo model. The window shows the progress only while scan() is still running:
    a save that is late must not overwrite READY or the next scan's messages."""
    while not model_ready.wait(1.0):
        if not returned.is_set():
            view.set_status(f"3D model (Tripo): {model['progress']}%")


def condition_line(info):
    """The artifact's condition from the Gemini answer, for the window and the terminal."""
    try:
        crack_text = f", cracks {float(info.get('crack_percentage')):.1f} %"
    except (TypeError, ValueError):
        crack_text = ""
    return f"Artifact: {info.get('name', '?')}: condition {info.get('condition', '?')}{crack_text}"


LATE_SAVES = []  # saves still waiting for a Tripo model; main() waits for them before quitting


class KeyReader:
    """Single key presses without ENTER. The terminal stays in that mode for the whole session (keys
    typed early are not lost); keys pressed during a scan are dropped (an extra ENTER/R starts no second scan).
    Without a terminal, stdin gives one command per line and its end quits (piped commands). A stdin that
    is empty from the start, unreadable or missing (systemd, cron @reboot, nohup, '< /dev/null') means
    there is no keyboard: the start button and the camera window still work."""

    def __init__(self):
        self.closed = False  # nothing more comes from stdin
        self.lines = 0  # command lines read from a stdin that is not a terminal
        self.saved = None
        try:
            self.fd = sys.stdin.fileno() if sys.stdin.isatty() else None
        except (AttributeError, OSError, ValueError):  # no stdin at all (None) or not a real file
            self.fd = None
            self.no_keyboard()

    def no_keyboard(self):
        self.closed = True
        print("No keyboard input (no terminal): the start button or the camera window starts a scan.", flush=True)

    def __enter__(self):
        if self.fd is not None:
            self.saved = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)
        return self

    def __exit__(self, *exc):
        if self.saved is not None:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)

    def drop_pending(self):
        if self.fd is not None:
            termios.tcflush(self.fd, termios.TCIFLUSH)

    def poll(self):
        """'r' (ENTER or R) or 'q' (Q, Esc, end of piped commands) when such a key is waiting, else None."""
        if self.closed:
            return None
        try:
            ready, _, _ = select.select([sys.stdin], [], [], 0)
            if not ready:
                return None
            if self.fd is None:  # not a terminal (piped input): one line per command
                line = sys.stdin.readline()
            else:
                keys = os.read(self.fd, 16).decode("utf-8", "ignore").lower()
        except (OSError, ValueError):  # unreadable (nohup) or closed stdin: no keyboard from now on
            if self.fd is None:
                self.no_keyboard()
            else:
                self.closed = True  # the terminal is gone (nothing is printed to it)
            return None
        if self.fd is None:
            if line:
                self.lines += 1
                return "q" if line.strip().lower() == "q" else "r"
            # The end of the input. After piped commands it quits; an input that was empty from the start
            # only means there is no keyboard.
            if self.lines:
                self.closed = True
                return "q"
            self.no_keyboard()
            return None
        if not keys:  # the terminal is gone
            self.closed = True
        for i, key in enumerate(keys):
            if key == "\x1b":
                # Arrow keys, F-keys, PageUp... send ESC plus more characters ("\x1b[A"): they are no
                # command. Only a bare Esc quits (no more characters follow within a moment).
                if keys[i + 1:] or self.more_keys_follow():
                    return None
                return "q"
            if key in ("\n", "\r", "r", "к"):  # ENTER or R (also R with the Russian keyboard layout)
                return "r"
            if key in ("q", "й"):
                return "q"
        return None

    def more_keys_follow(self):
        """True (and the keys are discarded) when the rest of an escape sequence arrives right after ESC."""
        try:
            if select.select([sys.stdin], [], [], 0.03)[0]:
                os.read(self.fd, 16)
                return True
        except (OSError, ValueError):
            pass
        return False


READY = "Ready: ENTER, R or the button scans, Q quits"
PROMPT = "\nPut the artifact on the table and press ENTER, R or the start button to scan (Q to quit)..."


def run_scan(table, view, camera=None):
    try:
        scan(table, view, camera)
    except Exception as exc:  # one failed scan must not end the session
        print(f"\nScan error: {exc}")
        show_result(view, _last_scan["number"], lambda: ("Last scan FAILED: see the terminal", RESULT_BAD))
    finally:
        scan_over(view, _last_scan["number"])  # its 3D model is shown if Tripo has delivered it


def stop_on_signal(signum, frame):
    # A closing terminal often sends SIGHUP twice: a second signal must not cut the cleanup short
    # (turntable off). systemd still ends a stuck stop with SIGKILL.
    for name in ("SIGTERM", "SIGHUP"):
        number = getattr(signal, name, None)
        if number is not None:
            signal.signal(number, signal.SIG_IGN)
    raise KeyboardInterrupt  # the same clean shutdown as Ctrl+C: wait for the scan, stepper off, terminal restored


def install_stop_signals():
    """systemctl stop / kill (SIGTERM) and a closed SSH session (SIGHUP) end the scanner like Ctrl+C."""
    for name in ("SIGTERM", "SIGHUP"):
        number = getattr(signal, name, None)
        # A signal that was ignored at the start stays ignored: under nohup the scanner must survive a closed terminal.
        if number is not None and signal.getsignal(number) != signal.SIG_IGN:
            signal.signal(number, stop_on_signal)


def main():
    install_stop_signals()
    with Turntable() as table:
        print(f"Turntable: {table.port} ({table.hello})")
        print(f"Scan time limit: {SCAN_TIME_LIMIT:.0f} s (SCAN_TIME_LIMIT, read at start)")
        cap = open_camera()
        guide = scan_views.OakGuide(cap) if hasattr(cap, "shot") else None
        view = CameraView(cap, show=preview_wanted(), annotate=guide)
        if view.window_open:
            print("Camera window open: ENTER, R and Q work there too.")
        worker = None
        button = scan_button.open_button()
        try:
            # Scans that no server took before (scans/outbox), e.g. during a network outage. Only once the
            # turntable and the camera work: a service that restarts until they do starts no sender each time.
            start_outbox_sender()
            with KeyReader() as keys:
                print(PROMPT, flush=True)
                view.set_status(READY)
                while True:
                    view.update()  # live picture; also paces this loop (one camera frame)
                    if worker is not None:
                        if worker.is_alive():
                            continue  # keys pressed during a scan are dropped below
                        worker = None
                        keys.drop_pending()
                        view.drop_keys()
                        button.drop_pending()  # presses during the scan start nothing
                        print(PROMPT, flush=True)
                        view.set_status(READY)
                    key = view.poll_key() or keys.poll() or button.poll()
                    if key == "q":
                        break
                    if key == "r":
                        view.hide_model()  # a scan started from the terminal or the button: the camera picture
                        worker = threading.Thread(target=run_scan, args=(table, view, cap), daemon=True)
                        worker.start()
                    elif keys.closed and button.description is None and not view.window_open:
                        # Waiting would be useless: say so and stop (a systemd service with Restart= tries again).
                        raise RuntimeError("no keyboard (no terminal), no start button and no camera window: nothing "
                                           "can start a scan. Connect the start button (SCAN_BUTTON_GPIO, see "
                                           "scan_button.py) or start the scanner in a terminal")
        except KeyboardInterrupt:
            pass
        finally:
            # Every step on its own: an error in one (the camera window, a lost camera) must not leave
            # the stepper energised or the camera and the button open.
            try:
                if worker is not None and worker.is_alive():
                    print("\nWaiting for the scan to finish...")
                    while worker.is_alive():
                        view.update()
                if any(t.is_alive() for t in LATE_SAVES):
                    print("\nWaiting for the Tripo 3D model of the last scan (Ctrl+C: do not wait; the scan stays "
                          "in scans/outbox and is finished at the next start)...")
                    try:
                        while any(t.is_alive() for t in LATE_SAVES):
                            view.update()
                    except KeyboardInterrupt:
                        pass
            except Exception as exc:
                print(f"\nStopped waiting: {exc}")
            finally:
                for step in (button.close, view.close, cap.release, table.off):
                    try:
                        step()
                    except Exception:
                        pass
    print("\nDone.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--send-outbox"]:  # the kept scans only, no scan
        sys.exit(send_outbox_command())
    try:
        main()
    except RuntimeError as exc:  # turntable or camera missing / busy, nothing can start a scan: a clear message
        print(f"\nError: {exc}")
        sys.exit(1)
