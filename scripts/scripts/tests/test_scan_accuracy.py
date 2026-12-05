"""Unit tests for scan_accuracy.py: mesh loading, ICP alignment, silhouettes and sizes, on a synthetic
cylinder whose true size is known. No camera or turntable.

Run from scripts/scripts:  python -m unittest discover -s tests -v
"""
import contextlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402
from scipy.spatial import cKDTree  # noqa: E402

import scan_accuracy as sa  # noqa: E402


def cylinder(radius=0.035, height=0.075, segments=64):
    """Vertices (metres, Y up, base at y=0) and faces of a closed cylinder."""
    ang = np.linspace(0, 2 * np.pi, segments, endpoint=False)
    ring = np.stack([radius * np.cos(ang), np.zeros(segments), radius * np.sin(ang)], axis=1)
    verts = np.vstack([ring, ring + [0, height, 0], [[0, 0, 0], [0, height, 0]]])
    faces = []
    for i in range(segments):
        j = (i + 1) % segments
        faces += [[i, j, segments + i], [j, segments + j, segments + i],
                  [2 * segments, j, i], [2 * segments + 1, segments + i, segments + j]]
    return verts.astype(np.float32), np.array(faces, np.uint32)


def glb_of(verts, faces, node=None):
    vb, ib = verts.tobytes(), faces.tobytes()
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [node or {"mesh": 0}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(verts), "type": "VEC3",
                          "min": verts.min(0).tolist(), "max": verts.max(0).tolist()},
                         {"bufferView": 1, "componentType": 5125, "count": faces.size, "type": "SCALAR"}],
           "bufferViews": [{"buffer": 0, "byteLength": len(vb)}, {"buffer": 0, "byteOffset": len(vb), "byteLength": len(ib)}],
           "buffers": [{"byteLength": len(vb) + len(ib)}]}
    body = json.dumps(doc).encode()
    body += b" " * (-len(body) % 4)
    binary = vb + ib
    binary += b"\x00" * (-len(binary) % 4)
    chunks = struct.pack("<I4s", len(body), b"JSON") + body + struct.pack("<I4s", len(binary), b"BIN\x00") + binary
    return b"glTF" + struct.pack("<II", 2, 12 + len(chunks)) + chunks


class MeshTests(unittest.TestCase):

    def test_load_and_size(self):
        verts, faces = sa.load_mesh(glb_of(*cylinder()))
        self.assertEqual(faces.shape[1], 3)
        length, width, height = sa.model_size(verts)
        self.assertAlmostEqual(height, 75, places=3)
        self.assertAlmostEqual(length, 70, delta=0.2)
        self.assertAlmostEqual(width, 70, delta=0.3)

    def test_node_scale_is_applied(self):
        verts, _ = sa.load_mesh(glb_of(*cylinder(), node={"mesh": 0, "scale": [2, 2, 2]}))
        self.assertAlmostEqual(np.ptp(verts[:, 1]), 150, places=3)

    def test_surface_samples_lie_on_the_mesh(self):
        verts, faces = sa.load_mesh(glb_of(*cylinder()))
        points = sa.sample_surface(verts, faces, 5000)
        r = np.hypot(points[:, 0], points[:, 2])
        side = (points[:, 1] > 0.5) & (points[:, 1] < 74.5)
        self.assertTrue(np.all(r[side] > 34.5) and np.all(r <= 35.01))


class AlignTests(unittest.TestCase):

    def setUp(self):
        self.verts, self.faces = sa.load_mesh(glb_of(*cylinder()))
        self.model_points = sa.sample_surface(self.verts, self.faces, 40000)
        self.tree = cKDTree(self.model_points)
        # camera 250 mm in front of the cylinder, looking 20 degrees down; y is down in camera space
        t = np.radians(20)
        self.up = np.array([0.0, -np.cos(t), -np.sin(t)])
        self.r_true = sa.rotation_between(np.array([0, 1.0, 0]), self.up)
        self.t_true = np.array([5.0, 30.0, 250.0])

    def visible(self, noise=0.0, seed=1):
        cam = self.model_points @ self.r_true.T + self.t_true
        normals_ok = cam[:, 2] < np.median(cam[:, 2])  # the half facing the camera
        rng = np.random.default_rng(seed)
        pts = cam[normals_ok][::4]
        return pts + rng.normal(0, noise, pts.shape)

    def test_icp_finds_the_pose_and_reports_small_errors(self):
        r, t, dist = sa.align(self.visible(), self.model_points, self.tree, self.up)
        self.assertLess(np.median(dist), 0.5)

    def test_errors_grow_with_depth_noise(self):
        _, _, dist = sa.align(self.visible(noise=2.0), self.model_points, self.tree, self.up)
        self.assertTrue(1.0 < np.median(dist) < 3.0, np.median(dist))

    def test_wrong_size_model_shows_large_errors(self):
        # the observed artifact is 20 % larger than the model: no rigid pose can hide that
        observed = (self.visible() - self.t_true) * 1.2 + self.t_true
        _, _, dist = sa.align(observed, self.model_points, self.tree, self.up)
        self.assertGreater(np.percentile(dist, 95), 4.0)

    def test_silhouette_of_the_aligned_model(self):
        k = np.array([[466.0, 0, 320], [0, 466.0, 240], [0, 0, 1]])
        mask = sa.silhouette(self.verts, self.faces, self.r_true, self.t_true, k, (480, 640))
        ys, xs = np.nonzero(mask)
        width_px = xs.max() - xs.min()
        # the centre is 250 mm away, the outline is seen at about 215-250 mm: 130-152 px
        self.assertTrue(125 < width_px < 160, width_px)
        self.assertTrue(mask[int(np.mean(ys)), int(np.mean(xs))])


class RulerTests(unittest.TestCase):
    """static-5: --ruler needs length, width and height. With fewer values the comparison used to
    fail with KeyError at the very end, after the turntable turned and every view was aligned."""

    def test_three_ruler_sizes_are_compared(self):
        with tempfile.TemporaryDirectory() as out:
            summary = sa.evaluate(glb_of(*cylinder()), [], out, ruler=(70.0, 70.0, 75.0))
        self.assertAlmostEqual(summary["ruler_size_error"]["height"]["error_mm"], 0.0, delta=0.2)
        self.assertEqual(summary["ruler_size_mm"], {"length": 70.0, "width": 70.0, "height": 75.0})

    def test_other_rulers_are_refused_before_any_work(self):
        for ruler in ((70.0, 70.0), (70.0, 70.0, 75.0, 10.0), (70.0, 0.0, 75.0)):
            with self.subTest(ruler=ruler), tempfile.TemporaryDirectory() as out, \
                    mock.patch.object(sa, "load_mesh", side_effect=AssertionError("the model was loaded")), \
                    self.assertRaises(ValueError):
                sa.evaluate(glb_of(*cylinder()), [], out, ruler=ruler)

    def test_parse_ruler(self):
        self.assertEqual(sa.parse_ruler("120,80,95"), (120.0, 80.0, 95.0))
        self.assertEqual(sa.parse_ruler(" 120.5 , 80 , 95 "), (120.5, 80.0, 95.0))
        for text in ("120,80", "120,80,95,10", "120;80;95", "a,b,c", "120,0,95", "120,-1,95", "nan,80,95", ""):
            with self.subTest(text=text), self.assertRaises(ValueError):
                sa.parse_ruler(text)

    def test_command_line_refuses_a_bad_ruler_before_the_turntable_turns(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = os.path.join(tmp, "model.glb")
            with open(model, "wb") as f:
                f.write(glb_of(*cylinder()))
            out = os.path.join(tmp, "report")
            argv = ["scan_accuracy.py", "--model", model, "--out", out, "--ruler", "120,80"]
            errors = io.StringIO()
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stderr(errors), \
                    mock.patch.object(sa, "capture", side_effect=AssertionError("the turntable turned")), \
                    self.assertRaises(SystemExit) as stop:
                sa.main()
            self.assertEqual(stop.exception.code, 2)
            self.assertIn("--ruler needs length,width,height", errors.getvalue())
            self.assertFalse(os.path.exists(out))


class RobustnessTests(unittest.TestCase):
    """capture-15: other scan lengths, an empty depth stream and a model link that gives an error page."""

    def write_scan(self, folder, count):
        raw = os.path.join(folder, "raw")
        os.makedirs(raw)
        for i in range(count):
            open(os.path.join(raw, f"view_{i}.jpg"), "wb").write(b"\xff\xd8\xff")
            np.savez_compressed(os.path.join(raw, f"view_{i}.npz"), depth=np.zeros((4, 4), np.uint16),
                                K=np.eye(3), up=np.array([0.0, -1.0, 0.0]))

    def test_load_shots_reads_as_many_views_as_the_scan_has(self):
        for count in (4, 6, 8):
            with self.subTest(count=count), tempfile.TemporaryDirectory() as folder:
                self.write_scan(folder, count)
                shots, noise = sa.load_shots(folder)
                self.assertEqual(len(shots), count)
                self.assertIsNone(noise)

    def test_load_shots_without_views_says_so(self):
        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(os.path.join(folder, "raw"))
            with self.assertRaisesRegex(FileNotFoundError, "view_"):
                sa.load_shots(folder)

    def test_depth_noise_without_depth_frames_is_none(self):
        import threading
        import types
        cam = types.SimpleNamespace(_pump=lambda: None, _lock=threading.Lock(), _depths=[])
        depth = np.zeros((480, 640), np.uint16)
        depth[200:280, 280:360] = 300
        shot = types.SimpleNamespace(depth=depth, intrinsics=np.array([[466.0, 0, 320], [0, 466.0, 240], [0, 0, 1]]),
                                     up=np.array([0.0, -1.0, 0.0]))
        self.assertIsNotNone(sa.ds.find_object(shot.depth, shot.intrinsics, shot.up), "the artifact is seen")
        with mock.patch.object(sa.time, "sleep", lambda s: None), \
                mock.patch.object(sa.time, "monotonic", side_effect=[0, 0, 1, 2, 6, 7, 8, 9]):
            self.assertIsNone(sa.depth_noise(cam, shot))

    def response(self, status, body):
        import requests
        reply = mock.Mock(content=body, status_code=status)
        reply.raise_for_status.side_effect = None if status < 400 else requests.HTTPError(f"{status} Server Error")
        return reply

    def test_download_model_refuses_an_error_page_and_a_non_glb(self):
        for status, body in ((404, b"<html>not found</html>"), (200, b"<html>login</html>"), (200, b"")):
            with self.subTest(status=status, body=body[:10]):
                with mock.patch("requests.get", return_value=self.response(status, body)):
                    with self.assertRaises(SystemExit) as stop:
                        sa.download_model("http://pi.lan/model.glb")
                self.assertIn("model", str(stop.exception))

    def test_download_model_returns_a_glb(self):
        with mock.patch("requests.get", return_value=self.response(200, b"glTF\x02\0\0\0")):
            self.assertEqual(sa.download_model("http://pi.lan/model.glb")[:4], b"glTF")


if __name__ == "__main__":
    unittest.main()
