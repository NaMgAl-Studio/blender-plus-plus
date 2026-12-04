/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#include "blender/hybrid_volume.h"
#include "blender/session.h"
#include "blender/sync.h"
#include "blender/util.h"
#include "device/cpu/kernel.h"
#include "kernel/device/cpu/globals.h"
#include "kernel/integrator/state.h"
#include "scene/camera.h"
#include "scene/integrator.h"
#include "scene/shader.h"
#include "util/scoped_defer.h"
#include "RE_hybrid_scene.hh"
#include "hybrid/hybrid_scheduler.hh"
#include "DEG_depsgraph.hh"
#include "DEG_depsgraph_query.hh"
#include "DNA_material_types.h"
#include "DNA_scene_types.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <map>
#include <limits>

CCL_NAMESPACE_BEGIN

const char *hybrid_volume_status_name(const HybridVolumeStatus status)
{
  switch (status) {
#define CASE(name) case HybridVolumeStatus::name: return #name
    CASE(VersionMismatch); CASE(NativeVolumeStageRequired); CASE(InvalidInput);
    CASE(UnsupportedKernel); CASE(UnauthorizedBackend); CASE(StackEntryMismatch);
    CASE(ShaderMismatch); CASE(CacheMiss); CASE(MissingVolumeOutput);
    CASE(UnsupportedNativePhase); CASE(InsufficientPhaseCapacity);
    CASE(NonFiniteCoefficients); CASE(Evaluated);
#undef CASE
  }
  return "UnknownVolumeStatus";
}

/* Diagnostic checks use byte equality; the FNV witness is NOT the equality
 * test and is not substituted for a source/binary SHA256. */
static uint64_t volume_bytes_hash(const void *data, const size_t length)
{
  uint64_t hash = 14695981039346656037ULL;
  const auto *bytes = static_cast<const unsigned char *>(data);
  for (size_t i = 0; i < length; i++) {
    hash = (hash ^ bytes[i]) * 1099511628211ULL;
  }
  return hash;
}

/* Exact diagnostic bytes and member spans retain every mismatch for diagnosis.
 * No address is interpreted or reused as a cross-epoch resource handle. */
static string volume_state_bytes_hex(const IntegratorStateCPU &state)
{
  constexpr char hex[] = "0123456789abcdef";
  const auto *bytes = reinterpret_cast<const unsigned char *>(&state);
  string result(2 * sizeof(state), '0');
  for (size_t i = 0; i < sizeof(state); i++) {
    result[2*i] = hex[bytes[i] >> 4]; result[2*i+1] = hex[bytes[i] & 15];
  }
  return result;
}
static vector<HybridVolumeStateField> volume_state_fields(const IntegratorStateCPU &state)
{
  vector<HybridVolumeStateField> fields;
  const auto *base = reinterpret_cast<const unsigned char *>(&state);
  const auto append = [&](const string &name, const char *type, const void *value, const size_t size) {
    fields.push_back({name, type, size_t(static_cast<const unsigned char *>(value)-base), size});
  };
#define KERNEL_STRUCT_BEGIN(name)
#define KERNEL_STRUCT_BEGIN_PACKED(parent, feature)
#define KERNEL_STRUCT_MEMBER(parent, type, name, feature) \
  append(#parent "." #name, #type, &state.parent.name, sizeof(state.parent.name));
#define KERNEL_STRUCT_MEMBER_PACKED KERNEL_STRUCT_MEMBER
#define KERNEL_STRUCT_ARRAY_MEMBER(parent, type, name, feature) \
  for (size_t index=0; index<sizeof(state.parent)/sizeof(state.parent[0]); index++) { \
    append(string(#parent "[")+std::to_string(index)+"]." #name, #type, \
           &state.parent[index].name, sizeof(state.parent[index].name)); \
  }
#define KERNEL_STRUCT_END(name)
#define KERNEL_STRUCT_END_ARRAY(name, cpu, gpu)
#define KERNEL_STRUCT_VOLUME_STACK_SIZE MAX_VOLUME_STACK_SIZE
#include "kernel/integrator/state_template.h"
#undef KERNEL_STRUCT_MEMBER
#undef KERNEL_STRUCT_ARRAY_MEMBER
  for (int selector=0; selector<2; selector++) {
    const auto &shadow = selector == 0 ? state.shadow : state.ao;
    const string prefix = selector == 0 ? "shadow." : "ao.";
#define KERNEL_STRUCT_MEMBER(parent, type, name, feature) \
    append(prefix + #parent "." #name, #type, &shadow.parent.name, sizeof(shadow.parent.name));
#define KERNEL_STRUCT_ARRAY_MEMBER(parent, type, name, feature) \
    for (size_t index=0; index<sizeof(shadow.parent)/sizeof(shadow.parent[0]); index++) { \
      append(prefix + #parent "["+std::to_string(index)+"]." #name, #type, \
             &shadow.parent[index].name, sizeof(shadow.parent[index].name)); \
    }
#include "kernel/integrator/shadow_state_template.h"
#undef KERNEL_STRUCT_MEMBER
#undef KERNEL_STRUCT_ARRAY_MEMBER
  }
#undef KERNEL_STRUCT_BEGIN
#undef KERNEL_STRUCT_BEGIN_PACKED
#undef KERNEL_STRUCT_MEMBER_PACKED
#undef KERNEL_STRUCT_END
#undef KERNEL_STRUCT_END_ARRAY
#undef KERNEL_STRUCT_VOLUME_STACK_SIZE
  return fields;
}

bool BlenderSession::hybrid_volume_capture(blender::Depsgraph &depsgraph,
                                            const vector<HybridCameraSample> &pixels,
                                            vector<HybridVolumeCapture> &results,
                                            string &error,
                                            const bool observer,
                                            const int fault)
{
  namespace hybrid = blender::render::hybrid;
  if (session || DEG_get_mode(&depsgraph) != blender::DAG_EVAL_RENDER ||
      !DEG_is_fully_evaluated(&depsgraph))
  { error = "VolumeCaptureRequiresFreshFullyEvaluatedRenderSession"; return false; }
  if (fault < 0 || fault > 9 || (fault && !observer)) {
    error = "InvalidVolumeCaptureFaultOrObserver"; return false;
  }
  const auto shared = hybrid::sync_depsgraph(&depsgraph);
  if (!shared.ok()) { error = "Volume common scene: " + shared.errors.front(); return false; }
  /* This observer never substitutes Cycles for EV. The old mixed-service
   * guards stay in place. Mixed EV/CY integration is separate unfinished work. */
  for (const auto &material : shared.snapshot.materials) {
    if (material.backend != hybrid::Backend::Cycles) {
      error = "VolumeCoefficientObserverRequiresAllUsedMaterialsExplicitCY"; return false;
    }
  }
  auto *evaluated_scene = DEG_get_evaluated_scene(&depsgraph);
  auto scene_ptr = RNA_id_pointer_create(&evaluated_scene->id);
  auto cycles_ptr = RNA_pointer_get(&scene_ptr, "cycles");
  if (get_enum(cycles_ptr, "device") != 0) {
    error = "VolumeCoefficientObserverRequiresExplicitCPU_NoFallback"; return false;
  }
  reset_session(*b_data, depsgraph);
  if (session->params.device.type != DEVICE_CPU) {
    error = "VolumeCoefficientObserverCPUDeviceRequired_NoFallback"; return false;
  }
  sync->hybrid_probe = true;
  sync->sync_data(*b_render, depsgraph, nullptr, nullptr, nullptr, width, height,
                  &python_thread_state, session->params.denoise_device);
  sync->sync_camera(*b_render, width, height, "");
  scene->camera->set_screen_size(width, height);
  scene->integrator->set_aa_samples(session->params.samples);
  scene->integrator->set_use_sample_subset(session->params.use_sample_subset);
  scene->integrator->set_sample_subset_offset(session->params.sample_subset_offset);
  scene->integrator->set_sample_subset_length(session->params.sample_subset_length);
  for (const auto &[shader, binding] : sync->hybrid_materials) {
    const bool used = std::any_of(shared.snapshot.materials.begin(), shared.snapshot.materials.end(),
        [&](const auto &m) { return m.id == binding.material_id; });
    if (used && (!binding.error.empty() || binding.backend != blender::MA_HYBRID_CYCLES)) {
      error = binding.error.empty() ? "VolumeUsedMaterialBackendMismatch" : binding.error; return false;
    }
  }
  builtin_images_load();
  { const thread_scoped_lock lock(scene->mutex); scene->update(session->progress); }
  if (session->progress.get_cancel() || session->device->have_error()) {
    error = "VolumeNativeSceneUpdateFailedOrCancelled"; return false;
  }
  if (scene->need_motion() == Scene::MOTION_BLUR) {
    error = "VolumeCommonShutterNotConnected"; return false;
  }
  Device *device = session->device.get();
  auto *globals = device->acquire_cpu_kernel_thread_globals();
  SCOPED_DEFER(device->release_cpu_kernel_thread_globals());
  if (globals->empty()) { error = "VolumeMissingCPUKernelGlobals"; return false; }
  const auto &kg = globals->front();
  if (kg.data.background.volume_shader != SHADER_NONE) {
    error = "VolumeWorldMediumIdentityNotConnected"; return false;
  }
  if (kg.data.integrator.num_lights || kg.data.integrator.has_shadow_catcher ||
      kg.data.integrator.use_surface_guiding || kg.data.integrator.use_volume_guiding)
  { error = "VolumeObserverNativeLightShadowGuidingNotConnected"; return false; }
  const auto objects = sync->hybrid_object_bindings();
  map<int, BlenderSync::HybridMaterialBinding> materials;
  for (const auto &[shader, binding] : sync->hybrid_materials) { materials[int(shader->id)] = binding; }
  std::map<uint64_t, std::pair<uint64_t, uint64_t>> medium_identities;
  const auto &film = kg.data.film;
  const int camera_width = int(kg.data.cam.width), camera_height = int(kg.data.cam.height);
  if (camera_width <= 0 || camera_height <= 0 || film.pass_stride <= 0 ||
      film.pass_combined == PASS_UNUSED ||
      size_t(camera_width) * camera_height > SIZE_MAX / film.pass_stride)
  { error = "VolumeInvalidNativeFilmLayout"; return false; }
  const auto &kernels = Device::get_cpu_kernels();
  hybrid::ReferenceScheduler scheduler(4096);
  const uint64_t generation = scheduler.begin_generation(shared.snapshot.epoch, shared.snapshot.time);
  uint64_t request = 0;
  for (const auto &pixel : pixels) {
    if (pixel.x < 0 || pixel.x >= camera_width || pixel.y < 0 || pixel.y >= camera_height ||
        pixel.sample < 0 || pixel.sample >= session->params.samples)
    { error = "VolumePixelOrSampleOutOfConfiguredRange"; return false; }
    vector<float> buffer(size_t(camera_width) * camera_height * film.pass_stride, 0.0f);
    IntegratorStateCPU state;
    std::memset(&state, 0, sizeof(state));
    KernelWorkTile tile = {};
    tile.x = pixel.x; tile.y = pixel.y; tile.w = tile.h = tile.num_samples = 1;
    tile.start_sample = tile.sample_offset = pixel.sample; tile.stride = camera_width;
    HybridVolumeCapture result;
    result.pixel = pixel; result.epoch = shared.snapshot.epoch; result.generation = generation;
    result.frame_time = shared.snapshot.time; result.observer_enabled = observer; result.fault = fault;
    if (!kernels.integrator_init_from_camera(&kg, &state, &tile, buffer.data()) ||
        state.path.sample != uint(pixel.sample))
    { error = "VolumeOriginalCameraInitializationFailed"; return false; }
    /* Both branches start as byte-exact copies of the SAME genuine camera
     * initialization in the SAME synchronized native scene. Original megakernel
     * is an independent transport control, never a reconstructed probe ray or
     * a reference from another session's local shader/object numbering. */
    IntegratorStateCPU original_baseline;
    std::memcpy(&original_baseline, &state, sizeof(state));
    auto original_film = buffer;
    kernels.integrator_megakernel(&kg, &original_baseline, original_film.data());
    result.original_baseline_complete = !original_baseline.path.queued_kernel &&
        !original_baseline.shadow.shadow_path.queued_kernel && !original_baseline.ao.shadow_path.queued_kernel;
    if (!result.original_baseline_complete) { error = "VolumeOriginalMegakernelBaselineIncomplete"; return false; }
    for (;;) {
      if (session->progress.get_cancel()) { error = "VolumeCaptureCancelled"; return false; }
      HybridVolumePathOutput step;
      IntegratorStateCPU before_step;
      std::memcpy(&before_step, &state, sizeof(state));
      kernels.hybrid_volume_path_step(&kg, &state, buffer.data(), SHADER_NONE, false, &step);
      if (step.status == HybridVolumePathStatus::Complete) { result.status = "CompleteNativeCYVolumePath"; break; }
      if (step.status == HybridVolumePathStatus::Advanced) {
        if (std::memcmp(&before_step, &state, sizeof(state)) == 0) {
          error = "VolumeNativeCacheMissOrNoProgress"; return false;
        }
        continue;
      }
      if (step.status == HybridVolumePathStatus::SurfaceReady) {
        const auto material = materials.find(step.shader);
        if (material == materials.end() || material->second.backend != blender::MA_HYBRID_CYCLES ||
            !material->second.error.empty())
        { error = "VolumeNativeSurfaceNotAuthorized"; return false; }
        kernels.hybrid_volume_path_step(&kg, &state, buffer.data(), step.shader, false, &step);
        if (step.status != HybridVolumePathStatus::Advanced) {
          error = "VolumeNativeSurfaceContinuationFailed"; return false;
        }
        continue;
      }
      if (step.status != HybridVolumePathStatus::VolumeReady) {
        error = "VolumeUnsupportedNativeStep_" + std::to_string(int(step.status)); return false;
      }
      HybridVolumeSegmentCapture segment;
      segment.queued_kernel = step.queued_kernel; segment.ray = step.ray;
      segment.intersection = step.intersection;
      segment.bounce = state.path.bounce; segment.transparent_bounce = state.path.transparent_bounce;
      segment.glossy_bounce = state.path.glossy_bounce;
      segment.transmission_bounce = state.path.transmission_bounce;
      segment.volume_bounce = state.path.volume_bounce;
      segment.rng_pixel = state.path.rng_pixel; segment.rng_offset = state.path.rng_offset;
      segment.sample = state.path.sample; segment.flag = state.path.flag;
      segment.native_stack_initialized = true;
      const float end = step.intersection.prim == PRIM_NONE ? step.ray.tmax :
                          std::min(step.ray.tmax, step.intersection.t);
      if (!std::isfinite(end) || end <= step.ray.tmin) {
        error = "VolumeObserverRequiresFiniteNonemptyNativeInterval"; return false;
      }
      bool terminated = false;
      for (int i = 0; i < kg.data.volume_stack_size; i++) {
        const auto &entry = state.volume_stack[i];
        if (entry.shader == SHADER_NONE) { terminated = true; break; }
        const int shader = entry.shader & SHADER_MASK;
        const auto material = materials.find(shader);
        const auto object = std::find_if(objects.begin(), objects.end(),
            [&](const auto &value) { return value.object_index == entry.object; });
        if (material == materials.end() || material->second.backend != blender::MA_HYBRID_CYCLES ||
            !material->second.error.empty() || object == objects.end())
        { error = "VolumeNativeStackEntryNotAuthorizedOrMapped"; return false; }
        const auto instance = std::find_if(shared.instances.begin(), shared.instances.end(),
            [&](const auto &value) { return value.object_uid == object->object_uid &&
              value.parent_uid == object->parent_uid && value.is_instance == object->is_instance &&
              std::equal(value.persistent_id.begin(), value.persistent_id.end(), object->persistent_id); });
        if (instance == shared.instances.end() ||
            !std::any_of(shared.snapshot.triangles.begin(), shared.snapshot.triangles.end(),
                [&](const auto &tri) { return tri.instance_id == instance->id &&
                  shared.snapshot.materials[tri.material_index].id == material->second.material_id; }))
        { error = "VolumeCommonInstanceMaterialIdentityMismatch"; return false; }
        /* Compound object+shader identity, with explicit collision rejection. */
        const std::array<uint64_t, 2> identity{instance->id, material->second.material_id};
        const uint64_t medium = volume_bytes_hash(identity.data(), sizeof(identity));
        const auto pair = std::make_pair(identity[0], identity[1]);
        const auto found = medium_identities.find(medium);
        if (!medium || (found != medium_identities.end() && found->second != pair)) {
          error = "VolumeMediumIdentityHashCollision"; return false;
        }
        medium_identities[medium] = pair;
        for (const float fraction : {0.25f, 0.5f, 0.75f}) {
          HybridVolumeEntryCapture capture;
          capture.instance_id = instance->id; capture.material_id = material->second.material_id;
          auto &input = capture.input;
          input.epoch = shared.snapshot.epoch; input.generation = generation;
          input.request_id = ++request; input.medium_id = medium;
          input.authorized_backend = material->second.backend; input.stack_index = i;
          input.expected_object = entry.object; input.expected_shader = shader;
          input.distance = step.ray.tmin + fraction * (end - step.ray.tmin);
          if (observer) {
            /* Faults are deliberate negative diagnostics, never successful
             * capability results. Original state is not edited to create them. */
            if (fault == 1) { input.version++; }
            if (fault == 2) { input.authorized_backend = 1; }
            if (fault == 3) { input.stack_index = kg.data.volume_stack_size; }
            if (fault == 4) { input.expected_object = OBJECT_NONE; }
            if (fault == 5) { input.expected_shader = (shader + 1) % kg.shaders.width; }
            if (fault == 6) { input.distance = std::nextafter(end, std::numeric_limits<float>::infinity()); }
            if (fault == 8) { input.request_id = 0; }
            IntegratorStateCPU evaluated_state;
            std::memcpy(&evaluated_state, &state, sizeof(state));
            if (fault == 9) { evaluated_state.path.queued_kernel = DEVICE_KERNEL_INTEGRATOR_INTERSECT_CLOSEST; }
            IntegratorStateCPU state_before;
            std::memcpy(&state_before, &evaluated_state, sizeof(state));
            const auto film_before = buffer;
            const uint capacity = fault == 7 ? 0 : kg.data.max_closures;
            vector<HybridVolumePhase> phases(kg.data.max_closures);
            std::memset(phases.data(), 0x5a, phases.size() * sizeof(HybridVolumePhase));
            vector<unsigned char> phase_before(phases.size() * sizeof(HybridVolumePhase));
            std::memcpy(phase_before.data(), phases.data(), phase_before.size());
            capture.state_hash_before = volume_bytes_hash(&state_before, sizeof(state_before));
            capture.film_hash_before = volume_bytes_hash(buffer.data(), buffer.size() * sizeof(float));
            /* Positive calls use the actual live native state, NOT the copy.
             * The wrong-stage fault alone evaluates an explicitly marked copy. */
            const IntegratorStateCPU *native_state = fault == 9 ? &evaluated_state : &state;
            kernels.hybrid_volume_coefficients(&kg, native_state, &input, &capture.output,
                                               phases.data(), capacity);
            capture.state_bytes = sizeof(state); capture.film_bytes = buffer.size() * sizeof(float);
            capture.state_untouched_exact = std::memcmp(native_state, &state_before, sizeof(state)) == 0;
            capture.film_untouched_exact = std::memcmp(buffer.data(), film_before.data(), capture.film_bytes) == 0;
            capture.state_hash_after = volume_bytes_hash(native_state, sizeof(state));
            capture.film_hash_after = volume_bytes_hash(buffer.data(), capture.film_bytes);
            capture.rejected_phase_storage_untouched_exact = std::memcmp(phases.data(), phase_before.data(),
                                                    phases.size() * sizeof(HybridVolumePhase)) == 0;
            if (!capture.state_untouched_exact || !capture.film_untouched_exact) {
              error = "VolumeObserverMutatedOriginalStateOrFilm"; return false;
            }
            if (capture.output.status == HybridVolumeStatus::Evaluated) {
              phases.resize(capture.output.phase_count); capture.phases = std::move(phases);
            }
            else if (!fault) { error = hybrid_volume_status_name(capture.output.status); return false; }
          }
          segment.entries.push_back(std::move(capture));
        }
      }
      if (!terminated || segment.entries.empty()) {
        error = "VolumeNativeStackMissingTerminatorOrEntries"; return false;
      }
      result.segments.push_back(std::move(segment));
      /* Every entry was host-authorized. This is unchanged ORIGINAL Cycles
       * transport, not the planned mixed-medium continuation/integrator. */
      kernels.hybrid_volume_path_step(&kg, &state, buffer.data(), SHADER_NONE, true, &step);
      if (step.status != HybridVolumePathStatus::Advanced) {
        error = "VolumeNativeTransportContinuationFailed"; return false;
      }
    }
    const size_t offset = (size_t(pixel.x) + size_t(pixel.y) * camera_width) * film.pass_stride + film.pass_combined;
    result.combined = make_float4(buffer[offset], buffer[offset + 1], buffer[offset + 2], buffer[offset + 3]);
    result.final_state_hash = volume_bytes_hash(&state, sizeof(state));
    result.final_film_hash = volume_bytes_hash(buffer.data(), buffer.size() * sizeof(float));
    result.original_baseline_state_hash = volume_bytes_hash(&original_baseline, sizeof(original_baseline));
    result.original_baseline_film_hash = volume_bytes_hash(original_film.data(), original_film.size() * sizeof(float));
    result.same_scene_original_state_exact = std::memcmp(&original_baseline, &state, sizeof(state)) == 0;
    result.same_scene_original_film_exact = std::memcmp(original_film.data(), buffer.data(), buffer.size() * sizeof(float)) == 0;
    result.final_state_bytes_hex = volume_state_bytes_hex(state);
    result.original_baseline_state_bytes_hex = volume_state_bytes_hex(original_baseline);
    result.state_fields = volume_state_fields(state);
    results.push_back(std::move(result));
  }
  return true;
}

CCL_NAMESPACE_END
