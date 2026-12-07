"""Gemini requests that survive a busy model: retries with backoff, then other models.

Gemini sometimes answers 503 "This model is currently experiencing high demand" (or 429 / 500 /
504). Such errors are temporary, so a scan must not be lost because of one: every model is tried
up to RETRIES times with a growing pause, then the next model of the list is used.

    GEMINI_MODEL            the first model (default gemini-3.1-flash-lite)
    GEMINI_FALLBACK_MODELS  comma separated, tried in order when the first one stays busy
                            (default gemini-2.5-flash-lite,gemini-2.5-flash)
    GEMINI_TIMEOUT          seconds one request may take (default 45). A dead Wi-Fi link can leave a
                            request hanging for ever; after the limit the next model is tried.
"""
import json
import os
import threading
import time

from lang import tr
from supabase_models import clamp_crack_percentage

DEFAULT_FALLBACK_MODELS = "gemini-2.5-flash-lite,gemini-2.5-flash"
RETRIES = 3
TRANSIENT_CODES = (429, 500, 502, 503, 504)
DEFAULT_TIMEOUT_SECONDS = 45
MAX_TIMEOUT_SECONDS = 3600  # "inf" or a huge value would make thread.join() raise OverflowError


def request_timeout():
    """GEMINI_TIMEOUT in seconds. Text, 0, negative values and nan give the default; inf and huge
    values are capped at an hour."""
    try:
        seconds = float(os.getenv("GEMINI_TIMEOUT") or DEFAULT_TIMEOUT_SECONDS)
    except ValueError:
        seconds = DEFAULT_TIMEOUT_SECONDS
    if not seconds > 0:  # also nan
        return DEFAULT_TIMEOUT_SECONDS
    return min(seconds, MAX_TIMEOUT_SECONDS)


class GeminiTimeout(TimeoutError):
    """One Gemini request did not answer within GEMINI_TIMEOUT seconds."""


def _call_with_deadline(func, seconds):
    """func() with a hard time limit. The request runs in a helper thread: if it hangs (the network is
    gone and the SDK waits for ever), the thread is abandoned and GeminiTimeout is raised."""
    outcome = {}

    def run():
        try:
            outcome["value"] = func()
        except BaseException as exc:  # handed to the caller below
            outcome["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        raise GeminiTimeout(f"no answer from Gemini within {seconds:g} s")
    if "error" in outcome:
        raise outcome["error"]
    return outcome["value"]


def model_list(primary):
    fallback = os.getenv("GEMINI_FALLBACK_MODELS", DEFAULT_FALLBACK_MODELS)
    models = [primary] + [m.strip() for m in fallback.split(",") if m.strip()]
    return list(dict.fromkeys(models))  # no duplicates, order kept


def _error_code(exc):
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    try:
        return int(code)
    except (TypeError, ValueError):
        return None


def generate(client, primary_model, contents, config=None, sleep=time.sleep, log=print):
    """client.models.generate_content with retries and model fallback. Returns the response."""
    last_error = None
    seconds = request_timeout()
    for model in model_list(primary_model):
        for attempt in range(RETRIES):
            try:
                return _call_with_deadline(
                    lambda: client.models.generate_content(model=model, contents=contents, config=config), seconds)
            except Exception as exc:  # google.genai.errors.APIError, or a network error
                last_error = exc
                code = _error_code(exc)
                if isinstance(exc, GeminiTimeout):  # the link is probably dead: do not wait again, next model
                    log(tr(f"  Gemini ({model}) не ответил за {seconds:g} с.", f"  Gemini ({model}) did not answer within {seconds:g} s."))
                    break
                if code == 404:  # this model is not available for the key: try the next one
                    log(tr(f"  Модель {model} недоступна, пробуем следующую.", f"  Model {model} is not available, trying the next one."))
                    break
                network = code is None and isinstance(exc, (OSError, ConnectionError, TimeoutError)) or \
                    type(exc).__name__ in ("ConnectError", "ReadTimeout", "ConnectTimeout", "RemoteProtocolError")
                if code not in TRANSIENT_CODES and not network:
                    raise
                if attempt < RETRIES - 1:
                    wait = 3 * 2 ** attempt  # 3, 6 seconds
                    log(tr(f"  Gemini ({model}) занят ({code or type(exc).__name__}), повтор через {wait} с...",
                           f"  Gemini ({model}) is busy ({code or type(exc).__name__}), retrying in {wait} s..."))
                    sleep(wait)
        log(tr(f"  Gemini ({model}) не ответил, пробуем другую модель...", f"  Gemini ({model}) did not answer, trying another model..."))
    raise last_error


def parse_json_object(text):
    """The JSON object in a model answer (tolerates ``` fences and text around it)."""
    text = (text or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError(tr(f"в ответе Gemini нет JSON: {text[:120]!r}", f"no JSON in the Gemini answer: {text[:120]!r}"))
    return json.loads(text[start:end + 1])


# The artifacts columns an analysis fills and the text used when Gemini leaves one out or empty: the
# same as the app's AiService.normalizeAnalysis (artifacts.name is NOT NULL and has no default).
ANALYSIS_DEFAULTS = {"name": "Unnamed artifact", "type": "Unknown", "material": "Unknown", "era": "Unknown",
                     "purpose": "Unknown", "condition": "Stable"}


def normalize_analysis(answer):
    """Only the artifacts columns of a Gemini analysis, as text, and crack_percentage within 0..100.

    Gemini may add keys ("notes", "dimensions", ...) or leave out the name. The database refuses a
    row with an unknown column (PostgREST PGRST204) or without a name (23502), and the whole scan
    would be lost on every server, after its photos and the paid 3D model were uploaded."""
    fields = {}
    for key, fallback in ANALYSIS_DEFAULTS.items():
        value = answer.get(key)
        text = "" if value is None else str(value).strip()
        fields[key] = text or fallback
    fields["crack_percentage"] = clamp_crack_percentage(answer.get("crack_percentage"))
    return fields
