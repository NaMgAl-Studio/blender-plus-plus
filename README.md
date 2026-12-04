# Blender++

Blender++ (`NaMgAl-Studio/blender-plus-plus`) is a planned hybrid workstation built on the
Blender 5.3 codebase. It preserves Blender's C++ core and `.blend` data model while adding a
cross-platform Rust/`egui` interface and focused creative-workstation subsystems. The intended
graphics direction combines Vulkan and HIP-capable rendering with ongoing Cycles/EEVEE NPR and
volumetric-smoke work.

This branch establishes the Rust workspace and its integration boundary. The crate names and
feature descriptions below are architecture targets, not claims that the corresponding
production editors, effects, or renderer features are complete.

## Feature direction

| Area | Stock Blender 5.3 | Blender++ direction |
| --- | --- | --- |
| Core and project files | C++ application, DNA/RNA, `.blend` | Preserve the core and file compatibility; add Rust subsystems behind a versioned FFI |
| Workstation UI | Native Blender UI, including Python `bl_ui`, Viewport, Outliner, Properties, and Node Editors | Keep all native UI intact; add `egui` only for new studio-tool regions, with a matching Blender XML theme preset |
| Video editing | VSE sequencer and effect stack | Linear-light compositor, 90+ planned effects, Bezier value/velocity graphs, LUFS metering, Whisper captions, FCPXML/OTIO |
| Painting and materials | Texture paint, bake tools, shader nodes | 8K UDIM/PBR layers, seam-aware 3D brush projection, GPU mesh-map baking, procedural graph and package tooling |
| Fonts and rendering | Blender font support; Cycles and EEVEE | Deterministic font catalog; optional FSR 4.1 and Temporal-OIDN/HIP pre-filter integrations |
| Audio and interchange | Audaspace playback and audio strips | Steam Audio/Embree, HRTF and ambisonics hooks; Dōri transport, markers, audio roles and BWF-timestamped stem round-trip |

## Workspace architecture

The Rust workspace lives in `extern/bpp_rust/`; each crate is an isolated integration surface.
The initial implementation provides data models, validation, and ABI scaffolding. GPU
compositing, editing tools, vendor SDK behavior, and full UI regions remain phased work.

| Crate | Planned boundary |
| --- | --- |
| `bpp-ffi` | Typed Blender datablock handles, Depsgraph dirty masks, C ABI, and C++ bridge |
| `bpp-egui-host` | Cross-platform Vulkan-backed overlay and Blender editor-region host |
| `bpp-theme` | Shared tokens/widgets and Blender XML theme-preset generation |
| `bpp-vse` | Linear-light VSE composition, NLE editing, effects, keyframes, metering and interchange |
| `bpp-paint` | UDIM/PBR paint data, seam-aware brush projection, baking and automation boundary |
| `bpp-matgraph` | Tileable procedural graph and `.sbs`/`.mcmat` package model |
| `bpp-fonts` | Deterministic font discovery, metadata and catalog ordering |
| `bpp-upscale` | Runtime optional FSR 4.1 and Temporal-OIDN/HIP integration descriptors |
| `bpp-audio` | Runtime Steam Audio loading and Audaspace DSP integration boundary |
| `bpp-bridge` | IPC protocol for playhead, markers, audio roles and timestamped stems |
| `xtask` | Header generation and workspace maintenance commands |

The C++ side remains authoritative for DNA/RNA datablocks and Depsgraph evaluation. Rust uses
opaque, generation-checked handles and never owns Blender datablock memory. Cycles, EEVEE,
and Audaspace continue to own their respective rendering and audio paths.

The `egui` boundary is intentionally narrow. It hosts new paint, material-graph, VSE, and font
tools, plus lightweight upscaler and bridge controls; it does not replace existing Blender
panels, editors, or viewport workflows. Reference crate readiness, GPU-context constraints,
and licensing requirements are recorded in the [Gate 1 reference audit](docs/AUDIT_REFS.md).
The audited integration order is `bpp-fonts` → `bpp-paint` → `bpp-matgraph` →
`bpp-vse` + `bpp-audio`.

## Build prerequisites

The Rust workspace requires Rust/Cargo 1.95 or newer (edition 2024), CMake 3.20+, a C/C++
toolchain for the `cxx` bridge, and Vulkan development files for
GPU integrations. The full Blender application has additional upstream dependencies; this
scaffold verification does not build Blender.

| Platform | Toolchain and graphics prerequisites |
| --- | --- |
| Linux / Nobara | GCC or Clang, CMake, Vulkan SDK/loader and headers; install ROCm/HIP only when working on HIP paths |
| Windows | Visual Studio 2022 C++ tools, CMake, Vulkan SDK; HIP/ROCm support is optional and hardware-dependent |
| macOS | Xcode command-line tools, CMake, Vulkan via MoltenVK/Vulkan SDK; HIP is not available as a general macOS target |

Install the matching Rust target and platform SDKs before cross-compiling. Optional vendor
libraries (`amd_fidelityfx_upscaler_vk` and Steam Audio `libphonon`) are loaded at runtime and
are not required to check the workspace.

## Build and verify

From the repository root:

```sh
cd extern/bpp_rust
cargo run -p bpp-xtask -- headers
cargo check --workspace
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
cargo fmt --all -- --check
```

Check CMake integration syntax without building Blender:

```sh
cmake -S extern/bpp_rust -B extern/bpp_rust/build-check
```

The usual Blender development workflow uses its CMake build system and platform-specific
dependencies; consult the upstream [build instructions](https://developer.blender.org/docs/handbook/building_blender/)
before attempting any Blender core build.

## Development roadmap

1. **Workspace and boundary:** stabilize crate manifests, C ABI, generated header, CMake
   integration, and cross-platform CI.
2. **UI foundation:** establish a host that shares Blender's Vulkan context, the shared
   theme/XML preset, and the region lifecycle for new studio tools. Keep Blender's native
   interface fully available.
3. **Content tools:** implement the VSE, tiled paint/bake, material graph, and font workflows
   as independently testable Rust subsystems.
4. **Media and interoperability:** add audio/upscaler runtime adapters, robust interchange,
   and Dōri IPC with versioned messages and failure handling.
5. **Core integration and release:** integrate tested subsystems with Blender's RNA,
   Depsgraph, Cycles/EEVEE, and Audaspace boundaries; verify packaging on Linux, Windows,
   and macOS.

## Licensing

Blender++ follows Blender's GPL-3.0-or-later licensing unless a specific file states otherwise.
Dependencies and adaptations must remain license-compatible and preserve upstream notices.
MIT/Apache-2.0 `storytold/*` adaptations must not carry ArtCraft trademarks or brand assets
(`docs/brand/`, `LICENSE-brand.txt`). The optional FSR and Steam Audio runtime integrations
must remain dynamically loaded and separately documented with their applicable terms.
The project name and branding are provisional and tracked in the open
[renaming issue #1](https://github.com/NaMgAl-Studio/blender-plus-plus/issues/1).

Reference repositories used during development are stored beside this checkout in `_refs/`;
they are not part of this Git repository.
