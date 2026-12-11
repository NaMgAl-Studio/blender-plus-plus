<p align="center"><img src="https://media.githubusercontent.com/media/NaMgAl-Studio/blender-plus-plus/main/icon.png" alt="Alloy logo" width="220"></p>

<h1 align="center">Alloy</h1>

<p align="center"><b>A Blender fork for painting, stylized rendering, and finishing a shot in the same project.</b></p>

<p align="center">
  <a href="#landed-features">Landed features</a> ·
  <a href="#workspace-architecture-and-p1p5-roadmap">P1–P5 roadmap</a> ·
  <a href="#blender-53-backports">5.3 backports</a> ·
  <a href="/docs/ROADMAP.md">Roadmap</a> ·
  <a href="#architecture--build-notes">Architecture &amp; build notes</a> ·
  <a href="#optional-fsr-setup">Optional FSR setup</a> ·
  <a href="#credits--upstream-attributions">Credits</a> ·
  <a href="/docs/HYBRID_ENGINE_ARCHITECTURE.md">Engine architecture</a> ·
  <a href="/docs/IMPLEMENTATION_RESEARCH.md">Implementation research</a> ·
  <a href="/docs/AUDIT_REFS.md">Reference audit</a>
</p>

Alloy keeps `.blend` files, native editors and the C++ core. The goal is to build
materials across UDIMs, render stylized characters and smoke together, and hand a cut
to Dōri without losing timecode.

## Status

Tracked across core backports, Rust crates, Manga compositor nodes, native UI wiring, and the hybrid renderer roadmap.

<!-- status:start -->
<div align="center">

![Alloy status](/docs/status.svg)

</div>
<!-- status:end -->

**Development status:** `main` includes the Blender 5.3 backports (3D Gaussian Splats, VSE
ripple editing, Blade 2.0, editable compositor strips, OTIO, Conservative Bake, Vulkan 1.1
baseline, EEVEE NPR light nodes, and dispersion/anisotropy), `bpp-updater` (`#16`), the
Dōri live-sync IPC bridge (`#18`), the ArtCraft studio subsystems (`#19`–`#23`), opt-in
EEVEE FSR 4.1.1 INT8 / Cycles HIP Temporal-OIDN (`#25`), `Alloy Deform` (`#26`), and the
`bpp-inference` + GPU/CPU Manga compositor pipeline (`Tone Levels`, `Ink Line Art`,
`Screentone & Ink`, `Panel Border`). The shared Vulkan studio now hosts paint layers,
procedural texture graphs, finishing panels, and font specimens. Hybrid production
rendering (P1–P5), shared DRW upscaling, and ray-query integration remain open in the
[roadmap](/docs/ROADMAP.md).

## Landed features

| Subsystem | Scope and implementation |
| --- | --- |
| Blender 5.3 backports | Native 3D Gaussian Splats (core pointcloud data, Geometry Nodes, importers, EEVEE, Cycles), VSE ripple editing and Blade 2.0, editable compositor effect strips, conservative UV bake margins, OpenTimelineIO import/export, Vulkan 1.1 baseline, EEVEE material lighting nodes, and Principled/Cycles transmission dispersion. |
| Dōri bridge (`bpp-bridge`) | Local project connection and negotiated playhead exchange, with controls in Finishing and status in Scene and the 3D View (`#18`). |
| Paint (`bpp-paint`) | Native paint toolbar and Asset Shelf, texture sets, UDIM layers/masks, procedural presets and mesh-map baking. The active texture set binds Blender images to Principled BSDF without replacing user links (`#19`). |
| Material Graph (`bpp-matgraph`) | Texture Graph mode with procedural nodes, cancelable texture cooking, in-node previews and native PBR output binding. Supports Alloy `.mcmat` packages and a bounded `.sbs` import subset (`#20`). |
| Fonts (`bpp-fonts`) | Searchable, multi-script font specimens with OpenType and variable-axis previews. SHA-256-verified faces are packed into native 3D text and VSE titles (`#21`). |
| VSE (`bpp-vse`) | F-Curve splines and velocity in the Graph Editor, Sequencer caption cues with SRT/WebVTT export, and cancelable stereo LUFS/true-peak measurement per role. Includes supported FCPXML interchange and scene-linear exposure grading (`#22`). |
| Audio (`bpp-audio`) | Spatial audio simulation, optional Steam Audio (`libphonon`) loader and routing status, and speaker/strip audio roles (`#23`). |
| GPU upscaling (`bpp-upscale`) | Opt-in EEVEE Vulkan FSR 4.1.1 INT8 viewport upscaling (`WITH_ALLOY_FSR4`) and Cycles HIP `gfx1035` Temporal-OIDN prefilter (`ALLOY_TEMPORAL_OIDN=1`) (`#25`). |
| Alloy Deform (`bpp-deform`) | Rust cloth/soft-body solver, Divide-and-Truncate contact handling, SHA-256 verified Apache-2.0 `LearnedOptimizer` `.npz` weights, material/quality presets, vertex-group maps, View3D N-panel UI, and `.pc2` / Shape Key baking (`#26`). |
| Neural compositor (`bpp-inference`) | Reusable `BPPNN01` tensor-pack loader with SHA-256 verification and LRU frame cache, bundled MIT-licensed `Anime2Sketch` line-art weights (`ink_lineart.bin`), and native Vulkan GPU / CPU `Tone Levels`, `Ink Line Art`, `Screentone & Ink`, and `Panel Border` compositor nodes (`Filter > Manga`). |
| Self-updater (`bpp-updater`) | Opt-in release check, archive verification, staged multi-directory swap, and rollback (`#16`). |

Use **Texture Paint**, **Material Graph**, or **VSE Finishing** in the Topbar's studio
workspace actions. Editor headers toggle the studio regions, and the native font
properties open Font Specimens for active text. The hosted panels use the sharp-edged
`bpp-theme` palette and Blender's active Vulkan device and queue. The native editors
remain available when the host is off or Vulkan is unavailable.

The studio does not import proprietary `.spp` projects. For meter, caption, font,
and interchange limits, see [implementation research](/docs/IMPLEMENTATION_RESEARCH.md#artcraft-ports-and-the-53-capability-gap).

## Workspace architecture and P1–P5 roadmap

The Rust tools extend Blender's existing model and editors; they do not replace native
panels, create a second project model, or own Blender datablocks. The `bpp-egui-host`
mounts studio-tool regions into Blender's active Vulkan context. The
[reference audit](/docs/AUDIT_REFS.md) documents upstream crate boundaries and port readiness.

| Stage | Scope | Rust workspace alignment |
| --- | --- | --- |
| P1 | Hybrid NPR and volumetric rendering architecture; one scene/render, per-material EEVEE/Cycles execution, shared visibility and transport. | Core Blender/Cycles/EEVEE work; P1 remains an acceptance-gated renderer phase. |
| P2 | Host-data ownership, handles and Depsgraph integration. | `bpp-ffi`; P2a's diagnostic host is scaffolding, not proof of P1 or production readiness. |
| P3 | Production render integration and shared Vulkan host. | `bpp-upscale` and `bpp-egui-host`. |
| P4 | Feature/plugin union for studio tools and interchange. | `bpp-paint`, `bpp-matgraph`, `bpp-vse`, `bpp-fonts`, `bpp-audio` and `bpp-bridge`. |
| P5 | Cross-platform packaging, device coverage and production acceptance. | Release engineering and platform/device acceptance across Linux, Windows and macOS. |

The local planning archive records the approved decisions and an incomplete P1 handoff.
Its historical Windows captures are not verification of the current branch; full mixed
media, shadow, secondary-path, geometry, shutter/lens, cancellation, quality and formal
`ALL` acceptance remain explicit gates. See the
[implementation synthesis](/docs/IMPLEMENTATION_RESEARCH.md#p1-p5-roadmap-and-archive-contracts)
for the approved decision boundaries and continuation contracts. The roadmap's numeric
quality/performance values are targets until measured and accepted. Project naming and
branding remain subject to the open
[trademark rename tracking issue](https://github.com/NaMgAl-Studio/alloy/issues/1).

**Updates:** `bpp-updater` provides opt-in background checks and signed release manifests,
with staged bundle replacement and rollback; distro-managed installs will not self-overwrite.

## Blender 5.3 backports

Native VSE ripple editing and Blade 2.0, conservative UV bake coverage, editable
compositor strip inputs, OpenTimelineIO import/export, the Vulkan 1.1 baseline, EEVEE
material lighting nodes, scene compositor stack, Principled/Cycles transmission dispersion,
and 3D Gaussian Splats are landed from Blender 5.3.0. Alloy keeps ArtCraft code for gaps
such as the UDIM layer stack, tileable texture cooking, and FCPXML. See the
[ranked backport plan](/docs/IMPLEMENTATION_RESEARCH.md#blender-53-backport-priorities)
for upstream commits, dependencies and acceptance tests.

## Architecture & build notes

The Rust workspace under `extern/bpp_rust/` (`bpp-audio`, `bpp-bridge`, `bpp-deform`,
`bpp-egui-host`, `bpp-ffi`, `bpp-fonts`, `bpp-inference`, `bpp-launcher`, `bpp-matgraph`,
`bpp-paint`, `bpp-theme`, `bpp-updater`, `bpp-upscale`, `bpp-vse`) exposes a single C ABI layer via
`crates/bpp-ffi` and `extern/bpp_rust/include/bpp_rust.h`. Blender's `_alloy` Python
module (`source/blender/python/intern/bpy_alloy.cc`) and Vulkan FSR integration
(`source/blender/gpu/intern/gpu_fsr.cc`) call into this boundary without duplicating
Blender datablocks.

The workspace checks need Rust/Cargo 1.95+ and a C++ toolchain for the `cxx` bridge. They
do not build the Blender application or require either vendor SDK.

```sh
cd extern/bpp_rust
cargo check --workspace
cargo test --workspace
cargo fmt --all -- --check

```

For C++ and full-binary iteration on resource-constrained hosts, compile scoped `bf_*`
static libraries (`-j4`) and run Cargo with `CARGO_PROFILE_DEV_DEBUG=0 CARGO_INCREMENTAL=0 nice -n 19 ionice -c 3`,
reserving `--target blender` (`-j1`) and `ctest -R "alloy"` for final verification.
Use `cargo run -p bpp-xtask -- headers` to regenerate `extern/bpp_rust/include/bpp_rust.h`.

See [Implementation research](/docs/IMPLEMENTATION_RESEARCH.md) for the crate/FFI
inventory, hardware constraints, and UI wiring audit, the [Roadmap](/docs/ROADMAP.md)
for completed and queued milestones, and [Third-party notices](/THIRD_PARTY_NOTICES.md)
for bundled weight provenance and licensing.

## Optional FSR setup

[Astyyyyy/fsr4-vk](https://github.com/Astyyyyy/fsr4-vk) is the independent Vulkan
provider behind this workflow. It extracts FSR 4.1.1 INT8 and FP8 model weights from
AMD's Windows DLL, translates DXIL shaders to SPIR-V and embeds the assets in a native
library.

On x86-64 Linux or Windows, get **`amd_fidelityfx_upscaler_dx12.dll` (4.1.1.2740)** from
[AMD FidelityFX SDK 2.3.0](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/releases/tag/v2.3.0).
Look under `Samples/Upscalers/FidelityFX_FSR/dx12/x64/Release/`. The Windows DLL is the only
vendor file required, even on Linux.

Have Git, CMake 3.22.1+, a C++20 toolchain, `llvm-objdump` and Python 3.10+ on `PATH`.
Use Python 3.14+ for built-in Zstandard support or install the `zstandard` Python package.
Linux needs Vulkan development files; on Windows, use a Visual Studio developer shell.

```sh
cd extern/bpp_rust
cargo run -p bpp-xtask -- setup-fsr4 "/path/to/amd_fidelityfx_upscaler_dx12.dll"

```

The command fetches [fsr4-vk at `b0125ea`](https://github.com/Astyyyyy/fsr4-vk/tree/b0125ea9798633750f83ebabbc00279bcb49d8dd)
and its shader tools, verifies the DLL hash, and builds the native Vulkan provider.
It prints the absolute path to `amd_fidelityfx_upscaler_vk.so` or
`amd_fidelityfx_upscaler_vk.dll` under the ignored `target/fsr4-vk/` directory.
The DX12 DLL is read as data and is never loaded.
Neither it nor the generated weights, shaders or provider is committed or distributed
with Alloy.

The planned viewport adapter needs descriptor buffers, buffer device address and
synchronization2 enabled on Blender's Vulkan device. FP8 also requires float8 and
compatible cooperative matrices. The
[provider contract](https://github.com/NaMgAl-Studio/alloy/blob/main/docs/IMPLEMENTATION_RESEARCH.md#provider-abi-and-device-eligibility)
covers the checks and when to fall back to native rendering. Building the provider
does not enable viewport upscaling.

## Credits & Upstream Attributions

| Upstream | Credit and license |
| --- | --- |
| [Blender](https://github.com/blender/blender) | Blender Foundation and Blender authors. The inherited source retains its file licenses, generally GPL-2.0-or-later; see Blender's `COPYING` and `doc/license/`. |
| [Gooey](https://github.com/triadwoozie/gooey) | NaMgAl-Studio first-party reference fork. Audited Blender-derived files retain their per-file terms, including GPL-2.0-or-later; no Gooey code or bundled assets are included. |
| [Goo Engine](https://github.com/dillongoostudios/goo-engine) | Dillon Goo Studios and contributors. Audited Blender-derived engine files use GPL-2.0-or-later; the legacy engine and branding are excluded. |
| [fsr4-vk](https://github.com/Astyyyyy/fsr4-vk) | Astyyyyy and contributors. GPL-3.0-only for original provider code; dependencies and assets have their own terms. |
| [FilmCraft](https://github.com/storytold/filmcraft), [TextureCraft](https://github.com/storytold/texturecraft), [MaterialCraft](https://github.com/storytold/materialcraft), [Craft Fonts](https://github.com/storytold/craft-fonts) | ArtCraft Team / storytold and each project's contributors. Code is MIT OR Apache-2.0; font and other asset terms apply separately. ArtCraft marks, logos and `docs/brand/` are excluded from ports. |
| [Steam Audio](https://github.com/ValveSoftware/steam-audio) | Valve Software (Valve Corporation) and contributors. Apache-2.0 SDK code, with separate terms for third-party components and Valve marks. |
| [Pro-Wave](https://github.com/fabox-os/Pro-Wave) | fabox-os/Pro-Wave contributors. GPL-3.0-or-later. |
| [AMD FidelityFX SDK](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK) | Advanced Micro Devices, Inc. The pinned SDK DLL is an explicit MIT exception. The provider also uses MIT-licensed FFX headers. |
| [Open Image Denoise](https://github.com/RenderKit/oidn) | Intel Corporation and OIDN contributors. Apache-2.0; Cycles' existing denoiser and the planned HIP temporal path's filter. |
| [Embree](https://github.com/RenderKit/embree) | Intel Corporation and Embree contributors. Apache-2.0. Alloy uses the existing optional Cycles Embree 4.4.1 dependency for native BVH acceleration. |
| [Audaspace](https://audaspace.github.io/) and [Blender Developer Documentation](https://projects.blender.org/blender/blender-developer-docs) | Jörg Müller and Audaspace contributors (Apache-2.0); Blender documentation contributors (CC BY-SA 4.0 unless noted). |

The Rust workspace is GPL-3.0-or-later. See
[`NOTICE`](https://github.com/NaMgAl-Studio/alloy/blob/main/NOTICE)
for provenance and per-project notices, and [Third-party notices](/THIRD_PARTY_NOTICES.md)
for Alloy Deform's bundled Apache-2.0 checkpoint and reference implementations.
The reference checkouts live outside this repository; attribution does not imply
endorsement or grant rights to upstream marks.
