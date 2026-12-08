"""artifacts: copy missing rows with their files, and let the newer version of a changed row win."""
import collections

from .client import FATAL, ServerError
from .files import UNCHANGED, Side, carry_image, carry_model, carry_photos
from .util import PUBLIC, Sides, is_loopback, link_version, managed, parse_public, parse_ts, ref_text, ts_key

# Not part of the comparison: updated_at is bumped by the database on every write, the other two
# are specific to one server (a path on a device, a row of this server's model_files).
EXCLUDED = frozenset({"updated_at", "local_model_path", "model_file_id"})
LINKS = ("image_path", "model_url")  # links into a server's storage; photo_urls is a list of such links
# Columns that nothing ever empties, so an update never copies an empty value over a filled one: the
# filled one is copied the other way instead. photo_urls and the sizes come from later migrations (a server
# that got them later has them empty in all its older rows). model_url is only ever set (scanner, app); a
# row without it is a scan saved on both servers whose model could not be stored on one of them.
KEEP_FILLED = ("photo_urls", "length_mm", "width_mm", "height_mm", "model_url")
NO_MODEL_YET = ("pending", "processing")  # the scanner's statuses of a row without a model ("complete" with one)


def _empty(value):
    return value is None or value == [] or value == ""


def _photos(row):
    urls = row.get("photo_urls")
    return urls if isinstance(urls, list) else []


def _link_text(url, sides):
    ref = parse_public(url, sides)
    return ref_text(ref) if ref else url


def normalize(row, sides, columns=None):
    """Content of an artifact in server independent form (links to own storage become bucket/path).
    columns: only these are compared (the ones both servers have); None: all of them."""
    content = {}
    for name, value in row.items():
        if name in EXCLUDED or columns is not None and name not in columns:
            continue
        if name == "created_at" and value is not None:
            value = ts_key(value)
        elif name in LINKS and value:
            value = _link_text(value, sides)
        elif name == "photo_urls" and isinstance(value, list):
            value = [_link_text(url, sides) for url in value]
        content[name] = value
    return content


def infer_public(rows, remote_origins):
    """Origin of the links that artifacts of the local server already use (most common one). Loopback
    addresses are no use to a phone and are ignored."""
    counts = collections.Counter()
    for row in rows:
        for name in LINKS:
            url = row.get(name)
            if isinstance(url, str) and PUBLIC in url and not any(url.startswith(o) for o in remote_origins):
                origin = url.split(PUBLIC, 1)[0]
                if not is_loopback(origin):
                    counts[origin] += 1
    return counts.most_common(1)[0][0] if counts else None


def is_test_artifact(row):
    """An artifact made by a live test (server/tests, named "Selftest ..."). Like the test readings it is never
    copied: the test deletes it on its own server only, and a copy would come back from the other one."""
    return row is not None and str(row.get("name") or "").startswith("Selftest ")


def _stamp(row):
    return parse_ts(row.get("updated_at") or row.get("created_at"))


def winner(local_row, remote_row):
    """Side of the newer version; the Pi wins a tie."""
    return "local" if _stamp(local_row) >= _stamp(remote_row) else "remote"


def _lacking(new, changed):
    """Changed columns in which the version `new` only lacks what the other one has: empty KEEP_FILLED
    columns, and the scanner's "pending" or "processing" of a row that lacks the other one's model."""
    lacking = {name for name in changed if name in KEEP_FILLED and _empty(new[name])}
    if "model_url" in lacking and new.get("status") in NO_MODEL_YET:
        lacking.update(("status", "tripo_task_id"))  # the early row's task id is not copied onto a complete row
    return lacking


def _source(local_row, remote_row, contents):
    """Side whose version overwrites the other: the newer one, unless all it would change is to empty
    KEEP_FILLED columns that the other one has filled (then the other one fills them in)."""
    newer = winner(local_row, remote_row)
    older = "remote" if newer == "local" else "local"
    changed = [name for name, value in contents[newer].items() if value != contents[older].get(name)]
    return older if set(changed) <= _lacking(contents[newer], changed) else newer


def _known(values, side):
    """Only the columns the target has: a write that names any other column is refused (HTTP 400 PGRST204)."""
    return values if side.columns is None else {name: value for name, value in values.items() if name in side.columns}


def _guard(row):
    """Match for an update of a row we read: only while nobody changed it since."""
    return {"id": row["id"], **({"updated_at": row["updated_at"]} if row.get("updated_at") else {})}


NOTHING_TO_WRITE = "nothing to write"  # push(): the target row already holds every value


def push(row, existing, src, dst, sides, log):
    """Writes one artifact to dst (insert, or update of the existing row), files first.
    False when the target row changed since it was read (nothing written; the next run plans again);
    NOTHING_TO_WRITE when the target row already holds every value (no PATCH was sent)."""
    content = {name: value for name, value in row.items() if name not in EXCLUDED}
    defer = []  # replacements of different files: only after the row was written, never before
    image = carry_image(row, existing, src, dst, sides, log, defer)
    model = carry_model(row, existing, src, dst, sides, log, defer)
    content.update(image_path=image, model_url=model.url)
    if "photo_urls" in content:
        content["photo_urls"] = carry_photos(row, src, dst, sides, log)
    if model.file_id is not UNCHANGED:
        content["model_file_id"] = model.file_id
    if existing is not None:
        content.pop("id")
        for name in KEEP_FILLED:
            if _empty(content.get(name)) and not _empty(existing.get(name)):
                content.pop(name, None)  # the target keeps its value
        if "model_url" not in content:  # the target keeps its model, with its registry id and its status
            content.pop("model_file_id", None)
            if content.get("status") in NO_MODEL_YET:
                content.pop("status")
                content.pop("tripo_task_id", None)  # a complete row keeps tripo_task_id NULL
        elif (_empty(content.get("model_url")) and _empty(existing.get("model_url"))
              and content.get("status") in NO_MODEL_YET and existing.get("status") in NO_MODEL_YET
              and _empty(content.get("tripo_task_id")) and not _empty(existing.get("tripo_task_id"))):
            # Two rows still without a model: one without the Tripo task (e.g. the early row the scanner sent
            # before Tripo had made the task) does not empty the other's, from which the app can still fetch
            # the paid model. Only emptying is held back: a task the app cleared on one side is not copied back.
            content.pop("tripo_task_id")
        values = _known(content, dst)
        if all(existing.get(name) == value for name, value in values.items()):
            # Nothing differs (e.g. only a "?v=" token, and its photo could not be copied): a PATCH would
            # only move updated_at, on every run.
            _replace_files(defer, dst, log)
            return NOTHING_TO_WRITE
        if not dst.server.patch("artifacts", _guard(existing), values):
            return False
    else:
        stamp = {"updated_at": row["updated_at"]} if row.get("updated_at") else {}
        dst.server.insert("artifacts", [_known(dict(content, local_model_path=None, **stamp), dst)])
        if model.file_id:
            dst.server.patch("model_files", {"id": model.file_id}, {"artifact_id": row["id"]})
    _replace_files(defer, dst, log)
    return True


def _replace_files(defer, dst, log):
    for job in defer:
        try:
            job()
        except ServerError as err:
            if err.kind in FATAL:
                raise
            log(f"{dst.name}: a changed file was not replaced: {err}")


def points_elsewhere(row, side, sides):
    """True when a link of this row names a managed file on the other server's storage."""
    for url in [*(row.get(name) for name in LINKS), *_photos(row)]:
        ref = managed(parse_public(url, sides))
        if ref and ref.side != side:
            return True
    return False


def repair(row, src, dst, sides):
    """Finishes a copy that failed earlier: the row on dst still links to src's storage. The row is
    written only when the file arrived, so an equal pair of rows never loops. True when written."""
    quiet = lambda _message: None  # noqa: E731  (a refusal that persists would repeat in every run)
    image = carry_image(row, None, src, dst, sides, quiet)
    model = carry_model(row, None, src, dst, sides, quiet)
    changes = {}
    if image != (row.get("image_path") or ""):
        changes["image_path"] = image
    if model.url != row.get("model_url"):
        changes.update(model_url=model.url, model_file_id=model.file_id)
    photos = carry_photos(row, src, dst, sides, quiet)
    if photos != row.get("photo_urls"):
        changes["photo_urls"] = photos
    if not changes or not dst.server.patch("artifacts", _guard(row), changes):
        return False
    if changes.get("model_file_id"):
        dst.server.patch("model_files", {"id": changes["model_file_id"]}, {"artifact_id": row["id"]})
    return True


def _replaced_photo_source(local_row, remote_row, contents):
    """Side whose version is pushed although the two rows are equal: the app replaced the photo at the same
    storage path, which only changes the "?v=" token of image_path (the comparison ignores it). The side
    with a token wins; when both have one, the later token (the app writes the time of the replacement;
    updated_at also moves with the replicator's own writes). None when the tokens are equal."""
    tokens = {"local": link_version(local_row.get("image_path")), "remote": link_version(remote_row.get("image_path"))}
    if tokens["local"] == tokens["remote"] or not contents["local"].get("image_path"):
        return None
    if not tokens["remote"]:
        return "local"
    if not tokens["local"]:
        return "remote"
    return "local" if int(tokens["local"][3:]) >= int(tokens["remote"][3:]) else "remote"


def _plan(local_rows, remote_rows, sides, log, columns=None):
    """Actions ("push", id, source side, row on the target) and ("repair", id, side holding the stale link).
    columns: the ones both servers have (only they are compared)."""
    plan = []
    for art_id in sorted(set(local_rows) | set(remote_rows)):
        local_row, remote_row = local_rows.get(art_id), remote_rows.get(art_id)
        if is_test_artifact(local_row) or is_test_artifact(remote_row):
            continue
        try:
            if remote_row is None:
                plan.append(("push", art_id, "local", None))
            elif local_row is None:
                plan.append(("push", art_id, "remote", None))
            else:
                contents = {"local": normalize(local_row, sides, columns), "remote": normalize(remote_row, sides, columns)}
                if contents["local"] != contents["remote"]:
                    source = _source(local_row, remote_row, contents)
                    plan.append(("push", art_id, source, remote_row if source == "local" else local_row))
                else:
                    repairs = [("repair", art_id, name, None) for name, row in (("local", local_row), ("remote", remote_row))
                               if points_elsewhere(row, name, sides)]
                    # A replaced photo or model at an unchanged path: push the newer files (replaced only when
                    # known to be newer) and the token. The target's link then has the token, so this runs once.
                    source = None if repairs or "image_path" not in (columns or ("image_path",)) else \
                        _replaced_photo_source(local_row, remote_row, contents)
                    if source:
                        plan.append(("push", art_id, source, remote_row if source == "local" else local_row))
                    plan += repairs
        except ValueError as err:
            log(f"artifact {art_id} skipped: {err}")
    return plan


def _run_action(action, rows, sides, refs, log):
    kind, art_id, source, existing = action
    if kind == "repair":
        other = "remote" if source == "local" else "local"
        done = repair(rows[source][art_id], sides[other], sides[source], refs)
        if done:
            log(f"artifact {art_id}: finished the copy of its files to {source}")
        return done
    target = "remote" if source == "local" else "local"
    row = rows[source][art_id]
    done = push(row, existing, sides[source], sides[target], refs, log)
    if done is NOTHING_TO_WRITE:
        log(f"artifact {art_id} ({row.get('name')}): {target} already has these values, nothing written")
        return False  # not counted as written
    log(f"artifact {art_id} ({row.get('name')}): " + (f"{'updated' if existing else 'copied'} {source}->{target}"
                                                      if done else f"{target} changed meanwhile, left for the next run"))
    return done


MAX_NETWORK_SKIPS = 5  # more skipped artifacts than this in one run end it with exit 2


def _columns(servers, rows):
    """{side: columns of artifacts there}. select=* names every column in every row; a server without
    rows is asked which of the other server's columns it has."""
    found = {name: set(next(iter(rows[name].values()), ())) for name in servers}
    for name, server in servers.items():
        other = found["remote" if name == "local" else "local"]
        if not rows[name] and other:
            found[name] = server.columns("artifacts", other)
    return found


def sync_artifacts(local, remote, *, local_url, local_public, remote_url, log):
    """Both directions in one pass. Returns (written, failed, refused): refused counts the artifacts a
    server refused (HTTP 4xx), which do not heal by themselves; the other failures are retried next run."""
    rows = {name: {row["id"]: row for row in server.select("artifacts", {"select": "*", "order": "id.asc"})}
            for name, server in (("local", local), ("remote", remote))}
    columns = _columns({"local": local, "remote": remote}, rows)
    for side, other in (("local", "remote"), ("remote", "local")):
        only = sorted(columns[side] - columns[other])
        if only:  # a migration that reached one server only: everything else is still replicated
            log(f"artifacts: {', '.join(only)} only on {side}: not compared and not copied to {other} "
                f"(apply the migrations of supabase/migrations there)")
    public = local_public or infer_public(rows["local"].values(), (remote_url,))
    origins = tuple(dict.fromkeys(o for o in (public, local_url) if o))
    sides = {"local": Side("local", local, origins, public, columns["local"]),
             "remote": Side("remote", remote, (remote_url,), remote_url, columns["remote"])}
    refs = Sides({name: side.origins for name, side in sides.items()}, fallback="local")
    written = failed = refused = 0
    local.tolerant = remote.tolerant = True  # a network failure on one file skips that artifact only
    local.net_skips = remote.net_skips = 0
    try:
        for action in _plan(rows["local"], rows["remote"], refs, log, columns["local"] & columns["remote"]):
            try:
                written += bool(_run_action(action, rows, sides, refs, log))
            except ServerError as err:
                if err.kind in FATAL:
                    raise
                failed += 1
                # Not refusals: the 5xx / 408 / 429 and network kinds ("item"), and a 409 (duplicate key: the
                # scanner saved the same artifact on the target meanwhile; the next run compares the two).
                # A "setup" error (no public address for the Pi) never heals by itself, so it counts as refused.
                refused += err.kind == "setup" or err.kind == "http" and err.status != 409
                log(f"artifact {action[1]} skipped: {err}")
    finally:
        local.tolerant = remote.tolerant = False
    log(f"artifacts: {len(rows['local'])} local, {len(rows['remote'])} remote, {written} written, {failed} failed")
    if local.net_skips + remote.net_skips > MAX_NETWORK_SKIPS:
        raise ServerError("unreachable", f"{local.net_skips + remote.net_skips} artifacts were skipped because of network failures")
    return written, failed, refused
