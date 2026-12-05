"""The ESP32 build on the Pi uses the Wi-Fi settings of secrets.h.

monitoring.cpp reads the Wi-Fi name and password from the git-ignored secrets.h next to it and stops the
build with an error when that file is missing. server/esp32.sh builds a copy of monitoring.cpp in a folder
outside the repository and the "ESP32 firmware" step of server/check_all.sh builds one in its logs folder,
so both must put secrets.h next to that copy. An old copy in the PlatformIO build folder must not be used
once secrets.h is gone, and no copy may stay in the logs folder (it is kept and may be shared).

The tests run esp32.sh and the esp32() step in a temporary repository with stand-ins for PlatformIO and
arduino-cli that only list the files they were asked to build. No toolchain, board or network is needed,
and the stand-in secrets.h holds placeholders only.

    python3 -m pytest server/tests/test_esp32_build.py -v
"""
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
FIRMWARE = '// stand-in for monitoring.cpp\n#include "secrets.h"\n'
SECRETS = '#define WIFI_SSID "YOUR_WIFI_NAME"\n#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"\n'
FAKE_PIO = '#!/bin/sh\n# stand-in for PlatformIO: "pio run -d <project>" lists the sources\necho "pio $*"\nls "$3/src"\n'
FAKE_ARDUINO_CLI = """#!/bin/sh
# stand-in for arduino-cli: has the ESP32 core; "compile --fqbn <board> <sketch>" needs secrets.h
case "$1" in
  core) echo "esp32:esp32 3.0.7 3.0.7 esp32" ;;
  compile) ls "$4"; test -f "$4/secrets.h" ;;
esac
"""


def esp32_step():
    text = (ROOT / "server" / "check_all.sh").read_text()
    body = re.search(r"^esp32\(\) \{\n.*?^\}\n", text, re.S | re.M)
    if not body:
        raise AssertionError("esp32() not found in server/check_all.sh")
    return body.group(0)


def executable(path, text):
    path.write_text(text)
    path.chmod(0o755)
    return path


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class Esp32BuildTests(unittest.TestCase):

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        (self.repo / "server").mkdir(parents=True)
        (self.repo / "scripts").mkdir()
        shutil.copy(ROOT / "server" / "esp32.sh", self.repo / "server" / "esp32.sh")
        for name in ("monitoring.cpp", "scripts/monitoring.cpp"):
            (self.repo / name).write_text(FIRMWARE)
        self.build = self.tmp / "build"
        self.home = self.tmp / "home"   # no PlatformIO in ~/.local/opt, so check_all.sh takes arduino-cli
        self.home.mkdir()
        self.logs = self.tmp / "logs"
        self.logs.mkdir()
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        executable(bin_dir / "arduino-cli", FAKE_ARDUINO_CLI)
        self.pio = executable(self.tmp / "pio", FAKE_PIO)
        self.env = {key: value for key, value in os.environ.items() if key != "QUICK"}
        self.env.update(PIO=str(self.pio), ARCHOAI_ESP32_BUILD=str(self.build), HOME=str(self.home),
                        REPO=str(self.repo), LOGS=str(self.logs), PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def run_bash(self, *args):
        done = subprocess.run(["bash", *args], env=self.env, capture_output=True, text=True, timeout=60)
        return done.returncode, done.stdout + done.stderr

    def run_step(self):
        return self.run_bash("-c", 'skip() { echo "$1"; exit 77; }\n' + esp32_step() + "esp32\n")

    def test_esp32_sh_builds_with_secrets_h(self):
        (self.repo / "secrets.h").write_text(SECRETS)
        code, output = self.run_bash(str(self.repo / "server" / "esp32.sh"), "build")
        self.assertEqual(code, 0, output)
        self.assertIn(f"pio run -d {self.build}", output)
        self.assertEqual((self.build / "src" / "monitoring.cpp").read_text(), FIRMWARE)
        self.assertEqual((self.build / "src" / "secrets.h").read_text(), SECRETS)

    def test_esp32_sh_drops_an_old_copy_once_secrets_h_is_gone(self):
        (self.build / "src").mkdir(parents=True)
        (self.build / "src" / "secrets.h").write_text(SECRETS)
        code, output = self.run_bash(str(self.repo / "server" / "esp32.sh"), "build")
        self.assertEqual(code, 0, output)   # the stand-in does not compile; PlatformIO stops at the #error
        self.assertFalse((self.build / "src" / "secrets.h").exists(), output)

    def test_check_all_step_builds_with_secrets_h_and_leaves_no_copy(self):
        (self.repo / "secrets.h").write_text(SECRETS)
        code, output = self.run_step()
        self.assertEqual(code, 0, output)
        self.assertIn("secrets.h", output)   # listed by the stand-in compile
        self.assertTrue((self.logs / "monitoring" / "monitoring.ino").exists())
        self.assertFalse((self.logs / "monitoring" / "secrets.h").exists())

    def test_check_all_step_skips_without_secrets_h(self):
        code, output = self.run_step()
        self.assertEqual(code, 77, output)   # check_all.sh reports SKIP with the last line
        self.assertIn("cp secrets.example.h secrets.h", output.strip().splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
