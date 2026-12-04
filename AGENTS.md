# AGENTS.md — Blender++ Development Guide

Read this guide before changing Blender++ core or Rust workspace code. The project is a
hybrid Blender fork: keep Blender's existing data, evaluation, build, and platform contracts
intact while the Rust workstation layer is developed alongside it.

## Project architecture

Blender++ adds a Rust and `egui` studio-tool layer to the Blender C++20 core. Blender 5.3 is
the integration target; this branch has the Blender 5.2.2 core and NaMgAI's initial
Cycles/EEVEE hybrid rendering patches. See the
[`implementation blueprint`](docs/IMPLEMENTATION_RESEARCH.md) for the landed hooks and
remaining NPR, smoke, Vulkan/HIP and audio work. The [roadmap](docs/ROADMAP.md) defines
phase dependencies and the evidence needed to move beyond P1 diagnostics.

Check the [5.3 backport priorities](docs/IMPLEMENTATION_RESEARCH.md#blender-53-backport-priorities)
before porting ArtCraft code. Prefer a native 5.3 implementation when it exists and gives
the workflow better Blender data, undo or render integration without losing required
behavior. Keep imports and kernels that fill a tested gap. Include upstream DNA/RNA
versioning and fixtures when backporting changes to saved data.

| Path | Responsibility |
| --- | --- |
| `source/blender/` | Blender application, data model, RNA, dependency graph, and editors |
| `intern/cycles/` | Cycles path-tracing renderer and device backends |
| `extern/audaspace/`, `source/blender/blenkernel/intern/sound.cc` | Audio playback and Blender audio integration |
| `scripts/startup/bl_ui/` | Existing Python UI panels, menus, and editor layouts |
| `extern/bpp_rust/` | Rust workspace, `egui` host, subsystem crates, C ABI, and CMake integration |

The native Blender interface remains intact: do not replace or remove `scripts/startup/bl_ui/`,
the 3D Viewport, Outliner, Properties, Node Editors, or other native editors. `bpp-theme`
defines theme tokens and prototypes the XML preset. Mount `bpp-egui-host` only in new studio
regions (`bpp-paint`, `bpp-matgraph`, `bpp-vse`, and `bpp-fonts`); put upscaler and bridge
controls inside those tools. Keep native UI available if the Vulkan host is unavailable.

## Data ownership and C++ conventions

- Treat DNA as Blender's serialized data contract. Do not add runtime-only state to DNA
  structs or change their layout without the required `.blend` compatibility review.
- Define reflected properties and update behavior through RNA. Keep UI access, animation,
  and library-override metadata consistent with the relevant RNA definitions.
- The Depsgraph evaluates copies of original data and should only recompute affected
  dependents. Rust receives opaque, generation-checked handles and dirty flags; it never
  owns, frees, or dereferences Blender DNA pointers.
- Follow surrounding Blender C/C++ style, `.clang-format`, naming, ownership, and allocator
  conventions. Keep public C APIs explicit and avoid unsafe C string functions.
- Preserve Blender's existing render-thread and job-system boundaries. Do not perform UI,
  filesystem, or blocking work in render/audio loops.

## Planned Vulkan, render, and datablock integration

The following are design targets, not features implemented by the current Rust scaffold. Keep
the native Blender UI and rendering paths intact while these adapters are developed.

- `bpp-egui-host` should render into Blender's active region framebuffer using the Vulkan
  render graph, command buffer and shared `VkDevice`/`VkQueue`. Do not create a second
  device, queue, swapchain or frame loop.
- `bpp-paint` and `bpp-matgraph` should stream completed GPU outputs into Blender-owned
  `Image`/`ImBuf` datablocks and Principled BSDF sockets. Route data changes through the
  versioned FFI and RNA/Depsgraph update path; do not make Rust the owner of Blender data.
- **EEVEE / FSR 4.1.1 target:** scale `RenderBuffers` (`combined_tx`, `depth_tx`, `vector_tx`)
  to a provider-reported quality size, nominally 0.50–0.67 of the display dimensions.
  Keep `Camera::sync` unjittered for velocity and apply Halton(2, 3) in
  `ShadingView::update_view`. Use `VK_IMAGE_USAGE_SAMPLED_BIT` input images and a distinct
  storage output. Schedule `ffxDispatch` before viewport compositing as a render-graph
  compute node with explicit barriers and lifetimes.
- **Cycles / HIP and Temporal-OIDN target:** under `intern/cycles/device/hip/`, run the
  motion-reprojection EMA pre-filter at scaled resolution using `PASS_MOTION` and `PASS_DEPTH`
  with YCoCg variance clamping, then denoise through the `DEVICE_HIP` branch of
  `OIDNDenoiserGPU`. Probe Linux `OPAQUE_FD` memory/semaphore sharing on the same GPU before
  handing render-sized images to Vulkan for FSR. Use an explicitly supported GPU buffer
  handoff or retain native display when image import is unavailable. Verify ownership,
  synchronization and teardown before enabling this path.

## Planned Dōri-matched theme

Export Dōri-derived swatches (`#6d9ac7`, `#1269cc`, `#51eefc`, `#ffffff`, `#303030`) and
the opaque, sharp-edged panel tokens from `bpp-theme` into `egui::Visuals` and the Blender
preset at `scripts/presets/interface_theme/Douri_Default.xml`. Keep knob/scope metrics in
studio widgets. Generate `release/datafiles/userdef/userdef_default_theme.c` with
`tools/utils/blender_theme_as_c.py` from saved preferences; leave OCIO files alone.

## Planned Blender ↔ Dōri audio and IPC

- Add Audio Role/Subrole tags (`Dialogue`, `Foley`, `SFX`, `Score`, `Ambience`) to VSE audio
  strips and 3D `Speaker` objects.
- `bpp-bridge` should export `.fcpxml` plus a timecode-burned proxy reference video. Dōri
  groups Tracks/Buses by role, locks the proxy to its Global Video Track with cut markers,
  and exports SMPTE-timestamped BWF stems that snap back onto Blender's timeline.
- Synchronize transport frame/timecode, loop ranges, scene markers, and live Steam Audio
  listener/source transforms to Dōri's spatial mixer over `/tmp/douri_blender.sock`.
- Keep IPC versioned and bounded. Audio callbacks must not perform socket I/O, allocate,
  block, or take unbounded locks; marshal state through a non-real-time worker.

## Rust and UI conventions

- Prefer small, documented crates with explicit ownership and error types. Use `cargo fmt`,
  the workspace lints, and safe Rust by default.
- `egui` is immediate-mode: derive each frame from current model state, route edits through
  explicit commands, and avoid keeping duplicate authoritative Blender data in the UI. Keep
  studio-tool widgets accessible, localized where the host supports localization, and
  responsive across Linux, Windows, and macOS. Leave Blender's native editors and Python
  panels in place.
- The Rust workspace currently uses `egui 0.38`, `wgpu 30`, and `ash 0.38`. Audited
  `storytold/*` UI crates use `egui 0.37`; adapt their reusable widgets deliberately rather
  than importing their `eframe` shells or their patched `egui` fork. Keep `wgpu 30` aligned;
  reference crates that create their own `wgpu::Instance`/`Device` must be adapted to share
  Blender's Vulkan context. `bytemuck 1`, `image 0.25`, and `thiserror 2` are upstream
  dependencies but not current direct workspace dependencies; add them only when needed.
  No direct `anyhow` dependency was found in the audited workspaces.
- The render and audio hot paths must be bounded and allocation-free after setup. Prepare
  buffers and GPU resources outside the loop; do not lock, log, allocate, or access the
  filesystem in a real-time callback.
- Keep C ABI structs `#[repr(C)]`, version the interface, validate handles and enum values,
  and use status codes instead of unwinding or panicking across FFI. Use `cxx` for typed
  C++/Rust bridges and `cbindgen` for the stable C header; do not pass Rust-owned containers
  or references across an ABI boundary.
- Dynamic optional integrations (upscaling and Steam Audio) are loaded at runtime. Missing
  vendor libraries must produce an explicit unavailable/error result, not a fake success.

## Licensing and external integrations

Keep Blender and the hybrid patches' per-file SPDX notices. The Rust workspace is
GPL-3.0-or-later; new dependencies and adapted code must be compatible with their intended
distribution.
Before adapting a reference crate, follow the per-repository review in
[`docs/AUDIT_REFS.md`](docs/AUDIT_REFS.md). For MIT OR Apache-2.0 `storytold/*` code, preserve
the applicable `LICENSE-MIT`, `LICENSE-APACHE`, `NOTICE`, `ATTRIBUTION.md`, and any
file-specific license/attribution. Do not redistribute ArtCraft marks or brand assets:
exclude each upstream `docs/brand/` directory and `LICENSE-brand.txt`; remove product logos,
icons, and ArtCraft-only names/copy from any selected UI code. Verify the selected files for
`ArtCraft`, `artcraft`, and `LicenseRef-ArtCraft-Trademark` before porting. Craft Fonts assets
have per-family OFL-1.1 terms and reserved font-name rules; retain each font's license and
attribution with any asset that is separately approved for bundling. Steam Audio's SDK is
Apache-2.0, but its third-party inventory includes separate terms; retain `LICENSE.md`,
`TRADEMARK_RIGHTS.md`, and `core/THIRDPARTY.md`, and do not bundle vendor binaries by default.

### FSR: one SDK DLL, local provider build

From `extern/bpp_rust/`, run:

```sh
cargo run -p bpp-xtask -- setup-fsr4 "/path/to/amd_fidelityfx_upscaler_dx12.dll"
```

The only vendor input is the Windows SDK 2.3.0 DLL (FSR 4.1.1.2740), even on Linux.
The pinned [Astyyyyy/fsr4-vk](https://github.com/Astyyyyy/fsr4-vk) setup verifies its hash,
extracts model weights and translates DXIL to Vulkan SPIR-V. Never load the SDK DLL as code.
Build in the ignored Rust `target/fsr4-vk/` tree, never in `_refs/`. Load only the generated
`amd_fidelityfx_upscaler_vk.so` (no `lib` prefix) or `amd_fidelityfx_upscaler_vk.dll` from
its explicit path. Do not commit or ship the input, extracted assets or generated provider.
The [provider contract](docs/IMPLEMENTATION_RESEARCH.md#provider-abi-and-device-eligibility)
requires checks against Blender's enabled device features and the selected model before
dispatch. A successful build only produces the library. Keep Steam Audio (`libphonon`)
optional and dynamically loaded as well. Record attribution and license changes with
future ports.

## Verification

Run checks from `extern/bpp_rust/` for Rust changes:

```sh
cargo fmt --all -- --check
cargo check --workspace
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
cargo run -p bpp-xtask -- headers
```

Configure the Rust CMake integration without building the Blender C++ application:

```sh
cmake -S extern/bpp_rust -B extern/bpp_rust/build-check
```

For changes to Blender core, use the narrowest applicable Blender tests and CMake
configuration checks. Do not compile the complete Blender C++ codebase as part of routine
Rust scaffold verification.

Keep `_refs/` outside this repository and untracked. Never create `CLAUDE.md` or commit
generated build output, credentials, vendor binaries, or reference checkouts.
