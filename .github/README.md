<h1 align="center">Blender++</h1>

<p align="center"><b>A Blender fork for painting, stylized rendering, and finishing a shot in the same project.</b></p>

Blender++ keeps `.blend` files, native editors and the C++ core. The goal is to build
materials across UDIMs, render stylized characters and smoke together, and hand a cut
to Dōri without losing timecode.

[What we're building](#what-were-building) · [P1–P5 roadmap](#workspace-architecture-and-p1p5-roadmap) ·
[5.3 backports](#blender-53-backports) ·
[Roadmap](https://github.com/NaMgAl-Studio/blender-plus-plus/blob/feat/studio-integration/docs/ROADMAP.md) · [Quick start](#quick-start) ·
[Optional FSR setup](#optional-fsr-setup) · [Credits](#credits--upstream-attributions)
 [Engine architecture](https://github.com/NaMgAl-Studio/blender-plus-plus/blob/feat/studio-integration/docs/HYBRID_ENGINE_ARCHITECTURE.md) ·
 [Implementation research](https://github.com/NaMgAl-Studio/blender-plus-plus/blob/feat/studio-integration/docs/IMPLEMENTATION_RESEARCH.md) ·
 [Reference audit](https://github.com/NaMgAl-Studio/blender-plus-plus/blob/feat/studio-integration/docs/AUDIT_REFS.md)

**Development status:** This branch has first-party hybrid render diagnostics and fixtures,
a Rust workspace and a local FSR provider build command on a Blender 5.2.2 core. The 5.3
backports, studio tools, GPU upscaling and audio round-trip below are planned.

## What we're building

| Workflow | Already in stock Blender 5.3 | Planned Blender++ addition |
| --- | --- | --- |
| Paint and materials | UDIMs, texture paint, baking, shader nodes | A masked PBR layer stack per texture set and tileable texture graphs. Stream cooked results into Blender `Image` (`ImBuf`) datablocks and Principled BSDF sockets. |
| Video finishing | VSE ripple editing, retiming, compositor strips and OTIO interchange | FCPXML round-trip, strip value/velocity controls, loudness and true-peak metering, and reviewed Whisper captions. |
| Type | Text objects, VSE titles, font loading and packing | A shared, hash-verified font catalog with script coverage for reproducible titles. |
| Rendering | EEVEE Shader to RGB and material lighting nodes, Cycles volumes and OIDN | Cycles primary-ray NPR with independent indirect lighting and shared smoke, EEVEE/Cycles hybrid ray tracing, HZB/Vulkan ray-query and BVH contact paths, EEVEE Vulkan FSR 4.1.1, and a Cycles HIP temporal prefilter before OIDN. |
| Sound | Audaspace, VSE sound strips and 3D speakers | Steam Audio HRTF and occlusion, role-tagged clips and speakers, and a Dōri round-trip with a timecode-burned proxy, BWF stems and live transport. |

The existing Viewport, Outliner, Properties, Node Editors and `scripts/startup/bl_ui/`
stay in place; the native UI is not being replaced. `egui` is for new paint,
material-graph, VSE finishing and font regions only.
Those regions will borrow Blender's active Vulkan `VkDevice` and `VkQueue`; Blender still
owns frame submission and presentation. A Dōri-derived theme will give native and hosted
controls the same palette and sharp panel edges. The generated default theme source is
`release/datafiles/userdef/userdef_default_theme.c`; the preset is
`scripts/presets/interface_theme/Douri_Default.xml`.

## Workspace architecture and P1–P5 roadmap

The Rust tools extend Blender's existing model and editors; they do not replace native
panels, create a second project model, or own Blender datablocks. The `bpp-egui-host`
mounts studio-tool regions into Blender's active Vulkan context. The
[reference audit](docs/AUDIT_REFS.md) documents upstream crate boundaries and port readiness.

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
[implementation synthesis](docs/IMPLEMENTATION_RESEARCH.md#p1-p5-roadmap-and-archive-contracts)
for the approved decision boundaries and continuation contracts. The roadmap's numeric
quality/performance values are targets until measured and accepted. Project naming and
branding remain subject to the open
[trademark rename tracking issue](https://github.com/NaMgAl-Studio/blender-plus-plus/issues/1).

**Updates (planned):** opt-in background checks and signed release manifests, with staged
bundle replacement and rollback; distro-managed installs will not self-overwrite.

## Blender 5.3 backports

The first priorities from Blender 5.3.0 are native VSE ripple editing and Blade 2.0,
better UV bake coverage, editable compositor strip inputs and native OpenTimelineIO
import/export. Reconcile the Vulkan backend and EEVEE material lighting nodes with the
first-party hybrid implementation on a separate track. Use Blender's implementations
where they preserve its data, undo and render paths; keep ArtCraft code for gaps such as
the UDIM layer stack, tileable texture cooking and FCPXML. See the
[ranked backport plan](https://github.com/NaMgAl-Studio/blender-plus-plus/blob/feat/studio-integration/docs/IMPLEMENTATION_RESEARCH.md#blender-53-backport-priorities)
for upstream commits, dependencies and acceptance tests.

## Quick start

The scaffold checks need Rust/Cargo 1.95+ and a C++ toolchain for the `cxx` bridge. They
do not build the Blender application or require either vendor SDK.

```sh
cd extern/bpp_rust
cargo check --workspace
cargo test --workspace
cargo fmt --all -- --check
```

`bpp-ffi` is the boundary between Rust and Blender's datablocks and Depsgraph. Use
`cargo run -p bpp-xtask -- headers` to regenerate its C header. The
[implementation blueprint](https://github.com/NaMgAl-Studio/blender-plus-plus/blob/feat/studio-integration/docs/IMPLEMENTATION_RESEARCH.md)
maps each feature to its C++/RNA integration point. The roadmap separates working
hybrid diagnostics from the planned mixed renderer and its production acceptance. The
[reference audit](https://github.com/NaMgAl-Studio/blender-plus-plus/blob/feat/studio-integration/docs/AUDIT_REFS.md)
identifies port candidates, exclusions and asset licensing requirements.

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
with Blender++.

The planned viewport adapter needs descriptor buffers, buffer device address and
synchronization2 enabled on Blender's Vulkan device. FP8 also requires float8 and
compatible cooperative matrices. The
[provider contract](https://github.com/NaMgAl-Studio/blender-plus-plus/blob/feat/studio-integration/docs/IMPLEMENTATION_RESEARCH.md#provider-abi-and-device-eligibility)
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
| [Embree](https://github.com/RenderKit/embree) | Intel Corporation and Embree contributors. Apache-2.0. Blender++ uses the existing optional Cycles Embree 4.4.1 dependency for native BVH acceleration. |
| [Audaspace](https://audaspace.github.io/) and [Blender Developer Documentation](https://projects.blender.org/blender/blender-developer-docs) | Jörg Müller and Audaspace contributors (Apache-2.0); Blender documentation contributors (CC BY-SA 4.0 unless noted). |

The Rust workspace is GPL-3.0-or-later. See
[`NOTICE`](https://github.com/NaMgAl-Studio/blender-plus-plus/blob/feat/studio-integration/NOTICE)
for provenance and per-project notices. The reference checkouts live outside this
repository; attribution does not imply endorsement or grant rights to upstream marks.

Blender++ is a working name. The [trademark rename issue #1](https://github.com/NaMgAl-Studio/blender-plus-plus/issues/1)
is open.
