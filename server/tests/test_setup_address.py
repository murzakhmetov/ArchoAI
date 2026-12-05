"""server/setup.sh: finding the Pi's address (step 4/4) must not end the script silently under set -e.

Only that step is run (cut out of the script), with ip and hostname replaced by fakes.

    python -m unittest discover -s server/tests -p 'test_setup_address.py'
"""
import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "server" / "setup.sh"


def address_step():
    """The lines of setup.sh from the first LAN_IP= up to and including the check that follows."""
    lines = SCRIPT.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("LAN_IP="))
    end = next(i for i in range(start, len(lines)) if lines[i].startswith("python3 -I"))
    return "\n".join(lines[start:end])


class AddressStepTests(unittest.TestCase):
    def run_step(self, ip_script, hostname_script):
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in (("ip", ip_script), ("hostname", hostname_script)):
                path = pathlib.Path(tmp, name)
                path.write_text("#!/bin/sh\n" + body + "\n")
                path.chmod(0o755)
            env = dict(os.environ, PATH=f"{tmp}:/usr/bin:/bin")
            return subprocess.run(["bash", "-c", f'set -euo pipefail\n{address_step()}\necho "LAN_IP=$LAN_IP"'],
                                  env=env, capture_output=True, text=True, timeout=30)

    def test_the_address_of_the_default_route_is_used(self):
        result = self.run_step('echo "1.1.1.1 via 10.0.0.1 dev wlan0 src 10.0.0.5 uid 1000"', "exit 1")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "LAN_IP=10.0.0.5"), result.stderr)

    def test_without_a_route_hostname_gives_the_address(self):
        result = self.run_step("exit 2", 'echo "192.168.1.61 fe80::1"')
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "LAN_IP=192.168.1.61"), result.stderr)

    def test_no_address_at_all_says_why_instead_of_exiting_silently(self):
        # ip fails (no Wi-Fi yet) and hostname -I prints nothing: set -e used to end the script with no message
        result = self.run_step('echo "RTNETLINK answers: Network is unreachable" >&2; exit 2', "exit 1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot find this Pi's address", result.stderr)


if __name__ == "__main__":
    unittest.main()
