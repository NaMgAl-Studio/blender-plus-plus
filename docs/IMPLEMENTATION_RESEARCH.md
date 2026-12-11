# Alloy implementation research

The comparison target is [Blender 5.3.0 at `02f0899d`](https://github.com/blender/blender/tree/02f0899d78e374b63e7181d9061e1f7ab03419cc).
See the [5.3 release notes](https://developer.blender.org/docs/release_notes/5.3/) for the
upstream feature list. This branch starts from the `bab2de37` Blender 5.2.2 snapshot with
first-party hybrid renderer scaffolding. Relative source links name hooks in this checkout;
upstream commits identify the changes to evaluate. On `main`, the 10 Blender 5.3 backports,
`bpp-updater`, `bpp-bridge`, the ArtCraft crates (`bpp-paint`, `bpp-matgraph`, `bpp-fonts`,
`bpp-vse`, `bpp-audio`), `bpp-upscale` (opt-in EEVEE FSR 4.1.1 INT8 & Cycles HIP
Temporal-OIDN), `bpp-deform`, and `bpp-inference` + the four Manga compositor nodes are
landed. The shared Vulkan host and the expanded native studio layouts bring
[status.svg](status.svg) to `37 / 44` tracks. `BLENDERPP_HYBRID` P1–P5 production
transport remains open.

The exact landed P1 code, P1-P5 execution map, decision register, and proposed
EEVEE HZB/Vulkan ray-query/Cycles BVH pipeline are documented in
[HYBRID_ENGINE_ARCHITECTURE.md](HYBRID_ENGINE_ARCHITECTURE.md). That document distinguishes
implemented contracts and shaders from production renderer work that is still open.

## Blender 5.3 backport priorities

> **Status — Landed on `main`:** All 10 prioritized Blender 5.3 backports (3D Gaussian Splats across core/Geometry Nodes/EEVEE/Cycles, VSE ripple editing and Blade 2.0, editable VSE compositor strips, native OpenTimelineIO import/export, conservative UV texture baking, Vulkan 1.1 baseline/default readiness, EEVEE material lighting nodes, scene compositor stack, Principled dispersion, and Cycles glass/transmission anisotropy) are landed on `main` (PRs `#3`–`#15`, `#17`). The technical notes below are preserved as implementation records.

Choose the native 5.3 implementation when it exists and fits the Blender workflow better:
one set of datablocks and undo records, an existing render or cache path, or a verified
quality gain. Compare the operations the tool needs, including file round-trips. Keep a
bounded ArtCraft implementation where Blender has no equivalent or the native path loses
required behavior. Take dependency and migration changes with each feature; the linked
commits are source references, not a cherry-pick sequence.

1. **VSE ripple editing, then Blade 2.0.** The fork has Expand overlap handling and
   Split/Box Blade. Backport the
   [ripple framework](https://github.com/blender/blender/commit/dd1f6182197df5c1ad80ce2248452c8f0f0b071a)
   and [Ripple Delete](https://github.com/blender/blender/commit/19f51d25b159a36ec309438b1d56bd49b87302fe)
   with the scene tool settings, overlap versioning, transform code and native
   operator/keymap changes. Follow with the
   [Blade rewrite](https://github.com/blender/blender/commit/011d9adbe07c64db64aa0677a3ddd3c1093a07a9)
   and its [temporary tool switch](https://github.com/blender/blender/commit/2d186b8c494cf3be429647fcb4b3dc1057ffae5a)
   prerequisite. Use `sequencer/intern/strip_transform.cc` and the `space_sequencer`
   operators as the edit owner. FilmCraft's `crates/edit/src/lib.rs` applies razor and
   ripple to its own `Sequence`/`ClipId` graph; porting it would require a second model
   or translating edits and undo back to Blender. Verify locked channels, connected
   A/V, retiming keys, markers, meta strips, cancel and undo in a 5.2.2 `.blend`.
   Test Clear Ranges on and off: when on, Ripple Delete can cut intersecting strips
   outside the selection. Measure the separate
   [movie-reader cache](https://github.com/blender/blender/commit/4d6a448ec8e203a080b276c34ae73fb91078d088)
   at repeated cuts before considering FilmCraft's playback/cache paths.
2. **Conservative texture baking.** The fork still uses `zspan_scanconvert` for
   bake coverage. Take the upstream
   [conservative rasterization and margin changes](https://github.com/blender/blender/commit/3b7e5cb19269e97601848b69b2544668aafdbb94)
   in `source/blender/render/intern/{bake,multires_bake,texture_margin,zbuf}.cc` together.
   Use Blender's bake operator for supported passes so evaluated meshes, UVs and image
   targets stay native. Test thin UV triangles, adjacent-face margins and UDIM seams
   against the old bake and the 5.3 reference. TextureCraft's `BakePasses` shares a
   fitted cage across mesh-map passes and supports regional bakes; keep those pieces
   only for mask inputs or authoring controls the native operator cannot supply.
3. **Editable VSE compositor effects.** The fork already renders compositor strips
   and modifiers but lacks the 5.3
   [effect and transition inputs](https://github.com/blender/blender/commit/fcd70e93bc3ea6ae63f0a176e56eb6c56260081f).
   Bring the per-strip input properties, RNA and node-interface update code along with
   `sequencer/intern/effects/effect_compositor.cc` and the native strip properties UI.
   A scene-linear Blender node group can run in the existing compositor with native
   keyframes and cache invalidation, without FilmCraft's separate effect renderer.
   The fork already has Glare's Bloom mode; use it for ordinary glow. The
   [5.3 Bloom preset](https://github.com/blender/blender/commit/91482a60ac298c51f9ae1b47478e2f09ff9979c9)
   is a bundled asset change. Check the asset and its inputs independently of the
   scene compositor migration. Verify per-strip overrides on a shared group, undo,
   copy/reload, input edits, alpha and preview/final output. Keep FilmCraft effect
   algorithms only where a representative graph cannot reproduce the result.
4. **Native OpenTimelineIO for standard timelines.** The fork has no `io/otio`
   module. Backport the [exporter](https://github.com/blender/blender/commit/60c91ee3f7509be546c16987d331b45cff35a136)
   and [importer](https://github.com/blender/blender/commit/bf1d8fdc067f31aac4a0e12a537d8c314452cf1e)
   with the release's `WITH_OPENTIMELINEIO` dependency/package configuration,
   `editors/io/io_otio_ops.cc` and native `io/otio` round-trip tests. Use this path
   for `.otio`: it creates real strips in an undoable import, preserves supported native
   properties and carries foreign metadata. FilmCraft's JSON adapter round-trips its
   `metadata.filmcraft` fields (for example, effect keyframes and track state) in its own project model.
   Treat those fields as a compatibility fixture, not as proof that Blender evaluates
   them. Test clips, gaps, markers, nested strips, transitions, subframe sound offsets,
   fractional rates and loss reports for unsupported media or edits. Add a targeted
   mapping only where those tests identify a loss the workflow needs fixed. Keep
   FilmCraft's FCPXML mapping for the Dōri round-trip; native OTIO does not implement it.
5. **Vulkan compatibility before optional GPU tools.** Reconcile the fork's GHOST
   and GPU backend with the [5.3 Vulkan 1.1 baseline](https://github.com/blender/blender/commit/e3a49cdebcc7692e495e3309804325771aea38d5)
   before extending device creation for the host, FSR or HIP interop. This keeps
   ArtCraft compute on Blender's active device and retains native fallback paths.
   Test device recreation, synchronization and fallback on Linux and Windows before
   adopting [5.3's default backend change](https://github.com/blender/blender/commit/19fbdee9f57cd75e347c9f79f2179b87b3bfcde1)
   (Linux and non-ARM Windows). A device eligible for Blender's Vulkan backend is
   not necessarily eligible for FSR or Vulkan/HIP sharing.
6. **EEVEE material lighting nodes for native NPR authoring.** Backport
   [Light Accumulation, Light Info, Light Evaluation and Shadow Raycast](https://github.com/blender/blender/commit/c3f2d1fb6789a8cf545573efcfc4f19647843832)
   with the light Attribute mode and
   [Light Space transforms](https://github.com/blender/blender/commit/3bcf2d172c1f879561b600d02707617912d22c7d).
   The fork has Shader to RGB and hybrid source hooks but lacks these per-light authoring
   nodes. Use the native shader graph, light loop and render fixtures in
   `tests/files/render/lighting_nodes/` instead of a studio preview shader dialect for
   those effects. Reconcile `eevee_light.cc`, `eevee_surf_hybrid.bsl.hh` and the shader
   compiler with the existing hybrid routing. Test linked light attributes, shadow masks,
   and forward/deferred materials with hybrid on and off before exposing the nodes in a
   hybrid material. The nodes do not implement Cycles primary-ray closure evaluation
   or indirect GI separation.

### Follow-on backports

- **Scene compositor stack and playback.** The release
  [replaces the single scene compositor group](https://github.com/blender/blender/commit/a45205780d1a94a7c526792e1578f6603c5e3dbe)
  and adds [playback caching](https://github.com/blender/blender/commit/0f5669bbfb1891e08790ef8e0c8a83d4c789fbb1)
  and [GPU scheduling improvements](https://github.com/blender/blender/commit/431235eb02ca8a24093678bc4f2d6837b0bdfbcd).
  Keep that migration separate from VSE strip controls and the first FSR integration.
  Check legacy scene node trees, linked groups, cache invalidation and viewer/Render Result
  behavior before changing the scene data model.
- **Native transmission.** Use 5.3's
  [Principled dispersion](https://github.com/blender/blender/commit/f15daf81bf7c0729761ca81fc0ad0ee07b602bc5)
  and [Cycles glass/transmission anisotropy](https://github.com/blender/blender/commit/0fdaf6be0eb35211c7856e96f233bf258eb3885b)
  when a material needs them, instead of cooking a view-dependent refraction effect
  to textures. Carry the socket/versioning changes and Cycles SVM/OSL paths together.
  Test zero/default settings in old materials, SVM/OSL results and per-engine behavior
  before the managed material binding exposes these controls. This work does not
  replace MaterialCraft's resolution-aware texture graphs.
- **Defer separate render and authoring features.** Stock 5.3's NVIDIA DLSS viewport
  denoiser does not cover the HIP/OIDN or FSR paths. The 5.3
  [volume grid nodes](https://developer.blender.org/docs/release_notes/5.3/geometry_nodes/#grids)
  are useful for authoring smoke inputs, but leave heterogeneous ray stepping and
  hybrid volume ownership with the renderers. Neither is a prerequisite for the first
  studio-tool release.

## ArtCraft ports and the 5.3 capability gap

Keep Blender's `Main`, DNA, RNA and Depsgraph authoritative. A Rust tool reads a revisioned
snapshot and returns commands or cook results tagged with the datablock handle and generation.
Validate the generation, editability and undo scope on Blender's main thread. Route changes
through existing RNA/operator helpers, then let Blender tag the affected IDs and notify
editors. Discard stale results after undo, reload or datablock deletion.

Use the [pinned crate and widget audit](AUDIT_REFS.md#pinned-studio-port-map) to choose files
and preserve per-file notices. Leave the app, CLI and web entry points, routing, file dialogs,
brand assets and patched `eframe`/`egui` shells upstream. Treat the reference tests and
renders as evidence to check, not redistributable fixtures. Port against this workspace's
`egui`, on Blender's device.

| Phase | Native editor surfaces | What the hosted region adds |
| --- | --- | --- |
| 1 | Image, 3D View, Shader/Node, Graph and Sequencer headers | Opt-in region renderer, DPI input, text/IME, clipped geometry and managed texture deltas; no datablock mutation in the host smoke UI. |
| 2 | Texture Paint workspace: narrow native `T` toolbar, Tool Header, bottom Asset Shelf, Properties > Active Tool | Texture Sets, channels, hierarchical layers and mask effects in the `N` sidebar. Asset search stays at the bottom; native Brush Asset, color and falloff stay in Properties. |
| 3 | `Texture Graph` tree mode in the Node Editor and Material Graph workspace | Procedural texture canvas, frames/reroutes, parameter controls, per-node thumbnails and cancelable cook. No lighting/BSDF palette. |
| 4 | Graph Editor canvas, Sequencer sidebar, Text/VSE font properties, VSE Finishing workspace | Native F-Curve velocity edits, role meters, captions and interchange, verified face specimens and supported feature/axis preview. |

### TextureCraft: layered UDIM/PBR painting (`bpp-paint`)

Stock Blender already has tiled images, projection and 2D painting, brush assets, UV editing
and mesh-to-image baking. Reuse its brush input, UV selection, Image Editor, image I/O and
bake operators with the 5.3 coverage fixes above. The gap is an editable stack per texture
set: paint/fill layers, masks and blend modes that drive multiple PBR channels at once,
including mesh-map-driven masks across UDIMs.
Start with `texturecraft/crates/core/src/layer.rs`, `crates/compose/src/texture_layer.rs` and
`crates/bake/src/bake_paint_map.rs`. The pinned checkout does not read Substance Painter
`.spp` projects; the studio rejects them explicitly. Export individual PBR and mask maps
instead. No bundled smart-material assets or standalone viewport/export shell are used.

The Texture Paint studio adds Projection/Stencil, Eyedropper, Vector Path, Marquee, Lasso,
Polygon and UV Island tools alongside Blender's native paint tools. The two native Asset
Shelves offer current-file catalogs with procedural sphere previews for Cast Iron, Copper,
Brushed Steel, Rust and Wood. Flow and Spacing sit in the native Tool Header. The hosted
sidebar manages texture sets, channels, layer folders and ordered mask effects. The seven
mesh maps, material recipes and masks cook on the CPU into Blender-owned float UDIMs.
Selecting or creating a set binds its channels to the active material while preserving
user shader links. Dirty rectangles from paint strokes update those bound images in the
same native image undo step.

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
   tile-delta path and tag the affected shading IDs. On texture-set creation and selection,
   bind those output images to the active material using the managed group contract below.
   See [BKE_image.hh](../source/blender/blenkernel/BKE_image.hh)
   and [paint_image_2d.cc](../source/blender/editors/sculpt_paint/mesh/paint_image_2d.cc).
3. Future optimization: move compose and custom bakers to compute jobs on Blender's device after CPU parity.
   Adapt `texturecraft/crates/render/src/headless.rs` out of the port. Use Blender-owned
   textures for live preview; a scheduled readback only when committing CPU pixels to
   `ImBuf` for saving/packing is acceptable. Never alias device memory as `ImBuf` pixel data.
   Check save/reload, stroke undo across a tile seam, and matching paint/material previews.

### MaterialCraft: tileable graph cooking (`bpp-matgraph`)

Keep native shader nodes, node groups, preview rendering, Asset Browser and material
assignment. Use native shaders for lighting-dependent effects and native baking for
supported passes. The gap is a resolution-aware, tileable *texture* graph with image-valued
intermediates, reusable parameters and `.mcmat` package interchange. Port the graph model and
`crates/eval/src/graph_execution.rs` plus the relevant `crates/formats/src/material/` readers
from MaterialCraft. Accept only a tested subset of `.sbs`; report unsupported operators and
dependencies with node IDs. Exclude its standalone graph shell, external SBS runtime, and
library assets whose redistribution has not been reviewed.

The native Node Editor tree switcher includes `Texture Graph`. Its opt-in Vulkan canvas
shows cooked node thumbnails, editable scalars and colors, wires, reroutes and frames.
The material owns the graph and layout; the UI emits generation- and revision-checked
commands. The palette contains texture generators and filters only. It includes periodic
Perlin, Worley, cellular edges and ridged noise, warp and blur filters, normals, curvature,
levels, gradients and masked PBR blending.

The SBS subset handles a single root graph with uniform, image-input and output bridges,
with explicit diagnostics for unsupported nodes, sockets and dependencies. Re-exporting
an unchanged supported import preserves the v3 `source.sbs` payload. Authored Alloy
graphs round-trip in an explicitly identified MCMAT extension; they are not portable SBS
graphs. Blender image inputs and canvas arrangement remain in the `.blend`.

Cook a topologically sorted graph, caching by output socket, inputs, parameters, frame,
tile, resolution and color role. The CPU worker reports node progress and can cancel
before publication. All UDIM tiles must complete before the main-thread operator installs
packed images and updates shader links in a single undo step. A canceled, stale or
unsupported cook leaves the last complete material in place and reports why. A GPU cook
would use the same Blender texture/`ImBuf` bridge as painting.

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

Keep the fork's native retiming, F-Curves, scopes, FFmpeg media I/O and Sequencer UI.
Backport 5.3 ripple editing, Blade 2.0, compositor strip inputs and standard OTIO before
porting overlapping FilmCraft editing or render code. Keep strip edits in Blender.
The VSE Finishing workspace places the Sequencer and a wide Graph Editor together. The
engines use FilmCraft's FCPXML dialect, loudness and rational-time contracts as references;
Blender owns the timeline, F-Curves, undo and playback.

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
- The Graph Editor's **Velocity Curves** canvas plots the active editable F-Curve and its
  derivative in value per second. Handle drags and slope/influence edits write to Blender
  Bezier handles in one undo step. Linear and constant segments are shown; other easing
  modes, modifiers and drivers are not evaluated in the preview.
- **Finishing** measures five role buses (Dialogue, Foley, SFX, Score, Ambience) from a
  bounded, offline 48 kHz stereo Audaspace snapshot. It reports integrated LUFS with
  BS.1770 K-weighting and absolute/relative gates, plus four-phase Annex 2 estimated true
  peak. It is a post-strip analysis of the scene range, not a live device meter, surround
  verifier or spatial mixdown. Driven/NLA volume and pan and pitch-corrected retimes
  must be baked first. Measurements can be canceled and do not change the audible mix.
- **Caption Cues** edits unmuted or muted native top-level Text strips through an undoable
  command and reports locked channels and overlaps. SRT/WebVTT export omits muted cues,
  keeps exclusive end frames, and uses rational time relative to the scene start. Caption
  inference and nested-meta authoring are not included.
- **Interchange** exposes the supported FCPXML subset and the negotiated local Dōri
  playhead controls. It does not add `.prproj`, plug-in hosting, Whisper models or
  automatic proxy/BWF exchange.

### Craft Fonts: reproducible font selection (`bpp-fonts`)

Keep Blender's `VFont`, BLF/FreeType, built-in fonts, font packing and text shaping. Stock
Blender can load a face for a text curve or VSE title; the gap is a shared catalog with
script coverage, an exact face hash and source/license metadata for reproducible titles.
Port the manifest/parser contract from `craft-fonts/crates/craft-fonts/src/parse.rs`. Defer
the embed features, bundled fonts, alternate layout engine and upstream test crate. Opt-in
manifests need a verified file hash, path below the configured font root and a per-family
license. Honor OFL reserved names if modifying a face.

Open **Font Specimens** in native Text or VSE strip properties, then choose a local
manifest and its font root (the checkout root for Craft Fonts). The grid searches family
and style, intersects selected script filters, and rasterizes live sample text using
`liga`, `kern`, `smcp`, `tnum`, and supported variable axes. The worker verifies the
font hash and accompanying license file before building a specimen atlas.

Assignment resolves the verified source bytes through `BKE_vfont_load_exists` and writes
the packed native `VFont` to the text curve or `TextStrip.font` via RNA. Path matches
only reuse a font when its packed bytes also match. OpenType feature and axis controls
affect the specimen, not Blender's title shaping. No catalog assets are bundled.
Tests cover a substituted file, verified face reuse, save/reload from packed bytes, and
glyph/outline changes from a ligature switch and weight axis.

## Gooey reference: compositor and audio features

The read-only audit at [Gooey](AUDIT_REFS.md#source-reference-gooey) identifies native
compositor and audio code worth evaluating. The code is a reference, not a production-ready
port. Keep Blender's compositor, Sound datablocks, Audaspace and Geometry Nodes as the
owners of evaluation and file state.

### TEPD and LFGA compositor nodes

Gooey's `node_composite_tepd.cc` and `node_composite_lfga.cc` use Blender's
`NodeOperation` and compositor registration paths, with matching GLSL compute kernels and
shader create-info. This is the right integration layer if Alloy needs dedicated
operators; do not implement a second compositor in Rust or an `egui` panel.

- **TEPD:** The node accepts an image, bit depth from 4 to 16, and an explicit frame value.
  It hashes pixel coordinates twice, offsets the random values by a golden-ratio Weyl
  phase, forms TPDF as `u1-u2`, quantizes to `2^bit_depth-1` steps, clamps to `[0,1]`,
  and preserves alpha. Port the deterministic CPU/GPU math only after measuring it against
  a float reference. The current kernel has no temporal history or feedback, so describe it
  as frame-varying deterministic dither until sequence tests establish the energy claim.
  Check low/high endpoints, gradients, bit-depth transitions, frame discontinuities,
  CPU/GPU parity and error mean over long sequences. Clamping can bias values near zero
  and one.
- **LFGA:** The node exposes intensity, size and seed. It computes Rec.709 luminance,
  weights noise by `4Y(1-Y)`, adds one scalar value to RGB, clamps negative values and
  preserves alpha. Keep processing in the scene-linear compositor path and verify that
  the luminance coefficients and input/output color spaces match Blender's image contract.
  Test neutral and saturated colors, highlights, alpha, tiled/repeated frames and the
  seed's determinism. The current seed is spatial and static; do not imply moving grain.

For both nodes, retain Blender's standard node serialization, default values, UI sockets
and CPU fallback. Run a small render fixture suite through CPU and GPU compositor backends,
including color-management transforms. Prefer a node group if its output matches the
required result; add a native node only when its explicit controls or performance justify
the maintenance cost.

### Aubio analysis, libtsm and animation helpers

Gooey's current analyzer is not suitable for direct use in Depsgraph evaluation.
`BKE_audio_analysis_evaluate()` reads `SoundWaveform` display extrema rather than decoded
PCM, labels those values as 44.1 kHz input, constructs and destroys Aubio YIN/onset state
for each evaluation, clamps but does not apply the `Smoothing` input, and reports a fixed
120 BPM with heuristic visemes. It also synthesizes a fallback signal when the speaker has
no audio. Before implementing `bpp-audio` analysis:

1. Read decoded samples at their actual sample rate, resample explicitly when an algorithm
   needs a fixed rate, and keep analysis off the audio callback and repeated node evaluation.
2. Cache deterministic windows/features by sound identity, content generation, time range,
   channel and algorithm settings. Invalidate on sound edits, offsets and reload; return
   immutable results to Geometry Nodes and tag dependent IDs on the main thread.
3. Use a persistent analysis worker or offline cache for pitch, onsets and tempo. Define
   scrub, reverse, fractional frame, missing-audio and cancellation behavior. Apply
   smoothing with explicit temporal state and reset rules, or remove that control until it
   is implemented. Treat the existing viseme mapping as a rigging prototype, not phoneme
   recognition.
4. Preserve Aubio's license and selected version. The audited tree vendors Aubio
   `0.5.0-alpha` under GPL-3.0 terms; select and test a supported source release before
   adding a build dependency.

The Python `scripts/modules/libtsm/` code contains actual WSOLA, phase-vocoder, harmonic/
percussive TSM and pitch-shift routines under an MIT notice, with NumPy/SciPy dependencies.
The `GeometryNodeAudioTSM` implementation does not invoke those routines: it returns a
target time and scale ratios, and explicitly discards its Algorithm input. The
`extern/libtsm` gitlink has no declared submodule URL. Restore provenance and dependency
packaging before considering that code. Implement a real time-stretch feature at an
audio/VSE or Audaspace reader boundary, with a bounded worker/cache, rather than describing
a Geometry Nodes time-map output as WSOLA playback. Compare speech, transients, music,
pitch preservation, latency and cache invalidation before selecting WSOLA or a phase
vocoder.

`node_geo_camera_shake.cc` is a procedural helper with fixed motion amplitudes. The
`camera_shakify` add-on uses operators and Action helpers to build camera animation.
Port the native Action/NLA data behavior only if it survives versioning, undo, linked
actions and bake/reload tests. Keep authoring helpers opt-in; do not import preset assets
whose provenance or license is unclear. The later mouth-shape and prop-vibration nodes
are separate helpers, not evidence that the audio analyzer produces reliable visemes.

## FSR 4.1.1 provider and setup

The build uses [Astyyyyy/fsr4-vk at `b0125ea`](https://github.com/Astyyyyy/fsr4-vk/tree/b0125ea9798633750f83ebabbc00279bcb49d8dd).
It is an independent Vulkan provider for FSR 4.1.1 INT8 and FP8 upscaling. Blender still
owns the render inputs, history resets, GPU submission and presentation. The provider
does not supply the Blender integration, temporal denoising or frame generation.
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

1. [`tools/setup.py`](https://github.com/Astyyyyy/fsr4-vk/blob/b0125ea9798633750f83ebabbc00279bcb49d8dd/tools/setup.py)
   calls `tools/extract/sdk.py` to check SHA-256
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
   Upstream can also build a Windows DLL with MinGW-w64 from Linux; the Alloy setup
   command builds for the current host.

### Provider ABI and device eligibility

The Rust loader accepts an explicit absolute path to the generated provider. Use typed
bindings from the pinned FidelityFX headers and
[`CreateBackendVkDesc`](https://github.com/Astyyyyy/fsr4-vk/blob/b0125ea9798633750f83ebabbc00279bcb49d8dd/src/provider/provider.hpp)
(descriptor type `3`) chained onto `ffxCreateContextDescUpscale`. Pass Blender's `VkDevice`,
`VkPhysicalDevice` and `vkGetDeviceProcAddr`. Query the advertised versions, select a version
ID explicitly, then query the selected version from the created context. The advertised
Auto/INT8/FP8 list is not a compatibility check.

- Enable `VK_EXT_descriptor_buffer` with `descriptorBuffer`, plus buffer device address
  and synchronization2, when creating the Blender device. Verify `vkGetDescriptorEXT`,
  `vkCmdBindDescriptorBuffersEXT`, `vkCmdSetDescriptorBufferOffsetsEXT`,
  `vkGetDescriptorSetLayoutSizeEXT` and `vkGetDescriptorSetLayoutBindingOffsetEXT`, plus
  core or KHR `vkGetBufferDeviceAddress`, `vkCmdPipelineBarrier2` and `vkCmdWriteTimestamp2`.
  The provider validates those entry points; Blender must check the enabled feature chain,
  the selected shaders' capabilities and the chosen formats on that device.
- Auto chooses on physical-device support. FP8 needs `VK_EXT_shader_float8`,
  `VK_KHR_cooperative_matrix`, `shaderFloat8`, `shaderFloat8CooperativeMatrix` and
  `shaderFloat16`. The probe looks for compute subgroup `16×16×16` matrices with FP16 and
  FP8 E4M3 inputs and non-saturating FP32 accumulation. Physical support does not prove
  Blender enabled it. Start with explicit INT8 on eligible devices, exercise FP8 separately,
  and require context creation and a validation-clean dispatch on the target driver.
- Query render size and jitter from the provider. It rounds quality-mode render extents
  up, computes the phase count as `int(8 * (display_width / render_width)^2)`, and returns
  `Halton((index % phase_count) + 1, bases 2 and 3) - 0.5` in render pixels. The pinned
  implementation rejects extents below 64 pixels on either axis, output beyond
  `7680×4320`, input larger than output, or a dispatch beyond the context's capacity.
- For the first direct path use scene-linear `RGBA16F` input and a distinct `RGBA16F`
  storage output, render-resolution `RG16F` or `RGBA16F` motion, and `R32F` depth (or
  `D32F`/`D32F_S8` tagged as a depth target, including the stencil tag where present).
  Query exposure requirements after creation: use a sampled `1×1` `R16F`/`R32F` exposure
  or request auto exposure. The resource query does not advertise optional masks, but
  [`dispatch`](https://github.com/Astyyyyy/fsr4-vk/blob/b0125ea9798633750f83ebabbc00279bcb49d8dd/src/provider/provider.cpp)
  accepts one sampled reactive/transparency mask, or the same image in both fields.
  It rejects two different masks. Use `R8_UNORM` for the shared mask.

`ffxDispatch` records into a caller-owned `VkCommandBuffer`; the host still controls
submission. The provider allocates its own history, descriptor/constant buffers and
external image views. The pinned
[`QualityContext`](https://github.com/Astyyyyy/fsr4-vk/blob/b0125ea9798633750f83ebabbc00279bcb49d8dd/src/runtime/context.hpp)
advances through 64 frame slots and uses GPU events to retire internal pipelines and
staging outputs. Serialize each view's context, bound submissions with Blender's
completion values and retain the images until their GPU use completes. Plan resize and
teardown outside the render callback: upstream can call `vkDeviceWaitIdle` on context
destruction and on some fallback image reallocations. Disable debug captures for
normal rendering; they can record copies and perform file I/O. Report missing features
or context failures and keep the native renderer. The setup command and Rust checks
do not validate either model on a live Blender device.

The opt-in EEVEE preview needs `ALLOY_FSR_API_DIR` set at CMake configure time to the pinned
provider's `third_party/fidelityfx-api` directory, and `ALLOY_FSR_PROVIDER` set at launch to
the absolute path of the locally built provider. Use a Vulkan rendered perspective viewport
with overlays off and Pixel Size set to 2. It selects the INT8 Performance model on a
compatible Vulkan 1.3 device. Final renders, hybrid queries, other render passes and
unsupported viewport configurations keep native EEVEE.

`ALLOY_TEMPORAL_OIDN=1` enables the Cycles prefilter in an eligible Linux single-device
HIP preview with GPU OpenImageDenoise and both albedo and normal guides. It does not
change final-render denoising. The preview retains the native Cycles display path; Vulkan
handoff, FP8 and production image-quality qualification remain separate work.

### EEVEE: Vulkan render-graph integration

Start with the viewport's single-eye Combined path. Leave final render, passes, panoramic
views and viewport compositor paths on native resolution/temporal accumulation until tested.
Own a provider context and persistent display-size output per view, along with a frame-slot
ring retired on Blender's submission timeline. Before device creation, extend
[GHOST's Vulkan setup](../intern/ghost/intern/GHOST_ContextVK.cc) to negotiate the features
above. Keep the active device if it lacks the optional feature set and disable FSR.

1. At `Instance`/`ShadingView` setup, match the provider's queried quality sizes (nominal
   scale 0.50–0.67) to the display extent. Acquire `RenderBuffers` at the internal size
   and keep the present target at full size. The branch's color buffer is `combined_tx`,
   not `color_tx`. `Camera::sync` keeps the unjittered projection for culling/velocity;
   `ShadingView::update_view` applies the provider's Halton offset via the existing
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
   into the native viewport. The adapter must not submit separately or wait-idle in
   per-frame work. Keep input references beyond `RenderBuffers::release` until the
   frame retires.
4. Bypass native temporal accumulation on those frames. Feed FSR equal-sized render
   inputs and a direct storage output. Avoid display-resolution motion resampling,
   staging output and the padded-color copy in auto exposure: use render-resolution
   motion and either an explicit exposure image or an exact-size color input for
   auto exposure. The direct path is zero-copy at the Blender/provider boundary; FSR
   still uses private compute history. Reset both histories on resize, camera/scene cuts,
   topology/scale changes, nonsequential seeks and backend switches. A rejected dispatch
   must not present its output or submit a partially recorded provider pass. Report the
   error and resume native rendering.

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

The first-party hybrid work already includes the material routing/contracts (`f1188042`),
EEVEE source lighting and volume observers (`7daa099a`), Cycles dispatch/volume hooks
(`17bb7e8f`) and P1 fixtures (`8b2f9083`). The checked-in
[`BLENDERPP_HYBRID` entry point](../source/blender/render/intern/hybrid_engine.cc)
synchronizes the scene and reports why it cannot yet render it. The diagnostic adapters,
fixture generator and runner cover parts of P1. They do not establish a production
integrator or a passing full interaction matrix.

The hybrid plan v0.6, its v2 phase and decision records, and the October 24 P1 audit
define the target: one scene and one render, with EEVEE or Cycles chosen per material.
Different faces of one mesh can choose different backends through their material slots.
Both participate in visibility, shadows, reflection, transmission, indirect lighting
and media in the same render. Preserve each source node graph and the original engines'
independent modes. Compositing two finished Beauty images or substituting baked textures
for live materials would miss these interactions. The
[hybrid milestones](ROADMAP.md#hybrid-renderer-milestones) separate
P1 mechanism tests from the production integration and release work. The archived Windows
5.2.2 component captures are reference evidence, not measurements of this branch.

### Scene, materials and scheduling

- Reuse [`Material.hybrid_backend` and output selection](../source/blender/makesrna/intern/rna_material.cc)
  and keep EEVEE, Cycles and `ALL` outputs intact. Resolve and save the backend from
  the explicit choice, the scene default, or EEVEE when there is no scene, in that order.
  Use a compatible `ALL` output when there is no matching source output.
  Migrate only unambiguous legacy sources. Report unresolved materials and let the
  user choose world, camera, color and timing settings on scene merge. Never
  rewrite external libraries: offer an explicit override or local copy. Backend
  animation uses discrete keys evaluated at the actual shutter sample time; a
  sample exactly on a key uses the new backend.
- Extend [`hybrid_scene.cc`](../source/blender/render/intern/hybrid_scene.cc) from its
  evaluated-mesh snapshot to a shared render Depsgraph epoch with final displaced
  surfaces, curves/hair, instances, motion, lights, attributes and volume boundaries.
  Use native geometry generators and publish their effective primitive and material
  identities. Each backend can build its own acceleration structures from that
  authority. Keep a full rebuild as the reference for incremental invalidation.
  An old preview can be labeled stale; final rendering accepts only the requested epoch.
- Route typed queries through [the shared contract](../source/blender/render/hybrid/hybrid_contract.hh)
  and [scheduler](../source/blender/render/hybrid/hybrid_scheduler.hh). Carry instance,
  primitive and material identity, epoch/generation, ray/view, shutter and lens
  sample, path throughput, bounce state, RNG and light sample across an adapter
  boundary. Use the reference scheduler for correctness and batch only certified
  device combinations. Resume a result once in its original path; reject stale
  completions after edits or cancellation. Do not silently move unsupported OSL
  or GPU queries to a different executor.
- Store the versioned source-compatible or enhanced RGB shadow policy separately
  from material node semantics. Preserve compatibility on import; enable enhanced
  shadows for new scenes after validating them. For the same light sample, let the
  native representation own the whole compatible case or evaluate the declared
  shared transmittance segment. Do not multiply overlapping visibility estimators.
  Keep true internal ray/bounce state in both material profiles; only node-visible
  `Light Path` and Raycast values use the selected profile.

### NPR, indirect light and smoke

Apply Blender 5.3's material lighting nodes to eligible EEVEE source graphs. Keep the
existing hybrid dispatch and test that the original Cycles path can resume from actual EEVEE
evaluations at secondary hits. Screen-dependent operations and SSS need a validated
query view/domain and real derivatives; a primary-camera color buffer cannot stand in
for an off-screen reflection or refraction.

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
   reflections and volume lighting. Use the unstyled input for GI in the first fixture.
   Use a contribution ledger to distinguish direct,
   emission, world, probe and path GI estimates and write each once. Retain source GI
   for imported scenes; the default for new projects is still open. Keep primary
   stylized radiance out of the physical emission term. Compare per-light thresholding
   with thresholding after accumulation before deciding the new hybrid NPR default.
   On a shared-light target and reflective witness plane, changing the primary ramp
   must leave the independent indirect lighting unchanged.
4. Keep Cycles' [heterogeneous integration](../intern/cycles/kernel/integrator/shade_volume.h)
   and native volume-stack bounds/majorants, adaptive or fixed stepping, phase sampling
   and RNG. Use [hybrid_volume_path.h](../intern/cycles/kernel/integrator/hybrid_volume_path.h)
   for path segments and `hybrid_volume_coefficients.h` for typed coefficient queries from
   EEVEE's [volume observer](../source/blender/draw/engines/eevee/eevee_hybrid_volume.cc).
   The observer samples EEVEE's native volume pass; it does not provide arbitrary-point
   coefficients for Cycles. Implement that query domain before mixed marching. Keep the
   per-medium density, absorption/scattering, emission, individual phase lobes and ray
   interval endpoints; do not average anisotropy into one phase. Use matching shutter and
   lens samples and one owner per interval. Compose a front interval as
   `L_front + T_front * L_behind`. Preserve source-compatible transport where validated
   and require an explicit policy choice when combined integration changes the result.

### One Film and hybrid acceptance

Accumulate raw scene-linear RGBA, coverage, pass data and IDs once in the shared Film.
Keep a stable mapping for conflicting AOV or light-group names with different semantics.
For nonlinear NPR, publish linear light groups and the inputs needed to rerun the actual
stylization. A regrade that changes transport requires a rerender. For a fixed plate,
Shadow Catcher exports signed `with_interaction - without_interaction` RGB plus coverage
and the plate contract; changing the plate or lighting requires a new calculation.
The [Film contribution ledger](../source/blender/render/hybrid/hybrid_contribution.hh)
can observe raw writes for tests; it is not another accumulator.

Test pure EEVEE and pure Cycles against separate pinned stock renders. For mixed tests
use analytical or independent references, including ablation of each light term,
per-pixel hit/coverage and coupled reflection/transmission and smoke. Extend
[`hybrid_p1_interactions.py`](../tests/python/hybrid_p1_interactions.py) and use the
[`hybrid_render_tests.py`](../tests/python/hybrid_render_tests.py) manifest runner to
check the actual executor and output of each case. The fixture generator is not a
render test by itself, and the runner currently supports P1 only.

Keep each run in a new evidence directory. Pin the source and dependency revisions,
build configuration, binary, fixtures, device/driver and effective settings. Keep raw
undenoised EXR and alpha/depth/ID/coverage with previews, trace data and per-case results.
For the planned synthetic P1 fixtures use `512×512`, 256 and 1024 samples and seeds
`0, 1, 17, 42, 65535`. Record the actual sequence if the stock renderer cannot accept
a seed. Keep upstream regression cases at their original settings.
Freeze ROI, masks and tolerances from independent references before running acceptance:
measure max absolute error, RMSE and relative error; measure temporal differences, edge
drift and ghosting across continuous, cold and out-of-order frames. Keep missing and
failed cases explicit. A component probe or correct rejection cannot pass the
corresponding supported render case. Add OIDN and FSR comparisons only after the
raw integrated path passes, so temporal history cannot hide transport errors.

## Hybrid ray tracing direction

Keep the landed P1 query and Raycast protocol as the CPU and native service reference;
do not describe it as Vulkan acceleration structure support. The production target is
three cooperating domains:

1. EEVEE's existing front/back HZB and planar/screen/fallback passes provide approximate
   near-field contact and preview traces.
2. An optional off-screen Vulkan inline query path uses `VK_KHR_ray_query` over native
   BLAS/TLAS data from the shared evaluated scene. It requires acceleration structure,
   ray query, buffer address, descriptor and synchronization capabilities in GHOST.
3. Cycles continues exact native path events through its BVH and SVM/OSL surface adapter.

A screen miss is not a world miss. Authoritative exact domains require a validated
world hit or an explicit miss, and only one estimator may own direct or cached radiance.
View-local near radiance and world probe radiance are separate caches with epoch,
primitive/view/direction/material dependencies and GPU-complete publication tickets.
These caches may be labeled stale for preview use but cannot enter final Film.

Add the proposed pipeline after P1 transport and probe ownership pass. Reuse FSR and
Temporal-OIDN only after raw Combined/Depth/Motion and Cycles path ownership are stable.
The complete architecture, ownership states and validation matrix are in
[HYBRID_ENGINE_ARCHITECTURE.md](HYBRID_ENGINE_ARCHITECTURE.md).

## Minimal egui host and Dōri theme

An opt-in uses an existing [ARegion](../source/blender/blenkernel/BKE_screen.hh), not a new
editor or viewport. The paint headers expose the hosted inspector only in paint mode;
Sequencer uses its sidebar, and the Node and Graph editors use their main region. The native
header remains reachable. The current host shell draws a font atlas, a small texture and
a text field to exercise the boundary. Later phases replace it with tools fed by
generation-checked Blender snapshots; the host itself does not edit datablocks.

`VKContext` obtains borrowed `VkPhysicalDevice`, `VkDevice` and `VkQueue` from
`GHOST_ContextVK::getVulkanHandles`. `bpp-egui-host` uses ash to resolve `vkCmdDrawIndexed`
against that device. `bpp_ffi_egui_*` exposes versioned lifecycle, event and frame calls; clip
rectangles, vertex/index spans and texture deltas are borrowed only until the next frame or
close. [The native region adapter](../source/blender/editors/screen/alloy_studio.cc) uploads
font/thumbnail deltas to Blender GPU textures and enqueues clipped indexed draws for the
bound region framebuffer. Blender's render graph owns geometry uploads, descriptor binding,
barriers, dispatch recording and GPU retirement. No second device, queue, swapchain,
window, frame loop or direct queue submission is used.

Blender translates events at the region's DPI scale. Region-local pointer, scroll, key
and UTF-8/IME input stop at its boundary; mouse leave clears pending interaction and
closes IME. GHOST handles clipboard, IME and redraw timers. The WM handler owns one egui
context per opt-in region and removes it on hide/exit. `_alloy.studio_region_state()` returns
unavailable on non-Vulkan and in background mode, leaving native editors untouched;
`_alloy.studio_region_set()` changes only UI visibility. The fallback, clipping and
atlas transitions must be checked separately from the feature panels.

`bpp-theme` applies `#141414` panel backgrounds, `#303030` borders (one logical pixel),
`#1269cc` selection, `#51eefc` active/focus and `#ffffff` foreground, with zero-radius
corners. These are UI colors, not OCIO changes. Full native Blender preset parity
is separate from the hosted style.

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

The opt-in direct-audio adapter builds with `WITH_ALLOY_STUDIO`, `WITH_AUDASPACE` and
`ALLOY_STEAM_AUDIO_INCLUDE_DIR` pointing to the approved Steam Audio 4.8.1 headers.
Set `ALLOY_STEAM_AUDIO_LIBRARY` to the absolute path to the trusted runtime before starting
Blender. Enable **Spatial Audio** on a speaker with a mono 48 kHz source and use a scene
camera as the listener. Mesh objects with `alloy_acoustic_occluder` enabled contribute to
raycast occlusion. A scene without an eligible listener or SDK continues to use Audaspace.
The optional SDK is not bundled; retain Valve's `LICENSE.md`, `TRADEMARK_RIGHTS.md`, and
`core/THIRDPARTY.md` with any separately distributed SDK package.

The sound reader consumes bounded stereo impulse responses prepared on the simulation
worker, for up to eight speakers. It uses the native source while a new geometry or
listener generation waits for its first response. Routing switches on the next depsgraph
audio update after that response. Convolution adds no block buffering or SDK calls
to the callback. Roles and subroles are stored on native speaker and sound-strip properties;
FCPXML uses lowercase
role IDs and a dot before an optional alphanumeric, underscore, or hyphen subrole. A role
has no effect on playback or spatial opt-in. Reflection, bake, Embree, and live acoustic
exchange with Dori are outside this direct path.

Use [BKE_sound_update_scene / BKE_sound_update_scene_listener](../source/blender/blenkernel/intern/sound.cc)
and [sequencer sound updates](../source/blender/sequencer/intern/sound.cc) as the bridge from
evaluated Depsgraph transforms and `SoundStrip`/`Speaker` settings to Audaspace. Translate
Blender units, orientation and velocity into a tested Steam Audio coordinate basis. Capture
the active listener, opted-in 3D sources and acoustic mesh snapshots on Depsgraph updates.
Diff geometry by generation; never walk Blender data from the audio thread.

Gooey's audited reference places evaluated-mesh conversion in
`BKE_acoustics_scene_sync_ex()`, scene settings in `rna_scene.cc`, sync/transition operators
in `scene_edit.cc`, and source/listener updates in `BKE_acoustics_scene_update_audio()`,
called from Blender's sound update path. It demonstrates Blender-side mesh-to-IPL plumbing
and Audaspace DSP hooks. Its whole-scene rebuild and bundled Linux `libphonon.so` are not
the Alloy deployment contract. The inspected scene adapter maps only a small subset of
the first material's properties, hard-codes transmission and IOR, and the transition
operator marks every mesh. Use the existing implementation as a path map, then build
generation-based geometry updates, opt-in per-object acoustics and an optional runtime
loader with the SDK's full license/package inventory.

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

## P1-P5 roadmap and archive contracts

See [HYBRID_ENGINE_ARCHITECTURE.md](HYBRID_ENGINE_ARCHITECTURE.md) for the exact landed
four-commit evidence, P1-P5 crate boundaries, and hybrid HZB/ray-query/BVH trace design.

The planning archive under `temp/planning/` is read-only. This synthesis reflects its
approved decisions, stage plans and P1 continuation handoff without treating archived
Windows-worktree results as verification of the current branch. Its October 24 snapshot
reports P1 as `IN_PROGRESS`, with outstanding mandatory evidence; it does not report P1
acceptance. The roadmap permits a P2a minimal diagnostic host before P1 experiments, but
P2a is only scaffolding and does not satisfy P1.

| Stage | Goal | Rust / subsystem alignment |
| --- | --- | --- |
| P1 | Validate the hybrid NPR/volumetric mechanism: one scene and render, material-level EEVEE/Cycles execution, shared visibility and transport, and one Film. | Blender core, Cycles, EEVEE and the hybrid diagnostic fixtures. |
| P2 | Complete host-data integration, stable ownership, and Depsgraph update flow. | `bpp-ffi`; opaque generation-checked handles and explicit commands into Blender. |
| P3 | Production render integration and shared graphics hosting. | `bpp-upscale` and `bpp-egui-host`; use Blender's Vulkan device/queue and retain native rendering paths. |
| P4 | Join the studio feature plugins and native data workflows. | `bpp-paint`, `bpp-matgraph`, `bpp-vse`, `bpp-fonts`, `bpp-audio`, and `bpp-bridge`. |
| P5 | Package, qualify and accept on supported devices/platforms. | Cross-platform build/release, device coverage, lifecycle stability and production criteria. |

These are dependencies, not feature-completion claims. The 38 confirmed register entries
are decisions, not implementation acceptance; all 18 recorded follow-ups remain open.
Retain the approved boundaries: D01-B keeps source-compatible shadow behavior for existing
projects and enhanced RGB shadows for new projects; D03-C keeps source-compatible and
enhanced node semantics explicit; D14-B evaluates discrete backend animation at shutter
sample time, with an exact key boundary taking the new value; D12-A/D13-A set EEVEE as the
factory/no-scene material default; D20-B specifies a host with independently enabled
compatibility extensions rather than third-party source patches. D22-B makes development
Windows-first without removing Linux or macOS support. D31-B requires 24 hours/1,000
lifecycle cycles for release stability.

Quality and performance values remain measurement gates. D25/D26 profiles must be measured
and frozen; D27/D30 are measure-first; the 30 Hz UI and warm first-current-epoch P95 of
250 ms are design targets, not verified performance. Do not claim acceptance from a local
smoke test or from archived measurements made on another executable/device.

The P1 handoff's continuation contract requires stable request/response versioning and
identity, epoch/generation and sample state, executor identity and explicit unsupported
case reporting. Keep complete path state through adapter calls, reject stale results after
edits/cancellation, and compare incremental work against a full rebuild. Never silently
switch executors, drop work, composite finished Beauty images, or weaken quality settings
to pass a gate. The archive specifically leaves full mixed-media transport, dual shadow
policy tests, 32×48 secondary-path/nonlocal cases, geometry, media, shutter/lens, UI
cancellation, formal `ALL`, quality thresholds and approvals outstanding. Its reported
native EEVEE volume observer is not an arbitrary-point coefficient adapter or a common
mixed-media integrator. Close each gate only with reproducible evidence for the same
candidate, device, settings and references.

## Auto-Updater & Release Delivery

`bpp-updater` (`crates/bpp-updater`), `scripts/startup/bl_operators/alloy_update.py`,
`scripts/startup/bl_ui/space_topbar.py`, and `tests/python/alloy_updater.py` are landed on
`main` (`#16`). The remaining P5 scope is automated CI release packaging and Ed25519
manifest signing in `bpp-xtask`. Dōri is the local UX and
packaging reference: its updater polls the public GitHub Releases API from a background
thread, checks at most every six hours, respects an automatic-check toggle, and keeps
network failures quiet unless the user explicitly requested a check. It selects assets
from the detected install type, verifies GitHub's `sha256:` asset digest before staging,
and asks before closing the app. A detached helper waits for the main process to exit,
swaps a single executable or app bundle through `.new`/`.old` names, and restores the old
copy if the replacement fails. Linux package-owned installs use package managers or
provide a manual install command; Flatpak and unsupported/unwritable locations do not
self-overwrite. Dōri's `xtask package-installers` creates platform packages and
`SHA256SUMS.txt`, while its release workflow attaches artifacts to GitHub Releases. That
pipeline does not define the requested structured manifest or Ed25519 verification;
Alloy must add both rather than treating a public checksum alone as an authenticity
proof.

### Signed release manifest

During release packaging, `bpp-xtask` should emit a versioned manifest entry for each
supported archive with these fields:

| Field | Meaning |
| --- | --- |
| `version` | Application release version, parsed as a version rather than lexically compared. |
| `channel` | Release channel selected by the release/tag policy (for example stable or prerelease). |
| `target_triple` | Exact Rust target triple the archive supports. |
| `archive_url` | HTTPS URL of the matching GitHub Release asset. |
| `sha256` | Lowercase SHA-256 digest of the final packaged archive. |
| `ed25519_sig` | Ed25519 signature over a documented canonical encoding of the entry with this field omitted, binding its version, channel, target, URL, digest, and compatibility floor. |
| `min_compatible_version` | Oldest running updater/application version allowed to consume this manifest entry. |

The release job signs the canonical entry with a private key held only in release
automation; never commit or distribute that key. The updater contains the corresponding
trusted public key. Verify the signature before trusting the entry or following its URL,
then verify the downloaded archive's SHA-256, target triple, version, compatibility floor,
and expected bundle layout before extraction. Reject malformed, unsigned, incompatible,
or mismatched assets explicitly; do not silently fall back to an unsigned archive.
`bpp-xtask` should generate the metadata from the finished artifacts, and the release
workflow should publish the signed manifest alongside those exact artifacts. Keep the
manifest schema and signing encoding versioned so future releases can migrate safely.

### Install detection, staging, and recovery

Unlike Dōri's single-program replacement, Alloy ships a multi-directory bundle. Detect
whether the running copy is a user-owned portable install or a system/package-manager
install before offering an in-place update. Identify distro/package ownership where
available; system-installed builds must use their package manager or the release page and
must never attempt to overwrite protected system paths. Unsupported install layouts show
the release page instead of guessing an install root.

For an eligible portable install, download and validate first, then unpack only the
release-owned `bin/`, `lib/`, and `<blender_ver>/` trees into
`<install_root>/.update-staging/` on the same filesystem as the install. Reject archive
paths that escape the staging root, unexpected symlinks, missing required files, or
oversized assets. Preserve user `config/`, `NOTICE`, `COPYING`, and user-built local
providers such as `amd_fidelityfx_upscaler_vk` and `libphonon`; the release payload must
not replace these user-managed files.

On explicit user confirmation and application exit, launch a detached helper on all
platforms. This is required on Windows, where the running `.exe` and loaded `.dll` files
are locked, and provides one consistent install path on Linux and macOS. The helper waits
for the parent process, records a transaction journal, and swaps the staged top-level
directories through `<install_root>/.update-backup/` using same-filesystem atomic renames.
Multiple directories cannot be switched in one filesystem-atomic operation: treat the
sequence as one recoverable transaction, roll back every completed rename on any failure,
and retain the backup until a first-start health check succeeds. If the updated app fails
that check or does not acknowledge startup before the defined timeout, restore the backup
and report the failure on the next launch. Remove staging and backup only after a healthy
startup; never delete user data as part of rollback.

### UX, runtime boundary, and rename readiness

Implement network polling and staging in a focused Rust `bpp-updater` crate (or the
existing `bpp-bridge` only if keeping the workspace smaller is necessary), never in render
or audio callbacks. Perform checks and downloads on bounded background workers. The check
is opt-in/disableable, non-blocking at startup, rate-limited, and offline-tolerant; a
manual check always reports its result. The `bpp-egui-host` status UI should show
availability, download/verification progress, errors, install confirmation, and restart
status. Do not interrupt unsaved work; keep the update staged until the user can safely
restart.

For trademark rename issue #1, derive the GitHub repository slug, executable name, asset
patterns, manifest endpoint, install-root conventions, and user config/migration paths
from release/build configuration rather than hard-coding the current Alloy identity
throughout the updater. Keep the signed manifest's repository and target identity
consistent with the release it came from so a rename does not redirect an installed app
to an unrelated project.

## Landing order and verification

Land the native VSE edits and bake coverage fixes before porting the corresponding studio
workflows. The Rust ABI and font catalog can proceed in parallel. Build paint and material
bindings on native image/bake targets, and add VSE finishing, FCPXML and audio roles after
native strip inputs and the timing fixtures are in place. Reconcile the Vulkan baseline
before adding the hosted renderer or FSR; run the established hybrid fixtures before
adopting the EEVEE lighting nodes or changing hybrid dispatch. Keep FSR, HIP interop, NPR
and Steam Audio behind separate opt-in switches until their native test matrices pass.
For GPU work use validation
captures; for audio, test callback allocation and underruns.
See the [roadmap](ROADMAP.md) for stage dependencies and release criteria.
The scaffold's checks are `cargo check --workspace`, `cargo test --workspace` and
`cargo fmt --all -- --check` from `extern/bpp_rust/`. Those checks do not validate a
provider build or GPU dispatch.

## Audited Implementation State (PRs #18-#26)

### Rust Workspace & C ABI Inventory (`extern/bpp_rust`)

The workspace in `extern/bpp_rust/Cargo.toml` (Rust edition 2024, `rust-version = "1.95"`, `panic = "abort"` in release) exposes a single C ABI boundary through `crates/bpp-ffi` and `extern/bpp_rust/include/bpp_rust.h`, consumed by `source/blender/python/intern/bpy_alloy.cc` (`_alloy` Python built-in module) and `source/blender/gpu/intern/gpu_fsr.cc`.

| Crate | Responsibility | FFI Module (`bpp-ffi/src/`) & Key C ABI Symbols | Python / C++ Integration & Tests |
| --- | --- | --- | --- |
| `bpp-updater` | Signed release check, archive verification, staged multi-directory swap, rollback | Standalone binary / helper process | `scripts/startup/bl_operators/alloy_update.py`, `space_topbar.py`, `tests/python/alloy_updater.py` |
| `bpp-bridge` | Dōri live-sync IPC worker, project/transport interchange | `sync.rs` (`bpp_ffi_sync_open`, `bpp_ffi_sync_close`, `bpp_ffi_sync_poll`, `bpp_ffi_sync_send`) | `bpy_alloy.cc`, `tests/python/alloy_bridge.py` |
| `bpp-egui-host` | Shared-Vulkan frame packets, texture deltas and region-scoped input | `egui.rs` (`bpp_ffi_egui_open`, `bpp_ffi_egui_close`, `bpp_ffi_egui_event`, `bpp_ffi_egui_frame`, `bpp_ffi_egui_texture_update`, `bpp_ffi_egui_texture_free_id`) | `alloy_studio.cc`, `_alloy.studio_region_*`, `tests/python/alloy_studio_host.py` |
| `bpp-paint` | UDIM/PBR layer stack composition and brush stroke rasterization | `paint.rs` (`bpp_ffi_paint_compose`, `bpp_ffi_paint_stroke`) | `scripts/modules/bpy_extras/alloy_paint.py`, `tests/python/alloy_paint.py` |
| `bpp-matgraph` | Procedural material graph compiler and PBR texture package cooking | `material.rs` (`bpp_ffi_material_open`, `bpp_ffi_material_close`, `bpp_ffi_material_outputs`, `bpp_ffi_material_cook`) | `scripts/modules/bpy_extras/alloy_material.py`, `scripts/startup/bl_operators/alloy_material.py`, `tests/python/alloy_material.py` |
| `bpp-inference` | `BPPNN01` tensor-pack loader, SHA-256 verifier, resolution-clamped preprocessor, LRU frame cache, and DoG fallback | `inference.rs` (`bpp_inference_open_model`, `bpp_inference_close_model`, `bpp_inference_layer_count`, `bpp_inference_layer_info`, `bpp_inference_layer_weights_f32`, `bpp_inference_extract_lineart`, `bpp_inference_active_backend`, `bpp_inference_clear_cache`) | `node_composite_manga_levels.cc`, `node_composite_manga_lineart.cc`, `node_composite_manga_finish.cc`, `node_composite_manga_panel.cc`, `tests/python/alloy_manga_compositor.py` |
| `bpp-fonts` | Multi-script font catalog resolution and hash verification | `font.rs` (`bpp_ffi_font_resolve`, `bpp_ffi_font_view`, `bpp_ffi_font_close`) | `scripts/modules/bpy_extras/alloy_font.py`, `scripts/startup/bl_operators/alloy_font.py`, `tests/python/alloy_font.py` |
| `bpp-vse` | FCPXML interchange and scene-linear exposure grading math | `vse.rs` (`bpp_ffi_vse_fcpxml`, `bpp_ffi_vse_free`, `bpp_ffi_vse_exposure`) | `scripts/modules/bpy_extras/alloy_vse.py`, `scripts/startup/bl_operators/alloy_vse.py`, `tests/python/alloy_vse.py` |
| `bpp-audio` | Spatial audio convolution and optional Steam Audio (`libphonon`) SDK loader | `audio.rs` (`bpp_ffi_audio_sdk_open`, `bpp_ffi_audio_sdk_symbol`, `bpp_ffi_audio_sdk_close`, `bpp_ffi_audio_convolve`, `bpp_ffi_place_stem`) | `bpy_alloy.cc`, `properties_data_speaker.py`, `properties_strip.py`, `tests/python/alloy_audio.py` |
| `bpp-upscale` | Dynamic loader for local `amd_fidelityfx_upscaler_vk` FSR 4.1.1 provider | `upscale.rs` (`bpp_ffi_fsr_open`, `bpp_ffi_fsr_entry`, `bpp_ffi_fsr_close`) | `source/blender/gpu/intern/gpu_fsr.cc` (`WITH_ALLOY_FSR4`) |
| `bpp-deform` | Cloth/soft-body solver, Divide-and-Truncate contact truncation, `LearnedOptimizer` `.npz` inference, `.pc2` header | `deform.rs` (`bpp_ffi_deform_open`, `bpp_ffi_deform_open_bundled`, `bpp_ffi_deform_step`, `bpp_ffi_deform_reset`, `bpp_ffi_deform_poll`, `bpp_ffi_deform_close`, `bpp_ffi_deform_pc2_header`) | `bpy_alloy.cc`, `scripts/modules/bpy_extras/alloy_deform.py`, `scripts/startup/bl_operators/alloy_deform.py`, `space_view3d_alloy_deform.py`, `tests/python/alloy_deform.py` |

Shared FFI infrastructure in `crates/bpp-ffi/src/` also includes `abi.rs`, `handle.rs`, and `depsgraph.rs` (`bpp_ffi_abi_version`, `bpp_ffi_handle_is_valid`, `bpp_ffi_handle_error`, `bpp_ffi_dirty_flag_name`, `bpp_ffi_handle_kind_name`, `bpp_ffi_stats`, `bpp_ffi_version`). All `tests/python/alloy_*.py` suites are registered in `tests/python/CMakeLists.txt`.

### Hardware & Build Constraints (Ryzen 7 7735HS / Radeon 680M `gfx1035`)

Target development hardware: AMD Ryzen 7 7735HS with Radeon 680M (`gfx1035`), 16 GB DDR5, 512 MB BIOS UMA.

1. **HIP vs. Vulkan Device UUID Mismatch:** HIP-to-Vulkan interop is intentionally disabled on `gfx1035`. On this APU, ROCm/HIP and Vulkan report different device UUIDs, and cross-API memory copies thrash GTT/UMA memory. Future GPU-accelerated features (such as neural inference and compositor compute) must run directly on Blender's native Vulkan 1.1 context (`GHOST_ContextVK` / `GPUShader` compute) rather than introducing external ROCm or ONNX Runtime `.so` GPU contexts.
2. **Shader & Asset Determinism:** FSR 4.1.1 INT8 shaders require the pinned Vulkan SDK 1.4.328.1 SPIR-V tools so generated binaries match production lock hashes (903 payload hashes verified). In Cycles, Temporal-OIDN (`DENOISER_OPENIMAGEDENOISE` with `temporal_prefilter`, gated by `ALLOY_TEMPORAL_OIDN=1` in `intern/cycles/blender/sync.cpp`) guards against the viewport shadow-catcher approximation flag by checking for an actual shadow-catcher pass (`temporal_oidn_supports_buffer` / `PASS_SHADOW_CATCHER`) in `intern/cycles/integrator/denoiser_oidn_gpu.cpp`.
3. **Low-Wear Build Discipline:** `build_linux/bin/blender` is a ~2.9 GB debug binary. Intermediate development must compile scoped `bf_*` static libraries (`-j4`) and run Cargo with `CARGO_PROFILE_DEV_DEBUG=0 CARGO_INCREMENTAL=0 nice -n 19 ionice -c 3`, reserving `--target blender` (`-j1`) and `ctest -R "alloy"` for a single final verification gate.

### UI Wiring Audit Matrix

| Subsystem | Backend & FFI | Python Operators (`bl_operators/`) | Native UI (`bl_ui/`) | Status |
| --- | --- | --- | --- | --- |
| Updater (`bpp-updater`) | Complete | `alloy_update.py` | `space_topbar.py` | Wired |
| Deform (`bpp-deform`) | Complete | `alloy_deform.py` | `space_view3d_alloy_deform.py` | Wired |
| Audio (`bpp-audio`) | Optional Steam Audio | — | Speaker/strip properties, Scene and 3D View status | Wired |
| Manga Compositor (`bpp-inference`) | GPU/CPU pipeline | `alloy_manga.py` (`node.add_manga_pipeline`) | `node_add_menu_compositor.py` (`Filter > Manga`) | Wired |
| VSE (`bpp-vse`) | FCPXML, velocity, captions, role meters | `alloy_vse.py`, `space_alloy_finishing.py` | Graph Editor canvas and Sequencer inspector | Wired |
| Fonts (`bpp-fonts`) | Verified local catalog and specimen shaping | `alloy_font.py`, `space_alloy_fonts.py` | Text and VSE font properties | Wired |
| Material Graph (`bpp-matgraph`) | Bounded importer/cook | `alloy_material.py`, `space_alloy_material.py` | Texture Graph tree mode and hosted canvas | Wired |
| Paint (`bpp-paint`) | Paint tools, layers, masks, presets, and mesh-map bakes | `space_alloy_paint.py` | Native toolbar, Tool Header, Asset Shelf and hosted Texture Sets sidebar | Wired |
| Bridge (`bpp-bridge`) | Local IPC and playhead exchange | `space_alloy_finishing.py` | Finishing controls and Scene/3D View status | Wired |
| Upscale (`bpp-upscale`) | Complete | — | — | Opt-in env/runtime (`WITH_ALLOY_FSR4`, `ALLOY_TEMPORAL_OIDN`); awaiting GUI dispatch verification & UI toggles |

### Manga Compositor Nodes (`Filter > Manga`)

Four standalone GPU (Vulkan/GLSL compute under `source/blender/compositor/shaders/`) + CPU compositor nodes and a pipeline operator are implemented on `main`:

- **Tone Levels (`CompositorNodeMangaLevels`):** Grayscale luminance with `Shadow Cutoff` (`0.2`), `Highlight Cutoff` (`0.7`), `Gamma` (`1.3`), and `HDR Highlight Roll-Off` (`true`, `x / (1.0 + x)` soft-knee) so Cycles and `BLENDERPP_HYBRID` renders preserve highlight gradients instead of clipping flat.
- **Ink Line Art (`CompositorNodeMangaLineArt`):** Extracts crisp ink lines (`Lines` Color and `Line Mask` Float) via `bpp_inference_extract_lineart` using the bundled MIT-licensed `Anime2Sketch` weight pack (`release/datafiles/models/lineart/ink_lineart.bin`, SHA-256 verified) with `Target Width` (`1280`, `0` = match input), `Invert Lines`, optional `Custom Model Path`, bounded LRU frame cache, and deterministic DoG CPU fallback.
- **Screentone & Ink (`CompositorNodeMangaFinish`):** Normalizes local values, blends smooth-shadow gradation, renders a 45-degree 3x supersampled AM halftone screen (`Halftone Frequency` `250`, `Light Screentone` `0.18`, `Dark Screentone` `0.42`, `Tone Contrast` `1.0`), composites `Ink Lines`, and carves `White Highlights` (`0.4`) inside solid black.
- **Panel Border (`CompositorNodeMangaPanel`):** Crops to `Aspect Ratio` (`Original`, `1:1 Square`, `3:4 Portrait`, `16:9 Wide`, `9:16 Vertical`), adds `Border Width` (`5` px) and `Page Margin` (`60` px), and applies `Paper Tint` (`White`, `Warm`, `Newsprint`) and `Ink Density` (`0.5`).
- **Add Manga Pipeline (`node.add_manga_pipeline`):** Spawns and wires `Tone Levels -> Ink Line Art -> Screentone & Ink -> Panel Border` with upstream defaults.

### EEVEE-Cycles Convergence & `BLENDERPP_HYBRID` Alignment

- **Shared Display-Stage Upscaler:** `bpp-upscale` (`gpu::FsrViewport`) must be lifted from EEVEE's internal render graph to the shared `DRW` / `gpu::Viewport` display stage so EEVEE and Cycles viewports share one upscaler instance.
- **Locked Resolution, Jitter, and Motion Vectors:** When `BLENDERPP_HYBRID` is active, both EEVEE and Cycles passes must lock to the identical pre-upscale internal resolution (`render_width x render_height`) and share identical per-frame Halton sub-pixel jitter (`taa_jitter`) and motion-vector sign conventions.

### Remaining Open Tracks (`7 / 44` in `docs/status.svg`)

1. **Native Studio UI (`2 / 11` open):** Full native theme and platform parity, and live GUI FSR 4.1.1 dispatch verification. Optional Gooey `TEPD`/`LFGA`/Aubio/TSM ports remain proposals.
2. **Hybrid Renderer (`5 / 7` open):** `BLENDERPP_HYBRID` P1–P5 production transport, `P1` E01–E18 interaction matrix, shared `DRW` upscaling, `VK_KHR_ray_query` / Cycles BVH convergence, and P5 signed release packaging.

### Licensing & Attribution Architecture

Third-party model weights, reference implementations, and bundled binary assets are governed by `THIRD_PARTY_NOTICES.md` and per-model manifests under `release/datafiles/models/`:

- **SHA-256 Manifest Verification:** Each model family ships with a `manifest.sha256` and `ATTRIBUTION.md` (for example `release/datafiles/models/deform/learned_optimizer.npz`, `manifest.sha256`, and `ATTRIBUTION.md`). Loaders verify the SHA-256 digest before accepting weights.
- **Strict GPL-Compatible Gating:** Only models and code under GPL-compatible terms (MIT, Apache-2.0, BSD, or CC0) are eligible for bundling. Non-commercial weights (`CC BY-NC`) and unverified upstream checkpoints are rejected.

