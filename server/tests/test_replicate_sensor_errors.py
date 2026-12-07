"""How sensor_data copies react to errors of the target (findings server-6 and server-13).

* Only a refusal of the reading itself is "for good": a data exception (SQLSTATE class 22), a NULL where
  none is allowed (23502) or a CHECK violation (23514). Such a reading is remembered and skipped, so it
  does not hold the watermark back. Every other refusal is about the server, not the reading: a project
  switched to read-only (405 / 25006, the cloud's disk limit), a duplicate key (409 / 23505, an id sequence
  set back), a policy. Those readings stay pending and are copied once the server takes them again.
* A server problem (5xx, 408, 429, or a refusal that is not about one reading) stops that direction for
  the run: one request and one log line, not one per pending reading.

    python -B -m unittest discover -s server/tests -p "test_replicate*.py" -v
"""
import json

from replicate_fakes import ReplicateCase, reading, reply


def refuse(status, code, message="refused"):
    return reply(status, {"code": code, "details": None, "hint": None, "message": message})


class SensorErrorTests(ReplicateCase):
    def setUp(self):
        super().setUp()
        self.posts = []
        self.net.local.sensors += [{"id": i, **reading(f"2026-11-26T10:00:{i:02d}Z", humidity=i)} for i in range(1, 31)]

    def cloud_answers(self, answer):
        """Every POST /sensor_data of the cloud gets `answer` (None: the fake's normal behaviour)."""
        def fault(method, path, query):
            if method == "POST" and path.endswith("/sensor_data"):
                self.posts.append(path)
                return answer[0]
            return None
        self.net.remote.faults.append(fault)

    def state(self):
        return json.loads((self.repo / "server" / ".replica_state.json").read_text())

    def test_readings_refused_while_the_cloud_is_read_only_are_copied_later(self):
        answer = [refuse(405, "25006", "cannot execute INSERT in a read-only transaction")]
        self.cloud_answers(answer)
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.net.remote.sensors, [])
        self.assertEqual(self.state()["poison"]["remote"], [], "readings were given up")
        self.assertNotIn("local->remote", self.state()["watermark"], "the watermark moved past the readings")
        answer[0] = None  # space freed: the cloud takes writes again
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.net.remote.sensors), 30, out)
        self.assertQuiet()

    def test_a_duplicate_key_on_every_insert_gives_up_no_reading(self):
        answer = [refuse(409, "23505", 'duplicate key value violates unique constraint "sensor_data_pkey"')]
        self.cloud_answers(answer)
        for _ in range(2):
            code, out = self.run_main()
            self.assertEqual(code, 0, out)
            self.assertNotIn("refused for good", out)
        self.assertEqual(self.state()["poison"]["remote"], [])
        answer[0] = None  # the id sequence was set right (setval)
        self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(len(self.net.remote.sensors), 30)

    def test_a_cloud_answering_503_gets_one_request_per_run_not_one_per_reading(self):
        self.net.local.sensors += [{"id": 100 + i, **reading(f"2026-11-26T11:{i // 60:02d}:{i % 60:02d}Z", humidity=i % 90)}
                                   for i in range(1200)]
        self.cloud_answers([reply(503, {"message": "Service Unavailable"})])
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertLessEqual(len(self.posts), 1, out)
        self.assertLess(len(out.splitlines()), 15, out)
        self.assertIn("1230 failed", out)
        self.assertNotIn("local->remote", self.state()["watermark"])

    def test_one_bad_reading_is_given_up_alone_and_a_server_error_stops_the_retry(self):
        # A CHECK violation in a batch: the readings are tried one by one; the bad one is given up.
        self.net.remote.reject_sensor = lambda row: row["humidity"] == 3
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.net.remote.sensors), 29)
        self.assertEqual(len(self.state()["poison"]["remote"]), 1)
        # The same, but the cloud fails (503) while the readings are tried one by one: no request per reading.
        self.setUp()
        self.net.remote.reject_sensor = lambda row: row["humidity"] == 3
        calls = []

        def busy_after_the_batch(method, path, query):
            if method == "POST" and path.endswith("/sensor_data"):
                calls.append(path)
                return reply(503) if len(calls) > 2 else None
            return None
        self.net.remote.faults.append(busy_after_the_batch)
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertLessEqual(len(calls), 3, out)
        self.assertEqual(self.state()["poison"]["remote"], [])
        self.assertNotIn("local->remote", self.state()["watermark"])

    def test_a_data_error_of_one_reading_is_given_up(self):
        for status, code in ((400, "22003"), (400, "23502"), (400, "22P02")):
            with self.subTest(code=code):
                self.setUp()
                self.net.local.sensors = [{"id": 1, **reading("2026-11-26T10:00:01Z")}]
                self.cloud_answers([refuse(status, code)])
                run, out = self.run_main()
                self.assertEqual(run, 0, out)
                self.assertEqual(len(self.state()["poison"]["remote"]), 1, out)
                self.assertEqual(self.state()["watermark"]["local->remote"], "2026-11-26T10:00:01.000000Z")


if __name__ == "__main__":
    import unittest
    unittest.main()


class RescanWindowTests(ReplicateCase):
    """The watermark is where the last run ended; the next scan starts one hour before it (state.WINDOW), so a
    reading that reaches its server late, with a created_at older than the watermark, is still copied."""

    def test_a_late_reading_inside_the_window_is_copied_and_one_outside_is_not(self):
        self.net.local.sensors.append({"id": 1, **reading("2026-11-27T10:00:00Z", humidity=31)})
        self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(len(self.net.remote.sensors), 1)
        # Arrives on the Pi after the first run: 30 minutes older than the watermark (a buffered reading of
        # the ESP32), and one 2 hours older (outside the window: only --full finds it).
        self.net.local.sensors += [{"id": 2, **reading("2026-11-27T09:30:00Z", humidity=32)},
                                   {"id": 3, **reading("2026-11-27T08:00:00Z", humidity=33)}]
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(row["humidity"] for row in self.net.remote.sensors), [31, 32], out)
        self.assertEqual(self.run_main("--full")[0], 0)
        self.assertEqual(sorted(row["humidity"] for row in self.net.remote.sensors), [31, 32, 33])
