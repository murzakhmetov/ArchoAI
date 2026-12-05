# Evidence: accuracy of the crack-outlining AI (DeepCrack) on hand-labelled crack photos (2026-12-05)

**Кратко по-русски.** ИИ, который обводит трещины (DeepCrack), проверен тем же кодом, которым его
запускает сканер (`turntable_scan.py`: фото 512 × 512, порог 90 из 255), на открытых наборах фото
трещин, где каждый пиксель трещины размечен вручную. **DeepCrack, 237 тестовых фото (бетон, асфальт, стены):
F1 = 0.8530** (точность 0.8640, полнота
0.8422, IoU 0.7437); если допустить сдвиг на 2 пикселя,
F1 = 0.9373. **CrackForest, 118 фото асфальта: F1 = 0.5471**
(с допуском 2 пикселя 0.7697). «Accuracy» по пикселям
(0.9874) почти ничего не значит: модель, которая не отмечает ничего,
получила бы 0.9567, потому что трещины занимают мало пикселей. Одно фото
обрабатывается за 0.5983 с на этом компьютере; на Raspberry Pi 5 время здесь не
измерялось. **Ограничения:** это трещины в бетоне, асфальте и стенах, а не в керамике; размеченных фото
трещин на керамике у нас нет, поэтому точность на артефактах неизвестна (на нашем сосуде модель
отмечает участки у края силуэта и горлышка). Файл весов побайтно совпадает с публичным файлом из
github.com/konskyrt/Concrete-Crack-Detection-Segmentation (январь 2025), где не сказано, на каких
данных он обучен, поэтому нельзя исключить, что часть тестовых фото была в обучении; надпись на сайте «Custom Crack500 · 90 epochs» по файлам проекта проверить нельзя.
Тестовую часть Crack500 отсюда скачать не удалось (она лежит только на Google Drive, OneDrive и
Baidu). Все числа воспроизводятся одной командой (раздел «Reproduce»).

In one sentence: on the 237 test photos of the DeepCrack benchmark the cracks outlined by the
scanner's crack step match the hand-drawn cracks with **F1 0.8530** (precision
0.8640, recall 0.8422), on 118 CrackForest asphalt
photos with **F1 0.5471** (0.7697 when a 2-pixel offset
is allowed); these are concrete, asphalt and wall photos, so how well it works on ceramics is not
measured, and as the weights' training data is not stated, it cannot be ruled out that some of these
photos were seen in training.

## Results

Everything below is the scanner's own crack step (turntable scanner, input 512 × 512, a pixel is
crack when the 8-bit crack map is ≥ 90, i.e. probability ≥ 0.3529),
compared pixel by pixel with the hand-drawn crack masks. "Pooled" means the pixel counts of all
photos of a set are added up first (the usual way); the per-image means are further down.

**Strict** (an outlined pixel counts only if it lies on a hand-drawn crack pixel):

| Set (photos) | Precision | Recall | **F1 (Dice)** | IoU | Pixel accuracy | Pixel accuracy of a model that marks nothing |
| --- | --- | --- | --- | --- | --- | --- |
| DeepCrack test (237) | 0.8640 | 0.8422 | **0.8530** | 0.7437 | 0.9874 | 0.9567 |
| CrackForest CFD (118) | 0.6713 | 0.4617 | **0.5471** | 0.3766 | 0.9876 | 0.9838 |

Pixel accuracy is inflated: cracks are only 0.0433 (DeepCrack) and
0.0162 (CrackForest) of all pixels, so marking nothing at all already scores
0.9567 and 0.9838. Use F1 and IoU.

**With a 2-pixel tolerance** (a common allowance for thin cracks whose hand-drawn edges are uncertain):

| Set | Precision | Recall | **F1** | IoU from F1 | Pixel accuracy |
| --- | --- | --- | --- | --- | --- |
| DeepCrack test | 0.9489 | 0.9259 | **0.9373** | 0.8819 | 0.9946 |
| CrackForest CFD | 0.8713 | 0.6893 | **0.7697** | 0.6256 | 0.9935 |

**Threshold sweep** (how crack-detection papers report: ODS = best pooled F1 with one threshold
for the whole set, OIS = mean of each photo's own best F1; threshold t on the 8-bit map, crack = map ≥ t):

| Set | F1 at the scanner's threshold 90 | **ODS F1** (best threshold t) | Precision / recall at that t | OIS F1 | ODS F1, 2 px (t) | OIS F1, 2 px |
| --- | --- | --- | --- | --- | --- | --- |
| DeepCrack test | 0.8530 | **0.8532** (t = 84) | 0.8548 / 0.8516 | 0.8462 | 0.9375 (t = 82) | 0.9474 |
| CrackForest CFD | 0.5471 | **0.6052** (t = 48) | 0.5602 / 0.6579 | 0.6196 | 0.8171 (t = 42) | 0.8374 |

The scanner's threshold 90 is almost the best one for DeepCrack (best t = 84); on
CrackForest a lower threshold (t = 48) would find more of the thin cracks.
Every threshold is in [threshold_sweep_deepcrack.csv](threshold_sweep_deepcrack.csv) and
[threshold_sweep_cfd.csv](threshold_sweep_cfd.csv) (values rounded to 4 digits; the best threshold
above is taken before rounding).

**Per-image means** (each photo's own score, then the mean; precision only over photos where
something was outlined: 237 of 237 and 118 of 118):

| Set | Precision | Recall | F1 | IoU | Pixel accuracy | F1, 2 px |
| --- | --- | --- | --- | --- | --- | --- |
| DeepCrack test | 0.8201 | 0.8455 | 0.8213 | 0.7095 | 0.9874 | 0.9299 |
| CrackForest CFD | 0.6794 | 0.4770 | 0.5400 | 0.3902 | 0.9876 | 0.7721 |

Every photo's numbers: [per_image_deepcrack.csv](per_image_deepcrack.csv),
[per_image_cfd.csv](per_image_cfd.csv). All of the above (rounded to 4 digits) with the pixel counts
behind them: [metrics.json](metrics.json).

### Example pictures

Chosen by a fixed rule, not by hand: the photo with the lowest F1 and those at the 10th, 50th and
90th percentile of per-image F1. Colours of the comparison panel: green = outlined and hand-drawn
(hit), red = outlined but not hand-drawn (false alarm), blue = hand-drawn but not outlined (missed).

DeepCrack test (photo | hand-drawn ground truth | AI, as the scanner outlines it | comparison;
the DeepCrack licence allows non-commercial research and educational use):

| Position by per-image F1 | Photo | F1 of this photo | Picture |
| --- | --- | --- | --- |
| lowest F1 | IMG24-2.jpg | 0.4288 | [![DeepCrack example IMG24-2.jpg](example_deepcrack_worst_IMG24-2.jpg)](example_deepcrack_worst_IMG24-2.jpg) |
| 10th percentile | 11267-1.jpg | 0.6936 | [![DeepCrack example 11267-1.jpg](example_deepcrack_p10_11267-1.jpg)](example_deepcrack_p10_11267-1.jpg) |
| median | 11142-1.jpg | 0.8432 | [![DeepCrack example 11142-1.jpg](example_deepcrack_median_11142-1.jpg)](example_deepcrack_median_11142-1.jpg) |
| 90th percentile | 11286-1.jpg | 0.9297 | [![DeepCrack example 11286-1.jpg](example_deepcrack_p90_11286-1.jpg)](example_deepcrack_p90_11286-1.jpg) |

CrackForest (only the AI's output and the comparison: the CrackForest licence is "non-commercial
research purposes only", so its photos and masks are not copied here; open the photo of the same
number in the [CrackForest repository](https://github.com/cuilimeng/CrackForest-dataset/tree/master/image)):

| Position by per-image F1 | Photo | F1 of this photo | Picture |
| --- | --- | --- | --- |
| lowest F1 | 042.jpg | 0.0074 | [![CrackForest example 042.jpg](example_cfd_worst_042.jpg)](example_cfd_worst_042.jpg) |
| 10th percentile | 060.jpg | 0.2656 | [![CrackForest example 060.jpg](example_cfd_p10_060.jpg)](example_cfd_p10_060.jpg) |
| median | 092.jpg | 0.5693 | [![CrackForest example 092.jpg](example_cfd_median_092.jpg)](example_cfd_median_092.jpg) |
| 90th percentile | 065.jpg | 0.7469 | [![CrackForest example 065.jpg](example_cfd_p90_065.jpg)](example_cfd_p90_065.jpg) |

## How the scanner runs the model (the path that was measured)

The evaluation imports the repository's own code and calls it the way the turntable scanner does;
the network is not re-implemented.

| Step | What happens | Code |
| --- | --- | --- |
| Input photo | View 0 of the turntable scan, background flattened, cropped to a square around the artifact, JPEG quality 93 | [scan_views.py:90](../../../scripts/scripts/scan_views.py#L90), [:105](../../../scripts/scripts/scan_views.py#L105), [depth_scan.py:453](../../../scripts/scripts/depth_scan.py#L453) |
| Caller | `analyze_cracks_with_ml(views.crack_input, real_size=…, size=scan_views.CRACK_SIZE)` when the OAK-D measured the size | [turntable_scan.py:347-351](../../../scripts/scripts/turntable_scan.py#L347-L351) |
| Network input size | `CRACK_SIZE = (512, 512)` | [scan_views.py:17](../../../scripts/scripts/scan_views.py#L17) |
| Model | `Parameters()` with `gpu_ids = []`, `create_model()` with `pretrained_net_G.pth` | [withbutton.py:60-62](../../../scripts/scripts/withbutton.py#L60-L62), [inference_utils.py:202-212](../../../scripts/scripts/util/inference_utils.py#L202-L212) |
| Decoding, colour order | `cv2.imdecode` (BGR), then BGR → RGB | [inference_utils.py:188-193](../../../scripts/scripts/util/inference_utils.py#L188-L193) |
| Resizing | to 512 × 512 with bicubic interpolation; the aspect ratio is not kept | [inference_utils.py:195-197](../../../scripts/scripts/util/inference_utils.py#L195-L197) |
| Normalisation | `ToTensor()` (0…1), `Normalize(0.5, 0.5)` → −1…1 | [inference_utils.py:184](../../../scripts/scripts/util/inference_utils.py#L184), [:199](../../../scripts/scripts/util/inference_utils.py#L199) |
| Outputs used | DeepCrack returns five side outputs and a fused one; only the fused output is used | [deepcrack_networks.py:55-80](../../../scripts/scripts/util/models/deepcrack_networks.py#L55-L80), [deepcrack_model.py:87](../../../scripts/scripts/util/models/deepcrack_model.py#L87) |
| Activation | sigmoid, stored as (p − 0.5) / 0.5, then turned into an 8-bit map: floor(255 · p) | [deepcrack_model.py:87](../../../scripts/scripts/util/models/deepcrack_model.py#L87), [inference_utils.py:165-177](../../../scripts/scripts/util/inference_utils.py#L165-L177) |
| **Threshold** | `mask[mask < 90] = 0; mask[mask >= 90] = 255`: crack when the 8-bit map ≥ 90, i.e. p ≥ 90/255 = 0.3529 | [inference_utils.py:245-247](../../../scripts/scripts/util/inference_utils.py#L245-L247) |
| What is drawn | the outer contours of that mask, green, 1 px, on the 512 × 512 photo; one crack is measured (length, width) from Canny edges of the map | [inference_utils.py:248-254](../../../scripts/scripts/util/inference_utils.py#L248-L254) |
| Stored picture | RGB → BGR, JPEG quality 92 | [withbutton.py:108-110](../../../scripts/scripts/withbutton.py#L108-L110) |

`crack_accuracy.py` reads the threshold out of `inference_utils.py` itself (it stops with an error if
that code changes) and takes the size from `scan_views.CRACK_SIZE`. For each benchmark photo it
calls `inference()` and takes the 8-bit map that `inference()` thresholds (so float rounding cannot
change a decision); the map is brought back to the photo's own pixel grid by pixel centres: every
photo pixel takes the map pixel under its centre (the same geometry as the bicubic resize on the way
in), so every hand-labelled pixel gets the decision the scanner made at that place. OpenCV's plain
`INTER_NEAREST` is not used for this: it reads every photo pixel from up to one map pixel above and
to the left of the one under its centre, which moves the outlined cracks about half a photo pixel
down and to the right; on cracks one or two pixels wide that would cost F1 even for a perfect map
(unit test `test_a_perfect_map_scores_f1_one`).
The probability itself is saved too (see Reproduce).

**The other callers use 256 × 256**: the button scanner [withbutton.py:339](../../../scripts/scripts/withbutton.py#L339)
and the turntable scanner when the OAK-D gave no size [turntable_scan.py:351](../../../scripts/scripts/turntable_scan.py#L351)
call `analyze_cracks_with_ml()` without `size`, whose default is (256, 256)
([withbutton.py:101](../../../scripts/scripts/withbutton.py#L101)); the manual scanner
([withbutton_manual.py:328](../../../scripts/scripts/withbutton_manual.py#L328), which calls `inference()` at
[:101](../../../scripts/scripts/withbutton_manual.py#L101)) and the web UI's API
[main.py:131](../../../scripts/scripts/main.py#L131) call `inference()` without `size`, whose default is
also (256, 256) ([inference_utils.py:227](../../../scripts/scripts/util/inference_utils.py#L227)).
Everything else is the same. Measured the same way:

| Run | Set | Precision | Recall | F1 | IoU | F1, 2 px | ODS F1 (t) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| other callers, 256 × 256 | DeepCrack test | 0.8623 | 0.7853 | 0.8220 | 0.6978 | 0.9200 | 0.8269 (72) |
| other callers, 256 × 256 | CrackForest CFD | 0.7029 | 0.3923 | 0.5035 | 0.3365 | 0.7155 | 0.5931 (52) |
| diagnostic only: BatchNorm loaded, 512 × 512 | DeepCrack test | 0.8671 | 0.4356 | 0.5799 | 0.4084 | 0.7160 | 0.6928 (32) |
| diagnostic only: BatchNorm loaded, 512 × 512 | CrackForest CFD | 0.8554 | 0.0702 | 0.1298 | 0.0694 | 0.2199 | 0.4170 (8) |

**What the BatchNorm row is about.** The weights file holds 84 tensors, among them
BatchNorm layers (65 tensors: weight, bias, running mean and variance and a counter for
each of 13 layers), so it was trained with BatchNorm. The scanner builds the network with
`norm = 'instance'` ([main.py:37](../../../scripts/scripts/main.py#L37)), i.e. InstanceNorm without
learned parameters ([networks.py:22-23](../../../scripts/scripts/util/models/networks.py#L22-L23)), and
`create_model()` loads with `strict=False`, so only the 19 convolution tensors are used
and the BatchNorm tensors are skipped without a warning. Loading them (the diagnostic rows; no caller
does this) scores much lower on both sets, so skipping them costs no accuracy here, but the network
that runs is not exactly the network that was trained. The numbers in Results are for the network
exactly as the scanner runs it.
Per-photo files of these runs: [other_runs/](other_runs).

## How each number is computed

All metrics are for the crack class. Strict counts: TP = outlined and hand-drawn, FP = outlined
only, FN = hand-drawn only, TN = neither.

- Precision = TP / (TP + FP), recall = TP / (TP + FN), F1 = 2·TP / (2·TP + FP + FN) (= Dice),
  IoU = TP / (TP + FP + FN), pixel accuracy = (TP + TN) / all pixels.
- 2-pixel tolerance: an outlined pixel is correct when a hand-drawn crack pixel lies within a
  Euclidean distance of 2 pixels (a 13-pixel disk around it); a hand-drawn pixel is found when an
  outlined pixel lies within 2 pixels. Precision = correct outlined / outlined, recall = found /
  hand-drawn, F1 = 2PR / (P + R), "IoU from F1" = F1 / (2 − F1) (for strict counts this is exactly
  the IoU), pixel accuracy = 1 − (wrong outlined + not found) / all pixels.
- Alignment: the 512 × 512 map is compared with the ground truth on the photo's own pixel grid;
  each photo pixel takes the map pixel under its centre (pixel-centre-aligned nearest neighbour).
- Pooled ("dataset level"): the counts of all photos are added, then the ratios are taken.
  Per-image mean: the ratios of each photo, then the mean.
- Threshold sweep: every level t = 1…255 of the 8-bit map (crack = map ≥ t; the scanner uses 90).
  ODS = the best pooled F1 over t (the lowest t if several are equal), OIS = the mean over the
  photos of each photo's best F1. The counts at every t come from per-photo histograms of the map;
  for every photo the tool checks that the histogram counts at t = 90 equal a direct count.
- Ground truth: DeepCrack masks are black/white PNGs (crack = value > 127). CrackForest stores a
  label map per photo (`groundTruth/*.mat`, field `Segmentation`) whose values the dataset does not
  explain; in all 118 maps 1 is the background and 2 the crack network, 4 (5 maps) marks small
  separate crack pieces and 3 (22 maps) is almost entirely wide areas enclosed by crack loops. So
  labels 2 and 4 count as crack. With label 2 only: F1 0.5486; with 2, 3 and 4:
  F1 0.4449 (metrics.json, `label_sensitivity`).
- The functions are covered by unit tests on tiny masks with hand-worked answers:
  [test_crack_accuracy.py](../../../scripts/scripts/tests/test_crack_accuracy.py).

## Datasets

| Set | Used here | Photos | Exact source | Checksum | Licence | In the weights' training data? |
| --- | --- | --- | --- | --- | --- | --- |
| DeepCrack (Liu et al., Neurocomputing 2019), test split | yes | 237 photos (544 × 384 or 384 × 544) + 237 masks | [DeepCrack.zip](https://raw.githubusercontent.com/yhlleo/DeepCrack/8202a60701068645c883ed68b95fd3f30914d90c/dataset/DeepCrack.zip) of [yhlleo/DeepCrack](https://github.com/yhlleo/DeepCrack) at commit 8202a60, folders `test_img/`, `test_lab/` | zip: 67,708,808 bytes, sha256 `ec3fc2bee3b71c2cc3c74739cbc51c97b77f78193d08ce3dda0e16d7d41bf585`; every file used: [inputs_deepcrack.sha256](inputs_deepcrack.sha256) | no licence file; README: use restricted to non-commercial research and educational purposes | unknown (see Weights) |
| CrackForest CFD (Shi et al., IEEE T-ITS 2016) | yes | 118 photos (480 × 320) with a `.mat` label map | [cuilimeng/CrackForest-dataset](https://github.com/cuilimeng/CrackForest-dataset) at commit `ed57c2d96754e6c7d105805cd29aeeb3a799f267` (`git clone`), `image/` + `groundTruth/` | `git archive --format=tar --prefix=CrackForest-dataset/ ed57c2d` (git 2.43.0): 11,540,480 bytes, sha256 `8961d28a91eceb37117851a67dcaab86643143ee717e616265812ee2be16c79a`; every file used: [inputs_cfd.sha256](inputs_cfd.sha256) | README: "made available for non-commercial research purposes only" | unknown |
| CRACK500 test split (1124 crops of 640 × 360) | **no** | – | only on Google Drive, OneDrive and Baidu (links in [fyangneil/pavement-crack-detection](https://github.com/fyangneil/pavement-crack-detection)); these hosts are blocked from the computer that made this evaluation (HTTPS tunnel refused, 403). No GitHub copy of the test split was found: [guoguolord/CrackDataset](https://github.com/guoguolord/CrackDataset) has 1517 + 379 = 1896 CRACK500 crops in train/val folders only | – | – | the team says it trained on a custom Crack500 variant |
| CrackTree260, CRKWH100, CrackLS315 | **no** | – | only on OneDrive and Baidu Pan (links in [qinnzou/DeepCrack](https://github.com/qinnzou/DeepCrack)), both blocked from here | – | – | – |

CRACK500 is the set closest to what the team says the model was trained on, so it is the most
important missing check. The tool runs it with one command once the files are downloaded:
`crack_accuracy.py --dataset folder --images CRACK500/testcrop --mask-suffix _mask.png --name crack500 --out <this folder>`.

## Weights: checksum and origin

| | |
| --- | --- |
| File | [scripts/scripts/pretrained_net_G.pth](../../../scripts/scripts/pretrained_net_G.pth), 58927272 bytes |
| sha256 | `b50786e07e87c836513016ee9af6423e048e6a84c29dc8605f697d8d485f24ba` |
| git blob | `78053f63ce05e4fb867c17ba16026d53c0196b60`; first committed 2026-06-18 (aa75c41, "Upload whole project to GitHub") as `scripts/pretrained_net_G.pth`, moved on 2026-11-08 (28e14f5, "FINAL VERSION") |
| Same file in public | byte-identical (same sha256, same git blob) to `pretrained_net_G.pth` of [konskyrt/Concrete-Crack-Detection-Segmentation](https://github.com/konskyrt/Concrete-Crack-Detection-Segmentation), added there on 2025-01-29 (commit [0063be8](https://github.com/konskyrt/Concrete-Crack-Detection-Segmentation/commit/0063be8447e4d0884ebf651c71f5af4d14eb606b), "Added the pretrained model"). The DeepCrack network and model code (`util/models/deepcrack_networks.py`, `deepcrack_model.py`, `base_model.py`), `cv2_utils.py` and most of `web-deepcrack/` are byte-identical to files there too, and `main.py` and `util/inference_utils.py` are edited versions of files there (for example the same `Parameters` with `norm = 'instance'`). That repository has no licence file; its README says its author "has the legal right to be referenced if parts of the repo or the full repository is used in other systems or applications". |
| Training data | not stated in that repository (its README links a 227 × 227 crack/no-crack classification set, which has no crack masks). This repository has no training script, log or data for DeepCrack. The website says "Custom Crack500 · 90 epochs" ([docs/index.html:320](../../index.html#L320)); that cannot be confirmed from the files. |
| Original DeepCrack release | the authors' pretrained model ([yhlleo/DeepSegmentor](https://github.com/yhlleo/DeepSegmentor); its training script uses BatchNorm and the DeepCrack dataset) is only on Google Drive and Baidu, blocked from here, so it could not be compared with this file. |

What this means for the test sets: if these weights were trained on the DeepCrack training photos,
the DeepCrack result is an in-domain result (same kind of photos, different images), not a
cross-dataset one; nothing in the files says which, and the same is unknown for CrackForest. Unless
the team can show its own training run, the accurate description is "DeepCrack with the pretrained
weights of konskyrt/Concrete-Crack-Detection-Segmentation (training data not stated)".

## Timing

| | Median | Fastest | Slowest |
| --- | --- | --- | --- |
| Whole `inference()` call (decode, resize, network, mask, outlines), 512 × 512 | **0.5983 s** | 0.5596 s | 0.8406 s |
| Network only | 0.6264 s | 0.5321 s | 0.7969 s |

20 runs after 3 warm-up runs on the team's crack photo
([crack_input.jpg](../2026-12-03-oak-turntable/scan_pot/crack_input.jpg)); CPU: Intel(R) Xeon(R) Processor @ 2.30GHz,
4 logical CPUs, 4 torch threads, torch 2.10.0+cu128, Python 3.11.18, no GPU. The two rows are
separate loops, one after the other, on a shared cloud CPU: the spread of each (fastest to slowest)
is wider than the gap between the two medians, so that gap is noise. During the
benchmark runs the mean was 0.6562 s (DeepCrack) and 0.6708 s
(CrackForest) per photo. **Raspberry Pi 5: not measured here.** The scan logs
([scan4_pot_191s.log](../2026-12-03-oak-turntable/logs/scan4_pot_191s.log), lines 28–30) show the crack
step ran but give no time for it (it runs while Tripo builds the 3D model); the only Pi figure is
the code comment "3.5 s on the Pi 5" next to `CRACK_SIZE` ([scan_views.py:17](../../../scripts/scripts/scan_views.py#L17)).

## The team's own artifact (no ground truth)

The same crack step on the photos of the 2026-12-03 turntable scan of the glazed vessel. There is
**no ground truth** for these photos, so there is no accuracy here: the table only says how much
is marked. No cracks are visible on this vessel, so the marks are most likely false alarms: they
sit on the edge of the silhouette, at the neck and on glaze highlights.

| Photo | Goes to DeepCrack in the scanner? | Marked area (% of the 512 × 512 picture) | Marked regions | Highest crack probability | Picture (left: stored output, right: crack probability, bright = high) |
| --- | --- | --- | --- | --- | --- |
| [crack_input.jpg](../2026-12-03-oak-turntable/scan_pot/crack_input.jpg) | yes (view 0, background flattened) | 0.3010 | 17 | 0.7601 | [artifact_crack_input.jpg](artifact_crack_input.jpg) |
| [angle_000.jpg](../2026-12-03-oak-turntable/scan_pot/photos/angle_000.jpg) | no (shown for comparison, with table and room) | 0.1640 | 29 | 0.6228 | [artifact_angle_000.jpg](artifact_angle_000.jpg) |
| [angle_060.jpg](../2026-12-03-oak-turntable/scan_pot/photos/angle_060.jpg) | no | 0.2102 | 32 | 0.6549 | [artifact_angle_060.jpg](artifact_angle_060.jpg) |
| [angle_120.jpg](../2026-12-03-oak-turntable/scan_pot/photos/angle_120.jpg) | no | 0.1778 | 43 | 0.6362 | [artifact_angle_120.jpg](artifact_angle_120.jpg) |
| [angle_180.jpg](../2026-12-03-oak-turntable/scan_pot/photos/angle_180.jpg) | no | 0.1488 | 31 | 0.5870 | [artifact_angle_180.jpg](artifact_angle_180.jpg) |
| [angle_240.jpg](../2026-12-03-oak-turntable/scan_pot/photos/angle_240.jpg) | no | 0.1488 | 26 | 0.6016 | [artifact_angle_240.jpg](artifact_angle_240.jpg) |
| [angle_300.jpg](../2026-12-03-oak-turntable/scan_pot/photos/angle_300.jpg) | no | 0.0946 | 32 | 0.6166 | [artifact_angle_300.jpg](artifact_angle_300.jpg) |

[![crack_input.jpg through the crack step](artifact_crack_input.jpg)](artifact_crack_input.jpg)

**Practically the same result as on the Raspberry Pi.** The picture the Pi stored during that scan
([crack_marked_deepcrack.jpg](../2026-12-03-oak-turntable/scan_pot/crack_marked_deepcrack.jpg)) and the one
made here from the same `crack_input.jpg` differ by 0.2264 on a
0–255 scale on average. Green pixels (crack outlines and the label line): 514 on the Pi,
514 here, overlap (IoU) 0.9470. The visible difference is the length written next to
the measured crack (56.9 mm on the Pi, 57.1 mm here), most likely from tiny numerical differences
between the two computers (different processors and library versions): [artifact_pi_vs_here.jpg](artifact_pi_vs_here.jpg) (left Pi, right here).

Two labels on the stored picture are easy to misread: "Crack percentage=0.52" is not a share of
cracked area but 2 × (highest crack probability) − 1 ([inference_utils.py:235](../../../scripts/scripts/util/inference_utils.py#L235),
[:159](../../../scripts/scripts/util/inference_utils.py#L159)); and the `crack_percentage` saved
with the artifact comes from Gemini's answer, not from DeepCrack
([withbutton.py:284](../../../scripts/scripts/withbutton.py#L284), [turntable_scan.py:245](../../../scripts/scripts/turntable_scan.py#L245)).

## Limitations

- **Not ceramics.** Both benchmarks are cracks in concrete, asphalt and walls. There are no labelled photos
  of cracked ceramics, so the accuracy on artifacts is not known. On the team's glazed vessel the
  model marks small areas at the silhouette, the neck and highlights: on ceramics, expect false alarms.
- **Unknown training data** (see Weights): it is not known which of the test photos are unseen in
  the way a held-out test requires; the DeepCrack result may be in-domain.
- **CRACK500 and the other sets were not reachable** from here (see Datasets).
- Benchmark photos are not square; like the scanner would, `inference()` stretches them to
  512 × 512. The scanner's own input is a square crop with a flattened background, which the
  benchmark photos do not have.
- **Only the outlined area is evaluated**, not the crack length and width in mm, the H/V category
  or the "Crack percentage" label that the stored picture also shows.
- Pixel accuracy is inflated by the background (see Results); F1 and IoU are the meaningful numbers.
- The CrackForest label meaning is read from the maps (see How each number is computed); the
  scores for the other choices are given.
- Timing was measured on a cloud CPU, not on the Raspberry Pi 5.

## Reproduce

From the repository root, with the scanner's virtual environment (`scripts/scripts/venv`, see
[scripts/scripts/requirements.txt](../../../scripts/scripts/requirements.txt)):

```bash
# 1. the two datasets (about 80 MB), pinned to the versions used here
mkdir -p /tmp/crackdata && cd /tmp/crackdata
curl -L -o DeepCrack.zip https://raw.githubusercontent.com/yhlleo/DeepCrack/8202a60701068645c883ed68b95fd3f30914d90c/dataset/DeepCrack.zip
sha256sum DeepCrack.zip   # ec3fc2bee3b71c2cc3c74739cbc51c97b77f78193d08ce3dda0e16d7d41bf585
unzip -q DeepCrack.zip 'test_img/*' 'test_lab/*' -d DeepCrack
git clone https://github.com/cuilimeng/CrackForest-dataset
git -C CrackForest-dataset checkout ed57c2d96754e6c7d105805cd29aeeb3a799f267
cd -

# 2. every number and picture in this folder (about 12 minutes on 4 CPU cores)
cd scripts/scripts
./venv/bin/python crack_accuracy.py --data-dir /tmp/crackdata \
    --out ../../docs/evidence/2026-12-05-deepcrack-metrics --preds /tmp/crack_preds

# 3. the unit tests of the metric functions (numpy only, under a second)
python -m pytest tests/test_crack_accuracy.py -q   # or: python -m unittest discover -s tests -p test_crack_accuracy.py
```

`--preds` saves, for every evaluated photo, the crack probability (`prob`, float32, 512 × 512), the
8-bit map the scanner thresholds (`score_u8`), that map at the photo's size (`score_u8_gt`) and the
ground truth (`gt`) as a compressed `.npz` (for the 256 × 256 and BatchNorm runs only the 8-bit
maps). From those maps anyone can recompute the metrics without
the model or torch: `python crack_accuracy.py --recompute /tmp/crack_preds/deepcrack --out /tmp/check`.
To check that your dataset files are the ones used here:
`cd /tmp/crackdata/DeepCrack && sha256sum -c <this folder>/inputs_deepcrack.sha256` (and the same
for `CrackForest-dataset` with `inputs_cfd.sha256`).

Run here: 2026-12-05, Python 3.11.18, numpy 2.4.2, torch 2.10.0+cu128 (CPU), OpenCV 4.13.0,
SciPy 1.17.0. Checks made on this run: the metrics recomputed from the saved maps with
`--recompute` (a Python without torch) are identical for all six runs; a separate check with its
own metric code (sharing no code with `crack_accuracy.py`) reproduced every strict, 2-pixel,
per-image and threshold-sweep number, ODS and OIS of all six runs from the saved maps and the
original ground-truth files; 20 photos drawn at random (10 per set) run through `inference()` again
gave bit-identical maps; the 27 unit tests pass with and without torch installed; and the existing
scanner tests still pass with the new test file added (`cd scripts/scripts && python -m pytest tests -q`:
322 passed, 459 subtests passed, 3 skipped because the Node.js tools for `glb_shrink` are not installed).

## Files

| File | What it is |
| --- | --- |
| [metrics.json](metrics.json) | every number of this page (and more: pixel counts, library versions, weights check) |
| [per_image_deepcrack.csv](per_image_deepcrack.csv), [per_image_cfd.csv](per_image_cfd.csv) | one row per photo: size, TP/FP/FN/TN, strict and 2-px scores, its best threshold, highest probability, seconds |
| [threshold_sweep_deepcrack.csv](threshold_sweep_deepcrack.csv), [threshold_sweep_cfd.csv](threshold_sweep_cfd.csv) | pooled scores at every threshold 1…255 |
| [inputs_deepcrack.sha256](inputs_deepcrack.sha256), [inputs_cfd.sha256](inputs_cfd.sha256) | sha256 of every photo and ground-truth file used |
| `example_*.jpg` | the example pictures above |
| `artifact_*.jpg` | the team's vessel through the crack step, and the Pi comparison |
| [other_runs/](other_runs) | per-photo and threshold CSVs of the 256 × 256 and BatchNorm runs |
| [scripts/scripts/crack_accuracy.py](../../../scripts/scripts/crack_accuracy.py) | the evaluator (one command, see Reproduce) |
| [scripts/scripts/tests/test_crack_accuracy.py](../../../scripts/scripts/tests/test_crack_accuracy.py) | its unit tests |
