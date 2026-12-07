"""Behaviour of the ESP32 firmware, run on the host (round 5 findings r5-6, r5-20, r5-21).

The real firmware files are compiled with g++ against the stand-in Arduino headers of
test_firmware_stubs.py and their real loop() runs on a fake clock:

  r5-6   monitoring.cpp: a DS18B20 that has just powered up answers 85.0 C. That is not a soil
         temperature: it is read once more, and if it is still 85.0 the soil value goes out as null
         (the existing no-reading path) and the OLED shows "--". The disconnected value stays null.
  r5-20  box_fans.ino: the auto fans switched on every reading around a threshold. Now they switch up at
         the old thresholds and down 1 C / 2 % lower.
  r5-21  box_fans.ino: after the DHT stops answering the last reading kept being posted with a fresh
         time for the whole 30 s grace period of the fans. Now nothing is posted after 10 s.

The tests skip when g++ is missing.

    python3 -m pytest server/tests/test_firmware_behaviour.py -v
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_firmware_stubs as stubs  # noqa: E402

GXX = stubs.GXX

MONITORING_HARNESS = r'''
#include "monitoring.cpp"
#include <sstream>
// usage: harness <ds18b20 answers, comma separated> (the last one repeats)
int main(int argc, char **argv) {
  std::vector<float> answers;
  std::stringstream list(argv[1]);
  std::string item;
  while (std::getline(list, item, ',')) answers.push_back(strtof(item.c_str(), nullptr));
  size_t next = 0;
  fake::w().ds_temperature = [&] { float v = answers[next < answers.size() ? next : answers.size() - 1]; next++; return v; };
  setup();
  loop();
  printf("requests=%d\n", fake::w().ds_requests);
  for (auto &p : fake::w().posts) printf("body=%s\n", p.body.c_str());
  printf("oled=%s\n", fake::w().oled.c_str());
  return 0;
}
'''

BOX_HARNESS = r'''
#include "box_fans.ino"
#include <iostream>
#include <sstream>
// usage:
//   harness levels                     reads "temperature humidity" lines on stdin, prints the fan power of each
//   harness jitter <ms> <ta> <tb> <ha> <hb>   runs loop() for <ms>; the DHT answers ta/ha and tb/hb in turn every 2 s
//   harness lose <ms> <t> <h> <at>     runs loop() for <ms>; the DHT answers t/h until <at> ms, then nothing
//   harness slow <ms> <t> <h> <delay>  runs loop() for <ms>; the DHT answers t/h, every Firebase request takes <delay> ms
// run modes print "F <ms> <fan power>" after every loop() and "P <ms> <url>" for every POST to the database
int main(int argc, char **argv) {
  std::string mode = argv[1];
  setup();
  if (mode == "levels") {
    std::string t, h;
    while (std::cin >> t >> h) {
      temperature = strtof(t.c_str(), nullptr);
      humidity = strtof(h.c_str(), nullptr);
      applyFans();
      printf("%d\n", fanPower);
    }
    return 0;
  }
  unsigned long total = strtoul(argv[2], nullptr, 10);
  if (mode == "jitter") {
    float ta = strtof(argv[3], nullptr), tb = strtof(argv[4], nullptr);
    float ha = strtof(argv[5], nullptr), hb = strtof(argv[6], nullptr);
    fake::w().dht_temperature = [=] { return (millis() / 2000) % 2 == 0 ? ta : tb; };
    fake::w().dht_humidity = [=] { return (millis() / 2000) % 2 == 0 ? ha : hb; };
  } else if (mode == "slow") {
    float t = strtof(argv[3], nullptr), h = strtof(argv[4], nullptr);
    unsigned long slow = strtoul(argv[5], nullptr, 10);
    fake::w().dht_temperature = [=] { return t; };
    fake::w().dht_humidity = [=] { return h; };
    fake::w().http_delay_ms = [=](const std::string &url) { return url.find("box_data") == std::string::npos ? slow : 0UL; };
  } else {
    float t = strtof(argv[3], nullptr), h = strtof(argv[4], nullptr);
    unsigned long at = strtoul(argv[5], nullptr, 10);
    fake::w().dht_temperature = [=] { return millis() < at ? t : NAN; };
    fake::w().dht_humidity = [=] { return millis() < at ? h : NAN; };
  }
  unsigned long start = millis();
  while (millis() - start < total) {
    loop();
    printf("F %lu %d\n", millis(), fanPower);
  }
  for (auto &p : fake::w().posts)
    if (p.method == "POST" && p.url.find("box_data") != std::string::npos) printf("P %lu %s\n", p.at, p.url.c_str());
  return 0;
}
'''


def each_copy(test):
    """Run a test once for each copy of the firmware file (the test gets the file's path)."""
    def wrapper(self):
        for firmware in self.FILES:
            with self.subTest(firmware=firmware):
                test(self, firmware)
    wrapper.__name__ = test.__name__
    wrapper.__doc__ = test.__doc__
    return wrapper


def compile_harness(tmp, firmware, staged_name, harness_source, binary):
    stubs.write_stubs(tmp)
    stubs.stage_firmware(tmp, firmware, staged_name)
    (tmp / "harness.cpp").write_text(harness_source)
    run = subprocess.run([GXX, "-std=gnu++17", "-O0", f"-I{tmp}", str(tmp / "harness.cpp"), str(tmp / "stub_globals.cpp"),
                          "-o", str(tmp / binary)], capture_output=True, text=True, timeout=240)
    if run.returncode != 0:
        raise AssertionError(f"{firmware} does not compile against the stand-ins:\n{run.stderr}")
    return tmp / binary


@unittest.skipUnless(GXX, "needs g++")
class SoilTemperatureTests(unittest.TestCase):
    """r5-6: the DS18B20 power-on value 85.0 C and the disconnected value are not soil temperatures."""

    FILES = ["monitoring.cpp", "scripts/monitoring.cpp"]

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        cls.binary = {}
        for firmware in cls.FILES:
            directory = cls.tmp / firmware.replace("/", "_")
            directory.mkdir()
            cls.binary[firmware] = compile_harness(directory, firmware, "monitoring.cpp", MONITORING_HARNESS, "run")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_loop(self, firmware, answers):
        done = subprocess.run([str(self.binary[firmware]), answers], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line and not line.startswith("body"))
        bodies = [line[5:] for line in done.stdout.splitlines() if line.startswith("body=")]
        self.assertEqual(len(bodies), 1, done.stdout)
        return int(lines["requests"]), bodies[0], lines["oled"]

    @each_copy
    def test_power_on_value_twice_is_not_posted_or_shown(self, firmware):
        requests, body, oled = self.run_loop(firmware, "85,85")
        self.assertIn('"soil_temperature":null', body)
        self.assertNotIn("85.0", body)
        self.assertIn("Soil T: --", oled)
        self.assertNotIn("85.0", oled)
        self.assertEqual(requests, 2, "the probe is asked once more before giving up")

    @each_copy
    def test_power_on_value_then_a_real_reading_posts_the_real_reading(self, firmware):
        requests, body, oled = self.run_loop(firmware, "85,21.5")
        self.assertIn('"soil_temperature":21.50', body)
        self.assertIn("Soil T: 21.5 C", oled)
        self.assertEqual(requests, 2)

    @each_copy
    def test_normal_reading_is_unchanged_and_not_read_twice(self, firmware):
        requests, body, oled = self.run_loop(firmware, "18.5")
        self.assertIn('"soil_temperature":18.50', body)
        self.assertIn("Soil T: 18.5 C", oled)
        self.assertEqual(requests, 1)

    @each_copy
    def test_probe_not_answering_and_out_of_range_values_are_still_null(self, firmware):
        for answer in ("-127", "-60", "125.5"):
            requests, body, oled = self.run_loop(firmware, answer)
            self.assertIn('"soil_temperature":null', body, answer)
            self.assertIn("Soil T: --", oled, answer)
            self.assertEqual(requests, 1)

    @each_copy
    def test_other_values_near_the_power_on_value_are_real_readings(self, firmware):
        for answer, text in (("84.9", "84.90"), ("85.1", "85.10")):
            _, body, _ = self.run_loop(firmware, answer)
            self.assertIn(f'"soil_temperature":{text}', body)

    def test_both_copies_of_the_firmware_are_identical(self):
        self.assertEqual((stubs.ROOT / "monitoring.cpp").read_bytes(), (stubs.ROOT / "scripts" / "monitoring.cpp").read_bytes())


@unittest.skipUnless(GXX, "needs g++")
class BoxFansTests(unittest.TestCase):
    """r5-20 (fan hysteresis) and r5-21 (no frozen readings posted as fresh rows)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        cls.binary = compile_harness(cls.tmp, "box_fans/box_fans.ino", "box_fans.ino", BOX_HARNESS, "box")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_box(self, *args, stdin=""):
        done = subprocess.run([str(self.binary), *map(str, args)], input=stdin, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return done.stdout.splitlines()

    def levels(self, *readings):
        """Fan power after each (temperature, humidity) reading, one run of the firmware from fan off."""
        stdin = "".join(f"{t} {h}\n" for t, h in readings)
        return [int(line) for line in self.run_box("levels", stdin=stdin)]

    def changes(self, powers):
        return sum(1 for a, b in zip(powers, powers[1:]) if a != b)

    # --- r5-20: hysteresis -----------------------------------------------------------------------

    def test_switch_on_points_are_unchanged(self):
        cases = [((24.9, 50), 0), ((25, 50), 60), ((22, 59), 0), ((22, 60), 60), ((27.9, 50), 60), ((28, 50), 100),
                 ((22, 69), 60), ((22, 70), 100), ((25, 70), 100), ((28, 60), 100), ((20, 40), 0), (("nan", "nan"), 100)]
        for reading, expected in cases:
            with self.subTest(reading=reading):
                self.assertEqual(self.levels(reading), [expected])

    def test_temperature_jitter_at_25_does_not_chatter(self):
        readings = [(25, 50), (24, 50), (25, 50), (24, 50), (25, 50), (24, 50)]
        self.assertEqual(self.levels(*readings), [60] * 6)

    def test_fans_go_off_below_24_and_come_back_at_25(self):
        readings = [(25, 50), (24, 50), (23.9, 50), (24, 50), (24.9, 50), (25, 50)]
        self.assertEqual(self.levels(*readings), [60, 60, 0, 0, 0, 60])

    def test_humidity_jitter_at_60_does_not_chatter(self):
        readings = [(22, 60), (22, 59), (22, 60), (22, 58), (22, 57.9), (22, 59), (22, 60)]
        self.assertEqual(self.levels(*readings), [60, 60, 60, 60, 0, 0, 60])

    def test_100_percent_drops_to_60_below_27_and_68(self):
        readings = [(28, 50), (27, 50), (26.9, 50), (27.9, 50), (28, 50)]
        self.assertEqual(self.levels(*readings), [100, 100, 60, 60, 100])
        readings = [(22, 70), (22, 68), (22, 67.9), (22, 69.9), (22, 70)]
        self.assertEqual(self.levels(*readings), [100, 100, 60, 60, 100])

    def test_100_percent_can_drop_straight_to_off(self):
        self.assertEqual(self.levels((28, 50), (20, 40)), [100, 0])

    def test_a_lost_sensor_leaves_nothing_to_hold_on_to(self):
        # same as before the change: after the sensor comes back at 24.5 C the fans stay off
        self.assertEqual(self.levels((26, 50), ("nan", "nan"), (24.5, 50)), [60, 100, 0])

    def test_loop_with_dht11_jitter_switches_at_most_once_per_threshold(self):
        # DHT11 answers 24/25 C (or 59/60 %, or 27/28 C) in turn every 2 s, for 2 minutes
        for args, limit in (((24, 25, 50, 50), 1), ((22, 22, 59, 60), 1), ((27, 28, 50, 50), 2)):
            with self.subTest(readings=args):
                lines = self.run_box("jitter", 120000, *args)
                powers = [int(line.split()[2]) for line in lines if line.startswith("F ")]
                self.assertLessEqual(self.changes(powers), limit, f"fan power changed {self.changes(powers)} times")

    # --- r5-21: no frozen readings as fresh rows -------------------------------------------------

    def test_readings_are_posted_every_5_seconds_while_the_sensor_works(self):
        lines = self.run_box("lose", 60000, 22, 50, 10 ** 9)
        times = [int(line.split()[1]) for line in lines if line.startswith("P ")]
        self.assertGreaterEqual(len(times), 10)
        self.assertTrue(all(b - a >= 5000 for a, b in zip(times, times[1:])), times)

    def test_nothing_is_posted_10_seconds_after_the_last_good_read(self):
        lines = self.run_box("lose", 70000, 26, 50, 20000)
        times = [int(line.split()[1]) for line in lines if line.startswith("P ")]
        self.assertGreaterEqual(len(times), 3, "readings before the loss are posted")
        self.assertLess(max(times), 20000 + 10000, f"frozen readings posted at {times}")

    def test_readings_are_still_posted_when_firebase_is_slow(self):
        # A Firebase request that times out takes ~5 s. The reading taken at the top of loop() was then
        # 10 s old when sendReadings() compared it with millis() again, and no reading was ever posted.
        lines = self.run_box("slow", 60000, 22, 50, 5000)
        times = [int(line.split()[1]) for line in lines if line.startswith("P ")]
        self.assertGreaterEqual(len(times), 3, f"readings posted at {times}")

    def test_fans_still_use_the_old_value_during_the_30_second_grace_period(self):
        lines = self.run_box("lose", 70000, 26, 50, 20000)
        power = {}
        for line in lines:
            if line.startswith("F "):
                _, now, value = line.split()
                power[int(now)] = int(value)
        at = lambda ms: power[min(power, key=lambda k: abs(k - ms))]
        self.assertEqual(at(25000), 60)   # 5 s after the loss: still the 26 C reading
        self.assertEqual(at(45000), 60)   # 25 s after the loss: still inside the 30 s
        self.assertEqual(at(60000), 100)  # sensor counts as lost: ventilate


if __name__ == "__main__":
    unittest.main()
