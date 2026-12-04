# Blender++ implementation research

The comparison target is [stock Blender 5.3](https://developer.blender.org/docs/release_notes/5.3/).
The [upstream 5.3 release tree](https://github.com/blender/blender/tree/d76c863a8a2d6d34d4d0e4efff0c03ea88d36981)
reports 5.3.1 RC. This branch still starts from the `bab2de37` Blender 5.2.2 snapshot with
NaMgAI's hybrid renderer patches. Paths below name the hooks in this checkout; review their
5.3 equivalents during the rebase. The Rust workspace has models, FFI scaffolding and the
DLL-only setup command. The studio tools and runtime integrations below are implementation
targets.

## ArtCraft ports and the 5.3 capability gap

Keep Blender's `Main`, DNA, RNA and Depsgraph authoritative. A Rust tool reads a revisioned
snapshot and returns commands or cook results tagged with the datablock handle and generation.
Validate the generation, editability and undo scope on Blender's main thread. Route changes
through existing RNA/operator helpers, then let Blender tag the affected IDs and notify
editors. Discard stale results after undo, reload or datablock deletion.

Use the [reference audit](AUDIT_REFS.md) to choose files and preserve per-file notices. The
reference renders and tests are fixtures to evaluate before adoption. Leave the app, CLI and
web entry points, routing, file dialogs, brand assets and patched `eframe`/`egui` shells
upstream. Port widgets against this workspace's `egui`, and replace standalone GPU device
creation with the shared host described below.

### TextureCraft: layered UDIM/PBR painting (`bpp-paint`)

Stock Blender already has tiled images, projection and 2D painting, brush assets, UV editing
and mesh-to-image baking. Reuse its brush input, UV selection, Image Editor, image I/O and bake
operators. The gap is an editable stack per texture set: paint/fill layers, masks and blend
modes that drive multiple PBR channels at once, including mesh-map-driven masks across UDIMs.
Start with `texturecraft/crates/core/src/layer.rs`, `crates/compose/src/texture_layer.rs` and
`crates/bake/src/bake_paint_map.rs`. Defer `.spp`, bundled smart-material assets and the
standalone viewport/export shell.

1. Associate layer metadata and the source mesh/UV layer with the original Blender material.
   Store layer inputs as referenced images, not a second scene database. Key dirty rectangles
   by texture set, PBR channel, UDIM and generation. Start at small tile sizes; use bounded
   per-tile memory and an 8K tile stress fixture before advertising 8K projects.
2. Start with CPU compose into host-owned output buffers. Create one `IMA_SRC_TILED` `Image`
   per channel with `BKE_image_add_tile`. Set the tile on `ImageUser`, pair
   `BKE_image_acquire_ibuf` with `BKE_image_release_ibuf`, and copy the dirty rectangle into
   the `ImBuf` storage with the image's declared color space and alpha convention. Use
   `BKE_image_mark_dirty` and `BKE_image_partial_update_mark_region` (or full update for resize);
   invalidate the display buffer as in `rna_Image_update`. Use the native image paint undo
   tile-delta path and tag the affected shading IDs. See [BKE_image.hh](../source/blender/blenkernel/BKE_image.hh)
   and [paint_image_2d.cc](../source/blender/editors/sculpt_paint/mesh/paint_image_2d.cc).
3. Move compose and custom bakers to compute jobs on Blender's device after CPU parity.
   Adapt `texturecraft/crates/render/src/headless.rs` out of the port. Use Blender-owned
   textures for live preview; a scheduled readback only when committing CPU pixels to
   `ImBuf` for saving/packing is acceptable. Never alias device memory as `ImBuf` pixel data.
   Check save/reload, stroke undo across a tile seam, and matching paint/material previews.

### MaterialCraft: tileable graph cooking (`bpp-matgraph`)

Keep native shader nodes, node groups, preview rendering, Asset Browser and material
assignment. Blender can already build procedural shaders and bake them. The gap is a
resolution-aware, tileable *texture* graph with image-valued intermediates, reusable
parameters and `.mcmat` package interchange between tools. Port the graph model and
`crates/eval/src/graph_execution.rs` plus the relevant `crates/formats/src/material/` readers
from MaterialCraft. Accept only a tested subset of `.sbs`; report unsupported operators and
dependencies with node IDs. Exclude its standalone graph shell, external SBS runtime, and
library assets whose redistribution has not been reviewed.

Cook a topologically sorted graph, caching by output socket, inputs, parameters, frame,
tile, resolution and color role. First run CPU golden tests against a bounded upstream graph
set; use the same Blender texture/`ImBuf` bridge as painting for GPU cooking. Compile only
known operations to Blender GPU compute. A canceled or unsupported cook leaves the last
complete material in place and reports why.

Share one binding operator between paint and graph output. It creates a managed node group
around `ShaderNodeTexImage` links into the [Principled BSDF declaration](../source/blender/nodes/shader/nodes/node_shader_bsdf_principled.cc).
Bind by socket identifier, not numeric position: color-managed base color and emission go
to `Base Color` and `Emission Color`; linear data goes to `Metallic`, `Roughness` and `Alpha`.
Decode tangent-space normals with a Non-Color texture and `ShaderNodeNormalMap` before
`Normal`. For packed ORM, split channels explicitly; ambient occlusion has no Principled
input. Make AO multiplication opt-in and route height to a bump or material displacement
node, not a color socket. Reuse the UV map, preserve user-owned links, and make installation
and removal undoable graph edits. Test both Cycles and EEVEE, including a mixed color/data
material and a missing UDIM.

### FilmCraft: finishing and interchange for VSE (`bpp-vse`)

Stock 5.3 already has ripple insert/trim/delete, the blade tool, retiming, F-Curves,
scopes, compositor strips/modifiers and initial OpenTimelineIO import/export. Keep those
features, FFmpeg media I/O, the Sequencer UI and the compositor. Do not duplicate an OTIO
exporter, native transitions or the standalone FilmCraft timeline. The gap is an integrated
FCPXML workflow, strip-focused value *and velocity* controls, BS.1770 loudness/true peak,
caption generation and tested finishing effects that are missing from native VSE. Start
with FilmCraft's `crates/interchange/src/fcpxml.rs` (1.9–1.11 dialects),
`crates/audio-dsp/src/loudness.rs` and `crates/time/src/lib.rs`. Defer unsupported interchange
like `.prproj`, plug-in hosting and any Whisper model distribution.

- Map FCPXML assets and connected clips to native movie, image, sound and meta strips using
  the shared implementation behind `SequenceEditor.strips.new_movie/new_image/new_sound`
  in [rna_sequencer_api.cc](../source/blender/makesrna/intern/rna_sequencer_api.cc). Use
  strips' source trims, channel, speed and exclusive end; keep rational source time until
  committing a frame-based edit. Write strip settings and animation through RNA, using
  `sequence_editor.strips_all` paths for F-Curves. Reuse Blender's rename handling,
  relation/cache invalidation and `NC_SCENE | ND_SEQUENCER` notifications. Show a loss report
  for nonrepresentable edits.
- Implement supported missing effects as compositor node-group presets on the existing
  `STRIP_TYPE_COMPOSITOR` or compositor modifier path first. New native kernels, if needed,
  belong behind [sequencer render and cache ownership](../source/blender/sequencer/intern/render.cc).
  Process a Blender-owned `ImBuf` or compositor GPU texture in scene-linear space with the
  correct premultiplication; keep OCIO display transforms at preview/output. Run surface
  effects on the shared device through Blender's graph. Keep VSE `Strip` and frame caches
  authoritative and invalidate only the changed intervals.
- Edit native F-Curves from the velocity view by converting slope/influence edits back to
  keyframe handles. Meter the Audaspace mix and role buses; ordinary peak meters or a waveform
  are not loudness readings. Run caption inference off the UI/audio threads and convert reviewed
  cue times to `TextStrip` ranges or subtitle export. Compare native VSE and ported output
  on cuts, retimes and color-managed effects, with one undo step per edit.

### Craft Fonts: reproducible font selection (`bpp-fonts`)

Keep Blender's `VFont`, BLF/FreeType, built-in fonts, font packing and text shaping. Stock
Blender can load a face for a text curve or VSE title; the gap is a shared catalog with
script coverage, an exact face hash and source/license metadata for reproducible titles.
Port the manifest/parser contract from `craft-fonts/crates/craft-fonts/src/parse.rs`. Defer
the embed features, bundled fonts, alternate layout engine and upstream test crate. Opt-in
manifests need a verified file hash, path below the configured font root and a per-family
license. Honor OFL reserved names if modifying a face.

Resolve the chosen face through `BKE_vfont_load_exists` and assign it through RNA to Blender
text curve styles or `TextStrip.font`. Blender owns the ID, missing-font diagnostics, packing
and updates; [effect_text.cc](../source/blender/sequencer/intern/effects/effect_text.cc) already
bridges `VFont` to BLF for VSE text. Store the catalog key alongside the native assignment for
interchange. Use the hosted `egui` atlas for picker samples only, on the same Vulkan device;
the atlas is never the source for a Blender text datablock or an exported title. Test an
absent font, a substituted file with the same family name and title reload from a packed file.

## FSR 4.1.1 provider and setup

The build uses [Astyyyyy/fsr4-vk at `b0125ea`](https://github.com/Astyyyyy/fsr4-vk/tree/b0125ea9798633750f83ebabbc00279bcb49d8dd).
Get `amd_fidelityfx_upscaler_dx12.dll` version **4.1.1.2740** from
[AMD FidelityFX SDK 2.3.0](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/releases/tag/v2.3.0),
under `Samples/Upscalers/FidelityFX_FSR/dx12/x64/Release/`. Use this Windows DLL on Linux too.
The SDK defaults to separate terms; its license explicitly lists this exact DLL as an MIT
exception. See the upstream [third-party notices](https://github.com/Astyyyyy/fsr4-vk/blob/b0125ea9798633750f83ebabbc00279bcb49d8dd/THIRD_PARTY_NOTICES.md).
The checkout, input DLL, extracted payloads and generated libraries stay out of Git and releases.

```sh
cd extern/bpp_rust
cargo run -p bpp-xtask -- setup-fsr4 "/absolute/path/to/amd_fidelityfx_upscaler_dx12.dll"
```

The command supports native x86-64 Linux and Windows. Have Git, Python 3.10+ (3.14+
or the `zstandard` Python package), `llvm-objdump`, CMake 3.22.1+ and a C++20 build toolchain
on `PATH`. Linux needs Vulkan development headers/loader; on Windows use a Visual Studio
developer shell (`python` on `PATH`). Network access is needed for the pinned source and
submodules. The command creates a separate scratch checkout under `extern/bpp_rust/target/fsr4-vk/`,
initializes recursive submodules, runs upstream setup and builds the native Release target.
It prints the absolute path to `amd_fidelityfx_upscaler_vk.so` (no `lib` prefix) or
`amd_fidelityfx_upscaler_vk.dll` under `source/build/blender-plus-plus/provider/`. A failed job
does not publish an artifact. The full `_refs/fsr4-vk` clone is for reading; setup never uses it
as a build or asset directory. No second vendor input or prebuilt Vulkan provider is needed.

Upstream implementation, in build order:

1. `tools/setup.py` calls `tools/extract/sdk.py` to check SHA-256
   `d0dcccc74a43c44ba435b7a369b456e0970d8a4464e4bd683119b374f2c9fb46`. It maps PE sections
   and validates selected DXBC containers without loading the DLL. The FP8 extractor uses
   `llvm-objdump` to locate the model passes and copies preset weight banks with merged
   initializers. The INT8 extractor copies its weight banks and uses SDK selector tables
   to emit pass/tier/preset/flag variants and their dispatch metadata.
   `tools/extract/extract.py` also extracts endpoints and RCAS, then records a per-file
   manifest under `assets/extracted`.
2. `tools/convert/convert.py` builds host utilities from the pinned `dxil-spirv` and
   SPIRV-Tools submodules. The converter CLI translates the DXIL in the DXBC blobs; the
   FP8 path also uses the converter's C shared library for the SPD exposure shader.
   It validates the stock assets against the reference catalog. `tools/patches/patch.py`
   applies shared and OS/model-specific SPIR-V rewrites, validates the results and
   installs them by manifest hash. Build tools are not runtime provider dependencies.
3. CMake runs `tools/assets/embed.py`, embeds the verified weight bank and per-shader
   Zstandard payloads into ELF assembly or Windows resources, and links the
   `amd_fidelityfx_upscaler_vk` target against the Vulkan loader. `src/provider/provider.cpp`
   exports `ffxCreateContext`, `ffxDestroyContext`, `ffxConfigure`, `ffxQuery` and `ffxDispatch`.
   Upstream can also build a Windows DLL with MinGW-w64 from Linux; the Blender++ setup
   command builds for the current host.

The Rust loader accepts an explicit absolute path to the generated provider. The render
adapter still needs typed ABI bindings from the matching headers and the provider's Vulkan
backend create descriptor. Resolve all required symbols and query the provider/version
before creating a context; report failure in the UI and keep the built-in render path.

### EEVEE: Vulkan render-graph integration

Start with the viewport's single-eye Combined path. Leave final render, passes, panoramic
views and viewport compositor paths on native resolution/temporal accumulation until tested.
Own a provider context and persistent display-size output per view, along with a frame-slot
ring retired on Blender's submission timeline. Before device creation, extend
[GHOST's Vulkan setup](../intern/ghost/intern/GHOST_ContextVK.cc) to negotiate the provider's
required device features, notably `VK_EXT_descriptor_buffer`, and its required entry points.
Use INT8 where supported; choose FP8 only with enabled float8/cooperative-matrix features
and a passing provider query. Stock Vulkan support alone does not qualify the device.

1. At `Instance`/`ShadingView` setup, match the provider's queried quality sizes (nominal
   scale 0.50–0.67) to the display extent. Acquire `RenderBuffers` at the internal size
   and keep the present target at full size. The branch's color buffer is `combined_tx`,
   not `color_tx`. `Camera::sync` keeps the unjittered projection for culling/velocity;
   `ShadingView::update_view` applies Halton(2, 3) minus half a pixel via the existing
   `Film::pixel_jitter_get` hook, once per presented sample. Convert to NDC with `2*j/extent`
   and pass the same offset to FFX in render pixels. Never jitter velocity twice.
2. After scene shading and transparency, before `film.accumulate` and before display
   transforms/overlays, dispatch from [ShadingView::render](../source/blender/draw/engines/eevee/eevee_view.cc).
   Use `combined_tx` (`RGBA16F` scene-linear), `depth_tx` (the branch uses D32F/S8; pass the
   depth aspect), and `vector_tx` with an accepted RG/RGBA format. Resolve camera/background
   motion in the producer for FSR; the velocity shader stores previous-minus-current in XY.
   Calibrate `motionVectorScale` and flip Y if required by image origin so a one-pixel
   translation reprojects in the right direction. Record depth inversion, near/far/FOV,
   render/output extents, positive pre-exposure and frame delta in ms. Query whether a
   1×1 exposure image is required. Generate a common reactive/transparency mask for
   emissives, disocclusion and smoke; the pinned provider rejects two distinct masks.
3. In the Vulkan backend, declare an external compute node with explicit accesses and
   layouts. Get the images through `VKTexture::vk_image_handle()`; allocate inputs with
   `VK_IMAGE_USAGE_SAMPLED_BIT` and output with storage plus sampled usage. Have the
   render-graph recorder call `ffxDispatch` on Blender's `VkCommandBuffer` outside
   dynamic rendering: inputs are `SHADER_READ_ONLY_OPTIMAL`/FFX `COMPUTE_READ`, output
   is `GENERAL`/`UNORDERED_ACCESS`. Track the post-dispatch barrier for sampling the output
   into the native viewport. No queue submission or wait-idle from the provider adapter.
   Keep input references beyond `RenderBuffers::release` until the frame retires.
4. Bypass native temporal accumulation on those frames. Feed FSR equal-sized render
   inputs and a direct storage output; do not opt into its staging-output path.
   Use exact-size exposure inputs or an explicit exposure image to avoid its padded-color
   copy. That is zero-copy at the Blender/provider boundary; FSR still owns its private
   compute history. Reset both histories on resize, camera/scene cuts, topology/scale
   changes, nonsequential seeks and backend switches. Fall back without losing a usable
   viewport if the dispatch reports an error.

Acceptance: Vulkan validation clean on native Linux and Windows, no CPU readback or staging
copy in a GPU trace of the supported path, unchanged native modes with FSR off, and captures
for pans, hard cuts, edge transparency and smoke. Use the
[Blender Vulkan render graph guide](https://developer.blender.org/docs/features/gpu/vulkan/render_graph/)
for submission and resource lifetime.

### Cycles: HIP temporal prefilter, OIDN, Vulkan handoff

Start with Linux, single-GPU interactive rendering at render resolution. Schedule the
prefilter in the HIP queue after film pass normalization, before the existing GPU denoise
task. `PASS_MOTION` is four components with a separate weight; use the previous-frame
pair and invalidate zero-weight vectors. Read `PASS_DEPTH`, Combined and denoising albedo/
normal guides with the film's stride and sample counts. Ensure the required motion/depth
passes are allocated internally via [scene/film.cpp](../intern/cycles/scene/film.cpp);
the depth stored for Cycles reconstruction must be converted to the FSR depth convention.

- Reproject an immutable previous history with current-to-previous motion, excluding
  jitter already represented in the motion. Reject out-of-frame, invalid-depth and
  disoccluded samples with depth and normal thresholds. In YCoCg clamp the previous
  sample to current 3×3 `mean ± k*sqrt(variance + epsilon)` bounds, then do a bounded
  motion/confidence-dependent EMA with current radiance; reset rejected pixels to current
  color. Use separate ping-pong pre-OIDN history to avoid accumulating OIDN blur. Reset
  on the same discontinuities as EEVEE; reject coverage changes for volume/transparent
  pixels that lack reliable motion.
- `OIDNDenoiserHIP` is the integration role, not an existing class name. Reuse
  [OIDNDenoiserGPU's `DEVICE_HIP` path](../intern/cycles/integrator/denoiser_oidn_gpu.cpp),
  which creates an `oidnNewHIPDevice`, and use its existing RT filter, HDR color and
  albedo/normal guide contract for the prefiltered buffer. Establish a tested same-stream
  handoff or explicit completion/dependency before the HIP pack/interop stage; the current
  HIP OIDN device is created with a null stream. Never signal Vulkan based on host enqueue
  alone.
- [HIP graphics interop](../intern/cycles/device/hip/graphics_interop.cpp) currently
  registers OpenGL buffers and leaves Vulkan unimplemented. Add a Vulkan-owned interop
  allocation pool. Match `VkPhysicalDeviceIDProperties.deviceUUID` to the HIP device and
  query external memory and semaphore capabilities for each format/usage. Allocate with
  `VkExternalMemoryImageCreateInfo`/`VkExportMemoryAllocateInfo` and dedicated allocation
  if required. Export via `vkGetMemoryFdKHR` and `vkGetSemaphoreFdKHR` (`OPAQUE_FD`);
  import with `hipImportExternalMemory` and `hipImportExternalSemaphore`. Track fd ownership
  at each successful import, and free HIP mappings/imports before destroying Vulkan objects.
- Target shared Color, Depth and MotionVectors images; Vulkan writes the distinct
  UpscaledOutput image, which only needs export if a HIP consumer will read it. Prove
  matching external image layout and `hipExternalMemoryGetMappedMipmappedArray` support
  on the target ROCm driver before enabling that path. OIDN still takes linear buffers;
  a HIP pack kernel writes the agreed image representation. If optimal images cannot
  be mapped, use exportable linear buffers with `hipExternalMemoryGetMappedBuffer` and
  a Vulkan compute pack to FSR images. That fallback stays GPU-local but is not zero-copy.
- Use one acquire and one release semaphore per in-flight slot (opaque-fd binary
  first). Vulkan releases to `VK_QUEUE_FAMILY_EXTERNAL` and signals HIP; the HIP stream
  waits, finishes the packed writes and signals Vulkan. Add the waits/signals to the
  Blender render-graph submission and reacquire before `ffxDispatch`. Use timeline
  semaphores only after an explicit capability and handle-type check. Retire slots on
  completion before reuse, resize or shutdown. Keep display output on Vulkan; never
  alias it with the input.

Acceptance: stable moving silhouettes and animated volumetrics, no camera-cut carryover,
repeatable pass normalization, no writes into an in-flight slot, and successful
resize/device-mismatch fallbacks. If HIP, OIDN or external synchronization is unavailable,
retain Cycles' normal denoiser/display and say which optional stage is off. Stock 5.3's
NVIDIA DLSS viewport denoiser is a separate feature.

## Cycles and EEVEE: primary NPR, independent GI and heterogeneous smoke

NaMgAI (Yang Jimin) already landed the hybrid contracts/material routing (`f1188042`),
EEVEE source lighting and volume observers (`7daa099a`), Cycles dispatch/volume hooks
(`17bb7e8f`) and P1 fixtures (`8b2f9083`). Rebase those contracts first; do not create a
second hybrid engine. Assign each contribution once through
[hybrid_contract.hh](../source/blender/render/hybrid/hybrid_contract.hh) and
[hybrid_scheduler.hh](../source/blender/render/hybrid/hybrid_scheduler.hh), preserving the
source material/backend, view and sample identity and selected shadow policy.

1. Preserve EEVEE's existing [`ShaderNodeShaderToRGB`](../source/blender/nodes/shader/nodes/node_shader_shader_to_rgb.cc)
   and `closure_to_rgba_forward`/hybrid variants. Use an explicit Cycles export/compiler
   path in `intern/cycles/blender/shader.cpp` and the Cycles SVM graph for the same Shader,
   Color and Alpha socket contract. For the first version compile one acyclic closure
   subgraph and one consumer stage; reject unsupported nested graphs explicitly.
2. At the first visible camera surface (preserving transparent continuation), evaluate
   that closure at the Cycles hit. Schedule its direct/shadow evaluation through
   [hybrid_surface.h](../intern/cycles/kernel/integrator/hybrid_surface.h) and
   [hybrid_dispatch.h](../intern/cycles/kernel/integrator/hybrid_dispatch.h), then resume the
   color stage with the scene-linear light result, alpha and shadow visibility. Apply toon
   ramps to this value. Keep per-hit and pass identity for deferred responses; never reuse
   a screen-space color lookup for a secondary ray.
3. Evaluate an independently selected physical BSDF for bounce sampling, MIS, indirect GI,
   reflections and volume lighting. Start with the unstyled input closure as the GI
   default; expose an opt-in override after material RNA/versioning review. Track primary
   stylized radiance and indirect throughput separately. Do not put the converted color
   into emission where it would light the scene again. Validate with shared-light targets
   and a reflective witness plane; changing a primary ramp must not change indirect energy.
4. Keep Cycles' [heterogeneous integration](../intern/cycles/kernel/integrator/shade_volume.h)
   and native volume-stack bounds/majorants, adaptive or fixed stepping, phase sampling
   and RNG. Use [hybrid_volume_path.h](../intern/cycles/kernel/integrator/hybrid_volume_path.h)
   for path segments and `hybrid_volume_coefficients.h` for typed coefficient queries from
   EEVEE's [volume observer](../source/blender/draw/engines/eevee/eevee_hybrid_volume.cc).
   Map evaluated smoke/OpenVDB grids by object and spectrum; preserve density, emission,
   extinction, phase and ray interval endpoints as sources move. Compose a front volume
   interval as `L_front + T_front * L_behind`, with one owner for each interval and
   shadow/indirect contribution. Do not march the same interval in both engines.

Extend `tests/python/hybrid_render_tests.py` and the P1 native volume, source-node and shadow
fixtures for ramps/alpha, moving and overlapping smoke, empty volumes and backend switches.
Check the default no-hybrid renders against upstream, then compare CPU and HIP Cycles and
EEVEE source semantics before enabling temporal reconstruction for hybrid frames.

## Minimal egui host and Dōri theme

Use [Blender's region types](../source/blender/blenkernel/BKE_screen.hh) for opt-in studio
regions: layered painting, graph cooking, VSE finishing and font selection. Upscaler and
bridge controls belong within those tools. Leave `scripts/startup/bl_ui/`, the window manager,
editor types and default keymaps intact. Region init creates an `egui::Context`; feed it
DPI-scaled local input/IME and clip rectangles, consume events only within the region, and
return platform actions and edit commands to Blender's main thread. Dispose on region
exit/file reload; no separate main loop, OS window or presentation owner.

On Vulkan, borrow the physical device, `VkDevice`, `VkQueue`/family and function dispatch
from `GHOST_ContextVK::getVulkanHandles` via Blender's `VKDevice`. Start with an ash-backed
renderer for egui meshes/texture deltas. Queue uploads and clipped draw packets for the
active Blender region framebuffer. Schedule them with `VKContext`'s render graph so the
same queue and command-buffer lifecycle order atlas uploads, tool compute and drawing before
the window composite. Do not instantiate a wgpu device for any port or submit directly to
the queue; GHOST and `VKDevice` own presentation and queue synchronization. Fence atlas,
descriptor and transient buffers through device/region recreation. Apply sRGB UI colors
once at the correct compositor stage. If Blender is not running Vulkan (including native
Metal on macOS), keep the native UI and report the hosted renderer as unavailable.

Take the palette swatches from Dōri's `theme.rs`, `sound_library.rs`, `daw_knob.rs` and
`widgets.rs` as design inputs: `#6d9ac7` quiet accent, `#1269cc` selection, `#51eefc`
active/focus, `#ffffff` foreground and `#303030` groove/outline. The Blender++ panel
variant uses alpha 255, radius 0 and a one-pixel monochrome border. This is a new preset;
some Dōri controls have rounded corners or translucent active fills. Keep knob and
phosphor-scope metrics in the studio widgets; native Blender only receives the tokens its
theme schema can express.

Make `bpp-theme` the source for both `egui::Visuals` and a complete
`scripts/presets/interface_theme/Douri_Default.xml` based on `Blender_Dark.xml`. Map
`ThemeUserInterface.panel_back`, `panel_sub_back`, `panel_outline`, `panel_roundness`,
`editor_outline_active` and `ThemeWidgetColors.roundness` using their RNA color arities.
Apply the preset in a temporary Blender preferences directory using a compatible prebuilt
Blender, save `userpref.blend`, and run
[`tools/utils/blender_theme_as_c.py`](../tools/utils/blender_theme_as_c.py) on that file.
Commit the generated `release/datafiles/userdef/userdef_default_theme.c` when the preset
is accepted. `release/datafiles/colormanagement/` is for OCIO and is unchanged. Verify
XML import, factory defaults and contrast at multiple DPIs without changing layouts.

## Steam Audio and Dōri interchange

### Spatialization and roles

Use [BKE_sound_update_scene / BKE_sound_update_scene_listener](../source/blender/blenkernel/intern/sound.cc)
and [sequencer sound updates](../source/blender/sequencer/intern/sound.cc) as the bridge from
evaluated Depsgraph transforms and `SoundStrip`/`Speaker` settings to Audaspace. Translate
Blender units, orientation and velocity into a tested Steam Audio coordinate basis. Capture
the active listener, opted-in 3D sources and acoustic mesh snapshots on Depsgraph updates.
Diff geometry by generation; never walk Blender data from the audio thread.

Dynamically load the approved `libphonon` SDK, check its ABI and create an `IPLContext`,
scene, simulator and HRTF on a worker. Start with `iplSimulatorRunDirect`; use Embree
only when the installed SDK supports it, and stage reflection/bake work separately.
Use the worker's bounded snapshots of listener/source transforms, occlusion and simulation
outputs. Add an Audaspace `ISound`/`IReader` adapter near its existing binaural/convolver
readers, using preallocated `IPLAudioBuffer` blocks and `iplDirectEffectApply` /
`iplBinauralEffectApply`. Adapt the callback block size with a bounded FIFO and account
for latency. Keep simulation, allocation, SDK load and IPC off the callback. Bypass
double attenuation/panning for spatial sources; leave ordinary 2D tracks and native
Audaspace fallback intact.

Add stable `Dialogue`, `Foley`, `SFX`, `Score` and `Ambience` role IDs plus optional
subrole to `SoundStrip` and `Speaker` RNA (not `Sound`, which may serve several strips).
Use a default/unassigned state for legacy files; wire copy, undo, `.blend` versioning and
RNA update/override behavior before release. Publish stable clip/source IDs and roles
with the evaluated mix data. Dōri maps roles to Tracks/Buses without implicitly making
every strip a spatial source.

### File round-trip and live transport

1. Export a supported `.fcpxml` dialect using the FilmCraft mapping, with media URLs,
   clip/role IDs, source trims and cut markers. Render a constant-frame-rate reference
   proxy with a burned-in SMPTE label from the same frame origin and rate. Include
   a manifest for project/scene UUID, rational FPS, start frame, timecode origin,
   drop-frame flag and audio sample rate. Dōri imports the clips by role and pins the
   proxy and cut markers to a proposed read-only Global Video Track. Dōri already
   models SMPTE in `crates/prowave-engine/src/tempo_map.rs`; the proxy and FCPXML
   importer still need work on its side.
2. Extend Dōri's `crates/prowave-engine/src/offline.rs` WAV writer to the BWF variant.
   Export each role bus with a `bext.TimeReference` (64-bit samples since midnight at
   the stem's rate), plus the role/clip ID and matching origin manifest. SMPTE drop-frame
   changes label numbering, not sample rate. On Blender import compute
   `relative_samples = time_reference - origin_samples` with signed integer math.
   Convert to scene frames using `relative_samples * fps_num / (stem_rate * fps_den)`.
   Add the floored frame offset to the scene start. For a new sound strip, store the
   remaining positive delay in seconds in `SoundStrip.sound_offset`, accounting for the
   decoded sound-source offset. Preserve the integer timestamp for re-export. Validate
   source offsets and duration, and report missing timestamps, incompatible origins
   and unresolved media before editing. Test
   23.976, 29.97 drop-frame, nonzero scene starts and a waveform impulse at a cut.
3. Use `/tmp/douri_blender.sock` for opt-in Linux/Unix live sync. Extend `bpp-bridge`'s
   bounded length-prefixed JSON envelope with handshake/capabilities, project/scene ID,
   revision and monotonic sequence number. Sync frame/subframe and SMPTE origin,
   play/pause/seek, loop bounds, markers and listener/source matrices. Elect one
   transport writer per session; drop stale messages/coalesce transforms and do not
   echo applied updates back to the sender. Bind with user-only permissions, authenticate
   the local peer UID, and refuse to unlink a socket not owned by this session/user.
   Keep file paths inside the chosen interchange root after resolving them. Use a
   non-real-time worker and a bounded handoff to the main thread/audio engine; on
   disconnect both apps retain local control. Reconnect with a snapshot and test
   version mismatches, stale sessions and a saturated queue.

## Landing order and verification

Land the Rust ABI/host lifetime and font catalog first, followed by paint and material
bindings. Add VSE interchange and role/scoping work once they share a timing model.
Keep FSR, HIP interop, NPR and Steam Audio behind separate opt-in switches until their
native test matrices pass. For render changes, use focused Blender fixtures and
Vulkan/HIP validation captures; for audio, add callback allocation and underrun tests.
The scaffold's checks are `cargo check --workspace`, `cargo test --workspace` and
`cargo fmt --all -- --check` from `extern/bpp_rust/`. Those checks do not validate a
provider build or GPU dispatch.
