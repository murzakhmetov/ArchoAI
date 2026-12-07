"""server/backup.py without a server (findings server-8 and tests-7).

  * every table that the migrations create is in the backup, except the limits that the migrations
    fill themselves (app_limits, model_buckets): box_data and artifact_locations exist nowhere else;
  * the restore check of test_backup.py empties every table of the backup before it loads data.sql;
  * `create` keeps only the newest backups of its folder (--keep, default 3), so a daily backup does
    not fill the SD card; it deletes only complete backups with the default <date-time> names, never
    the one it has just written, and nothing at all when the backup fails;
  * a failed backup removes its own half-written folder.

The database, pg_dump and the Storage API are replaced by fakes.

    scripts/scripts/venv/bin/python -m pytest server/tests/test_backup_offline.py -v
"""
import contextlib
import importlib.util
import io
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "supabase" / "migrations"
FILLED_BY_MIGRATIONS = {"public.app_limits", "public.model_buckets"}


def load_backup():
    spec = importlib.util.spec_from_file_location("archoai_backup_offline", ROOT / "server" / "backup.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


backup = load_backup()


def complete(folder):
    return all((folder / name).is_file() for name in ("data.sql", "files.json", "counts.json"))


def migration_tables():
    found = set()
    for path in MIGRATIONS.glob("*.sql"):
        found.update(re.findall(r"create table (?:if not exists )?(\w+\.\w+)", path.read_text(), re.I))
    return found


class TablesTests(unittest.TestCase):
    def test_every_table_of_the_migrations_is_backed_up(self):
        tables = migration_tables()
        self.assertIn("public.artifacts", tables)  # the pattern still finds the tables
        missing = tables - FILLED_BY_MIGRATIONS - set(backup.TABLES)
        self.assertEqual(missing, set(), "tables that no backup holds")

    def test_the_counts_cover_every_table_of_the_backup(self):
        for table in backup.TABLES:
            self.assertIn(table, backup.COUNTS)

    def test_the_restore_check_empties_every_table_before_loading(self):
        import test_backup  # noqa: E402 (needs the test helpers of server/tests, not a server)
        data_sql = ("SET session_replication_role = replica;\n"
                    "INSERT INTO public.box_data (id, temperature, humidity, created_at) VALUES\n"
                    "\t(1, 21.5, 40, '2026-12-01 10:00:00+00');\n"
                    "RESET session_replication_role;\n")
        head = test_backup.restore_check_script(data_sql).split("INSERT INTO", 1)[0]
        for table in backup.TABLES:  # rows left in place would collide with the backup's (duplicate key)
            self.assertIn(f"delete from {table};", head)


class FakeServer:
    """pg_dump, psql and the Storage API of the Pi."""

    def __init__(self, objects=(), fail_download=False, fail_dump=False,
                 dump=b"INSERT INTO public.box_data VALUES (1, 21.5, 40, now());\n"):
        self.dump = dump
        self.objects = list(objects)
        self.fail_download = fail_download
        self.fail_dump = fail_dump

    def run(self, command, input=None, **kwargs):
        if "pg_dump" in command:
            if self.fail_dump:
                return subprocess.CompletedProcess(command, 1, b"", b"pg_dump: error: connection failed")
            return subprocess.CompletedProcess(command, 0, self.dump, b"")
        if "storage.objects" in input:
            return subprocess.CompletedProcess(command, 0, json.dumps(self.objects) + "\n", "")
        return subprocess.CompletedProcess(command, 0, '{"artifacts": 1, "box_data": 1}\n', "")

    def session(self):
        server = self

        class Session:
            def get(self, url, **kwargs):
                if server.fail_download:
                    return mock.Mock(status_code=503, content=b"")
                return mock.Mock(status_code=200, content=b"glTF")
        return Session()


class CreateTests(unittest.TestCase):
    OLD = ["2026-11-29_033000", "2026-12-01_033000", "2026-12-02_033000", "2026-12-03_033000", "2026-12-04_033000"]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = pathlib.Path(tmp.name) / "archoai-backups"
        for name in self.OLD:
            self.make_backup(self.folder / name)
        self.make_backup(self.folder / "before-the-upgrade")  # another name: never deleted
        (self.folder / "2026-12-04_120000").mkdir()  # a backup cut off by a power loss: not complete
        (self.folder / "2026-12-04_120000" / "data.sql").write_text("")
        (self.folder / "backup.log").write_text("cron output\n")
        self.outside = pathlib.Path(tmp.name) / "usb" / "2026-11-01_033000"
        self.make_backup(self.outside)
        (self.folder / "2026-11-01_033000").symlink_to(self.outside, target_is_directory=True)

    @staticmethod
    def make_backup(folder):
        folder.mkdir(parents=True)
        for name in ("data.sql", "files.json", "counts.json"):
            (folder / name).write_text("{}")

    def create(self, name, *extra, server=None):
        server = server or FakeServer()
        argv = ["backup.py", "create", "--dest", str(self.folder / name), *extra]
        output = io.StringIO()
        with mock.patch.object(sys, "argv", argv), mock.patch.object(backup, "secret_key", return_value="placeholder"), \
                mock.patch.object(backup.subprocess, "run", side_effect=server.run), \
                mock.patch.object(backup.requests, "Session", side_effect=server.session), \
                contextlib.redirect_stdout(output):
            backup.main()
        return output.getvalue()

    def left(self):
        return sorted(path.name for path in self.folder.iterdir())

    def test_the_newest_backups_are_kept_and_the_older_ones_deleted(self):
        output = self.create("2026-12-05_033000", "--keep", "2")
        self.assertEqual(self.left(), ["2026-11-01_033000", "2026-12-04_033000", "2026-12-04_120000", "2026-12-05_033000",
                                       "backup.log", "before-the-upgrade"])
        self.assertIn("2026-12-03_033000", output)  # says what it deleted
        self.assertTrue(complete(self.outside))  # the folder behind the link is untouched

    def test_three_backups_are_kept_by_default(self):
        self.create("2026-12-05_033000")
        kept = [name for name in self.left() if name[0].isdigit() and complete(self.folder / name)]
        self.assertEqual(kept, ["2026-11-01_033000", "2026-12-03_033000", "2026-12-04_033000", "2026-12-05_033000"])

    def test_keep_0_keeps_every_backup(self):
        self.create("2026-12-05_033000", "--keep", "0")
        self.assertEqual(len(self.left()), len(self.OLD) + 5)

    def test_the_backup_just_written_is_kept_even_with_an_older_name(self):
        self.create("2026-11-28_033000", "--keep", "1")  # the clock was set back (a Pi has no clock battery)
        self.assertEqual([name for name in self.left() if name[0].isdigit()],
                         ["2026-11-01_033000", "2026-11-28_033000", "2026-12-04_120000"])

    def test_a_failed_backup_removes_its_folder_and_deletes_nothing(self):
        for server in (FakeServer(fail_dump=True),
                       FakeServer(objects=[{"bucket": "models-01", "name": "a.glb", "mimetype": "model/gltf-binary"}] * 2,
                                  fail_download=True)):
            with self.subTest(dump_fails=server.fail_dump):
                before = self.left()
                with self.assertRaises(SystemExit) as raised:
                    self.create("2026-12-05_033000", server=server)
                self.assertNotEqual(raised.exception.code, 0)
                self.assertEqual(self.left(), before)

    def test_the_dump_keeps_text_values_with_backslash_lines_and_control_characters(self):
        value = "INSERT INTO public.artifacts (id, purpose) VALUES (1, 'a\n\\\\server\\share\nb\x0cc\r\nd\x85e');\n"
        dump = ("--\n-- PostgreSQL database dump\n--\n\n\\restrict Ab12Cd34\n\n" + value + "\n\\unrestrict Ab12Cd34\n").encode()
        self.create("2026-12-05_033000", "--keep", "0", server=FakeServer(dump=dump))
        data = (self.folder / "2026-12-05_033000" / "data.sql").read_bytes().decode("utf-8")  # read_text would turn \r\n into \n
        self.assertIn(value, data)  # the line that starts with a backslash and \x0c, \r, \x85 are untouched
        self.assertNotIn("restrict Ab12Cd34", data)  # only pg_dump's own two lines are dropped

    def test_an_existing_folder_is_never_overwritten_or_deleted(self):
        with self.assertRaises(FileExistsError):
            self.create("2026-12-04_033000")
        self.assertTrue(complete(self.folder / "2026-12-04_033000"))
        self.assertEqual(len(self.left()), len(self.OLD) + 4)



class RestoreTests(unittest.TestCase):
    def test_data_sql_is_loaded_byte_for_byte(self):
        # read_text() turned a \r\n or a lone \r inside a text value into \n: the restored row differed
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = pathlib.Path(tmp.name) / "2026-12-05_033000"
        folder.mkdir()
        sql = "INSERT INTO public.artifacts (id, purpose) VALUES (1, 'a\r\nb\rc\x0cd');\n"
        (folder / "data.sql").write_bytes(sql.encode("utf-8"))
        (folder / "files.json").write_text("[]")
        (folder / "counts.json").write_text('{"artifacts": 1, "box_data": 1}')
        server, inputs = FakeServer(), []

        def run(command, input=None, **kwargs):
            inputs.append(input)
            return server.run(command, input=input, **kwargs)

        argv = ["backup.py", "restore", str(folder), "--force"]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(backup, "secret_key", return_value="placeholder"), \
                mock.patch.object(backup.subprocess, "run", side_effect=run), \
                mock.patch.object(backup.requests, "Session", side_effect=server.session), \
                contextlib.redirect_stdout(io.StringIO()):
            backup.main()
        self.assertIn(sql, inputs)


if __name__ == "__main__":
    unittest.main()
