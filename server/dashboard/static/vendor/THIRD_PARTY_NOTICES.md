# Third-party notices

`model-viewer.min.js` is the file `assets/model-viewer.min.js` of the Flutter package `model_viewer_plus`
1.10.0, copied byte for byte (SHA-256 `8367184a607fbe07a78b650c0d359e5ebbd96f7e2b22f95f761f559b63430386`).
It is the same file the ArchoAI mobile app ships for its 3D viewer. The licence notices inside the file are
kept as they are. It bundles:

| Component | Licence | Copyright |
| --- | --- | --- |
| `<model-viewer>` (the web component) | Apache License 2.0 | Google LLC |
| three.js | MIT | Three.js Authors |
| lit | BSD-3-Clause | Google LLC |
| fflate | MIT | Arjun Barrett |
| `model_viewer_plus` (the package that ships the file) | Apache License 2.0 | omchiii |

The dashboard uses it for uncompressed GLB models only (no Draco or KTX2), so it loads nothing from the
internet.
