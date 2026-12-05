"""server/check_all.sh compiles the Box fans sketch (box_fans/box_fans.ino) like the ESP32 monitor (finding tests-15).

The step copies box_fans.ino and a secrets.h into a sketch folder named box_fans (arduino-cli wants the
folder to carry the sketch's name), compiles it for the ESP32 and removes secrets.h again (the logs
folder is kept and may be shared). A compile needs no real Wi-Fi data, so without box_fans/secrets.h the
placeholder file secrets.example.h is used. The tests run the box_fans() step of check_all.sh, unchanged,
in a temporary repository with a stand-in arduino-cli that lists the sketch folder. No toolchain needed.

    python3 -m pytest server/tests/test_box_fans_build.py -v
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
SKETCH = '// stand-in for box_fans.ino\n#include "secrets.h"\n'
PLACEHOLDER = '#define WIFI_SSID "YOUR_WIFI_NAME"\n#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"\n'
REAL = '#define WIFI_SSID "x"\n#define WIFI_PASSWORD "stand-in-secret"\n'
FAKE_ARDUINO_CLI = """#!/bin/sh
# stand-in for arduino-cli: has the ESP32 core; "compile --fqbn <board> <sketch>" needs secrets.h and a
# sketch folder that carries the sketch's name
case "$1" in
  core) echo "esp32:esp32 3.0.7 3.0.7 esp32" ;;
  compile) echo "compile $2 $3 $4"; ls "$4"; test -f "$4/secrets.h" && test "$(basename "$4")" = box_fans && test -f "$4/box_fans.ino"
           echo "secrets.h holds: $(cat "$4/secrets.h")" ;;
esac
"""
FAKE_FAILING_ARDUINO_CLI = """#!/bin/sh
case "$1" in
  core) echo "esp32:esp32 3.0.7 3.0.7 esp32" ;;
  compile) echo "fatal error: DHT.h: No such file or directory"; exit 1 ;;
esac
"""


def box_fans_step():
    text = (ROOT / "server" / "check_all.sh").read_text()
    body = re.search(r"^box_fans\(\) \{\n.*?^\}\n", text, re.S | re.M)
    if not body:
        raise AssertionError("box_fans() not found in server/check_all.sh")
    return body.group(0)


@unittest.skipUnless(BASH, "needs bash")
class BoxFansBuildTests(unittest.TestCase):

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        (self.repo / "box_fans").mkdir(parents=True)
        (self.repo / "box_fans" / "box_fans.ino").write_text(SKETCH)
        (self.repo / "box_fans" / "secrets.example.h").write_text(PLACEHOLDER)
        self.logs = self.tmp / "logs"
        self.logs.mkdir()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()

    def with_arduino_cli(self):
        tool = self.bin / "arduino-cli"
        tool.write_text(FAKE_ARDUINO_CLI)
        tool.chmod(0o755)

    def run_step(self, quick=False):
        env = {"PATH": f"{self.bin}:/usr/bin:/bin", "REPO": str(self.repo), "LOGS": str(self.logs)}
        if quick:
            env["QUICK"] = "1"
        script = 'skip() { echo "$1"; exit 77; }\n' + box_fans_step() + "box_fans\n"
        done = subprocess.run([BASH, "-c", script], env=env, capture_output=True, text=True, timeout=60)
        return done.returncode, done.stdout + done.stderr

    def test_the_sketch_is_compiled_with_the_placeholder_secrets_and_none_is_left(self):
        self.with_arduino_cli()
        code, output = self.run_step()
        self.assertEqual(code, 0, output)
        self.assertIn("box_fans.ino", output)
        self.assertIn("secrets.h", output)
        self.assertIn("YOUR_WIFI_NAME", output)
        self.assertTrue((self.logs / "box_fans" / "box_fans.ino").exists())
        self.assertFalse((self.logs / "box_fans" / "secrets.h").exists())

    def test_a_real_secrets_h_is_used_when_there_is_one_and_removed_afterwards(self):
        self.with_arduino_cli()
        (self.repo / "box_fans" / "secrets.h").write_text(REAL)
        code, output = self.run_step()
        self.assertEqual(code, 0, output)
        self.assertIn("stand-in-secret", output)
        self.assertFalse((self.logs / "box_fans" / "secrets.h").exists())
        self.assertTrue((self.repo / "box_fans" / "secrets.h").exists(), "the repository copy stays")

    def test_a_failing_compile_fails_the_step_and_still_removes_secrets_h(self):
        self.with_arduino_cli()
        (self.bin / "arduino-cli").write_text(FAKE_FAILING_ARDUINO_CLI)
        code, output = self.run_step()
        self.assertEqual(code, 1, output)
        self.assertFalse((self.logs / "box_fans" / "secrets.h").exists())

    def test_without_arduino_cli_or_in_quick_mode_the_step_is_skipped(self):
        code, output = self.run_step()
        self.assertEqual(code, 77, output)
        self.with_arduino_cli()
        code, output = self.run_step(quick=True)
        self.assertEqual(code, 77, output)
        self.assertIn("QUICK", output)

    def test_the_step_is_part_of_check_all(self):
        text = (ROOT / "server" / "check_all.sh").read_text()
        self.assertRegex(text, r'(?m)^step "[^"]*Box fans[^"]*"\s+box_fans$')


if __name__ == "__main__":
    unittest.main()
