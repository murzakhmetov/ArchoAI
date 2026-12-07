"""server/check_all.sh: the "server services" step must fail for a stack that is down (finding r5-7), and the
live suites must fail, not skip, when check_all.sh runs on the Pi without a server (finding r5-8).

archoai-supabase.service is a oneshot that stays active after the containers died, so services() looks at
`docker ps` itself. The test runs services() of check_all.sh, unchanged, with stand-in systemctl and docker.

    python3 -m pytest server/tests/test_check_all_services.py -v
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")
RUN_SUITE = ROOT / "server" / "tests" / "run_suite.py"

HEALTHY = "supabase_db_ArchoAI Up 2 hours (healthy)\nsupabase_auth_ArchoAI Up 2 hours (healthy)\nsupabase_rest_ArchoAI Up 2 hours\n"


def services_step():
    text = (ROOT / "server" / "check_all.sh").read_text()
    body = re.search(r"^services\(\) \{\n.*?^\}\n", text, re.S | re.M)
    if not body:
        raise AssertionError("services() not found in server/check_all.sh")
    return body.group(0)


@unittest.skipUnless(BASH, "needs bash")
class ServicesStepTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "systemctl").write_text("#!/bin/sh\nexit 0\n")  # both units active
        (bin_dir / "docker").write_text(
            '#!/bin/sh\n'
            'case "$*" in *Ports*) printf "%s" "$FAKE_PORTS"; exit "${FAKE_RC:-0}";; esac\n'
            'printf "%s" "$FAKE_PS"; [ -z "${FAKE_ERR:-}" ] || echo "$FAKE_ERR" >&2; exit "${FAKE_RC:-0}"\n')
        for tool in ("systemctl", "docker"):
            (bin_dir / tool).chmod(0o755)
        self.bin = bin_dir

    def run_step(self, ps, ports="127.0.0.1:54321->8000/tcp\n", rc=0, err=""):
        env = {"PATH": f"{self.bin}:/usr/bin:/bin", "FAKE_PS": ps, "FAKE_PORTS": ports, "FAKE_RC": str(rc), "FAKE_ERR": err}
        script = "set -uo pipefail\n" + services_step() + "services\n"
        done = subprocess.run([BASH, "-c", script], env=env, capture_output=True, text=True, timeout=30)
        return done.returncode, done.stdout + done.stderr

    def test_a_healthy_stack_passes(self):
        code, output = self.run_step(HEALTHY)
        self.assertEqual(code, 0, output)

    def test_a_docker_warning_on_stderr_does_not_fail_a_healthy_stack(self):
        code, output = self.run_step(HEALTHY, err="WARNING: Error loading config file: /root/.docker/config.json")
        self.assertEqual(code, 0, output)

    def test_an_unhealthy_container_fails(self):
        code, output = self.run_step(HEALTHY + "supabase_storage_ArchoAI Up 2 minutes (unhealthy)\n")
        self.assertEqual(code, 1, output)
        self.assertIn("supabase_storage_ArchoAI", output)

    def test_a_container_still_starting_fails(self):
        code, output = self.run_step(HEALTHY + "supabase_kong_ArchoAI Up 5 seconds (health: starting)\n")
        self.assertEqual(code, 1, output)

    def test_no_container_at_all_fails(self):
        code, output = self.run_step("")
        self.assertEqual(code, 1, output)
        self.assertIn("no Supabase container", output)

    def test_docker_failing_fails(self):
        code, output = self.run_step("", rc=1, err="Cannot connect to the Docker daemon")
        self.assertEqual(code, 1, output)
        self.assertIn("docker ps failed", output)

    def test_a_port_published_on_all_interfaces_fails(self):
        code, output = self.run_step(HEALTHY, ports="0.0.0.0:54321->8000/tcp\n")
        self.assertEqual(code, 1, output)
        self.assertIn("published on all interfaces", output)


@unittest.skipUnless(BASH, "needs bash")
class RequireServerTests(unittest.TestCase):
    """check_all.sh sets ARCHOAI_REQUIRE_SERVER=1: a live suite without a reachable server is a FAIL there,
    and stays a SKIP everywhere else (CI, a laptop)."""

    def run_api_suite(self, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith("ARCHOAI_")}
        # Port 9 (discard) refuses the connection at once; the keys are placeholders, nothing is sent to a real server.
        env.update(ARCHOAI_SERVER_URL="http://127.0.0.1:9", ARCHOAI_PUBLISHABLE_KEY="x", ARCHOAI_SECRET_KEY="y",
                   PYTHONDONTWRITEBYTECODE="1", **extra)
        done = subprocess.run([sys.executable, str(RUN_SUITE), str(ROOT / "server" / "tests"), "test_server_api.py"],
                              env=env, capture_output=True, text=True, timeout=120)
        return done.returncode, done.stdout + done.stderr

    def test_an_unreachable_server_is_a_skip_by_default(self):
        code, output = self.run_api_suite()
        self.assertEqual(code, 77, output)

    def test_an_unreachable_server_fails_when_the_server_is_required(self):
        code, output = self.run_api_suite(ARCHOAI_REQUIRE_SERVER="1")
        self.assertEqual(code, 1, output)
        self.assertIn("not reachable", output)

    def test_check_all_requires_the_server_unless_told_otherwise(self):
        text = (ROOT / "server" / "check_all.sh").read_text()
        self.assertRegex(text, r'(?m)^export ARCHOAI_REQUIRE_SERVER="\$\{ARCHOAI_REQUIRE_SERVER:-1\}"$')


if __name__ == "__main__":
    unittest.main()
