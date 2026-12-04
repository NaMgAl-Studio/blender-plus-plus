<h1 align="center">Blender++</h1>

<p align="center"><b>A Blender fork for painting, stylized rendering, and finishing a shot in the same project.</b></p>

Blender++ keeps `.blend` files, native editors and the C++ core. The goal is to build
materials across UDIMs, render stylized characters and smoke together, and hand a cut
to Dōri without losing timecode.

[What we're building](#what-were-building) · [Quick start](#quick-start) ·
[Optional FSR setup](#optional-fsr-setup) · [Credits](#credits--upstream-attributions)

**Development status:** This branch has NaMgAI's initial hybrid render patches, a Rust
workspace and a local FSR provider build command. The core snapshot is Blender 5.2.2;
stock Blender 5.3 is the port and comparison target. The studio editors, GPU upscaling
and audio round-trip below are planned integrations.

## What we're building

| Workflow | Already in stock Blender 5.3 | Planned Blender++ addition |
| --- | --- | --- |
| Paint and materials | UDIMs, texture paint, baking, shader nodes | A masked PBR layer stack per texture set and tileable texture graphs. Cook into Blender images and bind the results to Principled BSDF. |
| Video finishing | VSE ripple editing, retiming, compositor strips and OTIO interchange | FCPXML round-trip, strip value/velocity controls, loudness and true-peak metering, and reviewed Whisper captions. |
| Type | Text objects, VSE titles, font loading and packing | A shared, hash-verified font catalog with script coverage for reproducible titles. |
| Rendering | EEVEE Shader to RGB, Cycles volumes and OIDN, NVIDIA DLSS viewport support | Primary-ray NPR with independent indirect lighting and shared smoke, EEVEE Vulkan FSR 4.1.1, and a Cycles HIP temporal prefilter before OIDN. |
| Sound | Audaspace, VSE sound strips and 3D speakers | Steam Audio HRTF and occlusion, role-tagged clips and speakers, and a Dōri round-trip with a timecode-burned proxy, BWF stems and live transport. |

The existing Viewport, Outliner, Properties, Node Editors and `scripts/startup/bl_ui/`
stay in place. `egui` is for new paint, material-graph, VSE finishing and font regions only.
Those regions will borrow Blender's active Vulkan `VkDevice` and `VkQueue`; Blender still
owns frame submission and presentation. A Dōri-derived theme will give native and hosted
controls the same palette and sharp panel edges.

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
[implementation blueprint](https://github.com/NaMgAl-Studio/blender-plus-plus/blob/feat/rust-egui-scaffold/docs/IMPLEMENTATION_RESEARCH.md)
maps each feature to its C++/RNA integration point, including the device and audio
lifetime contracts. The
[reference audit](https://github.com/NaMgAl-Studio/blender-plus-plus/blob/feat/rust-egui-scaffold/docs/AUDIT_REFS.md)
identifies port candidates, exclusions and asset licensing requirements.

## Optional FSR setup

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

The command fetches a pinned `fsr4-vk` checkout and its shader tools, verifies the DLL
hash, and builds the native Vulkan provider. It prints the path to
`amd_fidelityfx_upscaler_vk.so` or `amd_fidelityfx_upscaler_vk.dll` under the ignored
`target/fsr4-vk/` directory. The DX12 DLL is read as data and is never loaded.
Neither it nor the generated weights, shaders or provider is committed or distributed
with Blender++. The provider build is available now; dispatch from Blender is future work.

## Credits & Upstream Attributions

| Upstream | Credit and license |
| --- | --- |
| [Blender](https://github.com/blender/blender) | Blender Foundation and Blender authors. The inherited source retains its file licenses, generally GPL-2.0-or-later; see Blender's `COPYING` and `doc/license/`. |
| [NaMgAI hybrid renderer](https://github.com/NaMgAl-Studio/blender-plus-plus/commit/17bb7e8f5d5ba282d4fc71d25bed851442714f76) | Yang Jimin (NaMgAI) and Blender++ contributors, for the hybrid routing, lighting and volume work. The fork retains the patches' SPDX notices, including GPL-2.0-or-later and Cycles' Apache-2.0. |
| [fsr4-vk](https://github.com/Astyyyyy/fsr4-vk) | Astyyyyy and contributors. GPL-3.0-only for original provider code; dependencies and assets have their own terms. |
| [FilmCraft](https://github.com/storytold/filmcraft), [TextureCraft](https://github.com/storytold/texturecraft), [MaterialCraft](https://github.com/storytold/materialcraft), [Craft Fonts](https://github.com/storytold/craft-fonts) | ArtCraft Team / storytold and each project's contributors. Code is MIT OR Apache-2.0; font and other asset terms apply separately. ArtCraft marks, logos and `docs/brand/` are excluded from ports. |
| [Steam Audio](https://github.com/ValveSoftware/steam-audio) | Valve Software (Valve Corporation) and contributors. Apache-2.0 SDK code, with separate terms for third-party components and Valve marks. |
| [Dōri](https://github.com/triadwoozie/douri) and [Pro-Wave](https://github.com/fabox-os/Pro-Wave) | Dōri and fabox-os/Pro-Wave contributors. GPL-3.0-or-later. Theme reference and planned audio interchange. |
| [AMD FidelityFX SDK](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK) | Advanced Micro Devices, Inc. The pinned SDK DLL is an explicit MIT exception. The provider also uses MIT-licensed FFX headers. |
| [Open Image Denoise](https://github.com/RenderKit/oidn) | Intel Corporation and OIDN contributors. Apache-2.0; Cycles' existing denoiser and the planned HIP temporal path's filter. |
| [Audaspace](https://audaspace.github.io/) and [Blender Developer Documentation](https://projects.blender.org/blender/blender-developer-docs) | Jörg Müller and Audaspace contributors (Apache-2.0); Blender documentation contributors (CC BY-SA 4.0 unless noted). |

The Rust workspace is GPL-3.0-or-later. See
[`NOTICE`](https://github.com/NaMgAl-Studio/blender-plus-plus/blob/feat/rust-egui-scaffold/NOTICE)
for provenance and per-project notices. The reference checkouts live outside this
repository; attribution does not imply endorsement or grant rights to upstream marks.

Blender++ is a working name. The [trademark rename issue #1](https://github.com/NaMgAl-Studio/blender-plus-plus/issues/1)
is open.
