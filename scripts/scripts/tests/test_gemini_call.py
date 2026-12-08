"""Unit tests for gemini_call.py: a busy Gemini (503) or an unexpected answer must not lose a scan.
No network.

Run from scripts/scripts:  python -m unittest discover -s tests -v
"""
import contextlib
import importlib
import io
import os
import sys
import threading
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gemini_call  # noqa: E402


class FakeApiError(Exception):
    """Shaped like google.genai.errors.APIError: carries the HTTP code in .code."""

    def __init__(self, code, message="error"):
        super().__init__(f"{code} {message}")
        self.code = code


class FakeModels:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)  # per call: an exception to raise, or the text to answer
        self.calls = []

    def generate_content(self, model, contents, config=None):
        self.calls.append(model)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return mock.Mock(text=outcome)


class FakeClient:
    def __init__(self, outcomes):
        self.models = FakeModels(outcomes)


def run(outcomes, primary="main-model", fallback="fb-1,fb-2"):
    client = FakeClient(outcomes)
    sleeps, logs = [], []
    with mock.patch.dict(os.environ, {"GEMINI_FALLBACK_MODELS": fallback}):
        try:
            result = gemini_call.generate(client, primary, ["photo", "prompt"], sleep=sleeps.append, log=logs.append)
        except Exception as exc:  # returned so the tests can check it
            result = exc
    return result, client.models.calls, sleeps, logs


class GenerateTests(unittest.TestCase):
    def test_answer_on_the_first_try(self):
        result, calls, sleeps, _ = run(["{}"])
        self.assertEqual(result.text, "{}")
        self.assertEqual((calls, sleeps), (["main-model"], []))

    def test_busy_model_is_retried_with_growing_pauses(self):
        result, calls, sleeps, logs = run([FakeApiError(503), FakeApiError(503), '{"name": "x"}'])
        self.assertEqual(result.text, '{"name": "x"}')
        self.assertEqual(calls, ["main-model"] * 3)
        self.assertEqual(sleeps, [3, 6])
        self.assertTrue(any("занят" in line for line in logs))

    def test_a_model_that_stays_busy_is_replaced_by_the_next_one(self):
        result, calls, _, _ = run([FakeApiError(503)] * 3 + [FakeApiError(429), "{}"])
        self.assertEqual(result.text, "{}")
        self.assertEqual(calls, ["main-model"] * 3 + ["fb-1", "fb-1"])

    def test_unavailable_model_skips_to_the_next_without_waiting(self):
        result, calls, sleeps, _ = run([FakeApiError(404), "{}"])
        self.assertEqual(result.text, "{}")
        self.assertEqual((calls, sleeps), (["main-model", "fb-1"], []))

    def test_every_model_busy_raises_the_last_error(self):
        result, calls, _, _ = run([FakeApiError(503)] * 9)
        self.assertIsInstance(result, FakeApiError)
        self.assertEqual(len(calls), 9)
        self.assertEqual(calls[-1], "fb-2")

    def test_other_errors_are_not_retried(self):
        result, calls, sleeps, _ = run([FakeApiError(400, "bad request")])
        self.assertIsInstance(result, FakeApiError)
        self.assertEqual((calls, sleeps), (["main-model"], []))

    def test_network_errors_are_retried(self):
        result, calls, _, _ = run([ConnectionError("reset"), "{}"])
        self.assertEqual(result.text, "{}")
        self.assertEqual(calls, ["main-model", "main-model"])

    def test_a_hung_request_times_out_and_the_next_model_answers(self):
        # r5-4: a dead Wi-Fi link leaves the SDK call waiting for ever; the scan must go on
        release = threading.Event()
        calls = []

        class HangingModels:
            def generate_content(self, model, contents, config=None):
                calls.append(model)
                if model == "main-model":
                    release.wait(30)  # stands for a request that never returns
                return mock.Mock(text="{}")

        client = mock.Mock(models=HangingModels())
        started = time.monotonic()
        with mock.patch.dict(os.environ, {"GEMINI_FALLBACK_MODELS": "fb-1", "GEMINI_TIMEOUT": "0.3"}):
            result = gemini_call.generate(client, "main-model", ["photo"], sleep=lambda s: None, log=lambda m: None)
        release.set()
        self.assertEqual(result.text, "{}")
        self.assertEqual(calls, ["main-model", "fb-1"])  # one wait only, no retry of the hung model
        self.assertLess(time.monotonic() - started, 5)

    def test_every_model_hanging_raises_a_timeout_instead_of_blocking(self):
        release = threading.Event()

        class HangingModels:
            def generate_content(self, model, contents, config=None):
                release.wait(30)

        client = mock.Mock(models=HangingModels())
        started = time.monotonic()
        with mock.patch.dict(os.environ, {"GEMINI_FALLBACK_MODELS": "fb-1", "GEMINI_TIMEOUT": "0.2"}):
            with self.assertRaises(gemini_call.GeminiTimeout):
                gemini_call.generate(client, "main-model", ["photo"], sleep=lambda s: None, log=lambda m: None)
        release.set()
        self.assertLess(time.monotonic() - started, 5)

    def test_timeout_setting_falls_back_to_the_default_when_wrong(self):
        for value in ("abc", "0", "-5", "", "nan"):
            with self.subTest(value=value), mock.patch.dict(os.environ, {"GEMINI_TIMEOUT": value}):
                self.assertEqual(gemini_call.request_timeout(), gemini_call.DEFAULT_TIMEOUT_SECONDS)

    def test_timeout_setting_without_a_limit_is_capped(self):
        """inf (meant as "no limit") made thread.join() raise OverflowError, so every scan lost its
        description."""
        for value, expected in (("inf", 3600), ("1e12", 3600), ("0.2", 0.2), ("90", 90)):
            with self.subTest(value=value), mock.patch.dict(os.environ, {"GEMINI_TIMEOUT": value}):
                self.assertEqual(gemini_call.request_timeout(), expected)
                worker = threading.Thread(target=time.sleep, args=(0.05,))
                worker.start()
                worker.join(gemini_call.request_timeout())  # inf raised OverflowError here

    def test_model_list_has_no_duplicates(self):
        with mock.patch.dict(os.environ, {"GEMINI_FALLBACK_MODELS": "a, b ,a,,main"}):
            self.assertEqual(gemini_call.model_list("main"), ["main", "a", "b"])


class ParseTests(unittest.TestCase):
    def test_plain_fenced_and_wrapped_json(self):
        for text in ('{"a": 1}', '```json\n{"a": 1}\n```', 'Here it is: {"a": 1} done'):
            with self.subTest(text=text):
                self.assertEqual(gemini_call.parse_json_object(text), {"a": 1})

    def test_no_json_raises(self):
        with self.assertRaises(ValueError):
            gemini_call.parse_json_object("sorry, I cannot help")


APP_DEFAULTS = {"name": "Unnamed artifact", "type": "Unknown", "material": "Unknown", "era": "Unknown",
                "purpose": "Unknown", "condition": "Stable", "crack_percentage": 0.0}


class NormalizeAnalysisTests(unittest.TestCase):
    """static-1: only the artifacts columns of an analysis, like the app's AiService.normalizeAnalysis.
    An extra key or a missing name makes the database refuse the whole artifact row."""

    def test_extra_keys_are_dropped(self):
        answer = {"name": " Bronze arrowhead ", "type": "Military", "material": "Bronze", "era": "Bronze Age",
                  "purpose": "Hunting", "condition": "Corroded tip", "crack_percentage": 7.5,
                  "notes": "patina", "dimensions": "40 x 12 mm", "model_url": "https://example.org/made-up.glb"}
        self.assertEqual(gemini_call.normalize_analysis(answer),
                         {"name": "Bronze arrowhead", "type": "Military", "material": "Bronze", "era": "Bronze Age",
                          "purpose": "Hunting", "condition": "Corroded tip", "crack_percentage": 7.5})

    def test_missing_null_or_blank_values_get_the_app_defaults(self):
        for answer in ({}, {"name": None, "type": "", "material": "   ", "crack_percentage": None}):
            with self.subTest(answer=answer):
                self.assertEqual(gemini_call.normalize_analysis(answer), APP_DEFAULTS)

    def test_values_become_text_and_the_crack_percentage_stays_within_0_100(self):
        fields = gemini_call.normalize_analysis({"name": "Coin", "era": 1200, "crack_percentage": "250"})
        self.assertEqual((fields["name"], fields["era"], fields["crack_percentage"]), ("Coin", "1200", 100.0))


def stub(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    return module


def load_pipeline(name, answer):
    """withbutton.py or withbutton_manual.py, imported with stand-ins for torch, the DeepCrack model,
    python-dotenv and google-genai (whose client answers `answer`) and a single server in the
    environment: no network, no keys, no GPU. sys.modules is restored afterwards."""
    genai_types = stub("google.genai.types", GenerateContentConfig=lambda **options: options, HttpOptions=lambda **options: options,
                       Part=types.SimpleNamespace(from_bytes=lambda data, mime_type: ("photo", mime_type)))
    genai = stub("google.genai", types=genai_types, Client=lambda api_key=None, http_options=None: FakeClient([answer]))
    stubs = {"torch": stub("torch"), "google": stub("google", genai=genai), "google.genai": genai,
             "google.genai.types": genai_types, "dotenv": stub("dotenv", load_dotenv=lambda *args, **kwargs: False),
             "util.inference_utils": stub("util.inference_utils", create_model=lambda params: None, inference=None),
             "main": stub("main", Parameters=types.SimpleNamespace)}
    saved = {module: sys.modules.get(module) for module in [*stubs, name]}
    sys.modules.update(stubs)
    sys.modules.pop(name, None)
    env = {"SUPABASE_URL": "http://pi.lan:54321", "SUPABASE_KEY": "sb_publishable_test", "GEMINI_API_KEY": "test-key"}
    try:
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(io.StringIO()):
            return importlib.import_module(name)
    finally:
        for module, previous in saved.items():
            if previous is None:
                sys.modules.pop(module, None)
            else:
                sys.modules[module] = previous


class PipelineAnswerTests(unittest.TestCase):
    """The scanner scripts hand only the artifacts columns of Gemini's answer on (static-1)."""

    def test_extra_keys_and_a_missing_name_do_not_reach_the_row(self):
        answer = '{"type": "Domestic", "material": "Clay", "crack_percentage": 4, "notes": "soot", "dimensions": "x"}'
        for name in ("withbutton", "withbutton_manual"):
            with self.subTest(name):
                pipeline = load_pipeline(name, answer)
                with contextlib.redirect_stdout(io.StringIO()):
                    fields = pipeline.analyze_artifact_with_gemini(b"\xff\xd8\xff")
                self.assertEqual(fields, dict(APP_DEFAULTS, type="Domestic", material="Clay", crack_percentage=4.0))


if __name__ == "__main__":
    unittest.main()
