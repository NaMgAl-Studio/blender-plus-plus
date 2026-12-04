# Hybrid engine architecture

This document describes the hybrid renderer on `feat/studio-integration`. It combines
the landed P1 implementation, the approved decisions in the local planning archive,
and a proposed EEVEE/Cycles hybrid ray tracing pipeline. Planning decisions and
archived captures are not implementation acceptance.

## Status and evidence

P1 is not complete. The `BLENDERPP_HYBRID` engine is a diagnostic entry point:
it synchronizes a Depsgraph snapshot and reports unsupported or incomplete routing.
It does not return a production mixed render. The standalone C++ contract,
scheduler, contribution, probe publication, and volume interval tests are real C++
unit checks. The Python suites are fixture, guard, and protocol coverage, not a
complete formal render result.

The 38-item planning register is a confirmed direction register, not proof that a
feature works. It contains 18 open follow-ups. The October 24 P1 audit records
P1 as `IN_PROGRESS`, with E01-E18 and the formal `ALL` matrix unfinished.

The first-party implementation evidence is:

- `f11880424e77c1332baa9295406e5a5584aafce1`, `feat(render)`: contracts,
  shared scene evaluation, material routing, and the diagnostic engine.
- `7daa099a1a84710024c908e7f08238099fe30859`, `feat(eevee)`: forward/deferred
  hybrid queries, source-compatible lighting, VSM shadow context, Raycast, volume
  observers, and native probe publication.
- `17bb7e8f5d5ba282d4fc71d25bed851442714f76`, `feat(cycles)`: hybrid dispatch,
  surface/shadow adapters, Cycles BVH hit/raycast hooks, and volume paths.
- `8b2f90839d35d7abc29ba90bed0d37790717efba`, `test(render)`: P1 fixture
  inventory, interaction protocol, native guard scripts, and strict runner.

## Landed P1 contracts

### Shared scene and material routing

`source/blender/render/intern/hybrid_engine.cc` registers
`Blender++ (P1 Diagnostic)`. Its public mixed integrator is not wired. Separate
debug entry points exercise native EEVEE and Cycles components.

`DNA_material_types.h` stores `hybrid_backend` and `hybrid_node_semantics` in
former padding. Backend values are unassigned, EEVEE, Cycles, or `ALL`. Fresh
materials and migrated ambiguous state remain unassigned unless P2 policy
explicitly chooses a default. The node profile distinguishes source-compatible
graphs from enhanced graphs. This is saved routing policy, separate from shadow
policy.

`BKE_material_hybrid_output_get` and `Material.hybrid_output_node()` select an
explicit matching EEVEE or Cycles output, then a valid `ALL` output. Ambiguous or
opposite candidates must fail instead of choosing a graph.

`hybrid_scene.cc` evaluates an epoch-scoped scene snapshot. It maps visible native
triangles, instances, face slots, and corners to a shared primitive authority.
Instance identity includes source and parent session UID, instance flags, and
persistent ID components. Unsupported particles, ray visibility masks, and true
shader displacement reject the snapshot and clear partial results.

The shared contract uses `Snapshot`, `Triangle`, `RayQuery`, `Hit`,
`EvaluationRequest`, explicit status values, and per-domain capabilities.
The current CPU traversal is a reference implementation, not a production BVH.

### Scheduler and Film ownership

`hybrid_scheduler.hh` batches ABI-v1 requests with session, generation, batch,
and index tokens. It preserves throughput, PDF, RNG, differential, shutter,
lens, and medium identity. Stale, duplicate, invalid, and consumed completions
are rejected. Adapters run outside the scheduler mutex.

`hybrid_contribution.hh` is an observation ledger for the original native Film.
It is not a second accumulator or a Beauty compositing pass. Contributions carry
epoch, generation, path, sample, bounce, backend, estimator, and before/after
samples. Its tests verify sequence and exact lossless Film tails.

Every production contribution must resolve to one native owner. Direct, emission,
world, probe, GI, and volume contributions need separate estimator identity.
Do not combine independent estimates and then claim one result.

### EEVEE landed paths

`eevee_hybrid_query.{hh,cc}` creates restricted GPU query contexts for native
forward/deferred surfaces and lighting. The query uses actual GPU fragments,
light data, view/derivative context, primitive/material identity, and raster
coverage. It does not replace those resources with a CPU ray or the primary
camera texture.

The shader variants include:

- `eevee_hybrid_query*` and `eevee_hybrid_raster*` for query and raster domains.
- `eevee_hybrid_raycast*` and `gpu_shader_material_raycast.glsl` for ordered node
  Raycast operations.
- `eevee_hybrid_shadow*` and `eevee_hybrid_shadow_page*` for VSM and shadow
  segments.
- `eevee_surf_hybrid.bsl.hh`, `eevee_nodetree_lib.bsl.hh`, and
  `eevee_surf_forward/deferred/depth` for native graph evaluation.

Source-compatible EEVEE retains the original full-domain VSM owner. Enhanced
queries require a complete, authorized native surface/shadow segment. Shadow
pages must receive their original view, material, primitive, light sample, depth,
and shadow flags. Publication is ready only after native GPU updates finish.
Overlapping VSM and segment visibility cannot be multiplied as independent
estimates.

`eevee_hybrid_volume.{hh,cc}` observes the native froxel property pass. Observer
bit 15 is reserved for this separate sidecar; bit 14 remains available for a
coefficient query, not a new pipeline enum. Native derivative lanes, pre-blend
scattering/absorption/emission, positions, density, phase lobes, RNG, and sample
identity are preserved. This is not an arbitrary-point volume coefficient service.

Probe publication uses `ProbeDependencies`, a probe ticket, and GPU completion
state. It waits for both the GPU fence and `GPU_finish`, then calls the private
native capture complete. Publication rejects stale epoch/time/world dependencies
and cancelled or older tickets. A preview may be explicitly marked stale; final
Film accepts only the requested current epoch.

### Cycles landed paths

`intern/cycles/blender/hybrid.{cpp,h}` supplies session, scene sync, shader, and
Python hooks. `_cycles` callbacks retain the CPU diagnostic and native hit paths.
There is no implicit GPU-to-CPU fallback in the beauty kernel.

`intersect_closest.h` initializes the full `Intersection` structure. This was
required because Embree leaves `u/v/type` undefined on some misses, causing
waiting-state byte comparisons to fail.

`hybrid_dispatch.h` owns the authorized surface and shadow queue boundary.
Metadata-only EV shaders are excluded from SVM/OSL. `hybrid_path_resume`
validates ray identity and adds an authorized raw lit/emissive result exactly once
to native Combined, preserving transparent continuation. It does not compile
arbitrary production NPR closures or turn EEVEE lit output into a mesh emitter.

`hybrid_surface.h`, `hybrid_view_surface.h`, `hybrid_shadow.h`, and
`hybrid_shadow_page.h` expose native BVH, SVM/OSL, shader, coverage, and shadow
behavior. `hybrid_surface_evaluate` is triangle-only and reports unsupported
geometry, shader mismatch, volume, cache miss, and portal states instead of
guessing.

The Cycles volume path observes native volume-stack coefficients and phases.
`hybrid_volume_coefficients.h` and `hybrid_volume_path.h` preserve medium
interval identity, individual phase lobes, path RNG, MIS, and transport ownership.
They do not implement EEVEE arbitrary-point coefficients or a common mixed-media
marcher.

### Validation already in the tree

The standalone `source/blender/render/hybrid/CMakeLists.txt` builds five C++
test targets:

- hybrid contract
- hybrid scheduler
- hybrid contribution
- probe publication
- volume interval

`tests/python/hybrid_render_tests.py` provides a strict P1 manifest runner. The
inventory uses 180 static shadow coordinates, 8 dynamic shadow bases, 32
secondary bases, 48 frames, 512x512 fixtures, seeds `0,1,17,42,65535`, and
256/1024 samples. It explicitly refuses to turn a fixture or expected rejection
into a positive formal render.

The host-side shadow identity guards verify 28 synthetic cases. The standalone
C++ suite has passed in temporary builds. No native Blender executable, GPU
render, formal full image, or P1 acceptance matrix was run for this documentation.

## P1-P5 roadmap

The stage order is P0, P2a, P1, P2, P3, P4, P5. P2 can overlap P3 only after the
host-data and capability contracts stabilize.

| Stage | Work | Rust boundary |
| --- | --- | --- |
| P0 | Pin stock Blender and independent references. | No production Rust dependency. |
| P2a | Material routing, scene contracts, and diagnostic host. | `bpp-ffi` supplies the typed diagnostic ABI. |
| P1 | Real cross-backend surface, shadow, secondary, GI, volume, and cancellation evidence. | Keep the ABI diagnostic-only; P1 is native Blender/Cycles/EEVEE work. |
| P2 | Saved host data, ownership, epoch/dirty state, material migration, and capability receipts. | `bpp-ffi` becomes generation-checked and Depsgraph-aware. |
| P3 | Shared render integration, native Vulkan host, FSR, and HIP/OIDN reconstruction. | `bpp-upscale`, `bpp-egui-host`, and native render bridges. |
| P4 | Paint, materials, VSE, fonts, audio, and Dori interchange. | Studio crates and `bpp-bridge`; preserve Blender datablocks. |
| P5 | Certified devices, offline packages, 24-hour stability, and 1,000 lifecycle cycles. | P5 certifies all Rust and native optional integrations. |

P1 is not complete until all R01-R08 and C01-C07 work packages pass against
frozen references. The 180 shadow cases, 32x48 secondary cases, final geometry,
hair/displacement, mixed media, probes, NPR/GI ownership, camera/shutter/lens,
fault recovery, UI cancellation, formal `ALL`, and quality approval remain gates.

P2 owns persistent material backend/default policy, migration, library override,
and Link behavior. P2 must not change DNA without serialization and versioning
review. `bpp-ffi` may expose handles and dirty state only after native Depsgraph
ownership is established.

P3 adds the shared render-owned Film, exact viewport/final lifetimes, and
certified alternate executor receipts. P3 is also where FSR and Temporal-OIDN
become optional output stages, never transport substitutes.

P4 registers a capability union rather than an app shell. `bpp-paint`,
`bpp-matgraph`, `bpp-vse`, `bpp-fonts`, `bpp-audio`, and `bpp-bridge` adapt
native Blender data. P5 freezes OS, device, driver, quality, speed, memory,
cancellation, package, and recovery matrices.

## Decision register

The local planning archive is translated into the following English rules:

- D01-B: source-compatible shadows for imported projects; enhanced RGB/medium
  shadow work for new projects after evidence.
- D03-C: source-compatible and enhanced node semantics are persisted separately
  from shadow policy.
- D04-C/D05-C: compare `F(E[L])` and `E[F(L)]`; do not freeze a new NPR or GI
  default until paired evidence is accepted.
- D08-C/D09-C: preserve source-compatible media and support a complete mixed
  transport domain; camera and shutter policy remain scene-level.
- D10-C/D11-A: publish linear light groups and signed fixed-plate Shadow Catcher
  residuals when the selected nonlinear NPR state cannot be represented directly.
- D12-A/D13-A: factory and no-scene material defaults are EEVEE, with explicit
  backend overrides.
- D14-B: backend switching is discrete and right-continuous at the sampled shutter
  time. No interpolation.
- D15-B/D16-B/D17-C/D18-A: migrate unambiguous projects, ask at real conflicts,
  require explicit local copies for linked data, and preserve stable AOV mappings.
- D20-B/D23-B: hosts and opt-in compatibility bridges are allowed; third-party
  packages stay intact and alternate execution is project-authorized with receipts.
- D22-B: develop Windows-first, not Windows-only.
- D25-B/D26-B: freeze static and temporal quality profiles only after independent
  baseline/reference measurement.
- D27-C/D28-C/D29-B/D30-C: measure budgets before freezing speed, UI, memory,
  and cancellation limits.
- D31-B: P5 requires at least 24 continuous hours and 1,000 lifecycle cycles.
- D32-A: reproduce stock defects, fix the minimum local regression, and record
  paired evidence before upstream work.
- R01-C/R02-C/R03-A/R04-C/R05-C/R06-C: use native owners for provable domains,
  a full rebuild for correctness, final geometry from native generators, explicit
  OSL capability routing, and precompiled plus offline-certified kernels.

FUP-01-FUP-18 remain open. In particular, paired hybrid evidence, a new NPR/GI
default, mixed media, final project/plugin lists, device and driver targets,
quality thresholds, performance budgets, cancellation limits, kernel packaging,
and 24-hour stability evidence still need measured or approved results.

## Hybrid ray tracing architecture

### Transport owner

The proposed pipeline has one shared scene authority and separate acceleration
structures for EEVEE and Cycles. EEVEE uses HZB for candidate near-field traces.
Off-screen `VK_KHR_ray_query` paths use a native Vulkan BLAS/TLAS. Cycles uses
its native BVH and Embree 4.4.1 or GPU BVH. Neither cache can substitute for
authoritative hit state or Film ownership.

This is an integration proposal. Stock EEVEE already has planar, screen, and
fallback ray traces using front/back HZB passes. The landed hybrid Raycast service
is a typed CPU reference and native query protocol, not proof that Vulkan ray
queries or acceleration structures are implemented.

### EEVEE near-field and exact traces

1. Build HZB front/back depth after native depth rasterization.
2. Traverse screen rays with existing EEVEE Hi-Z for approximate near-field
   contact, glossy secondary rays, and preview reflection/refraction hints.
3. Reuse the exact view, mip, roughness, direction, and screen UV in the existing
   EEVEE trace passes. A screen miss is not a world miss.
4. For exact, off-screen, or invalid HZB domains, submit inline
   `VK_KHR_ray_query` traces from the Vulkan compute/raster stage. Use the
   acceleration structure, ray direction, hit/t, barycentrics, primitive, and
   instance identity as the first result.
5. Resolve material and continuation through the original graph or Cycles surface
   adapter. Unsupported OSL, curves, displacement, media, or alpha geometry
   produces an explicit capability status.

GHOST/Vulkan device creation must capability-probe Vulkan ray query, acceleration
structures, buffer device address, descriptor indexing, synchronization2, and
deferred host operations. Inline ray queries require no ray tracing pipeline or
SBT. No second Blender device or queue is allowed.

### Cycles BVH and surface continuation

Use a read-only shared primitive authority to build each backend's native
acceleration structure. Preserve source UID, instance UID, persistent ID,
material slot, final position/normal, UV/derivatives, curves/hair, displacement,
motion, and medium interval. The Cycles path resumes from exact native BVH hits
and reconstructs `ShaderData`/SVM attributes through existing hybrid raycast
hooks.

Refit for compatible geometry edits; rebuild on topology or displacement changes.
Separate scene epoch, acceleration structure generation, queue completion,
ticket, and publication. Do not publish a hit or surface sample merely because a
CPU reference matched.

### Surface and world radiance reuse

Near-field screen radiance can cache a view-local surface response keyed by
world epoch, primary ray, hit primitive/instance, direction, roughness, view,
surface policy, and material profile. World-space probes cache independent
radiance keyed by world/epoch, probe index/face, remap, irradiance state,
dependencies, and ticket/generation.

This cache split is an implementation pattern, not a claim that SSRC or WSRC is
already landed. Both caches begin private and become published only after GPU
completion and dependency validation. Stale/expired entries may be preview-only;
final output rejects stale entries. A cache result remains a single estimator;
it cannot be combined again with the same direct or GI result.

### Temporal reconstruction

EEVEE should keep the unjittered camera for velocity and apply the provider
Halton(2, 3) jitter at render resolution. Keep `RenderBuffers` Combined, Depth,
and Motion separate. Dispatch FSR only after a native raw integrated result,
explicit depth/motion history reset, and Vulkan barriers. No duplicate temporal
accumulation is allowed.

For Cycles HIP, use motion/depth-reprojected EMA plus YCoCg variance clamping.
Run `OIDNDenoiserGPU` through the `DEVICE_HIP` role. Probe Linux `OPAQUE_FD`,
external memory, and external semaphore support before zero-copy sharing.
Use either Vulkan-owned memory with HIP import and HIP-to-Vulkan semaphores or
an explicit staging fallback. Vulkan and HIP must keep one owner and wait/signal
pair at each lifetime boundary.

FSR and Temporal-OIDN receive production raw linear data only after P1 transport
ownership passes. They cannot hide missing shadows, GI, media, or ray state.

### Ray tracing validation

1. Add analytical HZB/contact fixtures with screen and world miss distinctions.
2. Compare stock EEVEE and HZB ray traces on primary and secondary rays.
3. Compare HZB and Vulkan ray query results on the same hit/normal/depth/UV path.
4. Compare Cycles native BVH hits and SVM attribute output to the shared authority.
5. Exercise dynamic BLAS/TLAS rebuild/refit, topology/instance/displacement edits,
   epoch cancellation, stale tickets, and queue/device loss.
6. Run mirror, transmissive, SSS, hair, media, NPR, and probe cases in 512x512
   with the P1 256/1024 sample settings. Compare per-pixel coverage and raw
   scene-linear result, then compare temporal drift and reconstruction separately.

Planned acceleration structures and caches do not change P1 exit criteria.
Acceptance requires native full-image execution, independent references, correct
publication, and device recovery evidence.

## Source inventory

Planning evidence comes from `temp/planning/`; the live implementation evidence
comes from this repository. The archive is read-only and remains outside Git.
Important archive sources are:

- `planning/blenderpp-material-hybrid-plan.zh-CN.md`
- `planning/decisions/approved-decisions.zh-CN.md`
- `planning/decisions/decision-register.json`
- `planning/stages/p1-remaining-implementation.zh-CN.md` through
  `planning/stages/p5-device-production-acceptance.zh-CN.md`
- `research/blenderpp-renderer-study.zh-CN.md`
- `research/p1-implementation-progress.zh-CN.md`
- `research/p1-continuation-handoff.json`
- the P1 Raycast and probe research records
