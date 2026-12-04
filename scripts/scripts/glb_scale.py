"""Real-world scale for a GLB model: glTF units are metres, Tripo models come normalised (about 1 unit).

scale_glb_to_height(glb, height_m) wraps the scene's root nodes in one new node with a uniform scale,
so the model's height (its Y extent, glTF "up") equals the measured height of the artifact. The mesh
data is not touched; the app's viewer (model-viewer) frames the model automatically and shows it at
true size in AR.
"""
import json
import struct

import numpy as np

GLB_MAGIC = b"glTF"
JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942


def _split(glb):
    if glb[:4] != GLB_MAGIC:
        raise ValueError("not a GLB")
    _, _, total = struct.unpack_from("<4sII", glb, 0)
    offset, chunks = 12, []
    while offset + 8 <= min(total, len(glb)):
        length, kind = struct.unpack_from("<II", glb, offset)
        chunks.append((kind, glb[offset + 8: offset + 8 + length]))
        offset += 8 + length
    if not chunks or chunks[0][0] != JSON_CHUNK:
        raise ValueError("the GLB has no JSON chunk")
    return json.loads(chunks[0][1].rstrip(b" \x00").decode("utf-8")), chunks[1:]


def _join(doc, rest):
    body = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    body += b" " * (-len(body) % 4)
    out = [struct.pack("<II", len(body), JSON_CHUNK), body]
    for kind, data in rest:
        pad = b"\x00" * (-len(data) % 4)
        out += [struct.pack("<II", len(data) + len(pad), kind), data, pad]
    payload = b"".join(out)
    return struct.pack("<4sII", GLB_MAGIC, 2, 12 + len(payload)) + payload


def _local_matrix(node):
    if "matrix" in node:
        return np.array(node["matrix"], float).reshape(4, 4).T  # glTF stores column-major
    t = np.array(node.get("translation", [0, 0, 0]), float)
    x, y, z, w = node.get("rotation", [0, 0, 0, 1])
    s = np.array(node.get("scale", [1, 1, 1]), float)
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    m = np.eye(4)
    m[:3, :3] = r * s
    m[:3, 3] = t
    return m


def bounds(doc):
    """(min xyz, max xyz) of the default scene in metres, from the accessors' min / max."""
    scene = doc.get("scenes", [{}])[doc.get("scene", 0)]
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    stack = [(i, np.eye(4)) for i in scene.get("nodes", [])]
    while stack:
        index, parent = stack.pop()
        node = doc["nodes"][index]
        world = parent @ _local_matrix(node)
        if "mesh" in node:
            for prim in doc["meshes"][node["mesh"]].get("primitives", []):
                acc = doc["accessors"][prim["attributes"]["POSITION"]]
                if "min" not in acc or "max" not in acc:
                    continue
                a, b = np.array(acc["min"], float), np.array(acc["max"], float)
                corners = np.array([[x, y, z, 1] for x in (a[0], b[0]) for y in (a[1], b[1]) for z in (a[2], b[2])])
                pts = (world @ corners.T).T[:, :3]
                lo, hi = np.minimum(lo, pts.min(0)), np.maximum(hi, pts.max(0))
        stack += [(c, world) for c in node.get("children", [])]
    if not np.isfinite(lo).all():
        raise ValueError("the model has no positions")
    return lo, hi


def scale_glb_to_height(glb, height_m):
    """The GLB with a uniform scale so that its height (Y) is ``height_m`` metres."""
    doc, rest = _split(glb)
    lo, hi = bounds(doc)
    current = hi[1] - lo[1]
    if current <= 0 or height_m <= 0:
        raise ValueError("zero height")
    factor = float(height_m / current)
    scene = doc["scenes"][doc.get("scene", 0)]
    doc["nodes"].append({"name": "ArchoAI real scale", "scale": [factor] * 3, "children": list(scene.get("nodes", []))})
    scene["nodes"] = [len(doc["nodes"]) - 1]
    extras = doc.setdefault("asset", {}).setdefault("extras", {})
    extras["archoai_height_m"] = round(float(height_m), 4)
    return _join(doc, rest), factor
