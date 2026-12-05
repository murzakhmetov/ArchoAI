"""server/check_all.sh checks that the Pi's clock follows network time (finding contract-15).

sensor_data, box_data and scanner rows are stamped with the Pi's clock. Without network time (no RTC
battery, a classroom without internet) the date is wrong and the app's 24 h window shows nothing. The
test runs the clock() step of check_all.sh, unchanged, with a stand-in timedatectl on PATH.

    python3 -m pytest server/tests/test_check_all_clock.py -v
"""
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")


def clock_step():
    text = (ROOT / "server" / "check_all.sh").read_text()
    body = re.search(r"^clock\(\) \{\n.*?^\}\n", text, re.S | re.M)
    if not body:
        raise AssertionError("clock() not found in server/check_all.sh")
    return body.group(0)


def fake_timedatectl(output, status=0):
    return f'#!/bin/sh\n# stand-in: "timedatectl show -p NTPSynchronized --value"\n[ "$1 $2 $3 $4" = "show -p NTPSynchronized --value" ] || exit 9\n' \
           f'echo "{output}"\nexit {status}\n'


@unittest.skipUnless(BASH, "needs bash")
class ClockStepTests(unittest.TestCase):

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()

    def run_step(self, timedatectl=None):
        if timedatectl is not None:
            tool = self.bin / "timedatectl"
            tool.write_text(timedatectl)
            tool.chmod(0o755)
        # only the stand-in directory and the system tools date needs; no real timedatectl
        env = {"PATH": f"{self.bin}:/usr/bin:/bin" if timedatectl is not None else str(self.bin)}
        script = 'skip() { echo "$1"; exit 77; }\n' + clock_step() + "clock\n"
        done = subprocess.run([BASH, "-c", script], env=env, capture_output=True, text=True, timeout=30)
        return done.returncode, done.stdout + done.stderr

    def test_a_synchronised_clock_passes(self):
        code, output = self.run_step(fake_timedatectl("yes"))
        self.assertEqual(code, 0, output)

    def test_an_unsynchronised_clock_fails_with_the_fix(self):
        code, output = self.run_step(fake_timedatectl("no"))
        self.assertEqual(code, 1, output)
        self.assertIn("sudo timedatectl set-ntp true", output)
        self.assertIn("sudo date -s", output)

    def test_without_timedatectl_the_step_is_skipped(self):
        code, output = self.run_step(None)
        self.assertEqual(code, 77, output)
        self.assertIn("timedatectl", output.strip().splitlines()[-1])

    def test_a_timedatectl_that_cannot_tell_is_skipped_not_failed(self):
        code, output = self.run_step(fake_timedatectl("", status=1))
        self.assertEqual(code, 77, output)
        code, output = self.run_step(fake_timedatectl(""))
        self.assertEqual(code, 77, output)

    def test_the_step_is_part_of_check_all(self):
        text = (ROOT / "server" / "check_all.sh").read_text()
        self.assertRegex(text, r'(?m)^step "[^"]*clock[^"]*"\s+clock$')


if __name__ == "__main__":
    unittest.main()
