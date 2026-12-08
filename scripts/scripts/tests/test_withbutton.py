"""withbutton.py and withbutton_manual.py (the webcam scanners) with two servers and a flaky network.

* failover-16: the server is picked again before every scan, so a server that went down after the
  start is not used for the next scan (and one that came back is used again).
* failover-11: a paid Tripo model that did not reach the server leaves its task id in the row, so
  the app can fetch the model from the task later.

Both scripts load torch, the DeepCrack weights and the Gemini client when imported: stand-ins take
their place. requests.get (the server probe) and requests.post are a fake network. No hardware,
network or paid API.

Run from scripts/scripts:  python -m pytest tests/test_withbutton.py -v
"""
import contextlib
import importlib
import io
import json
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests  # noqa: E402
from tripo_client import TripoError  # noqa: E402

PI = "http://pi.lan:54321"
CLOUD = "https://abcdefghijklmnopqrst.supabase.co"
ONE_SERVER = {"SUPABASE_URL": PI, "SUPABASE_KEY": "pi-key"}
TWO_SERVERS = dict(ONE_SERVER, SUPABASE_FALLBACK_URL=CLOUD, SUPABASE_FALLBACK_KEY="cloud-key")
SCRIPTS = ("withbutton", "withbutton_manual")
CAPTURE = {"withbutton": "capture_images_from_webcam", "withbutton_manual": "capture_images_manually"}
GEMINI_OK = {"name": "Terracotta vessel fragment", "type": "Domestic", "material": "Terracotta", "era": "Iron Age",
             "purpose": "Storage", "condition": "Fragmentary surface wear", "crack_percentage": 12.5}
TASK = "task-paid-123"
TRIPO_LINK = "https://tripo-data.example/model.glb?signature=expires-soon"


class FakeResponse:
    def __init__(self, status, payload=None):
        self.status_code = status
        self.text = "" if payload is None else json.dumps(payload)
        self.payload = payload

    def json(self):
        return self.payload


class Network:
    """The servers in `up` answer; every request to another one is refused. A row with a column in
    `missing` is refused like PostgREST does for a project without that column (its migration)."""

    def __init__(self, up, missing=()):
        self.up, self.missing = set(up), set(missing)
        self.uploads, self.rows, self.refused = [], [], []

    def base(self, url):
        return PI if url.startswith(PI) else CLOUD

    def get(self, url, headers=None, timeout=None, **kwargs):  # backend_select.probe_server
        if self.base(url) not in self.up:
            raise requests.ConnectionError(f"{self.base(url)}: connection refused")
        return FakeResponse(200, [])

    def post(self, url, headers=None, data=None, json=None, timeout=None):  # json: the name requests uses
        base = self.base(url)
        if base not in self.up:
            raise requests.ConnectionError(f"{base}: connection refused")
        if "/storage/v1/object/" in url:
            self.uploads.append(url)
            return FakeResponse(200, {"Key": url.split("/object/", 1)[1]})
        assert url == f"{base}/rest/v1/artifacts", url
        for column in self.missing & set(json):
            self.refused.append(json[column])
            return FakeResponse(400, {"code": "PGRST204", "details": None, "hint": None,
                                      "message": f"Could not find the '{column}' column of 'artifacts' in the schema cache"})
        self.rows.append((base, dict(json)))
        return FakeResponse(201)


def stub(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    return module


def load_pipeline(name, env, up):
    """withbutton.py or withbutton_manual.py, imported with stand-ins for torch, the DeepCrack model,
    python-dotenv and google-genai; `env` holds the servers and `up` the ones that answer at the start.
    sys.modules is restored afterwards."""
    genai_types = stub("google.genai.types", GenerateContentConfig=lambda **options: options,
                       HttpOptions=lambda **options: options,
                       Part=types.SimpleNamespace(from_bytes=lambda data, mime_type: None))
    def client(api_key=None, http_options=None):  # the real client refuses to start without a key
        if api_key is None:
            raise ValueError("Missing key inputs argument!")
        return types.SimpleNamespace(api_key=api_key, http_options=http_options)

    genai = stub("google.genai", types=genai_types, Client=client)
    stubs = {"torch": stub("torch"), "google": stub("google", genai=genai), "google.genai": genai,
             "google.genai.types": genai_types, "dotenv": stub("dotenv", load_dotenv=lambda *args, **kwargs: False),
             "util.inference_utils": stub("util.inference_utils", create_model=lambda params: None, inference=None),
             "main": stub("main", Parameters=types.SimpleNamespace)}
    saved = {module: sys.modules.get(module) for module in [*stubs, name]}
    sys.modules.update(stubs)
    sys.modules.pop(name, None)
    try:
        with mock.patch.dict(os.environ, env, clear=True), mock.patch("requests.get", Network(up).get), \
                contextlib.redirect_stdout(io.StringIO()):
            return importlib.import_module(name)
    finally:
        for module, previous in saved.items():
            if previous is None:
                sys.modules.pop(module, None)
            else:
                sys.modules[module] = previous


class FakeTripo:
    """Stands in for TripoClient: the task is created (and billed); then the wait or the download fails."""

    def __init__(self, fail=None):
        self.fail = fail

    def upload_image(self, data, name, mime):
        return f"token-{name}"

    def create_multiview_to_model(self, views):
        return TASK

    def wait_for_task(self, task_id, timeout=None, on_progress=None):
        if self.fail == "wait":
            raise TripoError(f"task {task_id} did not finish in {timeout} s")
        return types.SimpleNamespace(model_url=TRIPO_LINK)

    def download(self, url):
        if self.fail == "download":
            raise requests.ConnectionError("network flap during the download")
        return b"glTF" + b"\0" * 16


def scan(pipeline, name, env, net, tripo=None, stored=None, gemini=None):
    """One start_pipeline() of the script: fake photos, DeepCrack and Gemini; Tripo only with `tripo`."""
    out = io.StringIO()
    photos = lambda count=4: [b"\xff\xd8\xff photo %d" % i for i in range(count)]  # noqa: E731
    with mock.patch.dict(os.environ, env, clear=True), mock.patch("requests.get", net.get), \
            mock.patch("requests.post", net.post), mock.patch.object(pipeline, CAPTURE[name], photos), \
            mock.patch.object(pipeline, "analyze_cracks_with_ml", lambda photo, *args, **kwargs: photo), \
            mock.patch.object(pipeline, "analyze_artifact_with_gemini", gemini or (lambda *args, **kwargs: dict(GEMINI_OK))), \
            mock.patch.object(pipeline, "TRIPO_API_KEY", "tsk_test" if tripo else None), \
            mock.patch.object(pipeline, "TripoClient", types.SimpleNamespace(from_env=lambda: tripo)), \
            mock.patch.object(pipeline, "store_model", lambda *args, **kwargs: stored), \
            contextlib.redirect_stdout(out):
        pipeline.start_pipeline()
    return out.getvalue()


class ServerPerScanTests(unittest.TestCase):
    """failover-16"""

    def test_a_server_that_went_down_after_the_start_is_not_used_for_the_next_scan(self):
        for name in SCRIPTS:
            with self.subTest(name):
                pipeline = load_pipeline(name, TWO_SERVERS, up={PI, CLOUD})
                self.assertEqual(pipeline.SUPABASE_URL, PI, "the Pi answered at the start")
                net = Network(up={CLOUD})  # then the Pi stack went down
                output = scan(pipeline, name, TWO_SERVERS, net)
                self.assertEqual([base for base, row in net.rows], [CLOUD], output[-2000:])
                row = net.rows[0][1]
                self.assertTrue(row["image_path"].startswith(CLOUD + "/storage/v1/object/public/artifact-images/"))
                self.assertTrue(all(url.startswith(CLOUD) for url in net.uploads))

                net = Network(up={PI, CLOUD})  # the Pi is back: the first server is used again
                scan(pipeline, name, TWO_SERVERS, net)
                self.assertEqual([base for base, row in net.rows], [PI])

    def test_one_server_needs_no_probe(self):
        for name in SCRIPTS:
            with self.subTest(name):
                pipeline = load_pipeline(name, ONE_SERVER, up={PI})
                net = Network(up={PI})
                net.get = mock.Mock(side_effect=AssertionError("no probe with one server"))
                scan(pipeline, name, ONE_SERVER, net)
                net.get.assert_not_called()
                self.assertEqual([base for base, row in net.rows], [PI])


class GeminiClientTests(unittest.TestCase):
    def test_the_client_uses_api_v1beta(self):
        # google-genai 3.x defaults to v1, where the fallback gemini-2.5-flash-lite has no JSON mode:
        # a busy first model then ended every scan unanalyzed.
        for name in SCRIPTS:
            with self.subTest(name):
                pipeline = load_pipeline(name, {**ONE_SERVER, "GEMINI_API_KEY": "test-key"}, up={PI})
                self.assertEqual(pipeline.client.http_options, {"api_version": "v1beta"})


class TripoTaskInRowTests(unittest.TestCase):
    """failover-11"""

    def test_a_paid_model_that_was_not_stored_keeps_its_tripo_task(self):
        for name in SCRIPTS:
            for fail, model_url, status in (("download", TRIPO_LINK, "complete"), ("wait", None, "pending")):
                with self.subTest(name, fail=fail):
                    pipeline = load_pipeline(name, ONE_SERVER, up={PI})
                    net = Network(up={PI})
                    output = scan(pipeline, name, ONE_SERVER, net, tripo=FakeTripo(fail))
                    self.assertEqual(len(net.rows), 1, output[-2000:])
                    row = net.rows[0][1]
                    self.assertEqual(row.get("tripo_task_id"), TASK, output[-2000:])
                    self.assertEqual((row.get("model_url"), row["status"]), (model_url, status))

    def test_a_stored_model_needs_no_tripo_task_in_the_row(self):
        stored_url = f"{PI}/storage/v1/object/public/models-0/artifact_model_1.glb"
        stored = types.SimpleNamespace(url=stored_url, bucket_id="models-0")
        for name in SCRIPTS:
            with self.subTest(name):
                pipeline = load_pipeline(name, ONE_SERVER, up={PI})
                net = Network(up={PI})
                scan(pipeline, name, ONE_SERVER, net, tripo=FakeTripo(), stored=stored)
                row = net.rows[0][1]
                self.assertEqual((row["model_url"], row["status"]), (stored_url, "complete"))
                self.assertNotIn("tripo_task_id", row)

    def test_a_project_without_the_tripo_task_column_still_gets_the_row(self):
        for name in SCRIPTS:
            with self.subTest(name):
                pipeline = load_pipeline(name, ONE_SERVER, up={PI})
                net = Network(up={PI}, missing={"tripo_task_id"})
                output = scan(pipeline, name, ONE_SERVER, net, tripo=FakeTripo("wait"))
                self.assertEqual(net.refused, [TASK], "the row is offered with the task id first")
                self.assertEqual(len(net.rows), 1, output[-2000:])
                row = net.rows[0][1]
                self.assertNotIn("tripo_task_id", row)
                self.assertEqual(row["status"], "pending")


class NoGeminiKeyTests(unittest.TestCase):
    """capture-6: a missing GEMINI_API_KEY must not stop the scanner from starting."""

    def test_the_scripts_start_without_a_key_and_the_analysis_says_why(self):
        for name in SCRIPTS:
            with self.subTest(name):
                pipeline = load_pipeline(name, ONE_SERVER, up={PI})  # no GEMINI_API_KEY in the environment
                self.assertIsNone(pipeline.client)
                with self.assertRaisesRegex(RuntimeError, "GEMINI_API_KEY"), contextlib.redirect_stdout(io.StringIO()):
                    pipeline.analyze_artifact_with_gemini(b"\xff\xd8\xff photo")

    def test_without_a_key_the_paid_model_is_still_saved_as_a_pending_row(self):
        # r5-12: without a key the paid model and the photos are still saved, with a placeholder name
        def no_key(*args, **kwargs):
            raise RuntimeError("GEMINI_API_KEY is not set")

        for name in SCRIPTS:
            with self.subTest(name):
                pipeline = load_pipeline(name, ONE_SERVER, up={PI})
                net = Network(up={PI})
                output = scan(pipeline, name, ONE_SERVER, net, tripo=FakeTripo("wait"), gemini=no_key)
                self.assertEqual(len(net.rows), 1, output[-2000:])
                row = net.rows[0][1]
                self.assertEqual((row["status"], row["tripo_task_id"]), ("pending", TASK))
                self.assertEqual((row["name"], row["condition"], row["crack_percentage"]),
                                 ("Scan (not analyzed)", "Not analyzed", 0.0))

    def test_a_key_still_makes_a_client(self):
        for name in SCRIPTS:
            with self.subTest(name):
                pipeline = load_pipeline(name, dict(ONE_SERVER, GEMINI_API_KEY="test-key"), up={PI})
                self.assertEqual(pipeline.client.api_key, "test-key")


if __name__ == "__main__":
    unittest.main()
