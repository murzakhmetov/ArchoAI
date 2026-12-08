"""How accurate is a scanned 3D model? Compares a stored artifact model (GLB, real scale) with what
the OAK-D Lite measures of the real artifact on the turntable.

    ./venv/bin/python scan_accuracy.py --artifact <id> [--out DIR] [--ruler L,W,H]
    ./venv/bin/python scan_accuracy.py --model model.glb --shots DIR   # re-evaluate saved shots

The turntable turns once (6 x 60 degrees, no Tripo / Gemini), every view gives a 13 MP photo and a
depth map (median of 5 frames). For each view:

  * surface error: the artifact's depth points (millimetres, camera space) are aligned to the model
    by rigid ICP (rotation + translation, NO scaling: the model keeps the size the scanner gave it)
    and the distance from each point to the model surface is measured: median / mean / 90th / 95th
    percentile / RMS in mm;
  * silhouette IoU: the aligned model is projected with the colour camera's intrinsics and compared
    with the artifact's outline in the photo (intersection over union, 1.0 = identical);
  * size: the model's height and horizontal extents against the depth measurement of this turn, and
    against a ruler measurement when --ruler is given (the only independent reference).

The depth camera's own noise (per-pixel standard deviation over 8 frames on the artifact) is
measured too: the surface error cannot be expected below it. Writes report.md, metrics.json, an
overlay image per view and the raw shots (photo + depth) into the output folder.
"""
import argparse
import glob
import json
import math
import os
import struct
import sys
import time

import cv2
import numpy as np
from scipy.spatial import cKDTree

import depth_scan as ds
from glb_scale import _local_matrix, _split

STEPS = 6
COMPONENTS = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
SIZES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


# --- the model --------------------------------------------------------------------------------------

def _accessor(doc, binary, index):
    acc = doc["accessors"][index]
    view = doc["bufferViews"][acc["bufferView"]]
    dtype = np.dtype(COMPONENTS[acc["componentType"]])
    width = SIZES[acc["type"]]
    start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = view.get("byteStride") or dtype.itemsize * width
    count = acc["count"]
    if stride == dtype.itemsize * width:
        data = np.frombuffer(binary, dtype, count * width, start).reshape(count, width)
    else:
        rows = np.frombuffer(binary, np.uint8, stride * (count - 1) + dtype.itemsize * width, start)
        data = np.lib.stride_tricks.as_strided(rows.view(dtype), (count, width), (stride, dtype.itemsize))
    data = data.astype(np.float64 if acc["componentType"] == 5126 else np.int64)
    if acc.get("normalized"):
        data = data / np.iinfo(dtype).max
    return data


def load_mesh(glb):
    """(vertices in millimetres, faces) of the default scene, node transforms applied (Y is up)."""
    doc, rest = _split(glb)
    binary = rest[0][1] if rest else b""
    scene = doc["scenes"][doc.get("scene", 0)]
    verts, faces, offset = [], [], 0
    stack = [(i, np.eye(4)) for i in scene.get("nodes", [])]
    while stack:
        index, parent = stack.pop()
        node = doc["nodes"][index]
        world = parent @ _local_matrix(node)
        if "mesh" in node:
            for prim in doc["meshes"][node["mesh"]]["primitives"]:
                pos = _accessor(doc, binary, prim["attributes"]["POSITION"])
                pos = (world @ np.c_[pos, np.ones(len(pos))].T).T[:, :3]
                idx = (_accessor(doc, binary, prim["indices"]).reshape(-1, 3) if "indices" in prim
                       else np.arange(len(pos)).reshape(-1, 3))
                verts.append(pos)
                faces.append(idx + offset)
                offset += len(pos)
        stack += [(c, world) for c in node.get("children", [])]
    return np.vstack(verts) * 1000.0, np.vstack(faces).astype(np.int64)


def sample_surface(verts, faces, count, seed=0):
    """Points spread evenly (by area) over the mesh surface."""
    rng = np.random.default_rng(seed)
    a, b, c = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    chosen = rng.choice(len(faces), size=count, p=area / area.sum())
    u, v = rng.random((2, count))
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    return a[chosen] + u[:, None] * (b[chosen] - a[chosen]) + v[:, None] * (c[chosen] - a[chosen])


def model_size(verts):
    """(length, width, height) mm: height along Y, length / width along the horizontal principal axes."""
    height = verts[:, 1].max() - verts[:, 1].min()
    flat = verts[:, [0, 2]] - verts[:, [0, 2]].mean(0)
    _, _, axes = np.linalg.svd(flat[:: max(1, len(flat) // 20000)], full_matrices=False)
    ext = [np.ptp(flat @ axis) for axis in axes]
    return max(ext), min(ext), height


# --- alignment ----------------------------------------------------------------------------------------

def kabsch(src, dst):
    """Rotation R and translation t minimising |R src + t - dst| (no scaling)."""
    cs, cd = src.mean(0), dst.mean(0)
    u, _, vt = np.linalg.svd((src - cs).T @ (dst - cd))
    d = np.sign(np.linalg.det(vt.T @ u.T))
    r = vt.T @ np.diag([1, 1, d]) @ u.T
    return r, cd - r @ cs


def rotation_between(a, b):
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    v, c = np.cross(a, b), float(a @ b)
    if np.linalg.norm(v) < 1e-9:
        return np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k * ((1 - c) / np.linalg.norm(v) ** 2)


def align(observed, model_points, tree, up, iterations=40, keep=0.9, max_points=4000):
    """Pose (R, t) that puts the model into camera space over the observed points, found by trimmed
    point-to-point ICP from several starting turns about the vertical axis (on at most ``max_points``
    of the observed points). Returns (R, t, distances of ALL observed points to the model)."""
    view = np.array([0.0, 0.0, 1.0]) - up * up[2]
    view /= np.linalg.norm(view)
    radius = 0.5 * np.ptp(model_points[:, 0])
    rng = np.random.default_rng(0)
    fit = observed if len(observed) <= max_points else observed[rng.choice(len(observed), max_points, replace=False)]
    best = None
    for yaw in np.radians([0, 45, 90, 135, 180, 225, 270, 315]):
        cy, sy = np.cos(yaw), np.sin(yaw)
        r = rotation_between(np.array([0, 1.0, 0]), up) @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
        t = fit.mean(0) + view * radius * 0.6 - r @ model_points.mean(0)
        previous = None
        for _ in range(iterations):
            local = (fit - t) @ r  # camera -> model space: R^T (p - t)
            dist, idx = tree.query(local, workers=-1)
            sel = dist <= np.quantile(dist, keep)
            dr, dt = kabsch(local[sel], model_points[idx[sel]])  # model ~ dr local + dt
            r_new = r @ dr.T  # local' = dr local + dt  <=>  p = t + r dr^T (local' - dt)
            t = t - r_new @ dt
            r = r_new
            score = float(np.median(dist))
            if previous is not None and abs(previous - score) < 1e-3:
                break
            previous = score
        score = float(np.median(tree.query((fit - t) @ r, workers=-1)[0]))
        if best is None or score < best[0]:
            best = (score, r, t)
    _, r, t = best
    dist, _ = tree.query((observed - t) @ r, workers=-1)
    return r, t, dist


def silhouette(verts, faces, r, t, k, shape, points=None):
    """Filled outline of the model (camera pose r, t; intrinsics k) at image size shape (h, w).

    Dense surface points are projected, small gaps closed and the outer contour filled (filling all
    triangles at once with cv2.fillPoly would use the even-odd rule and leave holes where they overlap)."""
    if points is None:
        points = sample_surface(verts, faces, 400_000, seed=1)
    cam = points @ r.T + t
    z = np.maximum(cam[:, 2], 1.0)
    x = np.round(k[0][0] * cam[:, 0] / z + k[0][2]).astype(int)
    y = np.round(k[1][1] * cam[:, 1] / z + k[1][2]).astype(int)
    inside = (x >= 0) & (x < shape[1]) & (y >= 0) & (y < shape[0])
    mask = np.zeros(shape, np.uint8)
    mask[y[inside], x[inside]] = 1
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    found = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros(shape, np.uint8)
    cv2.drawContours(filled, found[0] if len(found) == 2 else found[1], -1, 1, -1)
    return filled > 0


# --- capture ------------------------------------------------------------------------------------------

def capture(out_dir, settle=0.8):
    """One turn with the OAK-D on the turntable; saves and returns the shots, and the depth noise."""
    from oak_camera import OakCamera
    from turntable import Turntable, turn_moves
    raw = os.path.join(out_dir, "raw")
    os.makedirs(raw, exist_ok=True)
    noise = None
    with Turntable() as table:
        moves = turn_moves(table.steps_per_turn, STEPS)  # whole steps that add up to one turn
        cam = OakCamera()
        try:
            start = time.monotonic()
            while time.monotonic() - start < 4:
                cam.read()
            lens = cam.lock_exposure()
            print(f"Focus locked: {lens}")
            for i in range(STEPS):
                time.sleep(settle)
                shot = cam.shot()
                if i == 0:
                    noise = depth_noise(cam, shot)
                open(os.path.join(raw, f"view_{i}.jpg"), "wb").write(shot.jpeg)
                np.savez_compressed(os.path.join(raw, f"view_{i}.npz"), depth=shot.depth, K=shot.intrinsics, up=shot.up)
                print(f"  view {i + 1}/{STEPS} taken")
                table.rotate(moves[i])
            cam.unlock()
        finally:
            cam.release()
            table.off()
    json.dump({"depth_noise_mm": noise}, open(os.path.join(raw, "noise.json"), "w"))
    return load_shots(out_dir)


def depth_noise(cam, shot):
    """Median per-pixel standard deviation of the depth on the artifact over 8 frames (mm)."""
    det = ds.find_object(shot.depth, shot.intrinsics, shot.up)
    if det is None:
        return None
    frames = []
    start = time.monotonic()
    while len(frames) < 8 and time.monotonic() - start < 5:
        cam._pump()
        with cam._lock:
            frames = [f for t, f in cam._depths if t > start]
        time.sleep(0.05)
    if not frames:  # the depth stream gave nothing in 5 s
        return None
    stack = np.stack(frames).astype(float)
    valid = (stack > 0).all(axis=0) & det.mask
    return round(float(np.median(stack[:, valid].std(axis=0))), 2) if valid.any() else None


def download_model(url):
    """The .glb behind a model link; stops with a clear message when the server answers with an error
    page or anything that is not a glTF binary."""
    import requests
    response = requests.get(url, timeout=300)
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        sys.exit(f"the model could not be downloaded: {exc}")
    glb = response.content
    if glb[:4] != b"glTF":
        sys.exit(f"the model link did not give a .glb file (got {len(glb)} bytes starting with {glb[:20]!r})")
    return glb


def load_shots(out_dir):
    from oak_camera import Shot
    raw = os.path.join(out_dir, "raw")
    shots = []
    # A scan of the turntable scanner has SCAN_ANGLES views (default 6): read as many as there are.
    count = len(glob.glob(os.path.join(raw, "view_*.npz")))
    if count == 0:
        raise FileNotFoundError(f"no view_<n>.npz in {raw}")
    for i in range(count):
        data = np.load(os.path.join(raw, f"view_{i}.npz"))
        shots.append(Shot(jpeg=open(os.path.join(raw, f"view_{i}.jpg"), "rb").read(), depth=data["depth"],
                          intrinsics=data["K"], up=data["up"]))
    noise_file = os.path.join(raw, "noise.json")
    noise = json.load(open(noise_file)).get("depth_noise_mm") if os.path.exists(noise_file) else None
    return shots, noise


# --- evaluation ---------------------------------------------------------------------------------------

def parse_ruler(value):
    """(length, width, height) in mm from "L,W,H" (or from three numbers). ValueError unless these
    are exactly three numbers above 0: else the comparison would only fail at the very end, after the
    turntable has turned and every view was aligned."""
    parts = value.split(",") if isinstance(value, str) else value
    try:
        sizes = tuple(float(part) for part in parts)
    except (TypeError, ValueError):
        sizes = ()
    if len(sizes) != 3 or not all(math.isfinite(size) and size > 0 for size in sizes):
        raise ValueError(f"--ruler needs length,width,height in mm, three numbers above 0 such as 120,80,95 "
                         f"(got {value!r})")
    return sizes


def evaluate(glb, shots, out_dir, ruler=None, work_width=1000):
    ruler = parse_ruler(ruler) if ruler else None
    verts, faces = load_mesh(glb)
    model_points = sample_surface(verts, faces, 150_000)
    outline_points = sample_surface(verts, faces, 400_000, seed=1)
    tree = cKDTree(model_points)
    views, measurements = [], []
    for i, shot in enumerate(shots):
        image = cv2.imdecode(np.frombuffer(shot.jpeg, np.uint8), cv2.IMREAD_COLOR)
        det = ds.find_object(shot.depth, shot.intrinsics, shot.up)
        if det is None:
            views.append({"view": i, "error": "artifact not found in the depth map"})
            measurements.append(None)
            continue
        mask = ds.refine_mask(image, det.mask, background=det.background, table=det.table)
        fine = ds.with_mask(det, mask)
        measurements.append(ds.measure(fine, shot.depth, shot.intrinsics, shot.up))
        k = shot.intrinsics
        ys, xs = np.nonzero(fine.mask & (shot.depth > ds.MIN_DEPTH_MM)
                            & (shot.depth < det.front_mm + ds.BACKGROUND_GAP_MM))
        z = shot.depth[ys, xs].astype(float)
        observed = np.stack([(xs - k[0][2]) * z / k[0][0], (ys - k[1][2]) * z / k[1][1], z], axis=1)
        r, t, dist = align(observed, model_points, tree, np.asarray(shot.up, float))
        h = int(round(image.shape[0] * work_width / image.shape[1]))
        scale = work_width / shot.depth.shape[1]
        k_work = np.array(k, float) * [[scale], [scale], [1]]
        model_mask = silhouette(verts, faces, r, t, k_work, (h, work_width), outline_points)
        photo_mask = cv2.resize(mask.astype(np.uint8), (work_width, h), interpolation=cv2.INTER_AREA) > 0
        iou = float((model_mask & photo_mask).sum() / max(1, (model_mask | photo_mask).sum()))
        views.append({"view": i, "angle_deg": i * 360 // len(shots), "depth_points": int(len(observed)),
                      "distance_mm": round(det.distance_mm, 1),
                      "surface_error_mm": {"median": round(float(np.median(dist)), 2),
                                           "mean": round(float(dist.mean()), 2),
                                           "p90": round(float(np.percentile(dist, 90)), 2),
                                           "p95": round(float(np.percentile(dist, 95)), 2),
                                           "rms": round(float(np.sqrt((dist ** 2).mean())), 2),
                                           "within_2mm_pct": round(100 * float((dist <= 2).mean()), 1),
                                           "within_5mm_pct": round(100 * float((dist <= 5).mean()), 1)},
                      "silhouette_iou": round(iou, 3)})
        draw_overlay(image, photo_mask, model_mask, xs, ys, dist, shot.depth.shape, work_width,
                     os.path.join(out_dir, f"overlay_view_{i}.jpg"), views[-1])
    all_err = [v["surface_error_mm"] for v in views if "surface_error_mm" in v]
    measured = ds.combine(measurements)
    length, width, height = model_size(verts)
    summary = {
        "model": {"vertices": int(len(verts)), "triangles": int(len(faces)),
                  "size_mm": {"length": round(length, 1), "width": round(width, 1), "height": round(height, 1)}},
        "depth_measured_size_mm": dict(zip(("length", "width", "height"), measured)) if measured else None,
        "ruler_size_mm": dict(zip(("length", "width", "height"), ruler)) if ruler else None,
        "surface_error_mm_median_over_views": round(float(np.median([e["median"] for e in all_err])), 2) if all_err else None,
        "surface_error_mm_p95_over_views": round(float(np.median([e["p95"] for e in all_err])), 2) if all_err else None,
        "within_5mm_pct_over_views": round(float(np.median([e["within_5mm_pct"] for e in all_err])), 1) if all_err else None,
        "silhouette_iou_mean": round(float(np.mean([v["silhouette_iou"] for v in views if "silhouette_iou" in v])), 3)
        if all_err else None,
        "views": views,
    }
    for ref_name in ("depth_measured_size_mm", "ruler_size_mm"):
        ref = summary[ref_name]
        if ref:
            model = summary["model"]["size_mm"]
            summary[ref_name.replace("_size_mm", "_size_error")] = {
                key: {"model_mm": model[key], "reference_mm": ref[key], "error_mm": round(model[key] - ref[key], 1),
                      "error_pct": round(100 * (model[key] - ref[key]) / ref[key], 1)} for key in model}
    return summary


def draw_overlay(image, photo_mask, model_mask, xs, ys, dist, depth_shape, work_width, path, info):
    h = photo_mask.shape[0]
    out = cv2.resize(image, (work_width, h), interpolation=cv2.INTER_AREA)
    sx, sy = work_width / depth_shape[1], h / depth_shape[0]
    for x, y, d in zip(xs[::2], ys[::2], dist[::2]):
        colour = (60, 200, 60) if d <= 2 else (0, 210, 255) if d <= 5 else (40, 40, 230)
        cv2.circle(out, (int(x * sx), int(y * sy)), 1, colour, -1)
    for m, colour in ((photo_mask, (255, 255, 255)), (model_mask, (255, 0, 255))):
        found = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(out, found[0] if len(found) == 2 else found[1], -1, colour, 2, cv2.LINE_AA)
    e = info["surface_error_mm"]
    lines = [f"view {info['view'] + 1} ({info['angle_deg']} deg), {info['distance_mm'] / 10:.0f} cm",
             f"surface error median {e['median']} mm, p95 {e['p95']} mm",
             f"silhouette IoU {info['silhouette_iou']}",
             "white = photo outline, magenta = 3D model",
             "dots: green <=2 mm, yellow <=5 mm, red >5 mm"]
    for j, text in enumerate(lines):
        cv2.putText(out, text, (12, 28 + 26 * j), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.putText(out, text, (12, 28 + 26 * j), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.imwrite(path, out, [cv2.IMWRITE_JPEG_QUALITY, 88])


def write_report(summary, out_dir, title, noise):
    m = summary["model"]["size_mm"]
    lines = [f"# {title}", "",
             f"Model: {summary['model']['vertices']:,} vertices, {summary['model']['triangles']:,} triangles, "
             f"{m['length']} x {m['width']} x {m['height']} mm (length x width x height).", ""]
    lines += ["## Summary", "", "| Measure | Value |", "| --- | --- |",
              f"| Surface error, median over views (median distance of depth points to the model) | **{summary['surface_error_mm_median_over_views']} mm** |",
              f"| Surface error, 95th percentile (median over views) | {summary['surface_error_mm_p95_over_views']} mm |",
              f"| Depth points within 5 mm of the model (median over views) | {summary['within_5mm_pct_over_views']} % |",
              f"| Silhouette IoU, mean over views | **{summary['silhouette_iou_mean']}** |",
              f"| Depth camera noise on the artifact (per-pixel std, 8 frames) | {noise if noise is not None else 'n/a'} mm |", ""]
    for key, label in (("depth_measured_size_error", "OAK-D depth measurement of this turn"),
                       ("ruler_size_error", "ruler")):
        err = summary.get(key)
        if err:
            lines += [f"## Size: model vs {label}", "", "| | Model | Reference | Error |", "| --- | --- | --- | --- |"]
            for dim, v in err.items():
                lines.append(f"| {dim} | {v['model_mm']} mm | {v['reference_mm']} mm | {v['error_mm']:+} mm ({v['error_pct']:+} %) |")
            lines.append("")
    lines += ["## Per view", "", "| View | Angle | Distance | Depth points | Median | Mean | p95 | RMS | <=2 mm | <=5 mm | IoU |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for v in summary["views"]:
        if "surface_error_mm" not in v:
            lines.append(f"| {v['view'] + 1} | | | {v.get('error')} | | | | | | | |")
            continue
        e = v["surface_error_mm"]
        lines.append(f"| {v['view'] + 1} | {v['angle_deg']} deg | {v['distance_mm'] / 10:.1f} cm | {v['depth_points']} | "
                     f"{e['median']} | {e['mean']} | {e['p95']} | {e['rms']} | {e['within_2mm_pct']} % | "
                     f"{e['within_5mm_pct']} % | {v['silhouette_iou']} |")
    lines += ["", "Overlays: " + ", ".join(f"[view {v['view'] + 1}](overlay_view_{v['view']}.jpg)"
                                         for v in summary["views"] if "silhouette_iou" in v), ""]
    open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8").write("\n".join(lines))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--artifact", help="artifact id on the Pi: its model_url is evaluated")
    parser.add_argument("--model", help="a local GLB instead of --artifact")
    parser.add_argument("--shots", help="folder with raw/ shots of an earlier run (no turntable needed)")
    parser.add_argument("--out", default=None)
    parser.add_argument("--ruler", help="length,width,height in mm measured with a ruler")
    args = parser.parse_args()
    try:  # checked before anything is captured or downloaded
        ruler = parse_ruler(args.ruler) if args.ruler else None
    except ValueError as exc:
        parser.error(str(exc))
    out_dir = args.out or os.path.join("scans", "accuracy_" + time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(out_dir, exist_ok=True)
    if args.model:
        glb = open(args.model, "rb").read()
    elif args.artifact:
        import requests
        from dotenv import dotenv_values
        env = dotenv_values(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "archoai_app", ".env"))
        url, key = env["SUPABASE_URL"], env["SUPABASE_KEY"]
        rows = requests.get(f"{url}/rest/v1/artifacts?id=eq.{args.artifact}&select=name,model_url",
                            headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=30).json()
        model_url = rows[0]["model_url"] if isinstance(rows, list) and rows else None
        if model_url is None:  # the scanner key may not read artifacts: ask the Pi's database directly
            import subprocess
            model_url = subprocess.run(
                ["docker", "exec", "supabase_db_ArchoAI", "psql", "-U", "supabase_admin", "-d", "postgres", "-At", "-c",
                 "select model_url from public.artifacts where id = '%s'" % args.artifact.replace("'", "")],
                capture_output=True, text=True).stdout.strip() or None
        if not model_url:
            sys.exit("artifact or its model not found: use --model")
        glb = download_model(model_url)
    else:
        sys.exit("--artifact or --model is required")
    open(os.path.join(out_dir, "model.glb"), "wb").write(glb)
    if args.shots:
        if os.path.abspath(args.shots) != os.path.abspath(out_dir):
            import shutil
            shutil.copytree(os.path.join(args.shots, "raw"), os.path.join(out_dir, "raw"), dirs_exist_ok=True)
        shots, noise = load_shots(out_dir)
    else:
        shots, noise = capture(out_dir)
    summary = evaluate(glb, shots, out_dir, ruler)
    summary["depth_noise_mm"] = noise
    json.dump(summary, open(os.path.join(out_dir, "metrics.json"), "w"), indent=2)
    write_report(summary, out_dir, "3D model accuracy", noise)
    print(open(os.path.join(out_dir, "report.md"), encoding="utf-8").read())
    print(f"\nReport: {out_dir}/report.md")


if __name__ == "__main__":
    main()
