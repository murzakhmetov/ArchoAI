"""A column that only one server has, and the exit code of a run whose rows a server refused.

Migrations reach the two servers at different times (setup.sh migrates the Pi, the cloud project is
migrated by hand). Today the Pi has length_mm, width_mm and height_mm (20261203000001) and the cloud
does not. Every write naming such a column is refused (HTTP 400 PGRST204), so the replicator copies and
compares only the columns both servers have, and an update never empties a size the target has.
A run in which a server refused rows (HTTP 4xx, it does not heal by itself) exits 1, so systemd shows it;
a hiccup (5xx) or a duplicate key (409: the scanner saved the row there meanwhile) does not.

    python -B -m unittest discover -s server/tests -p "test_replicate*.py" -v
"""
from replicate_fakes import REMOTE, ReplicateCase, artifact, reading, reply

SIZES = {"length_mm", "width_mm", "height_mm"}
OLD = "2026-11-20T10:00:00+00:00"
NEW = "2026-11-27T10:00:00+00:00"  # the fake servers' clock starts at 11:00, so every update is newer


def sized(art_id, name, *, updated_at, height=116.0, base=None, **extra):
    """An artifacts row of a server with the size columns (sizes empty when height is None)."""
    sizes = {"length_mm": 82.0, "width_mm": 81.0, "height_mm": height} if height else dict.fromkeys(SIZES)
    return artifact(art_id, name, updated_at=updated_at, **({"base": base} if base else {}), **sizes, **extra)


class DriftCase(ReplicateCase):
    def assertSettled(self):
        """The next run writes nothing and no artifact fails (a refused write is not a write)."""
        before = self.net.writes()
        code, out = self.run_main()
        self.assertEqual((code, self.net.writes() - before), (0, 0), out)
        self.assertIn("0 written, 0 failed", out)


class OneSidedColumnTests(DriftCase):
    def setUp(self):
        super().setUp()
        self.net.remote.lacks = set(SIZES)  # the cloud project as it is today

    def test_an_artifact_made_on_the_pi_reaches_the_cloud_without_the_missing_columns(self):
        self.net.local.artifacts["old"] = sized("old", "Copied before", updated_at=OLD, height=None)
        self.net.remote.artifacts["old"] = artifact("old", "Copied before", updated_at=OLD, base=REMOTE)
        self.net.local.artifacts["p1"] = sized("p1", "Made on the Pi", updated_at=NEW)
        self.add_image(self.net.local, "p1.jpg")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        copy = self.net.remote.artifacts["p1"]
        self.assertEqual(copy["name"], "Made on the Pi")
        self.assertFalse(SIZES & set(copy), copy)
        self.assertIn("artifacts: height_mm, length_mm, width_mm only on local", out)
        self.assertIn("0 failed", out)
        self.assertSettled()

    def test_pairs_that_differ_only_in_the_missing_columns_are_equal(self):
        for art_id, height in (("x1", None), ("x2", 116.0), ("x3", 50.5)):
            self.net.local.artifacts[art_id] = sized(art_id, "Same", updated_at=OLD, height=height)
            self.net.remote.artifacts[art_id] = artifact(art_id, "Same", updated_at=OLD, base=REMOTE)
        code, out = self.run_main()
        self.assertEqual((code, self.net.writes()), (0, 0), out)
        self.assertEqual(out.count("only on local"), 1, out)  # once per run, not once per artifact

    def test_a_newer_cloud_edit_arrives_and_the_pi_keeps_its_sizes(self):
        self.net.local.artifacts["a1"] = sized("a1", "Pot", updated_at=OLD)
        self.net.remote.artifacts["a1"] = artifact("a1", "Pot (renamed on the cloud)", updated_at=NEW, base=REMOTE)
        self.add_image(self.net.local, "a1.jpg")
        self.add_image(self.net.remote, "a1.jpg")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        pi_row = self.net.local.artifacts["a1"]
        self.assertEqual((pi_row["name"], pi_row["length_mm"], pi_row["width_mm"], pi_row["height_mm"]),
                         ("Pot (renamed on the cloud)", 82.0, 81.0, 116.0))
        self.assertSettled()

    def test_a_cloud_without_rows_is_asked_which_columns_it_has(self):
        self.net.local.artifacts["p1"] = sized("p1", "First", updated_at=NEW)
        self.add_image(self.net.local, "p1.jpg")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertFalse(SIZES & set(self.net.remote.artifacts["p1"]))
        self.assertIn("only on local", out)
        self.assertSettled()

    def test_a_pi_without_rows_gets_the_cloud_artifacts(self):
        self.net.remote.lacks, self.net.local.lacks = set(), set(SIZES)  # the other way round
        self.net.remote.artifacts["r1"] = sized("r1", "Cloud only", updated_at=NEW, base=REMOTE)
        self.add_image(self.net.remote, "r1.jpg")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertFalse(SIZES & set(self.net.local.artifacts["r1"]))
        self.assertIn("only on remote", out)


class CloudMigratedLaterTests(DriftCase):
    """Once the cloud gets the migration, its older rows have empty sizes and often the newer updated_at
    (every update by the replicator bumps it). The Pi's sizes must survive and reach the cloud."""

    def drift_then_migrate(self):
        self.net.remote.lacks = set(SIZES)
        self.net.local.artifacts["p1"] = sized("p1", "Pot", updated_at=OLD)
        self.add_image(self.net.local, "p1.jpg")
        self.assertEqual(self.run_main()[0], 0)
        self.net.remote.lacks = set()  # 20261203000001 applied to the cloud: its rows get empty sizes
        self.net.remote.artifacts["p1"].update(dict.fromkeys(SIZES), updated_at=NEW)

    def test_the_sizes_are_filled_in_on_the_cloud_and_the_pi_row_is_left_alone(self):
        self.drift_then_migrate()
        pi_writes = len(self.net.local.writes)
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.net.remote.artifacts["p1"]["height_mm"], 116.0)
        self.assertEqual(self.net.local.artifacts["p1"]["height_mm"], 116.0)
        self.assertEqual(len(self.net.local.writes), pi_writes, "the Pi row was rewritten")
        self.assertSettled()

    def test_a_newer_cloud_edit_does_not_empty_the_sizes_on_the_pi(self):
        self.drift_then_migrate()
        self.net.remote.artifacts["p1"]["name"] = "Pot (renamed on the cloud)"
        for _ in range(2):
            code, out = self.run_main()
            self.assertEqual(code, 0, out)
            self.assertEqual(self.net.local.artifacts["p1"]["height_mm"], 116.0, out)
        for server in (self.net.local, self.net.remote):
            row = server.artifacts["p1"]
            self.assertEqual((row["name"], row["length_mm"], row["height_mm"]), ("Pot (renamed on the cloud)", 82.0, 116.0))
        self.assertSettled()


class RefusedRowsTests(ReplicateCase):
    def refuse_artifacts(self, status):
        self.net.remote.faults.append(
            lambda m, p, q: reply(status, {"code": "42501", "message": "new row violates row-level security policy"})
            if m == "POST" and p.endswith("/artifacts") else None)

    def test_an_artifact_refused_by_a_server_fails_every_run_until_it_is_fixed(self):
        self.net.local.artifacts["a1"] = artifact("a1", "Refused", updated_at=NEW)
        self.add_image(self.net.local, "a1.jpg")
        self.net.local.sensors.append({"id": 1, **reading("2026-11-26T10:00:00Z")})
        self.refuse_artifacts(403)
        for _ in range(2):
            code, out = self.run_main()
            self.assertEqual(code, 1, out)
            self.assertIn("1 artifact(s) refused", out)
        self.assertEqual(len(self.net.remote.sensors), 1)  # everything else is still replicated
        self.net.remote.faults.clear()  # the cause is fixed (policy, migration)
        self.assertEqual(self.run_main()[0], 0)
        self.assertIn("a1", self.net.remote.artifacts)

    def test_an_artifact_that_appeared_on_the_target_meanwhile_is_no_refusal(self):
        # turntable_scan.py saves a scan on both servers under one id: the target can get the row
        # between the read and the insert of a run (409, duplicate key); the next run compares the two.
        self.net.local.artifacts["a1"] = artifact("a1", "Saved on both", updated_at=NEW)
        self.add_image(self.net.local, "a1.jpg")

        def scanner_wins(method, path, query):
            if method == "POST" and path.endswith("/artifacts"):
                self.net.remote.artifacts["a1"] = dict(self.net.local.artifacts["a1"])
                return reply(409, {"code": "23505", "message": 'duplicate key value violates unique constraint "artifacts_pkey"'})
            return None
        self.net.remote.faults.append(scanner_wins)
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertNotIn("refused", out)
        self.net.remote.faults.clear()
        self.assertEqual(self.run_main()[0], 0)

    def test_a_server_hiccup_is_retried_without_failing_the_run(self):
        self.net.local.artifacts["a1"] = artifact("a1", "Busy", updated_at=NEW)
        self.add_image(self.net.local, "a1.jpg")
        self.refuse_artifacts(503)
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertNotIn("refused", out)
        self.assertNotIn("a1", self.net.remote.artifacts)
