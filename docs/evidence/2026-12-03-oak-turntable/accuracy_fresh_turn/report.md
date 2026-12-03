# 3D model accuracy

Model: 250,643 vertices, 486,292 triangles, 90.6 x 90.1 x 116.3 mm (length x width x height).

## Summary

| Measure | Value |
| --- | --- |
| Surface error, median over views (median distance of depth points to the model) | **2.6 mm** |
| Surface error, 95th percentile (median over views) | 11.23 mm |
| Depth points within 5 mm of the model (median over views) | 78.8 % |
| Silhouette IoU, mean over views | **0.84** |
| Depth camera noise on the artifact (per-pixel std, 8 frames) | 0.57 mm |

## Size: model vs OAK-D depth measurement of this turn

| | Model | Reference | Error |
| --- | --- | --- | --- |
| length | 90.6 mm | 91.3 mm | -0.7 mm (-0.8 %) |
| width | 90.1 mm | 86.7 mm | +3.4 mm (+3.9 %) |
| height | 116.3 mm | 109.7 mm | +6.6 mm (+6.0 %) |

## Size: model vs ruler

| | Model | Reference | Error |
| --- | --- | --- | --- |
| length | 90.6 mm | 84.0 mm | +6.6 mm (+7.9 %) |
| width | 90.1 mm | 84.0 mm | +6.1 mm (+7.3 %) |
| height | 116.3 mm | 99.0 mm | +17.3 mm (+17.5 %) |

## Per view

| View | Angle | Distance | Depth points | Median | Mean | p95 | RMS | <=2 mm | <=5 mm | IoU |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 0 deg | 23.7 cm | 18433 | 2.76 | 3.38 | 9.07 | 4.35 | 38.3 % | 78.0 % | 0.892 |
| 2 | 60 deg | 23.7 cm | 17663 | 2.43 | 3.33 | 10.82 | 4.56 | 41.9 % | 81.5 % | 0.885 |
| 3 | 120 deg | 23.4 cm | 17910 | 2.32 | 3.46 | 11.64 | 4.9 | 43.7 % | 79.7 % | 0.873 |
| 4 | 180 deg | 23.6 cm | 18302 | 2.68 | 3.76 | 11.87 | 5.29 | 38.1 % | 77.3 % | 0.818 |
| 5 | 240 deg | 24.1 cm | 18923 | 2.53 | 3.41 | 10.0 | 4.82 | 41.1 % | 80.6 % | 0.774 |
| 6 | 300 deg | 24.4 cm | 21275 | 3.05 | 4.29 | 14.33 | 6.18 | 33.3 % | 73.0 % | 0.796 |

Overlays: [view 1](overlay_view_0.jpg), [view 2](overlay_view_1.jpg), [view 3](overlay_view_2.jpg), [view 4](overlay_view_3.jpg), [view 5](overlay_view_4.jpg), [view 6](overlay_view_5.jpg)
