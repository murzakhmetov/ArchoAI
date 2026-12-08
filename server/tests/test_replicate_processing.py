"""A scan row the scanner saved early, with status "processing" and no model yet (feature: early scan results).

The scanner inserts the row right after Gemini and finishes it when the 3D model is ready. On the other server
the finished row (status "complete", with the model) can already exist, or the early row can be the newer
one. The early row must never empty the other row's model or overwrite its status: the side that has the
model fills the other one in, and the next run writes nothing.

    python -B -m unittest discover -s server/tests -p "test_replicate*.py" -v
"""
from replicate_fakes import LOCAL_PUBLIC, REMOTE, ReplicateCase, artifact

SCAN = "20261208_101010_abcdef"
IMAGES = "/storage/v1/object/public/artifact-images/"
MODELS = "/storage/v1/object/public/models-01/"
MODEL = "artifact_model_1765188700_0a1b2c3d.glb"
EARLY, LATE = "2026-12-08T10:10:40.700+00:00", "2026-12-08T10:11:12.300+00:00"
# Before the fake server's clock (replicate_fakes.BASE), as rows are before any replicator run: a write of the
# replicator then makes its row the newer one, like now() does on a real server.
SCANNED, SCANNED_LATER = "2026-11-27T10:10:40.700+00:00", "2026-11-27T10:11:12.300+00:00"


class ProcessingRowTests(ReplicateCase):
    def save(self, server, base, stamp, status, with_model, **extra):
        server.artifacts["a1"] = artifact(
            "a1", "Amphora", updated_at=stamp, base=base, created_at=stamp, local_model_path=None,
            image_path=f"{base}{IMAGES}scans/{SCAN}/analyzed.jpg", photo_urls=[],
            model_url=f"{base}{MODELS}{MODEL}" if with_model else None, status=status,
            tripo_task_id=None if with_model else "task-1", **extra)
        self.add_image(server, f"scans/{SCAN}/analyzed.jpg", b"ANALYZED")
        if with_model:
            self.add_model(server, MODEL, 30)

    def converge(self):
        """The newer processing row only loses its empty columns on the first run (the filled row keeps its model
        and status, and a complete row keeps tripo_task_id NULL); the second run fills the early row in."""
        for _ in range(2):
            code, out = self.run_main()
            self.assertEqual(code, 0, out)
        return out

    def row(self, server):
        art = server.artifacts["a1"]
        return art["model_url"], art["status"]

    def test_the_finished_pi_row_wins_over_the_cloud_row_that_is_still_processing(self):
        self.save(self.net.local, LOCAL_PUBLIC, LATE, "complete", True)
        self.save(self.net.remote, REMOTE, EARLY, "processing", False)
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.row(self.net.remote)[1], "complete", out)
        self.assertTrue(self.net.remote.artifacts["a1"]["model_url"].startswith(REMOTE + MODELS), out)
        self.assertIn(("models-01", MODEL), self.net.remote.objects, "the model was not carried")
        self.assertEqual(self.row(self.net.local), (f"{LOCAL_PUBLIC}{MODELS}{MODEL}", "complete"), out)
        self.assertQuiet()

    def test_a_newer_processing_row_does_not_empty_the_model_or_the_status_of_the_pi(self):
        self.save(self.net.local, LOCAL_PUBLIC, EARLY, "complete", True)
        self.save(self.net.remote, REMOTE, LATE, "processing", False)
        out = self.converge()
        self.assertEqual(self.row(self.net.local), (f"{LOCAL_PUBLIC}{MODELS}{MODEL}", "complete"), out)
        cloud = self.net.remote.artifacts["a1"]  # the side that has the model fills the other one in
        self.assertEqual(cloud["status"], "complete", out)
        self.assertTrue(cloud["model_url"].startswith(REMOTE + MODELS), out)
        self.assertIsNone(self.net.local.artifacts["a1"]["tripo_task_id"], out)
        self.assertIsNone(cloud["tripo_task_id"], out)
        self.assertQuiet()

    def test_a_newer_processing_row_on_the_pi_does_not_empty_the_cloud_model_either(self):
        self.save(self.net.local, LOCAL_PUBLIC, LATE, "processing", False)
        self.save(self.net.remote, REMOTE, EARLY, "complete", True)
        out = self.converge()
        self.assertEqual(self.row(self.net.remote), (f"{REMOTE}{MODELS}{MODEL}", "complete"), out)
        pi = self.net.local.artifacts["a1"]
        self.assertEqual(pi["status"], "complete", out)
        self.assertTrue(pi["model_url"].startswith(LOCAL_PUBLIC + MODELS), out)
        self.assertIsNone(pi["tripo_task_id"], out)
        self.assertIsNone(self.net.remote.artifacts["a1"]["tripo_task_id"], out)
        self.assertQuiet()

    def test_a_processing_row_that_exists_on_one_server_only_is_copied_as_it_is(self):
        self.save(self.net.local, LOCAL_PUBLIC, EARLY, "processing", False)
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.row(self.net.remote), (None, "processing"), out)
        self.assertQuiet()

    def test_two_processing_rows_stay_as_they_are(self):
        self.save(self.net.local, LOCAL_PUBLIC, EARLY, "processing", False)
        self.save(self.net.remote, REMOTE, LATE, "processing", False)
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.row(self.net.local), (None, "processing"), out)
        self.assertEqual(self.row(self.net.remote), (None, "processing"), out)

    def test_a_newer_task_id_is_copied_while_no_row_has_a_model(self):
        self.save(self.net.local, LOCAL_PUBLIC, EARLY, "processing", False)
        self.save(self.net.remote, REMOTE, LATE, "processing", False)
        self.net.remote.artifacts["a1"]["tripo_task_id"] = "task-2"
        out = self.converge()
        self.assertEqual(self.net.local.artifacts["a1"]["tripo_task_id"], "task-2", out)
        self.assertEqual(self.net.remote.artifacts["a1"]["tripo_task_id"], "task-2", out)
        self.assertQuiet()

    def test_an_early_row_without_the_task_does_not_empty_the_task_of_the_other_one(self):
        # The cloud's early row went in before Tripo had made the task, and it is the newer one: the Pi's
        # task id must survive (and reach the cloud), or a scanner that stops for good leaves no way to the
        # paid model.
        self.save(self.net.local, LOCAL_PUBLIC, SCANNED, "processing", False)
        self.save(self.net.remote, REMOTE, SCANNED_LATER, "processing", False)
        self.net.remote.artifacts["a1"]["tripo_task_id"] = None
        out = self.converge()
        self.assertEqual(self.net.local.artifacts["a1"]["tripo_task_id"], "task-1", out)
        self.assertEqual(self.net.remote.artifacts["a1"]["tripo_task_id"], "task-1", out)
        self.assertEqual(self.row(self.net.remote), (None, "processing"), out)
        self.assertQuiet()

    def test_a_task_the_app_cleared_on_one_server_is_not_copied_back(self):
        # The app cleared a dead task on the cloud (the row has no model): the replicator does not empty the
        # Pi's either, but it never copies the Pi's back over the cleared one (the app would try it again).
        self.save(self.net.local, LOCAL_PUBLIC, SCANNED, "pending", False)
        self.save(self.net.remote, REMOTE, SCANNED_LATER, "pending", False)
        self.net.remote.artifacts["a1"].update(tripo_task_id=None, created_at=SCANNED)
        for _ in range(2):
            code, out = self.run_main()
            self.assertEqual(code, 0, out)
            self.assertIsNone(self.net.remote.artifacts["a1"]["tripo_task_id"], out)
            self.assertEqual(self.net.local.artifacts["a1"]["tripo_task_id"], "task-1", out)
        self.assertQuiet()
