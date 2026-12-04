# 3D model accuracy

Model: 250,643 vertices, 486,292 triangles, 90.6 x 90.1 x 116.3 mm (length x width x height).

## Summary

| Measure | Value |
| --- | --- |
| Surface error, median over views (median distance of depth points to the model) | **2.71 mm** |
| Surface error, 95th percentile (median over views) | 8.8 mm |
| Depth points within 5 mm of the model (median over views) | 78.5 % |
| Silhouette IoU, mean over views | **0.865** |
| Depth camera noise on the artifact (per-pixel std, 8 frames) | n/a mm |

## Size: model vs OAK-D depth measurement of this turn

| | Model | Reference | Error |
| --- | --- | --- | --- |
| length | 90.6 mm | 87.7 mm | +2.9 mm (+3.3 %) |
| width | 90.1 mm | 86.8 mm | +3.3 mm (+3.8 %) |
| height | 116.3 mm | 114.2 mm | +2.1 mm (+1.8 %) |

## Size: model vs ruler

| | Model | Reference | Error |
| --- | --- | --- | --- |
| length | 90.6 mm | 84.0 mm | +6.6 mm (+7.9 %) |
| width | 90.1 mm | 84.0 mm | +6.1 mm (+7.3 %) |
| height | 116.3 mm | 99.0 mm | +17.3 mm (+17.5 %) |

## Per view

| View | Angle | Distance | Depth points | Median | Mean | p95 | RMS | <=2 mm | <=5 mm | IoU |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 0 deg | 24.2 cm | 17227 | 2.81 | 4.13 | 15.76 | 6.07 | 38.4 % | 73.4 % | 0.918 |
| 2 | 60 deg | 23.9 cm | 15993 | 2.72 | 3.29 | 8.01 | 4.24 | 38.3 % | 79.5 % | 0.896 |
| 3 | 120 deg | 24.2 cm | 16766 | 2.66 | 3.3 | 9.48 | 4.29 | 39.7 % | 80.4 % | 0.895 |
| 4 | 180 deg | 24.7 cm | 15255 | 2.53 | 2.96 | 7.08 | 3.72 | 40.4 % | 83.3 % | 0.864 |
| 5 | 240 deg | 25.0 cm | 13711 | 3.03 | 3.77 | 11.96 | 5.05 | 33.1 % | 77.5 % | 0.794 |
| 6 | 300 deg | 24.9 cm | 15054 | 2.71 | 3.3 | 8.13 | 4.14 | 39.3 % | 76.7 % | 0.82 |

Overlays: [view 1](overlay_view_0.jpg), [view 2](overlay_view_1.jpg), [view 3](overlay_view_2.jpg), [view 4](overlay_view_3.jpg), [view 5](overlay_view_4.jpg), [view 6](overlay_view_5.jpg)
