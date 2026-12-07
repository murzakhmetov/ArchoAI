"""No real Wi-Fi name or password in the committed ESP32 firmware.

monitoring.cpp and its copy scripts/monitoring.cpp once defined WIFI_SSID and WIFI_PASSWORD with the real
hotspot values. The firmware now reads them from secrets.h next to it (git-ignored); the committed
secrets.example.h files hold placeholders. box_fans/box_fans.ino works the same way.

The test reads the committed firmware files and fails when one of them defines a Wi-Fi name, a Wi-Fi
password or a Firebase auth value that is not a placeholder. It never prints a value, only its first 4
characters and its length. It also checks that secrets.h is git-ignored and not tracked.

    python3 -m pytest server/tests/test_firmware_credentials.py -v
"""
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
FIRMWARE = ["monitoring.cpp", "scripts/monitoring.cpp", "box_fans/box_fans.ino",
            "secrets.example.h", "box_fans/secrets.example.h"]
SECRETS = ["secrets.h", "scripts/secrets.h", "box_fans/secrets.h"]
DEFINE = re.compile(r'^\s*#define\s+(WIFI_SSID|WIFI_PASSWORD|FIREBASE_AUTH)\s+"([^"]*)"', re.M)


# The placeholders of the secrets.example.h files: empty, or YOUR_WIFI_NAME / YOUR_WIFI_PASSWORD /
# YOUR_FIREBASE_AUTH. Nothing else counts: a real password that merely contains "your" (or is only x
# characters) is a credential and must fail the test.
PLACEHOLDER = re.compile(r"YOUR_[A-Z0-9_]+")


def is_placeholder(value):
    return value == "" or PLACEHOLDER.fullmatch(value) is not None


def masked(value):
    return f"{value[:4]!r}... (length {len(value)})"


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)


class FirmwareCredentials(unittest.TestCase):
    def test_no_real_credentials_in_committed_firmware(self):
        for relative in FIRMWARE:
            with self.subTest(relative):
                path = ROOT / relative
                if not path.exists():
                    self.skipTest(f"{relative} not in this checkout")
                found = DEFINE.findall(path.read_text(encoding="utf-8", errors="replace"))
                real = {name: masked(value) for name, value in found if not is_placeholder(value)}
                self.assertEqual(real, {}, f"{relative}: committed credentials (move them to secrets.h)")

    def test_only_the_known_placeholders_count_as_placeholders(self):
        for value in ("", "YOUR_WIFI_NAME", "YOUR_WIFI_PASSWORD", "YOUR_FIREBASE_AUTH"):
            with self.subTest(placeholder=value):
                self.assertTrue(is_placeholder(value))
        for value in ("YourSchoolWifi2026", "yourname123", "Yourtown_2026", "MyYOUR_WIFI_NAME", "YOUR_WIFI_NAME2026!",
                      "your_wifi_name", "xxxx", "Xxxxxxxx", "****", "....", "school", "Mxxxxx1"):
            with self.subTest(real=value):
                self.assertFalse(is_placeholder(value))

    def test_secrets_h_is_git_ignored_and_not_tracked(self):
        if shutil.which("git") and git("rev-parse", "--is-inside-work-tree").stdout.strip() == "true":
            for relative in SECRETS:
                with self.subTest(relative):
                    self.assertEqual(git("check-ignore", "-q", relative).returncode, 0, f"{relative} is not git-ignored")
            tracked = [name for name in git("ls-files").stdout.splitlines() if pathlib.PurePosixPath(name).name == "secrets.h"]
            self.assertEqual(tracked, [], "secrets.h is committed: git rm --cached it and change the password")
        else:
            lines = {line.strip() for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()}
            self.assertTrue(lines & {"secrets.h", "**/secrets.h"}, ".gitignore does not ignore secrets.h")


if __name__ == "__main__":
    unittest.main()
