"""Unit tests for model_preview.py (the turning 3D model in the scanner window): small GLB files are
built here, plus the real Tripo model in docs/evidence when the checkout has it. No window is opened.

Run from scripts/scripts:  python -m unittest discover -s tests -v
"""
import contextlib
import io
import json
import math
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import model_preview  # noqa: E402
from model_preview import ModelPreview, PreviewError  # noqa: E402

REAL_MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "docs", "evidence",
                          "2026-12-03-oak-turntable", "scan_pot", "model_tripo_real_scale.glb")
POINTS = 40_000  # enough for small pictures, quick to build

# A unit cube: 4 vertices per face, so every face has its own normal.
_FACES = [((1, 0, 0), (0, 1, 0), (0, 0, 1)), ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
          ((0, 1, 0), (0, 0, 1), (1, 0, 0)), ((0, -1, 0), (1, 0, 0), (0, 0, 1)),
          ((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (0, 1, 0), (1, 0, 0))]


def box(size=(1.0, 1.0, 1.0)):
    """(positions, normals, triangle indices) of a box centred on the origin, wound counter-clockwise."""
    pos, nrm, tri = [], [], []
    for n, a, b in _FACES:
        n, a, b = np.array(n, float), np.array(a, float), np.array(b, float)
        base = len(pos)
        for sa, sb in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            pos.append((n + sa * a + sb * b) * np.array(size) / 2)
            nrm.append(n)
        tri += [(base, base + 1, base + 2), (base, base + 2, base + 3)]
    return np.array(pos, np.float32), np.array(nrm, np.float32), np.array(tri, np.uint32)


QUAD = np.array([[-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0]], np.float32)  # facing +z (the camera at angle 0)
QUAD_UV = np.array([[0, 1], [1, 1], [1, 0], [0, 0]], np.float32)  # glTF: v = 0 is the top row of the image


def make_glb(positions, indices=None, normals=None, uvs=None, colours=None, texture=None, factor=None,
             mode=None, node=None, index_type=5125, interleave=False, doc_extra=None, image_bytes=None,
             uv_type=5126, material=None):
    """A GLB with one mesh of one primitive in one node (``node``: extra node fields such as matrix;
    ``material``: extra material fields such as doubleSided)."""
    blob = bytearray()
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [dict({"mesh": 0}, **(node or {}))], "buffers": [{}], "bufferViews": [], "accessors": []}

    def view(data, stride=None):
        blob.extend(b"\0" * (-len(blob) % 4))
        entry = {"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)}
        if stride:
            entry["byteStride"] = stride
        blob.extend(data)
        doc["bufferViews"].append(entry)
        return len(doc["bufferViews"]) - 1

    def accessor(array, ctype, kind, view_index=None, offset=0, **extra):
        if view_index is None:
            view_index = view(np.ascontiguousarray(array).tobytes())
        doc["accessors"].append(dict({"bufferView": view_index, "byteOffset": offset, "componentType": ctype,
                                      "count": len(array), "type": kind}, **extra))
        return len(doc["accessors"]) - 1

    positions = np.asarray(positions, np.float32)
    attributes = {}
    if interleave and normals is not None:
        both = np.hstack([positions, np.asarray(normals, np.float32)])
        shared = view(both.tobytes(), stride=24)
        attributes["POSITION"] = accessor(positions, 5126, "VEC3", shared, 0)
        attributes["NORMAL"] = accessor(normals, 5126, "VEC3", shared, 12)
    else:
        attributes["POSITION"] = accessor(positions, 5126, "VEC3")
        if normals is not None:
            attributes["NORMAL"] = accessor(np.asarray(normals, np.float32), 5126, "VEC3")
    if uvs is not None:
        if uv_type == 5123:  # unsigned short, normalized
            attributes["TEXCOORD_0"] = accessor((np.asarray(uvs) * 65535).round().astype("<u2"), 5123, "VEC2",
                                                normalized=True)
        else:
            attributes["TEXCOORD_0"] = accessor(np.asarray(uvs, np.float32), 5126, "VEC2")
    if colours is not None:
        attributes["COLOR_0"] = accessor(np.asarray(colours, np.uint8), 5121, "VEC4", normalized=True)
    primitive = {"attributes": attributes}
    if indices is not None:
        dtype = {5121: np.uint8, 5123: np.uint16, 5125: np.uint32}[index_type]
        primitive["indices"] = accessor(np.asarray(indices).reshape(-1).astype(dtype), index_type, "SCALAR")
    if mode is not None:
        primitive["mode"] = mode
    if texture is not None or factor is not None or image_bytes is not None or material is not None:
        pbr = {}
        if factor is not None:
            pbr["baseColorFactor"] = list(factor)
        if texture is not None or image_bytes is not None:
            data = image_bytes if image_bytes is not None else cv2.imencode(".png", texture)[1].tobytes()
            doc["images"] = [{"bufferView": view(data), "mimeType": "image/png"}]
            doc["textures"] = [{"source": 0}]
            pbr["baseColorTexture"] = {"index": 0}
        doc["materials"] = [dict({"pbrMetallicRoughness": pbr}, **(material or {}))]
        primitive["material"] = 0
    doc["meshes"] = [{"primitives": [primitive]}]
    doc.update(doc_extra or {})
    blob.extend(b"\0" * (-len(blob) % 4))
    doc["buffers"][0]["byteLength"] = len(blob)
    body = json.dumps(doc).encode()
    body += b" " * (-len(body) % 4)
    chunks = struct.pack("<II", len(body), 0x4E4F534A) + body + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob)
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def cube_glb(**kwargs):
    pos, nrm, tri = box()
    return make_glb(pos, tri, normals=nrm, **kwargs)


def picture(glb, angle=0.0, size=(160, 120), points=POINTS):
    return ModelPreview.from_glb(glb, points).render(angle, *size)


def model_pixels(image):
    """Where the model is: the background is dark (at most 52 per channel), the lit model is brighter."""
    return image.max(axis=2) > 70


class RenderTests(unittest.TestCase):

    def test_a_cube_fills_the_middle_and_the_border_stays_background(self):
        image = picture(cube_glb())
        self.assertEqual(image.shape, (120, 160, 3))
        self.assertEqual(image.dtype, np.uint8)
        mask = model_pixels(image)
        self.assertTrue(mask[50:70, 70:90].all(), "the middle of the picture is the model, with no gaps")
        self.assertFalse(mask[:3].any() or mask[-3:].any() or mask[:, :3].any() or mask[:, -3:].any())

    def test_a_whole_turn_stays_inside_the_picture(self):
        pos, nrm, tri = box((0.4, 3.0, 1.6))  # tall and flat: its width changes as it turns
        preview = ModelPreview.from_glb(make_glb(pos, tri, normals=nrm), POINTS)
        widths = []
        for step in range(12):
            mask = model_pixels(preview.render(math.radians(step * 30), 160, 120))
            self.assertFalse(mask[:2].any() or mask[-2:].any() or mask[:, :2].any() or mask[:, -2:].any(), step)
            columns = np.flatnonzero(mask.any(axis=0))
            widths.append(columns[-1] - columns[0])
        self.assertGreater(max(widths), 1.8 * min(widths), "the model must really turn")

    def test_large_units_and_an_offset_do_not_change_the_picture(self):
        plain = picture(cube_glb())
        moved = picture(cube_glb(node={"translation": [500.0, -200.0, 30.0], "scale": [1000.0, 1000.0, 1000.0]}))
        self.assertLess(np.abs(plain.astype(int) - moved.astype(int)).mean(), 1.0)

    def test_a_node_matrix_and_a_parent_node_are_applied(self):
        # The cube squashed to a slab by its node's matrix (column-major), alone and under a parent node.
        matrix = [3, 0, 0, 0, 0, 0.2, 0, 0, 0, 0, 3, 0, 0, 0, 0, 1]
        alone = cube_glb(node={"matrix": matrix})
        parent = cube_glb(doc_extra={"nodes": [{"mesh": 0}, {"matrix": matrix, "children": [0]}],
                                     "scenes": [{"nodes": [1]}]})
        for data in (alone, parent):
            mask = model_pixels(picture(data))
            rows, columns = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
            self.assertGreater(columns[-1] - columns[0], 2 * (rows[-1] - rows[0]), "a wide, flat slab")

    def test_interleaved_and_separate_buffers_give_the_same_picture(self):
        pos, nrm, tri = box()
        separate = picture(make_glb(pos, tri, normals=nrm))
        interleaved = picture(make_glb(pos, tri, normals=nrm, interleave=True))
        np.testing.assert_array_equal(separate, interleaved)

    def test_every_index_type_gives_the_same_picture(self):
        pos, nrm, tri = box()
        pictures = [picture(make_glb(pos, tri, normals=nrm, index_type=t)) for t in (5121, 5123, 5125)]
        np.testing.assert_array_equal(pictures[0], pictures[1])
        np.testing.assert_array_equal(pictures[0], pictures[2])
        without = make_glb(pos[tri.reshape(-1)], normals=nrm[tri.reshape(-1)])  # no indices: every 3 vertices
        self.assertLess(np.abs(picture(without).astype(int) - pictures[0].astype(int)).mean(), 1.0)

    def test_strips_and_fans_cover_the_same_quad_as_triangles(self):
        normals = np.tile([0, 0, 1], (4, 1))
        triangles = model_pixels(picture(make_glb(QUAD, [0, 1, 2, 0, 2, 3], normals=normals)))
        for mode, indices in ((5, [0, 1, 3, 2]), (6, [0, 1, 2, 3])):
            mask = model_pixels(picture(make_glb(QUAD, indices, normals=normals, mode=mode)))
            overlap = (mask & triangles).sum() / (mask | triangles).sum()
            self.assertGreater(overlap, 0.97, mode)

    def test_the_texture_colours_the_model_the_right_way_up(self):
        # top left red, top right blue, bottom left green, bottom right white (BGR)
        texture = np.zeros((2, 2, 3), np.uint8)
        texture[0, 0], texture[0, 1], texture[1, 0], texture[1, 1] = (0, 0, 255), (255, 0, 0), (0, 255, 0), (255, 255, 255)
        normals = np.tile([0, 0, 1], (4, 1))
        for uv_type in (5126, 5123):
            image = picture(make_glb(QUAD, [0, 1, 2, 0, 2, 3], normals=normals, uvs=QUAD_UV, texture=texture,
                                     uv_type=uv_type), size=(200, 200)).astype(int)
            top_left, top_right = image[70, 70], image[70, 130]
            bottom_left, bottom_right = image[130, 70], image[130, 130]
            self.assertGreater(top_left[2], 2 * max(top_left[0], top_left[1]) + 20, (uv_type, top_left))
            self.assertGreater(top_right[0], 2 * max(top_right[1], top_right[2]) + 20, (uv_type, top_right))
            self.assertGreater(bottom_left[1], 2 * max(bottom_left[0], bottom_left[2]) + 20, (uv_type, bottom_left))
            self.assertGreater(min(bottom_right), 150, (uv_type, bottom_right))

    def test_the_colour_factor_and_the_vertex_colours_are_used(self):
        reddish = picture(cube_glb(factor=[1.0, 0.02, 0.02, 1.0]))[60, 80].astype(int)
        self.assertGreater(reddish[2], 3 * max(reddish[0], reddish[1]), reddish)
        pos, nrm, tri = box()
        green = np.tile([0, 255, 0, 255], (len(pos), 1))
        greenish = picture(make_glb(pos, tri, normals=nrm, colours=green))[60, 80].astype(int)
        self.assertGreater(greenish[1], 3 * max(greenish[0], greenish[2]), greenish)

    def test_a_texture_that_cannot_be_decoded_falls_back_to_the_colour_factor(self):
        normals = np.tile([0, 0, 1], (4, 1))
        image = picture(make_glb(QUAD, [0, 1, 2, 0, 2, 3], normals=normals, uvs=QUAD_UV, factor=[0.02, 0.02, 1.0, 1.0],
                                 image_bytes=b"not a picture at all"), size=(200, 200))
        blue = image[100, 100].astype(int)
        self.assertGreater(blue[0], 3 * max(blue[1], blue[2]), blue)

    def test_colour_factors_and_vertex_colours_are_linear_and_shown_as_srgb(self):
        # glTF: baseColorFactor and COLOR_0 are linear, the screen is sRGB: a factor of 0.5 is about 188
        # (a glTF viewer shows that), not 128 (review finding). Textures are sRGB already.
        grey = ModelPreview.from_glb(cube_glb(factor=[0.5, 0.5, 0.5, 1.0]), 2000)
        self.assertTrue(np.all(np.abs(grey._col.astype(int) - 188) <= 1), grey._col[:3])
        pos, nrm, tri = box()
        half = np.tile([128, 128, 128, 255], (len(pos), 1))
        coloured = ModelPreview.from_glb(make_glb(pos, tri, normals=nrm, colours=half), 2000)
        self.assertTrue(np.all(np.abs(coloured._col.astype(int) - 188) <= 1), coloured._col[:3])
        white = ModelPreview.from_glb(cube_glb(factor=[1.0, 1.0, 1.0, 1.0]), 2000)
        self.assertTrue(np.all(white._col == 255))

    def test_a_double_sided_sheet_is_seen_from_behind_and_a_one_sided_one_is_not(self):
        normals = np.tile([0, 0, 1], (4, 1))  # one open sheet facing the camera at angle 0
        one_sided = make_glb(QUAD, [0, 1, 2, 0, 2, 3], normals=normals)
        double_sided = make_glb(QUAD, [0, 1, 2, 0, 2, 3], normals=normals, material={"doubleSided": True})
        behind = math.pi
        self.assertTrue(model_pixels(picture(double_sided, behind, (200, 200)))[90:110, 90:110].all(),
                        "its back is meant to be seen")
        self.assertFalse(model_pixels(picture(one_sided, behind, (200, 200))).any(),
                         "the back of a one-sided surface is hidden, as in a glTF viewer")
        self.assertTrue(model_pixels(picture(one_sided, 0.0, (200, 200)))[90:110, 90:110].all())

    def test_normals_that_point_inwards_do_not_hide_the_model(self):
        pos, nrm, tri = box()
        right = picture(make_glb(pos, tri, normals=nrm))
        inwards = picture(make_glb(pos, tri, normals=-nrm))
        self.assertTrue(model_pixels(inwards)[50:70, 70:90].all())
        self.assertLess(np.abs(right.astype(int) - inwards.astype(int)).mean(), 1.0)

    def test_without_normals_and_mirrored_the_model_still_shows(self):
        pos, _, tri = box()
        for node in (None, {"scale": [-1.0, 1.0, 1.0]}):
            preview = ModelPreview.from_glb(make_glb(pos, tri, node=node), POINTS)
            for angle in (0.0, 1.0, 2.0):
                self.assertTrue(model_pixels(preview.render(angle, 160, 120))[50:70, 70:90].all(), (node, angle))

    def test_the_picture_is_the_same_every_time_and_after_a_whole_turn(self):
        pos, nrm, tri = box((0.4, 3.0, 1.6))
        glb = make_glb(pos, tri, normals=nrm)
        first, second = picture(glb, 0.5), picture(glb, 0.5)
        np.testing.assert_array_equal(first, second)
        self.assertLess(np.abs(first.astype(int) - picture(glb, 0.5 + 2 * math.pi).astype(int)).mean(), 0.5)
        self.assertGreater(np.abs(first.astype(int) - picture(glb, 0.5 + math.pi / 2).astype(int)).mean(), 5)

    def test_the_model_stays_out_of_the_text_bars(self):
        preview = ModelPreview.from_glb(cube_glb(), POINTS)
        for top, bottom in ((90, 30), (0, 60), (500, 500)):
            mask = model_pixels(preview.render(0.4, 400, 300, top=top, bottom=bottom))
            rows = np.flatnonzero(mask.any(axis=1))
            if top + bottom <= 0.75 * 300:
                self.assertGreaterEqual(rows[0], top, (top, bottom))
                self.assertLess(rows[-1], 300 - bottom, (top, bottom))
            self.assertGreater(rows[-1] - rows[0], 50, "still a sizeable model")

    def test_any_picture_size(self):
        preview = ModelPreview.from_glb(cube_glb(), POINTS)
        for width, height in ((800, 600), (640, 360), (33, 77), (1, 1)):
            image = preview.render(0.3, width, height)
            self.assertEqual(image.shape, (max(16, height), max(16, width), 3))

    def test_slow_frames_use_fewer_points_and_quick_frames_more_again(self):
        preview = ModelPreview.from_glb(cube_glb(), 60_000)
        self.assertEqual(preview.points, 60_000)
        for _ in range(40):
            preview._pace(1.0)
        self.assertEqual(preview.points, model_preview.MIN_POINTS)
        for _ in range(400):
            preview._pace(0.001)
        self.assertEqual(preview.points, 60_000)
        preview.render(0.0, 160, 120)  # draws with whatever number of points it has now


class UnreadableModelTests(unittest.TestCase):

    def assert_refused(self, glb, words):
        with self.assertRaises(PreviewError) as caught:
            ModelPreview.from_glb(glb, POINTS)
        self.assertIn(words, str(caught.exception))

    def test_not_a_glb(self):
        for data in (b"", b"glTF", b"garbage" * 10, None, "glTF text"):
            self.assert_refused(data, "not a GLB")
        self.assert_refused(b"glTF" + struct.pack("<II", 2, 40) + struct.pack("<II", 12, 0x4E4F534A) + b"{not json!!}",
                            "broken GLB")

    def test_compressed_external_sparse_and_bad_indices(self):
        pos, nrm, tri = box()
        self.assert_refused(make_glb(pos, tri, doc_extra={"extensionsRequired": ["KHR_draco_mesh_compression"]}),
                            "compressed")
        self.assert_refused(make_glb(pos, tri, doc_extra={"buffers": [{"uri": "model.bin", "byteLength": 10}]}),
                            "other files")
        self.assert_refused(make_glb(pos, tri + 100), "index outside")

    def test_sparse_accessors(self):
        glb = bytearray(make_glb(*box()[:1], box()[2]))
        length = struct.unpack_from("<I", glb, 12)[0]
        doc = json.loads(bytes(glb[20:20 + length]))
        doc["accessors"][0]["sparse"] = {"count": 1}
        body = json.dumps(doc).encode()
        body += b" " * (-len(body) % 4)
        rest = bytes(glb[20 + length:])
        chunks = struct.pack("<II", len(body), 0x4E4F534A) + body + rest
        self.assert_refused(struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks, "sparse")

    def test_no_surface(self):
        pos, nrm, tri = box()
        self.assert_refused(make_glb(pos, tri, mode=1), "no surface")  # lines
        self.assert_refused(make_glb(np.zeros((3, 3), np.float32), [0, 1, 2]), "no surface")  # a flat point
        self.assert_refused(make_glb(pos, tri, node={"scale": [0.0, 0.0, 0.0]}), "no surface")

    def test_an_accessor_outside_its_buffer(self):
        glb = bytearray(make_glb(*box()[:1], box()[2]))
        length = struct.unpack_from("<I", glb, 12)[0]
        doc = json.loads(bytes(glb[20:20 + length]))
        doc["accessors"][0]["count"] = 10_000
        body = json.dumps(doc).encode()
        body += b" " * (-len(body) % 4)
        chunks = struct.pack("<II", len(body), 0x4E4F534A) + body + bytes(glb[20 + length:])
        self.assert_refused(struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks, "outside its buffer")

    def test_load_says_why_and_returns_none(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertIsNone(model_preview.load(b"not a model"))
        self.assertIn("cannot be shown", out.getvalue())
        self.assertIsInstance(model_preview.load(cube_glb(), POINTS), ModelPreview)


@unittest.skipUnless(os.path.isfile(REAL_MODEL), "docs/evidence is not in this checkout")
class RealModelTests(unittest.TestCase):
    """The Tripo model of the pot scanned on 3 December 2026 (one textured mesh, 486 292 triangles)."""

    @classmethod
    def setUpClass(cls):
        with open(REAL_MODEL, "rb") as f:
            cls.preview = ModelPreview.from_glb(f.read())

    def test_it_is_drawn_whole_with_its_texture(self):
        self.assertEqual(self.preview.points, model_preview.POINTS)
        for angle in (0.0, 2.0, 4.0):
            image = self.preview.render(angle, 320, 240)  # drawn at this size: no scaling
            # the pot's shaded green foot is as dark as model_pixels() expects the background to be
            background = self.preview._background_of(320, 240)
            mask = np.abs(image.astype(int) - background.astype(int)).max(axis=2) > 6
            rows, columns = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
            self.assertGreater(rows[-1] - rows[0], 0.75 * 240, "a pot taller than wide fills the height")
            self.assertLess(columns[-1] - columns[0], rows[-1] - rows[0])
            self.assertFalse(mask[:2].any() or mask[-2:].any())
            middle = image[110:130, 150:170].reshape(-1, 3).astype(int)
            self.assertGreater(np.ptp(middle, axis=0).max(), 8, "a texture, not one flat colour")


if __name__ == "__main__":
    unittest.main()
