# Evidence: OAK-D Lite turntable scan, 3D model accuracy and timing (2026-12-03)

**Кратко по-русски.** Скан на поворотном столе с OAK-D Lite: 6 фото по 13 МП + глубина, полный цикл
(фото, вырезание фона, размеры, трещины, Gemini, 3D-модель Tripo, сохранение на Pi и в облако)
занял **191 с** (требование: не больше 4 минут). Точность 3D-модели глиняного сосуда:
**форма совпадает с реальной поверхностью с медианной ошибкой 2,6–2,7 мм** (шум самой камеры
глубины 0,6–2 мм), **силуэты модели и фото совпадают на 84–87 %** (IoU). **Размер** по линейке
(99 мм высота, 84 мм диаметр): модель больше на **+7–8 % по диаметру и +17 % по высоте**; камера
глубины сама даёт 87–91 мм и 110–114 мм (повторяемость между двумя оборотами 2–4 %). Что это
значит и что осталось улучшить: см. «Size» ниже.

## Accuracy in percent / Точность в процентах

| Measure / Мера | Value / Значение | How it is computed / Как посчитано |
| --- | --- | --- |
| **Shape accuracy / точность формы** | **97.3 %** | 1 − median surface error / height: 1 − 2.65 mm / 99 mm |
| Depth points within 5 mm of the model / точек ближе 5 мм к модели | **79 %** | median over 6 views, both checks (78.5 % and 78.8 %) |
| Silhouette match (IoU) / совпадение силуэтов | **84–87 %** | fresh turn 84.0 %, the scan's own shots 86.5 % |
| Size accuracy, diameter vs ruler / точность размера, диаметр | **92 %** | model 90.6 mm, ruler 84 mm: +7.9 % |
| Size accuracy, height vs ruler / точность размера, высота | **82.5 %** | model 116.3 mm, ruler 99 mm: +17.5 % |

In one sentence: the **shape** of the model is about **97 %** accurate (2.6 mm median error on a
99 mm vessel), its **absolute size** **83–92 %** (too large, mostly in height, because the scale
comes from the depth camera's height measurement; see "Size").

Одной фразой: **форма** модели точна примерно на **97 %** (медианная ошибка 2,6 мм на сосуде
99 мм), **абсолютный размер** на **83–92 %**: модель больше, в основном по высоте, потому что
масштаб берётся из высоты, измеренной камерой глубины (см. «Size»).

## What was scanned

A glazed ceramic vessel (bottle shape) on the green turntable, camera about 24 cm away, looking
down 35°. Ruler measurement by hand: **height 99 mm, largest diameter 84 mm**.

| | |
| --- | --- |
| Scan log (191 s, all steps) | [logs/scan4_pot_191s.log](logs/scan4_pot_191s.log) |
| 6 angle photos as stored for the app (full-resolution crops) | [scan_pot/photos](scan_pot/photos) |
| Artifact outline found in each view (depth + colour) | [scan_pot/masks_6_views.jpg](scan_pot/masks_6_views.jpg) |
| Cut-outs sent to Tripo (transparent PNG) | [scan_pot/tripo_inputs](scan_pot/tripo_inputs) |
| Crack-marked photo (DeepCrack, 512 px, sizes in mm) | [scan_pot/crack_marked_deepcrack.jpg](scan_pot/crack_marked_deepcrack.jpg) |
| The 3D model as stored (Tripo, scaled to the measured height) | [scan_pot/model_tripo_real_scale.glb](scan_pot/model_tripo_real_scale.glb) |
| Raw data: photos (1600 px copies), depth maps (mm), intrinsics, gravity | [scan_pot/raw](scan_pot/raw) |

## Timing (requirement: whole scan within 4 minutes)

| Scan | Setting | Total | Log |
| --- | --- | --- | --- |
| 1, cup | Tripo standard geometry, detailed texture, 1.4 M faces (49 MB) | 366 s | [log](logs/scan1_cup_366s.log) |
| 2, cup | + parallel uploads, 500 k face limit (23 MB) | 271 s | [log](logs/scan2_cup_271s.log) |
| 3, cup | + standard texture, own autofocus (17 MB) | **218 s** | [log](logs/scan3_cup_218s.log) |
| 4, vessel | final code, English output (17.6 MB) | **191 s** | [log](logs/scan4_pot_191s.log) |

Before these, Tripo's Ultra geometry took about 13 minutes for one model. Scans 1–3 ran with the
Russian console output, scan 4 with the English one. Breakdown of scan 4: capture 23 s, cut-out
and measuring 21 s, Tripo (upload, generation, download) 134 s while DeepCrack, Gemini and the
photo uploads ran in parallel, saving 13 s.

## Accuracy of the 3D model

Tool: [`scripts/scripts/scan_accuracy.py`](../../../scripts/scripts/scan_accuracy.py). For every view
the OAK-D depth points of the real vessel are aligned to the model by rigid ICP (rotation and
translation only, **no scaling**), then the distance of each point to the model surface is measured;
the aligned model is projected into the photo and its outline compared with the vessel's outline.

Two independent checks:

* **Same shots** — the photos and depth maps the model was made from:
  [report](accuracy_same_shots/report.md), [metrics.json](accuracy_same_shots/metrics.json).
* **Fresh turn** — a new turn of the table after the scan (new depth, not used by Tripo):
  [report](accuracy_fresh_turn/report.md), [metrics.json](accuracy_fresh_turn/metrics.json). Its raw photos and depth maps: [accuracy_fresh_turn/raw](accuracy_fresh_turn/raw).

| | Same shots | Fresh turn |
| --- | --- | --- |
| Surface error, median (mm) | **2.71** | **2.60** |
| Surface error, 95th percentile (mm) | 8.8 | 11.2 |
| Depth points within 5 mm of the model | 78.5 % | 78.8 % |
| Silhouette IoU, mean of 6 views | **0.865** | **0.840** |
| Depth camera noise on the vessel (per-pixel std) | – | 0.57 mm |

Overlays (white = photo outline, magenta = 3D model, dots = depth points coloured by distance to the
model: green ≤ 2 mm, yellow ≤ 5 mm, red > 5 mm):

| | | |
| --- | --- | --- |
| ![](accuracy_fresh_turn/overlay_view_0.jpg) | ![](accuracy_fresh_turn/overlay_view_1.jpg) | ![](accuracy_fresh_turn/overlay_view_2.jpg) |
| ![](accuracy_fresh_turn/overlay_view_3.jpg) | ![](accuracy_fresh_turn/overlay_view_4.jpg) | ![](accuracy_fresh_turn/overlay_view_5.jpg) |

Red bands are mostly on the glossy white glaze stripes and the dark lower body, where the passive
stereo of the OAK-D Lite is least reliable (reflections, no texture); the 95th percentile includes
those points.

### Size

| | Ruler | OAK-D depth, scan turn | OAK-D depth, fresh turn | 3D model as stored |
| --- | --- | --- | --- | --- |
| Height | 99 mm | 114.2 mm | 109.7 mm | 116.3 mm (**+17.5 %**) |
| Largest diameter | 84 mm | 87.7 mm | 91.3 mm | 90.6 mm (**+7.9 %**) |
| Smallest diameter | 84 mm | 86.8 mm | 86.7 mm | 90.1 mm (+7.3 %) |
| Height / diameter | 1.18 | 1.30 | 1.20 | 1.28 |

* The model's **shape** is right to about 2.6 mm (surface error) and its outline matches the photos.
* The model's **scale** comes from the depth measurement of the height. At the time of the scan
  that measurement gave 116 mm; the measurement was improved afterwards (height above the
  turntable plane, outline placed at the turntable axis) and now gives 110–114 mm, still 11–15 %
  above the ruler. The two depth turns agree with each other within 2–4 %, and the Tripo model,
  made from the photos alone, has nearly the same height/diameter ratio as the depth (1.28), while
  the ruler numbers give 1.18. A second ruler or caliper measurement of the height (table to the
  top of the neck) would settle whether the remaining gap is in the depth camera or in the
  reference; with a known-size object the depth scale can then be calibrated.
* Re-run any time: `./venv/bin/python scan_accuracy.py --model scans/<scan>/model.glb --shots scans/<scan> --ruler L,W,H`
  (every OAK-D scan keeps its photos, depth and model in `scripts/scripts/scans/<scan id>/` on the Pi).

## Tests

| | Result | Log |
| --- | --- | --- |
| Scanner unit tests (depth, cut-out, measuring, focus, accuracy tool, Tripo, Gemini, storage, ...) | 279 passed | [log](logs/tests_scripts_unit.log) |
| Scanner end to end against the Pi server (fake camera / Tripo / Gemini, real DeepCrack, database, storage), incl. the OAK-D path, a late Tripo model, a busy Gemini | 7 passed | [log](logs/tests_scan_end_to_end.log) |
| Mobile app: analyzer + unit tests (incl. the size field) | 0 issues, 240 passed | [log](logs/tests_mobile_app.log) |
