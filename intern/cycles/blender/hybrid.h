/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include <array>
#include "hybrid/hybrid_contribution.hh"
#include "hybrid/hybrid_probe_publication.hh"
#include "kernel/hybrid_types.h"
#include "util/string.h"
#include "util/vector.h"

CCL_NAMESPACE_BEGIN
struct HybridSegmentStep {
  uint64_t instance_id;
  uint64_t primitive_id;
  uint64_t material_id;
  int backend;
  float distance;
  float3 transmittance;
  string status;
};
struct HybridProbeResult {
  HybridSurfaceOutput surface;
  uint64_t scene_epoch = 0;
  double scene_time = 0;
  double common_distance = 0;
  uint64_t instance_id = 0;
  uint64_t primitive_id = 0;
  uint64_t material_id = 0;
  int backend = 0;
  int output_identifier = -1;
  string status;
  vector<HybridSegmentStep> segment_steps;
};
struct HybridCameraSample { int x = 0, y = 0, sample = 0; };
/* Value-owned original GPU interval and the separately owned visibility returned
 * to that exact sample. Exported for independent segment/ownership oracles. */
struct HybridNativeJointSample {
  uint32_t shadow_policy_id = 1, shadow_policy_version = 1, shadow_owner = 0;
  uint64_t light_source_id = 0;
  uint32_t light_type = 0, flags = 0, ray_index = 0, ray_count = 0;
  bool original_map_hit = false;
  float color_magnitude = 0, length = 0;
  float3 origin = {}, direction = {}, visibility = {};
};
struct HybridRaycastProbeAttribute { string name; uint8_t output_type = 0; };
struct HybridRaycastProbe {
  bool use_caller_position = true, only_local = false;
  uint32_t min_bounce = 0;
  float3 position = {}, direction = {};
  float distance = 0, bump_filter_width = 0;
  vector<HybridRaycastProbeAttribute> attributes;
  string test_omit_attribute_sync;
};
struct HybridRaycastProbeResult {
  HybridRaycastOutput native;
  uint64_t instance_id = 0, primitive_id = 0, material_id = 0;
  int backend = 0;
  vector<HybridRaycastAttributeOutput> attributes;
  vector<string> attribute_names;
  string status;
};
struct HybridNativeNodeSample {
  uint32_t operation=0, compiler_index=0, parent=0, output_type=0;
  int32_t compiled_node_identifier=0;
  uint64_t target_instance=0, target_primitive=0, target_material=0;
  int target_backend=0;
  bool is_hit=false, self_hit=false, found=false, only_local=false;
  float length=0, distance=0;
  float3 origin={}, direction={}, hit_position={}, hit_normal={}, value={};
  string attribute_name, status;
  uint32_t source_identity[4] = {}, source_texel[4] = {};
};
struct HybridNativeSourcePrimitiveBinding {
  uint64_t instance_id = 0, primitive_id = 0, material_id = 0;
  uint32_t resource_index = 0, material_slot = 0, batch_primitive = 0;
  uint32_t index_start = 0, index_base = 0, index_bits = 0;
  int backend = 0, corners[3] = {};
  uint64_t prepass_shader_uuid = 0;
};
struct HybridNativeSourcePrimitiveKey { uint32_t object=0, slot=0, primitive=0; };
struct HybridNativeSourceObjectBinding {
  uint64_t instance_id = 0;
  uint32_t resource_index = 0, object_uid = 0, parent_uid = 0;
  int persistent_id[8] = {};
  bool is_instance = false;
};
struct HybridNativePathEvent {
  bool deferred_view_evaluated = false;
  uint32_t deferred_view_key[4] = {};
  uint64_t deferred_view_shader_uuid = 0;
  bool forward_view_requested = false, forward_view_evaluated = false;
  uint32_t forward_view_key[4] = {};
  uint64_t forward_view_shader_uuid = 0;
  float forward_view_ray_length = 0.0f;
  float3 forward_view_ray_origin = {};
  bool probe_diagnostics = false, probe_barrier_reached = false;
  uint64_t probe_capture_sample = uint64_t(-1), probe_query_sample = uint64_t(-1);
  bool probe_waiting_state_and_film_unchanged = false;
  blender::render::hybrid::ProbeTicket probe_ticket;
  blender::render::hybrid::ProbeGpuCompletion probe_gpu;
  bool probe_completed = false, probe_published = false, probe_dependent_draw_started = false;
  bool probe_external_current_before_publish = false;
  uint32_t shadow_policy_id = 1, shadow_policy_version = 1, shadow_owner = 0;
  uint32_t shadow_sample_count = 0;
  bool native_subsurface_neighbourhood = false;
  uint32_t raster_uuid_keys_validated = 0, subsurface_sample_len = 0, subsurface_object_id_bits = 0;
  uint32_t subsurface_transport_bits = 0, subsurface_light_texels = 0;
  uint64_t subsurface_full_texels = 0, subsurface_changed_direct_elements = 0;
  vector<std::array<uint64_t,5>> subsurface_shadow_receivers;
  vector<uint32_t> subsurface_object_ids;
  int backend = 0, shader = SHADER_NONE, queued_kernel = 0;
  int node_semantics = -1;
  uint node_visibility = 0, node_flags = 0;
  uint32_t node_bounces[7] = {};
  bool shadow_event = false;
  bool joint_shadow_event = false;
  uint64_t light_source_id = 0, receiver_id = 0;
  uint32_t joint_shadow_segment_count = 0;
  bool joint_visibility_replayed = false;
  vector<HybridNativeJointSample> joint_samples;
  vector<HybridNativeNodeSample> node_samples;
  uint32_t node_query_submissions=0;
  bool node_query_prefix_replayed=false;
  bool source_view_ready=false;
  uint32_t source_view_resource_id=0, source_view_instances=0;
  uint32_t source_view_object_id_bits=0, source_view_max_resource_index=0;
  uint32_t source_view_reserved_resources=0;
  vector<HybridNativeSourceObjectBinding> source_object_bindings;
  vector<uint32_t> source_observed_object_ids;
  vector<HybridNativeSourcePrimitiveBinding> source_primitive_bindings;
  uint32_t source_index_readbacks = 0, source_uuid_keys_validated = 0;
  uint32_t native_ev_slot_syncs = 0, native_cy_slot_exclusions = 0;
  uint32_t native_cy_bound_syncs = 0;
  bool native_slot_filter_active = false;
  uint32_t source_view_primitive_id_bits = 0, source_view_primitive_readback_texels = 0;
  vector<HybridNativeSourcePrimitiveKey> source_observed_primitive_keys;
  uint32_t source_cycles_primitives=0, source_cycles_shader_evaluations=0;
  uint64_t source_shadow_page_batches=0, source_shadow_page_fragments=0;
  uint64_t source_shadow_page_shader_evaluations=0, source_shadow_page_submitted_fragments=0;
  uint64_t source_shadow_page_declared_opaque=0, source_shadow_page_declared_excluded=0;
  uint64_t source_shadow_page_depth_writes=0, source_shadow_page_depth_changed=0, source_shadow_page_transparent_discards=0;
  uint64_t source_shadow_native_update_rounds=0, source_shadow_native_views=0, source_shadow_capture_draws=0, source_shadow_overflow_replays=0;
  bool source_shadow_pages_ready=false;
  uint64_t source_shadow_page_preflight_batches=0;
  bool source_shadow_precommit_barrier_reached=false;
  string source_shadow_precommit_status;
  /* Only the explicit real-UI diagnostic serializes these optional witnesses. */
  bool ui_cancel_barrier_reached=false, ui_render_engine_break_observed=false;
  bool ui_gpu_context_released_while_waiting=false, ui_gpu_context_reacquired_for_cleanup=false;
  uint64_t ui_cancel_state_bytes=0, ui_cancel_film_bytes=0;
  uint64_t ui_cancel_state_hash_before=0, ui_cancel_state_hash_after=0;
  uint64_t ui_cancel_film_hash_before=0, ui_cancel_film_hash_after=0;
  int source_view_width=0, source_view_height=0, source_view_pixel_x=0, source_view_pixel_y=0;
  int shadow_state = -1, shadow_hit = -1, light_object = OBJECT_NONE, light_primitive = PRIM_NONE;
  uint64_t light_sample_id = 0;
  uint64_t instance_id = 0, primitive_id = 0, material_id = 0;
  int bounce = 0, transparent_bounce = 0, glossy_bounce = 0, transmission_bounce = 0;
  uint rng_pixel = 0, rng_offset = 0;
  float mis_pdf = 0, min_pdf = 0, time = 0, dP = 0, dD = 0;
  float3 position = {}, direction = {}, throughput = {}, radiance = {}, transmittance = {};
  uint64_t invalidated_by_epoch = 0;
  bool waiting_geometry_changed = false, waiting_context_released = false;
  float3 waiting_geometry_delta = {};
  bool native_state_untouched = false, stale_result_rejected = false, resumed_once = false;
  string status;
};
struct HybridNativePathResult {
  HybridCameraSample pixel;
  uint64_t epoch = 0;
  double time = 0;
  float4 combined = {};
  vector<HybridNativePathEvent> events;
  bool contribution_tracking = false;
  uint64_t contribution_world_uid = 0;
  blender::render::hybrid::FilmContributionLedger contributions;
  bool raycast_probe = false;
  HybridRaycastProbeResult raycast;
  string status;
};
CCL_NAMESPACE_END
