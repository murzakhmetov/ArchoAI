"""Applies supabase/migrations to a throwaway PostgreSQL server and checks the result.

No Supabase stack, no network and no keys: fake_supabase.sql stands in for what a new Supabase database
already has (the API roles, auth.role(), the storage tables, the realtime publication). Checked here:

* every file applies in name order on a new database: on the Pi, and on a Free-plan cloud project
  without the Pi-only files;
* the Supabase CLI matches applied migrations by version number only. A database whose history used a
  version number for an older file still gets the size columns and, on the Pi, the 200 MiB model limit
  (20261205000001); the cloud keeps its 50 MiB limit;
* the new files change nothing when they run again, nor do the two moved files when they run late
  (`supabase migration up --include-all`), and the drift check (migration_drift.py) passes;
* signed-in users cannot delete stored files, and uploading and replacing files still work
  (20261205000002);
* finish_scan_artifact() (20261208000001) finishes a 'processing' row for the scanner's anon key and only that;
* no version number is given to two files (in the folder, and in the git history when it is there).

    python3 -m unittest discover -s supabase/tests -p 'test_migrations.py' -v

Needs PostgreSQL's server programs (Raspberry Pi OS, Debian, Ubuntu: sudo apt install postgresql), or
PG_BIN=<folder with initdb, pg_ctl, postgres and psql>. The database tests skip without them, and as
root because PostgreSQL refuses to run as root (with ARCHOAI_REQUIRE_POSTGRES=1, which the CI job sets,
they fail instead). The server runs in a temporary folder on a free port of 127.0.0.1 and is removed at
the end. Standard library only.
"""
import glob
import json
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
MIGRATIONS = HERE.parent / "migrations"
FILES = sorted(MIGRATIONS.glob("*.sql"))

sys.path.insert(0, str(HERE))
import migration_drift  # noqa: E402  (its FINGERPRINT and build_sql: the facts the drift check compares)

# Only for the Raspberry Pi (supabase/README.md, "Apply"): a Free-plan cloud project skips them.
PI_ONLY = migration_drift.PI_ONLY
# The last version of the files that databases had applied when the reused numbers were found. Every
# later file is new to all of those histories.
LAST_OLD_VERSION = "20261203000003"
# Version numbers that were given to a second file before 20261205000001 repaired the damage.
REUSED_BEFORE = {"20261128000002", "20261203000001"}
# The older files that got those new numbers. A history that recorded a newer file but not their new
# number runs them late, after newer files (`supabase migration up --include-all`).
MOVED = ["20261128000003_soil_and_air_ppm.sql", "20261203000003_box_data.sql"]


def version(path):
    return path.name.split("_", 1)[0]


OLD = [f for f in FILES if version(f) <= LAST_OLD_VERSION]
NEW = [f for f in FILES if version(f) > LAST_OLD_VERSION]
WITHOUT = {name: [f for f in OLD if f.name != name] for name in (
    "20261203000001_artifact_dimensions.sql", "20261128000002_pi_large_models.sql")}
CLOUD_OLD = [f for f in OLD if f.name not in PI_ONLY]

GRANTS = "20261206000001_model_storage_grants.sql"
FUNCTIONS = "20261207000001_model_functions_service_role.sql"
FINISH = "20261208000001_finish_scan_artifact.sql"
MODEL = "http://127.0.0.1:54321/storage/v1/object/public/models-01/artifact_model_1765200000_ab12cd34.glb"
NIL = "00000000-0000-0000-0000-000000000000"
MODEL_TABLES = ("app_limits", "model_buckets", "model_files")

# What the Storage API does for an upload with upsert (the app replaces models and photos this way).
UPSERT = 'on conflict (bucket_id, name collate "C") where (archived_at is null) do update set metadata = excluded.metadata'


class SqlError(Exception):
    pass


def pg_programs():
    """{name: path} of initdb, pg_ctl, postgres and psql, or None when PostgreSQL is not installed."""
    folders = [pathlib.Path(os.environ["PG_BIN"])] if os.environ.get("PG_BIN") else []
    numbered = [pathlib.Path(p) for p in glob.glob("/usr/lib/postgresql/*/bin")]
    folders += sorted(numbered, key=lambda p: int(p.parent.name) if p.parent.name.isdigit() else 0, reverse=True)
    if shutil.which("initdb"):
        folders.append(pathlib.Path(shutil.which("initdb")).parent)
    for folder in folders:
        found = {name: folder / name for name in ("initdb", "pg_ctl", "postgres", "psql")}
        if not found["psql"].exists() and shutil.which("psql"):
            found["psql"] = pathlib.Path(shutil.which("psql"))
        if all(path.exists() for path in found.values()):
            return found
    return None


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class MigrationsOnPostgres(unittest.TestCase):
    @classmethod
    def unavailable(cls, reason):
        """A skip, except under ARCHOAI_REQUIRE_POSTGRES=1 (the CI job): there a missing PostgreSQL must not
        turn the whole database test into a silent "OK (skipped)"."""
        if os.environ.get("ARCHOAI_REQUIRE_POSTGRES") == "1":
            raise AssertionError(reason)
        raise unittest.SkipTest(reason)

    @classmethod
    def setUpClass(cls):
        programs = pg_programs()
        if programs is None:
            cls.unavailable("PostgreSQL's server programs were not found (apt install postgresql, or set PG_BIN)")
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            cls.unavailable("PostgreSQL refuses to run as root: run this test as a normal user")
        cls.programs = programs
        cls.tmp = tempfile.mkdtemp(prefix="archoai-migrations-")
        cls.data = os.path.join(cls.tmp, "data")
        cls.port = free_port()
        cls.count = 0
        options = (f"-p {cls.port} -c listen_addresses=127.0.0.1 -c unix_socket_directories= "
                   "-c fsync=off -c max_connections=20")
        try:
            cls.run_program(["initdb", "-D", cls.data, "-U", "postgres", "--auth=trust", "-E", "UTF8", "--no-locale"])
            cls.run_program(["pg_ctl", "-D", cls.data, "-l", os.path.join(cls.tmp, "server.log"), "-w",
                             "-o", options, "start"])
            cls.sql("postgres", "create database supabase_template")
            cls.sql("supabase_template", path=HERE / "fake_supabase.sql")
            # A project that no longer exposes new tables to the Data API on its own: the same stand-in
            # without the default table privileges (tests-6).
            cls.sql("postgres", "create database supabase_template_nodefaults template supabase_template")
            cls.sql("supabase_template_nodefaults",
                    "alter default privileges in schema public revoke all on tables from anon, authenticated, service_role; "
                    "alter default privileges in schema public revoke all on functions from anon, authenticated, service_role")
        except Exception:
            cls.tearDownClass()  # unittest does not call it when setUpClass fails
            raise

    @classmethod
    def tearDownClass(cls):
        subprocess.run([str(cls.programs["pg_ctl"]), "-D", cls.data, "-m", "immediate", "stop"],
                       capture_output=True, check=False)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def run_program(cls, command):
        done = subprocess.run([str(cls.programs[command[0]])] + command[1:], capture_output=True, text=True)
        if done.returncode != 0:
            log = pathlib.Path(cls.tmp, "server.log")
            raise RuntimeError(f"{command[0]} failed: {done.stdout}{done.stderr}"
                               + (log.read_text(errors="replace")[-2000:] if log.exists() else ""))

    @classmethod
    def sql(cls, db, text=None, path=None):
        """Runs SQL text or a file with psql; returns the rows (unaligned, one per line). Raises SqlError."""
        command = [str(cls.programs["psql"]), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-h", "127.0.0.1",
                   "-p", str(cls.port), "-U", "postgres", "-d", db, "-f", str(path) if path else "-"]
        done = subprocess.run(command, input=None if path else text, capture_output=True, text=True,
                              env={**os.environ, "PGOPTIONS": "-c client_min_messages=warning"})
        if done.returncode != 0:
            raise SqlError(done.stderr.strip() or done.stdout.strip())
        return done.stdout.strip()

    # ---- helpers

    def new_db(self, default_privileges=True):
        type(self).count += 1
        name = f"t{type(self).count}"
        template = "supabase_template" if default_privileges else "supabase_template_nodefaults"
        self.sql("postgres", f"create database {name} template {template}")
        return name

    def apply(self, db, files):
        for path in files:
            try:
                self.sql(db, path=path)
            except SqlError as err:
                self.fail(f"{path.name} failed: {err}")

    def migration_up(self, db, history):
        """What `supabase migration up` runs: every file whose VERSION is not in the history, in name order."""
        pending = [f for f in FILES if version(f) not in history]
        self.apply(db, pending)
        return pending

    def size_columns(self, db):
        return self.sql(db, "select string_agg(column_name, ',' order by column_name) from information_schema.columns "
                                 "where table_schema = 'public' and table_name = 'artifacts' and column_name like '%\\_mm'")

    def limit(self, db, key):
        return int(self.sql(db, f"select value_bigint from public.app_limits where key = '{key}'"))

    def assert_sizes_work(self, db):
        self.assertEqual(self.size_columns(db), "height_mm,length_mm,width_mm")
        stored = self.sql(db, "begin; set local role authenticated; insert into public.artifacts "
                                   "(name, length_mm, width_mm, height_mm) values ('t', 81.2, 60.4, 35.5) "
                                   "returning height_mm; rollback;")
        self.assertEqual(stored, "35.5")
        with self.assertRaisesRegex(SqlError, "artifacts_dimensions_range_check"):
            self.sql(db, "begin; insert into public.artifacts (name, height_mm) values ('t', 0); rollback;")

    def fingerprint(self, db):
        return self.sql(db, f"select x from ({migration_drift.FINGERPRINT}) z order by x").splitlines()

    # ---- every file in order

    def test_every_file_applies_in_order_on_a_new_pi_database(self):
        db = self.new_db()
        self.apply(db, FILES)
        self.assert_sizes_work(db)
        self.assertEqual(self.limit(db, "model_max_file_bytes"), 209715200)
        self.assertEqual(self.sql(db, "select public.pick_model_bucket(100000000)"), "models-01")

    def test_every_file_except_the_pi_ones_applies_on_a_new_cloud_database(self):
        db = self.new_db()
        self.apply(db, [f for f in FILES if f.name not in PI_ONLY])
        self.assert_sizes_work(db)
        self.assertEqual(self.limit(db, "model_max_file_bytes"), 52428800)
        self.assertEqual(self.limit(db, "storage_total_cap_bytes"), 900000000)

    # ---- histories that recorded a reused version for an older file

    def test_box_branch_history_gets_the_size_columns(self):
        # The Box branch applied box_data as 20261203000001; main gave that number to artifact_dimensions.
        db = self.new_db()
        self.apply(db, WITHOUT["20261203000001_artifact_dimensions.sql"])
        self.assertEqual(self.size_columns(db), "", "the simulated history should lack the size columns")
        self.migration_up(db, {version(f) for f in OLD})
        self.assert_sizes_work(db)

    def test_soil_branch_history_gets_the_pi_model_limit(self):
        # The soil branch applied soil_and_air_ppm as 20261128000002; main gave that number to pi_large_models.
        db = self.new_db()
        self.apply(db, WITHOUT["20261128000002_pi_large_models.sql"])
        self.assertEqual(self.limit(db, "model_max_file_bytes"), 52428800)
        self.migration_up(db, {version(f) for f in OLD})
        self.assertEqual(self.limit(db, "model_max_file_bytes"), 209715200)
        self.assertEqual(self.sql(db, "select public.pick_model_bucket(100000000)"), "models-01")

    def test_cloud_without_the_size_columns_gets_them_and_keeps_its_free_plan_limits(self):
        # The scanner logs of 2026-12-03 show the cloud without the size columns.
        db = self.new_db()
        self.apply(db, [f for f in CLOUD_OLD if f.name != "20261203000001_artifact_dimensions.sql"])
        self.apply(db, NEW)
        self.assert_sizes_work(db)
        self.assertEqual(self.limit(db, "model_max_file_bytes"), 52428800)
        self.assertEqual(self.limit(db, "storage_total_cap_bytes"), 900000000)
        with self.assertRaisesRegex(SqlError, "54000|larger than"):
            self.sql(db, "select public.pick_model_bucket(100000000)")

    # ---- running again

    def test_the_new_files_change_nothing_when_they_run_again(self):
        for name, files in (("pi", FILES), ("cloud", [f for f in FILES if f.name not in PI_ONLY])):
            with self.subTest(name):
                db = self.new_db()
                self.apply(db, files)
                before = self.fingerprint(db)
                self.apply(db, NEW)
                self.apply(db, NEW)
                self.assertEqual(self.fingerprint(db), before)

    def test_the_moved_files_change_nothing_when_they_run_late(self):
        late = [MIGRATIONS / name for name in MOVED] + NEW
        for name, files in (("pi", FILES), ("cloud", [f for f in FILES if f.name not in PI_ONLY])):
            with self.subTest(name):
                db = self.new_db()
                self.apply(db, files)
                before = self.fingerprint(db)
                self.apply(db, late)
                self.assertEqual(self.fingerprint(db), before)

    def test_the_drift_check_finds_no_drift(self):
        db = self.new_db()
        self.apply(db, FILES)
        # The last line is the drift result; the files' own selects print empty lines before it.
        result = json.loads(self.sql(db, migration_drift.build_sql(FILES)).splitlines()[-1])
        self.assertEqual((result["only_before"], result["only_after"]), ([], []))

    # ---- a project that grants no table privileges on its own (tests-6)

    def can(self, db, role, table, privilege="select"):
        return self.sql(db, f"select has_table_privilege('{role}', 'public.{table}', '{privilege}')") == "t"

    def test_model_storage_works_on_a_project_without_default_table_privileges(self):
        db = self.new_db(default_privileges=False)
        self.apply(db, [f for f in FILES if f.name != GRANTS])
        self.assertFalse(self.can(db, "authenticated", "model_buckets"), "the tables had no grants before the file")
        with self.assertRaisesRegex(SqlError, "permission denied for table model_buckets"):
            self.sql(db, "begin; set local role authenticated; "
                         "insert into storage.objects (bucket_id, name, metadata) values ('models-01', 'a3.glb', '{}') "
                         + UPSERT + "; rollback;")
        self.apply(db, [MIGRATIONS / GRANTS])
        for table in MODEL_TABLES:
            self.assertTrue(self.can(db, "authenticated", table), table)
            self.assertTrue(self.can(db, "service_role", table, "insert"), table)
            self.assertFalse(self.can(db, "authenticated", table, "insert"), f"{table}: signed-in users only read")
            self.assertFalse(self.can(db, "authenticated", table, "truncate"), table)
        self.assertFalse(self.can(db, "anon", "model_files"), "anonymous users cannot read the model files")
        sizes = self.sql(db, "begin; set local role authenticated; "
                             "insert into storage.objects (bucket_id, name, metadata) values ('models-01', 'a3.glb', '{\"size\": 1}') "
                             + UPSERT + "; "
                             "insert into storage.objects (bucket_id, name, metadata) values ('models-01', 'a3.glb', '{\"size\": 2}') "
                             + UPSERT + "; "
                             "select metadata->>'size' from storage.objects where bucket_id = 'models-01'; rollback;")
        self.assertEqual(sizes, "2")
        for table in MODEL_TABLES[:2]:
            rows = self.sql(db, f"begin; set local role authenticated; select count(*) from public.{table}; rollback;")
            self.assertGreater(int(rows), 0, table)

    def test_the_grants_file_adds_nothing_where_the_defaults_already_grant(self):
        db = self.new_db()
        self.apply(db, [f for f in FILES if f.name != GRANTS])
        before = self.fingerprint(db)
        self.apply(db, [MIGRATIONS / GRANTS])
        self.assertEqual(self.fingerprint(db), before, "on the Pi (default privileges) the file changes nothing")

    def test_the_replicator_can_call_the_model_functions_on_a_project_without_default_function_privileges(self):
        # r5-26: the model functions were revoked from PUBLIC and granted to anon / authenticated only.
        db = self.new_db(default_privileges=False)
        self.apply(db, [f for f in FILES if f.name != FUNCTIONS])
        can = ("select has_function_privilege('service_role', 'public.pick_model_bucket(bigint)', 'execute')")
        self.assertEqual(self.sql(db, can), "f", "service_role had no EXECUTE before the file")
        self.apply(db, [MIGRATIONS / FUNCTIONS])
        for signature in ("pick_model_bucket(bigint)", "register_model_file(text, text, uuid, text, text, text)",
                          "link_model_files()", "model_storage_usage()"):
            granted = self.sql(db, f"select has_function_privilege('service_role', 'public.{signature}', 'execute')")
            self.assertEqual(granted, "t", signature)
        self.assertEqual(self.sql(db, "begin; set local role service_role; select public.pick_model_bucket(1000); rollback;"),
                         "models-01")
        # nothing is opened to anyone else
        self.assertEqual(self.sql(db, "select has_function_privilege('anon', 'public.link_model_files()', 'execute')"), "f")

    def test_the_service_role_grant_adds_nothing_where_the_defaults_already_grant(self):
        db = self.new_db()
        self.apply(db, [f for f in FILES if f.name != FUNCTIONS])
        before = self.fingerprint(db)
        self.apply(db, [MIGRATIONS / FUNCTIONS])
        self.assertEqual(self.fingerprint(db), before)

    # ---- finish_scan_artifact (20261208000001)

    def finish_db(self, default_privileges=True):
        db = self.new_db(default_privileges)
        self.apply(db, FILES)
        return db

    def make_row(self, db, status, model_url=None, task=None):
        """Inserts an artifact as the owner (the scanner's own insert is checked elsewhere); returns its id."""
        model = "null" if model_url is None else f"'{model_url}'"
        task = "null" if task is None else f"'{task}'"
        return self.sql(db, f"insert into public.artifacts (name, status, model_url, tripo_task_id) "
                            f"values ('t', '{status}', {model}, {task}) returning id;").splitlines()[0]

    def row(self, db, ident):
        return self.sql(db, f"select status || '|' || coalesce(model_url, '') || '|' || coalesce(tripo_task_id, '') "
                            f"from public.artifacts where id = '{ident}'")

    def finish(self, db, ident, model=None, task=None, role="anon"):
        args = f"'{ident}'" + (f", p_model_url => '{model}'" if model is not None else "") \
               + (f", p_tripo_task_id => '{task}'" if task is not None else "")
        return self.sql(db, f"begin; set local role {role}; select public.finish_scan_artifact({args}); commit;"
                        ).splitlines()[-1]

    def test_finish_scan_artifact_completes_a_processing_row_once(self):
        db = self.finish_db()
        ident = self.make_row(db, "processing", task="task-1")
        self.assertEqual(self.finish(db, ident, MODEL), "t")
        self.assertEqual(self.row(db, ident), f"complete|{MODEL}|")
        other = "http://127.0.0.1:54321/storage/v1/object/public/models-02/artifact_model_1765200001_ffff0000.glb"
        self.assertEqual(self.finish(db, ident, other), "f", "a second call changes nothing")
        self.assertEqual(self.finish(db, ident), "f")
        self.assertEqual(self.row(db, ident), f"complete|{MODEL}|")

    def test_finish_scan_artifact_moves_updated_at(self):
        db = self.finish_db()
        ident = self.make_row(db, "processing")
        self.sql(db, f"update public.artifacts set updated_at = '2020-01-01' where id = '{ident}'")
        self.assertEqual(self.finish(db, ident, MODEL), "t")
        self.assertEqual(self.sql(db, f"select updated_at > now() - interval '1 minute' from public.artifacts where id = '{ident}'"), "t")

    def test_finish_scan_artifact_leaves_other_rows_alone(self):
        db = self.finish_db()
        for status, model in (("complete", MODEL), ("pending", None), ("cataloged", None)):
            with self.subTest(status):
                ident = self.make_row(db, status, model_url=model, task="keep")
                before = self.row(db, ident)
                self.assertEqual(self.finish(db, ident, MODEL), "f")
                self.assertEqual(self.finish(db, ident, task="other"), "f")
                self.assertEqual(self.row(db, ident), before)
        ident = self.make_row(db, "processing", model_url=MODEL)  # cannot happen for the scanner, but must be safe
        before = self.row(db, ident)
        self.assertEqual(self.finish(db, ident, MODEL), "f")
        self.assertEqual(self.finish(db, ident), "f")
        self.assertEqual(self.row(db, ident), before)

    def test_finish_scan_artifact_without_a_model_sets_pending_and_the_task(self):
        db = self.finish_db()
        ident = self.make_row(db, "processing")
        self.assertEqual(self.finish(db, ident, task="task-9"), "t")
        self.assertEqual(self.row(db, ident), "pending||task-9")
        kept = self.make_row(db, "processing", task="task-1")
        self.assertEqual(self.finish(db, kept, model="", task=""), "t")
        self.assertEqual(self.row(db, kept), "pending||task-1", "an empty task keeps the existing one")
        replaced = self.make_row(db, "processing", task="task-1")
        self.assertEqual(self.finish(db, replaced, task="task-2"), "t")
        self.assertEqual(self.row(db, replaced), "pending||task-2")
        nothing = self.make_row(db, "processing")
        self.assertEqual(self.sql(db, f"begin; set local role anon; select public.finish_scan_artifact('{nothing}'); commit;"
                                  ).splitlines()[-1], "t")
        self.assertEqual(self.row(db, nothing), "pending||")

    def test_finish_scan_artifact_refuses_a_link_that_is_not_a_scan_model(self):
        db = self.finish_db()
        ident = self.make_row(db, "processing")
        good = "/storage/v1/object/public/models-01/artifact_model_1_ab.glb"
        bad = ["http://x.test/storage/v1/object/public/artifact-images/artifact_model_1_ab.glb",
               "http://x.test/storage/v1/object/public/models-1/artifact_model_1_ab.glb",
               "http://x.test/storage/v1/object/public/models-01/other.glb",
               "http://x.test/storage/v1/object/public/models-01/artifact_model_1_ab.obj",
               "http://x.test/storage/v1/object/public/models-01/sub/artifact_model_1_ab.glb",
               "ftp://x.test" + good, "http://x.test" + good + "?v=1", "http://x.test/" + good,
               "http://x.test/a/storage/v1/object/public/models-01/artifact_model_1_ab.glb",
               "https://evil.test/redirect" + good.replace("/storage", "x/storage"),
               "http://x.test" + good.replace("models-01", "models-01/..%2f"),
               "http://" + "a" * 2048 + ".test" + good]
        for link in bad:
            with self.subTest(link[:60]):
                with self.assertRaisesRegex(SqlError, "scan model link") as caught:
                    self.finish(db, ident, link)
                self.assertEqual(self.row(db, ident), "processing||")
        with self.assertRaises(SqlError):
            self.sql(db, f"select public.finish_scan_artifact('{ident}', 'http://x.test{good}\n')")
        for link in ("https://x.test" + good, "http://localhost:54321" + good.replace("models-01", "3d1"),
                     "https://abc.supabase.co" + good.replace("models-01", "models-04")):
            with self.subTest(link):
                again = self.make_row(db, "processing")
                self.assertEqual(self.finish(db, again, link), "t")
        with self.assertRaisesRegex(SqlError, "too long"):
            self.finish(db, ident, task="t" * 201)
        self.assertEqual(self.finish(db, ident, task="t" * 200), "t")

    def test_finish_scan_artifact_error_code_is_22023(self):
        db = self.finish_db()
        ident = self.make_row(db, "processing")
        state = self.sql(db, f"do $$ begin begin perform public.finish_scan_artifact('{ident}', 'http://x.test/nope.glb'); "
                             "exception when others then if sqlstate <> '22023' then raise exception 'got %', sqlstate; end if; return; end; "
                             "raise exception 'no error'; end $$; select 'ok'")
        self.assertEqual(state, "ok")

    def test_finish_scan_artifact_unknown_ids_and_the_probe(self):
        db = self.finish_db()
        self.assertEqual(self.finish(db, NIL), "f")
        self.assertEqual(self.finish(db, NIL, MODEL), "f")
        self.assertEqual(self.finish(db, "11111111-1111-1111-1111-111111111111", task="x"), "f")

    def test_finish_scan_artifact_gives_anon_no_way_to_read_or_update_artifacts(self):
        db = self.finish_db()
        self.make_row(db, "processing")
        # anon holds table privileges, but row level security gives it no policy to read or update a row
        self.assertEqual(self.sql(db, "begin; set local role anon; select count(*) from public.artifacts; rollback;"), "0")
        self.assertEqual(self.sql(db, "begin; set local role anon; with u as (update public.artifacts set status = 'complete' "
                                      "returning 1) select count(*) from u; rollback;"), "0")
        self.assertEqual(self.sql(db, "select count(*) from public.artifacts where status = 'processing'"), "1")
        # the scanner's insert with the same key still works
        self.assertEqual(self.sql(db, "begin; set local role anon; insert into public.artifacts (name, status) "
                                      "values ('s', 'processing'); rollback; select 'ok'").splitlines()[-1], "ok")
        # the function returns only a boolean
        self.assertEqual(self.sql(db, "select pg_get_function_result('public.finish_scan_artifact(uuid, text, text)'::regprocedure)"),
                         "boolean")

    def test_finish_scan_artifact_grants(self):
        for defaults in (True, False):
            with self.subTest(default_privileges=defaults):
                db = self.finish_db(default_privileges=defaults)
                for role in ("anon", "authenticated", "service_role"):
                    ok = self.sql(db, f"select has_function_privilege('{role}', 'public.finish_scan_artifact(uuid, text, text)', 'execute')")
                    self.assertEqual(ok, "t", role)
                ident = self.make_row(db, "processing")
                self.assertEqual(self.finish(db, ident, MODEL, role="authenticated"), "t")
                other = self.make_row(db, "processing")
                self.assertEqual(self.finish(db, other, MODEL, role="service_role"), "t")
                self.assertEqual(self.sql(db, "select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace, "
                                              "lateral aclexplode(p.proacl) a where n.nspname = 'public' and p.proname = 'finish_scan_artifact' "
                                              "and a.grantee = 0"), "0", "PUBLIC has no EXECUTE")

    def test_finish_scan_artifact_file_changes_nothing_when_it_runs_again(self):
        db = self.finish_db()
        before = self.fingerprint(db)
        self.assertTrue(any("finish_scan_artifact" in line for line in before))
        self.apply(db, [MIGRATIONS / FINISH])
        self.assertEqual(self.fingerprint(db), before)
        self.assertEqual(len(self.sql(db, "select 1 from pg_proc where proname = 'finish_scan_artifact'").splitlines()), 1)

    # ---- stored files

    def test_signed_in_users_cannot_delete_stored_files(self):
        db = self.new_db()
        self.apply(db, FILES)
        files = ("insert into storage.objects (bucket_id, name, metadata) values "
                 "('models-01', 'a1.glb', '{\"size\": 24}'), ('artifact-images', 'artifacts/a1.jpg', '{\"size\": 24}'), "
                 "('artifact-images', 'private/a1.jpg', '{\"size\": 24}');")
        delete = "with gone as (delete from storage.objects returning 1) select count(*) from gone;"
        for role in ("authenticated", "anon"):
            with self.subTest(role):
                deleted = self.sql(db, f"begin; {files} set local role {role}; {delete} rollback;")
                self.assertEqual(deleted, "0", f"{role} deleted stored files")
        # The secret key (service_role, used by server/replicate.py and Studio) still can.
        self.assertEqual(self.sql(db, f"begin; {files} set local role service_role; {delete} rollback;"), "3")

    def test_signed_in_users_still_upload_and_replace_models_and_photos(self):
        db = self.new_db()
        self.apply(db, FILES)
        rows = []
        for bucket, name in (("models-01", "a2.glb"), ("artifact-images", "artifacts/a2.jpg")):
            for size in (1, 2):
                rows.append(f"insert into storage.objects (bucket_id, name, metadata) values "
                            f"('{bucket}', '{name}', '{{\"size\": {size}}}') {UPSERT};")
        sizes = self.sql(db, "begin; set local role authenticated; " + " ".join(rows)
                              + " select string_agg(metadata->>'size', ',' order by bucket_id) from storage.objects;"
                              + " rollback;")
        self.assertEqual(sizes, "2,2")


class DriftCheckSelection(unittest.TestCase):
    """tests-12 and tests-13: which files migration_drift.py re-applies, and when it needs the CLI.
    No database: query() is replaced and the files are only named."""

    def run_main(self, argv, cli, rows=None):
        import contextlib
        import io
        from unittest import mock
        applied = []
        result = {"result": {"counts": {"before": 1, "after": 1}, "only_before": [], "only_after": []}}
        inventory = {"inventory": {"policies": [], "functions": [], "tables": [], "triggers": []}}

        def query(cli_path, ref, sql=None, sql_file=None):
            if sql_file is not None:
                applied.append(sql_file.read_text(encoding="utf-8"))
                return result
            return inventory

        out = io.StringIO()
        with mock.patch.object(migration_drift.shutil, "which", lambda name: cli), \
                mock.patch.object(migration_drift, "query", query), contextlib.redirect_stdout(out):
            code = migration_drift.main(argv)
        return code, applied, out.getvalue()

    def test_a_cloud_check_leaves_the_pi_only_files_out(self):
        files = migration_drift.select_files(FILES, "someref")
        self.assertEqual({f.name for f in files[1]}, PI_ONLY)
        self.assertEqual([f for f in files[0] if f.name in PI_ONLY], [])
        self.assertEqual(len(files[0]) + len(files[1]), len(FILES))

    def test_the_pi_check_applies_every_file(self):
        applied, skipped = migration_drift.select_files(FILES, None)
        self.assertEqual((applied, skipped), (FILES, []))

    def test_main_with_a_ref_skips_them_and_says_so(self):
        code, applied, output = self.run_main(["--ref", "someref"], cli="/usr/bin/supabase")
        self.assertEqual(code, 0, output)
        for name in PI_ONLY:
            self.assertNotIn(f"-- ===== {name}", applied[0])
            self.assertIn(name, output)
        self.assertIn("skipped Pi-only", output)
        self.assertIn(f"-- ===== {FILES[0].name}", applied[0])

    def test_main_on_the_pi_applies_them(self):
        code, applied, output = self.run_main([], cli=None)
        self.assertEqual(code, 0, output)
        for name in PI_ONLY:
            self.assertIn(f"-- ===== {name}", applied[0])
        self.assertNotIn("skipped Pi-only", output)

    def test_the_local_check_runs_without_the_supabase_cli(self):
        code, _, output = self.run_main([], cli=None)
        self.assertEqual(code, 0, output)
        self.assertIn("PASS", output)

    def test_a_cloud_check_needs_the_cli(self):
        code, applied, output = self.run_main(["--ref", "someref"], cli=None)
        self.assertEqual(code, 1)
        self.assertEqual(applied, [])
        self.assertIn("supabase CLI", output)


class VersionNumbers(unittest.TestCase):
    def test_no_two_files_share_a_version(self):
        versions = [version(f) for f in FILES]
        self.assertTrue(all(re.fullmatch(r"\d{14}", v) for v in versions), versions)
        self.assertEqual(sorted(v for v in set(versions) if versions.count(v) > 1), [])

    def test_a_version_number_is_never_given_to_another_file(self):
        """The CLI matches by version only: a moved or new file needs a new, later version number."""
        git = shutil.which("git")
        if not git or not (ROOT / ".git").exists():
            self.skipTest("not a git checkout")
        shallow = subprocess.run([git, "-C", str(ROOT), "rev-parse", "--is-shallow-repository"],
                                 capture_output=True, text=True)
        if shallow.returncode != 0 or shallow.stdout.strip() != "false":
            self.skipTest("the git history is not available here (shallow clone, or git refused the folder)")
        log = subprocess.run([git, "-C", str(ROOT), "log", "--all", "--no-renames", "--format=", "--name-only",
                              "--", "supabase/migrations"], capture_output=True, text=True)
        self.assertEqual(log.returncode, 0, log.stderr)
        names = {}
        for line in log.stdout.splitlines():
            match = re.fullmatch(r"supabase/migrations/(\d{14})_(.+)\.sql", line.strip())
            if match:
                names.setdefault(match.group(1), set()).add(match.group(2))
        for path in FILES:
            names.setdefault(version(path), set()).add(path.stem.split("_", 1)[1])
        reused = {v: sorted(n) for v, n in names.items() if len(n) > 1 and v not in REUSED_BEFORE}
        self.assertEqual(reused, {}, "a version number was given to another file: give the newer file a new, "
                                     "later version (the CLI would skip it on databases that applied the older one)")


if __name__ == "__main__":
    unittest.main()
