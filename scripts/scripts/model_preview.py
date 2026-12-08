"""The scanned artifact's 3D model, turning, for the scanner window (CameraView.show_model).

After a scan the camera window shows the Tripo model turning around its vertical axis. Only numpy and
OpenCV are used (no OpenGL, no new package; it runs on the Pi): load() reads the GLB once and covers
its surface with coloured points (texture, vertex colours or material colour, as the model has them),
render() draws them for one angle with a depth buffer and simple lighting, and fills the small gaps
between the points. A frame that takes too long is drawn with fewer points next time.
"""
import base64
import math
import struct
import time

import cv2
import numpy as np

from glb_scale import BIN_CHUNK, _local_matrix, _split

POINTS = 200_000           # points on the surface (fewer when the frames are too slow, see render())
MIN_POINTS = 30_000
FRAME_SECONDS = 0.04       # render() aims at this time per frame
RENDER_HEIGHT = 300        # pixels: the model is drawn at this height, then scaled to the window
MIN_RENDER_HEIGHT = 96     # ... or lower, down to this, when there are too few points for it (see DENSITY)
DENSITY = 1.0              # points per pixel where the surface faces the camera: fewer leave gaps open
TILT_DEGREES = 18          # the camera looks down on the model a little
DISTANCE = 3.5             # camera distance in model radii: a little perspective
MARGIN = 0.9               # the model fills this part of its space at the angle it is widest
MAX_TRIANGLES = 3_000_000  # larger models are not shown (memory on the Pi)
LIGHT = np.array([-0.45, 0.6, 0.66], np.float32) / np.linalg.norm([-0.45, 0.6, 0.66])  # upper left, front
AMBIENT, DIFFUSE = 0.38, 0.72
DEPTH_TOLERANCE = 0.08     # model radii: a point farther than this behind its neighbours is hidden by them
TOP_COLOUR, BOTTOM_COLOUR = (52, 46, 42), (22, 20, 18)  # background, BGR

COMPRESSED = {"KHR_draco_mesh_compression", "EXT_meshopt_compression"}
_DTYPES = {5120: "<i1", 5121: "<u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
_SIZES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
_REPEAT, _CLAMP, _MIRROR = 10497, 33071, 33648
_INDEX_BITS = 21           # point number in the depth key (POINTS < 2 ** 21)
_EMPTY = np.float32(1e9)   # depth of a pixel without a point


class PreviewError(ValueError):
    """The model cannot be shown: not a GLB, or something this preview does not read."""


def load(glb, points=POINTS):
    """ModelPreview of the GLB bytes, or None when it cannot be shown (the reason is printed): a model
    that cannot be shown must never stop a scan."""
    try:
        return ModelPreview.from_glb(glb, points)
    except Exception as exc:
        print(f"  The 3D model cannot be shown in the window: {exc}")
        return None


class ModelPreview:
    def __init__(self, positions, normals, colours, cull, area):
        """positions: (n, 3) spread evenly over the surface, around the origin, radius 1; normals: (n, 3)
        unit; colours: (n, 3) BGR uint8; cull: whether the normals can be trusted to hide the back of the
        model; area: the surface area in the same units (radius 1)."""
        self._pts = np.ascontiguousarray(positions, np.float32)
        self._nrm = np.ascontiguousarray(normals, np.float32)
        self._col = np.ascontiguousarray(colours, np.uint8)
        self._cull = bool(cull)
        self._area = max(float(area), 1e-9)
        self._n = len(self._pts)
        # The same points as rows of x, y, z for render(): plain products instead of matrix ones (see _dot).
        self._ptsT, self._nrmT = np.ascontiguousarray(self._pts.T), np.ascontiguousarray(self._nrm.T)
        self._seconds, self._frames = None, 0  # average time of a frame, frames since the last change
        self._background = {}
        self._extent = self._turn_extent()

    @classmethod
    def from_glb(cls, glb, points=POINTS):
        try:
            return cls(*_surface(glb, points))
        except PreviewError:
            raise
        except (KeyError, IndexError, TypeError, ValueError, AttributeError, struct.error,
                np.linalg.LinAlgError) as exc:
            raise PreviewError(f"a broken GLB ({type(exc).__name__}: {exc})") from None

    @property
    def points(self):
        """Points drawn per frame now (all of them, or fewer while the frames are too slow)."""
        return self._n

    def render(self, angle, width, height, top=0, bottom=0):
        """The model turned by ``angle`` (radians, about its vertical axis), as a BGR picture of
        width x height on a dark background. ``top`` and ``bottom``: pixels that text bars will cover
        there; the model is fitted between them."""
        started = time.perf_counter()
        width, height = max(16, int(width)), max(16, int(height))
        top, bottom = max(0.0, float(top)), max(0.0, float(bottom))
        if top + bottom > 0.75 * height:  # the bars leave at least a quarter of the picture
            top, bottom = (value * 0.75 * height / (top + bottom) for value in (top, bottom))
        ih = min(RENDER_HEIGHT, height)
        iw, f, cx, cy = self._layout(width, height, top, bottom, ih)
        # Points per pixel where the surface faces the camera (the sparsest place: a surface seen at a
        # slant packs its points closer), at the distance of the model's front.
        density = self._n / self._area * ((DISTANCE - 0.6) / f) ** 2
        if density < DENSITY:  # too few points for so many pixels: drawn smaller and scaled up, without gaps
            ih = max(min(MIN_RENDER_HEIGHT, ih), round(ih * math.sqrt(density / DENSITY)))
            iw, f, cx, cy = self._layout(width, height, top, bottom, ih)
        image = self._background_of(iw, ih).copy()
        depth = np.full(iw * ih, _EMPTY, np.float32)
        rot = _rotation(angle)

        pts, nrm, col = self._ptsT[:, :self._n], self._nrmT[:, :self._n], self._col[:self._n]
        if self._cull:  # the back of the model is hidden anyway: half the points, no show-through
            front = np.flatnonzero(_dot(nrm, rot[2]) > -0.25)
            pts, nrm, col = pts[:, front], nrm[:, front], col[front]
        dist = DISTANCE - _dot(pts, rot[2])
        scale = f / dist
        u = cx + _dot(pts, rot[0]) * scale
        v = cy - _dot(pts, rot[1]) * scale
        inside = np.flatnonzero((u >= 0) & (u < iw) & (v >= 0) & (v < ih))
        if len(inside):
            pixel = v[inside].astype(np.int64) * iw + u[inside].astype(np.int64)
            # The nearest point of each pixel: one key per point, depth first, then its number.
            near = np.clip((dist[inside] - (DISTANCE - 1.0)) * 32767.0, 0, 65535).astype(np.int64)
            keys = np.full(iw * ih, np.iinfo(np.int64).max, np.int64)
            np.minimum.at(keys, pixel, (near << _INDEX_BITS) | np.arange(len(inside), dtype=np.int64))
            hit = np.flatnonzero(keys != np.iinfo(np.int64).max)
            win = inside[keys[hit] & ((1 << _INDEX_BITS) - 1)]
            light = AMBIENT + DIFFUSE * np.abs(_dot(nrm[:, win], _dot(rot, LIGHT)))  # LIGHT in model space
            shaded = np.minimum(col[win] * light[:, None], 255.0) + 0.5
            image.reshape(-1, 3)[hit] = shaded.astype(np.uint8)
            depth[hit] = dist[win]
            _fill_gaps(image, depth.reshape(ih, iw))
        if (iw, ih) != (width, height):
            image = cv2.resize(image, (width, height), interpolation=cv2.INTER_LINEAR)
        self._pace(time.perf_counter() - started)
        return image

    # --- inside ---------------------------------------------------------------------------------------

    def _pace(self, seconds):
        """Fewer points while the frames take too long, more again when there is time to spare."""
        self._seconds = seconds if self._seconds is None else 0.8 * self._seconds + 0.2 * seconds
        self._frames += 1
        if self._frames < 4:  # the first frames after a change also pay for setting up
            return
        if self._seconds > FRAME_SECONDS * 1.25 and self._n > MIN_POINTS:
            self._n = max(MIN_POINTS, int(self._n * 0.85))
        elif self._seconds < FRAME_SECONDS * 0.6 and self._n < len(self._pts):
            self._n = min(len(self._pts), int(self._n * 1.1) + 1)
        else:
            return
        self._seconds, self._frames = None, 0

    def _layout(self, width, height, top, bottom, ih):
        """(width, pixels per projected unit, centre x, centre y) of a drawing ``ih`` pixels high that is
        scaled to width x height afterwards, with the model between ``top`` and ``bottom``."""
        iw = max(16, round(width * ih / height))
        x0, x1, y0, y1 = self._extent
        free = (height - top - bottom) * ih / height
        f = MARGIN * min(iw / (x1 - x0), free / (y1 - y0))
        return iw, f, iw / 2 - f * (x0 + x1) / 2, top * ih / height + free / 2 + f * (y0 + y1) / 2

    def _turn_extent(self):
        """(x min, x max, y min, y max) of the projected model over a whole turn (before scaling to pixels)."""
        some = self._ptsT[:, :4000]
        x0 = y0 = math.inf
        x1 = y1 = -math.inf
        for step in range(36):
            rot = _rotation(math.radians(step * 10))
            dist = DISTANCE - _dot(some, rot[2])
            x, y = _dot(some, rot[0]) / dist, _dot(some, rot[1]) / dist
            x0, x1, y0, y1 = min(x0, x.min()), max(x1, x.max()), min(y0, y.min()), max(y1, y.max())
        pad = 1e-3  # a flat or thin model must not divide by zero
        return float(x0) - pad, float(x1) + pad, float(y0) - pad, float(y1) + pad

    def _background_of(self, width, height):
        if (width, height) not in self._background:
            t = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
            top, bottom = np.array(TOP_COLOUR, np.float32), np.array(BOTTOM_COLOUR, np.float32)
            column = (top * (1 - t) + bottom * t + 0.5).astype(np.uint8)
            self._background = {(width, height): np.repeat(column, width, axis=1)}
        return self._background[(width, height)]


def _dot(rows, vector):
    """rows (x, y and z rows of points) times a 3-vector: one value per point. Plain numpy products on
    purpose: a matrix product goes to OpenBLAS, whose threads then spin on every core for a while after
    each call (measured: 4 times the CPU of a whole frame, for the same frame time)."""
    return rows[0] * vector[0] + rows[1] * vector[1] + rows[2] * vector[2]


def _srgb(linear):
    """Linear colour values (glTF colour factors and vertex colours) as sRGB, as the screen and the
    textures have them."""
    linear = np.clip(np.asarray(linear, np.float32), 0.0, 1.0)
    return np.where(linear <= 0.0031308, 12.92 * linear, 1.055 * np.power(linear, 1 / 2.4) - 0.055).astype(np.float32)


def _rotation(angle):
    """Turn by ``angle`` about the vertical (y) axis, then tilt the top towards the camera."""
    c, s = math.cos(angle), math.sin(angle)
    t = math.radians(TILT_DEGREES)
    turn = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    tilt = np.array([[1, 0, 0], [0, math.cos(t), -math.sin(t)], [0, math.sin(t), math.cos(t)]])
    return (tilt @ turn).astype(np.float32)


def _fill_gaps(image, depth, passes=2):
    """Pixels between the points (and points seen through such a gap) take the mean colour of their
    nearest neighbours; the outline of the model does not grow along its edges."""
    kernel = np.ones((3, 3), np.uint8)
    for _ in range(passes):
        nearest = cv2.erode(depth, kernel)  # the nearest depth around each pixel
        source = (depth < _EMPTY) & (depth <= nearest + DEPTH_TOLERANCE)
        weight = source.astype(np.float32)
        count = cv2.boxFilter(weight, -1, (3, 3), normalize=False, borderType=cv2.BORDER_CONSTANT)
        total = cv2.boxFilter(image.astype(np.float32) * weight[..., None], -1, (3, 3), normalize=False,
                              borderType=cv2.BORDER_CONSTANT)
        fill = ~source & (count >= 4)
        if not fill.any():
            return
        image[fill] = (total[fill] / count[fill][:, None] + 0.5).astype(np.uint8)
        depth[fill] = nearest[fill]


# --- reading the GLB ----------------------------------------------------------------------------------

def _surface(glb, count):
    """(positions, normals, colours, cull) of ``count`` points spread evenly over the model's surface."""
    if not isinstance(glb, (bytes, bytearray, memoryview)) or len(glb) < 20 or bytes(glb[:4]) != b"glTF":
        raise PreviewError("not a GLB file")
    doc, chunks = _split(bytes(glb))
    compressed = COMPRESSED.intersection(doc.get("extensionsRequired") or [])
    if compressed:
        raise PreviewError(f"compressed meshes ({', '.join(sorted(compressed))}) are not read")
    binary = next((data for kind, data in chunks if kind == BIN_CHUNK), None)
    cache = {}

    def buffer(index):
        if index not in cache:
            uri = doc["buffers"][index].get("uri")
            if uri is None:
                if binary is None:
                    raise PreviewError("the GLB has no binary chunk")
                cache[index] = binary
            elif uri.startswith("data:"):
                cache[index] = base64.b64decode(uri.split(",", 1)[1])
            else:
                raise PreviewError("the model keeps its data in other files")
        return cache[index]

    parts = []
    for mesh, world in _instances(doc):
        for prim in doc["meshes"][mesh].get("primitives") or []:
            part = _primitive(doc, buffer, prim, world)
            if part is not None:
                parts.append(part)
    if sum(len(part["area"]) for part in parts) > MAX_TRIANGLES:
        raise PreviewError(f"more than {MAX_TRIANGLES} triangles")
    areas = np.concatenate([part["area"] for part in parts]) if parts else np.zeros(0)
    total = float(areas.sum(dtype=np.float64))
    if not total > 0:
        raise PreviewError("the model has no surface (no triangles)")
    # Systematic sampling: every triangle gets its share of the points, rounded so that the sum is exact.
    edges = np.floor(np.concatenate(([0.0], np.cumsum(areas, dtype=np.float64) * (count / total))) + 0.5)
    per_triangle = np.diff(edges.astype(np.int64))
    rng = np.random.default_rng(20261208)  # the same picture every time
    out, start = [], 0
    for part in parts:
        n = len(part["area"])
        out.append(_sample(doc, buffer, part, per_triangle[start:start + n], rng))
        start += n
    pts = np.concatenate([o[0] for o in out])
    nrm = np.concatenate([o[1] for o in out])
    col = np.concatenate([o[2] for o in out])
    keep = np.isfinite(pts).all(1) & np.isfinite(nrm).all(1) & np.isfinite(col).all(1)
    pts, nrm, col = pts[keep], nrm[keep], col[keep]
    if len(pts) < 3:
        raise PreviewError("the model has no surface")
    lo, hi = pts.min(0), pts.max(0)
    pts = pts - (lo + hi) / 2
    radius = float(np.sqrt((pts.astype(np.float64) ** 2).sum(1).max()))
    if not radius > 0:
        raise PreviewError("the model is a single point")
    pts = pts / radius
    # Normals that point into the model (a broken file) would hide its front: turn them around.
    outward = (nrm * pts).sum(1) / np.maximum(np.linalg.norm(pts, axis=1), 1e-6)
    if outward.mean() < -0.3:
        nrm = -nrm
    order = rng.permutation(len(pts))  # any first n points are spread over the whole model
    # Hiding the back needs normals, and a surface whose back is meant to be seen (doubleSided: e.g. an
    # open sheet) must keep it.
    cull = all(part["normals"] and not part["double_sided"] for part in parts)
    return pts[order], nrm[order], np.clip(col[order] + 0.5, 0, 255).astype(np.uint8), cull, total / radius ** 2


def _instances(doc):
    """(mesh index, 4 x 4 world matrix) of every mesh in the default scene."""
    nodes = doc.get("nodes") or []
    scenes = doc.get("scenes")
    if scenes:
        roots = scenes[doc.get("scene", 0)].get("nodes") or []
    else:  # no scene: every node that is nobody's child
        children = {c for node in nodes for c in node.get("children") or []}
        roots = [i for i in range(len(nodes)) if i not in children]
    seen, out = set(), []
    stack = [(i, np.eye(4)) for i in roots]
    while stack:
        index, parent = stack.pop()
        if index in seen:  # a broken file with a loop of nodes
            continue
        seen.add(index)
        node = nodes[index]
        world = parent @ _local_matrix(node)
        if "mesh" in node:
            out.append((node["mesh"], world))
        stack += [(child, world) for child in node.get("children") or []]
    return out


def _accessor(doc, buffer, index):
    """The accessor's values as an (count, components) array; normalized integers become 0..1 (-1..1)."""
    acc = doc["accessors"][index]
    if "sparse" in acc:
        raise PreviewError("sparse accessors are not read")
    dtype = np.dtype(_DTYPES[acc["componentType"]])
    size = _SIZES[acc["type"]]
    count = int(acc["count"])
    if count < 0:
        raise PreviewError("a negative accessor count")
    if "bufferView" not in acc:  # glTF: all zeros
        return np.zeros((count, size), np.float32)
    view = doc["bufferViews"][acc["bufferView"]]
    data = buffer(view["buffer"])
    item = dtype.itemsize * size
    stride = int(view.get("byteStride") or item)
    view_start = int(view.get("byteOffset", 0))
    view_end = view_start + int(view["byteLength"])
    start = view_start + int(acc.get("byteOffset", 0))
    end = start + stride * (count - 1) + item if count else start
    if stride < item or start < view_start or end > view_end or view_end > len(data):
        raise PreviewError("an accessor outside its buffer")
    if count == 0:
        return np.zeros((0, size), dtype)
    raw = np.frombuffer(data, np.uint8, end - start, start)
    rows = np.lib.stride_tricks.as_strided(raw, (count, item), (stride, 1), writeable=False)
    values = np.ascontiguousarray(rows).view(dtype).reshape(count, size)
    if acc.get("normalized") and dtype.kind in "iu":
        values = np.maximum(values / float(np.iinfo(dtype).max), -1.0).astype(np.float32)
    return values


def _primitive(doc, buffer, prim, world):
    """The primitive's triangles in world space, or None when it has no surface (points, lines)."""
    attributes = prim.get("attributes") or {}
    if prim.get("mode", 4) not in (4, 5, 6) or "POSITION" not in attributes:
        return None
    linear = world[:3, :3]
    det = float(np.linalg.det(linear))
    if not abs(det) > 1e-30:  # scaled to nothing
        return None
    pos = _accessor(doc, buffer, attributes["POSITION"])[:, :3].astype(np.float64) @ linear.T + world[:3, 3]
    tri = _triangles(doc, buffer, prim, len(pos))
    if len(tri) == 0:
        return None
    pos = pos.astype(np.float32)
    cross = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    area = 0.5 * np.linalg.norm(cross, axis=1)
    area[~np.isfinite(area)] = 0.0
    material = doc["materials"][prim["material"]] if "material" in prim else {}
    return {"prim": prim, "pos": pos, "tri": tri, "area": area, "cross": cross,
            "normal_matrix": np.linalg.inv(linear).T, "mirrored": det < 0, "normals": "NORMAL" in attributes,
            "double_sided": bool(material.get("doubleSided"))}


def _triangles(doc, buffer, prim, vertices):
    mode = prim.get("mode", 4)
    if "indices" in prim:
        idx = _accessor(doc, buffer, prim["indices"]).reshape(-1).astype(np.int64)
    else:
        idx = np.arange(vertices, dtype=np.int64)
    if mode == 4:
        tri = idx[:len(idx) // 3 * 3].reshape(-1, 3)
    elif len(idx) < 3:
        tri = np.zeros((0, 3), np.int64)
    elif mode == 5:  # strip: every other triangle is wound the other way
        tri = np.stack([idx[:-2], idx[1:-1], idx[2:]], axis=1)
        tri[1::2] = tri[1::2][:, [1, 0, 2]]
    else:  # fan
        tri = np.stack([np.full(len(idx) - 2, idx[0]), idx[1:-1], idx[2:]], axis=1)
    if len(tri) and (tri.min() < 0 or tri.max() >= vertices):
        raise PreviewError("an index outside the vertices")
    return tri


def _sample(doc, buffer, part, counts, rng):
    """(positions, normals, BGR colours as floats) of the points that fall on this primitive."""
    which = np.repeat(np.arange(len(counts)), counts)
    corners = part["tri"][which]
    r1, r2 = rng.random(len(which), dtype=np.float32), rng.random(len(which), dtype=np.float32)
    root = np.sqrt(r1)
    bary = np.stack([1 - root, root * (1 - r2), root * r2], axis=1)  # uniform inside the triangle

    def mix(values):
        return (bary[:, 0, None] * values[corners[:, 0]] + bary[:, 1, None] * values[corners[:, 1]]
                + bary[:, 2, None] * values[corners[:, 2]])

    prim, attributes = part["prim"], part["prim"]["attributes"]
    pts = mix(part["pos"])
    face = part["cross"][which] * (-1.0 if part["mirrored"] else 1.0)
    face /= np.maximum(np.linalg.norm(face, axis=1, keepdims=True), 1e-30)
    if part["normals"]:
        normals = _accessor(doc, buffer, attributes["NORMAL"])[:, :3].astype(np.float32) @ part["normal_matrix"].T
        nrm = mix(normals.astype(np.float32))
        length = np.linalg.norm(nrm, axis=1, keepdims=True)
        nrm = np.where(length > 1e-12, nrm / np.maximum(length, 1e-12), face)
    else:
        nrm = face
    factor, texture, texcoord, wrap = _material(doc, buffer, prim)
    col = np.tile(_srgb(factor[:3])[::-1] * 255.0, (len(which), 1))  # texture pixels are sRGB already
    if texture is not None and f"TEXCOORD_{texcoord}" in attributes:
        uv = mix(_accessor(doc, buffer, attributes[f"TEXCOORD_{texcoord}"])[:, :2].astype(np.float32))
        h, w = texture.shape[:2]
        x = np.minimum((_wrap(uv[:, 0], wrap[0]) * w).astype(np.int64), w - 1)
        y = np.minimum((_wrap(uv[:, 1], wrap[1]) * h).astype(np.int64), h - 1)
        col *= texture[y, x].astype(np.float32) / 255.0
    if "COLOR_0" in attributes:
        rgb = mix(_accessor(doc, buffer, attributes["COLOR_0"])[:, :3].astype(np.float32))
        col *= _srgb(rgb[:, ::-1])
    return pts.astype(np.float32), nrm.astype(np.float32), col


def _wrap(t, mode):
    if mode == _CLAMP:
        return np.clip(t, 0.0, 1.0)
    if mode == _MIRROR:
        t = np.mod(t, 2.0)
        return np.where(t > 1.0, 2.0 - t, t)
    return np.mod(t, 1.0)  # REPEAT, the glTF default


def _material(doc, buffer, prim):
    """(base colour factor RGBA, BGR texture or None, texture coordinate set, (wrap s, wrap t))."""
    material = doc["materials"][prim["material"]] if "material" in prim else {}
    pbr = material.get("pbrMetallicRoughness") or {}
    factor = [float(c) for c in (pbr.get("baseColorFactor") or [1.0, 1.0, 1.0, 1.0])][:4]
    info = pbr.get("baseColorTexture")
    if not info:
        return factor, None, 0, (_REPEAT, _REPEAT)
    texture = doc["textures"][info["index"]]
    source = texture.get("source")
    if source is None:  # EXT_texture_webp and the like keep the image in an extension
        source = next((ext["source"] for ext in (texture.get("extensions") or {}).values()
                       if isinstance(ext, dict) and "source" in ext), None)
    sampler = doc["samplers"][texture["sampler"]] if "sampler" in texture else {}
    wrap = (sampler.get("wrapS", _REPEAT), sampler.get("wrapT", _REPEAT))
    image = _image(doc, buffer, doc["images"][source]) if source is not None else None
    return factor, image, int(info.get("texCoord", 0)), wrap


def _image(doc, buffer, image):
    """BGR pixels of a glTF image, or None when OpenCV cannot decode it (the material colour is used)."""
    if "bufferView" in image:
        view = doc["bufferViews"][image["bufferView"]]
        start = int(view.get("byteOffset", 0))
        raw = bytes(buffer(view["buffer"])[start:start + int(view["byteLength"])])
    elif str(image.get("uri", "")).startswith("data:"):
        raw = base64.b64decode(image["uri"].split(",", 1)[1])
    else:
        return None  # a separate file
    if not raw:
        return None
    try:
        return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error:
        return None
