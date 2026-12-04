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
| Painting and materials | Texture paint, bake tools, shader nodes | 8K UDIM/PBR layers and procedural graphs; stream cooked results to Blender `Image`/`ImBuf` datablocks and Principled BSDF sockets |
| Fonts and rendering | Blender font support; Cycles and EEVEE | Deterministic font catalog; planned EEVEE/Cycles FSR 4.1 and Temporal-OIDN/HIP integrations |
| Audio and interchange | Audaspace playback and audio strips | Steam Audio/Embree hooks; role-tagged strips/speakers; Dōri proxy, FCPXML, transport, marker and SMPTE BWF-stem round-trip |

## Workspace architecture

The Rust workspace lives in `extern/bpp_rust/`; each crate is an isolated integration surface.
The initial implementation provides data models, validation, and ABI scaffolding. GPU
compositing, editing tools, vendor SDK behavior, and full UI regions remain phased work.

| Crate | Planned boundary |
| --- | --- |
| `bpp-ffi` | Typed Blender datablock handles, Depsgraph dirty masks, C ABI, and C++ bridge |
| `bpp-egui-host` | Studio-tool overlay in Blender's active Vulkan swapchain/command buffer, sharing its `VkDevice` and `VkQueue` |
| `bpp-theme` | Shared palette/widgets plus the Dōri default Blender XML theme preset |
| `bpp-vse` | Linear-light VSE composition, NLE editing, effects, keyframes, metering and interchange |
| `bpp-paint` | UDIM/PBR paint data and baking; stream cooked outputs into Blender `Image`/`ImBuf` and Principled BSDF sockets |
| `bpp-matgraph` | Tileable graph and `.sbs`/`.mcmat` model; stream cooked outputs into Blender `Image`/`ImBuf` and Principled BSDF sockets |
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

## Planned Vulkan, upscaling, and theme integration

These are concrete design targets, not features implemented by the current scaffold. The
`bpp-egui-host` renderer is intended to draw into Blender's active Vulkan swapchain and
command buffer through `egui-ash` or `egui-wgpu`, sharing Blender's `VkDevice` and `VkQueue`.
It must not create another device, queue, swapchain, or frame loop. Native `bl_ui` panels and
Blender editors stay intact. `bpp-paint` and `bpp-matgraph` will stream cooked outputs into
Blender-owned `Image` (`ImBuf`) datablocks and Principled BSDF sockets through the FFI/RNA
update path.

The optional `amd_fidelityfx_upscaler_vk.so` and Temporal-OIDN plan is:

- **EEVEE** (`source/blender/draw/engines/eevee/`): scale internal `RenderBuffers`
  (`color_tx`, `depth_tx`, `vector_tx`) to a 0.50–0.67 preset; apply Halton(2, 3) sub-pixel
  jitter in `Camera::sync` / `View::sync`; pass sampled-usage `VkImage` handles into
  `ffxDispatch` before the viewport blit, avoiding CPU readback and memory copies.
- **Cycles/HIP** (`intern/cycles/device/hip/`): run the scaled-resolution motion-reprojection
  EMA pass using `PASS_MOTION` and `PASS_DEPTH` with YCoCg variance clamping, then denoise
  with `OIDNDenoiserHIP`. The proposed external-memory route shares Color, Depth,
  MotionVectors, and UpscaledOutput images via `vkGetMemoryFdKHR`,
  `hipImportExternalMemory`, and `hipImportExternalSemaphore` (`OPAQUE_FD`) for in-place
  FSR 4.1 dispatch. Allocation compatibility and synchronization need platform validation.

`bpp-theme` will export Dōri's palette (`#6d9ac7`, `#1269cc`, `#51eefc`, `#ffffff`,
`#303030`), sharp-edged monochrome borders, zero-transparency panels, and rotary-knob /
phosphor-scope metrics to both `egui::Visuals` and Blender's generated XML preset at
`scripts/presets/interface_theme/Douri_Default.xml`. Integrate the default under
`release/datafiles/colormanagement/` and bake its defaults into `userdef_default_theme.c`.
The preset styles Blender's native UI; it does not replace it.

## Planned Blender ↔ Dōri round-trip

VSE audio strips and 3D `Speaker` objects will carry Audio Role/Subrole tags: `Dialogue`,
`Foley`, `SFX`, `Score`, and `Ambience`. `bpp-bridge` will export `.fcpxml` plus a
timecode-burned proxy reference video. Dōri will group Tracks/Buses by role, lock the proxy to
its Global Video Track with cut markers, and return SMPTE-timestamped BWF stems for snapping
onto Blender's timeline. Transport frame/timecode, loop ranges, scene markers, and live Steam
Audio (`libphonon.so`) listener/source transforms are planned to sync over
`/tmp/douri_blender.sock`. The IPC worker must keep socket I/O off real-time audio callbacks.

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
