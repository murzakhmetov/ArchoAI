"""Unit tests for crack_training_forensics.py: the legacy checkpoint reader on a file built from raw
pickle opcodes, the torch-version rules, the step arithmetic, the statistics and the BatchNorm
fingerprint maths. numpy only; the tests that need torch, cv2 or git skip themselves without them.

Run from scripts/scripts:  python -m pytest tests/test_crack_training_forensics.py -q
"""
import importlib.util
import math
import os
import pickle
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SCRIPTS_DIR)

import numpy as np  # noqa: E402

import crack_training_forensics as ctf  # noqa: E402

HAVE_TORCH = importlib.util.find_spec("torch") is not None
HAVE_CV2 = importlib.util.find_spec("cv2") is not None
HAVE_SCIPY = importlib.util.find_spec("scipy") is not None
HAVE_GIT = shutil.which("git") is not None


# --- a legacy torch checkpoint written opcode by opcode -----------------------------------------------

def _u(s):
    b = s.encode()
    return pickle.BINUNICODE + struct.pack("<I", len(b)) + b


def _i(n):
    return pickle.BININT + struct.pack("<i", n)


def _global(module, name):
    return pickle.GLOBAL + f"{module}\n{name}\n".encode()


def _tensor(storage_type, key, numel, shape, stride, hooks=pickle.NONE):
    """_rebuild_tensor_v2(storage, 0, shape, stride, False, hooks) as protocol-2 opcodes."""
    pid = (pickle.MARK + _u("storage") + _global("torch", storage_type) + _u(key) + _u("cpu") + _i(numel)
           + pickle.NONE + pickle.TUPLE + pickle.BINPERSID)
    return (_global("torch._utils", "_rebuild_tensor_v2") + pickle.MARK + pid + _i(0)
            + pickle.MARK + b"".join(_i(s) for s in shape) + pickle.TUPLE
            + pickle.MARK + b"".join(_i(s) for s in stride) + pickle.TUPLE
            + pickle.NEWFALSE + hooks + pickle.TUPLE + pickle.REDUCE)


ORDERED_DICT = _global("collections", "OrderedDict") + pickle.EMPTY_TUPLE + pickle.REDUCE


def legacy_checkpoint(path, hooks=pickle.NONE, extra_global=None):
    """A two-tensor state dict in torch's legacy layout: 'conv.weight' (2 x 3 float32, 0..5) and
    'bn.num_batches_tracked' (int64 150000), with _metadata {'': v1, 'bn': v2}."""
    main = pickle.PROTO + b"\x02" + ORDERED_DICT + pickle.MARK
    main += _u("conv.weight") + _tensor("FloatStorage", "140001", 6, (2, 3), (3, 1), hooks)
    main += _u("bn.num_batches_tracked") + _tensor("LongStorage", "140002", 1, (), (), hooks)
    if extra_global:
        main += _u("evil") + _global(*extra_global) + _u("echo hi") + pickle.TUPLE1 + pickle.REDUCE
    main += pickle.SETITEMS
    meta = (ORDERED_DICT + pickle.MARK + _u("") + pickle.EMPTY_DICT + _u("version") + _i(1) + pickle.SETITEM
            + _u("bn") + pickle.EMPTY_DICT + _u("version") + _i(2) + pickle.SETITEM + pickle.SETITEMS)
    main += pickle.EMPTY_DICT + _u("_metadata") + meta + pickle.SETITEM + pickle.BUILD + pickle.STOP
    sys_info = {"protocol_version": 1001, "little_endian": True, "type_sizes": {"short": 2, "int": 4, "long": 4}}
    data = (pickle.dumps(ctf.LEGACY_MAGIC, 2) + pickle.dumps(1001, 2) + pickle.dumps(sys_info, 2) + main
            + pickle.dumps(["140001", "140002"], 2)
            + struct.pack("<q", 6) + np.arange(6, dtype="<f4").tobytes()
            + struct.pack("<q", 1) + np.array([150000], "<i8").tobytes())
    with open(path, "wb") as f:
        f.write(data)
    return data


class LegacyReaderTests(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "legacy.pth")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_tensors_metadata_and_layout(self):
        data = legacy_checkpoint(self.path)
        read = ctf.read_legacy_checkpoint(self.path)
        t = read["tensors"]
        self.assertEqual(list(t), ["conv.weight", "bn.num_batches_tracked"])
        np.testing.assert_array_equal(t["conv.weight"]["array"], np.arange(6, dtype=np.float32).reshape(2, 3))
        self.assertEqual(t["conv.weight"]["array"].dtype, np.float32)
        self.assertEqual(t["bn.num_batches_tracked"]["array"].shape, ())
        self.assertEqual(int(t["bn.num_batches_tracked"]["array"]), 150000)
        self.assertEqual(t["conv.weight"]["backward_hooks"], "None")
        self.assertEqual(read["metadata"], {"": {"version": 1}, "bn": {"version": 2}})
        c = read["container"]
        self.assertEqual(c["protocol_version"], 1001)
        self.assertEqual(c["storages"], 2)
        self.assertEqual(c["trailing_bytes"], 0)
        self.assertEqual(c["main_pickle_protocol"], 2)
        self.assertEqual(set(c["string_opcodes"]), {"BINUNICODE"})
        self.assertEqual(c["globals"], ["collections.OrderedDict", "torch.FloatStorage", "torch.LongStorage",
                                        "torch._utils._rebuild_tensor_v2"])
        self.assertTrue(c["storage_keys"]["sorted_as_strings"])
        self.assertTrue(c["storage_keys"]["all_below_2_32"])
        self.assertEqual(c["bytes"], len(data))
        self.assertEqual(c["git_blob"], ctf.git_blob_sha1(data))

    def test_version_window_of_a_0_4_1_file(self):
        legacy_checkpoint(self.path)
        facts = ctf.file_facts(ctf.read_legacy_checkpoint(self.path))
        self.assertEqual(facts["backward_hooks"], "None")
        self.assertTrue(facts["num_batches_tracked"])
        w = ctf.torch_version_window(facts)
        self.assertEqual((w["min"], w["max_exclusive"], w["releases"]), ("0.4.1", "1.0.0", ["0.4.1"]))
        self.assertTrue(w["python"].startswith("3"))

    def test_version_window_when_hooks_are_an_ordered_dict(self):
        legacy_checkpoint(self.path, hooks=ORDERED_DICT)
        facts = ctf.file_facts(ctf.read_legacy_checkpoint(self.path))
        self.assertEqual(facts["backward_hooks"], "OrderedDict")
        w = ctf.torch_version_window(facts)
        self.assertEqual(w["min"], "0.4.1")
        self.assertIsNone(w["max_exclusive"])
        self.assertIn("1.0.0", w["releases"])

    def test_a_foreign_global_is_refused_and_not_run(self):
        legacy_checkpoint(self.path, extra_global=("os", "system"))
        with self.assertRaises(pickle.UnpicklingError):
            ctf.read_legacy_checkpoint(self.path)

    def test_a_zip_archive_is_refused(self):
        import zipfile
        with zipfile.ZipFile(self.path, "w") as z:
            z.writestr("archive/data.pkl", b"x")
        with self.assertRaises(ValueError):
            ctf.read_legacy_checkpoint(self.path)

    def test_git_blob_of_the_empty_file(self):
        self.assertEqual(ctf.git_blob_sha1(b""), "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391")


@unittest.skipUnless(HAVE_TORCH, "torch is not installed")
class TorchWrittenFileTests(unittest.TestCase):

    def test_a_file_saved_by_this_torch_in_the_legacy_layout(self):
        import torch
        bn = torch.nn.BatchNorm2d(3)
        bn.num_batches_tracked += 7
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "bn.pth")
            torch.save(bn.state_dict(), path, _use_new_zipfile_serialization=False)
            read = ctf.read_legacy_checkpoint(path)
            for k, v in bn.state_dict().items():
                np.testing.assert_array_equal(read["tensors"][k]["array"], v.numpy())
            facts = ctf.file_facts(read)
            self.assertEqual(facts["backward_hooks"], "OrderedDict")  # torch >= 1.0 never writes None
            w = ctf.torch_version_window(facts)
            self.assertEqual(w["min"], "0.4.1")
            self.assertIsNone(w["max_exclusive"])
            zpath = os.path.join(d, "zip.pth")
            torch.save(bn.state_dict(), zpath)
            with self.assertRaises(ValueError):
                ctf.read_legacy_checkpoint(zpath)


class NamesAndShapesTests(unittest.TestCase):

    def test_tensor_kinds(self):
        self.assertEqual(ctf.tensor_kind("conv1.0.weight"), "conv weight")
        self.assertEqual(ctf.tensor_kind("conv4.6.weight"), "conv weight")
        self.assertEqual(ctf.tensor_kind("conv1.1.weight"), "batchnorm weight")
        self.assertEqual(ctf.tensor_kind("conv1.1.bias"), "batchnorm bias")
        self.assertEqual(ctf.tensor_kind("conv3.4.running_var"), "batchnorm running_var")
        self.assertEqual(ctf.tensor_kind("side_conv3.weight"), "side_conv weight")
        self.assertEqual(ctf.tensor_kind("fuse_conv.weight"), "fuse_conv weight")

    def test_compare_state_dicts(self):
        f = {"a.weight": (2, 3), "b.weight": (4,), "b.running_mean": (4,), "c.weight": (1, 1)}
        m = {"a.weight": (2, 3), "b.weight": (5,), "d.weight": (7,)}
        r = ctf.compare_state_dicts(f, m)
        self.assertEqual(r["used"], 1)
        self.assertEqual(r["shape_mismatch"], ["b.weight"])
        self.assertEqual(r["unused"], 2)
        self.assertEqual(r["unused_kinds"], ["running_mean", "weight"])
        self.assertEqual(r["missing_from_file"], ["d.weight"])


class StepArithmeticTests(unittest.TestCase):

    def test_batches_per_epoch(self):
        self.assertEqual(ctf.batches_per_epoch(300, 1), 300)
        self.assertEqual(ctf.batches_per_epoch(301, 2), 151)
        self.assertEqual(ctf.batches_per_epoch(301, 2, drop_last=True), 150)

    def test_500_epochs_of_deepcrack_train_end_at_150000(self):
        run = ctf.latest_saves(300, 1, 500)
        self.assertEqual(run["total_batches"], 150000)
        self.assertEqual(run["final_latest"], 150000)
        self.assertEqual(run["epoch_files"][500], 150000)
        self.assertEqual(run["epoch_files"][50], 15000)
        self.assertIn(5000, run["saves"])

    def test_90_epochs_of_all_crack500_crops_at_batch_2_leave_150000(self):
        run = ctf.latest_saves(3368, 2, 90)
        self.assertEqual(run["batches_per_epoch"], 1684)
        self.assertEqual(run["total_batches"], 151560)
        self.assertEqual(run["latest_step"], 2500)  # total_iters counts images: 2 per batch
        self.assertEqual(run["final_latest"], 150000)

    def test_90_epochs_of_the_1896_training_crops_end_elsewhere(self):
        run = ctf.latest_saves(1896, 1, 90)
        self.assertIn(150000, run["saves"])          # passed on the way ...
        self.assertEqual(run["final_latest"], 170000)  # ... but the last save is later

    def test_claimed_epochs(self):
        c = ctf.claimed_epochs_check(150000, 90)
        self.assertFalse(c["whole_epochs_possible"])
        by_b = {r["batch_size"]: r for r in c["by_batch_size"]}
        self.assertEqual(by_b[1]["interrupted_run_min_batches_per_epoch"], 1667)
        self.assertEqual(by_b[1]["completed_run_batches_per_epoch"], [1667, 1722])
        self.assertEqual(by_b[2]["completed_run_batches_per_epoch"], [1667, 1694])
        self.assertEqual(by_b[2]["completed_run_images"], [3333, 3388])
        self.assertIn("CRACK500 crops, all", by_b[2]["named_datasets_in_completed_range"])
        self.assertEqual(by_b[1]["named_datasets_in_completed_range"], [])

    def test_whole_epoch_table(self):
        rows = ctf.step_table()
        whole = {(r["dataset"], r["batch_size"]): r["epochs_for_150000"] for r in rows if r["whole_epochs"]}
        self.assertEqual(whole[("DeepCrack train", 1)], 500)
        self.assertEqual(whole[("CRACK500 photos, all", 1)], 300)
        self.assertNotIn(("CRACK500 crops, train", 1), whole)

    def test_learning_rate_sums_and_weight_decay(self):
        self.assertAlmostEqual(ctf.sum_lr_step(1e-4, 300, 500, 40), 1e-4 * 300 * 40 * sum(0.1 ** k for k in range(13)),
                               places=9)
        self.assertAlmostEqual(ctf.sum_lr_linear(1e-4, 300, 400, 400, 300), 12.0, places=9)
        self.assertLess(ctf.sum_lr_linear(1e-4, 300, 401, 400, 300), 12.03)
        f = ctf.sgd_decay_factor(15.0, 2e-4, 0.9)
        self.assertAlmostEqual(f, math.exp(-0.03))
        self.assertAlmostEqual(ctf.implied_sum_lr(f, 2e-4, 0.9), 15.0)


class LearningRateClockTests(unittest.TestCase):
    """DeepSegmentor before 50cdc14 stepped every scheduler with scheduler.step(self.metric), metric 0."""

    OLD = ("    def update_learning_rate(self):\n        for scheduler in self.schedulers:\n"
           "            scheduler.step(self.metric)\n        lr = self.optimizers[0].param_groups[0]['lr']\n")
    NEW = ("    def update_learning_rate(self):\n        for scheduler in self.schedulers:\n"
           "            if self.opt.lr_policy == 'plateau':\n                scheduler.step(self.metric)\n"
           "            else:\n                scheduler.step()\n")

    def settings(self, update, batch="1", wd="2e-4"):
        return {"settings": {"lr": "0.0001", "batch_size": batch, "lr_policy": "step", "lr_decay_iters": "40",
                             "niter": "400", "niter_decay": "300"},
                "optimizer": {"weight_decay": wd, "momentum": "0.9"}, "learning_rate_update": update}

    def test_update_behaviour(self):
        self.assertTrue(ctf.lr_update_behaviour(self.OLD).startswith("never decays"))
        self.assertEqual(ctf.lr_update_behaviour(self.NEW), "decays as scheduled")
        self.assertIsNone(ctf.lr_update_behaviour("class BaseModel: pass"))

    def test_predicted_scale(self):
        never = ctf.lr_update_behaviour(self.OLD)
        scale, sum_lr = ctf.predicted_scale(self.settings(never))
        self.assertAlmostEqual(sum_lr, 15.0)
        self.assertAlmostEqual(scale, math.exp(-2e-4 * 15.0 / 0.1))
        scale, sum_lr = ctf.predicted_scale(self.settings("decays as scheduled"))
        self.assertAlmostEqual(sum_lr, ctf.sum_lr_step(1e-4, 300, 500, 40))
        self.assertGreater(scale, 0.997)
        # batch 4: 75 batches per epoch, 2000 epochs; the lr is cut every 40 epochs = 3000 batches
        self.assertAlmostEqual(ctf.predicted_scale(self.settings("decays as scheduled", "4"))[1],
                               1e-4 * 3000 * sum(0.1 ** k for k in range(50)))
        # 150000 is not a whole number of epochs of 7 photos: the partial epoch is counted
        self.assertAlmostEqual(ctf.predicted_scale(self.settings(never), images=7)[1], 15.0)
        self.assertEqual(ctf.predicted_scale(self.settings(None)), (None, None))
        self.assertEqual(ctf.predicted_scale(self.settings(never, wd=None)), (None, None))

    @unittest.skipUnless(HAVE_TORCH, "torch is not installed")
    def test_torch_step_with_metric_zero_keeps_the_learning_rate(self):
        import warnings
        import torch
        p = torch.nn.Parameter(torch.zeros(1))
        for policy in ("step", "linear"):
            opt = torch.optim.SGD([p], lr=1e-4, momentum=0.9, weight_decay=2e-4)
            sched = (torch.optim.lr_scheduler.StepLR(opt, step_size=40, gamma=0.1) if policy == "step" else
                     torch.optim.lr_scheduler.LambdaLR(opt, lambda e: 1.0 - max(0, e + 1 - 400) / 301.0))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                for _ in range(500):
                    opt.step()
                    sched.step(0)  # what update_learning_rate did before 50cdc14
            self.assertAlmostEqual(opt.param_groups[0]["lr"], 1e-4, places=12)
        opt = torch.optim.SGD([p], lr=1e-4, momentum=0.9)
        sched = torch.optim.lr_scheduler.StepLR(opt, step_size=40, gamma=0.1)
        for _ in range(80):
            opt.step()
            sched.step()  # after 50cdc14
        self.assertAlmostEqual(opt.param_groups[0]["lr"], 1e-6, places=12)


class StatisticsTests(unittest.TestCase):

    def test_ranks_with_ties(self):
        np.testing.assert_array_equal(ctf.rankdata([10, 20, 20, 30]), [1, 2.5, 2.5, 4])

    def test_mann_whitney_by_hand(self):
        r = ctf.mann_whitney_u([1, 2, 3], [4, 5, 6])
        self.assertEqual((r["u"], r["auc"]), (0.0, 0.0))
        z = (0 - 4.5) / math.sqrt(3 * 3 * 7 / 12)
        self.assertAlmostEqual(r["z"], z)
        self.assertAlmostEqual(r["p"], math.erfc(abs(z) / math.sqrt(2)))
        tie = ctf.mann_whitney_u([1, 1], [1, 1])
        self.assertEqual((tie["u"], tie["auc"], tie["p"]), (2.0, 0.5, 1.0))
        self.assertEqual(ctf.mann_whitney_u([1, float("nan"), 3], [2])["n1"], 2)

    @unittest.skipUnless(HAVE_SCIPY, "scipy is not installed")
    def test_mann_whitney_matches_scipy(self):
        from scipy.stats import mannwhitneyu
        rng = np.random.default_rng(1)
        x, y = rng.normal(0.3, 1, 40).round(1), rng.normal(0, 1, 50).round(1)  # rounding makes ties
        r = ctf.mann_whitney_u(x, y)
        s = mannwhitneyu(x, y, alternative="two-sided", method="asymptotic", use_continuity=False)
        self.assertAlmostEqual(r["u"], s.statistic)
        self.assertAlmostEqual(r["p"], s.pvalue, places=10)

    def test_pooled_f1_and_bootstrap(self):
        self.assertAlmostEqual(float(ctf.pooled_f1([1, 1], [1, 0], [0, 1])), 4 / 6)
        a = np.array([[90, 80, 85], [10, 20, 15], [10, 20, 15]])
        same = ctf.bootstrap_f1_difference(a, a, reps=300, seed=0)
        self.assertEqual(same["difference"], 0.0)
        self.assertLessEqual(same["ci95"][0], 0.0)
        self.assertGreaterEqual(same["ci95"][1], 0.0)
        worse = np.array([[50, 40, 45], [50, 60, 55], [50, 60, 55]])
        d = ctf.bootstrap_f1_difference(a, worse, reps=300, seed=0)
        self.assertGreater(d["ci95"][0], 0.0)
        dd = ctf.bootstrap_f1_difference(a, worse, reps=300, seed=0, a2=a, b2=worse)
        self.assertEqual(dd["difference"], 0.0)
        self.assertEqual(dd["ci95"], [0.0, 0.0])


class FingerprintMathTests(unittest.TestCase):

    def test_variant_weights(self):
        for scheme in ("flips", "flips+affine", "none"):
            self.assertAlmostEqual(ctf.variant_weights(scheme, 2).sum(), 1.0)
        w = ctf.variant_weights("flips+affine", 2)
        self.assertAlmostEqual(w[3:].sum(), 0.5)
        np.testing.assert_allclose(ctf.variant_weights("flips", 2), [0.5, 0.25, 0.25, 0, 0])

    def test_candidate_average_batch_1(self):
        means = np.array([[[0.0], [2.0]], [[4.0], [6.0]]])  # 2 images x 2 variants x 1 channel
        var = np.array([[[1.0], [3.0]], [[5.0], [7.0]]])
        m, v = ctf.candidate_average(means, var, [0.75, 0.25])
        self.assertAlmostEqual(m[0], (0.5 + 4.5) / 2)
        self.assertAlmostEqual(v[0], (1.5 + 5.5) / 2)

    def test_candidate_average_batch_2_is_the_expected_pooled_variance(self):
        rng = np.random.default_rng(3)
        n, hw = 5, 16
        means = rng.normal(0, 2, (n, 1, 2))
        var = rng.uniform(0.5, 2, (n, 1, 2))
        m, v = ctf.candidate_average(means, var, [1.0], batch=2, hw=np.full(2, hw))
        expect = np.zeros(2)  # every ordered pair (i, j), drawn independently
        for i in range(n):
            for j in range(n):
                biased = (var[i, 0] + var[j, 0]) / 2 * (hw - 1) / hw + ((means[i, 0] - means[j, 0]) / 2) ** 2
                expect += biased * 2 * hw / (2 * hw - 1)
        np.testing.assert_allclose(v, expect / n ** 2)
        np.testing.assert_allclose(m, means[:, 0].mean(0))

    def test_ema_weights(self):
        w = ctf.ema_weights(0.1, 100)
        self.assertAlmostEqual(w.sum(), 1.0)
        self.assertAlmostEqual(w[-2] / w[-1], 0.9)
        self.assertAlmostEqual(1 / (w ** 2).sum(), 19.0, delta=0.01)  # effective images: (2 - m) / m

    def test_simulated_running_statistics(self):
        rng = np.random.default_rng(5)
        same = np.ones((20, 1, 3)) * np.array([1.0, 2.0, 3.0])
        m, v = ctf.simulate_running(same, same * 2, [1.0], rng, 5)
        np.testing.assert_allclose(m, np.tile([1.0, 2.0, 3.0], (5, 1)))
        np.testing.assert_allclose(v, np.tile([2.0, 4.0, 6.0], (5, 1)))
        means = rng.normal(0, 1, (2000, 1, 1))
        m, _ = ctf.simulate_running(means, np.ones_like(means), [1.0], rng, 400)
        self.assertAlmostEqual(float(m.std()), math.sqrt(0.1 / 1.9), delta=0.03)

    def test_channel_distances_by_hand(self):
        z, dlv, j = ctf.channel_distances(np.array([0.0, 0.0]), np.array([1.0, 1.0]),
                                          np.array([1.0, 0.0]), np.array([1.0, 4.0]))
        np.testing.assert_allclose(z, [1.0, 0.0])
        np.testing.assert_allclose(dlv, [0.0, math.log(4)])
        np.testing.assert_allclose(j, [1.0, 0.5 * (0.25 + 4 - 2)])
        same = ctf.channel_distances(np.ones(3), np.ones(3), np.ones(3), np.ones(3))
        for d in same:
            np.testing.assert_array_equal(d, 0)

    def test_layer_means_and_statistic(self):
        offsets = np.array([0, 2, 5])
        np.testing.assert_allclose(ctf.layer_means(np.array([1, 3, 0, 0, 3.0]), offsets), [2.0, 1.0])
        np.testing.assert_allclose(ctf.layer_means(np.array([[1, 3, 0, 0, 3.0]] * 2), offsets), [[2.0, 1.0]] * 2)
        s = ctf.fingerprint_statistic(np.zeros(5), np.ones(5), np.array([1.0, 1, 0, 0, 0]), np.ones(5), offsets)
        self.assertAlmostEqual(float(s), 0.5)

    def test_p_value(self):
        self.assertAlmostEqual(ctf.p_value(10.0, [1.0, 2.0, 3.0]), 0.25)
        self.assertAlmostEqual(ctf.p_value(0.0, [1.0, 2.0, 3.0]), 1.0)

    def test_the_equalised_statistic_weighs_every_layer_the_same(self):
        rng = np.random.default_rng(0)
        # simulated runs: layer 0 distances around 1.0, layer 1 around 0.01 (100 times smaller)
        null = np.stack([rng.uniform(0.5, 1.5, 999), rng.uniform(0.005, 0.015, 999)], 1)
        med = np.median(null, 0)
        # a typical run: both layers at their medians
        t, m = ctf.fingerprint_tests(med, null)
        np.testing.assert_allclose(m, med)
        self.assertAlmostEqual(t["equalised"], 1.0)
        self.assertAlmostEqual(t["sym_kl"], med.mean())
        self.assertGreater(t["p_value"], 0.3)
        self.assertGreater(t["equalised_p_value"], 0.3)
        # the small layer five times its usual distance: invisible in the plain mean, caught when equalised
        t, _ = ctf.fingerprint_tests(med * [1.0, 5.0], null)
        self.assertGreater(t["p_value"], 0.3)
        self.assertAlmostEqual(t["equalised"], 3.0)
        self.assertAlmostEqual(t["equalised_p_value"], 0.001)
        for k in ("null_median", "null_p95", "equalised_null_median", "equalised_null_p95"):
            self.assertIn(k, t)
        self.assertLess(t["equalised_null_median"], t["equalised_null_p95"])


class RecordSearchTests(unittest.TestCase):

    def test_scan_text(self):
        hits = ctf.scan_text('<span>Custom Crack500 · 90 epochs</span>\nmail me: someone@example.org lr = 1e-4\n')
        self.assertEqual(set(hits), {"crack500", "N epochs", "90 epochs", "learning rate"})
        self.assertIn("<email>", hits["learning rate"][0][1])
        self.assertEqual(ctf.scan_text("int _authEpoch = 0; final epoch = 1;"), {})

    def test_classify_path(self):
        self.assertEqual(ctf.classify_path("Crack-recognition.ipynb"), ["notebook"])
        self.assertEqual(ctf.classify_path("checkpoints/deepcrack/latest_net_G.pth"), ["checkpoint", "experiment folder"])
        self.assertEqual(ctf.classify_path("checkpoints/deepcrack/loss_log.txt"), ["log file", "experiment folder"])
        self.assertEqual(ctf.classify_path("scripts/train_deepcrack.sh"), ["training script"])
        self.assertEqual(ctf.classify_path("docs/index.html"), [])

    def test_shell_and_argparse_parsing(self):
        script = "BATCH_SIZE=1\nNITER=400\npython3 train.py \\\n  --batch_size ${BATCH_SIZE} \\\n  --niter $NITER \\\n" \
                 "  --lr_policy step \\\n  --no_flip 0\n"
        self.assertEqual(ctf.parse_shell_settings(script),
                         {"batch_size": "1", "niter": "400", "lr_policy": "step", "no_flip": "0"})
        opts = ("        parser.add_argument('--lr', type=float, default=0.0001, help='initial lr (adam)')\n"
                "        parser.add_argument('--use_augment', action='store_true', help='augment')\n"
                "        #parser.add_argument('--use_augment', type=int, default=1, help='augment')\n")
        self.assertEqual(ctf.parse_argparse_defaults(opts), {"lr": "0.0001", "use_augment": "False"})

    @unittest.skipUnless(HAVE_GIT, "git is not installed")
    def test_search_history_finds_a_removed_claim(self):
        with tempfile.TemporaryDirectory() as d:
            def git(*args, when="2026-12-04T10:00:00+00:00"):
                env = dict(os.environ, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
                return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
                                      check=True, capture_output=True, text=True, env=env).stdout

            def write(name, text):
                with open(os.path.join(d, name), "w") as f:
                    f.write(text)

            git("init", "-q")
            write("index.html", "<span>Custom Crack500 · 90 epochs</span>\n")
            git("add", "-A")
            git("commit", "-q", "-m", "add claim")
            first = git("rev-parse", "HEAD").strip()[:7]
            same = "2026-12-05T11:30:26+00:00"  # two commits in the same second, as in the team repo
            write("index.html", "<span>PyTorch</span>\n")
            write("train_log.txt", "loss = 0.25\n")
            git("add", "-A", when=same)
            git("commit", "-q", "-m", "remove claim", when=same)
            write("README.md", "The site said 'Custom Crack500 · 90 epochs'.\n")
            git("add", "-A", when=same)
            git("commit", "-q", "-m", "quote it", when=same)
            head = git("rev-parse", "HEAD").strip()[:7]
            r = ctf.search_history(d, "tmp")
            self.assertEqual(r["commits"], 3)
            terms = {t["term"]: t for t in r["terms"]}
            claim = terms["90 epochs"]
            self.assertEqual((claim["first_commit"], claim["last_commit"], claim["in_head"]), (first, head, True))
            by_path = {b["path"]: b for b in claim["by_path"]}
            self.assertEqual((by_path["index.html"]["first_commit"], by_path["index.html"]["last_commit"],
                              by_path["index.html"]["in_head"]), (first, first, False))
            self.assertEqual((by_path["README.md"]["first_commit"], by_path["README.md"]["in_head"]), (head, True))
            # equal commit times: the later commit in history order is the last one
            self.assertEqual(terms["loss value"]["last_commit"], head)
            self.assertTrue(terms["loss value"]["in_head"])
            self.assertEqual([x["kind"] for x in r["record_paths"]], ["log file"])
            self.assertEqual(r["record_paths"][0]["last_commit"], head)


@unittest.skipUnless(HAVE_CV2, "cv2 is not installed")
class AugmentationTests(unittest.TestCase):

    def test_variants(self):
        rgb = np.arange(8 * 6 * 3, dtype=np.uint8).reshape(8, 6, 3)
        v = ctf.training_variants(rgb, None, np.random.default_rng(0), 2)
        self.assertEqual(len(v), 5)
        np.testing.assert_array_equal(v[0], rgb)
        np.testing.assert_array_equal(v[1], rgb[:, ::-1])
        np.testing.assert_array_equal(v[2], rgb[::-1])
        self.assertEqual(v[3].shape, rgb.shape)
        self.assertEqual(len(ctf.training_variants(rgb, (4, 4), np.random.default_rng(0), 0, flips=False)), 1)

    def test_identity_affine_and_black_borders(self):
        img = np.full((32, 32, 3), 200, np.uint8)
        np.testing.assert_array_equal(ctf.affine_transform(img, 0.0, 1.0, (0, 0), 32, 32), img)
        shifted = ctf.affine_transform(img, 0.0, 1.0, (5, 0), 32, 32)
        self.assertTrue((shifted[:, :5] == 0).all())
        self.assertTrue((shifted[:, 5:] == 200).all())


class ImportTests(unittest.TestCase):

    def test_importing_does_not_load_torch(self):
        code = "import sys; sys.path.insert(0, %r); import crack_training_forensics; print('torch' in sys.modules)"
        out = subprocess.run([sys.executable, "-c", code % SCRIPTS_DIR], capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "False")


if __name__ == "__main__":
    unittest.main()
