"""artifacts.photo_urls (the 6 turntable angle photos, migration 20261128000001) are links into one
server's storage, like image_path and model_url:
  1. an artifact that exists on one server only arrives on the other with links into the other
     server's storage, and the angle photos themselves are copied there;
  2. turntable_scan.py saves every scan on BOTH servers under one id, each row with links to its own
     server; when the replicator overwrites one row with the other, each server keeps links to its own
     photos (a Pi row with cloud links shows no photos without internet).

    python -B -m unittest discover -s server/tests -p "test_replicate*.py" -v
"""
from replicate_fakes import LOCAL_PUBLIC, REMOTE, ReplicateCase, artifact

PUBLIC = "/storage/v1/object/public/artifact-images/"


def scan_row(base, scan_id, art_id, stamp):
    return artifact(art_id, "Terracotta vessel", updated_at=stamp, base=base, created_at=stamp,
                    image_path=f"{base}{PUBLIC}scans/{scan_id}/analyzed.jpg",
                    photo_urls=[f"{base}{PUBLIC}scans/{scan_id}/angle_{a:03d}.jpg" for a in (0, 60)],
                    local_model_path=None)


class PhotoUrlsTests(ReplicateCase):
    def put_scan_files(self, server, scan_id):
        for name in ("analyzed", "angle_000", "angle_060"):
            self.add_image(server, f"scans/{scan_id}/{name}.jpg", data=name.encode())

    def test_angle_photos_follow_an_artifact_copied_to_the_cloud(self):
        self.net.local.artifacts["s1"] = scan_row(LOCAL_PUBLIC, "scan-1", "s1", "2026-12-01T10:00:00+00:00")
        self.put_scan_files(self.net.local, "scan-1")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        copy = self.net.remote.artifacts["s1"]
        self.assertEqual(copy["image_path"], f"{REMOTE}{PUBLIC}scans/scan-1/analyzed.jpg")
        self.assertTrue(all(u.startswith(REMOTE) for u in copy["photo_urls"]), copy["photo_urls"])
        self.assertIn(("artifact-images", "scans/scan-1/angle_060.jpg"), self.net.remote.objects)
        self.assertQuiet()

    def test_a_scan_saved_on_both_servers_keeps_each_servers_own_photo_links(self):
        # turntable_scan.py wrote the same artifact to both servers a few seconds apart.
        self.net.local.artifacts["s2"] = scan_row(LOCAL_PUBLIC, "scan-2", "s2", "2026-12-01T10:00:01+00:00")
        self.net.remote.artifacts["s2"] = scan_row(REMOTE, "scan-2", "s2", "2026-12-01T10:00:09+00:00")
        self.put_scan_files(self.net.local, "scan-2")
        self.put_scan_files(self.net.remote, "scan-2")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        local_links = self.net.local.artifacts["s2"]["photo_urls"]
        self.assertTrue(all(u.startswith(LOCAL_PUBLIC) for u in local_links), local_links)
        self.assertQuiet()

    def test_a_copy_made_before_is_repaired_once_its_photos_can_be_copied(self):
        # Copied by an older replicator: the cloud row still links the angle photos on the Pi.
        self.net.local.artifacts["s3"] = scan_row(LOCAL_PUBLIC, "scan-3", "s3", "2026-12-01T10:00:00+00:00")
        self.net.remote.artifacts["s3"] = dict(scan_row(LOCAL_PUBLIC, "scan-3", "s3", "2026-12-01T10:00:00+00:00"),
                                               image_path=f"{REMOTE}{PUBLIC}scans/scan-3/analyzed.jpg")
        self.put_scan_files(self.net.local, "scan-3")
        self.add_image(self.net.remote, "scans/scan-3/analyzed.jpg", data=b"analyzed")
        self.net.remote.buckets.discard("artifact-images")  # the photos cannot be copied for now
        self.assertEqual(self.run_main()[0], 0)
        self.assertQuiet()  # still refused: no write, no loop
        self.net.remote.buckets.add("artifact-images")
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        links = self.net.remote.artifacts["s3"]["photo_urls"]
        self.assertEqual(links, [f"{REMOTE}{PUBLIC}scans/scan-3/angle_{a:03d}.jpg" for a in (0, 60)])
        self.assertIn(("artifact-images", "scans/scan-3/angle_000.jpg"), self.net.remote.objects)
        self.assertQuiet()
