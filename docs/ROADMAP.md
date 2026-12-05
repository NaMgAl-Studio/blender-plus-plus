# Blender++ roadmap

The current branch has the Blender 5.2.2 core, first-party hybrid diagnostics and
fixtures, and the Rust scaffold with a DLL-only FSR provider build command.
The 5.3 backports, mixed production renderer and studio tools below are planned.

The [hybrid engine architecture](HYBRID_ENGINE_ARCHITECTURE.md) records landed P1 code,
P1-P5 Rust boundaries, and the proposed HZB plus Vulkan ray-query/Cycles BVH rendering
track.

## Studio integration

| Track | Sequence | Ready when |
| --- | --- | --- |
| Native editing and baking | Take the [5.3 backports](IMPLEMENTATION_RESEARCH.md#blender-53-backport-priorities) for ripple and Blade, conservative UV bake coverage, compositor strip inputs and standard OTIO. | Native undo and older `.blend` files still work; the tests cover actual strip edits, bake margins, effect overrides and interchange losses. |
| Studio host, paint and materials | Develop the Rust ABI and font catalog in parallel. Reconcile Vulkan before mounting the tool regions. Add the UDIM layer stack and tileable texture cook on Blender's `Image`/`ImBuf` and Principled outputs. | Regions share Blender's device; native UI still works without them. Texture edits survive undo/save/reload and look correct in both preview engines. |
| VSE finishing and Dōri | After native strip edits and timing tests, add FCPXML, parameter velocity, loudness and caption workflows. Ship role metadata and proxy/BWF round-trip before live sync and Steam Audio. | Fractional and drop-frame timecode align on reimport; ordinary Audaspace playback stays intact without the optional spatial SDK. |
| GPU reconstruction | Run the [FSR provider](IMPLEMENTATION_RESEARCH.md#fsr-411-provider-and-setup) on Blender's Vulkan device after the native Vulkan baseline. Start with render-resolution EEVEE inputs and a direct output. Probe Cycles HIP/OIDN interop separately. | Native rendering stays usable without the provider. A GPU capture proves the supported copy-free dispatch path and correct history resets. |
| Hybrid ray tracing | Use EEVEE HZB and validated off-screen Vulkan ray queries beside Cycles native BVH lookups. Add near-screen and world-probe radiance reuse only after transport ownership and GPU publication are proven. | HZB, ray-query, Cycles BVH and both cache domains pass paired hit, temporal, media, cancellation and stale-publication fixtures; no cache hides P1 transport defects. |

Use native Blender where it covers the requirement better. Keep ArtCraft's distinct
authoring and interchange features, without importing its standalone editors or
creating another GPU device. GPU reconstruction and audio plug-ins are optional;
they do not decide whether the hybrid renderer is correct.

## Hybrid renderer milestones

Qualify P0, then the P2a diagnostic scaffold, P1, the rest of P2, P3, P4 and P5.
P2 data work can overlap P3 once their contracts are stable. Earlier failures still
block promotion. Each stage has a different acceptance question.

| Stage | Deliverable and exit criteria |
| --- | --- |
| P0: Stock reference | Reproduce single-engine rendering on pinned stock executables with frozen scenes, settings and device identities. Keep known stock failures separate. The archived Windows 5.2.2 runs are a historical baseline; capture the 5.3.0 fixtures separately for backports. |
| P2a: Diagnostic scaffold | Material RNA and output selection, shared scene/dispatch contracts and a diagnostic engine are in the tree. It reports unresolved geometry or routing and does not present a production render. |
| P1: Interaction risk | Prove actual EEVEE and Cycles evaluations across the complete shadow, secondary-path, light-ownership, geometry and volume matrices. P1 is open; component captures and contract tests are only partial evidence. |
| P2: Host and saved data | Finish engine sessions, material defaults and discrete backend animation, migration, library overrides, capability queries and scene invalidation. Prove undo, Append/Link and cross-process reload with native RNA; compare incremental evaluation with a full rebuild. |
| P3: Integrated rendering | Run one scene and Film from primary and secondary hits through lighting, media and shared shutter/lens sampling. Qualify real output passes, nonlinear light-group recomputation, fixed-plate Shadow Catcher, viewport/final lifetimes and cancellation. |
| P4: Feature and plug-in coverage | Build a capability registry for the union of EEVEE and Cycles features in scope. Cover special nodes/OSL, curves and displacement, volumes, baking, Grease Pencil, compositing and batch rendering. Test agreed plug-in versions in representative projects through install, operators, render, undo and reload. Adapt the host or add opt-in compatibility extensions; leave third-party packages intact. |
| P5: Devices and production release | Qualify agreed device/driver pairs, offline package installs, quality, latency, memory and recovery at fixed quality. Add `bpp-xtask` release packaging for a signed, target-specific update manifest and the opt-in updater's staged multi-directory install, Windows helper handoff, first-start health check and rollback. Never self-overwrite system/package-manager installs. A Windows internal build may come first; release claims require the agreed cross-platform matrix. Allow only explicit, certified alternate execution and keep actual executor receipts. |

### P1 exit tests

The October 24 planning audit leaves P1 in progress and the complete E01–E18
interaction suite `NOT_RUN`. Some native surface, forward/deferred query, shadow
page and volume-observer components had separate captures. Do not transfer those
results to another binary or substitute them for the complete trials.

1. Cover all four EEVEE/Cycles receiver–occluder pairings in the 180-case,
   two-policy shadow matrix, plus the specified animated cases. Include transparent,
   displaced and strand occluders, RGB attenuation and link rules.
2. Run the two-profile, two-observer secondary-hit matrix over 32 case classes and
   48 frames. Require actual mirror/glass hits, off-screen and nested materials,
   source versus enhanced node values, real attribute/Raycast/SSS cases and
   unchanged internal path state on resume.
3. Compare direct, GI, emission and world contributions separately. Qualify
   procedural lights, probe publication and invalidation, and the two NPR threshold
   orders before approving a new default.
4. Verify authoritative hair, displacement and per-face material identity; use
   overlapping media, distinct phase lobes, shared shutter/lens sampling and
   backend keys on exact time boundaries. A native volume capture alone cannot
   pass this mixed-transport test.
5. Run the real fixture matrix and the matching native regressions on one binary.
   Exercise UI cancellation, stale generation rejection and rerender after fault
   and resource recovery. Keep expected rejection tests separate from positive
   rendering results.

## Release evidence

- The local decision record selected the architecture and policies. Its 18 open
  follow-ups still include NPR/GI defaults, actual projects and plug-ins, device
  targets, compositing samples and measured budgets. Freeze references and numeric
  thresholds before acceptance. Evaluate undenoised scene-linear output first and
  record temporal and performance measurements separately.
- The viewport design targets are a responsive UI at 30 Hz or better and a P95
  of 250 ms or less for the first correct new-epoch preview after a warm edit in
  the agreed profile. These are targets, not measurements. Cold compile, final
  convergence, memory and cancel/recovery budgets still need measurement.
- The release reliability floor is both 24 continuous hours and 1,000 session
  cycles. Cover pressure without silently reducing precision or samples, and test
  cancellation, generation isolation, resource reuse and terminal device failure.
  Validate precompiled kernels and any certified offline compilation route in a
  clean install, including real project and plug-in workloads.
- Qualify updater signatures and archive hashes, target/compatibility rejection,
  user-data/provider preservation, interrupted multi-directory swaps, first-start
  health-check rollback, offline behavior, and Linux/Windows/macOS install detection.
  Keep the signed manifest and its release artifacts bound to the same version and
  target; test package-manager installs without allowing self-overwrite.
