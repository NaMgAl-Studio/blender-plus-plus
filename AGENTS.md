# AGENTS.md — Blender++ Development Guide

Read this guide before changing Blender++ core or Rust workspace code. The project is a
hybrid Blender fork: keep Blender's existing data, evaluation, build, and platform contracts
intact while the Rust workstation layer is developed alongside it.

## Project architecture

Blender++ combines the Blender 5.3 C++20 core and its Vulkan/HIP-capable rendering stack with
a Rust and `egui` workstation UI and supporting subsystems. The long-term rendering direction
co-develops NaMgAI's Cycles/EEVEE NPR and volumetric-smoke work; this repository's current
scaffold does not imply those renderer changes are already implemented.

| Path | Responsibility |
| --- | --- |
| `source/blender/` | Blender application, data model, RNA, dependency graph, and editors |
| `intern/cycles/` | Cycles path-tracing renderer and device backends |
| `intern/audaspace/` | Audio playback and Blender audio integration |
| `scripts/startup/bl_ui/` | Existing Python UI panels, menus, and editor layouts |
| `extern/bpp_rust/` | Rust workspace, `egui` host, subsystem crates, C ABI, and CMake integration |

The native Blender interface remains intact: do not replace or remove `scripts/startup/bl_ui/`,
the 3D Viewport, Outliner, Properties, Node Editors, or other native editors. `bpp-theme`
provides a Blender XML preset to visually align the existing interface. `bpp-egui-host` mounts
cross-platform (Linux, Windows, macOS) regions only for new studio tools (`bpp-paint`,
`bpp-matgraph`, `bpp-vse`, and `bpp-fonts`) and lightweight `bpp-upscale`/`bpp-bridge` controls.
These regions augment Blender; they are not replacements for its existing panels or editors.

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

The Blender++ core is GPL-3.0-or-later; new dependencies and adapted code must be compatible.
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

Use runtime `dlopen`/platform-equivalent loading for the optional
`amd_fidelityfx_upscaler_vk` integration and Steam Audio (`libphonon`). Keep vendor SDKs
optional and avoid linking proprietary or separately licensed binaries into Blender++ by
default. Record attribution and license changes with any future adapted code.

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
