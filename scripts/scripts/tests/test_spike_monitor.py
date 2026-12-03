"""spike_monitor.py: the Spike line (values, app thresholds, age) and the refresh thread."""
import datetime
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import spike_monitor as sm  # noqa: E402

NOW = datetime.datetime(2026, 12, 3, 12, 0, tzinfo=datetime.timezone.utc)


def row(t=22.0, h=50.0, a=300.0, minutes_ago=2):
    return {"temperature": t, "humidity": h, "air_quality": a,
            "created_at": (NOW - datetime.timedelta(minutes=minutes_ago)).isoformat()}


class SpikeLineTest(unittest.TestCase):
    def test_normal_reading(self):
        text, color = sm.line(row(), NOW)
        self.assertEqual(text, "Spike: 22.0 °C, 50 %, air 300 PPM, NORMAL (2 min ago)")
        self.assertEqual(color, sm.GREEN)

    def test_app_thresholds(self):
        self.assertEqual(sm.status(27, 50, 300), "WARNING")
        self.assertEqual(sm.status(22, 75, 300), "CRITICAL")
        self.assertEqual(sm.status(22, 50, 600), "WARNING")
        self.assertEqual(sm.status(22, 50, 1200), "CRITICAL")
        self.assertEqual(sm.line(row(a=1200), NOW)[1], sm.RED)

    def test_old_reading_is_grey(self):
        text, color = sm.line(row(minutes_ago=60 * 24 * 160), NOW)
        self.assertIn("160 days ago", text)
        self.assertIn("device not sending", text)
        self.assertEqual(color, sm.GREY)

    def test_no_rows_and_z_time(self):
        self.assertEqual(sm.line(None, NOW)[1], sm.GREY)
        r = row()
        r["created_at"] = "2026-12-03T11:59:00Z"
        self.assertIn("just now", sm.line(r, NOW)[0])

    def test_newest_reading_over_pi_and_cloud(self):
        rows = {"pi": row(t=20, minutes_ago=60 * 24 * 160), "cloud": row(t=25, minutes_ago=5)}
        best, label = sm.newest([("Pi", "pi", "k"), ("cloud", "cloud", "k")], fetch=lambda url, key: rows[url])
        self.assertEqual((best["temperature"], label), (25, "cloud"))
        self.assertIn("5 min ago, cloud", sm.line(best, NOW, source=label)[0])

    def test_one_server_down_the_other_counts(self):
        def fetch(url, key):
            if url == "pi":
                raise ConnectionError("down")
            return row(t=23)
        self.assertEqual(sm.newest([("Pi", "pi", "k"), ("cloud", "cloud", "k")], fetch=fetch)[1], "cloud")
        with self.assertRaises(ConnectionError):
            sm.newest([("Pi", "pi", "k")], fetch=fetch)
        self.assertEqual(sm.newest([("cloud", "cloud", "k")], fetch=lambda u, k: None), (None, None))

    def test_unreachable_server_is_shown(self):
        got = threading.Event()
        lines = []

        def show(text, color):
            lines.append((text, color))
            got.set()

        monitor = sm.SpikeMonitor([("Pi", "http://127.0.0.1:9", "key")], show, refresh=60).start()
        self.assertTrue(got.wait(10))
        monitor.stop()
        self.assertIn("not reachable", lines[0][0])


if __name__ == "__main__":
    unittest.main()
