# Third-party notices

These notices cover third-party dependencies, bundled model weights, and reference
implementations used across Alloy. Other Blender and Alloy components retain their own
notices, including those in [`release/license/`](release/license/) and [`NOTICE`](NOTICE).

## ComfyUI-MangaScreen (Manga Finish, Manga Panel, Manga Levels)

- Original author: ashukae
- Source: [ashukae/ComfyUI-MangaScreen](https://github.com/ashukae/ComfyUI-MangaScreen)
- License: MIT License
- Scope: Alloy's `CompositorNodeMangaFinish` and `CompositorNodeMangaPanel` (including the
  `Manga-Lite` pre-levels, 45-degree rotated halftone screentone, white-line cutout, and
  panel border/paper framing math and defaults) are adapted from `ComfyUI-MangaScreen`.

## Anime2Sketch line-art model weights

- Original author: Xiaoyu Xiang
- Source: [Mukosame/Anime2Sketch](https://github.com/Mukosame/Anime2Sketch)
- Original checkpoint (`netG.pth`) SHA-256:
  `ccabdcc3f5cf3c07cf65d58776acb21df7dfda825cdc70c9766a93fd62bfc488`.
- Packed binary: `release/datafiles/models/lineart/ink_lineart.bin` (BPPNN01
  per-channel INT8 weight pack, non-executable), SHA-256
  `2ef285d7c2fb3f47fd6de3096915cb67b383f6ec5000815acff36f5872789544`.
- License: MIT License. Alloy does not distribute PyTorch or `.pth` pickle files.

## ArtCraft subsystems and Dōri updater architecture

- ArtCraft (`storytold/filmcraft`, `storytold/texturecraft`, `storytold/materialcraft`,
  `storytold/craft-fonts`): MIT OR Apache-2.0. Adapted into `bpp-vse`, `bpp-paint`,
  `bpp-matgraph`, and `bpp-fonts` without upstream brand assets.
- Dōri (`triadwoozie/douri`): First-party reference for the `bpp-updater` staged
  multi-directory update architecture and `bpp-bridge` live-sync protocol.

## egui studio UI fonts

The studio host enables egui's default fonts through `epaint_default_fonts` (`0.38.0`).
The dependency supplies the unmodified
[Hack](https://docs.rs/crate/epaint_default_fonts/0.38.0/source/fonts/Hack-Regular.txt)
and [Ubuntu Light](https://docs.rs/crate/epaint_default_fonts/0.38.0/source/fonts/UFL.txt)
typefaces and an [MIT-licensed icon subset](https://docs.rs/crate/epaint_default_fonts/0.38.0/source/fonts/emoji-icon-font-mit-license.txt).
No ArtCraft or Craft Fonts assets are used for these UI labels.

## Neural Deformable Optimizer and pretrained weights

- Original authors: Jingyu Zhou, Chenyang Zhou, Junjie Cao, Miles Macklin, and
  Anka He Chen (Dalian University of Technology and NVIDIA).
- Source: [zhojyu/nedo](https://github.com/zhojyu/nedo);
  [paper](https://zhoujingyu.com/nedo.pdf). The Rust inference implementation
  follows the 113,574-parameter `LearnedOptimizer` architecture.
- Original checkpoint:
  [`checkpoints/2026-12-05.pt`](https://github.com/zhojyu/nedo/blob/ef77a7c9738d705e24c7d5644e4ef968ea6f485a/checkpoints/2026-12-05.pt),
  SHA-256 `2be06733c735120e89ad008b1a79e216290a3026db9b83d5cb6389e06b3c498f`.
  Alloy does not distribute or load the PyTorch checkpoint.
- Conversion:
  [`scripts/convert_weights.py`](https://github.com/Ni-zav/nedo-blender/blob/beab1450869436f964fd1c3b5437e7362725e9f1/scripts/convert_weights.py)
  in the Blender reference integration produced the non-executable
  [`nedo_2026_12_05.npz`](https://github.com/Ni-zav/nedo-blender/blob/beab1450869436f964fd1c3b5437e7362725e9f1/nedo_sim/weights/nedo_2026_12_05.npz).
  Alloy includes the unchanged bytes as `learned_optimizer.npz`, SHA-256
  `6665e3b9d8669491e8de8759cb71a579cd96b47b0b83cbb63806e889453727c1`.
- License for the original architecture implementation and weights:
  [Apache License, Version 2.0](https://github.com/zhojyu/nedo/blob/ef77a7c9738d705e24c7d5644e4ef968ea6f485a/LICENSE).
  The converted data retains the original weights' license. The conversion
  script itself is not redistributed.

## Newton Physics

Copyright (c) 2025-2026 The Newton Developers.

Source: [newton-physics/newton](https://github.com/newton-physics/newton).
Alloy's swept-contact solver follows the Divide-and-Truncate separating-plane
method used by Newton Physics. Newton is licensed under the
[Apache License, Version 2.0](https://github.com/newton-physics/newton/blob/main/LICENSE.md).

The full [Apache License, Version 2.0](release/license/spdx/Apache-2.0.txt)
also ships with the installed checkpoint as `Apache-2.0.txt`. It applies without
warranties or conditions of any kind, as set out in that license.

## Blender reference integration

[Ni-zav and contributors](https://github.com/Ni-zav/nedo-blender) wrote the
reference Blender integration and the weight conversion described above.
Their integration is licensed under the GNU General Public License, version 3
or (at your option) any later version, without warranty. See the reference
[`LICENSE`](https://github.com/Ni-zav/nedo-blender/blob/beab1450869436f964fd1c3b5437e7362725e9f1/LICENSE),
[`THIRD_PARTY_NOTICES.md`](https://github.com/Ni-zav/nedo-blender/blob/beab1450869436f964fd1c3b5437e7362725e9f1/THIRD_PARTY_NOTICES.md),
and the [full GPL-3.0-or-later text](release/license/spdx/GPL-3.0-or-later.txt).
Alloy Deform is a Rust rewrite; it does not bundle the reference add-on,
its native libraries, or its brand assets.
