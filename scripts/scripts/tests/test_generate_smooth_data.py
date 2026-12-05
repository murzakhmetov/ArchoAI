"""capture-16: generate_smooth_data.py invents sensor readings, so it must not write them into a
server unless it is asked to, and must not retry them without their timestamps.

requests.post is a stand-in: nothing is sent.

Run from scripts/scripts:  python -m pytest tests/test_generate_smooth_data.py -v
"""
import contextlib
import io
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import dotenv  # noqa: F401
    import generate_smooth_data as gsd  # noqa: E402
except ImportError:
    # CI's scanner job has no python-dotenv (.github/ci/requirements-scanner.txt): import the
    # script with a stand-in that reads no .env file, as test_withbutton does.
    stand_in = types.ModuleType("dotenv")
    stand_in.load_dotenv = lambda *args, **kwargs: False
    stand_in.dotenv_values = lambda *args, **kwargs: {}
    with mock.patch.dict(sys.modules, {"dotenv": stand_in}):
        import generate_smooth_data as gsd  # noqa: E402


def reply(status, text=""):
    return mock.Mock(status_code=status, text=text)


class SyntheticDataTests(unittest.TestCase):

    def run_main(self, argv, responses=()):
        post = mock.Mock(side_effect=list(responses))
        out = io.StringIO()
        with mock.patch.object(gsd, "SUPABASE_URL", "http://pi.lan:54321"), \
                mock.patch.object(gsd, "DB_URL", "http://pi.lan:54321/rest/v1/sensor_data"), \
                mock.patch.object(gsd, "SUPABASE_KEY", "secret-for-test"), \
                mock.patch.object(gsd.requests, "post", post), contextlib.redirect_stdout(out):
            status = gsd.main(argv)
        return status, post, out.getvalue()

    def test_without_the_flag_nothing_is_sent_and_the_target_is_named(self):
        status, post, output = self.run_main([])
        self.assertEqual(status, 2)
        post.assert_not_called()
        self.assertIn("http://pi.lan:54321/rest/v1/sensor_data", output)
        self.assertIn(gsd.CONFIRM_FLAG, output)

    def test_with_the_flag_one_bulk_insert_is_made(self):
        status, post, output = self.run_main([gsd.CONFIRM_FLAG], [reply(201)])
        self.assertEqual(status, 0)
        self.assertEqual(post.call_count, 1)
        rows = post.call_args.kwargs["json"]
        self.assertEqual(len(rows), 144)
        self.assertTrue(all("created_at" in row for row in rows))
        self.assertIn("http://pi.lan:54321/rest/v1/sensor_data", output)

    def test_a_refused_created_at_is_an_error_not_a_retry_with_one_timestamp(self):
        status, post, output = self.run_main([gsd.CONFIRM_FLAG],
                                             [reply(400, '{"message": "column created_at is not allowed"}'), reply(201)])
        self.assertEqual(status, 1)
        self.assertEqual(post.call_count, 1)


if __name__ == "__main__":
    unittest.main()
