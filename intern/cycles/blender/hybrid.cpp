/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#include "blender/session.h"
#include "blender/sync.h"
#include <cmath>
#include <cstdio>
#include <algorithm>
#include <iterator>
#include <iostream>
#include <cfloat>
#include <cstring>
#include <chrono>
#include <condition_variable>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <mutex>
#include <barrier>
#include <thread>
#include <stdexcept>
#include "kernel/integrator/state.h"
#include "scene/camera.h"

#include "RE_hybrid_scene.hh"
#include "RE_engine.h"
#include "BKE_global.hh"
#include "device/cpu/kernel.h"
#include "kernel/device/cpu/globals.h"
#include "scene/shader.h"
#include "scene/integrator.h"
#include "scene/object.h"
#include "scene/mesh.h"
#include "DNA_object_types.h"
#include "DNA_light_types.h"
#include "eevee_hybrid_query.hh"
#include "eevee_defines.hh"
#include "scene/shader_graph.h"
#include "util/progress.h"
#include "util/scoped_defer.h"

#include "DEG_depsgraph_query.hh"
#include "DEG_depsgraph.hh"
#include "DEG_depsgraph_build.hh"
#include "DNA_material_types.h"
#include "DNA_scene_types.h"
#include "DNA_world_types.h"
#include "BKE_mesh.hh"

CCL_NAMESPACE_BEGIN

static blender::render::hybrid::NodePathContext hybrid_node_path_context(
    const uint visibility, const uint flags, const std::array<uint32_t, 6> &bounces, const uint portal = 0)
{
  using namespace blender::eevee;
  blender::render::hybrid::NodePathContext context; context.available = true;
  if (visibility & PATH_RAY_VISIBILITY_CAMERA) { context.visibility |= HYBRID_NODE_CAMERA; }
  if (visibility & PATH_RAY_VISIBILITY_TRANSMIT) { context.visibility |= HYBRID_NODE_TRANSMIT; }
  if (visibility & PATH_RAY_VISIBILITY_DIFFUSE) { context.visibility |= HYBRID_NODE_DIFFUSE; }
  if (visibility & PATH_RAY_VISIBILITY_GLOSSY) { context.visibility |= HYBRID_NODE_GLOSSY; }
  if (visibility & PATH_RAY_VISIBILITY_VOLUME_SCATTER) { context.visibility |= HYBRID_NODE_VOLUME; }
  if (visibility & PATH_RAY_VISIBILITY_SHADOW) { context.visibility |= HYBRID_NODE_SHADOW; }
  if (flags & PATH_RAY_REFLECT) { context.flags |= HYBRID_NODE_REFLECT; }
  if (flags & PATH_RAY_SINGULAR) { context.flags |= HYBRID_NODE_SINGULAR; }
  if (flags & PATH_RAY_TRANSPARENT) { context.flags |= HYBRID_NODE_TRANSPARENT; }
  if (flags & PATH_RAY_EMISSION) { context.flags |= HYBRID_NODE_EMISSION; }
  std::copy(bounces.begin(), bounces.end(), context.bounces.begin());
  context.bounces[6] = portal; return context;
}

vector<BlenderSync::HybridObjectBinding> BlenderSync::hybrid_object_bindings()
{
  vector<HybridObjectBinding> result;
  if (!hybrid_probe) { return result; }
  for (const auto &[key, native_object] : object_map.key_to_scene_data()) {
    Geometry *geometry = native_object->get_geometry();
    if (key.use_particle_hair || !geometry || geometry->geometry_type != Geometry::MESH) { continue; }
    const auto *source = DEG_get_original(static_cast<blender::Object *>(key.ob));
    const auto *parent = DEG_get_original(static_cast<blender::Object *>(key.parent));
    const bool instance = key.parent != key.ob ||
        std::any_of(std::begin(key.id), std::end(key.id), [](int value) { return value != 0; });
    HybridObjectBinding binding{};
    binding.object_index = native_object->get_device_index();
    binding.prim_offset = geometry->prim_offset;
    binding.num_triangles = static_cast<Mesh *>(geometry)->num_triangles();
    binding.object_uid = source->id.session_uid;
    binding.parent_uid = instance ? parent->id.session_uid : 0;
    binding.is_instance = instance;
    binding.blocker_shadow_set = native_object->get_blocker_shadow_set();
    binding.visibility = native_object->get_visibility();
    std::copy(std::begin(key.id), std::end(key.id), std::begin(binding.persistent_id));
    result.push_back(binding);
  }
  return result;
}

vector<BlenderSync::HybridLightBinding> BlenderSync::hybrid_light_bindings()
{
  vector<HybridLightBinding> result;
  if (!hybrid_probe) { return result; }
  for (const auto &[key, native_object] : object_map.key_to_scene_data()) {
    const Geometry *geometry = native_object->get_geometry();
    if (!geometry || !geometry->is_light() || geometry->geometry_type == Geometry::BACKGROUND_LIGHT) { continue; }
    const auto *source = DEG_get_original(static_cast<blender::Object *>(key.ob));
    const auto *parent = DEG_get_original(static_cast<blender::Object *>(key.parent));
    const bool instance = key.parent != key.ob ||
        std::any_of(std::begin(key.id), std::end(key.id), [](int value) { return value != 0; });
    HybridLightBinding binding;
    binding.object_index = native_object->get_device_index();
    binding.object_uid = source->id.session_uid;
    binding.light_uid = DEG_get_original_id(static_cast<blender::ID *>(source->data))->session_uid;
    binding.parent_uid = instance ? parent->id.session_uid : 0; binding.is_instance = instance;
    std::copy(std::begin(key.id), std::end(key.id), std::begin(binding.persistent_id));
    binding.light_membership = native_object->get_light_set_membership();
    binding.shadow_membership = native_object->get_shadow_set_membership();
    result.push_back(binding);
  }
  return result;
}

bool BlenderSession::hybrid_surface_probe(blender::Depsgraph &depsgraph,
                                          const vector<HybridSurfaceInput> &inputs,
                                          vector<HybridProbeResult> &results,
                                          string &error,
                                          const int receiver_backend,
                                          const bool evaluate_eevee,
                                          const bool full_surface_segment)
{
  if (session) {
    error = "Hybrid probe requires a fresh session, not an active beauty render";
    return false;
  }
  if (DEG_get_mode(&depsgraph) != blender::DAG_EVAL_RENDER) {
    error = "Hybrid probe requires an evaluated RENDER depsgraph";
    return false;
  }
  if (!DEG_is_fully_evaluated(&depsgraph)) {
    error = "Hybrid probe requires a fully evaluated depsgraph";
    return false;
  }
  const blender::render::hybrid::SceneSyncResult shared = blender::render::hybrid::sync_depsgraph(
      &depsgraph);
  if (!shared.ok()) {
    error = "Hybrid common-scene validation: " + shared.errors.front();
    return false;
  }
  blender::Scene *evaluated_scene = DEG_get_evaluated_scene(&depsgraph);
  blender::PointerRNA scene_ptr = RNA_id_pointer_create(&evaluated_scene->id);
  blender::PointerRNA cycles_ptr = RNA_pointer_get(&scene_ptr, "cycles");
  if (get_enum(cycles_ptr, "device") != 0) {
    error = "Hybrid surface adapter requires an explicit CPU selection; GPU fallback is forbidden";
    return false;
  }
  reset_session(*b_data, depsgraph);
  if (session->params.device.type != DEVICE_CPU) {
    error = "Hybrid surface adapter is CPU-only; device fallback is forbidden";
    return false;
  }
  sync->hybrid_probe = true;
  sync->sync_data(*b_render,
                  depsgraph,
                  nullptr,
                  nullptr,
                  nullptr,
                  width,
                  height,
                  &python_thread_state,
                  session->params.denoise_device);
  for (const auto &[shader, binding] : sync->hybrid_materials) {
    if (binding.error == "EeveeVolumeAdapterUnavailable") {
      error = binding.error;
      return false;
    }
  }
  builtin_images_load();
  {
    const thread_scoped_lock lock(scene->mutex);
    scene->update(session->progress);
  }
  if (scene->need_motion() == Scene::MOTION_BLUR) {
    error = "Hybrid probe does not yet synchronize common shutter geometry";
    return false;
  }
  if (session->progress.get_cancel() || session->device->have_error()) {
    error = session->progress.get_error() ? session->progress.get_error_message() :
                                            "Hybrid probe scene update failed or was cancelled";
    return false;
  }
  /* A local surface response is not volume-segment transmittance. Do not silently drop
   * world or object media when exposing this as a shadow evaluation probe. */
  if (scene->has_volume()) {
    error = "Hybrid surface probe does not yet integrate medium segments";
    return false;
  }

  map<int, BlenderSync::HybridMaterialBinding> bindings;
  for (const auto &[shader, binding] : sync->hybrid_materials) {
    bindings[int(shader->id)] = binding;
  }
  const auto native_objects = sync->hybrid_object_bindings();
  Device *device = session->device.get();
  vector<ThreadKernelGlobalsCPU> *globals = device->acquire_cpu_kernel_thread_globals();
  SCOPED_DEFER(device->release_cpu_kernel_thread_globals());
  if (globals->empty()) {
    error = "No CPU kernel context available";
    return false;
  }
  const CPUKernels &kernels = Device::get_cpu_kernels();
  /* All scene update locks were released above. GPU dispatch must not hold them. */
  std::unique_ptr<blender::eevee::HybridQueryContext> gpu_context;
  if (evaluate_eevee) {
    gpu_context = std::make_unique<blender::eevee::HybridQueryContext>(&depsgraph);
    if (!gpu_context->ready()) { error = "MissingOrNestedEeveeQueryContext"; return false; }
  }
  blender::render::hybrid::ReferenceScheduler scheduler(4096);
  const uint64_t generation = scheduler.begin_generation(shared.snapshot.epoch, shared.snapshot.time);
  uint64_t next_event_id = 1;
  const auto evaluate_surface = [&](const HybridSurfaceInput &input, uint64_t query_id, double common_tmin) {
    const uint64_t event_id = next_event_id++;
    HybridProbeResult result;
    namespace hybrid = blender::render::hybrid;
    const hybrid::RayQuery common_query = {shared.snapshot.epoch, shared.snapshot.time,
        hybrid::RayKind::Shadow, hybrid::Backend(receiver_backend),
        {input.ray.P.x, input.ray.P.y, input.ray.P.z},
        {input.ray.D.x, input.ray.D.y, input.ray.D.z},
        common_tmin, input.ray.tmax, event_id};
    hybrid::Hit common_hit = hybrid::intersect(shared.snapshot, common_query);
    result.scene_epoch = shared.snapshot.epoch; result.scene_time = shared.snapshot.time;
    result.instance_id = common_hit.instance_id; result.primitive_id = common_hit.primitive_id;
    result.common_distance = common_hit.distance;
    HybridSurfaceInput intersect_only = input; intersect_only.evaluate_shader = SHADER_NONE;
    kernels.hybrid_surface(&globals->front(), &intersect_only, &result.surface);
    HybridSurfaceOutput &surface = result.surface;
    if (surface.status == HybridSurfaceStatus::Miss) {
      result.status = common_hit.status == hybrid::Status::Miss ? "Miss" : "CommonSceneMismatch";
      return result;
    }
    if (surface.status != HybridSurfaceStatus::Hit) { result.status = "UnsupportedGeometry"; return result; }
    /* Do not accept two nearby hits merely because their material and t match.
     * Resolve the native device object and global primitive through the full
     * instance key and primitive offset of this synchronized native scene. */
    const auto native_object = std::find_if(native_objects.begin(), native_objects.end(),
        [&](const auto &record) { return record.object_index == surface.intersection.object; });
    if (native_object == native_objects.end() ||
        surface.intersection.prim < int(native_object->prim_offset) ||
        size_t(surface.intersection.prim) >= native_object->prim_offset + native_object->num_triangles)
    { result.status = "NativePrimitiveMappingUnavailable"; return result; }
    const auto common_instance = std::find_if(shared.instances.begin(), shared.instances.end(),
        [&](const auto &instance) {
          return instance.object_uid == native_object->object_uid &&
                 instance.parent_uid == native_object->parent_uid &&
                 instance.is_instance == native_object->is_instance &&
                 std::equal(instance.persistent_id.begin(), instance.persistent_id.end(),
                            std::begin(native_object->persistent_id));
        });
    const uint64_t mapped_primitive = surface.intersection.prim - native_object->prim_offset;
    if (common_instance == shared.instances.end() || common_instance->id != common_hit.instance_id)
    { result.status = "CommonPrimitiveIdentityMismatch"; return result; }
    if (mapped_primitive != common_hit.primitive_id) {
      /* A polygon's triangulation edge is not a second physical surface.
       * The native and double traversals may choose either adjoining triangle.
       * Authorize only the mapped native triangle of the SAME evaluated polygon,
       * with a fresh exact intersection at the SAME distance. Never accept a
       * merely nearby/same-material primitive or a different coincident face. */
      size_t reference_index = shared.snapshot.triangles.size();
      size_t mapped_index = shared.snapshot.triangles.size();
      for (size_t i = 0; i < shared.snapshot.triangles.size(); i++) {
        const auto &tri = shared.snapshot.triangles[i];
        if (tri.instance_id != common_instance->id) { continue; }
        if (tri.primitive_id == common_hit.primitive_id) { reference_index = i; }
        if (tri.primitive_id == mapped_primitive) { mapped_index = i; }
      }
      if (mapped_index == shared.snapshot.triangles.size() ||
          reference_index == shared.snapshot.triangles.size() ||
          shared.primitives[mapped_index].face_index != shared.primitives[reference_index].face_index)
      { result.status = "CommonPrimitiveIdentityMismatch"; return result; }
      hybrid::Snapshot mapped_scene = shared.snapshot;
      mapped_scene.triangles = {shared.snapshot.triangles[mapped_index]};
      const auto mapped_hit = hybrid::intersect(mapped_scene, common_query);
      if (mapped_hit.status != hybrid::Status::Ready || mapped_hit.distance != common_hit.distance)
      { result.status = "CommonPrimitiveIdentityMismatch"; return result; }
      common_hit = mapped_hit;
      result.instance_id = common_hit.instance_id; result.primitive_id = common_hit.primitive_id;
      result.common_distance = common_hit.distance;
    }
    const auto found = bindings.find(surface.shader);
    if (found == bindings.end()) { result.status = "UnboundMaterial"; return result; }
    const auto &binding = found->second;
    result.material_id = binding.material_id; result.backend = binding.backend;
    result.output_identifier = binding.output_identifier;
    if (!binding.error.empty()) { result.status = binding.error; return result; }
    if (binding.backend != blender::MA_HYBRID_CYCLES && binding.backend != blender::MA_HYBRID_EEVEE) {
      result.status = "UnassignedBackend"; return result;
    }
    if (binding.backend == blender::MA_HYBRID_EEVEE && !evaluate_eevee) {
      result.status = "EeveeAdapterUnavailable"; return result;
    }
    const hybrid::Capability capabilities[] = {
        {hybrid::Backend::Cycles, hybrid::RayKind::Shadow, hybrid::Domain::ShadowTransmittance},
        {hybrid::Backend::Eevee, hybrid::RayKind::Shadow, hybrid::Domain::ShadowTransmittance}};
    const auto request = hybrid::request_evaluation(shared.snapshot, common_query, common_hit,
                                                    hybrid::Domain::ShadowTransmittance, capabilities);
    const double tolerance = 1e-5 * std::max(1.0, double(surface.intersection.t));
    if (request.status != hybrid::Status::Ready || request.material_id != binding.material_id ||
        std::abs(common_hit.distance - surface.intersection.t) > tolerance)
    { result.status = "CommonSceneMismatch"; return result; }
    if (binding.backend == blender::MA_HYBRID_EEVEE) {
      hybrid::PathContinuation path;
      path.path_id = query_id; path.rng_seed = input.seed; path.sample = input.sample;
      path.rng_dimension = input.rng_offset;
      path.bounces = {input.bounce, input.transparent_bounce, input.diffuse_bounce,
                      input.glossy_bounce, input.transmission_bounce, 0};
      path.node_path = hybrid_node_path_context(PATH_RAY_VISIBILITY_SHADOW, PATH_RAY_FLAG_NONE, path.bounces);
      const auto evaluated = blender::eevee::hybrid_surface_query_scheduled(shared,
          {common_query, common_hit, int(input.bounce)}, scheduler, generation, path);
      result.status = evaluated.status;
      if (evaluated.status == "EvaluatedEeveeGPU") {
        surface.transmittance = make_float3(evaluated.transmittance.x, evaluated.transmittance.y, evaluated.transmittance.z);
        if (!binding.transparent_shadow) { surface.transmittance = zero_float3(); }
        surface.status = HybridSurfaceStatus::Evaluated;
      }
      return result;
    }
    HybridSurfaceInput authorized = input; authorized.evaluate_shader = surface.shader;
    kernels.hybrid_surface(&globals->front(), &authorized, &surface);
    switch (surface.status) {
      case HybridSurfaceStatus::Evaluated:
        if (!binding.transparent_shadow) { surface.transmittance = zero_float3(); }
        result.status = std::isfinite(surface.transmittance.x) &&
                                std::isfinite(surface.transmittance.y) &&
                                std::isfinite(surface.transmittance.z) ?
                            "EvaluatedCycles" : "NonFiniteShaderResponse";
        break;
      case HybridSurfaceStatus::UnsupportedVolume: result.status = "UnsupportedVolume"; break;
      case HybridSurfaceStatus::UnsupportedPortal: result.status = "UnsupportedPortal"; break;
      case HybridSurfaceStatus::CacheMiss: result.status = "CacheMiss"; break;
      default: result.status = "ShaderMismatch"; break;
    }
    return result;
  };
  for (const HybridSurfaceInput &input : inputs) {
    if (session->progress.get_cancel()) { error = "Hybrid probe cancelled"; return false; }
    const uint64_t query_id = results.size() + 1;
    if (!full_surface_segment) { results.push_back(evaluate_surface(input, query_id, input.ray.tmin)); continue; }
    HybridSurfaceInput current = input;
    double common_tmin = input.ray.tmin;
    HybridProbeResult result;
    result.scene_epoch = shared.snapshot.epoch; result.scene_time = shared.snapshot.time;
    float3 accumulated = one_float3();
    const int max_transparent = scene->integrator->get_transparent_max_bounce();
    for (;;) {
      if (session->progress.get_cancel()) { error = "Hybrid segment cancelled"; return false; }
      HybridProbeResult step = evaluate_surface(current, query_id, common_tmin);
      if (step.status == "Miss") {
        result.surface.status = HybridSurfaceStatus::Evaluated;
        result.surface.transmittance = accumulated; result.status = "CompleteSurfaceShadowSegment";
        break;
      }
      if (step.status != "EvaluatedCycles" && step.status != "EvaluatedEeveeGPU") {
        result.status = step.status;
        result.surface.transmittance = zero_float3();
        break;
      }
      if (result.segment_steps.empty()) {
        result.surface = step.surface; result.instance_id = step.instance_id;
        result.primitive_id = step.primitive_id; result.material_id = step.material_id;
        result.backend = step.backend; result.output_identifier = step.output_identifier;
      }
      result.segment_steps.push_back({step.instance_id, step.primitive_id, step.material_id,
          step.backend, step.surface.intersection.t, step.surface.transmittance, step.status});
      /* Until the native all-event traversal is wired, explicitly refuse two
       * distinct coincident surfaces rather than advancing t past both and
       * claiming a complete segment with one omitted event. Adjacent triangles
       * of the same evaluated polygon are one surface, not two blockers. */
      namespace hybrid = blender::render::hybrid;
      const auto hit_triangle = std::find_if(shared.snapshot.triangles.begin(), shared.snapshot.triangles.end(),
          [&](const auto &tri) { return tri.instance_id == step.instance_id && tri.primitive_id == step.primitive_id; });
      const size_t hit_index = hit_triangle - shared.snapshot.triangles.begin();
      hybrid::Snapshot others = shared.snapshot;
      others.triangles.clear();
      for (size_t i = 0; i < shared.snapshot.triangles.size(); i++) {
        if (shared.snapshot.triangles[i].instance_id != step.instance_id ||
            shared.primitives[i].face_index != shared.primitives[hit_index].face_index) {
          others.triangles.push_back(shared.snapshot.triangles[i]);
        }
      }
      hybrid::RayQuery coincident_query{shared.snapshot.epoch, shared.snapshot.time,
          hybrid::RayKind::Shadow, hybrid::Backend(receiver_backend),
          {input.ray.P.x, input.ray.P.y, input.ray.P.z},
          {input.ray.D.x, input.ray.D.y, input.ray.D.z},
          step.common_distance, step.common_distance, query_id};
      if (hybrid::intersect(others, coincident_query).status == hybrid::Status::Ready) {
        result.surface.transmittance = zero_float3(); result.status = "CoincidentSurfaceEventsUnavailable"; break;
      }
      if (current.transparent_bounce >= max_transparent) {
        result.surface.transmittance = zero_float3(); result.status = "SurfaceShadowTransparentLimit";
        break;
      }
      accumulated *= step.surface.transmittance;
      if (!std::isfinite(accumulated.x) || !std::isfinite(accumulated.y) || !std::isfinite(accumulated.z)) {
        result.status = "NonFiniteShadowSegment"; result.surface.transmittance = zero_float3(); break;
      }
      if (is_zero(accumulated)) {
        result.surface.transmittance = accumulated; result.status = "CompleteSurfaceShadowSegment";
        break;
      }
      current.transparent_bounce++;
      current.rng_offset += PRNG_BOUNCE_NUM;
      /* Preserve each acceleration structure's own intersection precision. A float
       * Cycles t must not become the double reference cursor: it can re-hit the
       * previous surface and mismatch the next native hit. No world-scale epsilon.
       * Coincident or unresolved events still fail explicitly on mapping mismatch. */
      common_tmin = std::nextafter(step.common_distance, DBL_MAX);
      current.ray.tmin = std::nextafter(step.surface.intersection.t, FLT_MAX);
      if (current.ray.tmin > current.ray.tmax) {
        result.surface.transmittance = accumulated; result.status = "CompleteSurfaceShadowSegment";
        break;
      }
    }
    results.push_back(std::move(result));
  }
  return true;
}


bool BlenderSession::hybrid_native_paths(blender::Depsgraph &depsgraph,
                                         const vector<HybridCameraSample> &pixels,
                                         vector<HybridNativePathResult> &results,
                                         string &error,
                                         const int waiting_barrier,
                                         const int native_light_owner,
                                         const bool native_eevee_lighting,
                                         const vector<HybridRaycastProbe> *raycast_probes,
                                         const bool enable_source_coverage,
                                         const uint32_t source_resource_gap,
                                         const uint32_t shadow_policy_id,
                                         const uint32_t shadow_policy_version,
                                         const int native_world_owner,
                                         const int native_probe_diagnostic,
                                         const int native_forward_view)
{
  namespace hybrid = blender::render::hybrid;
  if (native_forward_view < 0 || native_forward_view > 1 ||
      (native_forward_view && (!native_eevee_lighting || !enable_source_coverage || raycast_probes))) {
    error = "InvalidNativeForwardViewDomainOrResources"; return false;
  }
  if (native_probe_diagnostic < 0 || native_probe_diagnostic > 3) {
    error = "InvalidNativeProbeDiagnostic"; return false;
  }
  if (native_probe_diagnostic && (native_world_owner != 2 || !native_eevee_lighting ||
      waiting_barrier || raycast_probes || (native_probe_diagnostic >= 2 && pixels.size() != 1))) {
    error = "ProbeDiagnosticRequiresActualWorldLightingAndOneFaultParent"; return false;
  }
  if (native_world_owner != 0 && native_world_owner != 2) {
    error = "InvalidNativeWorldOwner"; return false;
  }
  if (native_world_owner == 2 && (native_light_owner != 2 || raycast_probes || waiting_barrier)) {
    error = "NativeWorldOwnershipRequiresCanonicalCPUPathsAndContributionLedger"; return false;
  }
  const hybrid::ShadowPolicySelection selected_shadow_policy{
      hybrid::ShadowPolicy(shadow_policy_id), shadow_policy_version};
  if (shadow_policy_id > uint32_t(hybrid::ShadowPolicy::EnhancedRGB) ||
      !hybrid::shadow_policy_valid(selected_shadow_policy)) {
    error = "InvalidNativeShadowPolicyOrVersion"; return false;
  }
  if (waiting_barrier < 0 || waiting_barrier > 5) {
    error = "InvalidNativePathWaitingBarrier"; return false;
  }
  if (waiting_barrier >= 4 && (!native_eevee_lighting || native_light_owner != 2 ||
      selected_shadow_policy.id != hybrid::ShadowPolicy::SourceCompatible || !enable_source_coverage)) {
    error = "PrecommitBarrierRequiresNativeSourceCYShadowPages"; return false;
  }
  /* Explicit output-only diagnostic. Its completion must come from the real
   * RenderEngine break callback (UI Esc), not scheduler.cancel_generation alone.
   * Keep the existing barrier0..5 API and all ordinary calls unchanged. */
  const char *ui_signal_env = std::getenv("BLENDERPP_HYBRID_UI_CANCEL_PRECOMMIT_SIGNAL");
  const bool ui_cancel_requested = ui_signal_env && ui_signal_env[0];
  std::filesystem::path ui_signal;
  if (ui_cancel_requested) {
    if (blender::G.background || !blender::G.is_rendering || !b_engine.re) {
      error = "UICancelBarrierRequiresActualWindowedRenderJob"; return false;
    }
    if (waiting_barrier != 0 || pixels.size() != 1 || !native_eevee_lighting ||
        native_light_owner != 2 ||
        selected_shadow_policy.id != hybrid::ShadowPolicy::SourceCompatible ||
        !enable_source_coverage || raycast_probes) {
      error = "UICancelBarrierRequiresOneActualSourceCYPageParentNoSyntheticBarrier"; return false;
    }
    ui_signal = std::filesystem::u8path(ui_signal_env);
    if (!ui_signal.is_absolute() || !std::filesystem::is_directory(ui_signal.parent_path()) ||
        std::filesystem::exists(ui_signal) ||
        std::filesystem::exists(std::filesystem::path(ui_signal.string()+".tmp"))) {
      error = "UICancelBarrierRequiresFreshAbsoluteSignalFileInExistingDirectory"; return false;
    }
  }
  if (source_resource_gap != 0 && source_resource_gap != 65535) {
    error = "InvalidSourceResourceGap"; return false;
  }
  if (session || DEG_get_mode(&depsgraph) != blender::DAG_EVAL_RENDER ||
      !DEG_is_fully_evaluated(&depsgraph))
  { error = "Native hybrid paths require a fresh fully evaluated RENDER session"; return false; }
  if (raycast_probes && (raycast_probes->size() != pixels.size() || waiting_barrier != 0 ||
      native_eevee_lighting || native_light_owner != 0)) {
    error = "InvalidNativeRaycastProbeMode"; return false;
  }
  if (waiting_barrier == 3 && pixels.size() != 1) {
    error = "Waiting geometry barrier requires one controlled native path, not a transport depth limit"; return false;
  }
  const auto shared = hybrid::sync_depsgraph(&depsgraph);
  if (!shared.ok()) { error = "Common scene: " + shared.errors.front(); return false; }
  const bool source_map_needs_native_cycles_pages =
      selected_shadow_policy.id == hybrid::ShadowPolicy::SourceCompatible &&
      std::any_of(shared.runtime_primitives.begin(),shared.runtime_primitives.end(),
          [](const auto &p){return p.material->hybrid_backend==blender::MA_HYBRID_CYCLES;});
  auto *evaluated_scene = DEG_get_evaluated_scene(&depsgraph);
  auto scene_ptr = RNA_id_pointer_create(&evaluated_scene->id);
  auto cycles_ptr = RNA_pointer_get(&scene_ptr, "cycles");
  const uint64_t native_world_uid = evaluated_scene->world ?
      DEG_get_original(evaluated_scene->world)->id.session_uid : 0;
  if (evaluated_scene->world && native_world_owner != 2) {
    error = "NativeHybridWorldOwnershipUnavailable"; return false;
  }
  if (get_enum(cycles_ptr, "device") != 0) {
    error = "Native hybrid paths require explicit CPU; GPU fallback is forbidden"; return false;
  }
  reset_session(*b_data, depsgraph);
  if (session->params.device.type != DEVICE_CPU) { error = "CPU device required"; return false; }
  sync->hybrid_probe = true;
  if (raycast_probes) {
    for (const auto &probe : *raycast_probes) {
      if (!probe.test_omit_attribute_sync.empty()) {
        sync->hybrid_probe_omit_attributes.push_back(probe.test_omit_attribute_sync);
      }
    }
  }
  sync->sync_data(*b_render, depsgraph, nullptr, nullptr, nullptr, width, height,
                  &python_thread_state, session->params.denoise_device);
  sync->sync_camera(*b_render, width, height, "");
  /* The ordinary PathTrace work setup sets this separately from Blender's
   * full camera resolution. A fresh manual native integrator must also do it,
   * or Camera keeps its 1024x512 defaults and traces the wrong raster pixel. */
  scene->camera->set_screen_size(width, height);
  /* Ordinary Session::update_scene configures the sample-dependent blue-noise
   * sequence before device update. Manual native paths must do the same, not
   * silently use Integrator's default zero samples or a different RNG table. */
  scene->integrator->set_aa_samples(session->params.samples);
  scene->integrator->set_use_sample_subset(session->params.use_sample_subset);
  scene->integrator->set_sample_subset_offset(session->params.sample_subset_offset);
  scene->integrator->set_sample_subset_length(session->params.sample_subset_length);
  for (const auto &[shader, binding] : sync->hybrid_materials) {
    const bool used = std::any_of(shared.snapshot.materials.begin(), shared.snapshot.materials.end(),
        [&](const auto &m) { return m.id == binding.material_id; });
    if (used && !binding.error.empty()) { error = binding.error; return false; }
  }
  builtin_images_load();
  { const thread_scoped_lock lock(scene->mutex); scene->update(session->progress); }
  if (scene->need_motion() == Scene::MOTION_BLUR || scene->has_volume()) {
    error = "Native hybrid path common motion/media services not yet connected"; return false;
  }
  if (session->progress.get_cancel() || session->device->have_error()) {
    error = session->progress.get_error() ? session->progress.get_error_message() :
                                          "Native scene update cancelled or failed"; return false;
  }
  const auto objects = sync->hybrid_object_bindings();
  const auto native_lights = sync->hybrid_light_bindings();
  map<int, BlenderSync::HybridMaterialBinding> materials;
  for (const auto &[shader, binding] : sync->hybrid_materials) { materials[int(shader->id)] = binding; }
  Device *device = session->device.get();
  auto *globals = device->acquire_cpu_kernel_thread_globals();
  SCOPED_DEFER(device->release_cpu_kernel_thread_globals());
  if (globals->empty()) { error = "Missing CPU globals"; return false; }
  const auto &kg = globals->front();
  if (kg.data.integrator.num_lights > 0 && native_light_owner != blender::MA_HYBRID_CYCLES) {
    error = "NativeHybridLightOwnershipAndShadowServiceUnavailable"; return false;
  }
  if (kg.data.integrator.has_shadow_catcher || kg.data.integrator.use_surface_guiding ||
      kg.data.integrator.use_volume_guiding)
  { error = "Native hybrid shadow catcher/guiding services not yet connected"; return false; }
  const int camera_width = int(kg.data.cam.width), camera_height = int(kg.data.cam.height);
  const auto &film = kg.data.film;
  if (film.pass_stride <= 0 || film.pass_combined == PASS_UNUSED || camera_width <= 0 ||
      camera_height <= 0 || size_t(camera_width) * camera_height > SIZE_MAX / film.pass_stride)
  { error = "Invalid native camera/Film layout"; return false; }
  const CPUKernels &kernels = Device::get_cpu_kernels();
  std::unique_ptr<blender::eevee::HybridQueryContext> gpu_context;
  if (!raycast_probes) {
    gpu_context = std::make_unique<blender::eevee::HybridQueryContext>(&depsgraph, ui_cancel_requested);
    if (!gpu_context->ready()) { error = "MissingOrNestedEeveeQueryContext"; return false; }
  }
  hybrid::ReferenceScheduler scheduler(4096);
  uint64_t generation = scheduler.begin_generation(shared.snapshot.epoch, shared.snapshot.time);
  uint64_t event_id = 0;
  const auto map_native_hit = [&](const HybridSurfaceOutput &surface, uint64_t material_id,
                                  HybridNativePathEvent &event, hybrid::Hit &hit) -> string {
    /* Exact device-object + global-primitive -> full instance key mapping.
     * A fresh native path is not re-intersected with a fabricated ray kind. */
    const auto ob = std::find_if(objects.begin(), objects.end(), [&](const auto &v) {
      return v.object_index == surface.intersection.object;
    });
    if (ob == objects.end() || !(surface.intersection.type & PRIMITIVE_TRIANGLE) ||
        surface.intersection.prim < int(ob->prim_offset) ||
        size_t(surface.intersection.prim) >= ob->prim_offset + ob->num_triangles)
    { return "NativePathGeometryMappingUnavailable"; }
    const auto instance = std::find_if(shared.instances.begin(), shared.instances.end(), [&](const auto &v) {
      return v.object_uid == ob->object_uid && v.parent_uid == ob->parent_uid &&
           v.is_instance == ob->is_instance &&
           std::equal(v.persistent_id.begin(), v.persistent_id.end(), std::begin(ob->persistent_id));
    });
    if (instance == shared.instances.end()) { return "NativePathInstanceMismatch"; }
    event.instance_id = instance->id; event.primitive_id = surface.intersection.prim - ob->prim_offset;
    const auto triangle = std::find_if(shared.snapshot.triangles.begin(), shared.snapshot.triangles.end(), [&](const auto &v) {
      return v.instance_id == event.instance_id && v.primitive_id == event.primitive_id;
    });
    if (triangle == shared.snapshot.triangles.end() ||
        shared.snapshot.materials[triangle->material_index].id != material_id)
    { return "NativePathPrimitiveMismatch"; }
    hit.status = hybrid::Status::Ready; hit.query_id = ++event_id;
    hit.epoch = shared.snapshot.epoch; hit.time = shared.snapshot.time;
    hit.instance_id = event.instance_id; hit.primitive_id = event.primitive_id;
    hit.material_index = triangle->material_index; hit.distance = surface.intersection.t;
    hit.barycentrics = {1.0 - surface.intersection.u - surface.intersection.v,
                 surface.intersection.u, surface.intersection.v};
    double position_error = 0;
    for (int j = 0; j < 3; j++) {
      for (int v = 0; v < 3; v++) { hit.position[j] += triangle->vertices[v][j] * hit.barycentrics[v]; }
      position_error = std::max(position_error, std::abs(hit.position[j] - surface.position[j]));
    }
    if (position_error > 1e-5 * std::max(1.0, double(surface.intersection.t)))
    { return "NativeFinalSurfaceMismatch"; }
    const auto edge = [&](int v) {
      return make_float3(triangle->vertices[v][0] - triangle->vertices[0][0],
                   triangle->vertices[v][1] - triangle->vertices[0][1],
                   triangle->vertices[v][2] - triangle->vertices[0][2]);
    };
    const float3 normal = normalize(cross(edge(1), edge(2)));
    hit.geometric_normal = {normal.x, normal.y, normal.z};
    /* Once correspondence is verified, expose the actual native ShaderData P.
     * Reconstructed barycentric coordinates can differ by an ULP and would
     * silently disable the original Raycast's exact-position self exclusion. */
    hit.position = {surface.position.x, surface.position.y, surface.position.z};
    return "";
  };
  const auto make_node_service = [&](const Ray &caller_ray, const HybridSurfaceOutput &caller_surface,
                                     const hybrid::Hit &caller_hit, const uint64_t node_generation) {
    blender::eevee::HybridNodeQueryService service;
    service.epoch = shared.snapshot.epoch; service.time = shared.snapshot.time;
    service.generation = node_generation;
    service.evaluate = [&,caller_ray,caller_surface,caller_hit,node_generation](
        const blender::eevee::HybridNodeQueryRequest &request) {
      blender::eevee::HybridNodeQueryResponse answer;
      answer.epoch = request.epoch; answer.time = request.time;
      answer.generation = request.generation; answer.query_id = request.query_id;
      answer.caller_instance = request.caller_instance; answer.caller_primitive = request.caller_primitive;
      answer.caller_material = request.caller_material; answer.item = request.item; answer.record = request.record;
      const uint64_t caller_material = shared.snapshot.materials[caller_hit.material_index].id;
      if (request.epoch != shared.snapshot.epoch || request.time != shared.snapshot.time ||
          request.generation != node_generation || request.query_id != caller_hit.query_id ||
          request.caller_instance != caller_hit.instance_id || request.caller_primitive != caller_hit.primitive_id ||
          request.caller_material != caller_material || request.record.identity.w != 1 ||
          request.record.identity.x != uint(request.item.operation) || request.item.dynamic_attribute_name) {
        answer.status = "NativeNodeQueryInputIdentityMismatch"; return answer;
      }
      if (session->progress.get_cancel()) { answer.status = "NativeNodeQueryCancelled"; return answer; }
      HybridRaycastInput input;
      input.caller_ray = caller_ray; input.caller_intersection = caller_surface.intersection;
      input.expected_caller_shader = caller_surface.shader;
      input.position = make_float3(request.record.origin.x,request.record.origin.y,request.record.origin.z);
      input.direction = make_float3(request.record.direction.x,request.record.direction.y,request.record.direction.z);
      input.distance = request.record.origin.w;
      if (request.record.direction.w != 0.0f && request.record.direction.w != 1.0f) {
        answer.status = "NativeNodeQueryInvalidLocalFlag"; return answer;
      }
      input.only_local = request.record.direction.w == 1.0f;
      HybridRaycastAttributeInput attr;
      HybridRaycastAttributeOutput value;
      if (request.item.operation == blender::GPUHybridRaycastOperation::Attribute) {
        attr.id = scene->shader_manager->get_attribute_id(ustring(request.item.attribute_name));
        attr.output_type = request.item.native_output_type;
        input.attributes = &attr; input.attribute_count = 1;
      }
      HybridRaycastOutput output;
      kernels.hybrid_raycast(&kg,&input,&output,input.attribute_count ? &value : nullptr);
      const auto finite_vector = [](const float3 &v) {
        return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
      };
      if (output.status != HybridRaycastStatus::Hit && output.status != HybridRaycastStatus::Miss) {
        answer.status = "NativeNodeQueryOriginalRaycastFailed"; return answer;
      }
      if (!std::isfinite(output.hit_distance) || !finite_vector(output.hit_position) ||
          !finite_vector(output.hit_normal) || (input.attribute_count && !finite_vector(value.value))) {
        answer.status = "NativeNodeQueryNonFiniteOriginalResponse"; return answer;
      }
      if (output.status == HybridRaycastStatus::Hit) {
        const auto target = materials.find(output.hit.shader);
        if (target == materials.end()) { answer.status = "NativeNodeQueryTargetMaterialUnbound"; return answer; }
        HybridNativePathEvent target_event; hybrid::Hit target_hit;
        const string mapping_error = map_native_hit(output.hit,target->second.material_id,target_event,target_hit);
        if (!mapping_error.empty()) { answer.status = mapping_error; return answer; }
        answer.target_instance = target_event.instance_id; answer.target_primitive = target_event.primitive_id;
        answer.target_material = target->second.material_id; answer.target_backend = target->second.backend;
        if (input.attribute_count && !value.found) {
          const auto tri = std::find_if(shared.snapshot.triangles.begin(),shared.snapshot.triangles.end(),[&](const auto &t) {
            return t.instance_id == target_event.instance_id && t.primitive_id == target_event.primitive_id;
          });
          const auto &runtime = shared.runtime_primitives[size_t(tri-shared.snapshot.triangles.begin())];
          if (runtime.mesh->attributes().contains(request.item.attribute_name)) {
            answer.status = "NativeNodeQueryExistingAttributeNotSynchronized: " + request.item.attribute_name;
            return answer;
          }
        }
      }
      answer.record.result = blender::float4(output.status == HybridRaycastStatus::Hit ? 1.0f : 0.0f,
          output.self_hit ? 1.0f : 0.0f,output.hit_distance,1.0f);
      answer.record.hit_position = blender::float4(output.hit_position.x,output.hit_position.y,output.hit_position.z,0);
      answer.record.hit_normal = blender::float4(output.hit_normal.x,output.hit_normal.y,output.hit_normal.z,0);
      if (input.attribute_count) {
        answer.record.attribute_value = blender::float4(value.value.x,value.value.y,value.value.z,value.found ? 1.0f : 0.0f);
      }
      answer.status = "CompleteOriginalNativeNodeQuery"; return answer;
    };
    return service;
  };
  for (const auto &pixel : pixels) {
    if (pixel.x < 0 || pixel.x >= camera_width || pixel.y < 0 || pixel.y >= camera_height || pixel.sample < 0)
    { error = "Requested native camera pixel/sample out of bounds"; return false; }
    vector<float> buffer(size_t(camera_width) * camera_height * film.pass_stride, 0);
    IntegratorStateCPU state = {};
    struct ShadowHistory {
      vector<Intersection> processed;
      RaySelfPrimitives self = {};
      uint64_t light_sample_id = 0;
      bool active = false;
    };
    ShadowHistory histories[2];
    KernelWorkTile tile = {};
    tile.x = pixel.x; tile.y = pixel.y; tile.w = tile.h = tile.num_samples = 1;
    tile.start_sample = pixel.sample; tile.sample_offset = pixel.sample; tile.stride = camera_width;
    HybridNativePathResult result;
    result.pixel = pixel; result.epoch = shared.snapshot.epoch; result.time = shared.snapshot.time;
    result.contribution_tracking = native_world_owner == 2;
    result.contribution_world_uid = native_world_uid;
    const size_t contribution_offset = (size_t(pixel.x)+size_t(pixel.y)*camera_width)*film.pass_stride+film.pass_combined;
    const auto raw_combined = [&]() {
      return std::array<float,4>{buffer[contribution_offset],buffer[contribution_offset+1],
          buffer[contribution_offset+2],buffer[contribution_offset+3]};
    };
    const auto observe_film = [&](const std::array<float,4> &before,
        hybrid::FilmEstimator estimator, int kernel, const IntegratorStateCPU &old,
        int shadow_selector=-1, uint64_t material_id=0) {
      if (!result.contribution_tracking) { return; }
      hybrid::FilmContribution row;
      row.operation=result.contributions.records().size()+1;
      row.epoch=shared.snapshot.epoch; row.generation=generation;
      row.path_id=results.size()+1; row.sample=pixel.sample;
      row.material_id=material_id;
      row.world_uid=estimator==hybrid::FilmEstimator::NativeBackground ? native_world_uid : 0;
      row.backend=estimator==hybrid::FilmEstimator::EeveeShadedResponse ? 1 : 2;
      row.estimator=estimator; row.native_kernel=kernel; row.shadow_state=shadow_selector;
      row.frame_time=shared.snapshot.time; row.ray_time=old.ray.time;
      row.mis_pdf=old.path.mis_ray_pdf;
      row.bounce=old.path.bounce; row.transparent_bounce=old.path.transparent_bounce;
      row.rng_pixel=old.path.rng_pixel; row.rng_dimension=old.path.rng_offset; row.flags=old.path.flag;
      if (shadow_selector>=0) {
        const auto &shadow=shadow_selector==0 ? old.shadow : old.ao;
        row.ray_time=shadow.shadow_ray.time; row.bounce=shadow.shadow_path.bounce;
        row.transparent_bounce=shadow.shadow_path.transparent_bounce;
        row.rng_pixel=shadow.shadow_path.rng_pixel; row.rng_dimension=shadow.shadow_path.rng_offset;
        row.flags=shadow.shadow_path.flag;
        row.native_light_object=shadow.shadow_ray.self_light_object;
        row.native_light_primitive=shadow.shadow_ray.self_light_prim;
      }
      row.before=before; row.after=raw_combined();
      if (!result.contributions.append(row)) {
        throw std::runtime_error("NativeFilmContributionOwnershipOrWriteChainMismatch");
      }
    };
    if (!kernels.integrator_init_from_camera(&kg, &state, &tile, buffer.data()))
    { result.status = "NativeCameraDidNotInitialize"; results.push_back(result); continue; }
    if (state.path.queued_kernel && state.path.sample != uint(pixel.sample)) {
      error = "NativeCameraSampleIdentityMismatch"; return false;
    }
    for (;;) {
      if (session->progress.get_cancel()) { error = "Native hybrid paths cancelled"; return false; }
      HybridPathOutput step;
      IntegratorStateCPU before_step;
      std::memcpy(&before_step, &state, sizeof(state));
      const auto before_film_step = raw_combined();
      kernels.hybrid_path_step(&kg, &state, buffer.data(), SHADER_NONE, &step);
      if (result.contribution_tracking && step.status!=HybridPathStatus::SurfaceReady &&
          step.status!=HybridPathStatus::ShadowIntersectReady && step.status!=HybridPathStatus::ShadowSurfaceReady) {
        const auto role=step.queued_kernel==DEVICE_KERNEL_INTEGRATOR_SHADE_BACKGROUND ? hybrid::FilmEstimator::NativeBackground :
            step.queued_kernel==DEVICE_KERNEL_INTEGRATOR_SHADE_LIGHT_FORWARD ? hybrid::FilmEstimator::NativeForwardLight :
            step.queued_kernel==DEVICE_KERNEL_INTEGRATOR_SHADE_LIGHT_NEE ? hybrid::FilmEstimator::NativeNextEventLight :
            hybrid::FilmEstimator::NativeIntersection;
        observe_film(before_film_step,role,step.queued_kernel,before_step,step.shadow_state);
      }
      if (step.status == HybridPathStatus::Complete) { result.status = "CompleteNativePath"; break; }
      if (step.status == HybridPathStatus::Advanced) {
        /* CPU cache miss re-entry requires an image-load service. Do not spin
         * forever or turn it into an opaque/black successful sample. */
        if (std::memcmp(&before_step, &state, sizeof(state)) == 0) {
          result.status = "NativePathCacheMissOrNoProgress"; break;
        }
        continue;
      }
      if (step.status == HybridPathStatus::ShadowIntersectReady ||
          step.status == HybridPathStatus::ShadowSurfaceReady)
      {
        if (native_light_owner != blender::MA_HYBRID_CYCLES) {
          result.status = "NativeHybridLightOwnershipAndShadowServiceUnavailable"; break;
        }
        const int selector = step.shadow_state;
        if (selector < 0 || selector > 1) { result.status = "InvalidNativeShadowSelector"; break; }
        IntegratorShadowStateCPU *shadow = selector == 0 ? &state.shadow : &state.ao;
        auto &history = histories[selector];
        if (step.status == HybridPathStatus::ShadowIntersectReady) {
          if (!history.active) {
            history.active = true; history.processed.clear(); history.self = step.ray.self;
            history.light_sample_id = ++event_id;
          }
          const HybridShadowTraversal traversal{history.processed.data(),
              uint(history.processed.size()), history.self};
          kernels.hybrid_shadow_intersect(&kg, shadow, &traversal);
          if (!shadow->shadow_path.queued_kernel) { history.active = false; }
          continue;
        }
        const uint record_capacity = 32;
        const int recorded = std::min(int(shadow->shadow_path.packed_num_hits), int(record_capacity));
        bool failed = false;
        for (int index = 0; index < recorded && shadow->shadow_path.queued_kernel; index++) {
          HybridShadowInput gate{index, SHADER_NONE};
          HybridShadowOutput current;
          kernels.hybrid_shadow_surface(&kg, shadow, &gate, &current);
          const auto &surface = current.surface;
          if (surface.status != HybridSurfaceStatus::Hit) {
            result.status = "NativeShadowHitReadFailed"; failed = true; break;
          }
          const auto found = materials.find(surface.shader);
          if (found == materials.end()) { result.status = "NativeShadowMaterialUnbound"; failed = true; break; }
          const auto &material = found->second;
          if (!material.error.empty()) { result.status = material.error; failed = true; break; }
          HybridNativePathEvent event;
          event.shadow_policy_id=shadow_policy_id;event.shadow_policy_version=shadow_policy_version;
          event.shadow_event = true; event.shadow_state = selector; event.shadow_hit = index;
          event.shadow_owner=uint32_t(hybrid::ShadowContributionOwner::NativeCyclesShadowPath);
          event.light_sample_id = history.light_sample_id;
          event.light_object = history.self.light_object; event.light_primitive = history.self.light_prim;
          event.backend = material.backend; event.shader = surface.shader; event.material_id = material.material_id;
          event.queued_kernel = step.queued_kernel;
          event.bounce = shadow->shadow_path.bounce; event.transparent_bounce = shadow->shadow_path.transparent_bounce;
          event.glossy_bounce = shadow->shadow_path.glossy_bounce; event.transmission_bounce = shadow->shadow_path.transmission_bounce;
          event.rng_pixel = shadow->shadow_path.rng_pixel; event.rng_offset = shadow->shadow_path.rng_offset;
          event.time = current.ray.time; event.dP = current.ray.dP; event.dD = current.ray.dD;
          event.position = surface.position; event.direction = current.ray.D;
          event.throughput = float3(shadow->shadow_path.throughput);
          hybrid::Hit hit;
          const string mapping_error = map_native_hit(surface, material.material_id, event, hit);
          if (!mapping_error.empty()) { result.status = mapping_error; failed = true; break; }
          if (material.backend == blender::MA_HYBRID_CYCLES) {
            gate.authorized_shader = surface.shader;
            kernels.hybrid_shadow_surface(&kg, shadow, &gate, &current);
            if (current.surface.status != HybridSurfaceStatus::Evaluated) {
              result.status = "NativeCyclesShadowShaderFailed"; failed = true; break;
            }
            event.transmittance = current.surface.transmittance;
            event.status = "ExecutedNativeCyclesShadowShader";
          }
          else if (material.backend == blender::MA_HYBRID_EEVEE) {
            hybrid::RayQuery ray{hit.epoch, hit.time, hybrid::RayKind::Shadow, hybrid::Backend::Cycles,
                {current.ray.P.x, current.ray.P.y, current.ray.P.z},
                {current.ray.D.x, current.ray.D.y, current.ray.D.z}, current.ray.tmin,
                std::min(double(current.ray.tmax), double(FLT_MAX)), hit.query_id};
            hybrid::PathContinuation continuation;
            continuation.path_id = results.size() + 1; continuation.light_sample_id = history.light_sample_id;
            continuation.receiver_id = uint64_t(history.self.object) + 1;
            continuation.throughput = {event.throughput.x, event.throughput.y, event.throughput.z};
            continuation.rng_seed = shadow->shadow_path.rng_pixel;
            continuation.sample = shadow->shadow_path.sample; continuation.rng_dimension = shadow->shadow_path.rng_offset;
            continuation.path_flags = shadow->shadow_path.flag; continuation.light_group = shadow->shadow_path.lightgroup;
            continuation.shutter_sample = current.ray.time;
            continuation.bounces = {shadow->shadow_path.bounce, shadow->shadow_path.transparent_bounce,
                shadow->shadow_path.diffuse_bounce, shadow->shadow_path.glossy_bounce,
                shadow->shadow_path.transmission_bounce, 0};
            continuation.node_path = hybrid_node_path_context(PATH_RAY_VISIBILITY_SHADOW, PATH_RAY_FLAG_NONE,
                continuation.bounces, shadow->shadow_path.portal_bounce);
            IntegratorStateCPU suspended; std::memcpy(&suspended, &state, sizeof(state));
            const vector<float> before_gpu_film = buffer;
            blender::eevee::HybridSurfaceQuery shadow_query{ray,hit,int(shadow->shadow_path.bounce)};
            shadow_query.shadow_policy=selected_shadow_policy;
            auto shadow_node_service=make_node_service(current.ray,current.surface,hit,generation);
            shadow_query.node_query_service=&shadow_node_service;
            const auto evaluated = blender::eevee::hybrid_surface_query_scheduled(shared,
                shadow_query, scheduler, generation, continuation);
            event.native_state_untouched = std::memcmp(&suspended, &state, sizeof(state)) == 0 && buffer == before_gpu_film;
            if (!event.native_state_untouched || evaluated.status != "EvaluatedEeveeGPU") {
              result.status = event.native_state_untouched ? evaluated.status : "NativeShadowMutatedWhileWaiting";
              event.status = result.status; result.events.push_back(event); failed = true; break;
            }
            event.transmittance = make_float3(evaluated.transmittance.x, evaluated.transmittance.y, evaluated.transmittance.z);
            if (!material.transparent_shadow) { event.transmittance = zero_float3(); }
            event.status = "EeveeGPUShadowResponseToNativeLightSample";
          }
          else { result.status = "UnassignedShadowBackend"; failed = true; break; }
          const HybridShadowResponse response{index, surface.shader, event.transmittance};
          event.resumed_once = kernels.hybrid_shadow_commit(&kg, shadow, &response);
          if (!event.resumed_once) { result.status = "NativeShadowCommitFailed"; failed = true; }
          result.events.push_back(event);
          history.processed.push_back(surface.intersection);
          if (failed) { break; }
        }
        if (failed) { break; }
        const auto before_shadow_film=raw_combined();
        IntegratorStateCPU before_shadow_finish;
        std::memcpy(&before_shadow_finish,&state,sizeof(state));
        kernels.hybrid_shadow_finish(&kg, shadow, buffer.data(), record_capacity);
        observe_film(before_shadow_film,hybrid::FilmEstimator::NativeShadowFinish,
            DEVICE_KERNEL_INTEGRATOR_SHADE_SHADOW,before_shadow_finish,selector);
        if (!shadow->shadow_path.queued_kernel) { history.active = false; }
        continue;
      }
      if (step.status != HybridPathStatus::SurfaceReady) {
        result.status = step.status == HybridPathStatus::UnsupportedShadow ?
                            "NativeHybridShadowServiceUnavailable" : "NativeHybridKernelUnavailable"; break;
      }
      const auto &surface = step.surface;
      const auto found = materials.find(surface.shader);
      if (found == materials.end()) { result.status = "NativeMaterialUnbound"; break; }
      const auto &material = found->second;
      HybridNativePathEvent event;
      event.shadow_policy_id=shadow_policy_id;event.shadow_policy_version=shadow_policy_version;
      event.backend = material.backend; event.shader = surface.shader;
      event.material_id = material.material_id; event.queued_kernel = step.queued_kernel;
      event.bounce = state.path.bounce; event.transparent_bounce = state.path.transparent_bounce;
      event.glossy_bounce = state.path.glossy_bounce; event.transmission_bounce = state.path.transmission_bounce;
      event.rng_pixel = state.path.rng_pixel; event.rng_offset = state.path.rng_offset;
      event.mis_pdf = state.path.mis_ray_pdf; event.min_pdf = state.path.min_ray_pdf;
      event.time = step.ray.time; event.dP = step.ray.dP; event.dD = step.ray.dD;
      event.position = surface.position; event.direction = step.ray.D;
      event.throughput = float3(state.path.throughput);
      hybrid::Hit hit;
      const string mapping_error = map_native_hit(surface, material.material_id, event, hit);
      if (!mapping_error.empty()) { result.status = mapping_error; break; }
      if (raycast_probes && uint32_t(state.path.bounce) >= (*raycast_probes)[results.size()].min_bounce) {
        const auto &probe = (*raycast_probes)[results.size()];
        HybridRaycastInput input;
        input.caller_ray = step.ray; input.caller_intersection = surface.intersection;
        input.expected_caller_shader = surface.shader;
        input.position = probe.use_caller_position ? surface.position : probe.position;
        input.direction = probe.direction; input.distance = probe.distance;
        input.only_local = probe.only_local; input.bump_filter_width = probe.bump_filter_width;
        vector<HybridRaycastAttributeInput> attributes;
        for (const auto &attr : probe.attributes) {
          attributes.push_back({scene->shader_manager->get_attribute_id(ustring(attr.name)), attr.output_type});
          result.raycast.attribute_names.push_back(attr.name);
        }
        input.attributes = attributes.data(); input.attribute_count = uint(attributes.size());
        result.raycast.attributes.resize(attributes.size());
        IntegratorStateCPU suspended; std::memcpy(&suspended, &state, sizeof(state));
        const vector<float> before_film = buffer;
        kernels.hybrid_raycast(&kg, &input, &result.raycast.native, result.raycast.attributes.data());
        event.native_state_untouched = std::memcmp(&suspended, &state, sizeof(state)) == 0 && buffer == before_film;
        event.status = "ExecutedOriginalCyclesRaycastNodeServiceNotEveeGraph";
        result.raycast_probe = true;
        const auto status = result.raycast.native.status;
        const auto finite_vector = [](const float3 &value) {
          return std::isfinite(value.x) && std::isfinite(value.y) && std::isfinite(value.z);
        };
        if (status == HybridRaycastStatus::Hit &&
            (!std::isfinite(result.raycast.native.hit_distance) ||
             !finite_vector(result.raycast.native.hit_position) ||
             !finite_vector(result.raycast.native.hit_normal))) {
          error = "NativeRaycastNonFiniteGeometryResponse"; return false;
        }
        for (size_t attribute = 0; attribute < result.raycast.attributes.size(); attribute++) {
          if (!finite_vector(result.raycast.attributes[attribute].value)) {
            error = "NativeRaycastNonFiniteAttribute: " + probe.attributes[attribute].name;
            return false;
          }
        }
        if (status == HybridRaycastStatus::Hit) {
          HybridNativePathEvent target_event;
          const auto target_material = materials.find(result.raycast.native.hit.shader);
          if (target_material == materials.end()) { result.status = "NativeRaycastTargetMaterialUnbound"; break; }
          target_event.material_id = target_material->second.material_id;
          target_event.backend = target_material->second.backend;
          hybrid::Hit target_hit;
          const string target_error = map_native_hit(result.raycast.native.hit, target_material->second.material_id, target_event, target_hit);
          if (!target_error.empty()) { result.status = target_error; break; }
          result.raycast.instance_id = target_event.instance_id; result.raycast.primitive_id = target_event.primitive_id;
          result.raycast.material_id = target_event.material_id; result.raycast.backend = target_material->second.backend;
          const auto target_tri = std::find_if(shared.snapshot.triangles.begin(), shared.snapshot.triangles.end(), [&](const auto &v) {
            return v.instance_id == target_event.instance_id && v.primitive_id == target_event.primitive_id;
          });
          const auto &runtime = shared.runtime_primitives[size_t(target_tri - shared.snapshot.triangles.begin())];
          for (size_t a = 0; a < attributes.size(); a++) {
            if (runtime.mesh->attributes().contains(probe.attributes[a].name) && !result.raycast.attributes[a].found) {
              result.status = "NativeRaycastExistingAttributeNotSynchronized: " + probe.attributes[a].name;
              result.raycast.status = result.status; result.events.push_back(event); break;
            }
          }
          if (!result.status.empty()) { break; }
          result.raycast.status = "HitOriginalCyclesRaycast";
        }
        else if (status == HybridRaycastStatus::Miss) { result.raycast.status = "MissOriginalCyclesRaycast"; }
        else if (status == HybridRaycastStatus::CallerMismatch) { result.raycast.status = "NativeRaycastCallerMismatch"; }
        else if (status == HybridRaycastStatus::UnsupportedKernel) { result.raycast.status = "NativeRaycastKernelUnsupported"; }
        else { result.raycast.status = "InvalidNativeRaycastInput"; }
        result.events.push_back(event);
        result.status = (status == HybridRaycastStatus::Hit || status == HybridRaycastStatus::Miss) && event.native_state_untouched ?
            "CompleteNativeRaycastNodeProbeNotEveeGraphOrFilm" : result.raycast.status;
        break;
      }
      if (material.backend == blender::MA_HYBRID_CYCLES) {
        const auto before_surface_film=raw_combined();
        IntegratorStateCPU before_surface;
        std::memcpy(&before_surface,&state,sizeof(state));
        kernels.hybrid_path_step(&kg, &state, buffer.data(), surface.shader, &step);
        observe_film(before_surface_film,hybrid::FilmEstimator::NativeSurface,
            event.queued_kernel,before_surface,-1,material.material_id);
        event.status = step.status == HybridPathStatus::Advanced ? "ExecutedNativeCyclesSurface" : "NativeCyclesDispatchFailed";
        result.events.push_back(event);
        if (step.status != HybridPathStatus::Advanced) { result.status = event.status; break; }
        continue;
      }
      if (material.backend != blender::MA_HYBRID_EEVEE) { result.status = "UnassignedBackend"; break; }
      hybrid::RayKind kind = hybrid::RayKind::Camera;
      if (state.path.visibility & PATH_RAY_VISIBILITY_TRANSMIT) { kind = hybrid::RayKind::Transmission; }
      else if (state.path.visibility & PATH_RAY_VISIBILITY_GLOSSY) { kind = hybrid::RayKind::Glossy; }
      else if (state.path.visibility & PATH_RAY_VISIBILITY_DIFFUSE) { kind = hybrid::RayKind::Diffuse; }
      hybrid::RayQuery ray{hit.epoch, hit.time, kind, hybrid::Backend::Cycles,
          {step.ray.P.x, step.ray.P.y, step.ray.P.z}, {step.ray.D.x, step.ray.D.y, step.ray.D.z},
          step.ray.tmin, std::min(double(step.ray.tmax), double(FLT_MAX)), hit.query_id};
      hybrid::PathContinuation path;
      path.path_id = results.size() + 1; path.throughput = {event.throughput.x, event.throughput.y, event.throughput.z};
      path.mis_pdf = state.path.mis_ray_pdf; path.min_ray_pdf = state.path.min_ray_pdf;
      path.rng_seed = state.path.rng_pixel; path.rng_dimension = state.path.rng_offset; path.sample = state.path.sample;
      path.bounces = {state.path.bounce, state.path.transparent_bounce, state.path.diffuse_bounce,
                     state.path.glossy_bounce, state.path.transmission_bounce, state.path.volume_bounce};
      path.path_flags = state.path.flag;
      path.node_path = hybrid_node_path_context(state.path.visibility, state.path.flag,
                                               path.bounces, state.path.portal_bounce);
      const hybrid::Capability cap{hybrid::Backend::Eevee, kind, hybrid::Domain::ShadedRadiance};
      const auto request = hybrid::request_evaluation(shared.snapshot, ray, hit, cap.domain, {&cap, 1}, selected_shadow_policy);
      const hybrid::SuspendedTask saved{request, path};
      const auto receipt = scheduler.submit_batch(generation, {&saved, 1});
      if (receipt.status != hybrid::BatchStatus::Accepted) { result.status = "NativePathBatchRejected"; break; }
      IntegratorStateCPU suspended;
      std::memcpy(&suspended, &state, sizeof(state));
      const vector<float> suspended_film = buffer;
      hybrid::TaskToken token;
      blender::eevee::HybridSurfaceResponse response;
      scheduler.dispatch_batch(receipt.batch, [&](const hybrid::DispatchTask &task) {
        token = task.token;
        const auto states = scheduler.poll_results(receipt.batch);
        if (states.size() != 1 || states[0] != hybrid::TaskState::WaitingAdapter) {
          scheduler.complete({token, request, false, {}, 0, "NotWaitingEevee"}); return;
        }
        /* Deterministic real-path waiting barrier: invalidate BEFORE actual GPU
         * completion, then let the old GPU response arrive. It cannot write Film. */
        if (waiting_barrier == 1) { scheduler.cancel_generation(generation); }
        if (waiting_barrier == 2) {
          /* Use an actual full common-scene synchronization/epoch, not an
           * invented increment. The evaluated graph is unchanged in this
           * barrier fixture; geometry-change waiting tests remain required. */
          const auto next_scene = hybrid::sync_depsgraph(&depsgraph);
          if (!next_scene.ok()) {
            scheduler.complete({token, request, false, {}, 0, "WaitingSceneResyncFailed"}); return;
          }
          event.invalidated_by_epoch = next_scene.snapshot.epoch;
          generation = scheduler.begin_generation(next_scene.snapshot.epoch, next_scene.snapshot.time);
        }
        bool source_cycles_pages_ready = false;
        blender::eevee::HybridJointShadowService shadow_service;
        shadow_service.epoch = shared.snapshot.epoch; shadow_service.time = shared.snapshot.time;
        shadow_service.generation = token.generation; shadow_service.path = path;
        shadow_service.shadow_policy = selected_shadow_policy;
        shadow_service.evaluate = [&](const blender::eevee::HybridJointShadowRequest &interval) {
          blender::eevee::HybridJointShadowResponse answer;
          answer.shadow_policy = interval.shadow_policy;
          answer.shadow_owner = hybrid::shadow_policy_sample_owner(interval.shadow_policy);
          if (interval.shadow_policy != selected_shadow_policy || !hybrid::shadow_policy_valid(interval.shadow_policy)) {
            answer.status="JointShadowPolicyInputMismatch";return answer;
          }
          answer.epoch = interval.epoch; answer.time = interval.time; answer.generation = interval.generation;
          answer.query_id = interval.query_id; answer.light_sample_id = interval.light_sample_id;
          answer.source_id = interval.native_light.source.id; answer.receiver_id = interval.receiver_id;
          if (interval.epoch != shared.snapshot.epoch || interval.time != shared.snapshot.time ||
              interval.generation != token.generation || interval.path != path) {
            answer.status = "JointShadowInputIdentityMismatch"; return answer;
          }
          const auto &source = interval.native_light.source;
          int native_source_object = OBJECT_NONE;
          if (source.kind != blender::eevee::HybridLightSourceKind::Object) {
            if (source.world_uid == 0 && interval.native_ray.parameters.y == 0.0f) {
              answer.visibility = interval.shadow_policy.id == hybrid::ShadowPolicy::SourceCompatible ?
                  blender::float3(interval.native_ray.evaluation.x ? 0.0f : 1.0f) : blender::float3(1);
              answer.status = hybrid::shadow_policy_sample_status(interval.shadow_policy); return answer;
            }
            const bool world_kind = source.kind == blender::eevee::HybridLightSourceKind::WorldCombined ||
                source.kind == blender::eevee::HybridLightSourceKind::WorldDiffuse ||
                source.kind == blender::eevee::HybridLightSourceKind::WorldGlossy;
            const auto &data=interval.native_light.native_data;
            if (native_world_owner!=2 || !native_world_uid || source.world_uid!=native_world_uid || !world_kind ||
                data.light_set_membership != blender::uint2(UINT32_MAX) ||
                data.shadow_set_membership != blender::uint2(UINT32_MAX)) {
              answer.status = "JointWorldShadowSourceIdentityOrOwnershipMismatch"; return answer;
            }
            /* No average world shader, fabricated light object, or second
             * background estimator. The original GPU owns its extraction;
             * CPU supplies only visibility for that exact declared interval. */
          }
          else {
            const auto light = std::find_if(native_lights.begin(), native_lights.end(), [&](const auto &item) {
              return item.object_uid == source.object_uid && item.light_uid == source.light_uid &&
                  item.parent_uid == source.parent_uid && item.is_instance == source.is_instance &&
                  std::equal(source.persistent_id.begin(), source.persistent_id.end(), std::begin(item.persistent_id));
            });
            if (light == native_lights.end()) { answer.status = "JointNativeLightFullKeyUnbound"; return answer; }
            const auto mask64 = [](const blender::uint2 &value) { return uint64_t(value.x) | (uint64_t(value.y) << 32); };
            if (light->light_membership != mask64(interval.native_light.native_data.light_set_membership) ||
                light->shadow_membership != mask64(interval.native_light.native_data.shadow_set_membership)) {
              answer.status = "JointNativeLightLinkingMismatch"; return answer;
            }
            native_source_object=light->object_index;
          }
          const auto receiver = std::find_if(shared.instances.begin(), shared.instances.end(),
              [&](const auto &item) { return item.id == interval.receiver_id; });
          if (receiver == shared.instances.end()) { answer.status = "JointReceiverUnbound"; return answer; }
          const auto receiver_object = std::find_if(objects.begin(), objects.end(), [&](const auto &item) {
            return item.object_uid == receiver->object_uid && item.parent_uid == receiver->parent_uid &&
                item.is_instance == receiver->is_instance &&
                std::equal(receiver->persistent_id.begin(), receiver->persistent_id.end(), std::begin(item.persistent_id));
          });
          if (receiver_object == objects.end() || interval.receiver_primitive_id >= receiver_object->num_triangles) {
            answer.status = "JointReceiverPrimitiveUnbound"; return answer;
          }
          const auto &record = interval.native_ray;
          if (interval.shadow_policy.id == hybrid::ShadowPolicy::SourceCompatible) {
            /* Bootstrap the original FULL map term, not EV-map * CY-RGB.
             * CY page-coverage execution remains mandatory, never an EV
             * alternate shader or an implicit Enhanced fallback. */
            if (source_map_needs_native_cycles_pages && !source_cycles_pages_ready) {
              answer.status="SourceShadowNativeCyclesPageCoverageUnavailable";return answer;
            }
            answer.visibility=blender::float3(record.evaluation.x ? 0.0f : 1.0f);
            answer.status=hybrid::shadow_policy_sample_status(interval.shadow_policy);
            return answer;
          }
          Ray shadow_ray = {};
          shadow_ray.P = make_float3(record.origin.x, record.origin.y, record.origin.z);
          shadow_ray.D = normalize(make_float3(record.direction.x, record.direction.y, record.direction.z));
          shadow_ray.tmin = 0.0f; shadow_ray.tmax = record.direction.w; shadow_ray.time = step.ray.time;
          shadow_ray.dP = step.ray.dP; shadow_ray.dD = step.ray.dD;
          shadow_ray.self.object = receiver_object->object_index;
          shadow_ray.self.prim = receiver_object->prim_offset + interval.receiver_primitive_id;
          shadow_ray.self.light_object = native_source_object; shadow_ray.self.light_prim = PRIM_NONE;
          IntegratorShadowStateCPU shadow = {};
          shadow.shadow_path.throughput = one_float3();
          shadow.shadow_path.unshadowed_throughput = one_float3();
          shadow.shadow_path.visibility = PATH_RAY_VISIBILITY_SHADOW;
          shadow.shadow_path.flag = path.path_flags;
          shadow.shadow_path.rng_pixel = path.rng_seed; shadow.shadow_path.sample = path.sample;
          shadow.shadow_path.rng_offset = path.rng_dimension;
          shadow.shadow_path.bounce = path.bounces[0]; shadow.shadow_path.transparent_bounce = path.bounces[1];
          shadow.shadow_path.diffuse_bounce = path.bounces[2]; shadow.shadow_path.glossy_bounce = path.bounces[3];
          shadow.shadow_path.transmission_bounce = path.bounces[4];
          shadow.shadow_path.queued_kernel = DEVICE_KERNEL_INTEGRATOR_INTERSECT_SHADOW;
          shadow.shadow_volume_stack[0].shader = SHADER_NONE;
          shadow.shadow_ray.P = shadow_ray.P; shadow.shadow_ray.D = shadow_ray.D;
          shadow.shadow_ray.tmin = shadow_ray.tmin; shadow.shadow_ray.tmax = shadow_ray.tmax;
          shadow.shadow_ray.time = shadow_ray.time; shadow.shadow_ray.dP = shadow_ray.dP; shadow.shadow_ray.dD = shadow_ray.dD;
          shadow.shadow_ray.self_light_object = shadow_ray.self.light_object; shadow.shadow_ray.self_light_prim = PRIM_NONE;
          vector<Intersection> processed;
          const uint capacity = 32;
          while (shadow.shadow_path.queued_kernel) {
            if (session->progress.get_cancel()) { answer.status = "JointShadowCancelled"; return answer; }
            if (shadow.shadow_path.queued_kernel == DEVICE_KERNEL_INTEGRATOR_INTERSECT_SHADOW) {
              const HybridShadowTraversal traversal{processed.data(), uint(processed.size()), shadow_ray.self, capacity};
              kernels.hybrid_shadow_intersect(&kg, &shadow, &traversal);
              continue;
            }
            if (shadow.shadow_path.queued_kernel != DEVICE_KERNEL_INTEGRATOR_SHADE_SHADOW) {
              answer.status = "JointNativeShadowKernelUnavailable"; return answer;
            }
            const int count = std::min(int(shadow.shadow_path.packed_num_hits), int(capacity));
            for (int index = 0; index < count && shadow.shadow_path.queued_kernel; index++) {
              HybridShadowInput gate{index, SHADER_NONE, capacity}; HybridShadowOutput current;
              kernels.hybrid_shadow_surface(&kg, &shadow, &gate, &current);
              if (current.surface.status != HybridSurfaceStatus::Hit) { answer.status = "JointNativeShadowHitFailed"; return answer; }
              const auto found = materials.find(current.surface.shader);
              if (found == materials.end()) { answer.status = "JointNativeShadowMaterialUnbound"; return answer; }
              const auto &caster = found->second;
              if (!caster.error.empty()) { answer.status = caster.error; return answer; }
              HybridNativePathEvent shadow_event;
              shadow_event.shadow_policy_id=shadow_policy_id;shadow_event.shadow_policy_version=shadow_policy_version;
              shadow_event.shadow_event = true; shadow_event.joint_shadow_event = true;
              shadow_event.shadow_hit = index; shadow_event.light_sample_id = interval.light_sample_id;
              shadow_event.light_source_id = source.id; shadow_event.receiver_id = interval.receiver_id;
              shadow_event.light_object = native_source_object; shadow_event.light_primitive = PRIM_NONE;
              shadow_event.backend = caster.backend; shadow_event.shader = current.surface.shader;
              shadow_event.material_id = caster.material_id; shadow_event.position = current.surface.position;
              shadow_event.direction = shadow_ray.D; shadow_event.time = shadow_ray.time;
              shadow_event.bounce = shadow.shadow_path.bounce; shadow_event.transparent_bounce = shadow.shadow_path.transparent_bounce;
              shadow_event.rng_pixel = shadow.shadow_path.rng_pixel; shadow_event.rng_offset = shadow.shadow_path.rng_offset;
              shadow_event.throughput = float3(shadow.shadow_path.throughput);
              hybrid::Hit caster_hit;
              const string mapping_error = map_native_hit(current.surface, caster.material_id, shadow_event, caster_hit);
              if (!mapping_error.empty()) { answer.status = mapping_error; return answer; }
              if (caster.backend == blender::MA_HYBRID_CYCLES) {
                gate.authorized_shader = current.surface.shader;
                kernels.hybrid_shadow_surface(&kg, &shadow, &gate, &current);
                if (current.surface.status != HybridSurfaceStatus::Evaluated) { answer.status = "JointCyclesShadowShaderFailed"; return answer; }
                shadow_event.transmittance = current.surface.transmittance;
                shadow_event.status = "OriginalGPUIntervalExecutedNativeCyclesShadowShader";
              }
              else if (caster.backend == blender::MA_HYBRID_EEVEE) {
                const hybrid::RayQuery caster_ray{caster_hit.epoch, caster_hit.time, hybrid::RayKind::Shadow, hybrid::Backend::Eevee,
                    {shadow_ray.P.x, shadow_ray.P.y, shadow_ray.P.z}, {shadow_ray.D.x, shadow_ray.D.y, shadow_ray.D.z},
                    current.ray.tmin, current.ray.tmax, caster_hit.query_id};
                blender::eevee::HybridSurfaceQuery caster_query{caster_ray, caster_hit, int(shadow.shadow_path.bounce)};
                caster_query.shadow_policy=selected_shadow_policy;
                caster_query.node_path = hybrid_node_path_context(PATH_RAY_VISIBILITY_SHADOW, PATH_RAY_FLAG_NONE,
                    {shadow.shadow_path.bounce, shadow.shadow_path.transparent_bounce, shadow.shadow_path.diffuse_bounce,
                     shadow.shadow_path.glossy_bounce, shadow.shadow_path.transmission_bounce, 0}, shadow.shadow_path.portal_bounce);
                auto caster_node_service = make_node_service(current.ray,current.surface,caster_hit,token.generation);
                caster_query.node_query_service = &caster_node_service;
                const auto evaluated = blender::eevee::hybrid_surface_query(shared, caster_query);
                if (evaluated.status != "EvaluatedEeveeGPU") { answer.status = evaluated.status; return answer; }
                shadow_event.transmittance = make_float3(evaluated.transmittance.x, evaluated.transmittance.y, evaluated.transmittance.z);
                if (!caster.transparent_shadow) { shadow_event.transmittance = zero_float3(); }
                shadow_event.status = "OriginalGPUIntervalExecutedOriginalEeveeShadowShader";
              }
              else { answer.status = "JointUnassignedShadowBackend"; return answer; }
              const HybridShadowResponse authorized{index, current.surface.shader, shadow_event.transmittance, capacity};
              shadow_event.resumed_once = kernels.hybrid_shadow_commit(&kg, &shadow, &authorized);
              if (!shadow_event.resumed_once) { answer.status = "JointNativeShadowCommitFailed"; return answer; }
              result.events.push_back(shadow_event); processed.push_back(current.surface.intersection);
            }
            /* No query Film is allocated or written: only throughput returns to
             * the original GPU, which applies it in its original light/NPR sum. */
            kernels.hybrid_shadow_finish(&kg, &shadow, nullptr, capacity);
          }
          const float3 visibility = float3(shadow.shadow_path.throughput);
          answer.visibility = blender::float3(visibility.x, visibility.y, visibility.z);
          answer.status = "CompleteJointSurfaceShadowSegment"; return answer;
        };
        blender::eevee::HybridSurfaceQuery surface_query{ray, hit, int(state.path.bounce), 0.0f, hybrid::Domain::ShadedRadiance};
        surface_query.native_forward_view = native_forward_view != 0;
        surface_query.node_path = path.node_path;
        surface_query.shadow_policy = selected_shadow_policy;
        surface_query.lighting_ray_width = step.ray.dP;
        surface_query.source_resource_gap = source_resource_gap;
        auto node_service = make_node_service(step.ray,surface,hit,token.generation);
        surface_query.node_query_service = &node_service;
        blender::eevee::HybridSourceCoverageService coverage_service;
        coverage_service.epoch = shared.snapshot.epoch; coverage_service.time = shared.snapshot.time;
        coverage_service.generation = token.generation;
        const IntegratorStateCPU coverage_caller_state = state;
        coverage_service.current = [&, coverage_caller_state]() {
          const auto pending = scheduler.poll_results(token.batch);
          return generation == token.generation && !session->progress.get_cancel() &&
              token.index < pending.size() && pending[token.index] == hybrid::TaskState::WaitingAdapter &&
              std::memcmp(&state, &coverage_caller_state, sizeof(state)) == 0;
        };
        coverage_service.evaluate = [&, coverage_caller_state](
            const blender::eevee::HybridSourceCoverageRequest &q) {
          blender::eevee::HybridSourceCoverageResponse answer;
          answer.epoch = q.epoch; answer.time = q.time; answer.generation = q.generation;
          answer.query_id = q.query_id; answer.batch_id = q.batch_id; answer.instance_id = q.instance_id;
          answer.primitive_id = q.primitive_id; answer.material_id = q.material_id; answer.extent = q.extent;
          if (q.epoch != shared.snapshot.epoch || q.time != shared.snapshot.time ||
              q.generation != token.generation || q.query_id != hit.query_id ||
              q.caller_context != path.node_path || q.extent.x <= 0 || q.extent.y <= 0 ||
              q.fragments.size() != size_t(q.extent.x) * q.extent.y ||
              !coverage_service.current() || !q.batch_id || !std::isfinite(q.origin.x) ||
              !std::isfinite(q.origin.y) || !std::isfinite(q.origin.z)) {
            answer.status = "NativeViewCoverageContextMismatch"; return answer;
          }
          if (session->progress.get_cancel()) { answer.status = "NativeViewCoverageCancelled"; return answer; }
          const auto common_instance = std::find_if(shared.instances.begin(), shared.instances.end(),
              [&](const auto &i) { return i.id == q.instance_id; });
          if (common_instance == shared.instances.end()) {
            answer.status = "NativeViewCoverageInstanceUnbound"; return answer;
          }
          const auto native_object = std::find_if(objects.begin(), objects.end(), [&](const auto &ob) {
            return ob.object_uid == common_instance->object_uid && ob.parent_uid == common_instance->parent_uid &&
                ob.is_instance == common_instance->is_instance &&
                std::equal(common_instance->persistent_id.begin(), common_instance->persistent_id.end(),
                           std::begin(ob.persistent_id));
          });
          if (native_object == objects.end() || q.primitive_id >= native_object->num_triangles) {
            answer.status = "NativeViewCoveragePrimitiveUnbound"; return answer;
          }
          const auto common_triangle = std::find_if(shared.snapshot.triangles.begin(), shared.snapshot.triangles.end(),
              [&](const auto &t) { return t.instance_id == q.instance_id && t.primitive_id == q.primitive_id; });
          if (common_triangle == shared.snapshot.triangles.end() ||
              shared.snapshot.materials[common_triangle->material_index].id != q.material_id ||
              shared.snapshot.materials[common_triangle->material_index].backend != hybrid::Backend::Cycles ||
              q.batch_id != uint64_t(std::distance(shared.snapshot.triangles.begin(), common_triangle)) + 1) {
            answer.status = "NativeViewCoverageMaterialOwnershipMismatch"; return answer;
          }
          const auto target_material = std::find_if(materials.begin(), materials.end(), [&](const auto &m) {
            return m.second.material_id == q.material_id && m.second.backend == blender::MA_HYBRID_CYCLES;
          });
          if (target_material == materials.end()) { answer.status = "NativeViewCoverageShaderUnbound"; return answer; }
          answer.pixels.reserve(q.fragments.size());
          const blender::uint4 token(uint32_t(q.query_id), uint32_t(q.query_id >> 32),
                                    uint32_t(q.batch_id), uint32_t(q.batch_id >> 32));
          for (size_t pixel = 0; pixel < q.fragments.size(); pixel++) {
            if (!coverage_service.current()) {
              answer.status = "NativeViewCoverageCancelledOrStale"; return answer;
            }
            const auto &f = q.fragments[pixel];
            if (f.identity.w == 0) {
              if (f.identity != blender::uint4(0) || f.token != blender::uint4(0)) {
                answer.status = "NativeViewCoverageBlankFragmentMismatch"; return answer;
              }
              answer.pixels.emplace_back(0.0f); continue;
            }
            if (f.identity != blender::uint4(uint32_t(pixel % q.extent.x),
                    uint32_t(pixel / q.extent.x), 0, 2) || f.token != token ||
                (f.position.w != 0.0f && f.position.w != 1.0f) ||
                !std::isfinite(f.raster_position.x) || !std::isfinite(f.raster_position.y) ||
                !std::isfinite(f.raster_position.z) || f.raster_position.w!=f.position.w) {
              answer.status = "NativeViewCoverageExactRasterIdentityMismatch"; return answer;
            }
            const auto native_vec = [](const blender::float4 &v) { return make_float3(v.x,v.y,v.z); };
            HybridViewSurfaceInput input;
            input.object = native_object->object_index;
            input.primitive = native_object->prim_offset + q.primitive_id;
            input.expected_shader = target_material->first;
            input.ray = step.ray;
            input.ray.P = make_float3(q.origin.x,q.origin.y,q.origin.z);
            input.ray.D = native_vec(f.direction);
            input.ray.tmin = 0; input.ray.tmax = FLT_MAX;
            input.position = native_vec(f.position); input.distance = f.direction.w;
            input.u = f.barycentric.x; input.v = f.barycentric.y;
            input.dPdx = native_vec(f.dPdx); input.dPdy = native_vec(f.dPdy);
            input.dDdx = native_vec(f.dDdx); input.dDdy = native_vec(f.dDdy);
            IntegratorStateCPU owned_state = coverage_caller_state;
            HybridSurfaceOutput native;
            kernels.hybrid_view_surface(&kg, &owned_state, &input, &native);
            if (native.status == HybridSurfaceStatus::Miss) {
              answer.pixels.emplace_back(0.0f); continue;
            }
            if (native.status != HybridSurfaceStatus::Evaluated) {
              /* Failure-only observation. Preserve the exact guard, input,
               * status and early return: these witnesses are NOT an override
               * or a replacement position. Hex floats round-trip every native
               * float and common double; full IDs never pass through float. */
              std::fprintf(stderr,
                  "BLENDERPP_VIEW_GEOMETRY_FAILURE_V1 epoch=%llu generation=%llu query=%llu batch=%llu instance=%llu primitive=%llu material=%llu pixel=%u,%u extent=%d,%d object=%d prim=%d shader=%d status=%d "
                  "gpuP=%a,%a,%a nativeP=%a,%a,%a origin=%a,%a,%a D=%a,%a,%a uv=%a,%a distance=%a tolerance=%a "
                  "tri0=%a,%a,%a tri1=%a,%a,%a tri2=%a,%a,%a\n",
                  static_cast<unsigned long long>(q.epoch), static_cast<unsigned long long>(q.generation),
                  static_cast<unsigned long long>(q.query_id), static_cast<unsigned long long>(q.batch_id),
                  static_cast<unsigned long long>(q.instance_id), static_cast<unsigned long long>(q.primitive_id),
                  static_cast<unsigned long long>(q.material_id), f.identity.x, f.identity.y, q.extent.x, q.extent.y,
                  input.object, input.primitive, input.expected_shader, int(native.status),
                  double(input.position.x), double(input.position.y), double(input.position.z),
                  double(native.position.x), double(native.position.y), double(native.position.z),
                  double(input.ray.P.x), double(input.ray.P.y), double(input.ray.P.z),
                  double(input.ray.D.x), double(input.ray.D.y), double(input.ray.D.z),
                  double(input.u), double(input.v), double(input.distance),
                  double(1e-5f * std::max(1.0f,input.distance)),
                  common_triangle->vertices[0][0], common_triangle->vertices[0][1], common_triangle->vertices[0][2],
                  common_triangle->vertices[1][0], common_triangle->vertices[1][1], common_triangle->vertices[1][2],
                  common_triangle->vertices[2][0], common_triangle->vertices[2][1], common_triangle->vertices[2][2]);
              std::fflush(stderr);
              answer.status = "NativeViewCoverageOriginalShaderFailed: " + std::to_string(int(native.status)); return answer;
            }
            if (!std::isfinite(native.transmittance.x) || !std::isfinite(native.transmittance.y) ||
                !std::isfinite(native.transmittance.z) || native.shader != target_material->first ||
                native.intersection.object != input.object || native.intersection.prim != input.primitive) {
              answer.status = "NativeViewCoverageNonFiniteOrForeignSurface"; return answer;
            }
            /* Native final positions must match the common authoritative
             * primitive before its GPU raster coverage is allowed. */
            const float w = 1.0f - native.intersection.u - native.intersection.v;
            for (int j = 0; j < 3; j++) {
              const double P = w * common_triangle->vertices[0][j] +
                  native.intersection.u * common_triangle->vertices[1][j] +
                  native.intersection.v * common_triangle->vertices[2][j];
              if (std::abs(P - native.position[j]) > 1e-5 * std::max(1.0, double(native.intersection.t))) {
                answer.status = "NativeViewCoverageAuthoritativeGeometryMismatch"; return answer;
              }
            }
            const float raw_error=std::max(std::abs(native.position.x-f.raster_position.x),
                std::max(std::abs(native.position.y-f.raster_position.y),std::abs(native.position.z-f.raster_position.z)));
            if (std::getenv("BLENDERPP_COVERAGE_TRANSFER_WITNESS") && raw_error>1e-5f*std::max(1.0f,input.distance)) {
              const float canonical_error=std::max(std::abs(native.position.x-input.position.x),
                  std::max(std::abs(native.position.y-input.position.y),std::abs(native.position.z-input.position.z)));
              std::fprintf(stderr,"BLENDERPP_VIEW_CANONICAL_TRANSFER_V2 query=%llu batch=%llu instance=%llu primitive=%llu pixel=%u,%u raw_error=%a canonical_error=%a tolerance=%a\n",
                  static_cast<unsigned long long>(q.query_id),static_cast<unsigned long long>(q.batch_id),
                  static_cast<unsigned long long>(q.instance_id),static_cast<unsigned long long>(q.primitive_id),
                  f.identity.x,f.identity.y,double(raw_error),double(canonical_error),double(1e-5f*std::max(1.0f,input.distance)));
            }
            answer.pixels.emplace_back(native.transmittance.x,native.transmittance.y,native.transmittance.z,1.0f);
            answer.shader_evaluations++;
          }
          if (!coverage_service.current()) {
            answer.status = "NativeViewCoverageChangedCallerState"; return answer;
          }
          answer.status = "CompleteOriginalNativeCyclesViewCoverage"; return answer;
        };
        blender::eevee::HybridSourceShadowPageService page_service;
        page_service.epoch = shared.snapshot.epoch; page_service.time = shared.snapshot.time;
        page_service.generation = token.generation; page_service.query_id = hit.query_id;
        blender::eevee::HybridSourceShadowPageStats authenticated_pages;
        uint64_t last_page_batch = 0;
        page_service.current = [&]() {
          const auto pending = scheduler.poll_results(token.batch);
          return generation == token.generation && !session->progress.get_cancel() &&
              token.index < pending.size() && pending[token.index] == hybrid::TaskState::WaitingAdapter &&
              std::memcmp(&state, &coverage_caller_state, sizeof(state)) == 0;
        };
        page_service.begin = [&]() {
          source_cycles_pages_ready = false;
          return page_service.current();
        };
        page_service.evaluate = [&](const blender::eevee::HybridSourceShadowPageRequest &q) {
          blender::eevee::HybridSourceShadowPageResponse answer;
          answer.epoch=q.epoch; answer.time=q.time; answer.generation=q.generation;
          answer.query_id=q.query_id; answer.batch_id=q.batch_id;
          answer.instance_id=q.instance_id; answer.primitive_id=q.primitive_id; answer.material_id=q.material_id;
          if (!page_service.current() || q.epoch != shared.snapshot.epoch || q.time != shared.snapshot.time ||
              q.generation != token.generation || q.query_id != hit.query_id ||
              !q.batch_id || q.batch_id <= last_page_batch || q.caller_context != path.node_path ||
              q.shadow_policy != selected_shadow_policy ||
              q.shadow_policy.id != hybrid::ShadowPolicy::SourceCompatible || q.fragments.empty()) {
            answer.status="NativeShadowPageContextMismatch"; return answer;
          }
          const auto instance=std::find_if(shared.instances.begin(),shared.instances.end(),
              [&](const auto &v){return v.id==q.instance_id;});
          if(instance==shared.instances.end()){answer.status="NativeShadowPageInstanceUnbound";return answer;}
          const auto object=std::find_if(objects.begin(),objects.end(),[&](const auto &v){
            return v.object_uid==instance->object_uid && v.parent_uid==instance->parent_uid &&
                v.is_instance==instance->is_instance && std::equal(instance->persistent_id.begin(),
                instance->persistent_id.end(),std::begin(v.persistent_id));});
          const auto triangle=std::find_if(shared.snapshot.triangles.begin(),shared.snapshot.triangles.end(),
              [&](const auto &v){return v.instance_id==q.instance_id && v.primitive_id==q.primitive_id;});
          if(object==objects.end() || q.primitive_id>=object->num_triangles ||
              triangle==shared.snapshot.triangles.end() ||
              shared.snapshot.materials[triangle->material_index].id!=q.material_id ||
              shared.snapshot.materials[triangle->material_index].backend!=hybrid::Backend::Cycles) {
            answer.status="NativeShadowPagePrimitiveOrMaterialUnbound";return answer;
          }
          const auto material=std::find_if(materials.begin(),materials.end(),[&](const auto &v){
            return v.second.material_id==q.material_id && v.second.backend==blender::MA_HYBRID_CYCLES;});
          if(material==materials.end() || !material->second.error.empty()) {
            answer.status="NativeShadowPageShaderUnbound";return answer;
          }
          const uint64_t shadow_set=uint64_t(q.shadow_set_membership.x) | (uint64_t(q.shadow_set_membership.y)<<32);
          if(object->blocker_shadow_set>=64){answer.status="NativeShadowPageBlockerSetInvalid";return answer;}
          const bool excluded=!(object->visibility & PATH_RAY_VISIBILITY_SHADOW) ||
              !(shadow_set & (uint64_t(1)<<object->blocker_shadow_set));
          answer.transparency.reserve(q.fragments.size());
          for(const auto &f:q.fragments) {
            if(!page_service.current()){answer.status="NativeShadowPageCancelledOrStale";return answer;}
            if(f.identity.w!=1 || f.identity.x!=q.view_index ||
                (f.identity.y>>SHADOW_PAGE_LOD)!=q.page_x || (f.identity.z>>SHADOW_PAGE_LOD)!=q.page_y ||
                !std::isfinite(f.origin.w) || f.origin.w<0 || !std::isfinite(f.direction.w) ||
                f.direction.w<0 || f.direction.w>1) {
              answer.status="NativeShadowPageFragmentIdentityInvalid";return answer;
            }
            HybridShadowPageInput input;
            input.object=object->object_index; input.primitive=object->prim_offset+q.primitive_id;
            input.expected_shader=material->first; input.ray=step.ray;
            const auto native_vec=[](const blender::float4 &v){return make_float3(v.x,v.y,v.z);};
            input.ray.P=native_vec(f.origin); input.ray.D=native_vec(f.direction);
            input.ray.tmin=0; input.ray.tmax=FLT_MAX;
            input.position=native_vec(f.position); input.distance=f.origin.w;
            input.u=f.barycentric.x; input.v=f.barycentric.y;
            input.dPdx=native_vec(f.dPdx);input.dPdy=native_vec(f.dPdy);
            input.dDdx=native_vec(f.dDdx);input.dDdy=native_vec(f.dDdy);
            if(!isfinite_safe(input.position) || !isfinite_safe(input.ray.P) ||
                !isfinite_safe(input.ray.D) || !isfinite_safe(input.dPdx) || !isfinite_safe(input.dPdy) ||
                !isfinite_safe(input.dDdx) || !isfinite_safe(input.dDdy) ||
                !std::isfinite(input.u) || !std::isfinite(input.v)) {
              answer.status="NativeShadowPageNonFiniteFragment";return answer;
            }
            const float w=1-input.u-input.v;
            for(int j=0;j<3;j++) {
              const double expected=w*triangle->vertices[0][j]+input.u*triangle->vertices[1][j]+input.v*triangle->vertices[2][j];
              if(std::abs(expected-input.position[j])>1e-5*std::max(1.0,double(input.distance))) {
                answer.status="NativeShadowPageFinalGeometryMismatch";return answer;
              }
            }
            if(excluded) {answer.transparency.emplace_back(1.0f);answer.declared_excluded++;continue;}
            if(!material->second.transparent_shadow) {
              answer.transparency.emplace_back(0,0,0,1);answer.declared_opaque++;continue;
            }
            IntegratorShadowStateCPU shadow={};
            shadow.shadow_path.visibility=PATH_RAY_VISIBILITY_SHADOW;shadow.shadow_path.flag=PATH_RAY_FLAG_NONE;
            shadow.shadow_path.rng_pixel=coverage_caller_state.path.rng_pixel;
            shadow.shadow_path.sample=coverage_caller_state.path.sample;
            shadow.shadow_path.rng_offset=coverage_caller_state.path.rng_offset;
            shadow.shadow_path.bounce=coverage_caller_state.path.bounce;
            shadow.shadow_path.transparent_bounce=coverage_caller_state.path.transparent_bounce;
            shadow.shadow_path.diffuse_bounce=coverage_caller_state.path.diffuse_bounce;
            shadow.shadow_path.glossy_bounce=coverage_caller_state.path.glossy_bounce;
            shadow.shadow_path.transmission_bounce=coverage_caller_state.path.transmission_bounce;
            shadow.shadow_path.portal_bounce=coverage_caller_state.path.portal_bounce;
            shadow.shadow_volume_stack[0].shader=SHADER_NONE;
            HybridSurfaceOutput native;
            kernels.hybrid_shadow_page(&kg,&shadow,&input,&native);
            if(native.status!=HybridSurfaceStatus::Evaluated || native.shader!=input.expected_shader ||
                native.intersection.object!=input.object || native.intersection.prim!=input.primitive ||
                !isfinite_safe(native.transmittance)) {
              answer.status="NativeShadowPageOriginalShaderFailed:"+std::to_string(int(native.status));return answer;
            }
            answer.transparency.emplace_back(native.transmittance.x,native.transmittance.y,native.transmittance.z,1);
            answer.shader_evaluations++;
          }
          if(!page_service.current()){answer.status="NativeShadowPageCancelledOrStale";return answer;}
          last_page_batch=q.batch_id;authenticated_pages.batches++;
          authenticated_pages.fragments+=q.fragments.size();
          authenticated_pages.shader_evaluations+=answer.shader_evaluations;
          authenticated_pages.declared_opaque+=answer.declared_opaque;
          authenticated_pages.declared_excluded+=answer.declared_excluded;
          answer.status="CompleteOriginalNativeCyclesShadowPage";return answer;
        };
        if (waiting_barrier >= 4 || ui_cancel_requested) {
          page_service.precommit = [&](const blender::eevee::HybridSourceShadowPageRequest &q,
                                       const blender::eevee::HybridSourceShadowPageStats &stats) {
            /* The first actual original CY shader batch has completed and its
             * complete response passed GPU authorization. No atlas replay has
             * been submitted and the parent task is still WaitingAdapter. */
            if (!page_service.current() || event.source_shadow_precommit_barrier_reached ||
                q.epoch != shared.snapshot.epoch || q.generation != token.generation ||
                q.query_id != hit.query_id || q.batch_id != last_page_batch ||
                stats.preflight_batches != 1 || stats.batches != 0 ||
                stats.fragments != authenticated_pages.fragments ||
                stats.shader_evaluations != authenticated_pages.shader_evaluations ||
                stats.shader_evaluations == 0 || stats.submitted_fragments != 0 ||
                stats.depth_writes != 0 || stats.depth_changed != 0 || stats.transparent_discards != 0) {
              return false;
            }
            event.source_shadow_precommit_barrier_reached = true;
            if (ui_cancel_requested) {
              const auto hash_bytes = [](const void *pointer, size_t bytes) {
                uint64_t value = 14695981039346656037ULL;
                const auto *data = static_cast<const unsigned char *>(pointer);
                for (size_t i=0; i<bytes; i++) { value=(value^data[i])*1099511628211ULL; }
                return value;
              };
              event.ui_cancel_barrier_reached = true;
              event.ui_cancel_state_bytes = sizeof(state);
              event.ui_cancel_film_bytes = buffer.size()*sizeof(float);
              event.ui_cancel_state_hash_before = hash_bytes(&state,sizeof(state));
              event.ui_cancel_film_hash_before = hash_bytes(buffer.data(),buffer.size()*sizeof(float));
              if (!gpu_context->release_owned_gpu_for_cancel_wait()) {
                throw std::runtime_error("UICancelBarrierCannotReleaseOwnedGPUContext");
              }
              event.ui_gpu_context_released_while_waiting = true;
              SCOPED_DEFER(event.ui_gpu_context_reacquired_for_cleanup =
                  gpu_context->reacquire_owned_gpu_after_cancel_wait());
              const auto temporary = std::filesystem::path(ui_signal.string()+".tmp");
              std::ofstream signal(temporary);
              signal << std::setprecision(17)
                  << "{\"version\":1,\"status\":\"WAITING_REAL_RENDER_ENGINE_UI_CANCEL_BEFORE_ATLAS\","
                  << "\"epoch\":" << q.epoch << ",\"generation\":" << q.generation
                  << ",\"query_id\":" << q.query_id << ",\"batch_id\":" << q.batch_id
                  << ",\"path_id\":" << path.path_id << ",\"sample\":" << path.sample
                  << ",\"time\":" << q.time << ",\"task_state\":\"WaitingAdapter\","
                  << "\"actual_shader_evaluations\":" << stats.shader_evaluations
                  << ",\"actual_fragments\":" << stats.fragments
                  << ",\"gpu_preflight_batches\":" << stats.preflight_batches
                  << ",\"atlas_batches\":" << stats.batches
                  << ",\"atlas_submitted_fragments\":" << stats.submitted_fragments
                  << ",\"atlas_depth_writes\":" << stats.depth_writes
                  << ",\"state_bytes\":" << event.ui_cancel_state_bytes
                  << ",\"film_bytes\":" << event.ui_cancel_film_bytes
                  << ",\"state_hash\":" << event.ui_cancel_state_hash_before
                  << ",\"film_hash\":" << event.ui_cancel_film_hash_before
                  << ",\"gpu_context_released_while_waiting\":true}";
              signal.close();
              if (!signal) { throw std::runtime_error("UICancelBarrierSignalWriteFailed"); }
              std::filesystem::rename(temporary,ui_signal);
              /* Event barrier, never a timed synthetic cancellation. Timed CV
               * waits only yield the render thread while the real UI processes
               * Esc. Deadline failure is explicit, not a successful cancel. */
              std::mutex wait_mutex;
              std::condition_variable wait_condition;
              std::unique_lock<std::mutex> wait_lock(wait_mutex);
              const auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(60);
              while (!session->progress.get_cancel()) {
                if (std::chrono::steady_clock::now()>=deadline) {
                  throw std::runtime_error("UICancelBarrierTimedOutWaitingForRenderEngineBreak");
                }
                wait_condition.wait_for(wait_lock,std::chrono::milliseconds(10));
              }
              event.ui_render_engine_break_observed=RE_engine_test_break(&b_engine);
              event.ui_cancel_state_hash_after=hash_bytes(&state,sizeof(state));
              event.ui_cancel_film_hash_after=hash_bytes(buffer.data(),buffer.size()*sizeof(float));
              if (!event.ui_render_engine_break_observed) {
                throw std::runtime_error("UICancelBarrierCancelledWithoutRenderEngineBreak");
              }
              /* The scheduler invalidation is a consequence of the observed
               * real engine/UI break, never the source of this UI result. */
              scheduler.cancel_generation(generation);
            }
            else if (waiting_barrier == 4) {
              scheduler.cancel_generation(generation);
            }
            else {
              const auto next_scene = hybrid::sync_depsgraph(&depsgraph);
              if (!next_scene.ok()) { return false; }
              event.invalidated_by_epoch = next_scene.snapshot.epoch;
              generation = scheduler.begin_generation(next_scene.snapshot.epoch, next_scene.snapshot.time);
            }
            if (ui_cancel_requested && !event.ui_gpu_context_reacquired_for_cleanup) {
              throw std::runtime_error("UICancelBarrierFailedToReacquireSameGPUContextForCleanup");
            }
            return true;
          };
        }
        page_service.complete=[&](const blender::eevee::HybridSourceShadowPageStats &stats) {
          source_cycles_pages_ready=page_service.current() &&
              stats.preflight_batches==stats.batches &&
              stats.batches==authenticated_pages.batches && stats.fragments==authenticated_pages.fragments &&
              stats.shader_evaluations==authenticated_pages.shader_evaluations &&
              stats.declared_opaque==authenticated_pages.declared_opaque &&
              stats.declared_excluded==authenticated_pages.declared_excluded &&
              stats.submitted_fragments==stats.fragments &&
              stats.depth_writes+stats.transparent_discards==stats.fragments && stats.depth_changed<=stats.depth_writes;
          return source_cycles_pages_ready;
        };
        surface_query.source_shadow_page_service = source_map_needs_native_cycles_pages ? &page_service : nullptr;
        surface_query.source_coverage_service = enable_source_coverage ? &coverage_service : nullptr;
        surface_query.source_auxiliary_view =
            shared.snapshot.materials[hit.material_index].node_semantics == hybrid::NodeSemantics::SourceCompatible;
        if (native_eevee_lighting || surface_query.source_auxiliary_view) {
          surface_query.lighting_sample = state.path.sample;
          surface_query.lighting_pixel_spread = step.ray.dD;
          surface_query.lighting_extent = blender::int2(camera_width, camera_height);
          surface_query.lighting_pixel = blender::int2(pixel.x, pixel.y);
        }
        if (native_eevee_lighting) {
          surface_query.native_eevee_lighting = true; surface_query.lighting_sample = state.path.sample;
          /* Native compact ray differential follows every real BSDF bounce.
           * Never substitute the main camera pixel footprint for a secondary. */
          surface_query.lighting_pixel_spread = step.ray.dD;
          surface_query.lighting_extent = blender::int2(camera_width, camera_height);
          surface_query.lighting_pixel = blender::int2(pixel.x, pixel.y);
          surface_query.joint_shadow_service = &shadow_service;
        }
        blender::eevee::HybridProbePublicationService probe_service;
        probe_service.epoch = shared.snapshot.epoch;
        probe_service.time = shared.snapshot.time;
        probe_service.generation = token.generation;
        probe_service.current = [&]() {
          const auto pending = scheduler.poll_results(receipt.batch);
          return generation == token.generation && !session->progress.get_cancel() &&
              pending.size() == 1 && pending[0] == hybrid::TaskState::WaitingAdapter;
        };
        if (native_probe_diagnostic) {
          event.probe_diagnostics = true;
          probe_service.before_publish = [&](const hybrid::ProbeTicket &ticket,
                                               const hybrid::ProbeGpuCompletion &gpu) {
            if (!ticket.owner || !ticket.job || ticket.dependencies.epoch != shared.snapshot.epoch ||
                ticket.dependencies.time != shared.snapshot.time || !gpu.gpu_fence_waited || !gpu.gpu_finished) {
              throw std::runtime_error("ProbePublicationBarrierNotAfterActualGpuCompletion");
            }
            event.probe_barrier_reached = true;
            /* The GPU owner remains on its render thread. A CPU observer holds
             * this real completed job at a deterministic publication barrier;
             * it does not own/use GL, evaluated IDs, or the private textures. */
            std::barrier entered(2), released(2);
            bool unchanged = false;
            std::thread delayed([&]() {
              entered.arrive_and_wait();
              const auto pending = scheduler.poll_results(receipt.batch);
              unchanged = pending.size() == 1 && pending[0] == hybrid::TaskState::WaitingAdapter &&
                  std::memcmp(&state, &suspended, sizeof(state)) == 0 && buffer == suspended_film;
              if (native_probe_diagnostic == 2) { scheduler.cancel_generation(token.generation); }
              released.arrive_and_wait();
            });
            entered.arrive_and_wait();
            released.arrive_and_wait();
            delayed.join();
            event.probe_waiting_state_and_film_unchanged = unchanged;
            if (!unchanged) { throw std::runtime_error("ProbePublicationMutatedWaitingPathOrFilm"); }
            if (native_probe_diagnostic == 3) {
              const auto next_scene = hybrid::sync_depsgraph(&depsgraph);
              if (!next_scene.ok()) { throw std::runtime_error("ProbePublicationActualSceneResyncFailed"); }
              event.invalidated_by_epoch = next_scene.snapshot.epoch;
              generation = scheduler.begin_generation(next_scene.snapshot.epoch, next_scene.snapshot.time);
            }
          };
        }
        /* Preserve the old pre-dispatch-cancel diagnostic's actual full GPU
         * evaluation. Its private old-snapshot resources remain locally valid;
         * the original scheduler must reject their completed OLD path result.
         * Normal/final paths and new delayed publication faults bind the owner. */
        if (waiting_barrier != 1 && waiting_barrier != 2) {
          surface_query.probe_publication_service = &probe_service;
        }
        response = blender::eevee::hybrid_surface_query(shared, surface_query);
        if (native_forward_view) {
          event.forward_view_requested = true;
          /* shader_setup_from_ray sets ShaderData::ray_length = isect->t.
           * Preserve the actual original CPU scalar and ray origin as optional
           * witnesses, not values reconstructed from the GPU raster output. */
          event.forward_view_ray_length = surface.intersection.t;
          event.forward_view_ray_origin = step.ray.P;
          event.deferred_view_evaluated = response.native_deferred_view_evaluated;
          event.deferred_view_shader_uuid = response.native_deferred_view_shader_uuid;
          for (int c = 0; c < 4; c++) { event.deferred_view_key[c] = response.native_deferred_view_key[c]; }
          event.forward_view_evaluated = response.native_forward_view_evaluated;
          event.forward_view_shader_uuid = response.native_forward_view_shader_uuid;
          for (int c = 0; c < 4; c++) { event.forward_view_key[c] = response.native_forward_view_key[c]; }
        }
        if (native_probe_diagnostic) {
          event.probe_ticket = response.probe_publication.ticket;
          event.probe_capture_sample = response.probe_publication.capture_sample;
          event.probe_query_sample = response.probe_publication.query_sample;
          event.probe_gpu = response.probe_publication.gpu;
          event.probe_completed = response.probe_publication.completed;
          event.probe_published = response.probe_publication.published;
          event.probe_dependent_draw_started = response.probe_publication.dependent_draw_started;
          event.probe_external_current_before_publish = response.probe_publication.external_current_before_publish;
        }
        event.native_subsurface_neighbourhood=response.native_subsurface_neighbourhood;
        event.raster_uuid_keys_validated=response.raster_uuid_keys_validated;
        event.subsurface_sample_len=response.subsurface_sample_len;
        event.subsurface_object_id_bits=response.subsurface_object_id_bits;
        event.subsurface_transport_bits=response.subsurface_transport_bits;
        event.subsurface_light_texels=response.subsurface_light_texels;
        event.subsurface_full_texels=response.subsurface_full_texels;
        event.subsurface_changed_direct_elements=response.subsurface_changed_direct_elements;
        event.subsurface_shadow_receivers.assign(response.subsurface_shadow_receivers.begin(),response.subsurface_shadow_receivers.end());
        event.subsurface_object_ids.assign(response.subsurface_object_ids.begin(), response.subsurface_object_ids.end());

        event.node_query_submissions=response.node_query_submissions;
        event.node_query_prefix_replayed=response.node_query_prefix_replayed;
        event.source_view_ready=response.source_view_ready;
        event.source_index_readbacks=response.source_index_readbacks;
        event.source_uuid_keys_validated=response.source_uuid_keys_validated;
        event.native_ev_slot_syncs=response.native_ev_slot_syncs;
        event.native_cy_slot_exclusions=response.native_cy_slot_exclusions;
        event.native_cy_bound_syncs=response.native_cy_bound_syncs;
        event.native_slot_filter_active=response.native_slot_filter_active;
        event.source_view_primitive_id_bits=response.source_view_primitive_id_bits;
        event.source_view_primitive_readback_texels=response.source_view_primitive_readback_texels;
        for (const auto &key : response.source_observed_primitive_keys) {
          event.source_observed_primitive_keys.push_back({key[0],key[1],key[2]});
        }
        for (const auto &binding : response.source_primitive_bindings) {
          HybridNativeSourcePrimitiveBinding owned;
          owned.instance_id=binding.instance_id; owned.primitive_id=binding.primitive_id;
          owned.material_id=binding.material_id; owned.resource_index=binding.resource_index;
          owned.material_slot=binding.material_slot; owned.batch_primitive=binding.batch_primitive;
          owned.index_start=binding.index_start; owned.index_base=binding.index_base;
          owned.index_bits=binding.index_bits; owned.backend=binding.backend;
          owned.prepass_shader_uuid=binding.prepass_shader_uuid;
          std::copy(binding.corners.begin(),binding.corners.end(),std::begin(owned.corners));
          event.source_primitive_bindings.push_back(owned);
        }
        event.source_view_resource_id=response.source_view_resource_id;
        event.source_view_object_id_bits=response.source_view_object_id_bits;
        event.source_view_max_resource_index=response.source_view_max_resource_index;
        event.source_view_reserved_resources=response.source_view_reserved_resources;
        event.source_observed_object_ids.assign(response.source_observed_object_ids.begin(),
                                               response.source_observed_object_ids.end());
        for (const auto &binding : response.source_object_bindings) {
          HybridNativeSourceObjectBinding owned;
          owned.instance_id = binding.instance_id; owned.resource_index = binding.resource_index;
          owned.object_uid = binding.object_uid; owned.parent_uid = binding.parent_uid;
          owned.is_instance = binding.is_instance;
          std::copy(binding.persistent_id.begin(), binding.persistent_id.end(),
                    std::begin(owned.persistent_id));
          event.source_object_bindings.push_back(owned);
        }
        event.source_view_instances=response.source_view_instances;
        event.source_cycles_primitives=response.source_cycles_primitives;
        event.source_cycles_shader_evaluations=response.source_cycles_shader_evaluations;
        event.source_shadow_page_batches=response.source_shadow_pages.batches;
        event.source_shadow_page_fragments=response.source_shadow_pages.fragments;
        event.source_shadow_page_shader_evaluations=response.source_shadow_pages.shader_evaluations;
        event.source_shadow_page_submitted_fragments=response.source_shadow_pages.submitted_fragments;
        event.source_shadow_page_declared_opaque=response.source_shadow_pages.declared_opaque;
        event.source_shadow_page_declared_excluded=response.source_shadow_pages.declared_excluded;
        event.source_shadow_pages_ready=response.source_shadow_pages.ready;
        event.source_shadow_page_preflight_batches=response.source_shadow_pages.preflight_batches;
        if (event.source_shadow_precommit_barrier_reached) { event.source_shadow_precommit_status=response.status; }
        event.source_shadow_native_update_rounds=response.source_shadow_pages.native_update_rounds;
        event.source_shadow_native_views=response.source_shadow_pages.native_views;
        event.source_shadow_capture_draws=response.source_shadow_pages.capture_draws;
        event.source_shadow_overflow_replays=response.source_shadow_pages.overflow_replays;
        event.source_shadow_page_depth_writes=response.source_shadow_pages.depth_writes;
        event.source_shadow_page_depth_changed=response.source_shadow_pages.depth_changed;
        event.source_shadow_page_transparent_discards=response.source_shadow_pages.transparent_discards;
        event.source_view_width=response.source_view_extent.x; event.source_view_height=response.source_view_extent.y;
        event.source_view_pixel_x=response.source_view_pixel.x; event.source_view_pixel_y=response.source_view_pixel.y;
        for (const auto &item : response.node_query_results) {
          HybridNativeNodeSample sample;
          const auto &r=item.record;
          sample.operation=r.identity.x; sample.compiler_index=r.identity.y; sample.parent=r.identity.z;
          sample.output_type=item.item.native_output_type; sample.compiled_node_identifier=item.item.compiled_node_identifier;
          sample.only_local=r.direction.w==1.0f;
          if (r.identity.x==4) {
            for (int c=0;c<4;c++) { sample.source_identity[c]=r.shadow.identity[c];
                                  sample.source_texel[c]=r.shadow.evaluation[c]; }
          }
          sample.attribute_name=item.item.attribute_name; sample.status=item.status;
          sample.target_instance=item.target_instance; sample.target_primitive=item.target_primitive;
          sample.target_material=item.target_material; sample.target_backend=item.target_backend;
          sample.is_hit=r.result.x==1.0f; sample.self_hit=r.result.y==1.0f; sample.found=r.attribute_value.w==1.0f;
          sample.length=r.origin.w; sample.distance=r.result.z;
          sample.origin=make_float3(r.origin.x,r.origin.y,r.origin.z);
          sample.direction=make_float3(r.direction.x,r.direction.y,r.direction.z);
          sample.hit_position=make_float3(r.hit_position.x,r.hit_position.y,r.hit_position.z);
          sample.hit_normal=make_float3(r.hit_normal.x,r.hit_normal.y,r.hit_normal.z);
          sample.value=make_float3(r.attribute_value.x,r.attribute_value.y,r.attribute_value.z);
          event.node_samples.push_back(sample);
        }
        event.node_semantics = response.node_semantics;
        event.node_visibility = response.node_path.visibility; event.node_flags = response.node_path.flags;
        std::copy(response.node_path.bounces.begin(), response.node_path.bounces.end(), std::begin(event.node_bounces));
        event.shadow_policy_id=uint32_t(response.shadow_policy.id);
        event.shadow_policy_version=response.shadow_policy.version;
        event.shadow_owner=uint32_t(response.shadow_owner);
        event.shadow_sample_count=response.joint_shadow_segments.size();
        event.joint_shadow_segment_count = response.shadow_owner == hybrid::ShadowContributionOwner::CompleteJointSurfaceSegment ? response.joint_shadow_segments.size() : 0;
        event.joint_visibility_replayed = response.joint_visibility_replayed;
        if (response.joint_visibility_replayed) {
          for (size_t i = 0; i < response.native_shadow_rays.size(); i++) {
            const auto &original = response.native_shadow_rays[i];
            const auto &segment = response.joint_shadow_segments[i];
            HybridNativeJointSample sample;
            sample.shadow_policy_id=uint32_t(segment.shadow_policy.id);
            sample.shadow_policy_version=segment.shadow_policy.version;
            sample.shadow_owner=uint32_t(segment.shadow_owner);
            sample.light_source_id = segment.source_id; sample.light_type = original.evaluation.z;
            sample.flags = original.evaluation.y; sample.ray_index = original.identity.y; sample.ray_count = original.identity.z;
            sample.original_map_hit = original.evaluation.x != 0; sample.color_magnitude = original.parameters.y;
            sample.length = original.direction.w;
            sample.origin = make_float3(original.origin.x, original.origin.y, original.origin.z);
            sample.direction = make_float3(original.direction.x, original.direction.y, original.direction.z);
            sample.visibility = make_float3(segment.visibility.x, segment.visibility.y, segment.visibility.z);
            event.joint_samples.push_back(sample);
          }
        }
        if (waiting_barrier == 3) {
          /* GPU work may be done, but the real task is still WaitingAdapter: its
           * completion is deliberately delayed until AFTER actual graph update.
           * No borrowed evaluated ID or GPU draw context survives that update. */
          const auto states_before_change = scheduler.poll_results(receipt.batch);
          const auto triangle = std::find_if(shared.snapshot.triangles.begin(), shared.snapshot.triangles.end(),
              [&](const auto &item) { return item.instance_id == hit.instance_id && item.primitive_id == hit.primitive_id; });
          if (states_before_change.size() != 1 || states_before_change[0] != hybrid::TaskState::WaitingAdapter ||
              triangle == shared.snapshot.triangles.end()) {
            response.status = "WaitingGeometryBarrierContextInvalid";
          }
          else {
            const size_t index = triangle - shared.snapshot.triangles.begin();
            auto *original = DEG_get_original(shared.runtime_primitives[index].object);
            /* Explicit debug-fixture allow-list, no arbitrary Python callback,
             * external helper, user-scene object mutation or linked-ID write. */
            if (original->id.lib || std::strcmp(original->id.name + 2, "BLENDERPP_TEST_WAIT_GEOMETRY") != 0 ||
                original->type != blender::OB_MESH) {
              response.status = "WaitingGeometryFixtureNotWhitelisted";
            }
            else {
              const auto before_vertices = triangle->vertices;
              gpu_context.reset();
              event.waiting_context_released = true;
              original->loc[0] += 0.125f;
              /* Full reference rebuild: re-evaluate geometry as well as the
               * transform after COW invalidation. Do not accept a merely ready
               * transform while the evaluated mesh has been discarded. */
              const uint recalc = blender::ID_RECALC_TRANSFORM | blender::ID_RECALC_GEOMETRY;
              blender::DEG_id_tag_update_ex(b_data, &original->id, recalc);
              /* The render engine graph is explicit; do not assume it is the
               * active viewport graph enumerated by a global tag. */
              blender::DEG_graph_id_tag_update(b_data, &depsgraph, &original->id, recalc);
              blender::DEG_graph_relations_update(&depsgraph);
              /* Evaluate native tagged data without invoking a Python handler
               * or invented epoch. This is the same RENDER graph's real geometry. */
              blender::DEG_evaluate_on_refresh(&depsgraph);
              const auto changed_scene = hybrid::sync_depsgraph(&depsgraph);
              if (!changed_scene.ok()) { response.status = "WaitingChangedGeometryResyncFailed: " + changed_scene.errors.front(); }
              else {
                const auto changed = std::find_if(changed_scene.snapshot.triangles.begin(), changed_scene.snapshot.triangles.end(),
                    [&](const auto &item) { return item.instance_id == hit.instance_id && item.primitive_id == hit.primitive_id; });
                if (changed == changed_scene.snapshot.triangles.end()) { response.status = "WaitingChangedGeometryIdentityMismatch"; }
                else {
                  const auto &after = changed->vertices;
                  event.waiting_geometry_changed = before_vertices != after;
                  event.waiting_geometry_delta = make_float3(after[0][0] - before_vertices[0][0],
                      after[0][1] - before_vertices[0][1], after[0][2] - before_vertices[0][2]);
                  if (!event.waiting_geometry_changed) { response.status = "WaitingGeometryDidNotChange"; }
                  else {
                    event.invalidated_by_epoch = changed_scene.snapshot.epoch;
                    generation = scheduler.begin_generation(changed_scene.snapshot.epoch, changed_scene.snapshot.time);
                  }
                }
              }
            }
          }
        }
        hybrid::AdapterResult returned{token, request, response.status == "EvaluatedEeveeGPU",
            {response.transmittance.x, response.transmittance.y, response.transmittance.z},
            response.coverage, response.status};
        returned.radiance = {response.radiance.x, response.radiance.y, response.radiance.z};
        returned.semantic = native_eevee_lighting ? hybrid::ResultSemantic::EeveeLitRadiance : hybrid::ResultSemantic::LocalEmissionRadiance;
        returned.owner = response.native_subsurface_neighbourhood ? hybrid::ContributionOwner::EeveeDeferredSubsurface :
            native_eevee_lighting ? hybrid::ContributionOwner::EeveeForwardLighting : hybrid::ContributionOwner::EeveeSurfaceEmission;
        event.stale_result_rejected = scheduler.complete(returned) == hybrid::BatchStatus::StaleGeneration;
      });
      event.native_state_untouched = std::memcmp(&state, &suspended, sizeof(state)) == 0 && buffer == suspended_film;
      event.radiance = make_float3(response.radiance.x, response.radiance.y, response.radiance.z);
      event.transmittance = make_float3(response.transmittance.x, response.transmittance.y, response.transmittance.z);
      if (!event.native_state_untouched) { result.status = "NativePathMutatedWhileWaiting"; break; }
      hybrid::ResumeTask resumed;
      const auto consumed = scheduler.consume(token, resumed);
      if (native_probe_diagnostic >= 2) {
        const bool rejected = event.probe_barrier_reached && event.probe_completed &&
            !event.probe_published && !event.probe_dependent_draw_started &&
            !event.probe_external_current_before_publish && event.stale_result_rejected &&
            consumed == hybrid::BatchStatus::StaleGeneration &&
            response.status == "NativeProbeCancelledOrStaleBeforePublication";
        event.status = rejected ? "NativeProbeDelayedOldResultRejectedBeforePublication" : "NativeProbePublicationIsolationFailed";
        result.status = event.status; result.events.push_back(event);
        scheduler.release_batch(receipt.batch);
        if (native_probe_diagnostic == 2) { generation = scheduler.begin_generation(shared.snapshot.epoch, shared.snapshot.time); }
        break;
      }
      if (waiting_barrier || ui_cancel_requested) {
        if ((waiting_barrier >= 4 || ui_cancel_requested) && (!event.source_shadow_precommit_barrier_reached ||
            event.source_shadow_precommit_status != "SourceShadowPageCancelledBeforeAtlasCommit")) {
          event.status = response.status; result.status = event.status; result.events.push_back(event);
          scheduler.cancel_generation(generation); scheduler.release_batch(receipt.batch);
          generation = scheduler.begin_generation(shared.snapshot.epoch, shared.snapshot.time); break;
        }
        if (waiting_barrier == 3 && !event.waiting_geometry_changed) {
          event.status = response.status; result.status = event.status; result.events.push_back(event);
          scheduler.release_batch(receipt.batch); break;
        }
        const bool rejected = event.stale_result_rejected && consumed == hybrid::BatchStatus::StaleGeneration;
        event.status = rejected ? (ui_cancel_requested ?
            "CancelledWaitingEeveeByRenderEngineBreakOldResultRejected" :
            "CancelledWaitingEeveeOldResultRejected") : "CancellationIsolationFailed";
        result.status = event.status; result.events.push_back(event);
        scheduler.release_batch(receipt.batch);
        if (!ui_cancel_requested && waiting_barrier != 3) { generation = scheduler.begin_generation(shared.snapshot.epoch, shared.snapshot.time); }
        break;
      }
      if (consumed != hybrid::BatchStatus::Accepted) {
        event.status = resumed.result.diagnostic.empty() ? response.status : resumed.result.diagnostic;
        result.status = event.status; result.events.push_back(event);
        scheduler.cancel_generation(generation); scheduler.release_batch(receipt.batch);
        generation = scheduler.begin_generation(shared.snapshot.epoch, shared.snapshot.time); break;
      }
      if (resumed.saved.path != path || scheduler.consume(token, resumed) != hybrid::BatchStatus::AlreadyConsumed)
      { result.status = "NativePathContinuationOrDuplicateConsumeFailure"; break; }
      HybridPathResponse authorized;
      authorized.expected_shader = surface.shader;
      authorized.radiance = event.radiance; authorized.transmittance = event.transmittance;
      const auto before_ev_film=raw_combined();
      IntegratorStateCPU before_ev_resume;
      std::memcpy(&before_ev_resume,&state,sizeof(state));
      kernels.hybrid_path_resume(&kg, &state, buffer.data(), &authorized, &step);
      observe_film(before_ev_film,hybrid::FilmEstimator::EeveeShadedResponse,
          event.queued_kernel,before_ev_resume,-1,material.material_id);
      event.resumed_once = step.status == HybridPathStatus::Advanced;
      event.status = event.resumed_once ? "EeveeGPURadianceResumedNativePath" : "NativeEeveeResumeFailed";
      result.events.push_back(event);
      scheduler.release_batch(receipt.batch);
      if (!event.resumed_once) { result.status = event.status; break; }
    }
    const size_t offset = (size_t(pixel.x) + size_t(pixel.y) * camera_width) * film.pass_stride + film.pass_combined;
    result.combined = make_float4(buffer[offset], buffer[offset + 1], buffer[offset + 2], 1 - buffer[offset + 3]);
    if (ui_cancel_requested && (result.status !=
        "CancelledWaitingEeveeByRenderEngineBreakOldResultRejected" ||
        result.events.empty() || !result.events.back().ui_cancel_barrier_reached ||
        !result.events.back().ui_render_engine_break_observed ||
        !result.events.back().ui_gpu_context_released_while_waiting ||
        !result.events.back().ui_gpu_context_reacquired_for_cleanup ||
        !result.events.back().native_state_untouched ||
        result.events.back().resumed_once || result.events.back().source_shadow_pages_ready)) {
      error = "UICancelBarrierDidNotProveRealEngineBreakAndUntouchedParent"; return false;
    }
    if (native_probe_diagnostic && std::none_of(result.events.begin(), result.events.end(),
        [](const auto &item) { return item.probe_barrier_reached; })) {
      error = "ProbeDiagnosticDidNotReachActualWorldCapture"; return false;
    }
    if (result.contribution_tracking && !result.contributions.complete(raw_combined())) {
      error="NativeFilmContributionLedgerIncomplete"; return false;
    }
    results.push_back(std::move(result));
  }
  return true;
}

CCL_NAMESPACE_END
