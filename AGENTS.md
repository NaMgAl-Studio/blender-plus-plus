# AGENTS.md: Blender++ development guide

## Working scope

Keep Blender's data, evaluation, build, and platform contracts intact. Use the
[implementation blueprint](docs/IMPLEMENTATION_RESEARCH.md) for subsystem contracts and
the [hybrid engine architecture](docs/HYBRID_ENGINE_ARCHITECTURE.md) for landed P1 code,
P1-P5 boundaries and the hybrid ray tracing proposal. Use the [roadmap](docs/ROADMAP.md)
and [reference audit](docs/AUDIT_REFS.md) for dependencies and acceptance criteria.

- Keep `_refs/` outside the repo and untracked. Leave those checkouts and the Dōri checkout
  read-only after cloning. Use the local planning archive as reference; document decisions
  in English and distinguish historical evidence from tests run on this branch.
- Keep `.github/README.md` a byte-for-byte copy of `README.md`. If Git ignores the mirror,
  stage it with `git add -f .github/README.md`.
- Do not create `CLAUDE.md` or commit generated build output, credentials, vendor binaries,
  or reference checkouts.

## Project architecture

The core is Blender 5.2.2. The repository includes Cycles/EEVEE hybrid diagnostics and
fixtures, the Rust scaffold, and a local FSR provider build command. Blender 5.3.0
(`02f0899d`) is the comparison target. The mixed production renderer, studio regions,
GPU dispatch, and audio round-trip are planned.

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

## Backports and ports

Start with the [ranked 5.3 backports](docs/IMPLEMENTATION_RESEARCH.md#blender-53-backport-priorities):
native VSE ripple and Blade, UV bake coverage, compositor strip inputs, and standard
OpenTimelineIO. Reconcile the Vulkan backend and EEVEE material lighting nodes with the
hybrid patches separately. Take the required upstream dependencies, DNA/RNA versioning,
and fixtures with each backport. Check existing `.blend` files, undo, and the relevant native
behavior before relying on the change.

Prefer a native implementation where it fits the workflow better without losing required
behavior. Use bounded ArtCraft slices for gaps such as masked UDIM layers, tileable texture
cooking, FCPXML and the verified font catalog. Keep Blender's editors and datablocks
authoritative; do not import a standalone app shell or a second project model.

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

## Hybrid renderer

`BLENDERPP_HYBRID` is a diagnostic entry point. Follow the
[hybrid milestones](docs/ROADMAP.md#hybrid-renderer-milestones), with P2a supplying the
diagnostic host for P1. P1 remains open; partial fixture passes do not close a phase.
The [hybrid engine architecture](docs/HYBRID_ENGINE_ARCHITECTURE.md) is the detailed
source for landed commits, proposed HZB/Vulkan ray-query/Cycles BVH work, cache ownership,
and Temporal-OIDN/FSR reconstruction.
The [P1–P5 synthesis and archive contracts](docs/IMPLEMENTATION_RESEARCH.md#p1-p5-roadmap-and-archive-contracts)
distinguish the planning archive's historical Windows evidence from verification on this
branch. The archive reports P1 in progress, not accepted; do not treat an archived
component capture or P2a diagnostic scaffold as production evidence.

- Use the existing material routing and scheduler. Preserve source node graphs, dispatch
  by material within one scene, and write each contribution once to the shared Film.
  Keep the native EEVEE and Cycles modes independent. Do not substitute composited Beauty
  images for shared visibility, shading or volume transport.
- Keep hit, sample and generation identity across adapter calls. Reject stale results on
  edits or cancellation. Report unsupported geometry, shading or device capabilities
  instead of silently switching executors or dropping work.
- Use the [P1 runner](tests/python/hybrid_render_tests.py) for its documented scope.
  Record the executable, device, settings, references and raw undenoised output. Compare
  single-engine fixtures with stock and mixed cases with independent references. A
  diagnostic pass, expected rejection or archived capture does not qualify a new build.

## P1–P5 roadmap and port boundaries

The local planning archive is read-only source material; its decision register records
38 confirmed choices and 18 still-open follow-ups. Confirmation does not mean the feature
is implemented or accepted. The English synthesis in
[`docs/IMPLEMENTATION_RESEARCH.md`](docs/IMPLEMENTATION_RESEARCH.md#p1-p5-roadmap-and-archive-contracts)
is the working contract:

| Stage | Scope and Rust workspace alignment |
| --- | --- |
| P1 | Prototype and validate the hybrid NPR/volumetric renderer: one scene/render, per-material EEVEE/Cycles execution, shared visibility/transport, and one Film. |
| P2 | Integrate host data and ownership through `bpp-ffi`; the minimal P2a diagnostic host may support P1 experiments but does not satisfy P1. |
| P3 | Production render integration: `bpp-upscale` and `bpp-egui-host`, sharing Blender's Vulkan context and retaining explicit native fallback. |
| P4 | Feature/plugin union: `bpp-paint`, `bpp-matgraph`, `bpp-vse`, `bpp-fonts`, `bpp-audio`, and `bpp-bridge`. |
| P5 | Cross-platform packaging, device coverage, lifecycle stability, and production acceptance. |

Preserve approved compatibility decisions: D01-B keeps source-compatible shadows for old
projects and enhanced RGB shadows for new projects; D03-C keeps source-compatible and
enhanced node semantics explicit; D14-B evaluates discrete backend animation at shutter
sample time, with an exact key boundary taking the new value; D12-A/D13-A select EEVEE as
the factory and no-scene material default; D20-B uses the host plus independently enabled
compatibility extensions rather than third-party source patches. D22-B is Windows-first
without dropping other platforms. D31-B requires 24 hours/1,000 lifecycle cycles for
release stability. Numeric quality thresholds and performance targets remain unaccepted
until measured on the declared references; the 30 Hz UI and warm first-current-epoch P95
of 250 ms are targets, not verified results.

The P1 handoff requires versioned request/response identity, epoch/generation and sample
state, explicit executor and unsupported-case reporting, and a full rebuild as the
correctness reference for incremental invalidation. Do not lose ray/path state or silently
drop/re-route work. The archived handoff leaves full mixed-media, shadow, secondary-path,
geometry, shutter/lens, cancellation, quality and formal `ALL` gates open; keep each
follow-up open until its acceptance evidence is recorded. Archive dates, binaries and
captures are historical and do not establish the state of this branch.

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
  Keep `Camera::sync` unjittered for velocity and apply the provider's Halton(2, 3) offset in
  `ShadingView::update_view`. Use `VK_IMAGE_USAGE_SAMPLED_BIT` input images and a distinct
  storage output. Schedule `ffxDispatch` before viewport compositing as a render-graph
  compute node with explicit barriers and lifetimes. Keep native rendering available
  when the provider or device capabilities are missing.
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
Setup uses [Astyyyyy/fsr4-vk at `b0125ea`](https://github.com/Astyyyyy/fsr4-vk/tree/b0125ea9798633750f83ebabbc00279bcb49d8dd)
to verify the DLL hash, extract model weights, and translate DXIL to Vulkan SPIR-V.
Never load the SDK DLL as code.
Build in the ignored Rust `target/fsr4-vk/` tree, never in `_refs/`. Load only the generated
`amd_fidelityfx_upscaler_vk.so` (no `lib` prefix) or `amd_fidelityfx_upscaler_vk.dll` from
its explicit path. Do not commit or ship the input, extracted assets or generated provider.
The [provider contract](docs/IMPLEMENTATION_RESEARCH.md#provider-abi-and-device-eligibility)
requires Blender to enable descriptor buffers, buffer device address, synchronization2,
and the selected model's features when creating its Vulkan device. FP8 also needs
compatible float8 and cooperative matrices. Building the library does not enable viewport
dispatch.
Keep Steam Audio (`libphonon`) optional and dynamically loaded. Record attribution and
license changes with future ports.

## Auto-updater and release delivery

The updater and signed release-manifest pipeline are P5 design targets, not implemented
features. Follow [`docs/IMPLEMENTATION_RESEARCH.md`](docs/IMPLEMENTATION_RESEARCH.md#auto-updater--release-delivery)
and the P5 acceptance list in [`docs/ROADMAP.md`](docs/ROADMAP.md#release-evidence).
Generate target-specific manifest metadata from final archives with `bpp-xtask`; verify
the Ed25519 signature before trusting URLs and verify the archive digest before extraction.
Never ship the signing key or accept unsigned fallback assets.

Run polling, downloads, signature/hash verification, and staging in bounded background
workers, not render/audio loops. Only update user-owned portable installs. Detect distro
and package-manager ownership and do not self-overwrite system-managed files. Stage only
the release-owned `bin/`, `lib/`, and versioned data trees; preserve `config/`, `NOTICE`,
`COPYING`, and user-built FSR/Steam Audio providers. Use a detached helper on exit, a
journaled same-filesystem rename transaction, a retained backup, and first-start health
check rollback. Derive repository, binary, asset, install, and config names from release
configuration for rename readiness.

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

For Blender core changes, use focused CMake checks and the narrowest applicable tests
with a suitable Blender binary. Do not run a full Blender C++ build for Rust or
documentation changes. For documentation-only edits, check links and the README
mirror if you changed it.
