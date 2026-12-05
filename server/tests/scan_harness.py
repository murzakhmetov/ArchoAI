"""Runs a scanner script (withbutton.py or withbutton_manual.py) for one scan, without hardware or
paid APIs, against the real ArchoAI server. Used by test_scan_pipeline.py.

Real: the script itself, the DeepCrack model and OpenCV, the Tripo client, the google-genai SDK,
supabase_models and the server on the Pi (database, storage, policies).
Fake: the camera (replays the photos in scripts/scripts/camera_test_photos), the ENTER presses, the
turntable (turntable_scan.py: rotations are only recorded; its start key comes from stdin),
and the Tripo and Gemini APIs (a local HTTP server). Requests to any other host are refused, so
nothing leaves the Pi.

    python scan_harness.py <path of the script>

Settings come from the environment (the test sets them): SUPABASE_URL, SUPABASE_KEY and
HARNESS_ARTIFACT_NAME (the name the fake Gemini gives the artifact). Prints one line
"HARNESS_ARTIFACT <id>" for every artifact row the script inserts with its own id (the test
deletes exactly those) and one line "HARNESS_RESULT {json}" at the end.
"""
import builtins
import json
import os
import pathlib
import runpy
import struct
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

script = pathlib.Path(sys.argv[1]).resolve()
scripts_dir = script.parent


def tiny_glb():
    """A valid GLB with one triangle, 1 unit tall (Y), so the real-scale step has something to scale."""
    vertices = struct.pack("<9f", -0.5, -0.5, 0, 0.5, -0.5, 0, 0, 0.5, 0)
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                          "min": [-0.5, -0.5, 0], "max": [0.5, 0.5, 0]}],
           "bufferViews": [{"buffer": 0, "byteLength": len(vertices)}], "buffers": [{"byteLength": len(vertices)}]}
    body = json.dumps(doc).encode()
    body += b" " * (-len(body) % 4)
    chunks = struct.pack("<I4s", len(body), b"JSON") + body + struct.pack("<I4s", len(vertices), b"BIN\x00") + vertices
    return b"glTF" + struct.pack("<II", 2, 12 + len(chunks)) + chunks


GLB = tiny_glb()
TASK_ID = "task-e2e-" + os.environ["HARNESS_ARTIFACT_NAME"].split()[-1]
ANALYSIS = {"name": os.environ["HARNESS_ARTIFACT_NAME"], "type": "Domestic", "material": "Terracotta",
            "era": "Iron Age", "purpose": "Storage", "condition": "Fragmentary", "crack_percentage": 12.5}
calls = []
polls = {"n": 0}
busy = {"left": int(os.environ.get("HARNESS_GEMINI_BUSY") or 0)}  # first N Gemini calls answer 503


class FakeApis(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body, content_type="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        calls.append(["GET", self.path.split("?")[0]])
        if self.path.startswith("/v3/tasks/"):
            polls["n"] += 1
            if polls["n"] <= int(os.environ.get("HARNESS_TRIPO_POLLS") or 1):  # "running" this many times
                return self._send(200, {"code": 0, "data": {"task_id": TASK_ID, "status": "running", "progress": 40}})
            return self._send(200, {"code": 0, "data": {
                "task_id": TASK_ID, "status": "success", "progress": 100,
                "output": {"model_url": f"http://127.0.0.1:{PORT}/model.glb?signature=x"}}})
        if self.path.startswith("/model.glb"):
            return self._send(200, GLB, "model/gltf-binary")
        self._send(404, {})

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        calls.append(["POST", self.path.split("?")[0]])
        if self.path == "/v3/files":
            if b"\xff\xd8\xff" not in body and b"\x89PNG\r\n\x1a\n" not in body:  # Tripo takes JPEG and PNG
                return self._send(400, {"code": 2004, "message": "upload is not a JPEG or PNG"})
            calls.append(["UPLOAD", "png" if b"\x89PNG" in body else "jpeg"])
            return self._send(200, {"code": 0, "data": {"file_token": f"token-{len(calls)}"}})
        if self.path.startswith("/v3/generation/"):
            return self._send(200, {"code": 0, "data": {"task_id": TASK_ID}})
        if ":generateContent" in self.path:
            busy["left"] -= 1
            if busy["left"] >= 0:  # HARNESS_GEMINI_BUSY: answer like an overloaded Gemini
                return self._send(503, {"error": {"code": 503, "status": "UNAVAILABLE",
                                                  "message": "This model is currently experiencing high demand."}})
            text = "```json\n" + json.dumps(ANALYSIS) + "\n```"
            return self._send(200, {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}}]})
        self._send(404, {})


server = ThreadingHTTPServer(("127.0.0.1", 0), FakeApis)
PORT = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()

os.environ.update({
    "GEMINI_API_KEY": "fake-gemini-key",
    "GOOGLE_GEMINI_BASE_URL": f"http://127.0.0.1:{PORT}",
    "TRIPO_API_KEY": "tsk_fake_key",
    "TRIPO_BASE_URL": f"http://127.0.0.1:{PORT}/v3",
    "CAMERA_INDEX": "0",
    "UPLOAD_GLB_TO_SUPABASE": "true",
})

import requests  # noqa: E402  (after the environment is set)

allowed_hosts = {"127.0.0.1", "localhost", urlsplit(os.environ["SUPABASE_URL"]).hostname}
original_request = requests.sessions.Session.request


def local_only(self, method, url, *args, **kwargs):
    if urlsplit(url).hostname not in allowed_hosts:
        raise RuntimeError(f"scan harness: blocked a request to {urlsplit(url).hostname}")
    row = kwargs.get("json")
    if method.upper() == "POST" and urlsplit(url).path.endswith("/rest/v1/artifacts") and isinstance(row, dict) and row.get("id"):
        print(f"HARNESS_ARTIFACT {row['id']}", flush=True)  # test_scan_pipeline.py removes exactly these rows
    return original_request(self, method, url, *args, **kwargs)


requests.sessions.Session.request = local_only

import cv2  # noqa: E402

PHOTOS = sorted((scripts_dir / "camera_test_photos").glob("*.jpg"))
opened = []


class ReplayCamera:
    """Every 16 reads (15 warm-up frames + the photo) moves on to the next sample photo."""

    def __init__(self, index, *args):
        opened.append(index)
        self.reads = 0

    def isOpened(self):
        return True

    def read(self):
        self.reads += 1
        return True, cv2.imread(str(PHOTOS[((self.reads - 1) // 16) % len(PHOTOS)]))

    def grab(self):  # turntable_scan.py drops buffered frames with grab()
        return True

    def release(self):
        pass


cv2.VideoCapture = ReplayCamera

# turntable_scan.py: a fake turntable records every rotation instead of moving a motor.
rotations = []


class FakeTurntable:
    def __init__(self, *args, **kwargs):
        self.port, self.hello = "fake-port", "ARCHOAI-TURNTABLE 1 steps=200 (fake)"

    def command(self, text, wait=0):
        return self.hello if text == "PING" else "OK " + text

    def rotate(self, degrees):
        rotations.append(degrees)
        return f"OK ROT {degrees:g}"

    def off(self):
        return "OK OFF"

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


sys.path.insert(0, str(scripts_dir))
import turntable  # noqa: E402

turntable.Turntable = FakeTurntable

# turntable_scan.py: never the real OAK-D in a test. HARNESS_OAK=1 gives a fake one: a synthetic
# terracotta cylinder (70 mm wide, 100 mm tall, 300 mm away) on a green table, with its depth map.
import numpy as np  # noqa: E402
import oak_camera  # noqa: E402

FX = 466.0  # focal length at the depth size 640 x 480


def synthetic_view(width, height):
    image = np.full((height, width, 3), (205, 190, 180), np.uint8)
    image[:, :, 0] = np.linspace(170, 230, width, dtype=np.uint8)[None, :]
    s = width / 640
    cv2.ellipse(image, (width // 2, int(410 * s)), (int(330 * s), int(110 * s)), 0, 0, 360, (60, 190, 40), -1)
    half_w, top, bottom = int(54.5 * s), int(240 * s - 77.5 * s), int(240 * s + 77.5 * s)
    cv2.rectangle(image, (width // 2 - half_w, top), (width // 2 + half_w, bottom), (70, 110, 180), -1)
    cv2.line(image, (width // 2 - 20, top + 40), (width // 2 + 5, bottom - 30), (40, 60, 100), max(1, int(2 * s)))
    return image


def synthetic_depth():
    depth = np.zeros((480, 640), np.uint16)
    depth[240 - 77:240 + 78, 320 - 54:320 + 55] = 300
    return depth


class FakeOak:
    usb_speed = "SUPER"

    def __init__(self):
        self.intrinsics = np.array([[FX, 0, 320], [0, FX, 240], [0, 0, 1]])
        self.locked = []

    def isOpened(self):
        return True

    def read(self):
        return True, synthetic_view(1024, 768)

    def latest_depth(self):
        return synthetic_depth()

    def up(self):
        return np.array([0.0, -1.0, 0.0])

    def lock_exposure(self):
        self.locked.append("lock")
        return 0.4

    def unlock(self):
        self.locked.append("unlock")

    def shot(self):
        ok, jpeg = cv2.imencode(".jpg", synthetic_view(1600, 1200))
        return oak_camera.Shot(jpeg=jpeg.tobytes(), depth=synthetic_depth(), intrinsics=self.intrinsics.copy(),
                               up=self.up())

    def release(self):
        pass


if os.environ.get("HARNESS_OAK") == "1":
    oak_camera.oak_available = lambda: True
    oak_camera.OakCamera = FakeOak
else:
    oak_camera.oak_available = lambda: False

# withbutton.py: one ENTER starts a scan. withbutton_manual.py: one ENTER plus one per photo.
presses = {"left": 5 if "manual" in script.name else 1}


def press_enter(prompt=""):
    print(prompt)
    if presses["left"] == 0:
        raise KeyboardInterrupt  # the scripts end their loop on Ctrl+C
    presses["left"] -= 1
    return ""


builtins.input = press_enter
sys.path.insert(0, str(scripts_dir))
os.chdir(scripts_dir)
sys.argv = [str(script)]
runpy.run_path(str(script), run_name="__main__")
server.shutdown()
print("HARNESS_RESULT " + json.dumps({"camera_indexes": opened, "fake_api_calls": calls, "task_id": TASK_ID,
                                      "rotations": rotations}))
