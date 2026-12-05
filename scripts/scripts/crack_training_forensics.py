#!/usr/bin/env python3
"""How were the crack model's weights (scripts/scripts/pretrained_net_G.pth) trained? Everything the file
itself records, a search of git history for training records, which training runs can leave the file's
step counter where it is, and two experiments with the model: the gap between the dataset images it was
(perhaps) trained on and held-out images, and a fingerprint of the BatchNorm statistics stored in the file.

    ./venv/bin/python crack_training_forensics.py --deepcrack DATA/DeepCrack --crack500 DATA/crack500 \\
        --cfd DATA/CrackForest-dataset --konskyrt SRC/Concrete-Crack-Detection-Segmentation \\
        --deepsegmentor SRC/DeepSegmentor --work CACHE \\
        --out ../../docs/evidence/2026-12-05-deepcrack-training

It downloads nothing. The inputs are pinned in PINNED_SOURCES:
  DATA/DeepCrack            dataset/DeepCrack.zip of github.com/yhlleo/DeepCrack (sha256 ec3fc2be...),
                            unzipped: train_img + train_lab (300 photos), test_img + test_lab (237)
  DATA/crack500             crack500/ of github.com/guoguolord/CrackDataset @ e19d711: train + label (1517)
                            and val + val_label (379): 640 x 360 crops of CRACK500's training photos
  DATA/CrackForest-dataset  github.com/cuilimeng/CrackForest-dataset @ ed57c2d: image, groundTruth (118)
  SRC/...                   git clones, all branches, of the two repositories (history is searched)
The team repository whose history is searched is the one this file lives in (--repo to change it).
A stage whose inputs are missing is skipped and metrics.json says so. Without torch only the file,
history and arithmetic stages run (the file is then read by this script's own restricted pickle reader).
--work caches the model runs (per-image results, BatchNorm statistics): delete it to recompute everything.

The two experiments:
  gap   Runs the scanner's own crack step (crack_accuracy.evaluate, i.e. util.inference_utils.inference)
        on DeepCrack's 300 training and 237 test photos and on a seeded sample of CRACK500 crops, in four
        configurations: InstanceNorm at 512 x 512 (the scanner), InstanceNorm at 256 x 256 (the training
        size), the checkpoint's BatchNorm layers in eval mode (stored running statistics) and the same
        BatchNorm layers with per-image statistics (train mode, momentum 0, nothing updated: how
        DeepSegmentor's test.py runs the model). Pooled and per-image P/R/F1/IoU, ODS/OIS, Mann-Whitney U
        tests on the per-image F1 and bootstrap intervals of the pooled F1 differences.
  bn    With batch size 1, a BatchNorm layer in train mode normalises every image by that image's own
        statistics and moves its running statistics 10% (momentum 0.1) towards them. The stored running
        statistics are therefore an average of the last ~20 training images (with their augmentation),
        weighted 0.1, 0.09, 0.081, ... This stage recomputes, in train mode and with no weight updates,
        the per-image statistics of every BatchNorm input for candidate image sets (preprocessed as
        DeepSegmentor's loader does: cv2 decode, BGR -> RGB, bicubic resize, random flips, and in the
        2019 code a random affine warp for half the images), averages them, and compares the averages
        with the stored statistics per layer (mean shift in feature SDs, |log variance ratio|, symmetric
        Gaussian KL). Each candidate's null distribution comes from simulated EMA sequences of its own
        images, which gives p-values for two statistics: the KL averaged over the layers (the first
        layers dominate it) and the same with each layer divided by its simulated median (every layer
        weighs the same). Two halves of DeepCrack's training split check the calibration.
"""
import argparse
import collections
import csv
import functools
import hashlib
import io
import json
import math
import os
import pickle
import pickletools
import platform
import re
import struct
import subprocess
import sys
import time
import zipfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import crack_accuracy as ca  # noqa: E402  (numpy only at import time)

WEIGHTS = ca.WEIGHTS
STEP_COUNT = 150000  # num_batches_tracked of every BatchNorm layer in the file (checked when the file is read)

# --- pinned external sources ----------------------------------------------------------------------------

PINNED_SOURCES = {
    "deepsegmentor": {
        "url": "https://github.com/yhlleo/DeepSegmentor", "commit": "57164e6808019d1ec27100cc69e1b71ea2de8368",
        "what": "PyTorch DeepCrack training code; deepcrack_networks.py is byte-identical to the team's copy",
        "also_read_at": {
            "4b714b84ffe713d128f58c9dfb6b0bf2b784290b": "2019-09-06T21:20:06+02:00, README first links the "
            "pretrained DeepCrack model (Google Drive id 1MAwIlWw27feU8EEkP8pgbia7kcuxBwEG, labelled 'Fine-tuned')",
            "50cdc149bfd5152eb9eb817333f947c493cfc15b": "2019-09-10T10:36:51+02:00, models/base_model.py: "
            "update_learning_rate calls scheduler.step() (plateau: step(metric)); before this commit it called "
            "scheduler.step(self.metric) with self.metric = 0 for every policy",
            "f06321b4ebea2c49f0d187216bc7e2edee99b36d": "2019-09-07T01:12:28+02:00, deepcrack_model.py weight decay "
            "back to 2e-4",
            "b66252062b3ead35c7a7dbd12edb2510291159e6": "2019-09-05T22:51:35+02:00, deepcrack_model.py weight decay "
            "2e-4 -> 2e-5",
            "25b0d73b86ce552c478c8ec28de1377376598ded": "2019-09-06T17:19:16+02:00, train_deepcrack.sh "
            "NUM_CLASSES=1 (one output channel, as in the file)",
        },
        "history": "all 294 commits of the default branch (a full mirror clone; pull-request refs removed)"},
    "konskyrt": {
        "url": "https://github.com/konskyrt/Concrete-Crack-Detection-Segmentation",
        "commit": "f83722b0123faf41ae950814513149082f7ef055",
        "weights_added_in": "0063be8447e4d0884ebf651c71f5af4d14eb606b",
        "other_branch": {"ref": "cursor/swe-and-product-assessment-report-a9bc",
                         "commit": "55593f18abb2212072f13db9cd955ef9b341675b"}},
    "deepcrack_dataset": {
        "url": "https://github.com/yhlleo/DeepCrack", "commit": "8202a60701068645c883ed68b95fd3f30914d90c",
        "file": "dataset/DeepCrack.zip", "bytes": 67708808,
        "sha256": "ec3fc2bee3b71c2cc3c74739cbc51c97b77f78193d08ce3dda0e16d7d41bf585",
        "licence": "README: non-commercial research and educational use only"},
    "crack500_crops": {
        "url": "https://github.com/guoguolord/CrackDataset", "commit": "e19d7110af25c79ecd0e137cfa1ad3a858a66c8d",
        "folder": "crack500 (train 1517 + val 379 = 1896 crops of 640 x 360)",
        "licence": "no licence file; the CRACK500 authors ask for citation (github.com/fyangneil/"
                   "pavement-crack-detection @ 956083b0816493191d8d5a6739e24d47fe22deaa). No images are copied"},
    "crackforest": {
        "url": "https://github.com/cuilimeng/CrackForest-dataset", "commit": "ed57c2d96754e6c7d105805cd29aeeb3a799f267",
        "licence": "README: non-commercial research purposes only. No images are copied"},
    "dzdl_crack_detector": {
        "url": "https://github.com/DZDL/crack-detector", "commit": "2ba5230ee6230c5532a6bcb53415c0bde261e60c",
        "what": "another public deployment of DeepSegmentor's DeepCrack (test options only, no weights in git)"},
    "pytorch": {
        "url": "https://github.com/pytorch/pytorch",
        "tags": {"v0.3.1": "2b4748011b5881583567bb166801ca6625f2fdda", "v0.4.0": "3749c581b79cba49f511b19fa02c0f50fa05b250",
                 "v0.4.1": "a24163a95edb193ff7b06e98cd69bf7cfd4c0d2f (committed 2018-07-25)",
                 "v1.0.0": "db5d3131d16f57abd4f13d3f4b885d5f67bf6644 (committed 2018-12-06)",
                 "v1.6.0": "b31f58de6fa8bbda5353b3c77d9be4914399724d"},
        "commits": {"3bfa7258b3ec680328e0ebf9dc72a92833bcd2f3":
                    "2018-10-16 'Don't serialize hooks (#11705)': torch/tensor.py pickles OrderedDict() instead "
                    "of self._backward_hooks (None)"},
        "files": {"torch/optim/lr_scheduler.py at v0.4.1": {
            "sha256": "ca826073ffa54372464f73da97f4733f8c69e0467ce935ce61dd5390b9218f05",
            "what": "_LRScheduler.step(epoch) sets last_epoch = epoch; StepLR's lr is base_lr * gamma ** "
                    "(last_epoch // step_size) and LambdaLR's base_lr * lambda(last_epoch): step(0) keeps base_lr"}}},
}

# What each PyTorch release writes (read from torch/tensor.py, torch/serialization.py and
# torch/nn/modules/batchnorm.py at the tags above).
VERSION_RULES = [
    {"fact": "container", "value": "legacy", "implies": {"max_exclusive": None},
     "why": "torch.save writes the legacy (non-zip) layout by default up to 1.5 and with "
            "_use_new_zipfile_serialization=False after that (the zip layout is the default from 1.6.0)"},
    {"fact": "rebuild_function", "value": "_rebuild_tensor_v2", "implies": {"min": (0, 4, 0)},
     "why": "tensors are rebuilt with torch._utils._rebuild_tensor_v2 from 0.4.0 (0.3.1 uses _rebuild_tensor)"},
    {"fact": "num_batches_tracked", "value": True, "implies": {"min": (0, 4, 1)},
     "why": "BatchNorm's num_batches_tracked buffer and its state-dict version 2 first appear in 0.4.1"},
    {"fact": "backward_hooks", "value": "None", "implies": {"max_exclusive": (1, 0, 0)},
     "why": "tensors pickle self._backward_hooks (None) up to commit 3bfa725 of 2018-10-16; from then on, "
            "and in every release from 1.0.0, an empty OrderedDict()"},
]
RELEASES = [(0, 3, 1), (0, 4, 0), (0, 4, 1), (1, 0, 0), (1, 0, 1), (1, 1, 0), (1, 2, 0), (1, 3, 0), (1, 4, 0),
            (1, 5, 0), (1, 6, 0)]

# Dataset sizes for the step arithmetic (images per epoch).
DATASET_SIZES = [
    ("DeepCrack train", 300, "DeepCrack.zip train_img"),
    ("DeepCrack train + test", 537, "DeepCrack.zip train_img + test_img"),
    ("CRACK500 photos, train", 250, "Yang et al. 2019 (FPHBN), the CRACK500 paper"),
    ("CRACK500 photos, train + val", 300, "Yang et al. 2019"),
    ("CRACK500 photos, all", 500, "Yang et al. 2019; CrackDataset ReadMe"),
    ("CRACK500 crops, CrackDataset train", 1517, "CrackDataset crack500/train"),
    ("CRACK500 crops, train", 1896, "Yang et al. 2019; = CrackDataset train + val (1517 + 379)"),
    ("CRACK500 crops, train + val", 2244, "Yang et al. 2019 (1896 + 348)"),
    ("CRACK500 crops, all", 3368, "Yang et al. 2019 (1896 + 348 + 1124)"),
    ("CrackForest (CFD)", 118, "CrackForest-dataset groundTruth"),
]
BATCH_SIZES = (1, 2, 3, 4, 8, 16)

# DeepSegmentor's train.py (pinned): total_iters += batch_size per batch; latest_net_G.pth is written when
# total_iters % save_latest_freq == 0 and at the end of every epoch with epoch % save_epoch_freq == 0
# (which also writes <epoch>_net_G.pth).
SAVE_LATEST_FREQ = 5000
SAVE_EPOCH_FREQ = 50

# --- training-record search patterns --------------------------------------------------------------------

RECORD_PATHS = {
    "notebook": r"\.ipynb$",
    "tensorboard events": r"tfevents",
    "log file": r"(\.log$|loss_log|train_log)",
    "options file": r"(^|/)(opt|train_opt)\.txt$",
    "training script": r"(^|/)train[^/]*\.(py|sh)$",
    "checkpoint": r"\.(pth|pt|ckpt|pkl|h5|onnx|caffemodel)$",
    "experiment folder": r"(^|/)(checkpoints|runs|wandb|mlruns|lightning_logs)/",
}
RECORD_TERMS = {
    "crack500": r"crack\s*[-_]?\s*500",
    "N epochs": r"\b\d+\s*epochs?\b",
    "90 epochs": r"\b90\s*epochs?\b",
    "num_batches_tracked": r"num_batches_tracked",
    "DeepSegmentor options": r"\b(niter_decay|lr_policy|lr_decay_iters|save_latest_freq|save_epoch_freq)\b",
    "learning rate": r"learning[ _-]?rate|\blr\s*[=:]\s*[0-9.]+(e-?\d+)?\b",
    "loss value": r"\bloss\b\s*[=:]\s*[0-9.]+",
    "fine-tuning": r"fine[ _-]?tun",
    "training command": r"train_deepcrack|python3? train\.py",
    "DeepSegmentor": r"deepsegmentor|yhlleo",
    "konskyrt": r"konskyrt",
    "netG checkpoint name": r"\b(pretrained|latest|\d+)_net_G\b",
}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
MAX_TEXT_BLOB = 5_000_000

# --- the experiments ------------------------------------------------------------------------------------

GAP_CONFIGS = [
    # name, norm override, network size, BatchNorm mode, description
    ("scanner_instancenorm_512", None, (512, 512), "eval", "InstanceNorm, 512 x 512: how the scanner runs it"),
    ("instancenorm_256", None, (256, 256), "eval", "InstanceNorm, 256 x 256: the training size"),
    ("batchnorm_running_256", "batch", (256, 256), "eval",
     "BatchNorm loaded, eval mode (the stored running statistics), 256 x 256"),
    ("batchnorm_per_image_256", "batch", (256, 256), "train",
     "BatchNorm loaded, per-image statistics (train mode, momentum 0, nothing updated), 256 x 256: "
     "how DeepSegmentor's test.py runs it"),
]
BN_MOMENTUM = 0.1
EMA_WINDOW = 100            # images; the weight of older ones is 0.9**100 = 2.7e-5
FLIP_P = (0.5, 0.25, 0.25)  # DeepSegmentor: no flip, left-right, up-down
N_AFFINE = 2                # random affine variants per image (use_augment, the 2019 default)


# =========================================================================================================
# 1. The file
# =========================================================================================================

LEGACY_MAGIC = 0x1950a86a20f9469cfc6c
STORAGE_DTYPES = {"FloatStorage": "f4", "DoubleStorage": "f8", "HalfStorage": "f2", "LongStorage": "i8",
                  "IntStorage": "i4", "ShortStorage": "i2", "CharStorage": "i1", "ByteStorage": "u1",
                  "BoolStorage": "b1"}
StorageRef = collections.namedtuple("StorageRef", "type_name key location size view")
TensorRef = collections.namedtuple("TensorRef", "rebuild storage offset size stride requires_grad hooks")


class _Named:
    """A class the pickle names (a torch storage type): recorded, never imported."""

    def __init__(self, module, name):
        self.module, self.name = module, name

    def __repr__(self):
        return f"{self.module}.{self.name}"


def _tensor_ref(rebuild, storage, offset, size, stride, *rest):
    hooks = rest[1] if len(rest) > 1 else "absent"
    return TensorRef(rebuild, storage, int(offset), tuple(size), tuple(stride), bool(rest[0]) if rest else False,
                     hooks)


class RestrictedUnpickler(pickle.Unpickler):
    """Unpickles a legacy torch checkpoint without importing or running anything: OrderedDict is the only
    real class, tensor rebuilds become TensorRef records and storages StorageRef records. Any other
    global stops the read (like torch.load(weights_only=True))."""

    def __init__(self, f):
        super().__init__(f)
        self.globals_seen = []
        self.storages = {}

    def find_class(self, module, name):
        self.globals_seen.append(f"{module}.{name}")
        if (module, name) == ("collections", "OrderedDict"):
            return collections.OrderedDict
        if module == "torch._utils" and name in ("_rebuild_tensor_v2", "_rebuild_tensor"):
            return functools.partial(_tensor_ref, name)
        if module == "torch" and name.endswith("Storage"):
            return _Named(module, name)
        raise pickle.UnpicklingError(f"global {module}.{name} is not allowed")

    def persistent_load(self, pid):
        pid = tuple(pid)
        if len(pid) < 6 or pid[0] != "storage":
            raise pickle.UnpicklingError(f"unexpected persistent id {pid[:2]}")
        _, storage_type, key, location, size, view = pid[:6]
        ref = StorageRef(getattr(storage_type, "name", str(storage_type)), str(key), str(location), int(size), view)
        self.storages.setdefault(ref.key, ref)
        return ref


def git_blob_sha1(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def read_legacy_checkpoint(path):
    """Reads a checkpoint in torch's legacy layout: pickle(magic), pickle(protocol), pickle(sys_info), the
    main pickle, pickle(sorted storage keys), then per storage an int64 element count and the raw data.
    Returns the container facts and the tensors as numpy arrays, in file order."""
    if zipfile.is_zipfile(path):
        raise ValueError(f"{path} is a zip archive (the torch >= 1.6 layout), not the legacy layout")
    with open(path, "rb") as f:
        data = f.read()
    bio = io.BytesIO(data)
    sections = {}

    def load(name):
        start = bio.tell()
        unpickler = RestrictedUnpickler(bio)
        obj = unpickler.load()
        sections[name] = (start, bio.tell())
        return obj, unpickler

    magic, _ = load("magic")
    if magic != LEGACY_MAGIC:
        raise ValueError("not a torch legacy checkpoint: wrong magic number")
    protocol, _ = load("protocol_version")
    sys_info, _ = load("sys_info")
    state, main = load("main")
    keys, _ = load("storage_keys")
    order = "<" if sys_info.get("little_endian", True) else ">"
    pos = sections["storage_keys"][1]
    storages = {}
    for key in keys:
        (count,) = struct.unpack_from(order + "q", data, pos)
        pos += 8
        dtype = np.dtype(order + STORAGE_DTYPES[main.storages[key].type_name])
        storages[key] = np.frombuffer(data, dtype, count, pos)
        pos += count * dtype.itemsize
    start, end = sections["main"]
    ops = [(op.name, arg) for op, arg, _ in pickletools.genops(data[start:end])]
    opcodes = collections.Counter(name for name, _ in ops)
    tensors, other = collections.OrderedDict(), collections.OrderedDict()
    for name, value in state.items():
        if not isinstance(value, TensorRef):
            other[name] = type(value).__name__
            continue
        st = storages[value.storage.key]
        if value.size:
            arr = np.lib.stride_tricks.as_strided(st[value.offset:], value.size,
                                                  tuple(s * st.itemsize for s in value.stride))
        else:
            arr = st[value.offset:value.offset + 1].reshape(())
        tensors[name] = {"array": np.array(arr), "storage_type": value.storage.type_name,
                         "storage_key": value.storage.key, "storage_size": value.storage.size,
                         "location": value.storage.location, "offset": value.offset, "stride": value.stride,
                         "requires_grad": value.requires_grad, "rebuild": value.rebuild,
                         "backward_hooks": "None" if value.hooks is None else type(value.hooks).__name__,
                         "view": value.storage.view}
    metadata = getattr(state, "_metadata", None)
    key_numbers = [int(k) for k in keys if k.isdigit()]
    container = {
        "layout": "legacy torch.save (not a zip archive)",
        "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "git_blob": git_blob_sha1(data),
        "magic_number": hex(magic), "protocol_version": protocol, "sys_info": sys_info,
        "sections": {k: list(v) for k, v in sections.items()},
        "storages_start": sections["storage_keys"][1], "storages": len(keys), "trailing_bytes": len(data) - pos,
        "main_pickle_protocol": next((arg for name, arg in ops if name == "PROTO"), None),
        "opcodes": dict(sorted(opcodes.items())),
        "string_opcodes": {k: v for k, v in opcodes.items() if "UNICODE" in k or "STRING" in k},
        "globals": sorted(set(main.globals_seen)),
        "global_uses": dict(sorted(collections.Counter(main.globals_seen).items())),
        "storage_keys": {"count": len(keys), "sorted_as_strings": list(keys) == sorted(keys),
                         "all_decimal": len(key_numbers) == len(keys),
                         "min": min(key_numbers) if key_numbers else None,
                         "max": max(key_numbers) if key_numbers else None,
                         "all_below_2_32": bool(key_numbers) and max(key_numbers) < 2 ** 32},
        "zip_records": "none: archive member names, .data/version, byteorder and serialization_id exist only "
                       "in the zip layout",
    }
    return {"container": container, "tensors": tensors, "other_entries": dict(other),
            "metadata": {k: dict(v) for k, v in metadata.items()} if metadata is not None else None}


def torch_version_window(facts):
    """The torch releases whose torch.save can write a file with these facts (VERSION_RULES)."""
    low, high, reasons = (0, 0, 0), None, []
    for rule in VERSION_RULES:
        if facts.get(rule["fact"]) != rule["value"]:
            continue
        reasons.append(rule["why"])
        if rule["implies"].get("min") and rule["implies"]["min"] > low:
            low = rule["implies"]["min"]
        top = rule["implies"].get("max_exclusive")
        if top and (high is None or top < high):
            high = top
    releases = [r for r in RELEASES if r >= low and (high is None or r < high)]
    fmt = lambda v: ".".join(map(str, v))  # noqa: E731
    strings = facts.get("string_opcodes") or {}
    if strings and set(strings) <= {"BINUNICODE", "SHORT_BINUNICODE", "BINUNICODE8"}:
        python = "3: every string is pickled as unicode (Python 2 pickles its str keys as SHORT_BINSTRING)"
    elif strings:
        python = "2 or mixed: byte strings present"
    else:
        python = None
    return {"min": fmt(low), "max_exclusive": fmt(high) if high else None,
            "releases": [fmt(r) for r in releases], "reasons": reasons, "python": python}


def file_facts(read):
    """The facts torch_version_window needs, from read_legacy_checkpoint's result."""
    tensors = read["tensors"]
    bn_prefixes = sorted({k.rsplit(".", 1)[0] for k in tensors if k.endswith(".running_mean")})
    meta = read["metadata"] or {}
    return {
        "container": "legacy",
        "rebuild_function": sorted({t["rebuild"] for t in tensors.values()})[0] if tensors else None,
        "num_batches_tracked": any(k.endswith("num_batches_tracked") for k in tensors),
        "backward_hooks": ",".join(sorted({t["backward_hooks"] for t in tensors.values()})),
        "batchnorm_versions": sorted({meta.get(p, {}).get("version") for p in bn_prefixes} - {None}),
        "other_versions": sorted({v.get("version") for k, v in meta.items() if k not in bn_prefixes} - {None}),
        "batchnorm_layers": len(bn_prefixes),
        "string_opcodes": read["container"]["string_opcodes"],
    }


def tensor_kind(name):
    module, leaf = name.rsplit(".", 1)
    if leaf in ("running_mean", "running_var", "num_batches_tracked"):
        return "batchnorm " + leaf
    if module.startswith(("side_conv", "fuse_conv")):
        return module.rstrip("0123456789") + " " + leaf
    return ("conv " if leaf in ("weight", "bias") and _is_conv(name) else "batchnorm ") + leaf


def _is_conv(name):
    # inside conv1..conv5: Sequential(conv, norm, relu, conv, norm, relu, ...): index % 3 == 0 is the conv
    parts = name.split(".")
    return len(parts) >= 3 and parts[-2].isdigit() and int(parts[-2]) % 3 == 0


def compare_state_dicts(file_shapes, model_shapes):
    """Which tensors of the file a network takes (same name and shape), which it does not have, and which of
    its own tensors the file lacks."""
    used = [k for k in file_shapes if k in model_shapes and tuple(file_shapes[k]) == tuple(model_shapes[k])]
    mismatch = [k for k in file_shapes if k in model_shapes and tuple(file_shapes[k]) != tuple(model_shapes[k])]
    unused = [k for k in file_shapes if k not in model_shapes]
    missing = [k for k in model_shapes if k not in file_shapes]
    return {"file_tensors": len(file_shapes), "used": len(used), "shape_mismatch": mismatch,
            "unused": len(unused), "unused_kinds": sorted({k.rsplit(".", 1)[-1] for k in unused}),
            "missing_from_file": missing, "used_names": used}


def describe(a):
    a = np.asarray(a, np.float64)
    return {"mean": float(a.mean()), "sd": float(a.std()), "min": float(a.min()), "max": float(a.max())}


def batchnorm_affine_summary(tensors):
    """Per BatchNorm layer: the scale (gamma) and shift (beta) the training learned, and the stored running
    statistics. DeepSegmentor's init_weights draws gamma from N(1, 0.02) and sets beta to 0."""
    rows = []
    for name in tensors:
        if not name.endswith(".running_mean"):
            continue
        p = name[: -len(".running_mean")]
        g, b = tensors[p + ".weight"]["array"], tensors[p + ".bias"]["array"]
        rm, rv = tensors[p + ".running_mean"]["array"], tensors[p + ".running_var"]["array"]
        rows.append({"layer": p, "channels": int(g.size), "gamma": describe(g), "beta": describe(b),
                     "beta_abs_max": float(np.abs(b).max()), "running_mean": describe(rm),
                     "running_var": describe(rv),
                     "num_batches_tracked": int(tensors[p + ".num_batches_tracked"]["array"])})
    gam = np.concatenate([tensors[r["layer"] + ".weight"]["array"].astype(np.float64) for r in rows])
    return {"layers": rows, "channels": int(gam.size), "gamma_all": describe(gam),
            "gamma_layer_means": describe([r["gamma"]["mean"] for r in rows]),
            "gamma_layer_sds": describe([r["gamma"]["sd"] for r in rows]),
            "beta_abs_max": max(r["beta_abs_max"] for r in rows)}


# --- learning-rate sums and weight decay (a weak clock) --------------------------------------------------

def sgd_decay_factor(sum_lr, weight_decay, momentum=0.9):
    """Pure weight decay under SGD with momentum shrinks a weight by exp(-wd * sum(lr) / (1 - momentum))."""
    return math.exp(-weight_decay * sum_lr / (1.0 - momentum))


def implied_sum_lr(factor, weight_decay, momentum=0.9):
    return -math.log(factor) * (1.0 - momentum) / weight_decay


def sum_lr_step(lr, batches_per_epoch, epochs, step_size, gamma=0.1):
    """StepLR stepped once per epoch (DeepSegmentor --lr_policy step --lr_decay_iters step_size)."""
    return sum(lr * gamma ** (e // step_size) * batches_per_epoch for e in range(epochs))


def sum_lr_linear(lr, batches_per_epoch, epochs, niter, niter_decay, epoch_count=1):
    """DeepSegmentor's default --lr_policy linear: lr for niter epochs, then linearly towards 0."""
    return sum(lr * (1.0 - max(0, e + epoch_count - niter) / float(niter_decay + 1)) * batches_per_epoch
               for e in range(epochs))


def weight_decay_scenarios(observed_factor):
    """Summed learning rates of a few schedules over 150000 batches of DeepCrack's 300 training photos at
    batch size 1 (500 epochs), and the BatchNorm scale each would leave from N(1, 0.02) if weight decay
    alone moved it."""
    out = []
    for name, wd, sum_lr in [
        ("DeepSegmentor script: lr 1e-4, x0.1 every 40 epochs, wd 2e-4 (code from 2019-09-10 on, 50cdc14)", 2e-4,
         sum_lr_step(1e-4, 300, 500, 40)),
        ("the same script with the code before 2019-09-10: scheduler.step(self.metric) with metric 0, so the "
         "learning rate never decays from 1e-4; wd 2e-4", 2e-4, 1e-4 * STEP_COUNT),
        ("the same, never decaying, with wd 2e-5 (deepcrack_model.py of 2019-09-05 to 2019-09-07, b662520..25b0d73)",
         2e-5, 1e-4 * STEP_COUNT),
        ("DeepSegmentor's default 'linear' policy, niter 400 + niter_decay 300, stopped at epoch 500, wd 2e-4",
         2e-4, sum_lr_linear(1e-4, 300, 500, 400, 300)),
    ]:
        out.append({"schedule": name, "weight_decay": wd, "sum_lr": sum_lr,
                    "predicted_scale": sgd_decay_factor(sum_lr, wd)})
    return {"observed_scale": observed_factor,
            "implied_sum_lr_wd_2e-4": implied_sum_lr(observed_factor, 2e-4),
            "implied_sum_lr_wd_2e-5": implied_sum_lr(observed_factor, 2e-5),
            "scenarios": out,
            "caveat": "model-based: gradients also move the scales (the small per-layer spread and BatchNorm "
                      "shifts suggest they moved them little); weak evidence only"}


# =========================================================================================================
# 2. Training records in git history
# =========================================================================================================

def _git(gitdir, *args, text=True):
    return subprocess.run(["git", "--git-dir", gitdir, *args], capture_output=True, text=text, check=True).stdout


def git_dir_of(path):
    if os.path.isdir(os.path.join(path, ".git")):
        return os.path.join(path, ".git")
    return path


def classify_path(path):
    return [kind for kind, pat in RECORD_PATHS.items() if re.search(pat, path, re.I)]


def scan_text(text, terms=RECORD_TERMS):
    """{term: [(line number, line)]} of the lines that match each term."""
    hits = {}
    for i, line in enumerate(text.splitlines(), 1):
        for term, pat in terms.items():
            if re.search(pat, line, re.I):
                hits.setdefault(term, []).append((i, EMAIL.sub("<email>", line.strip())[:160]))
    return hits


def search_history(path, label, target_blob=None):
    """Every commit of every ref: which record-like paths ever existed, which text blobs ever contained
    a training term (with the first and last commit whose tree holds such a blob, overall and per path),
    and where the blob `target_blob` (the weights file) appears."""
    gitdir = git_dir_of(path)
    commits = [line.split(" ", 2) for line in
               _git(gitdir, "log", "--all", "--date-order", "--reverse", "--format=%H %cI %s").splitlines()]
    present = set(_git(gitdir, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)").split())
    head = _git(gitdir, "rev-parse", "HEAD").strip()
    blob_paths, blob_commits, path_commits = collections.defaultdict(set), collections.defaultdict(list), {}
    occurrences = collections.defaultdict(list)  # (blob, path) -> commits whose tree has that blob at that path
    head_blobs, head_paths = set(), set()
    for order, (sha, date, _) in enumerate(commits):  # parents before children; order breaks date ties
        for line in _git(gitdir, "ls-tree", "-r", "--full-tree", sha).splitlines():
            meta, p = line.split("\t", 1)
            _, kind, blob = meta.split()
            if kind != "blob":
                continue
            blob_paths[blob].add(p)
            blob_commits[blob].append((sha, date, order))
            occurrences[(blob, p)].append((sha, date, order))
            path_commits.setdefault(p, []).append((sha, date, order))
            if sha == head:
                head_blobs.add(blob)
                head_paths.add(p)
    records = []
    when = lambda c: c[2]  # noqa: E731  (git log --date-order: commit time, parents first; ISO strings with
    #                                         different UTC offsets do not sort by time)
    for p, seen in sorted(path_commits.items(), key=lambda kv: min(map(when, kv[1]))):
        first, last = min(seen, key=when), max(seen, key=when)
        for kind in classify_path(p):
            records.append({"repo": label, "kind": kind, "path": p, "first_commit": first[0][:7],
                            "first_date": first[1][:10], "last_commit": last[0][:7], "in_head": p in head_paths})
    terms = {}
    text_blobs = missing = binary = 0
    proc = subprocess.Popen(["git", "--git-dir", gitdir, "cat-file", "--batch"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE)
    try:
        for blob in sorted(blob_paths):
            if blob not in present:
                missing += 1
                continue
            proc.stdin.write((blob + "\n").encode())
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            size = int(header[2])
            data = proc.stdout.read(size)
            proc.stdout.read(1)
            if size > MAX_TEXT_BLOB or b"\0" in data[:8000]:
                binary += 1
                continue
            text_blobs += 1
            for term, lines in scan_text(data.decode("utf-8", "replace")).items():
                t = terms.setdefault(term, {"blobs": 0, "paths": set(), "commits": [], "in_head": False, "example": None,
                                            "by_path": collections.defaultdict(list)})
                t["blobs"] += 1
                t["paths"].update(blob_paths[blob])
                for p in blob_paths[blob]:
                    t["by_path"][p].extend(occurrences[(blob, p)])
                t["commits"].extend(blob_commits[blob])
                t["in_head"] = t["in_head"] or blob in head_blobs
                first = min(blob_commits[blob], key=when)
                if t["example"] is None or when(first) < t["example"][0]:
                    t["example"] = (when(first), sorted(blob_paths[blob])[0], lines[0][1])
    finally:
        proc.stdin.close()
        proc.wait()
    term_rows = []
    for term, t in sorted(terms.items()):
        first, last = min(t["commits"], key=when), max(t["commits"], key=when)
        term_rows.append({"repo": label, "term": term, "blobs": t["blobs"], "paths": len(t["paths"]),
                          "first_commit": first[0][:7], "first_date": first[1][:10], "last_commit": last[0][:7],
                          "last_date": last[1][:10], "in_head": t["in_head"],
                          "example_path": t["example"][1], "example_line": t["example"][2],
                          "all_paths": sorted(t["paths"])[:12],
                          "by_path": [{"path": p, "first_commit": min(c, key=when)[0][:7],
                                       "first_date": min(c, key=when)[1][:10], "last_commit": max(c, key=when)[0][:7],
                                       "last_date": max(c, key=when)[1][:10],
                                       "in_head": any(x[0] == head for x in c)}
                                      for p, c in sorted(t["by_path"].items(), key=lambda kv: min(map(when, kv[1])))]})
    return {"repo": label, "commits": len(commits), "first_date": commits[0][1][:10] if commits else None,
            "last_date": commits[-1][1][:10] if commits else None, "head": head,
            "blobs": len(blob_paths), "text_blobs": text_blobs, "binary_or_large_blobs": binary,
            "blobs_not_present_locally": missing, "record_paths": records, "terms": term_rows,
            "weights_blob": [{"path": p, "first_commit": min(c, key=when)[0][:7], "first_date": min(c, key=when)[1][:10],
                              "last_commit": max(c, key=when)[0][:7], "in_head": any(x[0] == head for x in c)}
                             for (b, p), c in sorted(occurrences.items(), key=lambda kv: min(map(when, kv[1])))
                             if b == target_blob]}


def git_show(gitdir, commit, path):
    try:
        return _git(gitdir, "show", f"{commit}:{path}")
    except subprocess.CalledProcessError:
        return None


def parse_shell_settings(text):
    """VARIABLE=value lines and --flag value arguments (variables substituted) of a training shell script."""
    env = dict(re.findall(r"^([A-Z_]+)=(\S*)", text, re.M))
    flags = {}
    for flag, value in re.findall(r"--(\w+)[ \t]+([^\s\\]+)", text):
        flags[flag] = re.sub(r"\$\{?(\w+)\}?", lambda m: env.get(m.group(1), m.group(0)), value)
    return flags


def parse_argparse_defaults(text):
    out = {}
    for flag, body in re.findall(r"^\s*parser\.add_argument\('--(\w+)'(.*?)\)\s*$", text or "", re.M):
        m = re.search(r"default=([^,]+)", body)
        out[flag] = m.group(1).strip().strip("'\"") if m else ("False" if "store_true" in body else None)
    return out


def lr_update_behaviour(base_model_source):
    """How BaseModel.update_learning_rate steps the schedulers. Up to DeepSegmentor 50cdc14 (2019-09-10) it calls
    scheduler.step(self.metric) for every policy, with self.metric = 0: StepLR and LambdaLR then set
    last_epoch = 0 every epoch, so the learning rate never leaves its initial value."""
    body = (base_model_source or "")
    body = body[body.find("def update_learning_rate"):][:700]
    if "def update_learning_rate" not in body:
        return None
    if "plateau" in body:
        return "decays as scheduled"
    if "scheduler.step(self.metric)" in body:
        return "never decays (scheduler.step(self.metric), metric 0)"
    return "decays as scheduled" if "scheduler.step()" in body else None


def deepsegmentor_settings(path, commit):
    """The DeepCrack training settings in effect at `commit`: the script's flags over the option defaults,
    the optimizer and loss from models/deepcrack_model.py, how the learning rate is updated
    (models/base_model.py), the PyTorch pin of environment.yml."""
    gitdir = git_dir_of(path)
    defaults = {}
    for f in ("options/base_options.py", "options/train_options.py"):
        defaults.update(parse_argparse_defaults(git_show(gitdir, commit, f)))
    script = git_show(gitdir, commit, "scripts/train_deepcrack.sh") or ""
    flags = parse_shell_settings(script)
    eff = {k: flags.get(k, defaults.get(k)) for k in
           ("batch_size", "load_width", "load_height", "num_classes", "norm", "niter", "niter_decay", "lr",
            "lr_policy", "lr_decay_iters", "no_flip", "use_augment", "save_latest_freq", "save_epoch_freq",
            "init_type", "init_gain", "loss_mode")}
    model = git_show(gitdir, commit, "models/deepcrack_model.py") or ""
    opt = re.search(r"optim\.SGD\(.*?lr=([^,]+),\s*momentum=([\d.]+),\s*weight_decay=([\de.-]+)", model)
    env = git_show(gitdir, commit, "environment.yml") or ""
    date = _git(gitdir, "show", "-s", "--format=%cI", commit).strip()
    return {"commit": commit, "date": date, "settings": eff,
            "optimizer": {"type": "SGD", "lr": opt.group(1), "momentum": opt.group(2),
                          "weight_decay": opt.group(3)} if opt else None,
            "learning_rate_update": lr_update_behaviour(git_show(gitdir, commit, "models/base_model.py")),
            "bce_pos_weight": "1/3e-2" if "1.0/3e-2" in model else None,
            "pytorch_pin": (re.search(r"pytorch=([\d.]+)", env) or [None, None])[1],
            "python_pin": (re.search(r"python=([\d.]+)", env) or [None, None])[1]}


def predicted_scale(settings, images=300, total=STEP_COUNT):
    """The BatchNorm scale (from 1) that weight decay alone would leave after `total` batches of a
    `images`-image set with these DeepSegmentor settings, and the summed learning rate."""
    st, opt = settings["settings"], settings["optimizer"]
    try:
        lr, wd, mom, b = float(st["lr"]), float(opt["weight_decay"]), float(opt["momentum"]), int(st["batch_size"])
    except (TypeError, ValueError, KeyError):
        return None, None
    bpe = batches_per_epoch(images, b)
    epochs, rest = divmod(total, bpe)  # whole epochs, then `rest` batches of the next one
    update = settings["learning_rate_update"]
    if update is None:
        return None, None
    if update != "decays as scheduled":
        sum_lr = lr * total
    elif st["lr_policy"] == "step":
        step = int(st["lr_decay_iters"])
        sum_lr = sum_lr_step(lr, bpe, epochs, step) + lr * 0.1 ** (epochs // step) * rest
    elif st["lr_policy"] == "linear":
        niter, decay = int(st["niter"]), int(st["niter_decay"])
        sum_lr = sum_lr_linear(lr, bpe, epochs, niter, decay) + \
            lr * (1.0 - max(0, epochs + 1 - niter) / float(decay + 1)) * rest
    else:
        return None, None
    return sgd_decay_factor(sum_lr, wd, mom), sum_lr


def deepsegmentor_pretrained_links(path):
    """Every change of the pretrained DeepCrack model's Google Drive link (and its note) in DeepSegmentor's README."""
    gitdir = git_dir_of(path)
    rows, prev = [], None
    for line in _git(gitdir, "log", "--reverse", "--format=%H %cI", "--", "README.md").splitlines():
        sha, date = line.split()
        row = next((x for x in (git_show(gitdir, sha, "README.md") or "").splitlines()
                    if x.startswith("|DeepCrack|")), None)
        if row is None:
            continue
        drive = re.search(r"drive\.google\.com/open\?id=([\w-]+)", row)
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        key = (drive.group(1) if drive else None, cells[3] if len(cells) > 3 else "")
        if key != prev:
            rows.append({"commit": sha[:7], "date": date, "google_drive_id": key[0], "note": key[1]})
            prev = key
    return rows


def deepsegmentor_code_history(path):
    """The DeepCrack training setup at every commit that changed the training script, the model (optimizer,
    loss), the learning-rate update, the option defaults or the data loader, with the BatchNorm scale weight
    decay would leave after 150000 batches of DeepCrack's 300 training photos."""
    gitdir = git_dir_of(path)
    files = ("scripts/train_deepcrack.sh", "models/deepcrack_model.py", "models/base_model.py",
             "options/base_options.py", "options/train_options.py", "data/deepcrack_dataset.py")
    rows = []
    for line in _git(gitdir, "log", "--reverse", "--format=%H %cI", "--", *files).splitlines():
        sha, date = line.split()
        if git_show(gitdir, sha, "scripts/train_deepcrack.sh") is None:
            continue
        d = deepsegmentor_settings(path, sha)
        st = d["settings"]
        scale, sum_lr = predicted_scale(d)
        loader_warp = "affine_transform(img" in (git_show(gitdir, sha, "data/deepcrack_dataset.py") or "")
        augment_on = str(st["use_augment"]).strip() not in ("0", "False", "None", "")
        rows.append({"commit": sha[:7], "date": date[:10], "batch_size": st["batch_size"],
                     "load": f"{st['load_width']}x{st['load_height']}" if st["load_width"] not in (None, "0") else "native",
                     "num_classes": st["num_classes"], "norm": st["norm"], "niter": st["niter"],
                     "niter_decay": st["niter_decay"], "lr": st["lr"], "lr_policy": st["lr_policy"],
                     "lr_decay_iters": st["lr_decay_iters"],
                     "weight_decay": d["optimizer"]["weight_decay"] if d["optimizer"] else None,
                     "learning_rate_update": d["learning_rate_update"], "no_flip": st["no_flip"],
                     "use_augment": st["use_augment"], "random_warp_for_half_the_photos": loader_warp and augment_on,
                     "loss_mode": st["loss_mode"] or "bce",
                     "sum_lr_150000_batches": sum_lr, "predicted_bn_scale": scale})
    return rows


# =========================================================================================================
# 3. Step arithmetic
# =========================================================================================================

def batches_per_epoch(images, batch, drop_last=False):
    return images // batch if drop_last else -(-images // batch)


def latest_saves(images, batch, epochs, save_latest_freq=SAVE_LATEST_FREQ, save_epoch_freq=SAVE_EPOCH_FREQ,
                 epoch_count=1):
    """Batch counts (= num_batches_tracked) at which DeepSegmentor's train.py writes latest_net_G.pth during
    a run of `epochs` epochs, and the <epoch>_net_G.pth files."""
    bpe = batches_per_epoch(images, batch)
    step = save_latest_freq // math.gcd(batch, save_latest_freq)
    total = epochs * bpe
    epoch_files = {e: (e - epoch_count + 1) * bpe for e in range(epoch_count, epoch_count + epochs)
                   if e % save_epoch_freq == 0}
    saves = sorted(set(range(step, total + 1, step)) | set(epoch_files.values()))
    return {"batches_per_epoch": bpe, "total_batches": total, "latest_step": step, "saves": saves,
            "final_latest": saves[-1] if saves else None, "epoch_files": epoch_files}


def step_table(total=STEP_COUNT, sizes=DATASET_SIZES, batches=BATCH_SIZES, claimed_epochs=90):
    rows = []
    for name, images, source in sizes:
        for b in batches:
            bpe = batches_per_epoch(images, b)
            run = latest_saves(images, b, claimed_epochs)
            rows.append({"dataset": name, "images": images, "batch_size": b, "batches_per_epoch": bpe,
                         "epochs_for_150000": total / bpe, "whole_epochs": total % bpe == 0,
                         "batches_in_90_epochs": run["total_batches"],
                         "90_epoch_run_saves_latest_at_150000": total in run["saves"],
                         "final_latest_of_90_epoch_run": run["final_latest"], "source": source})
    return rows


def claimed_epochs_check(total=STEP_COUNT, epochs=90, batches=BATCH_SIZES, sizes=DATASET_SIZES):
    """Can a run of `epochs` epochs leave num_batches_tracked == total?"""
    out = {"total": total, "epochs": epochs, "whole_epochs_possible": total % epochs == 0,
           "batches_per_epoch_needed_if_whole": total / epochs, "by_batch_size": []}
    for b in batches:
        step = SAVE_LATEST_FREQ // math.gcd(b, SAVE_LATEST_FREQ)
        lo = -(-total // epochs)                 # the run must reach `total` batches
        hi = (total + step - 1) // epochs        # ... and end before the next 'latest' save
        named = [n for n, images, _ in sizes if lo <= batches_per_epoch(images, b) <= hi]
        out["by_batch_size"].append({
            "batch_size": b, "latest_step_batches": step, "total_is_a_latest_save": total % step == 0,
            "interrupted_run_min_batches_per_epoch": lo, "interrupted_run_min_images": (lo - 1) * b + 1,
            "completed_run_batches_per_epoch": [lo, hi] if lo <= hi else None,
            "completed_run_images": [(lo - 1) * b + 1, hi * b] if lo <= hi else None,
            "named_datasets_in_completed_range": named})
    return out


# =========================================================================================================
# 4. Statistics helpers (numpy only)
# =========================================================================================================

def rankdata(x):
    x = np.asarray(x, np.float64)
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(len(x), np.float64)
    xs = x[order]
    i = 0
    while i < len(xs):
        j = i
        while j + 1 < len(xs) and xs[j + 1] == xs[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return ranks


def mann_whitney_u(x, y):
    """Two-sided Mann-Whitney U test, normal approximation with tie correction (no continuity correction).
    AUC = U / (n1 n2) = P(a random x > a random y) + P(tie) / 2."""
    x, y = np.asarray(x, np.float64), np.asarray(y, np.float64)
    x, y = x[np.isfinite(x)], y[np.isfinite(y)]
    n1, n2 = len(x), len(y)
    r = rankdata(np.concatenate([x, y]))
    u = r[:n1].sum() - n1 * (n1 + 1) / 2.0
    n = n1 + n2
    _, counts = np.unique(np.concatenate([x, y]), return_counts=True)
    var = n1 * n2 / 12.0 * ((n + 1) - (counts ** 3 - counts).sum() / (n * (n - 1)))
    z = (u - n1 * n2 / 2.0) / math.sqrt(var) if var > 0 else 0.0
    p = math.erfc(abs(z) / math.sqrt(2.0))
    return {"n1": n1, "n2": n2, "u": float(u), "auc": float(u / (n1 * n2)), "z": float(z), "p": float(p)}


def pooled_f1(tp, fp, fn):
    tp, fp, fn = (np.sum(np.asarray(a, np.float64), axis=-1) for a in (tp, fp, fn))
    return 2 * tp / (2 * tp + fp + fn)


def bootstrap_f1_difference(a, b, reps=2000, seed=0, a2=None, b2=None):
    """95% bootstrap interval of pooled F1(a) - F1(b), images resampled within each set. a, b: (tp, fp, fn)
    arrays per image. With a2, b2 (the same images in a second configuration) the interval is of the
    difference of differences [F1(a) - F1(b)] - [F1(a2) - F1(b2)], with the same resampled images."""
    rng = np.random.default_rng(seed)
    a, b = np.asarray(a, np.float64), np.asarray(b, np.float64)
    ia = rng.integers(0, a.shape[1], (reps, a.shape[1]))
    ib = rng.integers(0, b.shape[1], (reps, b.shape[1]))
    d = pooled_f1(*a[:, ia]) - pooled_f1(*b[:, ib])
    point = pooled_f1(*a) - pooled_f1(*b)
    if a2 is not None:
        a2, b2 = np.asarray(a2, np.float64), np.asarray(b2, np.float64)
        d = d - (pooled_f1(*a2[:, ia]) - pooled_f1(*b2[:, ib]))
        point = point - (pooled_f1(*a2) - pooled_f1(*b2))
    lo, hi = np.percentile(d, [2.5, 97.5])
    return {"difference": float(point), "ci95": [float(lo), float(hi)], "reps": reps}


# --- BatchNorm fingerprint (numpy) ----------------------------------------------------------------------

def variant_weights(scheme, n_affine=N_AFFINE):
    """Probabilities of the variants [none, left-right, up-down, affine_1..n] under a preprocessing scheme:
    'flips' (DeepSegmentor from 2020: --no_flip 0, no affine), 'flips+affine' (2019 code: use_augment=1
    warps half the images), 'none' (no augmentation)."""
    flips = list(FLIP_P)
    if scheme == "flips":
        w = flips + [0.0] * n_affine
    elif scheme == "flips+affine":
        w = [0.5 * f for f in flips] + [0.5 / n_affine] * n_affine
    elif scheme == "none":
        w = [1.0, 0.0, 0.0] + [0.0] * n_affine
    else:
        raise ValueError(scheme)
    return np.asarray(w, np.float64)


def candidate_average(means, var, weights, batch=1, hw=None):
    """The running statistics a dataset would give on average: per-image means and (unbiased) variances
    averaged over images and variants. For batch > 1 the batch variance also holds the spread of the
    image means within a batch: E = within + (B - 1) / B * between (images drawn independently),
    converted between biased and unbiased with n = B * H * W."""
    w = np.asarray(weights, np.float64)
    w = w / w.sum()
    n = means.shape[0]
    m = np.einsum("v,ivc->c", w, means) / n
    v = np.einsum("v,ivc->c", w, var) / n
    if batch == 1:
        return m, v
    hw = np.asarray(hw, np.float64)
    between = np.einsum("v,ivc->c", w, (means - m) ** 2) / n
    biased = v * (hw - 1) / hw + (batch - 1) / batch * between
    return m, biased * batch * hw / (batch * hw - 1)


def ema_weights(momentum=BN_MOMENTUM, window=EMA_WINDOW):
    """Weights of the last `window` batches in BatchNorm's running average, oldest first (sum 1)."""
    w = momentum * (1.0 - momentum) ** np.arange(window)[::-1]
    return w / w.sum()


def simulate_running(means, var, weights, rng, sims, batch=1, hw=None, momentum=BN_MOMENTUM, window=EMA_WINDOW):
    """Running statistics after training on this image set: the last `window` batches of shuffled epochs
    (every image once per epoch, a random variant each time), averaged with BatchNorm's EMA weights."""
    n, nv, c = means.shape
    w = np.asarray(weights, np.float64)
    w = w / w.sum()
    ew = ema_weights(momentum, window)
    k = window * batch
    epochs = -(-k // n)
    out_m, out_v = np.empty((sims, c)), np.empty((sims, c))
    hw = None if hw is None else np.asarray(hw, np.float64)
    for s in range(sims):
        order = np.concatenate([rng.permutation(n) for _ in range(epochs)])[-k:]
        variant = rng.choice(nv, size=k, p=w)
        m, v = means[order, variant], var[order, variant]
        if batch > 1:
            m3 = m.reshape(window, batch, c)
            bm = m3.mean(1)
            vb = (v * ((hw - 1) / hw)).reshape(window, batch, c).mean(1) + ((m3 - bm[:, None, :]) ** 2).mean(1)
            m, v = bm, vb * batch * hw / (batch * hw - 1)
        out_m[s], out_v[s] = ew @ m, ew @ v
    return out_m, out_v


def channel_distances(m_ref, v_ref, m, v):
    """Per channel: |mean shift| in reference SDs, |log variance ratio|, symmetric Gaussian KL
    (KL(p||q) + KL(q||p))."""
    d2 = (m_ref - m) ** 2
    z = np.sqrt(d2 / v_ref)
    dlv = np.abs(np.log(v_ref) - np.log(v))
    j = 0.5 * (v_ref / v + v / v_ref - 2.0) + 0.5 * d2 * (1.0 / v_ref + 1.0 / v)
    return z, dlv, j


def layer_means(x, offsets):
    """Mean over the channels of every layer: [..., C] -> [..., L]."""
    x = np.asarray(x)
    return np.stack([x[..., a:b].mean(-1) for a, b in zip(offsets[:-1], offsets[1:])], -1)


def fingerprint_statistic(m_ref, v_ref, m, v, offsets):
    """The test statistic: symmetric KL, averaged over the channels of each layer, then over the layers."""
    return layer_means(channel_distances(m_ref, v_ref, m, v)[2], offsets).mean(-1)


def p_value(observed, null):
    null = np.asarray(null)
    return float((1 + np.count_nonzero(null >= observed)) / (1 + len(null)))


def fingerprint_tests(obs_layers, null_layers):
    """The two test statistics from per-layer distances (observed: [L]; simulated runs: [sims, L]).
    'sym_kl' is the mean over the layers; the first layers, whose distances are largest, dominate it.
    'equalised' divides each layer's distance by that layer's median over the simulated runs before
    averaging, so every layer weighs the same (an exact match scores about 1). Returns the statistics
    with the median, 95th percentile and p-value of their simulated distributions, and the per-layer
    medians."""
    obs = np.asarray(obs_layers, np.float64)
    null = np.asarray(null_layers, np.float64)
    med = np.median(null, 0)
    out = {}
    for name, o, n in (("sym_kl", obs.mean(), null.mean(-1)), ("equalised", (obs / med).mean(), (null / med).mean(-1))):
        prefix = "" if name == "sym_kl" else "equalised_"
        out[name] = float(o)
        out[prefix + "null_median"] = float(np.median(n))
        out[prefix + "null_p95"] = float(np.percentile(n, 95))
        out[prefix + "p_value"] = p_value(o, n)
    return out, med


# =========================================================================================================
# 5. The model runs (torch)
# =========================================================================================================

def split_samples(root, split):
    """DeepCrack layout: <split>_img/*.jpg with <split>_lab/<stem>.png."""
    images, labels = os.path.join(root, f"{split}_img"), os.path.join(root, f"{split}_lab")
    out = []
    for f in sorted(os.listdir(images)):
        stem, ext = os.path.splitext(f)
        if ext.lower() in ca.IMAGE_EXT:
            truth = os.path.join(labels, stem + ".png")
            if not os.path.exists(truth):
                raise FileNotFoundError(truth)
            out.append(ca.Sample(stem, os.path.join(images, f), truth, "mask"))
    return out


def crack500_samples(root, n, seed):
    """A seeded sample of CrackDataset's CRACK500 crops (train + val, 1896): rng.choice without replacement
    on the name-sorted list, then sorted by name."""
    every = ca.folder_samples(os.path.join(root, "train"), os.path.join(root, "label"), ".png") + \
        ca.folder_samples(os.path.join(root, "val"), os.path.join(root, "val_label"), ".png")
    every.sort(key=lambda s: s.name)
    if n and n < len(every):
        idx = np.sort(np.random.default_rng(seed).choice(len(every), n, replace=False))
        every = [every[i] for i in idx]
    return every


def build_model(norm, bn_mode):
    import torch
    model, info = ca.load_model(norm)
    if bn_mode == "train":
        model.netG.train()
        for m in model.netG.modules():
            if isinstance(m, torch.nn.modules.batchnorm._BatchNorm):
                m.momentum = 0.0  # running statistics stay as stored
    return model, info


def run_gap(sets, work, threshold, log):
    """Per-image rows and histograms for every (set, configuration), cached in work/gap."""
    os.makedirs(os.path.join(work, "gap"), exist_ok=True)
    results, infos = {}, {}
    for cfg, norm, size, bn_mode, _ in GAP_CONFIGS:
        model = None
        for set_name, samples in sets.items():
            stem = os.path.join(work, "gap", f"{set_name}__{cfg}")
            names = [s.name for s in samples]
            if os.path.exists(stem + ".json") and os.path.exists(stem + ".npy"):
                with open(stem + ".json") as f:
                    cached = json.load(f)
                if cached["images"] == names and cached["threshold"] == threshold:
                    results[(set_name, cfg)] = (cached["rows"], np.load(stem + ".npy"))
                    infos[cfg] = cached["model"]
                    log(f"gap {set_name} {cfg}: cached")
                    continue
            if model is None:
                model, info = build_model(norm, bn_mode)
                infos[cfg] = info
            log(f"gap {set_name} {cfg}: {len(samples)} images")
            rows, hists, _ = ca.evaluate(samples, model, size, threshold, log=log)
            with open(stem + ".json", "w") as f:
                json.dump({"images": names, "threshold": threshold, "model": infos[cfg], "rows": rows}, f)
            np.save(stem + ".npy", hists)
            results[(set_name, cfg)] = (rows, hists)
    return results, infos


def load_rgb(src):
    import cv2
    if isinstance(src, np.ndarray):
        return src
    img = cv2.imread(src, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"cannot read {src}")
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def affine_transform(img, angle, scale, shift, w, h):
    """DeepSegmentor data/utils.py (2019): rotate and scale about the centre, then translate; black borders."""
    import cv2
    mr = cv2.getRotationMatrix2D((w / 2, h / 2), angle, scale)
    img = cv2.warpAffine(img, mr, (w, h))
    mt = np.float32([[1, 0, shift[0]], [0, 1, shift[1]]])
    return cv2.warpAffine(img, mt, (w, h))


def training_variants(rgb, size, rng, n_affine, flips=True):
    """The photo as DeepSegmentor's loader can present it: resized (bicubic) to `size` (None: native), then
    [as is, left-right flip, up-down flip] (only [as is] with flips=False) and n_affine random affine warps
    (each after a random flip; angle U(-45, 45), scale U(0.8, 1.2), shift integers in [-32, 32] as
    get_params() draws them)."""
    import cv2
    base = cv2.resize(rgb, tuple(size), interpolation=cv2.INTER_CUBIC) if size else rgb
    out = [base, np.fliplr(base), np.flipud(base)] if flips else [base]
    h, w = base.shape[:2]
    for _ in range(n_affine):
        img = base
        if rng.random() > 0.5:
            img = np.fliplr(base) if rng.random() > 0.5 else np.flipud(base)
        angle, scale = rng.uniform(-45, 45), rng.uniform(0.8, 1.2)
        shift = (int(rng.integers(-32, 33)), int(rng.integers(-32, 33)))
        out.append(affine_transform(np.ascontiguousarray(img), angle, scale, shift, w, h))
    return out


def to_input(rgb):
    import torch
    x = rgb.astype(np.float32) / 255.0          # transforms.ToTensor
    x = (x - 0.5) / 0.5                          # transforms.Normalize((0.5,) * 3, (0.5,) * 3)
    return torch.from_numpy(np.ascontiguousarray(x.transpose(2, 0, 1)))[None]


def batchnorm_net(weights):
    """DeepCrackNet with BatchNorm (the layout of the file), every tensor loaded (strict)."""
    import torch
    from util.models.deepcrack_networks import DeepCrackNet
    state = torch.load(weights, map_location="cpu", weights_only=True)
    net = DeepCrackNet(3, 1, 64, norm="batch")
    net.load_state_dict(state, strict=True)
    bns = [(n, m) for n, m in net.named_modules() if isinstance(m, torch.nn.BatchNorm2d)]
    return net, bns, state


def collect_bn_stats(net, bns, images, size, n_affine, seed, log, label, flips=True):
    """Per image and variant, the mean and unbiased variance of every BatchNorm input channel (float64),
    with the network in train mode (per-image normalisation, as in training with batch size 1) and no
    weight updates. PyTorch's own cumulative average (momentum None) runs alongside as a check."""
    import torch
    nvar = (3 if flips else 1) + n_affine
    captured = {}

    def hook(i):
        def f(module, inputs):
            x = inputs[0].detach()
            flat = x.transpose(0, 1).reshape(x.shape[1], -1)
            v, m = torch.var_mean(flat, dim=1, unbiased=True)  # float32, as BatchNorm itself computes them
            captured[i] = (m.double().numpy(), v.double().numpy(), x.shape[2] * x.shape[3])
        return f

    handles = [m.register_forward_pre_hook(hook(i)) for i, (_, m) in enumerate(bns)]
    for _, m in bns:
        m.reset_running_stats()
        m.momentum = None  # cumulative average
    net.train()
    widths = [m.num_features for _, m in bns]
    offsets = np.concatenate([[0], np.cumsum(widths)]).astype(int)
    means = np.zeros((len(images), nvar, offsets[-1]))
    var = np.zeros_like(means)
    hw = np.zeros((len(images), len(bns)), np.int64)
    t0 = time.monotonic()
    try:
        with torch.no_grad():
            for i, (name, src) in enumerate(images):
                rgb = load_rgb(src)
                rng = np.random.default_rng([seed, i])
                for v, img in enumerate(training_variants(rgb, size, rng, n_affine, flips)):
                    captured.clear()
                    net(to_input(img))
                    for li in range(len(bns)):
                        mu, s2, n = captured[li]
                        means[i, v, offsets[li]:offsets[li + 1]] = mu
                        var[i, v, offsets[li]:offsets[li + 1]] = s2
                        hw[i, li] = n
                if (i + 1) % 50 == 0 or i + 1 == len(images):
                    log(f"  bn {label}: {i + 1}/{len(images)} images, {time.monotonic() - t0:.0f} s")
    finally:
        for h in handles:
            h.remove()
    torch_m = np.concatenate([m.running_mean.double().numpy() for _, m in bns])
    torch_v = np.concatenate([m.running_var.double().numpy() for _, m in bns])
    mine_m, mine_v = means.mean((0, 1)), var.mean((0, 1))
    check = {"forwards": int(bns[0][1].num_batches_tracked), "max_mean_diff_in_sd": float(
        np.max(np.abs(torch_m - mine_m) / np.sqrt(mine_v))), "max_var_rel_diff": float(np.max(np.abs(torch_v / mine_v - 1)))}
    return {"means": means, "var": var, "hw": hw, "offsets": offsets, "layers": [n for n, _ in bns],
            "names": [n for n, _ in images], "torch_check": check}


def cached_bn_stats(work, key, compute):
    path = os.path.join(work, "bn", key + ".npz")
    if os.path.exists(path):
        with np.load(path, allow_pickle=False) as z:
            return {"means": z["means"], "var": z["var"], "hw": z["hw"], "offsets": z["offsets"],
                    "layers": list(z["layers"]), "names": list(z["names"]),
                    "torch_check": json.loads(str(z["torch_check"]))}
    out = compute()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    np.savez(path, means=out["means"], var=out["var"], hw=out["hw"], offsets=out["offsets"],
             layers=np.array(out["layers"]), names=np.array(out["names"]),
             torch_check=np.str_(json.dumps(out["torch_check"])))
    return out


# =========================================================================================================
# 6. The stages
# =========================================================================================================

def stage_file(args, log):
    read = read_legacy_checkpoint(args.weights)
    facts = file_facts(read)
    tensors = read["tensors"]
    shapes = {k: t["array"].shape for k, t in tensors.items()}
    nbt = {k: int(t["array"]) for k, t in tensors.items() if k.endswith("num_batches_tracked")}
    out = {"container": read["container"], "facts": facts, "version_window": torch_version_window(facts),
           "tensors": {"count": len(tensors), "elements": int(sum(t["array"].size for t in tensors.values())),
                       "dtypes": dict(collections.Counter(str(t["array"].dtype) for t in tensors.values())),
                       "storage_types": dict(collections.Counter(t["storage_type"] for t in tensors.values())),
                       "kinds": dict(collections.Counter(tensor_kind(k) for k in tensors)),
                       "all_offset_0": all(t["offset"] == 0 for t in tensors.values()),
                       "storage_shared_by_tensors": len(tensors) - len({t["storage_key"] for t in tensors.values()}),
                       "locations": sorted({t["location"] for t in tensors.values()}),
                       "requires_grad": sorted({t["requires_grad"] for t in tensors.values()}),
                       "backward_hooks": sorted({t["backward_hooks"] for t in tensors.values()}),
                       "num_batches_tracked": sorted(set(nbt.values())), "num_batches_tracked_layers": len(nbt)},
           "other_entries": read["other_entries"],
           "training_state_in_file": {
               "optimizer_state": any("optim" in k or "momentum" in k for k in tensors) or bool(read["other_entries"]),
               "epoch_loss_lr_entries": [k for k in list(tensors) + list(read["other_entries"])
                                         if re.search(r"epoch|loss|lr\b|step|iter", k, re.I)]},
           "metadata": {"entries": len(read["metadata"] or {}),
                        "versions": dict(collections.Counter(
                            str(v.get("version")) for v in (read["metadata"] or {}).values())),
                        "batchnorm_versions": facts["batchnorm_versions"], "other_versions": facts["other_versions"]},
           "batchnorm_affine": batchnorm_affine_summary(tensors)}
    out["weight_decay_clock"] = weight_decay_scenarios(out["batchnorm_affine"]["gamma_all"]["mean"])
    if set(nbt.values()) != {STEP_COUNT}:
        log(f"WARNING: num_batches_tracked {sorted(set(nbt.values()))}, the arithmetic assumes {STEP_COUNT}")
    rows = []
    try:
        import torch
        state = torch.load(args.weights, map_location="cpu", weights_only=True)
        agree = list(state) == list(tensors) and all(
            state[k].numpy().dtype == tensors[k]["array"].dtype and np.array_equal(state[k].numpy(), tensors[k]["array"])
            for k in tensors)
        out["torch_load"] = {"weights_only": True, "type": type(state).__name__, "entries": len(state),
                             "non_tensor_entries": [k for k, v in state.items() if not torch.is_tensor(v)],
                             "same_as_own_reader": bool(agree), "torch_version": torch.__version__,
                             "metadata_entries": len(getattr(state, "_metadata", {}) or {})}
        scanner_model, inst_info = ca.load_model(None)
        scanner = scanner_model.netG.state_dict()
        bn_model, bn_info = ca.load_model("batch")
        bn_net = bn_model.netG.state_dict()
        out["same_file_as_scanner"] = ca.sha256_of(ca.WEIGHTS) == read["container"]["sha256"]
        out["networks"] = {
            "scanner_instancenorm": {k: v for k, v in compare_state_dicts(
                shapes, {k: tuple(v.shape) for k, v in scanner.items()}).items() if k != "used_names"},
            "deepsegmentor_batchnorm": {k: v for k, v in compare_state_dicts(
                shapes, {k: tuple(v.shape) for k, v in bn_net.items()}).items() if k != "used_names"},
            "scanner_parameters": inst_info["model_parameters"],
            "batchnorm_net_parameters": bn_info["model_parameters"]}
        used_scanner = set(compare_state_dicts(shapes, {k: tuple(v.shape) for k, v in scanner.items()})["used_names"])
        used_bn = set(compare_state_dicts(shapes, {k: tuple(v.shape) for k, v in bn_net.items()})["used_names"])
    except ImportError:
        out["torch_load"] = "skipped: torch is not installed"
        used_scanner = used_bn = None
    for k, t in tensors.items():
        a = t["array"]
        d = describe(a) if a.size else {}
        rows.append({"name": k, "kind": tensor_kind(k), "shape": "x".join(map(str, a.shape)) or "scalar",
                     "dtype": str(a.dtype), "elements": int(a.size), "storage": t["storage_type"],
                     "used_by_scanner": "" if used_scanner is None else k in used_scanner,
                     "used_by_batchnorm_net": "" if used_bn is None else k in used_bn,
                     "mean": d.get("mean"), "sd": d.get("sd"), "min": d.get("min"), "max": d.get("max")})
    return out, rows


def stage_history(args, log):
    out, rows = {}, []
    repos = [(f"team repo ({os.path.basename(os.path.abspath(p).rstrip(os.sep)) or p})", p)
             for p in (args.repo or [REPO])]
    with open(args.weights, "rb") as f:
        weights_blob = git_blob_sha1(f.read())
    for label, path in repos + [("konskyrt", args.konskyrt), ("DeepSegmentor", args.deepsegmentor)]:
        if not path:
            out[label] = "skipped: not given"
            continue
        log(f"history: {label}")
        r = search_history(path, label, weights_blob)
        out[label] = {k: v for k, v in r.items() if k not in ("record_paths", "terms")}
        out[label]["record_paths"] = collections.Counter(x["kind"] for x in r["record_paths"])
        out[label]["terms"] = {t["term"]: {**{k: t[k] for k in ("blobs", "first_commit", "first_date", "last_commit",
                                                                "last_date", "in_head", "example_path")},
                                           "by_path": {b["path"]: [b["first_commit"], b["last_commit"], b["in_head"]]
                                                       for b in t["by_path"]}}
                               for t in r["terms"]}
        for x in r["weights_blob"]:
            rows.append({"repo": label, "type": "same bytes as the weights file", "what": weights_blob[:12],
                         "path_or_example": x["path"], "blobs": "", "first_commit": x["first_commit"],
                         "first_date": x["first_date"], "last_commit": x["last_commit"], "last_date": "",
                         "in_head": x["in_head"], "line": ""})
        for x in r["record_paths"]:
            rows.append({"repo": label, "type": "path", "what": x["kind"], "path_or_example": x["path"],
                         "blobs": "", "first_commit": x["first_commit"], "first_date": x["first_date"],
                         "last_commit": x["last_commit"], "last_date": "", "in_head": x["in_head"], "line": ""})
        for t in r["terms"]:
            rows.append({"repo": label, "type": "term", "what": t["term"], "path_or_example": t["example_path"],
                         "blobs": t["blobs"], "first_commit": t["first_commit"], "first_date": t["first_date"],
                         "last_commit": t["last_commit"], "last_date": t["last_date"], "in_head": t["in_head"],
                         "line": t["example_line"]})
            for b in t["by_path"]:
                rows.append({"repo": label, "type": "term in path", "what": t["term"], "path_or_example": b["path"],
                             "blobs": "", "first_commit": b["first_commit"], "first_date": b["first_date"],
                             "last_commit": b["last_commit"], "last_date": b["last_date"], "in_head": b["in_head"],
                             "line": ""})
    if args.deepsegmentor:
        out["deepsegmentor_settings"] = {
            "head": deepsegmentor_settings(args.deepsegmentor, PINNED_SOURCES["deepsegmentor"]["commit"]),
            "pretrained_link_commit": deepsegmentor_settings(args.deepsegmentor,
                                                             "4b714b84ffe713d128f58c9dfb6b0bf2b784290b")}
        out["deepsegmentor_code_history"] = deepsegmentor_code_history(args.deepsegmentor)
        out["deepsegmentor_pretrained_links"] = deepsegmentor_pretrained_links(args.deepsegmentor)
    return out, rows


def summary_row(set_name, cfg, rows, hists, threshold):
    s = ca.summarize(rows, hists, threshold)
    f1 = np.array([r["f1"] for r in rows], float)
    f1 = f1[np.isfinite(f1)]
    d, ods = s["dataset_level"]["strict"], s["threshold_sweep"]["strict"]
    return {"set": set_name, "config": cfg, "images": s["images"], "precision": d["precision"],
            "recall": d["recall"], "f1": d["f1"], "iou": d["iou"], "ods_f1": ods["ods_f1"],
            "ods_threshold": ods["ods_threshold"], "ois_f1": ods["ois_f1"],
            "per_image_mean_f1": float(f1.mean()), "per_image_median_f1": float(np.median(f1)),
            "per_image_q25_f1": float(np.percentile(f1, 25)), "per_image_q75_f1": float(np.percentile(f1, 75)),
            "per_image_mean_precision": s["per_image_mean"]["precision"],
            "per_image_mean_recall": s["per_image_mean"]["recall"], "per_image_mean_iou": s["per_image_mean"]["iou"],
            "images_without_prediction": s["images_without_prediction"]}


def counts(rows):
    return np.array([[r["tp"] for r in rows], [r["fp"] for r in rows], [r["fn"] for r in rows]], np.float64)


def stage_gap(args, log):
    threshold = ca.production_threshold()
    sets = {}
    if args.deepcrack:
        sets["deepcrack_train"] = split_samples(args.deepcrack, "train")
        sets["deepcrack_test"] = split_samples(args.deepcrack, "test")
    if args.crack500:
        sets["crack500"] = crack500_samples(args.crack500, args.crack500_sample, args.seed)
    if args.quick:
        sets = {k: v[: args.quick] for k, v in sets.items()}
    if not sets:
        return "skipped: no datasets given", [], [], []
    results, infos = run_gap(sets, args.work, threshold, log)
    summary, tests, per_image = [], [], []
    for (set_name, cfg), (rows, hists) in results.items():
        summary.append(summary_row(set_name, cfg, rows, hists, threshold))
        for r in rows:
            per_image.append({"set": set_name, "config": cfg, "image": r["image"], "gt": r["gt"], "pred": r["pred"],
                              "tp": r["tp"], "fp": r["fp"], "fn": r["fn"], "precision": r["precision"],
                              "recall": r["recall"], "f1": r["f1"], "iou": r["iou"], "best_f1": r["best_f1"],
                              "best_threshold": r["best_threshold"]})
    pairs = [("deepcrack_train", "deepcrack_test"), ("crack500", "deepcrack_test"), ("crack500", "deepcrack_train")]
    for cfg, *_ in GAP_CONFIGS:
        for a, b in pairs:
            if (a, cfg) not in results or (b, cfg) not in results:
                continue
            ra, rb = results[(a, cfg)][0], results[(b, cfg)][0]
            mw = mann_whitney_u([r["f1"] for r in ra], [r["f1"] for r in rb])
            bs = bootstrap_f1_difference(counts(ra), counts(rb), args.boot, args.seed)
            row = {"config": cfg, "a": a, "b": b, **mw, "median_f1_a": float(np.nanmedian([r["f1"] for r in ra])),
                   "median_f1_b": float(np.nanmedian([r["f1"] for r in rb])), "pooled_f1_difference": bs["difference"],
                   "ci95_low": bs["ci95"][0], "ci95_high": bs["ci95"][1]}
            try:
                from scipy.stats import mannwhitneyu
                row["scipy_p"] = float(mannwhitneyu([r["f1"] for r in ra if np.isfinite(r["f1"])],
                                                    [r["f1"] for r in rb if np.isfinite(r["f1"])],
                                                    alternative="two-sided", method="asymptotic",
                                                    use_continuity=False).pvalue)
            except ImportError:
                row["scipy_p"] = None
            tests.append(row)
    # memorisation shows at the training size: train - test gap at 256 minus the gap at 512 (same images)
    did = {}
    for a, b in [("deepcrack_train", "deepcrack_test")]:
        k256, k512 = ("instancenorm_256", "scanner_instancenorm_512")
        if all((s, k) in results for s in (a, b) for k in (k256, k512)):
            did[f"{a} - {b}, 256 minus 512 (InstanceNorm)"] = bootstrap_f1_difference(
                counts(results[(a, k256)][0]), counts(results[(b, k256)][0]), args.boot, args.seed,
                counts(results[(a, k512)][0]), counts(results[(b, k512)][0]))
        k_bn = "batchnorm_per_image_256"
        if all((s, k) in results for s in (a, b) for k in (k_bn, k512)):
            did[f"{a} - {b}, BatchNorm per-image 256 minus InstanceNorm 512"] = bootstrap_f1_difference(
                counts(results[(a, k_bn)][0]), counts(results[(b, k_bn)][0]), args.boot, args.seed,
                counts(results[(a, k512)][0]), counts(results[(b, k512)][0]))
    check = cross_check_earlier(results)
    out = {"threshold": threshold, "configs": {c: d for c, _, _, _, d in GAP_CONFIGS},
           "models": infos, "sets": {k: len(v) for k, v in sets.items()},
           "crack500_sample": {"n": len(sets.get("crack500", [])), "of": 1896, "seed": args.seed,
                               "how": "numpy default_rng(seed).choice without replacement on the name-sorted list"},
           "summary": summary, "tests": tests, "difference_of_differences": did, "earlier_evaluation_check": check}
    return out, summary, tests, per_image


def cross_check_earlier(results):
    """The DeepCrack test-split rows against the per-image CSVs of the earlier accuracy evaluation."""
    out = {}
    base = os.path.join(REPO, "docs", "evidence", "2026-12-05-deepcrack-metrics")
    for cfg, name in [("scanner_instancenorm_512", "per_image_deepcrack.csv"),
                      ("instancenorm_256", os.path.join("other_runs", "per_image_deepcrack_256.csv"))]:
        path = os.path.join(base, name)
        if ("deepcrack_test", cfg) not in results or not os.path.exists(path):
            continue
        with open(path, newline="") as f:
            earlier = {r["image"]: r for r in csv.DictReader(f)}
        rows = results[("deepcrack_test", cfg)][0]
        same = sum(1 for r in rows if r["image"] in earlier and all(
            int(earlier[r["image"]][k]) == int(r[k]) for k in ("tp", "fp", "fn")))
        out[cfg] = {"file": os.path.relpath(path, REPO), "images": len(rows), "identical_counts": same}
    return out


def bn_image_sets(args):
    """(key, label, image list, size, n_affine, flips) for every BatchNorm statistics run."""
    rng = np.random.default_rng(args.seed)
    sets = []
    if args.deepcrack:
        tr = [(s.name, s.image) for s in split_samples(args.deepcrack, "train")]
        te = [(s.name, s.image) for s in split_samples(args.deepcrack, "test")]
        if args.quick:
            tr, te = tr[: args.quick], te[: args.quick]
        sets += [("deepcrack_train_256", "DeepCrack train", tr, (256, 256), N_AFFINE, True),
                 ("deepcrack_test_256", "DeepCrack test", te, (256, 256), N_AFFINE, True)]
        sub = [tr[i] for i in np.sort(rng.choice(len(tr), min(args.resolution_sample, len(tr)), replace=False))]
        sets += [("deepcrack_train_native", "DeepCrack train, native size", sub, None, 0, False),
                 ("deepcrack_train_512", "DeepCrack train, 512 x 512", sub, (512, 512), 0, False)]
    if args.crack500:
        c5 = [(s.name, s.image) for s in crack500_samples(args.crack500, args.crack500_sample, args.seed)]
        if args.quick:
            c5 = c5[: args.quick]
        sub = [c5[i] for i in np.sort(rng.choice(len(c5), min(args.resolution_sample, len(c5)), replace=False))]
        sets += [("crack500_256", "CRACK500 crops", c5, (256, 256), N_AFFINE, True),
                 ("crack500_native", "CRACK500 crops, native size", sub, None, 0, False)]
    if args.cfd:
        cf = [(s.name, s.image) for s in ca.cfd_samples(args.cfd)]
        if args.quick:
            cf = cf[: args.quick]
        sets.append(("cfd_256", "CrackForest", cf, (256, 256), N_AFFINE, True))
    noise_rng = np.random.default_rng([args.seed, 7])
    n_noise = args.quick or 100
    noise = [(f"noise_{i:03d}", noise_rng.integers(0, 256, (256, 256, 3), dtype=np.uint8)) for i in range(n_noise)]
    sets.append(("noise_256", "uniform noise (control)", noise, (256, 256), 0, False))
    return sets


def stage_bn(args, log):
    if not (args.deepcrack or args.crack500 or args.cfd):
        return "skipped: no datasets given", [], []
    net, bns, state = batchnorm_net(args.weights)
    stored_m = np.concatenate([state[n + ".running_mean"].double().numpy() for n, _ in bns])
    stored_v = np.concatenate([state[n + ".running_var"].double().numpy() for n, _ in bns])
    stats = {}
    for key, label, images, size, n_affine, flips in bn_image_sets(args):
        log(f"bn {key}: {len(images)} images x {(3 if flips else 1) + n_affine} variants")
        stats[key] = cached_bn_stats(args.work, key + ("_quick" if args.quick else ""),
                                     lambda: collect_bn_stats(net, bns, images, size, n_affine, args.seed, log, key,
                                                              flips))
        stats[key]["label"], stats[key]["size"] = label, size
    offsets = next(iter(stats.values()))["offsets"]
    layers = next(iter(stats.values()))["layers"]
    rng = np.random.default_rng([args.seed, 11])
    candidates = []  # key, stats key, scheme, batch, image subset (None = all)

    def add(name, key, scheme, batch=1, subset=None, note=""):
        if key in stats:
            candidates.append((name, key, scheme, batch, subset, note))

    add("DeepCrack train, flips (DeepSegmentor 2020+)", "deepcrack_train_256", "flips")
    add("DeepCrack train, flips + affine (DeepSegmentor 2019)", "deepcrack_train_256", "flips+affine")
    add("DeepCrack test, flips", "deepcrack_test_256", "flips")
    add("DeepCrack test, flips + affine", "deepcrack_test_256", "flips+affine")
    add("CRACK500 crops, flips", "crack500_256", "flips")
    add("CRACK500 crops, flips + affine", "crack500_256", "flips+affine")
    add("CRACK500 crops, flips, batch 2", "crack500_256", "flips", batch=2,
        note="the batch size that makes '90 epochs' of all 3368 crops end at 150000")
    add("CrackForest, flips", "cfd_256", "flips")
    add("CrackForest, flips + affine", "cfd_256", "flips+affine")
    add("uniform noise (control)", "noise_256", "none")
    add("DeepCrack train subset, 256 x 256, no flips", "deepcrack_train_256", "none",
        subset=("deepcrack_train_native",), note="resolution check, same images as the two below")
    add("DeepCrack train subset, native 544 x 384, no flips", "deepcrack_train_native", "none")
    add("DeepCrack train subset, 512 x 512, no flips", "deepcrack_train_512", "none")
    add("CRACK500 crops subset, native 640 x 360, no flips", "crack500_native", "none")
    if "deepcrack_train_256" in stats and "deepcrack_test_256" in stats:
        candidates.insert(4, ("DeepCrack train + test, flips", ("deepcrack_train_256", "deepcrack_test_256"),
                              "flips", 1, None, "all 537 photos"))
    summary, layer_rows, nulls = [], [], {}
    for name, key, scheme, batch, subset, note in candidates:
        if isinstance(key, tuple):
            means = np.concatenate([stats[k]["means"] for k in key])
            var = np.concatenate([stats[k]["var"] for k in key])
            hw = np.concatenate([stats[k]["hw"] for k in key])
            n_affine = stats[key[0]]["means"].shape[1] - 3
            size, label, check = (256, 256), "DeepCrack train + test", None
        else:
            st = stats[key]
            means, var, hw = st["means"], st["var"], st["hw"]
            if subset:
                keep = set(stats[subset[0]]["names"]) if subset[0] in stats else set()
                idx = [i for i, n in enumerate(st["names"]) if n in keep]
                means, var, hw = means[idx], var[idx], hw[idx]
            n_affine, size, check = means.shape[1] - 3, st["size"], st["torch_check"]
        w = np.ones(1) if means.shape[1] == 1 else variant_weights(scheme, n_affine)
        hw_c = np.repeat(hw[0], np.diff(offsets))
        cm, cv = candidate_average(means, var, w, batch, hw_c)
        obs_layers = [layer_means(d, offsets) for d in channel_distances(stored_m, stored_v, cm, cv)]
        sm, sv = simulate_running(means, var, w, rng, args.sims, batch, hw_c)
        null_layers = layer_means(channel_distances(sm, sv, cm[None], cv[None])[2], offsets)
        tests, layer_med = fingerprint_tests(obs_layers[2], null_layers)
        nulls[name] = (means, var, w, batch, hw_c, cm, cv, null_layers)
        summary.append({"candidate": name, "images": int(means.shape[0]), "size": "native" if size is None else
                        f"{size[0]}x{size[1]}", "preprocessing": scheme, "batch_size": batch,
                        "sym_kl": tests["sym_kl"], "null_median": tests["null_median"],
                        "null_p95": tests["null_p95"], "p_value": tests["p_value"],
                        "equalised": tests["equalised"], "equalised_null_median": tests["equalised_null_median"],
                        "equalised_null_p95": tests["equalised_null_p95"],
                        "equalised_p_value": tests["equalised_p_value"],
                        "layers_above_null_p95": int(np.sum(obs_layers[2] > np.percentile(null_layers, 95, 0))),
                        "mean_shift_sd": float(obs_layers[0].mean()), "abs_log_var_ratio": float(obs_layers[1].mean()),
                        "sims": args.sims, "torch_cumulative_check": check, "note": note})
        for li, layer in enumerate(layers):
            layer_rows.append({"candidate": name, "layer": layer, "channels": int(offsets[li + 1] - offsets[li]),
                               "mean_shift_sd": float(obs_layers[0][li]), "abs_log_var_ratio": float(obs_layers[1][li]),
                               "sym_kl": float(obs_layers[2][li]),
                               "null_median": float(layer_med[li]),
                               "null_p95": float(np.percentile(null_layers[:, li], 95)),
                               "ratio_to_null_median": float(obs_layers[2][li] / layer_med[li])})
    halves = halves_check(stats, nulls, offsets, args, rng)
    out = {"stored": "running_mean / running_var of the 13 BatchNorm layers",
           "method": {"momentum": BN_MOMENTUM, "ema_window": EMA_WINDOW, "effective_images": (2 - BN_MOMENTUM) / BN_MOMENTUM,
                      "flip_probabilities": FLIP_P, "affine_variants_per_image": N_AFFINE,
                      "statistic": "symmetric Gaussian KL per channel, mean over each layer's channels, then over "
                                   "the 13 layers",
                      "equalised_statistic": "the same per-layer distances, each divided by that layer's median "
                                             "over the simulated runs, then averaged over the 13 layers",
                      "sims": args.sims, "seed": args.seed},
           "summary": summary, "halves_check": halves}
    return out, summary, layer_rows


def halves_check(stats, nulls, offsets, args, rng):
    """Calibration and power: split DeepCrack train (flips) into two random halves; simulate 'stored'
    statistics from half A; test them against half B (they should pass about 95% of the time) and
    against the other candidates (they should fail)."""
    key = "DeepCrack train, flips (DeepSegmentor 2020+)"
    if key not in nulls:
        return "skipped"
    means, var, w, _, hw_c, _, _, _ = nulls[key]
    perm = rng.permutation(means.shape[0])
    a, b = perm[: len(perm) // 2], perm[len(perm) // 2:]
    bm, bv = candidate_average(means[b], var[b], w)
    am, av = candidate_average(means[a], var[a], w)
    sm, sv = simulate_running(means[b], var[b], w, rng, args.sims)
    null_b = layer_means(channel_distances(sm, sv, bm[None], bv[None])[2], offsets)
    reps = args.halves_reps
    ram, rav = simulate_running(means[a], var[a], w, rng, reps)
    out = {"halves": [len(a), len(b)], "reps": reps,
           "average_A_vs_average_B_sym_kl": float(layer_means(channel_distances(am, av, bm, bv)[2], offsets).mean()),
           "tests": []}
    targets = [("half B of DeepCrack train (same distribution)", bm, bv, null_b)]
    for name, (_, _, _, _, _, cm, cv, null_layers) in nulls.items():
        if name.startswith(("DeepCrack test", "CRACK500", "CrackForest", "uniform")) and "batch 2" not in name:
            targets.append((name, cm, cv, null_layers))
    for name, cm, cv, null_layers in targets:
        run_layers = layer_means(channel_distances(ram, rav, cm[None], cv[None])[2], offsets)
        med = np.median(null_layers, 0)
        row = {"target": name}
        for label, stat, null in (("", run_layers.mean(-1), null_layers.mean(-1)),
                                  ("equalised_", (run_layers / med).mean(-1), (null_layers / med).mean(-1))):
            ps = np.array([p_value(s, null) for s in stat])
            row[label + "reject_rate_p_below_0.05"] = float(np.mean(ps < 0.05))
            row[label + "median_p"] = float(np.median(ps))
        out["tests"].append(row)
    return out


# =========================================================================================================
# 7. Output
# =========================================================================================================

def write_csv(path, rows, columns=None):
    if not rows:
        return
    columns = columns or list(rows[0])
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(columns)
        for r in rows:
            w.writerow(["" if ca.rounded(r.get(c), 6) is None else ca.rounded(r.get(c), 6) for c in columns])


def environment():
    out = {"python": platform.python_version(), "platform": platform.platform(), "numpy": np.__version__,
           "cpu": ca.cpu_name()}
    for mod in ("torch", "cv2", "scipy", "matplotlib"):
        try:
            out[mod] = __import__(mod).__version__
        except ImportError:
            out[mod] = None
    return out


CHART = {"surface": "#ffffff", "ink": "#191919", "ink2": "#666666", "grid": "#e7e7e7", "axis": "#c2c2c2",
         "null": "#c2c2c2", "series": ["#257de0", "#f47230", "#00b894"]}
SET_LABELS = {"deepcrack_train": "DeepCrack train (300)", "deepcrack_test": "DeepCrack test (237, held out)",
              "crack500": "CRACK500 crops (sample)"}
CONFIG_TITLES = {"scanner_instancenorm_512": "InstanceNorm, 512 x 512 (the scanner)",
                 "instancenorm_256": "InstanceNorm, 256 x 256 (the training size)",
                 "batchnorm_running_256": "BatchNorm, stored running statistics, 256",
                 "batchnorm_per_image_256": "BatchNorm, per-image statistics, 256"}


def _style(ax):
    ax.set_facecolor(CHART["surface"])
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(CHART["axis"])
        ax.spines[side].set_linewidth(1)
    ax.tick_params(colors=CHART["ink2"], labelsize=9, length=0, pad=4)
    ax.grid(True, color=CHART["grid"], linewidth=1)
    ax.set_axisbelow(True)


def make_charts(out_dir, gap_per_image, bn_layers, bn_summary):
    """Two small PNGs: per-image F1 distributions (gap) and the BatchNorm fingerprint per candidate."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.ticker import PercentFormatter
    except ImportError:
        return []
    written = []
    plt.rcParams.update({"font.family": "sans-serif", "font.size": 9, "text.color": CHART["ink"],
                         "axes.labelcolor": CHART["ink2"], "figure.facecolor": CHART["surface"]})
    if gap_per_image:
        fig, axes = plt.subplots(2, 2, figsize=(8.6, 6.4), dpi=100, sharex=True, sharey=True)
        for ax, (cfg, title) in zip(axes.flat, CONFIG_TITLES.items()):
            _style(ax)
            for color, (set_name, label) in zip(CHART["series"], SET_LABELS.items()):
                f1 = np.sort([r["f1"] for r in gap_per_image if r["config"] == cfg and r["set"] == set_name
                              and r["f1"] is not None and np.isfinite(r["f1"])])
                if len(f1):
                    y = np.arange(1, len(f1) + 1) / len(f1)
                    ax.step(np.concatenate([[0], f1, [1]]), np.concatenate([[0], y, [1]]), where="post",
                            color=color, linewidth=2, solid_joinstyle="round", label=label)
            ax.set_title(title, fontsize=10, color=CHART["ink"], loc="left", pad=6)
            ax.set_xlim(0, 1)
            ax.set_ylim(0, 1.0)
            ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
        for ax in axes[1]:
            ax.set_xlabel("F1 of one image (threshold 90/255, as the scanner draws)")
        for ax in axes[:, 0]:
            ax.set_ylabel("share of images at or below")
        handles, labels = axes.flat[0].get_legend_handles_labels()
        fig.legend(handles, labels, loc="upper left", bbox_to_anchor=(0.01, 0.95), ncol=3, frameon=False,
                   fontsize=9, handlelength=1.6)
        fig.suptitle("Per-image F1 of the crack model: a curve further right is better", x=0.01, y=0.99,
                     ha="left", fontsize=11, color=CHART["ink"])
        fig.tight_layout(rect=(0, 0, 1, 0.925))
        path = os.path.join(out_dir, "gap_f1_per_image.png")
        fig.savefig(path, facecolor=CHART["surface"])
        plt.close(fig)
        written.append(os.path.basename(path))
    if bn_summary:
        rows = list(reversed(bn_summary))
        fig, axes = plt.subplots(1, 2, figsize=(9.6, 0.32 * len(rows) + 1.7), dpi=100, sharey=True)
        y = np.arange(len(rows))
        panels = (("", "sym_kl", "Mean over the layers (the main statistic)"),
                  ("equalised_", "equalised", "Every layer weighed the same"))
        for ax, (prefix, key, title) in zip(axes, panels):
            _style(ax)
            ax.grid(True, axis="x", color=CHART["grid"], linewidth=1)
            ax.grid(False, axis="y")
            for i, r in enumerate(rows):
                ax.plot([r[prefix + "null_median"], r[prefix + "null_p95"]], [i, i], color=CHART["null"],
                        linewidth=6, solid_capstyle="round", zorder=2)
            values = np.array([r[key] for r in rows], np.float64)
            cap = 1e3 if key == "equalised" else np.inf  # the noise control (~1e5) would squeeze the rest
            ax.scatter(np.minimum(values, cap), y, s=64, color=CHART["series"][0], edgecolor=CHART["surface"],
                       linewidth=2, zorder=3)
            for i in np.flatnonzero(values > cap):
                ax.annotate(f"{values[i]:,.0f} (off scale)", (cap, y[i]), xytext=(-8, 0), textcoords="offset points",
                            ha="right", va="center", fontsize=8.5, color=CHART["ink2"])
            ax.set_xscale("log")
            if np.isfinite(cap):
                ax.set_xlim(right=cap * 1.6)
            ax.set_title(title, fontsize=10, color=CHART["ink"], loc="left", pad=6)
        axes[0].set_yticks(y)
        axes[0].set_yticklabels([r["candidate"] for r in rows], fontsize=8.5, color=CHART["ink"])
        axes[0].set_xlabel("symmetric Gaussian KL (log scale)")
        axes[1].set_xlabel("distance / simulated median, per layer (log scale)")
        fig.suptitle("BatchNorm fingerprint: distance of the file's stored statistics from each image set",
                     x=0.01, y=0.995, ha="left", fontsize=11, color=CHART["ink"])
        fig.text(0.01, 0.995 - 0.42 / fig.get_figheight(), "Blue dot: the file. Grey bar: 50th to 95th percentile "
                 "for simulated training runs that end on that set (what an exact match looks like).",
                 ha="left", va="top", fontsize=9, color=CHART["ink2"])
        fig.tight_layout(rect=(0, 0, 1, 1 - 0.62 / fig.get_figheight()))
        path = os.path.join(out_dir, "bn_fingerprint.png")
        fig.savefig(path, facecolor=CHART["surface"])
        plt.close(fig)
        written.append(os.path.basename(path))
    return written


PATH_ARGS = ("weights", "repo", "konskyrt", "deepsegmentor", "deepcrack", "crack500", "cfd")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", default=WEIGHTS)
    ap.add_argument("--repo", action="append",
                    help="team repository clone or bare mirror whose whole history is searched (repeatable; "
                         "default: the repository this script is in)")
    ap.add_argument("--konskyrt", help="clone of github.com/konskyrt/Concrete-Crack-Detection-Segmentation")
    ap.add_argument("--deepsegmentor", help="clone of github.com/yhlleo/DeepSegmentor")
    ap.add_argument("--deepcrack", help="DeepCrack dataset folder (train_img, train_lab, test_img, test_lab)")
    ap.add_argument("--crack500", help="CrackDataset crack500 folder (train, label, val, val_label)")
    ap.add_argument("--cfd", help="CrackForest-dataset folder (image, groundTruth)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", required=True, help="cache for the model runs")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--crack500-sample", type=int, default=400)
    ap.add_argument("--resolution-sample", type=int, default=100)
    ap.add_argument("--sims", type=int, default=2000)
    ap.add_argument("--halves-reps", type=int, default=500)
    ap.add_argument("--boot", type=int, default=2000)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--stages", default="file,history,steps,gap,bn")
    ap.add_argument("--quick", type=int, default=0, help="only the first N images of every set (smoke test)")
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)
    started = time.monotonic()

    def log(msg):
        print(f"[{time.monotonic() - started:7.0f} s] {msg}", flush=True)

    stages = set(args.stages.split(","))

    def shown(k, v):  # local folders are machine-specific: keep their last component only
        if k not in PATH_ARGS or v is None:
            return v
        return [os.path.basename(os.path.normpath(x)) for x in v] if isinstance(v, list) else \
            os.path.basename(os.path.normpath(v))

    metrics = {"generated_by": "scripts/scripts/crack_training_forensics.py",
               "arguments": {k: shown(k, v) for k, v in vars(args).items() if k not in ("out", "work")},
               "arguments_note": "path arguments are shown by their last component",
               "sources": PINNED_SOURCES, "environment": environment(), "runtime_seconds": {}}
    if "torch" in sys.modules or metrics["environment"]["torch"]:
        import torch
        torch.set_num_threads(args.threads)
    gap_per_image, bn_layers, bn_summary = [], [], []
    if "file" in stages:
        t = time.monotonic()
        metrics["file"], tensor_rows = stage_file(args, log)
        write_csv(os.path.join(args.out, "checkpoint_tensors.csv"), tensor_rows)
        metrics["runtime_seconds"]["file"] = time.monotonic() - t
    if "history" in stages:
        t = time.monotonic()
        metrics["records"], record_rows = stage_history(args, log)
        write_csv(os.path.join(args.out, "training_records_search.csv"), record_rows)
        if "deepsegmentor_code_history" in metrics["records"]:
            write_csv(os.path.join(args.out, "deepsegmentor_training_code_history.csv"),
                      metrics["records"]["deepsegmentor_code_history"])
        metrics["runtime_seconds"]["history"] = time.monotonic() - t
    if "steps" in stages:
        rows = step_table()
        metrics["steps"] = {"num_batches_tracked": STEP_COUNT, "save_latest_freq": SAVE_LATEST_FREQ,
                            "save_epoch_freq": SAVE_EPOCH_FREQ, "whole_epoch_solutions": [
                                {k: r[k] for k in ("dataset", "images", "batch_size", "batches_per_epoch",
                                                   "epochs_for_150000")} for r in rows if r["whole_epochs"]],
                            "claimed_90_epochs": claimed_epochs_check()}
        write_csv(os.path.join(args.out, "steps_arithmetic.csv"), rows)
    if "gap" in stages:
        t = time.monotonic()
        metrics["gap"], summary, tests, gap_per_image = stage_gap(args, log)
        write_csv(os.path.join(args.out, "gap_summary.csv"), summary)
        write_csv(os.path.join(args.out, "gap_tests.csv"), tests)
        write_csv(os.path.join(args.out, "gap_per_image.csv"), gap_per_image)
        metrics["runtime_seconds"]["gap"] = time.monotonic() - t
    if "bn" in stages:
        t = time.monotonic()
        metrics["bn_fingerprint"], bn_summary, bn_layers = stage_bn(args, log)
        write_csv(os.path.join(args.out, "bn_fingerprint_summary.csv"),
                  [{k: v for k, v in r.items() if k != "torch_cumulative_check"} for r in bn_summary])
        write_csv(os.path.join(args.out, "bn_fingerprint_layers.csv"), bn_layers)
        metrics["runtime_seconds"]["bn"] = time.monotonic() - t
    metrics["charts"] = make_charts(args.out, gap_per_image, bn_layers, bn_summary)
    metrics["runtime_seconds"]["total"] = time.monotonic() - started
    with open(os.path.join(args.out, "metrics.json"), "w") as f:
        json.dump(ca.rounded(metrics, 6), f, indent=1, default=str)
        f.write("\n")
    log(f"wrote {args.out}")
    return metrics


if __name__ == "__main__":
    main()
