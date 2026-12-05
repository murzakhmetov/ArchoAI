"""server/change_address.sh on a temporary copy of the files it changes (findings server-11, contract-9).

  * the replicator follows the new address: REPLICA_LOCAL_PUBLIC_URL in server/replica.env (else it
    writes the old address into the links of every artifact it copies to the Pi);
  * every address of this Pi is changed (app .env, both monitoring.cpp, the Box firmware when it pointed
    at the Pi), a cloud address never (the Pi may be the second server, SUPABASE_FALLBACK_URL);
  * the script never stops without saying why, and when a check fails (no address found, a malformed
    address, no Pi address in the app .env, no database) it changes nothing.

docker, ip and hostname are replaced by fakes: no database and no network are touched.

    scripts/scripts/venv/bin/python -m pytest server/tests/test_change_address.py -v
"""
import os
import pathlib
import stat
import subprocess
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "server" / "change_address.sh"
OLD = "http://192.168.1.61:54321"
NEW = "http://10.0.0.5:54321"

FAKES = {
    # docker exec ... psql: logs the call and the SQL; FAKE_DOCKER_FAIL: no access to Docker
    "docker": """
        echo "$*" >> "$FAKE_LOG"
        if [ -n "${FAKE_DOCKER_FAIL:-}" ]; then
          echo "permission denied while trying to connect to the Docker daemon socket" >&2; exit 1
        fi
        if [ "$2" = -i ]; then cat >> "$FAKE_LOG"; echo "database links rewritten for 2 artifacts"; else echo 1; fi
        """,
    # ip -4 route get 1.1.1.1; FAKE_NO_ROUTE: a Wi-Fi without internet
    "ip": """
        if [ -n "${FAKE_NO_ROUTE:-}" ]; then echo "RTNETLINK answers: Network is unreachable" >&2; exit 2; fi
        echo "1.1.1.1 via 10.0.0.1 dev wlan0 src 10.0.0.5 uid 1000"; echo "    cache"
        """,
    "hostname": """
        [ -n "${FAKE_NO_ADDRESS:-}" ] || echo "10.0.0.6 fe80::1"
        """,
}


class ChangeAddressTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = repo = pathlib.Path(tmp.name) / "repo"
        (repo / "server").mkdir(parents=True)
        (repo / "scripts").mkdir()
        (repo / "archoai_app").mkdir()
        (repo / "box_fans").mkdir()
        (repo / "server" / "change_address.sh").write_text(SCRIPT.read_text())
        self.write("archoai_app/.env", f"SUPABASE_URL={OLD}\nSUPABASE_KEY=placeholder\nSUPABASE_FALLBACK_URL=\n")
        self.write("server/replica.env", "REPLICA_URL=https://example.supabase.co\nREPLICA_SECRET_KEY=placeholder\n"
                                         f"REPLICA_LOCAL_PUBLIC_URL={OLD}\n")
        (repo / "server" / "replica.env").chmod(0o600)  # holds the cloud's secret key
        firmware = '#define SUPABASE_URL   "http://10.21.2.124:54321/rest/v1/sensor_data"\n#define SUPABASE_KEY "placeholder"\n'
        self.write("monitoring.cpp", firmware)
        self.write("scripts/monitoring.cpp", firmware)
        self.write("box_fans/box_fans.ino", f'#define SUPABASE_URL   "{OLD}"\n#define SUPABASE_KEY   "placeholder"\n')
        self.bin = pathlib.Path(tmp.name) / "bin"
        self.bin.mkdir()
        for name, body in FAKES.items():
            (self.bin / name).write_text("#!/usr/bin/env bash\n" + textwrap.dedent(body))
            (self.bin / name).chmod(0o755)
        self.log = pathlib.Path(tmp.name) / "docker.log"
        self.log.write_text("")

    def write(self, name, text):
        (self.repo / name).write_text(text)

    def read(self, name):
        return (self.repo / name).read_text()

    def files(self):
        return {name: self.read(name) for name in ("archoai_app/.env", "server/replica.env", "monitoring.cpp",
                                                   "scripts/monitoring.cpp", "box_fans/box_fans.ino")}

    def run_script(self, *args, **fakes):
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", FAKE_LOG=str(self.log), **fakes)
        return subprocess.run(["bash", str(self.repo / "server" / "change_address.sh"), *args], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)

    def test_the_replicator_writes_links_with_the_new_address(self):
        done = self.run_script("10.0.0.5")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.read("server/replica.env"), "REPLICA_URL=https://example.supabase.co\n"
                         f"REPLICA_SECRET_KEY=placeholder\nREPLICA_LOCAL_PUBLIC_URL={NEW}\n")
        self.assertEqual(stat.S_IMODE((self.repo / "server" / "replica.env").stat().st_mode), 0o600)

    def test_every_address_of_the_pi_follows_the_address_it_has_now(self):
        done = self.run_script()  # the address of the default route (fake ip: 10.0.0.5)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.read("archoai_app/.env"), f"SUPABASE_URL={NEW}\nSUPABASE_KEY=placeholder\nSUPABASE_FALLBACK_URL=\n")
        for firmware in ("monitoring.cpp", "scripts/monitoring.cpp"):
            self.assertIn(f'"{NEW}/rest/v1/sensor_data"', self.read(firmware))
        self.assertIn(f'#define SUPABASE_URL   "{NEW}"', self.read("box_fans/box_fans.ino"))
        sql = self.log.read_text()
        self.assertIn(f"'{NEW}/storage/'", sql)  # the stored photo and model links
        self.assertIn("commit;", sql)

    def test_a_wifi_without_internet_still_finds_the_address(self):
        done = self.run_script(FAKE_NO_ROUTE="1")  # no default route: the first address of the Pi
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("SUPABASE_URL=http://10.0.0.6:54321\n", self.read("archoai_app/.env"))

    def test_a_cloud_address_is_never_replaced(self):
        cloud = "https://example-ref.supabase.co"
        self.write("archoai_app/.env", f"SUPABASE_URL={cloud}\nSUPABASE_KEY=placeholder\nSUPABASE_FALLBACK_URL={OLD}\n")
        self.write("box_fans/box_fans.ino", f'#define SUPABASE_URL   "{cloud}"\n')
        done = self.run_script("10.0.0.5")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.read("archoai_app/.env"), f"SUPABASE_URL={cloud}\nSUPABASE_KEY=placeholder\nSUPABASE_FALLBACK_URL={NEW}\n")
        self.assertEqual(self.read("box_fans/box_fans.ino"), f'#define SUPABASE_URL   "{cloud}"\n')

    def test_the_box_firmware_is_changed_only_when_it_pointed_at_this_pi(self):
        placeholder = '#define SUPABASE_URL   "http://YOUR-SUPABASE-SERVER:54321"\n'
        self.write("box_fans/box_fans.ino", placeholder)
        self.assertEqual(self.run_script("10.0.0.5").returncode, 0)
        self.assertEqual(self.read("box_fans/box_fans.ino"), placeholder)

    def test_a_failed_check_says_why_and_changes_nothing(self):
        cases = {
            "no address": ((), {"FAKE_NO_ROUTE": "1", "FAKE_NO_ADDRESS": "1"}, "pass it as an argument"),
            "malformed address": (("http://10.0.0.5:54321",), {}, "without http://"),
            "no database": (("10.0.0.5",), {"FAKE_DOCKER_FAIL": "1"}, "cannot reach the database"),
            "no Pi address in the app .env": ((), {}, "archoai_app/.env"),  # the last case: it changes the .env
        }
        for case, (args, fakes, reason) in cases.items():
            with self.subTest(case):
                if case == "no Pi address in the app .env":
                    self.write("archoai_app/.env", "SUPABASE_KEY=placeholder\n")
                before = self.files()
                done = self.run_script(*args, **fakes)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(reason, done.stdout + done.stderr)
                self.assertIn("Nothing was changed", done.stdout + done.stderr)
                self.assertEqual(self.files(), before)
                self.assertNotIn("update public.artifacts", self.log.read_text())


if __name__ == "__main__":
    unittest.main()
