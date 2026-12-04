# Gate 1: Reference Repository Audit

This is a pre-port assessment of the read-only checkouts in `_refs/`. The classifications
identify candidate boundaries; they are not permission to copy assets or to treat an upstream
application as a drop-in Blender editor. Readiness notes use each project's own roadmap plus a
source/test inventory. The reported `#[test]` totals below are static marker counts, not tests
executed for this audit.

Use the [Blender 5.3 backport priorities](IMPLEMENTATION_RESEARCH.md#blender-53-backport-priorities)
before choosing an ArtCraft slice. In 5.3, ripple edits, standard OTIO, supported bake
passes and compositor effects already use Blender's data and render paths. Keep a
reference implementation where it covers a workflow the native path cannot.

## Crate boundary

“Port (Core Engine / Data Model)” means candidate reusable logic, not an instruction to copy a
whole crate unchanged. “Port (Embeddable `ui-egui` Panel/Widget)” means select only controls
that can be mounted in the new studio-tool regions. App entry points, windowing, file dialogs,
CLI shells, web shells, and repository tooling are excluded.

| Reference workspace | Port (Core Engine / Data Model) | Port (Embeddable `ui-egui` Panel/Widget) | Exclude (Standalone App Shell / Tooling) |
| --- | --- | --- | --- |
| **FilmCraft** (`crates/*`, `apps/*`, `xtask`) | `audio-dsp`, `automation`, `bitstream`, `captions`, `cfb`, `codecs`, `color`, `dng`, `edit`, `engine`, `export`, `format`, `frame`, `geom`, `gpu`, `interchange`, `isobmff`, `matroska`, `media`, `project`, `render`, `scopes`, `speech`, `text`, `time`, `tts`, `tts-text`. GPU/render pieces require host-context adaptation; automation and speech interfaces need Blender ownership and lifecycle review. | `ui-egui` — selectively reuse individual studio-tool controls; not the FilmCraft app layout, menus, or import/update flows. | `apps/filmcraft`, `apps/filmcraft-cli`, `apps/filmcraft-web`, `platform`, `golden`, `testkit`, `xtask`. |
| **TextureCraft** (`crates/*`, `apps/*`, `xtask`) | `automation`, `bake`, `compose`, `core`, `engine`, `formats`, `geom`, `paint`, `render`, `texel`. `render` GPU paths must use Blender's Vulkan context rather than create a separate device. | `ui-egui` — select painting/material tool panels and widgets only. | `apps/texturecraft`, `apps/texturecraft-cli`, `apps/texturecraft-web`, `xtask`. |
| **MaterialCraft** (`crates/*`, `apps/*`, `xtask`) | `automation`, `core`, `engine`, `eval`, `formats`, `geom`, `nodes`, `render`. Validate graph semantics and asset rights before porting; no direct standalone `wgpu::Device` creation was found in the scanned Rust sources. | `ui-egui` — select graph/material panels only. | `apps/materialcraft`, `apps/materialcraft-cli`, `apps/materialcraft-web`, `xtask`. |
| **Craft Fonts** (`crates/*`) | `craft-fonts` — catalog, manifest, and metadata logic. Treat the font files as separately licensed assets, not as part of this code classification. | None; it has no `ui-egui` crate. | `craft-fonts-tests` is a test-support crate, not a product dependency. |
| **Steam Audio 4.8.1** | No Rust workspace or Rust crates. The native C/C++ SDK is an optional runtime integration candidate behind a narrow FFI/dynamic-load boundary. | None. | Unity, Unreal, FMOD, and Wwise integration shells are not Blender UI or plug-in dependencies. Do not vendor the SDK binaries as part of this scaffold. |

The four Rust workspaces declare `MIT OR Apache-2.0` at workspace level; member crates inherit
that license. FilmCraft has 31 crate members plus three apps and `xtask`; TextureCraft has 11
crate members plus three apps and `xtask`; MaterialCraft has nine crate members plus three apps
and `xtask`; Craft Fonts has two crate members. Steam Audio is a native SDK rather than a Rust
workspace.

## Maturity and test coverage

| Repository | Solid / Ready to Port (bounded slices) | Partial / WIP | Stubbed / Early-Alpha (Defer) |
| --- | --- | --- | --- |
| **FilmCraft** | Deterministic time, geometry/color primitives, bounded format/container handling, media/project/edit data models, and DSP are separable candidates with substantial unit/integration coverage. Source inventory found 4,848 Rust `#[test]` markers across 658 files and 26 `tests` directories. | Its roadmap still labels the app alpha and estimates about 56% ready-for-real-work. Rendering/export, hardware acceleration, broad file-format fidelity, platform support, and application UI parity need focused validation. Reuse models and algorithms, not its app-wide assumptions. | Plugin hosting, remaining Premiere project interchange (`.prproj`), and the roadmap's listed AI/localization/hardware gaps are not a Gate 1 port target. |
| **TextureCraft** | Project/data models, texel and geometry primitives, format handling, painting, composition, and bake workflows are candidate slices. Its roadmap records project save/reopen and GPU-bake smoke checks. Inventory found 4,504 `#[test]` markers across 617 files and 10 `tests` directories; this is not evidence that every test ran or that all hardware is covered. | Version 0.6.1 is still marked alpha, with the roadmap estimating about 68% readiness. Performance, device integration, bake/display fidelity, color management, platform validation, and representative project depth remain gates. | The roadmap defers read-only `.spp` compatibility; do not implement against undocumented or proprietary behavior. Standalone app and browser paths are out of scope. |
| **MaterialCraft** | The node/data model, evaluator, serializers, and bounded material exchange are plausible ports. Current project documentation describes 29 catalog entries (25 native primitives plus four graph I/O items), 85 function operations, and cross-app `.mcmat` handoff. Inventory found 1,777 `#[test]` markers across 270 files and 10 `tests` directories. | The roadmap reports 494 exact cases out of 546 measured roots, not full numerical compatibility. Node coverage and graph interoperability remain incomplete; GPU preview and broader SBS behavior require validation against representative graphs. A port must use Blender's host rendering context. | Arbitrary SBS round trips, external runtime equivalence, and redistribution of the converted standard library are not established. Defer those assets and claims until rights and test evidence are resolved. |
| **Craft Fonts** | The dependency-light catalog/manifest logic is a strong early candidate. The test crate checks manifest/hash and license-related invariants; inventory found 51 `#[test]` markers in two test-bearing source files. | There is no `ROADMAP.md`; optional app integration and the opt-in font catalogs are separate from the core catalog code. Every bundled face requires its own license and attribution. | No claim of production integration into Blender is supported by this repository. Defer bulk font bundling until each requested face, license, reserved name, and attribution is reviewed. |
| **Steam Audio** | The upstream is a versioned native SDK with a documented C/C++ interface and broad platform support; there are no Rust test markers. | Blender/Audaspace integration, library discovery, device lifecycle, thread ownership, and audio callback behavior are unimplemented here and require a dedicated adapter. | Defer bundled binaries and any third-party components with separate or restrictive terms; load an explicitly installed/packaged SDK at runtime only after its complete license inventory is approved. |

### Test inventory method

Counts are a source scan of Rust `#[test]` attributes and directories named `tests`; they are
not executed-test counts, coverage percentages, or proof of behavior. The roadmaps also document
validation limits (notably partial suite/hardware coverage for TextureCraft and incomplete
parity for the other alpha projects). Run only Blender++ tests in this repository; do not run
untrusted upstream build scripts or test suites as part of this read-only audit.

## Dependency versions and GPU context

Versions below are the declared workspace constraints found in the reference manifests. The
Blender++ column is from `extern/bpp_rust/Cargo.toml`.

| Workspace | `egui` | `wgpu` | `ash` | `bytemuck` | `image` | `thiserror` / `anyhow` |
| --- | --- | --- | --- | --- | --- | --- |
| FilmCraft | `0.37` (upstream fork pinned in its workspace) | `30` | no direct workspace dependency found | `1` | `0.25` | `2` / none found |
| TextureCraft | `0.37` (upstream fork pinned in its workspace) | `30` | no direct workspace dependency found | `1` | `0.25` | `2` / none found |
| MaterialCraft | `0.37` (upstream fork pinned in its workspace) | no direct workspace dependency found | no direct workspace dependency found | no direct workspace dependency found | `0.25` | `2` / none found |
| Craft Fonts | none | none | none | none | none | none |
| Steam Audio | no Cargo manifest | no Cargo manifest | no Cargo manifest | no Cargo manifest | no Cargo manifest | no Cargo manifest |
| **Blender++** | **`0.38`** | **`30`** | **`0.38`** | not a direct dependency | not a direct dependency | neither is a direct dependency |

The upstream `egui 0.37` constraints do not match Blender++ `egui 0.38`; port UI code through
the Blender++ version rather than importing a fork or its `eframe 0.37` shell. `wgpu 30` is
version-aligned, but that does not make an upstream device interchangeable with Blender's.
FilmCraft's `crates/gpu/src/adapter.rs` and `crates/gpu/src/export_renderer.rs` contain
standalone adapter/device setup; TextureCraft has standalone/headless setup in
`crates/render/src/headless.rs` and GPU bake modules. Replace those setup paths with handles
from Blender's Vulkan owner, or port only CPU-side algorithms. Do not create another
`wgpu::Instance`, adapter, or `Device` for a hosted Blender region. The scanned MaterialCraft
Rust source did not contain those device-creation calls.

`bytemuck 1`, `image 0.25`, and `thiserror 2` are present in selected upstream workspaces but
not in Blender++'s direct workspace dependencies; `anyhow` was not found as a direct workspace
dependency in the audited Rust repos. This is an inventory, not a request to add dependencies.
Keep versions and features explicit when a future port actually needs them.

## License and brand-scrub checklist

### Preserve notices and separately licensed assets

| Reference | Required project notices / license files | Additional conditions |
| --- | --- | --- |
| FilmCraft | `LICENSE-MIT`, `LICENSE-APACHE`, `NOTICE`, `ATTRIBUTION.md`; preserve any selected file's `.attribution` sidecar and its own license. | UI assets, fonts, media fixtures, and icons have individual attribution/license records. Do not assume the workspace dual license covers every asset. |
| TextureCraft | `LICENSE-MIT`, `LICENSE-APACHE`, `NOTICE`, `ATTRIBUTION.md`; retain `vendor/egui-phosphor/LICENSE-MIT` and `vendor/egui-phosphor/LICENSE-APACHE` if that vendor code is selected. | `assets/app-icon/LICENSE.txt`, format fixtures, bundled media, and third-party assets have distinct terms. Exclude app assets unless separately approved. |
| MaterialCraft | `LICENSE-MIT`, `LICENSE-APACHE`, `NOTICE`, `ATTRIBUTION.md`; retain vendored egui-phosphor notices and all applicable resource licenses. | `assets/sbs/resources/LICENSE_BLUE_NOISE.txt`, `LICENSE_HOSEK_WILKIE.txt`, `LICENSE_NICK_ROSE.txt`, and `assets/hdr/LICENSE.txt` are separate from the workspace license. The converted SBS library's redistribution status is not established by its code license. |
| Craft Fonts | `LICENSE-MIT`, `LICENSE-APACHE`, `ATTRIBUTION.md`, manifests, and each selected font family's `fonts/<family>/OFL.txt`. | Preserve OFL-1.1 Reserved Font Name restrictions and do not sell bundled font files separately. The font asset set is not covered solely by the Rust workspace license. |
| Steam Audio | `LICENSE.md` (Apache-2.0), `TRADEMARK_RIGHTS.md`, and `core/THIRDPARTY.md`. | Third-party components have their own terms (including binary-only Intel IPP conditions and separate permissive licenses). Audit each component before distribution; no Valve trademark endorsement is implied. |

### Exact ArtCraft paths and strings to exclude or scrub

For FilmCraft, TextureCraft, and MaterialCraft, exclude the whole upstream `docs/brand/`
directory, including `docs/brand/LICENSE-brand.txt`. The branded files are
`artcraft-logo.png`, `artcraft-logo.svg`, `artcraft-logo-white.png`,
`artcraft-logo-white.svg`, `artcraft-mark.png`, `artcraft-mark.svg`,
`artcraft-mark-black.png`, and `artcraft-mark-black.svg`. FilmCraft also has matching
`.attribution` sidecars for each of those eight assets. TextureCraft and MaterialCraft carry
the eight logo/mark files without those sidecars.

The exact trademark strings/identifiers to remove from selected code, documentation, and UI
are `ArtCraft`, `artcraft`, `ArtCraft Team`, `ArtCraft team`, and
`LicenseRef-ArtCraft-Trademark`. The brand references also occur in upstream `ATTRIBUTION.md`
and product-shell/icon material under `assets/app-icon/`, `apps/`, `packaging/`, and
`crates/ui-egui/` (including FilmCraft's `crates/ui-egui/src/brand.rs` and
`crates/ui-egui/src/notices.rs`). Do not port those brand/app shell files. For every proposed
port, scan selected paths case-insensitively for `artcraft|art craft|LicenseRef-ArtCraft` and
review all matches; do not remove required copyright/license notices while removing marks.

Steam Audio is separate from the ArtCraft scrub: preserve Valve's Apache license and
trademark-rights text, and use the Steam Audio name only as a factual integration reference,
without implying endorsement.

## Runtime reference: fsr4-vk

[Astyyyyy/fsr4-vk at `b0125ea`](https://github.com/Astyyyyy/fsr4-vk/tree/b0125ea9798633750f83ebabbc00279bcb49d8dd)
is a GPL-3.0-only native FSR 4.1.1 INT8/FP8 upscaler provider with separate third-party
terms. It has no Rust or UI slice to port. The `_refs/fsr4-vk` clone is read-only.
`bpp-xtask setup-fsr4` builds in a separate ignored checkout from the user-supplied AMD
FidelityFX SDK 2.3.0 Windows DLL. Setup verifies the DLL hash, extracts weights and
DXIL, and converts the shaders to SPIR-V before embedding them in the provider. Keep
the input and generated assets out of Git and releases; see [`NOTICE`](../NOTICE)
for attribution and the [setup and runtime contract](IMPLEMENTATION_RESEARCH.md#fsr-411-provider-and-setup)
for the build pin and Vulkan device requirements.

## Source reference: Gooey

The read-only clone of [triadwoozie/gooey](https://github.com/triadwoozie/gooey) is pinned
for this audit at `43257dddf6ecb70e78453b8a46bd4a7b33d7ef8c`. Its Blender 4.5.14 base,
`62c1db4208e862312bc36db5bc15d4a6dbcfa3e3`, is an ancestor of that history. Later commits
include the Blender 5.2.1 port at `2f4e8e093c2ed5a7776b8d147842e344c4988e59`, so the
paths and behavior below identify source commits rather than treating the current branch as
a pure 4.5.14 patch.

| Feature | Source and implementation | Audit finding |
| --- | --- | --- |
| TEPD and LFGA | `cd97649285c2250ec7c5230d9bdd664357c95bf9`: `source/blender/nodes/composite/nodes/node_composite_{tepd,lfga}.cc`, `source/blender/compositor/shaders/compositor_{tepd,lfga}.glsl`, and matching `shaders/infos/compositor_*_info.hh`. Both register native compositor nodes and provide CPU and GPU paths. | TEPD applies per-pixel hash-based TPDF, a Weyl-sequence frame phase, bit-depth quantization and clamping while preserving alpha. It has no temporal history buffer, and its energy-preservation claim is not demonstrated by the inspected code. LFGA uses Rec.709 luminance, a `4Y(1-Y)` midtone weight and spatial hash noise added equally to RGB; it clamps negatives and preserves alpha. Validate the claimed linear-light behavior through Blender color management. |
| Steam Audio | Commits `93779c95395006247507224c35d40a73d4e55307`, `f97b80aacf2c9074c2b2c5d58aad880cae1dd495` and `2f4da50651506491ad75ad9f745c59f10a97f8be`. Main paths: `source/blender/blenkernel/{BKE_acoustics_scene.hh,intern/acoustics_scene.cc}`, `source/blender/makesrna/intern/rna_scene.cc`, `source/blender/editors/scene/scene_edit.cc`, `source/blender/blenkernel/intern/sound.cc`, and `intern/audaspace/plugins/phonon/`. | The integration exports evaluated mesh triangles to an IPL scene, updates a camera listener and speaker sources, and feeds simulation values into Audaspace DSP. Scene RNA exposes enable/viewport/render/all-mesh settings; scene operators rebuild geometry or tag every mesh. The inspected Linux `extern/phonon/lib/linux-x64/libphonon.so` is a bundled binary and is excluded from Blender++ ports. |
| Aubio analysis and libtsm | `3298270e883754e61295d4644c32ff33d423b117`: `extern/aubio/`, `source/blender/blenkernel/{BKE_audio_analysis.hh,intern/audio_analysis.cc}`, `source/blender/nodes/geometry/nodes/node_geo_audio_analysis.cc`, and `node_geo_audio_tsm.cc`; Python reference algorithms are in `scripts/modules/libtsm/`. | Aubio is version `0.5.0-alpha` with GPL-3.0 text in `extern/aubio/COPYING`. The analyzer samples Blender's display waveform envelope, passes it to Aubio as 44.1 kHz PCM, allocates analyzer objects per evaluation, ignores its smoothing input, and reports a fixed 120 BPM. The TSM node ignores its Algorithm input and outputs time/pitch ratios; it does not process audio or call libtsm. The Python `libtsm` module identifies its code as MIT and depends on NumPy/SciPy. `extern/libtsm` is a gitlink at `08810170049015e8cb124288a0e6872c15057e9e` without a matching `.gitmodules` URL. |
| Camera and Geometry Nodes helpers | The same audio/Geometry Nodes commit adds `source/blender/nodes/geometry/nodes/node_geo_camera_shake.cc` and `scripts/addons_core/camera_shakify/{__init__.py,action_utils.py}`. Later commit `a5f6ac68d4d19e9a423f93542ba5db00b275730b` adds mouth-shape and prop-vibration nodes. | The camera-shake node uses fixed procedural motion curves. The add-on separately creates and edits camera-shake actions through `object.camera_shake_add`, `object.camera_shake_remove`, `object.camera_shake_move`, `object.camera_shakes_fix_global`, and `wm.camera_shakify_prep_file_for_farm`. Treat these as optional authoring helpers; review their Action/NLA and file-compatibility behavior before porting. |

### Exclusions and license checks

- The 4.5.14 port commits `40141ebdafe89649d9261e22c80fe06635b03041` and
  `1f2f9a9799e9ac48f4ca43118effb28a8ff0ccca` add the standalone
  `source/blender/draw/engines/gooengine/` renderer and legacy EEVEE shader/codegen
  changes. Exclude that renderer and its shader hacks. Blender++ should extend native
  EEVEE, Cycles and the landed hybrid contracts rather than maintain another engine.
- Exclude the Gooey FSR 1 node and shaders (`dbb7562e1462104ee4399121bb8c90b52bd56d7d`)
  and its FSR 3.1.5 path (`057aa3b3d680ff0fde1d3c119b53e8c6002b5e7e`). They are
  superseded by the project's user-supplied FidelityFX DLL / `fsr4-vk` 4.1.1 workflow.
- Do not import Gooey's `extern/phonon` runtime binaries. Review SDK, dependency and
  platform terms before any packaged runtime; preserve the separate Aubio and libtsm
  notices if code is selected.
- Gooey and Goo Engine are Blender-derived source references, not bundled dependencies.
  Their audited Blender files carry per-file SPDX terms, including GPL-2.0-or-later.
  GitHub does not report a single recognized repository-wide license for either fork.
  Check each file and embedded dependency before reuse. No code or asset was copied by
  this audit.

## Recommended porting order

1. **`bpp-fonts`** — begin with catalog/manifest logic only. It is dependency-light and has
   focused checksum/license tests; add no font binaries until face-level licensing is cleared.
2. **`bpp-paint`** — next port bounded data/model and CPU-side paint/bake components from
   TextureCraft. Its roadmap indicates the strongest near-term workflow readiness, but adapt
   GPU work to Blender's device and validate representative assets.
3. **`bpp-matgraph`** — follow with the graph model/evaluator and selected file formats.
   Keep incomplete numerical compatibility, external SBS behavior, and unverified library
   assets behind explicit acceptance gates.
4. **`bpp-vse` plus `bpp-audio`** — backport the native VSE features first. Use tested
   FilmCraft FCPXML, timing and loudness slices for the remaining workflows. Adapt GPU
   work to Blender's Vulkan context, and keep Steam Audio an optional runtime integration.

The audit supports staged, testable extraction, not wholesale vendoring of any standalone
application.
