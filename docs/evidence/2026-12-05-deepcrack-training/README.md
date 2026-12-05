# Evidence: how the crack model's weights were trained, and what cannot be known (2026-12-05)

**Кратко по-русски.** В файле весов модели трещин (DeepCrack) нет истории обучения: ни набора
данных, ни числа эпох, ни loss, ни learning rate. Единственный прямой след — счётчик
`num_batches_tracked = 150000` во всех 13 слоях BatchNorm, то есть 150 000 шагов обучения. Файл
записан библиотекой PyTorch 0.4.1 (2018 год) и побайтно совпадает с публичным файлом из
github.com/konskyrt/Concrete-Crack-Detection-Segmentation (январь 2025); в нашем репозитории никогда
не было скриптов, логов или записей обучения — почти наверняка обучали его не мы (файл публично лежит с января 2025). Два эксперимента показывают, на чём
он, скорее всего, обучен: на 300 обучающих фото набора DeepCrack, уменьшенных до 256 × 256, по рецепту
DeepSegmentor (150 000 шагов = 500 эпох по одному фото). На этих фото модель работает заметно лучше,
чем на 237 отложенных, но только в размере 256 × 256 (F1 0.8889 против 0.8220), а статистика BatchNorm
в файле ближе всего именно к этим фото (хотя и не совпадает идеально). Надпись «Custom Crack500 · 90
epochs» подтвердить нечем: на кропах Crack500 модель работает намного хуже (F1 0.5849), их статистика
BatchNorm не совпадает, а 150 000 шагов не складываются в 90 целых эпох ни для одного известного набора.
Это вывод «лучше всего согласуется с», а не доказательство. Кто, где и каким именно кодом обучал файл,
узнать нельзя; окончательно вопрос решит сравнение файла с моделью, которую авторы DeepSegmentor
выложили на Google Drive (отсюда Google Drive недоступен).

## In short

- **The file records almost nothing about its training.** No data set, epoch count, loss, learning
  rate or optimizer state; only that each of its 13 BatchNorm layers ran 150000 times in training mode.
  It was written by PyTorch 0.4.1 (2018; or a development build of that year) under Python 3.
- **The team almost certainly did not train it.** It is byte for byte the file that
  [konskyrt/Concrete-Crack-Detection-Segmentation](https://github.com/konskyrt/Concrete-Crack-Detection-Segmentation)
  added on 2025-01-29 with no word on training, and nothing in that repository trains this network.
  This repository never held a training script, training log, notebook or other checkpoint.
- **Most consistent with** (inference, not proof): DeepSegmentor's DeepCrack recipe (BatchNorm, one
  output class, batch size 1) on the **300 training photos of the DeepCrack data set at 256 x 256**,
  for 150000 batches = 500 epochs, flipped but not warped at the end, with a learning rate that
  stayed near 1e-4 almost throughout (the BatchNorm scales fit this and also fit a linear decay that only
  began after epoch 400). The model scores clearly better on these 300 photos than on DeepCrack's 237
  held-out photos, but only at 256 x 256 (pooled F1 0.8889 against 0.8220; at the scanner's 512 x 512,
  0.8481 against 0.8530), and the BatchNorm statistics stored in the file are closer to these photos at
  256 x 256 than to any other tested set, though not an exact match.
- **"Custom Crack500 · 90 epochs" is not supported.** CRACK500 crops score far lower (F1 0.5849) and
  their BatchNorm statistics are far from the stored ones; 150000 batches are not 90 whole epochs of any
  known set and fit "90 epochs" only in special cases that nothing documents.
- **For the accuracy figures** ([accuracy evidence](../2026-12-05-deepcrack-metrics/README.md)): the 237
  DeepCrack test photos used there behave like photos the model did not train on (they lack the training
  photos' advantage at 256 x 256), which supports reading F1 0.8530 as a held-out score.
- **Unknown:** who trained the file, where, with which exact code version and settings. DeepSegmentor's
  README links a pretrained DeepCrack model ("Fine-tuned", 2019-09-06); one checksum of it would settle
  most of this, but Google Drive is blocked from this machine.

## What the file records

The file is [scripts/scripts/pretrained_net_G.pth](../../../scripts/scripts/pretrained_net_G.pth):
58927272 bytes, sha256 `b50786e07e87c836513016ee9af6423e048e6a84c29dc8605f697d8d485f24ba`, git blob
`78053f63ce05e4fb867c17ba16026d53c0196b60`. It was read twice: by the script's own restricted reader
(it parses the bytes and allows four Python names; no code from the file runs) and by
`torch.load(..., weights_only=True)` (PyTorch 2.10.0). Both give the same 84 tensors (`file` in
[metrics.json](metrics.json)).

| | Found |
| --- | --- |
| Layout | the **legacy `torch.save` layout**, not the zip archive that PyTorch writes from 1.6: magic number `0x1950a86a20f9469cfc6c`, protocol 1001, a `sys_info` record (little-endian; short 2, int 4, long 4 bytes, the constants PyTorch writes on every platform), the main pickle (protocol 2, bytes 137 to 9744), the list of 84 storage keys, then each storage's raw numbers; nothing after the last one. The records that only the zip layout has (archive member names, `.data/version`, `byteorder`, `serialization_id`) do not exist here. |
| Pickle | 224 strings, all pickled as `BINUNICODE`, so the writer ran Python 3 (Python 2 pickles `str` keys as `SHORT_BINSTRING`). 4 global names: `collections.OrderedDict`, `torch.FloatStorage`, `torch.LongStorage`, `torch._utils._rebuild_tensor_v2`. Every tensor is rebuilt with `requires_grad=False` and backward hooks pickled as `None`. |
| Contents | one `OrderedDict` of **84 tensors, 14728850 numbers**: 13 convolution weights, 5 side-output and 1 fuse convolution weights (each with **1 output channel**), and for 13 BatchNorm layers `weight`, `bias`, `running_mean`, `running_var`, `num_batches_tracked`. 71 float32, 13 int64; all on the CPU, offset 0, no shared storages. Every tensor is in [checkpoint_tensors.csv](checkpoint_tensors.csv). |
| Training state | **none.** No optimizer state, epoch, loss, learning rate, step, option or any other non-tensor entry. The only direct training trace is **`num_batches_tracked = 150000` in all 13 BatchNorm layers**: the number of times each BatchNorm layer ran in training mode. The BatchNorm statistics and scales themselves are indirect traces (used below). |
| `_metadata` | 52 module entries: version 2 for the 13 BatchNorm layers, version 1 for the other 39. |
| Storage keys | 84 decimal numbers from 41076544 to 1444751792. Legacy `torch.save` uses the address of each storage object as its key, so these are addresses in the process that saved the file; all are below 4 GiB. This says little about the machine and is not used below. |

**Which PyTorch wrote it: 0.4.1** (or a development build made between 2018-07-25 and 2018-10-16).
Four facts pin it, each checked in PyTorch's source at the tags listed in [metrics.json](metrics.json)
(`sources.pytorch`, `file.version_window`):

- the legacy layout: written by default up to 1.5 (the zip layout is the default from 1.6.0);
- `_rebuild_tensor_v2`: used from 0.4.0 (0.3.1 uses `_rebuild_tensor`);
- `num_batches_tracked` and BatchNorm state-dict version 2: new in 0.4.1 (tag commit a24163a, 2018-07-25);
- backward hooks pickled as `None`: changed to an empty `OrderedDict()` by commit 3bfa725 ("Don't serialize
  hooks", 2018-10-16), so every release from 1.0.0 writes `OrderedDict()`.

The only release in that window is 0.4.1. DeepSegmentor's `environment.yml` pins exactly this version
(PyTorch 0.4.1, Python 3.5.5; `records.deepsegmentor_settings.head`), which fits, but PyTorch 0.4.1 was
common in 2018 and 2019, so this alone does not single DeepSegmentor out. The unit tests check the
reader on files written by the installed PyTorch (2.10), which pickles `OrderedDict()` and is placed
outside the window.

**Which network it fits.** All 84 tensors load, with the same names and shapes and nothing missing,
into DeepSegmentor's DeepCrack network built with `norm='batch'` and one output class (14720389
parameters), which is how DeepSegmentor's training script builds it from 2019-09-06 on. The scanner
builds the same network with InstanceNorm (14711941 parameters) and so uses only the 19 convolution
weights; the 65 BatchNorm tensors are silently skipped (`file.networks`). Experiment 1 shows what this
means in practice: little, because with batch size 1 BatchNorm in training mode does what InstanceNorm
does.

**BatchNorm scales (a weak clock).** DeepSegmentor initialises BatchNorm scales from N(1, 0.02) and
shifts at 0. In the file the 4224 scales have mean 0.9710 (per-layer means 0.9689 to 0.9752) and the
per-layer spread is still the initial one (SD 0.0171 to 0.0217), while the shifts stayed tiny (largest
0.0202) (`file.batchnorm_affine`). So the scales were shrunk almost uniformly by 2.9% and otherwise
hardly moved: what SGD weight decay does on its own, by a factor exp(-weight decay x sum of learning
rates / (1 - momentum)). With DeepSegmentor's momentum 0.9 and weight decay 2e-4 that needs a summed
learning rate of 14.74, i.e. a learning rate near 1e-4 for almost all 150000 batches. Predictions for
150000 batches (`file.weight_decay_clock`):

| Schedule | Predicted mean scale |
| --- | --- |
| DeepSegmentor's script, learning rate x0.1 every 40 epochs (code from 2019-09-10 on), weight decay 2e-4 | 0.9973 |
| the same script with the code before 2019-09-10, where the learning rate never decays (below), weight decay 2e-4 | **0.9704** |
| the same, never decaying, weight decay 2e-5 (the model code of 2019-09-05 to 2019-09-07) | 0.9970 |
| DeepSegmentor's default 'linear' policy stopped at epoch 500, weight decay 2e-4 | 0.9714 |
| **observed** | **0.9710** |

Why the learning rate never decays in the 2019 code: until commit 50cdc14 (2019-09-10),
DeepSegmentor's `update_learning_rate` called `scheduler.step(self.metric)` with `self.metric = 0` for
every policy, and in PyTorch 0.4.1 `step(0)` sets the scheduler's epoch to 0, so the step and linear
policies stay at the initial rate (the PyTorch source is pinned by sha256 in metrics.json and a unit
test reproduces the effect). This clock assumes the gradients moved the scales little, which the tiny
shifts and the unchanged spread support but cannot prove, so it is weak evidence on its own.

## Search for training records

Every commit of every branch was searched: every path name ever committed (notebooks, logs,
TensorBoard files, option files, training scripts, checkpoints, experiment folders) and every text
file up to 5 MB in every version, for 12 terms (Crack500, "N epochs", "90 epochs",
`num_batches_tracked`, DeepSegmentor's training options, learning rates, loss values, fine-tuning,
training commands, DeepSegmentor, konskyrt, checkpoint names). The hits, with the first and last
commit for each term and for each file it appears in, are in
[training_records_search.csv](training_records_search.csv) (e-mail addresses in matched lines are
masked); totals and heads are in `records` in metrics.json.

| Repository | Searched | What is there |
| --- | --- | --- |
| This repository: the working clone (61 commits, HEAD 9f77617) and a mirror of its GitHub remote with all branches (64 commits, HEAD 7a0384e) | 874 and 875 files and versions, all present | **No training record of any kind**: no training script, log, notebook, option file, TensorBoard file or experiment folder, and no other checkpoint. The only weights file ever committed is this one, with the same bytes from the first commit on (`scripts/pretrained_net_G.pth`, aa75c41, 2026-06-18; `scripts/scripts/pretrained_net_G.pth` from 28e14f5, 2026-11-08). The 7 `.log` files are scanner and test logs of 2026-12-03. "Crack500" and "90 epochs" occur only in the website chip in `docs/index.html` (from 20105f9, 2026-12-04, to 021faac, 2026-12-05; not in HEAD) and in the accuracy evidence that quotes the chip. |
| [konskyrt/Concrete-Crack-Detection-Segmentation](https://github.com/konskyrt/Concrete-Crack-Detection-Segmentation) (38 commits, all branches, HEAD f83722b) | 84 | **The same bytes** as `pretrained_net_G.pth`, added in 0063be8 on 2025-01-29 ("Added the pretrained model") with no word on training. Its two notebooks train other models: `Crack-recognition.ipynb` (2020-12-23) a ResNet-50 crack/no-crack classifier ("We train our model for 5 epochs"), and `Concrete_Crack_Segmentation.ipynb` (2022, deleted the same year) a TensorFlow Mask R-CNN. Its DeepCrack code (`util/models/`, from 2024-01-03) is DeepSegmentor's model code, used by its inference script and web demo; no commit has a training script, data loader or training options. An audit note added on a side branch (55593f1, 2026-08-14, `docs/ASSESSMENT.md`) says the weights have "no training provenance, and no record of the dataset they came from". |
| [yhlleo/DeepSegmentor](https://github.com/yhlleo/DeepSegmentor) (294 commits, full mirror, HEAD 57164e6) | 766, all present | The DeepCrack training code, not its runs: no log, option dump or checkpoint, and the file's bytes never occur. Its README links a pretrained DeepCrack model on Google Drive and Baidu; the link changed three times (below). |

**DeepSegmentor's DeepCrack training setup through its history.** Every commit that changed the
training script, the options, the data loader, the model (optimizer, loss) or the learning-rate update
is in [deepsegmentor_training_code_history.csv](deepsegmentor_training_code_history.csv) (58 commits),
with the BatchNorm scale that weight decay alone would leave after 150000 batches. The settings that
matter here (all versions use SGD with momentum 0.9, BatchNorm and random flips):

| From | Change |
| --- | --- |
| 2019-06-08 | first version: batch size 4, photos at their own size (DeepCrack's are 544 x 384), 2 output classes, weight decay 2e-4, learning rate 2e-4 and from d5774e7 1e-4, never decaying (see above); from b98f5ac (same day) a random rotation/scale/shift warp for half the photos (`use_augment` defaults to 1) |
| 2019-08-11 | the warp briefly off (`use_augment 0` in 12ebaa9 and 134a454, still batch size 4), then batch size 1 with the warp back on (e4bdcb6) |
| 2019-09-05 | weight decay 2e-5 (b662520); photos resized to 256 x 256 (e976242) |
| 2019-09-06 | 1 output class, as in the file (25b0d73); the README links a new pretrained DeepCrack model, labelled "Fine-tuned" (4b714b8, 21:20) |
| 2019-09-07 | weight decay back to 2e-4 (f06321b) |
| 2019-09-10 | the learning-rate schedule starts to work: x0.1 every 40 epochs (50cdc14) |
| 2020-01-04 | focal loss (c21c913); the warp off unless asked for (`use_augment` becomes a flag, 419c3dc) |

Set against the file: one output class needs the code of 2019-09-06 or later; the scale clock fits
weight decay 2e-4 with a learning rate that stayed near 1e-4 almost throughout (among the one-class versions: 2019-09-07 to
2019-09-10); and the
BatchNorm fingerprint below finds no random warp in the last batches (off by default only from
2020-01-04, when the learning rate decays and the clock predicts 0.9973). The code of 2019-09-07 to
2019-09-10 run with `--use_augment 0` matches every trace; **no published version matches with its
default flags**. As the clock is weak, this narrows the code version down but does not pin it.

The pretrained DeepCrack links in DeepSegmentor's README (`records.deepsegmentor_pretrained_links`):
Google Drive id `1V_Ja1ADhF2uKzr3Z-V-8eXbngvCTZANR` from 2019-07-18, `1EaVCdyvjH3me6HnDxhone1n_S_csJPGh`
from 2019-07-20, and `1MAwIlWw27feU8EEkP8pgbia7kcuxBwEG` ("Fine-tuned") from 2019-09-06 to today; the
README then called them "roughly trained models for testing". The two older links date from when the
code built 2 output classes, so the file, with 1, is unlikely to be either of them. If the newest
model was trained with the code as committed when the link was added (weight decay 2e-5), the clock
would predict 0.9970, not 0.9710; the clock is weak and the committed code need not be the code that trained it, so this does
not exclude that the file is that model. Google Drive and Baidu are blocked from this machine, so none
of the three could be compared with the file.

## Steps arithmetic and the "90 epochs" claim

**What the counter counts.** PyTorch adds 1 to `num_batches_tracked` each time a BatchNorm layer runs
in training mode, normally once per training batch. Saving and loading do not reset it, so a
fine-tuned file also counts the batches of the run it started from. So 150000 is the number of training
batches, if the training loop ran one forward pass per batch and started from scratch. DeepSegmentor's
`train.py` (pinned) does one forward pass per batch, writes `latest_net_G.pth` whenever the image counter
reaches a multiple of 5000 (every 5000 / gcd(batch size, 5000) batches) and `latest` plus
`<epoch>_net_G.pth` after every 50th epoch.

**Whole epochs.** 150000 is a whole number of epochs only for these data sets and batch sizes 1 to 16
([steps_arithmetic.csv](steps_arithmetic.csv), `steps.whole_epoch_solutions` in metrics.json):

| Data set (images per epoch) | Batch size: epochs |
| --- | --- |
| DeepCrack training photos (300) | **1: 500**, 2: 1000, 3: 1500, 4: 2000 |
| CRACK500 full photos, train + val (300) | 1: 500, 2: 1000, 3: 1500, 4: 2000 |
| CRACK500 full photos, train (250) | 1: 600, 2: 1200, 16: 9375 |
| CRACK500 full photos, all (500) | 1: 300, 2: 600, 4: 1200 |
| CrackForest (118) | 3: 3750, 4: 5000, 8: 10000, 16: 18750 |

None of the CRACK500 crop sets (1517, 1896, 2244 or 3368 crops of 640 x 360) and not DeepCrack
train + test (537) gives a whole number of epochs at any of these batch sizes. 500 epochs of the 300
DeepCrack training photos at batch size 1, DeepSegmentor's batch size since 2019-08-11, is also a save
point of its script (`latest` at 150000 and `500_net_G.pth`; the script itself runs 700 epochs). The
full CRACK500 photos are listed because the arithmetic cannot exclude them; crack models are normally
trained on the 640 x 360 crops.

**"90 epochs"** (`steps.claimed_90_epochs`): 150000 / 90 = 1666.67, not a whole number, so a run of
exactly 90 epochs that saved its weights at the end of the last epoch cannot leave 150000. It is
possible only under assumptions nothing in the repositories documents:

- the file is the last periodic save of a run that went on (or was stopped) after it: at least 1667
  batches per epoch, and the run must end before the next save. For a run of exactly 90 epochs with
  DeepSegmentor's saving, batch size 1 needs 1667 to 1722 images per epoch (no known set has that
  size) and batch size 2 needs 3333 to 3388 images: **all 3368 CRACK500 crops (train + val + test) at
  batch size 2** fit, ending at 151560 batches with the last save at 150000. With the 1896 training
  crops at batch size 1, 90 epochs is 170640 batches and the last save would be at 170000, not 150000;
- or the counter carries the batches of an earlier run (fine-tuning a loaded file).

So the arithmetic does not exclude "90 epochs", but the only way it fits a known data set is a run
over all CRACK500 crops, test crops included, at batch size 2, and both experiments below speak against
CRACK500 training data (the fingerprint tests that case with a sample of the training crops at batch
size 2: candidate "CRACK500 crops, flips, batch 2").

## Experiment 1: training photos against held-out photos

A model scores better on photos it was trained on than on similar photos it has not seen. So the
scanner's own crack step (the same code as the [accuracy evidence](../2026-12-05-deepcrack-metrics/README.md),
threshold 90 of 255) was run on:

- **DeepCrack train**: the 300 training photos of the DeepCrack data set;
- **DeepCrack test**: its 237 test photos, held out in DeepSegmentor's training;
- **CRACK500 crops**: 400 of the 1896 public CRACK500 training crops (640 x 360), drawn with
  `numpy.random.default_rng(0).choice` from the name-sorted list (to save CPU time; the names are in
  [gap_per_image.csv](gap_per_image.csv)). Only CRACK500's training part is public on GitHub; its test
  part is on Google Drive, OneDrive and Baidu, blocked here. So this set can only show whether the
  model fits CRACK500's training crops, and there is no held-out CRACK500 set to compare with.

Each set ran in four configurations: **InstanceNorm 512 x 512** (how the scanner runs it),
**InstanceNorm 256 x 256** (DeepSegmentor's training size), **BatchNorm, per-image statistics,
256 x 256** (the file's BatchNorm layers in training mode with nothing updated: how DeepSegmentor's
`test.py` runs it, and how training normalises with batch size 1) and **BatchNorm, stored running
statistics, 256 x 256** (eval mode). The DeepCrack test results at 512 and at 256 are identical,
photo by photo, to those of the accuracy evidence (`gap.earlier_evaluation_check` in metrics.json:
237 of 237 at both sizes).

Pooled F1 (precision / recall), from [gap_summary.csv](gap_summary.csv), which also has IoU, ODS, OIS
and the per-image quartiles:

| Configuration | DeepCrack train (300) | DeepCrack test (237, held out) | CRACK500 training crops (400) |
| --- | --- | --- | --- |
| InstanceNorm, 512 x 512 (the scanner) | **0.8481** (0.7961 / 0.9072) | **0.8530** (0.8640 / 0.8422) | **0.5849** (0.6783 / 0.5141) |
| InstanceNorm, 256 x 256 | **0.8889** (0.8284 / 0.9591) | **0.8220** (0.8623 / 0.7853) | **0.5962** (0.7811 / 0.4821) |
| BatchNorm, per-image statistics, 256 x 256 | **0.8880** (0.8256 / 0.9606) | **0.8234** (0.8598 / 0.7900) | **0.5970** (0.7802 / 0.4834) |
| BatchNorm, stored running statistics, 256 x 256 | **0.7351** (0.8119 / 0.6717) | **0.7022** (0.8732 / 0.5872) | **0.1501** (0.6426 / 0.0850) |

Training photos against test photos ([gap_tests.csv](gap_tests.csv): pooled F1 difference with a 95%
bootstrap interval over photos, 2000 resamples; per-image F1 compared with a two-sided Mann-Whitney U
test; AUC is the chance that a random training photo scores higher than a random test photo):

| Configuration | Pooled F1, train minus test [95% interval] | Median per-image F1, train / test | Mann-Whitney p (AUC) |
| --- | --- | --- | --- |
| InstanceNorm, 512 x 512 (the scanner) | -0.0049 [-0.0228, +0.0131] | 0.8218 / 0.8432 | 0.042 (0.449) |
| InstanceNorm, 256 x 256 | +0.0669 [+0.0500, +0.0850] | 0.8524 / 0.8201 | 0.000005 (0.615) |
| BatchNorm, per-image statistics, 256 x 256 | +0.0646 [+0.0480, +0.0824] | 0.8499 / 0.8219 | 0.000013 (0.609) |
| BatchNorm, stored running statistics, 256 x 256 | +0.0330 [-0.0090, +0.0750] | 0.7685 / 0.7546 | 0.164 (0.535) |

CRACK500 crops against DeepCrack's held-out photos:

| Configuration | Pooled F1, CRACK500 crops minus DeepCrack test [95% interval] | Median per-image F1, CRACK500 / DeepCrack test | Mann-Whitney p (AUC) |
| --- | --- | --- | --- |
| InstanceNorm, 512 x 512 (the scanner) | -0.2681 [-0.2954, -0.2388] | 0.6122 / 0.8432 | < 0.000001 (0.115) |
| InstanceNorm, 256 x 256 | -0.2258 [-0.2588, -0.1936] | 0.6464 / 0.8201 | < 0.000001 (0.178) |
| BatchNorm, per-image statistics, 256 x 256 | -0.2264 [-0.2594, -0.1944] | 0.6478 / 0.8219 | < 0.000001 (0.178) |
| BatchNorm, stored running statistics, 256 x 256 | -0.5521 [-0.5856, -0.5165] | 0.0540 / 0.7546 | < 0.000001 (0.077) |

![Per-image F1 of each set in each configuration](gap_f1_per_image.png)

*The chart shows, for each configuration, the share of photos at or below each per-image F1 (a curve
further right is better); the numbers behind it are in [gap_per_image.csv](gap_per_image.csv) and the
tables above.*

**Reading.**

- **The training photos have an advantage only at the training size.** At the scanner's 512 x 512,
  a size the model was not trained at, the 300 training photos score no better than the held-out ones
  (pooled F1 0.8481 against 0.8530; per photo even slightly worse, p = 0.042). At 256 x 256 they score
  clearly better: 0.8889 against 0.8220, with recall 0.9591 against 0.7853 (the model finds 96% of the
  hand-labelled crack pixels on training photos and 79% on test photos). The two sets move in opposite
  directions between the sizes (training photos 0.8481 to 0.8889, test photos 0.8530 to 0.8220), and
  the train-minus-test difference grows by 0.0718 (95% interval 0.0594 to 0.0860;
  `gap.difference_of_differences`). The same holds at each set's own best threshold (ODS 0.9011 against
  0.8269 at 256; 0.8553 against 0.8532 at 512). This is the pattern of a model that has fitted these
  particular photos at this particular size, and the 237 test photos as a group do not share it, as
  they would if they had been training data too. **Strength: moderate to strong** that DeepCrack's 300
  training photos at 256 x 256 were training data; it cannot show that they were the only data.
- **The scanner runs the weights almost as they were trained.** InstanceNorm and BatchNorm with
  per-image statistics give nearly the same scores (0.8889 and 0.8880; 0.8220 and 0.8234; 0.5962 and
  0.5970): with batch size 1, a BatchNorm layer in training mode normalises each photo by its own
  statistics, exactly as InstanceNorm does, and the two differ only by BatchNorm's learned scales and
  shifts (mean 0.9710, shifts at most 0.0202 in size), which the scanner's InstanceNorm leaves out.
- **Stored running statistics (eval mode) work worse everywhere** (0.7351 and 0.7022; 6 training and
  5 test photos get no crack pixel at all) and collapse on CRACK500 crops (0.1501; 46 of 400 crops get
  no crack pixel; [gap_summary.csv](gap_summary.csv)). Eval mode normalises every photo with the
  average statistics of the last training photos, which suits photos like those and fails on photos
  unlike them: an indirect form of the fingerprint below.
- **CRACK500 crops score far below DeepCrack's held-out photos** in every configuration (0.5849
  against 0.8530 at 512; a random CRACK500 crop beats a random DeepCrack test photo only 11.5% of the
  time), mainly through low recall (0.5141): the model misses about half of the hand-labelled crack
  pixels. A model trained on these crops would be expected to do at least as well on them as on photos
  it never saw. Different photos and a different labelling style also lower scores, so this is
  **moderate evidence** against CRACK500 training data, not proof.

## Experiment 2: the BatchNorm statistics fingerprint

Each BatchNorm layer keeps a running average of the mean and variance of its inputs, updated once per
training batch with momentum 0.1. The stored `running_mean` and `running_var` are therefore a
fingerprint of the last batches the model saw in training: the last 20 or so carry most of the weight
(effective sample (2 - 0.1) / 0.1 = 19). With batch size 1 every batch is one photo, so the fingerprint
is that of roughly the last 20 training photos, as the training loader presented them.

**Method** (`bn_fingerprint.method` in metrics.json). The file's own network, with its BatchNorm
layers, was run in training mode with no weight update on each candidate set, prepared as
DeepSegmentor's loader prepares training photos: decoded with OpenCV, resized to 256 x 256 (bicubic),
scaled to [-1, 1], and presented as is, flipped left-right or flipped up-down (probabilities 0.5,
0.25, 0.25, as with `--no_flip 0`), plus two random warps per photo for the 2019 loader that warped
half the photos (rotation up to 45 degrees, scale 0.8 to 1.2, shift up to 32 pixels). For every photo
and variant the per-channel mean and variance of each of the 4224 BatchNorm inputs were recorded;
PyTorch's own cumulative average, run alongside, agrees to 0.000011 standard deviations
(`torch_cumulative_check` in `bn_fingerprint.summary`). For each candidate:

- *expected statistics*: the average over the candidate's photos and variants;
- *distance*: the symmetric Gaussian KL divergence between the stored statistics and the expected
  ones, per channel, averaged over each layer's channels and then over the 13 layers. The first
  layers have the largest distances and dominate this mean, so a second, **layer-equalised**
  distance divides each layer's distance by its median in the simulated runs before averaging (an
  exact match scores about 1);
- *simulated runs*: 2000 simulated training runs on the candidate itself (shuffled epochs, a random
  variant each time, the last 100 batches averaged with BatchNorm's weights), each measured against
  the expected statistics in the same way. If the model's last batches came from this candidate, the
  file's distance is a typical draw from these;
- *p-value*: the share of simulated runs at least as far from the expected statistics as the file
  (with the usual +1, so the smallest possible value is 0.0005). A small p-value rejects the candidate.

**Results** ([bn_fingerprint_summary.csv](bn_fingerprint_summary.csv); per layer in
[bn_fingerprint_layers.csv](bn_fingerprint_layers.csv)). All candidates are at 256 x 256 with batch
size 1 unless the name says otherwise; "flips + affine" is DeepSegmentor's 2019 loader with the warp,
"(DeepSegmentor 2020+)" its loader without it; the three "DeepCrack train subset" rows are the same
100 photos at three sizes:

| Last training batches drawn from | Photos | Distance (simulated median / 95th pct) | p | Layer-equalised (simulated median / 95th pct) | p | Layers above their 95th pct |
| --- | --- | --- | --- | --- | --- | --- |
| **DeepCrack train, flips (DeepSegmentor 2020+)** | 300 | **0.0096** (0.0057 / 0.0181) | **0.2549** | **2.68** (1.10 / 2.17) | 0.0165 | 4 of 13 |
| DeepCrack train, flips + affine (DeepSegmentor 2019) | 300 | 0.1484 (0.0046 / 0.0135) | 0.0005 | 14.43 (1.06 / 2.61) | 0.0005 | 12 of 13 |
| DeepCrack test, flips | 237 | 0.0302 (0.0039 / 0.0108) | 0.0005 | 5.62 (1.10 / 2.10) | 0.0005 | 12 of 13 |
| DeepCrack test, flips + affine | 237 | 0.1688 (0.0038 / 0.0117) | 0.0005 | 20.49 (1.08 / 2.57) | 0.0005 | 13 of 13 |
| DeepCrack train + test, flips | 537 | 0.0168 (0.0050 / 0.0148) | 0.0315 | 2.99 (1.12 / 2.17) | 0.0090 | 6 of 13 |
| CRACK500 crops, flips | 400 | 0.1631 (0.0018 / 0.0058) | 0.0005 | 73.41 (1.12 / 2.64) | 0.0005 | 13 of 13 |
| CRACK500 crops, flips + affine | 400 | 0.2827 (0.0025 / 0.0079) | 0.0005 | 58.65 (1.08 / 2.70) | 0.0005 | 13 of 13 |
| CRACK500 crops, flips, batch 2 | 400 | 0.1660 (0.0008 / 0.0025) | 0.0005 | 154.21 (1.10 / 2.55) | 0.0005 | 13 of 13 |
| CrackForest, flips | 118 | 0.1452 (0.0042 / 0.0143) | 0.0005 | 22.87 (1.13 / 2.44) | 0.0005 | 13 of 13 |
| CrackForest, flips + affine | 118 | 0.1548 (0.0041 / 0.0168) | 0.0005 | 15.58 (1.05 / 3.29) | 0.0005 | 13 of 13 |
| uniform noise (control) | 100 | 0.4240 (0.0001 / 0.0001) | 0.0005 | 94387.26 (1.07 / 1.41) | 0.0005 | 13 of 13 |
| DeepCrack train subset, 256 x 256, no flips | 100 | 0.0143 (0.0052 / 0.0168) | 0.0860 | 4.67 (1.09 / 2.29) | 0.0030 | 11 of 13 |
| DeepCrack train subset, native 544 x 384, no flips | 100 | 0.0229 (0.0052 / 0.0155) | 0.0135 | 10.37 (1.09 / 2.64) | 0.0005 | 12 of 13 |
| DeepCrack train subset, 512 x 512, no flips | 100 | 0.0278 (0.0052 / 0.0159) | 0.0075 | 13.85 (1.10 / 2.62) | 0.0005 | 12 of 13 |
| CRACK500 crops subset, native 640 x 360, no flips | 100 | 0.1799 (0.0012 / 0.0044) | 0.0005 | 134.01 (1.10 / 2.91) | 0.0005 | 13 of 13 |

![Distance of the stored BatchNorm statistics from each candidate set, both statistics](bn_fingerprint.png)

*The chart shows the same numbers as the table: a blue dot for the file, a grey bar from the median
to the 95th percentile of the simulated runs.*

**Does the test work?** (`bn_fingerprint.halves_check`) DeepCrack's training photos were split at
random into two halves of 150. Runs simulated on half A were tested against half B, a different
sample of the same kind of photos: they were rejected in 15.0% of 500 runs with the main distance and
16.4% with the layer-equalised one, instead of the nominal 5%. So the test is strict: photos that are
similar but not the exact training photos are often rejected at p near 0.01 to 0.05. The same runs
tested against DeepCrack's test photos were rejected 81.4% and 98.6% of the time, and against the
other candidates (DeepCrack test with the warp, CRACK500, CrackForest, the noise control) 100% of the
time. The test can tell DeepCrack's training photos from its test photos, and easily from everything
else.

**Reading.**

- **Data.** Only DeepCrack's training photos pass the main test (p = 0.2549), and they are also the
  closest set under the stricter layer-equalised distance (2.68, against 2.99 for train + test, 5.62
  for the test photos, and 14.43 to 154.21 for the warped variants, CrackForest and CRACK500).
  CRACK500 crops are far off in every tested form (batch size 1 or 2, with or without the warp, at
  256 x 256 or at their native size), as is CrackForest: neither was in the last batches before the
  file was saved. **Strength: strong against CRACK500 and CrackForest as the final training data;
  moderate for DeepCrack's training photos as the closest tested set.**
- **DeepCrack's test photos.** As the last batches on their own they are rejected (p = 0.0005 by both
  distances). Training on all 537 photos is rejected only narrowly (p = 0.0315 and 0.0090), within the
  range where the halves check shows the test is strict, so the fingerprint alone cannot rule out that
  test photos were also in training; experiment 1 speaks against it.
- **Size.** The same 100 training photos fit clearly better at 256 x 256 (0.0143; layer-equalised
  4.67) than at their native 544 x 384 (0.0229; 10.37) or at 512 x 512 (0.0278; 13.85). The 256 x 256
  subset itself fails the layer-equalised test (p = 0.0030) because a 100-photo subset is not the full
  training set (as in the halves check), so this comparison is relative: **256 x 256, moderate.**
- **Augmentation.** With the 2019 loader's random warp for half the photos the distance is 15 times
  larger (0.1484 against 0.0096) and the candidate is rejected (p = 0.0005): the last batches were
  flipped at most, not warped. **Moderate to strong.**
- **No exact match.** Under the layer-equalised distance no candidate passes, DeepCrack's training
  photos included (p = 0.0165; 4 of 13 layers above their 95th percentile). The first layer, which
  sees the photos directly, fits within the simulated spread (1.34 times its simulated median); the
  deeper layers are 1.60 to 5.32 times theirs (`ratio_to_null_median` in
  [bn_fingerprint_layers.csv](bn_fingerprint_layers.csv)). A uniform excess in the deeper layers is
  what small weight changes during the last ~100 batches would produce (the clock above says the
  learning rate never decayed, so the weights were still moving), but other effects the simulation
  does not contain (another image decoder or resize, a few photos from elsewhere, an earlier phase
  with BatchNorm frozen) are not excluded.

## Conclusion

| Statement | Evidence | Strength |
| --- | --- | --- |
| The file holds no record of its training: no data set, epochs, loss, learning rate or optimizer; only `num_batches_tracked = 150000` | the file read byte by byte and with `torch.load(weights_only=True)` | **proof** |
| None of the three repositories holds a training record for it | full history search of all three | **proof** (for these repositories) |
| The team almost certainly did not train it | same bytes as a public file of 2025-01-29 that predates this repository; written by PyTorch 0.4.1 (2018); no training code or record here | **strong** |
| It is DeepSegmentor's DeepCrack network trained with BatchNorm and one output class | exact fit of all 84 tensors | **strong** |
| It ran 150000 training batches | `num_batches_tracked` | **strong**, unless the counter was carried over from an earlier run |
| It was trained on DeepCrack's 300 training photos at 256 x 256 | training photos score higher than held-out photos only at 256 x 256; the stored BatchNorm statistics are closest to those photos at that size, and the main test rejects every other tested set and size | **moderate to strong: most consistent with**, not proof; other data in earlier phases cannot be excluded |
| 500 epochs at batch size 1 with DeepSegmentor's code of September 2019, flips but no warp at the end, learning rate near 1e-4 throughout | 150000 / 300 = 500, a save point of the script; the fingerprint rejects the warp; the scale clock fits a learning rate that never decayed | **weak to moderate** (each piece is indirect; no published version matches with its default flags) |
| "Custom Crack500" | CRACK500 crops score far below DeepCrack's held-out photos; their BatchNorm statistics are far from the stored ones; no repository mentions CRACK500 before the website chip of 2026-12-04 | **not supported**; evidence against CRACK500 as the final training data |
| "90 epochs" | 150000 is not 90 whole epochs of any known set; it fits only a 90-epoch run over all 3368 CRACK500 crops at batch size 2 (rejected by the fingerprint), a run stopped between saves, or a carried-over counter | **not supported** |
| Who trained it, on which machine, with which exact code and settings | nothing records it; DeepSegmentor's linked "Fine-tuned" model (2019-09-06) is a candidate that could not be downloaded | **unknown** |

What the evidence supports saying, for example on the website: *"DeepCrack network (DeepSegmentor
implementation) with public pretrained weights, most likely trained on the DeepCrack data set; not
trained by us."* It does not support any statement about CRACK500 or a number of epochs.

## Independent re-check

Before publication the numbers were re-derived with separate code (own pickle reader without torch;
own preprocessing, network runs, F1, bootstrap, Mann-Whitney and BatchNorm simulation; only the
scanner's `DeepCrackNet` class was reused; the scripts are in [independent_recheck/](independent_recheck/),
paths to adjust; results in [independent_recheck.csv](independent_recheck.csv)). Everything matched:

- **File facts**: tensors, element counts, all 13 `num_batches_tracked` (150000), scale statistics,
  pickle layout and globals, zero trailing bytes. The PyTorch version window was re-checked against the
  v0.4.0, v0.4.1 and v1.0.0 sources (`num_batches_tracked` first in 0.4.1; hooks written as `None` in
  0.4.1 and as `OrderedDict()` from 1.0.0).
- **Steps arithmetic**: the same whole-epoch table and the same "90 epochs" cases.
- **Gap**: on a new random sample (60 training and 60 test photos, seed 12345) the gap has the same
  direction and size: train minus test -0.0158 at 512 x 512 and +0.0525 at 256 x 256 (difference of
  differences +0.0683; README, full sets: +0.0718). With 60 photos per set the 256 x 256 test is
  weaker (Mann-Whitney p = 0.035, AUC 0.612). A second implementation of the bootstrap and the
  Mann-Whitney test on `gap_per_image.csv` reproduces `gap_tests.csv`.
- **Fingerprint**: the first four BatchNorm layers reproduce the per-layer distances of
  [bn_fingerprint_layers.csv](bn_fingerprint_layers.csv) (conv1.1 0.0689, conv1.4 0.0156). The ranking is
  the same: DeepCrack training photos closest (p = 0.29 and layer-equalised p = 0.027), then train + test,
  then the test photos, then CrackForest and CRACK500 (all p = 0.001). The halves check reproduces
  (same-source half rejected 8-16%, test photos 58-76%, CRACK500 100%). New: batch size 2 and 4 on
  DeepCrack's training photos are rejected (p = 0.003), batch size 1 is not (main statistic p = 0.27),
  which supports the batch size 1 assumption.
- **Reproduction**: run on a copy of the repository with the bundle laid over it, the command below with
  the cached model runs gives byte-identical CSV files; the tests pass (66 with torch, 34 passed and 5
  skipped without torch, numpy only).

## Limits

- The file records no training data, settings or history; everything about them here is inferred.
  "Most consistent with" is the strongest honest wording for the training data.
- The decisive check is missing: comparing the file with the pretrained DeepCrack models that
  DeepSegmentor's README links (three Google Drive files since 2019, listed above). Google Drive
  and Baidu are blocked from this machine. Anyone who can download them can settle much
  of the question with `sha256sum` (or by comparing the 84 tensors).
- The fingerprint can only test candidates that were tried. Untested sets (CRACK500's test crops,
  other crack data sets, private photos) are not excluded; neither is a training run whose final
  batches came from DeepCrack's training photos after an earlier phase on something else.
- The fingerprint does not match any candidate exactly (layer-equalised test above), and the halves
  check shows it is strict for photos similar to, but not the same as, the candidate. Its results are
  best read as "which tested set is closest, and which are far off".
- The fingerprint models DeepSegmentor's loader (OpenCV decoding, bicubic resize, its flips and warp)
  with this machine's OpenCV and uses the final weights for the last ~100 batches; a different loader
  or library version, or weights that still moved at the end, add differences the simulated runs do
  not contain.
- Training photos against test photos: the gap at 256 x 256 could in principle come from a difference
  between the two DeepCrack splits that only shows at low resolution; nothing points to such a
  difference, but it is not excluded.
- The weight-decay clock is a model: it assumes the gradients moved the BatchNorm scales little.
- CRACK500: only 400 of its 1896 public training crops (seed 0) were evaluated in experiment 1 and in
  the fingerprint, to keep the CPU budget.
- Batch size 1 is DeepSegmentor's default and the independent re-check below supports it for DeepCrack's
  training photos (batch sizes 2 and 4 are rejected), but the main run only tested batch size 2 on CRACK500.
- Licences: no data set image is in this folder. DeepCrack is for non-commercial research and education,
  CrackForest for non-commercial research; the CRACK500 crops' copy (guoguolord/CrackDataset) has no
  licence file, and the CRACK500 authors' repository (fyangneil/pavement-crack-detection @ 956083b) asks
  users to cite the corresponding papers. The two charts show only scores.

## Reproduce

From the repository root, with the scanner's virtual environment (`scripts/scripts/venv`, see
[scripts/scripts/requirements.txt](../../../scripts/scripts/requirements.txt)) and git:

```bash
# 1. the three data sets and the two public repositories, pinned (about 700 MB)
mkdir -p /tmp/forensics && cd /tmp/forensics
curl -L -o DeepCrack.zip https://raw.githubusercontent.com/yhlleo/DeepCrack/8202a60701068645c883ed68b95fd3f30914d90c/dataset/DeepCrack.zip
sha256sum DeepCrack.zip   # ec3fc2bee3b71c2cc3c74739cbc51c97b77f78193d08ce3dda0e16d7d41bf585
unzip -q DeepCrack.zip -d DeepCrack
git clone --filter=blob:none --sparse https://github.com/guoguolord/CrackDataset
git -C CrackDataset sparse-checkout set crack500 && git -C CrackDataset checkout -q e19d7110af25c79ecd0e137cfa1ad3a858a66c8d
git clone https://github.com/cuilimeng/CrackForest-dataset && git -C CrackForest-dataset checkout -q ed57c2d96754e6c7d105805cd29aeeb3a799f267
git clone https://github.com/konskyrt/Concrete-Crack-Detection-Segmentation
git -C Concrete-Crack-Detection-Segmentation checkout -q f83722b0123faf41ae950814513149082f7ef055
git clone --mirror https://github.com/yhlleo/DeepSegmentor DeepSegmentor.git   # history up to 57164e6808019d1ec27100cc69e1b71ea2de8368; later commits only add history
git -C DeepSegmentor.git for-each-ref --format='%(refname)' refs/pull | xargs -r -n1 git -C DeepSegmentor.git update-ref -d
cd -

# 2. every number and chart in this folder, one command (the first run does all model runs on the
#    CPU, under an hour here on 4 cores; --work keeps them, so later runs take about 1.5 minutes)
cd scripts/scripts
./venv/bin/python crack_training_forensics.py \
    --deepcrack /tmp/forensics/DeepCrack --crack500 /tmp/forensics/CrackDataset/crack500 \
    --cfd /tmp/forensics/CrackForest-dataset \
    --konskyrt /tmp/forensics/Concrete-Crack-Detection-Segmentation \
    --deepsegmentor /tmp/forensics/DeepSegmentor.git \
    --work /tmp/forensics/cache --out ../../docs/evidence/2026-12-05-deepcrack-training

# 3. unit tests (numpy only; the torch, OpenCV and SciPy parts are skipped when those are missing)
python -m pytest tests/test_crack_training_forensics.py -q
```

The script downloads nothing and searches the history of the repository it lives in (`--repo` to
search others; this run searched the working clone and a mirror of its GitHub remote with all
branches). The two public repositories may get new commits; the heads used here are in metrics.json
(`records.*.head`, `sources`), and `records.*.commits` says how many commits were searched. Only
branch history was searched in DeepSegmentor (its pull-request refs were removed, as above).

This run: Linux x86-64, Intel Xeon 2.30 GHz, 4 threads; Python 3.11.18, PyTorch 2.10.0, NumPy 2.4.2,
OpenCV 4.13.0, SciPy 1.17.0, Matplotlib 3.11.2 (`environment` in metrics.json). The script reuses
`crack_accuracy.py` and the scanner's network code unchanged.

## Files

| File | What it is |
| --- | --- |
| [metrics.json](metrics.json) | every number of this page and more: the file's layout and pickle opcodes, version rules, search results, settings, pinned sources and library versions |
| [checkpoint_tensors.csv](checkpoint_tensors.csv) | the 84 tensors: name, kind, shape, dtype, summary statistics, which network uses them |
| [training_records_search.csv](training_records_search.csv) | record-like paths, the files with the weights' bytes, and every search term with its first and last commit, overall and per file |
| [deepsegmentor_training_code_history.csv](deepsegmentor_training_code_history.csv) | DeepSegmentor's DeepCrack training setup at each of 58 commits, with the predicted BatchNorm scale |
| [steps_arithmetic.csv](steps_arithmetic.csv) | every data set and batch size: batches per epoch, epochs for 150000, what a 90-epoch run would save |
| [gap_summary.csv](gap_summary.csv), [gap_tests.csv](gap_tests.csv), [gap_per_image.csv](gap_per_image.csv) | experiment 1: pooled and per-image scores, tests, one row per photo and configuration |
| [bn_fingerprint_summary.csv](bn_fingerprint_summary.csv), [bn_fingerprint_layers.csv](bn_fingerprint_layers.csv) | experiment 2: one row per candidate, and per candidate and layer |
| [gap_f1_per_image.png](gap_f1_per_image.png), [bn_fingerprint.png](bn_fingerprint.png) | the two charts |
| [independent_recheck.csv](independent_recheck.csv), [independent_recheck/](independent_recheck/) | the second implementation's results and scripts (see Independent re-check) |
| [scripts/scripts/crack_training_forensics.py](../../../scripts/scripts/crack_training_forensics.py) | the script (one command, see Reproduce) |
| [scripts/scripts/tests/test_crack_training_forensics.py](../../../scripts/scripts/tests/test_crack_training_forensics.py) | its unit tests |
