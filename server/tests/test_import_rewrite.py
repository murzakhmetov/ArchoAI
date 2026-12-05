"""server/import_from_cloud.py points every link of an imported artifact at the Pi (finding photo_urls).

artifacts.image_path and model_url were rewritten, artifacts.photo_urls (the six angle photos, a text[])
was not: after an import the app on the Pi showed the main photo but loaded the other angles from the
cloud. rewrite_sql() builds the statements; the tests run them on a throwaway PostgreSQL (as a normal
user: PostgreSQL refuses to run as root; skipped without PostgreSQL) and check the text itself.

    python3 -m pytest server/tests/test_import_rewrite.py -v
"""
import importlib.util
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "supabase" / "tests"))

spec = importlib.util.spec_from_file_location("import_from_cloud", ROOT / "server" / "import_from_cloud.py")
imp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(imp)

PI = "http://192.168.1.61:54321"
CLOUD = "https://abcdefghijklmnopqrst.supabase.co"
PHOTO = "/storage/v1/object/public/artifact-images/artifacts/a1_{}.jpg"


class RewriteTextTests(unittest.TestCase):

    def test_every_link_column_is_rewritten(self):
        sql = imp.rewrite_sql(PI, CLOUD)
        for column in ("image_path", "model_url", "photo_urls"):
            self.assertIn(f"update public.artifacts set {column} =", sql)

    def test_the_addresses_are_quoted_as_sql_text(self):
        sql = imp.rewrite_sql("http://pi'host:54321", "https://x'y.supabase.co")
        self.assertIn("'http://pi''host:54321'", sql)
        self.assertIn("'https://x''y.supabase.co/%'", sql)


def throwaway_postgres():
    try:
        from test_migrations import pg_programs
    except ImportError:
        return None
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return None
    return pg_programs()


@unittest.skipUnless(throwaway_postgres(), "needs PostgreSQL's server programs and a normal user (not root)")
class RewriteOnPostgresTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from test_migrations import free_port
        cls.programs = throwaway_postgres()
        cls.tmp = tempfile.mkdtemp(prefix="archoai-import-")
        cls.port = free_port()
        data = os.path.join(cls.tmp, "data")
        subprocess.run([str(cls.programs["initdb"]), "-D", data, "-U", "postgres", "--auth=trust", "-E", "UTF8",
                        "--no-locale"], check=True, capture_output=True)
        subprocess.run([str(cls.programs["pg_ctl"]), "-D", data, "-l", os.path.join(cls.tmp, "log"), "-w", "-o",
                        f"-p {cls.port} -c listen_addresses=127.0.0.1 -c unix_socket_directories= -c fsync=off",
                        "start"], check=True, capture_output=True)
        cls.data = data

    @classmethod
    def tearDownClass(cls):
        subprocess.run([str(cls.programs["pg_ctl"]), "-D", cls.data, "-m", "immediate", "stop"], capture_output=True)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def sql(self, text):
        done = subprocess.run([str(self.programs["psql"]), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-h", "127.0.0.1",
                               "-p", str(self.port), "-U", "postgres", "-d", "postgres"],
                              input=text, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_the_angle_photos_follow_the_main_photo_to_the_pi(self):
        cloud_photos = [CLOUD + PHOTO.format(i) for i in range(6)]
        other = "https://elsewhere.example/p.jpg"
        array = lambda urls: "array[" + ",".join("'" + u + "'" for u in urls) + "]::text[]"  # noqa: E731
        result = self.sql(f"""
          begin;
          create table public.artifacts (id int, image_path text, model_url text, photo_urls text[]);
          insert into public.artifacts values
            (1, '{CLOUD}/storage/v1/object/public/artifact-images/a1.jpg', '{CLOUD}/storage/v1/object/public/models-01/a1.glb', {array(cloud_photos)}),
            (2, null, null, null),
            (3, 'x', 'y', {array([cloud_photos[0], other, cloud_photos[1]])}),
            (4, 'x', 'y', array[]::text[]);
          {imp.rewrite_sql(PI, CLOUD)}
          select id || ':' || coalesce(array_to_string(photo_urls, ' '), '-') from public.artifacts order by id;
          select image_path || ' ' || model_url from public.artifacts where id = 1;
          rollback;""")
        lines = result.splitlines()
        self.assertEqual(lines[0], "1:" + " ".join(PI + PHOTO.format(i) for i in range(6)), "order and count are kept")
        self.assertEqual(lines[1], "2:-", "a row without photos stays empty")
        self.assertEqual(lines[2], f"3:{PI}{PHOTO.format(0)} {other} {PI}{PHOTO.format(1)}", "other hosts are left alone")
        self.assertEqual(lines[3], "4:", "an empty array stays empty")
        self.assertEqual(lines[4], f"{PI}/storage/v1/object/public/artifact-images/a1.jpg {PI}/storage/v1/object/public/models-01/a1.glb")


if __name__ == "__main__":
    unittest.main()
