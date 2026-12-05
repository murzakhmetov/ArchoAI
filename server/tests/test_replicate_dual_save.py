"""A scan that turntable_scan.py saved on BOTH servers (findings server-2, prop-3, contract-1).

The scanner writes one artifact id to the Pi and to the cloud. Each row links its own server's storage
and its own copy of the 3D model, which supabase_models.store_model names artifact_model_<seconds>_<sha8>.glb
on each server separately. Above 50 MB the cloud gets a smaller copy (glb_shrink.py), or no model at all
when that copy could not be made (status "pending"). created_at and updated_at are each database's now().

None of that is an edit of one server. After one run each server keeps its own model (the Pi its
full-quality original, the cloud its smaller copy), no model is stored twice, a row without the model
never empties the other row's link, and the next run writes nothing.

    python -B -m unittest discover -s server/tests -p "test_replicate*.py" -v
"""
from replicate_fakes import LOCAL_PUBLIC, REMOTE, ReplicateCase, artifact, reply

SCAN = "20261204_101010_abcdef"
IMAGES = "/storage/v1/object/public/artifact-images/"
MODELS = "/storage/v1/object/public/models-01/"
ANGLES = [f"scans/{SCAN}/angle_{a:03d}.jpg" for a in range(0, 360, 60)]
ORIGINAL = "artifact_model_1764843040_0a1b2c3d.glb"  # the Pi's full-quality model
SMALLER = "artifact_model_1764843071_9f8e7d6c.glb"   # the cloud's simplified copy of it
EARLY, LATE = "2026-12-04T10:10:40.700+00:00", "2026-12-04T10:11:12.300+00:00"


def scan_row(base, stamp, model=None, **extra):
    """The row turntable_scan.save_to_server writes on one server."""
    return artifact("a1", "Amphora", updated_at=stamp, base=base, created_at=stamp, local_model_path=None,
                    image_path=f"{base}{IMAGES}scans/{SCAN}/analyzed.jpg",
                    photo_urls=[f"{base}{IMAGES}{path}" for path in ANGLES],
                    model_url=f"{base}{MODELS}{model}" if model else None,
                    status="complete" if model else "pending", **extra)


class DualSaveTests(ReplicateCase):
    def setUp(self):
        super().setUp()
        # The cloud's 50 MB file limit, scaled down to 50 bytes: pick_model_bucket answers 54000 above it.
        self.net.remote.pick = lambda size: (reply(500, {"code": "54000", "message": "file too large"})
                                             if size > 50 else reply(200, "models-01"))
        self.net.local.pick = lambda size: reply(200, "models-01")

    def save(self, server, base, stamp, model=None, size=0, **extra):
        server.artifacts["a1"] = scan_row(base, stamp, model, **extra)
        self.add_image(server, f"scans/{SCAN}/analyzed.jpg", b"ANALYZED")
        for path in ANGLES:
            self.add_image(server, path, b"ANGLE " + path.encode())
        if model:
            self.add_model(server, model, size)

    @staticmethod
    def models(server):
        return sorted(name for bucket, name in server.objects if bucket.startswith("models"))

    def row(self, server):
        art = server.artifacts["a1"]
        return art["model_url"], art["model_file_id"], art["status"]

    def test_a_large_model_keeps_the_clouds_smaller_copy_when_the_pi_row_is_newer(self):
        self.save(self.net.local, LOCAL_PUBLIC, LATE, ORIGINAL, 60, model_file_id="mf-pi")
        self.save(self.net.remote, REMOTE, EARLY, SMALLER, 40, model_file_id="mf-cloud")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        # Not the Pi's LAN link (dead for phones on mobile data), and the registry id stays.
        self.assertEqual(self.row(self.net.remote), (f"{REMOTE}{MODELS}{SMALLER}", "mf-cloud", "complete"), out)
        self.assertEqual(self.row(self.net.local), (f"{LOCAL_PUBLIC}{MODELS}{ORIGINAL}", "mf-pi", "complete"), out)
        self.assertEqual((self.models(self.net.local), self.models(self.net.remote)), ([ORIGINAL], [SMALLER]))
        self.assertQuiet()

    def test_a_large_model_keeps_the_pis_full_quality_original_when_the_cloud_row_is_newer(self):
        self.save(self.net.local, LOCAL_PUBLIC, EARLY, ORIGINAL, 60, model_file_id="mf-pi")
        self.save(self.net.remote, REMOTE, LATE, SMALLER, 40, model_file_id="mf-cloud")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.row(self.net.local), (f"{LOCAL_PUBLIC}{MODELS}{ORIGINAL}", "mf-pi", "complete"), out)
        self.assertEqual(self.models(self.net.local), [ORIGINAL], "the smaller copy was copied to the Pi")
        self.assertEqual(self.row(self.net.remote)[0], f"{REMOTE}{MODELS}{SMALLER}", out)
        self.assertQuiet()

    def test_a_model_saved_on_both_servers_is_not_stored_twice(self):
        # Under 50 MB both servers get the same file, named in two different seconds.
        first, second = "artifact_model_1764843040_0a1b2c3d.glb", "artifact_model_1764843043_0a1b2c3d.glb"
        for newer in ("local", "remote"):
            with self.subTest(newer=newer):
                self.setUp()
                self.save(self.net.local, LOCAL_PUBLIC, LATE if newer == "local" else EARLY, first, 30)
                self.save(self.net.remote, REMOTE, EARLY if newer == "local" else LATE, second, 30)
                code, out = self.run_main()
                self.assertEqual(code, 0, out)
                self.assertEqual((self.models(self.net.local), self.models(self.net.remote)), ([first], [second]), out)
                self.assertEqual(self.net.local.artifacts["a1"]["model_url"], f"{LOCAL_PUBLIC}{MODELS}{first}")
                self.assertEqual(self.net.remote.artifacts["a1"]["model_url"], f"{REMOTE}{MODELS}{second}")
                self.assertQuiet()

    def test_a_cloud_row_saved_without_the_model_does_not_take_the_model_from_the_pi(self):
        # The smaller copy could not be made (no Node.js) or the cloud was full: the cloud row has no model,
        # status "pending", and it was written after the Pi's row.
        self.save(self.net.local, LOCAL_PUBLIC, EARLY, ORIGINAL, 30, model_file_id="mf-pi")
        self.save(self.net.remote, REMOTE, LATE)
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.row(self.net.local), (f"{LOCAL_PUBLIC}{MODELS}{ORIGINAL}", "mf-pi", "complete"), out)
        code, out = self.run_main()  # the model then goes the other way, as for an edit made on the Pi
        self.assertEqual(code, 0, out)
        cloud = self.net.remote.artifacts["a1"]
        self.assertEqual((cloud["model_url"], cloud["status"]), (f"{REMOTE}{MODELS}{ORIGINAL}", "complete"), out)
        self.assertEqual(self.row(self.net.local), (f"{LOCAL_PUBLIC}{MODELS}{ORIGINAL}", "mf-pi", "complete"), out)
        self.assertQuiet()

    def test_a_model_too_large_for_the_cloud_is_kept_on_the_pi_when_the_cloud_row_has_none(self):
        self.save(self.net.local, LOCAL_PUBLIC, EARLY, ORIGINAL, 60, model_file_id="mf-pi")
        self.save(self.net.remote, REMOTE, LATE)
        for _ in range(2):
            code, out = self.run_main()
            self.assertEqual(code, 0, out)
            self.assertEqual(self.row(self.net.local), (f"{LOCAL_PUBLIC}{MODELS}{ORIGINAL}", "mf-pi", "complete"), out)
        self.assertEqual(self.models(self.net.remote), [], "a model over the cloud's limit was uploaded")
        self.assertQuiet()

    def test_a_model_attached_later_in_the_app_still_reaches_the_other_server(self):
        # The scanner's copies of one scan count as one model, but a model the app attaches later
        # (<artifact id>.glb) is a real change: the newer row brings it, as before.
        self.save(self.net.local, LOCAL_PUBLIC, EARLY, ORIGINAL, 30)
        self.save(self.net.remote, REMOTE, EARLY, SMALLER, 30)
        self.net.remote.artifacts["a1"].update(model_url=f"{REMOTE}{MODELS}a1.glb", updated_at=LATE)
        self.add_model(self.net.remote, "a1.glb", 20, fill=b"N")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.net.local.artifacts["a1"]["model_url"], f"{LOCAL_PUBLIC}{MODELS}a1.glb", out)
        self.assertEqual(self.net.local.objects[("models-01", "a1.glb")][0], b"N" * 20)
        self.assertQuiet()

    def test_a_server_whose_own_copy_is_missing_gets_the_other_copy(self):
        self.save(self.net.local, LOCAL_PUBLIC, LATE, ORIGINAL, 30)
        self.save(self.net.remote, REMOTE, EARLY, SMALLER, 30)
        del self.net.remote.objects[("models-01", SMALLER)]  # the cloud's row links a file it does not have
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.net.remote.artifacts["a1"]["model_url"], f"{REMOTE}{MODELS}{ORIGINAL}", out)
        self.assertIn(("models-01", ORIGINAL), self.net.remote.objects)
        self.assertQuiet()


if __name__ == "__main__":
    import unittest
    unittest.main()
