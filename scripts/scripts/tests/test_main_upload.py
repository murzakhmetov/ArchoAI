"""capture-11: the crack API refuses an oversized upload from its Content-Length header, before
Starlette spools the body, and a huge picture before it is decoded.

main.py and util.inference_utils load torch and the DeepCrack weights: stand-ins replace them (as in
test_inference_utils.py), so no model runs.

Run from scripts/scripts:  python -m pytest tests/test_main_upload.py -v
"""
import asyncio
import importlib
import os
import sys
import types
import unittest
from io import BytesIO
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import fastapi  # noqa: F401
    import imutils  # noqa: F401
    import python_multipart  # noqa: F401
    import PIL  # noqa: F401
    import scipy  # noqa: F401
    HAVE_STACK = True
except ImportError:  # skip instead of failing the whole suite
    HAVE_STACK = False


def load_main():
    """main.py with stand-ins for torch, torchvision and the DeepCrack model; sys.modules is restored."""
    torch = types.ModuleType("torch")
    torch.Tensor = type("Tensor", (), {})
    transforms = types.ModuleType("torchvision.transforms")
    torchvision = types.ModuleType("torchvision")
    torchvision.transforms = transforms
    deepcrack = types.ModuleType("util.models.deepcrack_model")
    deepcrack.DeepCrackModel = object
    stubs = {"torch": torch, "torchvision": torchvision, "torchvision.transforms": transforms,
             "util.models.deepcrack_model": deepcrack}
    names = [*stubs, "util.inference_utils", "main"]
    saved = {name: sys.modules.get(name) for name in names}
    sys.modules.update(stubs)
    sys.modules.pop("util.inference_utils", None)
    sys.modules.pop("main", None)
    try:
        return importlib.import_module("main")
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


@unittest.skipUnless(HAVE_STACK, "fastapi, python-multipart, Pillow, scipy or imutils is not installed")
class UploadLimitTests(unittest.TestCase):
    """The handlers are called directly (no HTTP server), so the tests do not depend on the ASGI
    stack of the machine."""

    @classmethod
    def setUpClass(cls):
        cls.main = load_main()

    def png(self, width, height):
        from PIL import Image
        out = BytesIO()
        Image.new("L", (width, height)).save(out, format="PNG")
        return out.getvalue()

    def middleware(self, content_length):
        from starlette.requests import Request
        headers = [] if content_length is None else [(b"content-length", str(content_length).encode())]
        request = Request({"type": "http", "method": "POST", "path": "/predict/10-5/mm", "headers": headers,
                           "query_string": b"", "http_version": "1.1", "scheme": "http", "server": ("test", 80)})
        reached = []

        async def call_next(request):
            reached.append(1)
            return "passed on"

        response = asyncio.run(self.main.refuse_oversized_bodies(request, call_next))
        return response, reached

    def test_a_declared_body_over_the_limit_is_refused_before_it_is_read(self):
        response, reached = self.middleware(self.main.MAX_UPLOAD_BYTES + 5 * 1024 * 1024)
        self.assertEqual(response.status_code, 413)
        self.assertEqual(reached, [])

    def test_a_body_at_the_limit_and_one_without_a_length_pass_on(self):
        for length in (self.main.MAX_UPLOAD_BYTES, 3_000_000, None):
            with self.subTest(length=length):
                response, reached = self.middleware(length)
                self.assertEqual((response, reached), ("passed on", [1]))

    def test_the_refusal_carries_the_cors_headers(self):
        from fastapi.middleware.cors import CORSMiddleware
        # the last middleware added is the outermost: CORS wraps the size check
        self.assertIs(self.main.app.user_middleware[0].cls, CORSMiddleware)

    def predict(self, data):
        upload = types.SimpleNamespace(file=BytesIO(data))
        return self.main.predict("10-5", "mm", upload)

    def test_a_huge_picture_in_a_small_file_is_refused_before_decoding(self):
        from fastapi import HTTPException
        decoded = []
        with mock.patch.object(self.main, "inference", lambda *args: decoded.append(1)), \
                mock.patch.object(self.main, "get_model", lambda: None):
            with self.assertRaises(HTTPException) as caught:
                self.predict(self.png(9000, 9000))
        self.assertEqual(caught.exception.status_code, 413)
        self.assertEqual(decoded, [])

    def test_a_normal_photo_still_reaches_the_model(self):
        from fastapi import HTTPException
        decoded = []

        def fake(model, data, dim, unit):
            decoded.append(len(data))
            raise self.main.ImageDecodeError("stop here")  # the model is not under test

        with mock.patch.object(self.main, "inference", fake), mock.patch.object(self.main, "get_model", lambda: None):
            with self.assertRaises(HTTPException) as caught:
                self.predict(self.png(4000, 3000))
        self.assertEqual(caught.exception.status_code, 415)
        self.assertEqual(len(decoded), 1)


if __name__ == "__main__":
    unittest.main()
