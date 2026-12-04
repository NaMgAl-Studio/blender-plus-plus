/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "eevee_hybrid_shadow_shared.hh"
#include "eevee_light_shared.hh"
#include "gpu_shader_hybrid_node_context_lib.glsl"
#ifdef MAT_HYBRID_NODE_QUERIES
#  include "eevee_hybrid_raycast.bsl.hh"
#endif
namespace eevee {
/* Legacy query-lit observation/replay owns SSBO5/7 only when no node tape is
 * active. BSL resource_table_get annotations impose a whole-function create-info
 * guard even inside a preprocessor branch, so the two resource owners must be
 * separated into helper functions, not just #ifdef inside one guarded function. */
struct HybridShadowCapture {
  [[push_constant]] const int native_shadow_capture_enabled;
  [[push_constant]] const int native_shadow_capture_capacity;
  [[storage(5, read_write)]] HybridShadowCaptureHeader &native_shadow_header;
  [[storage(7, read_write)]] HybridShadowRayRecord (&native_shadow_records)[];
};
uint g_hybrid_shadow_light_index = 0u;
HybridShadowRayRecord hybrid_shadow_record_inputs(LightData light,
                                  float3 origin,
                                  float3 direction,
                                  uint ray_index,
                                  int ray_count,
                                  int step_count,
                                  bool map_hit,
                                  bool directional,
                                  bool transmission,
                                  bool translucent,
                                  float near_clip,
                                  float3 original_P,
                                  float3 Ng,
                                  float3 N,
                                  float normal_offset,
                                  float geometry_offset)
{
  HybridShadowRayRecord record;
  record.origin = float4(origin, 1.0f);
  /* The unnormalised direction spans the exact original near-clipped interval. */
  record.direction = float4(direction, length(direction));
  record.identity = uint4(g_hybrid_shadow_light_index, ray_index, uint(ray_count), uint(step_count));
  const uint flags = (directional ? 1u : 0u) | (transmission ? 2u : 0u) | (translucent ? 4u : 0u);
  record.evaluation = uint4(map_hit ? 1u : 0u, flags, uint(light.type), 3u);
  /* Preserve observations of the native dormant world-sun entries too. This
   * magnitude is a zero-contribution diagnostic, never a substitute RGB. */
  const float color_magnitude = max(abs(light.color.x), max(abs(light.color.y), abs(light.color.z)));
  record.parameters = float4(near_clip, color_magnitude, 0.0f, 0.0f);
  record.shading_position = float4(original_P, normal_offset);
  record.geometric_normal = float4(Ng, geometry_offset);
  record.shading_normal = float4(N, 0.0f);
  record.joint_visibility = float4(0.0f);
  return record;
}
float3 hybrid_shadow_capture_record_legacy(LightData light,
                                  float3 origin,
                                  float3 direction,
                                  uint ray_index,
                                  int ray_count,
                                  int step_count,
                                  bool map_hit,
                                  bool directional,
                                  bool transmission,
                                  bool translucent,
                                  float near_clip,
                                  float3 original_P,
                                  float3 Ng,
                                  float3 N,
                                  float normal_offset,
                                  float geometry_offset)
{
  const float3 original_visibility = float3(map_hit ? 0.0f : 1.0f);
#ifdef MAT_HYBRID_RASTER
  if (!g_hybrid_raster_fragment_owned) { return original_visibility; }
#endif
  [[resource_table]] HybridShadowCapture &capture = resource_table_get(eevee::HybridShadowCapture);
  if (capture.native_shadow_capture_enabled == 0) { return original_visibility; }
  const uint index = atomicAdd(capture.native_shadow_header.count, 1u);
  if (index >= uint(capture.native_shadow_capture_capacity)) {
    if (capture.native_shadow_capture_enabled == 2) { atomicAdd(capture.native_shadow_header.replay_mismatch, 1u); }
    return original_visibility;
  }
  const HybridShadowRayRecord record = hybrid_shadow_record_inputs(light, origin, direction, ray_index, ray_count, step_count, map_hit, directional, transmission, translucent, near_clip, original_P, Ng, N, normal_offset, geometry_offset);
  if (capture.native_shadow_capture_enabled == 2) {
    const HybridShadowRayRecord expected = capture.native_shadow_records[index];
    /* Exact deterministic replay, not ordinal-only or nearby-ray matching.
     * Fail the owning request if NPR changes the native sample call sequence. */
    const bool same = all(equal(floatBitsToUint(record.origin), floatBitsToUint(expected.origin))) &&
        all(equal(floatBitsToUint(record.direction), floatBitsToUint(expected.direction))) &&
        all(equal(record.identity, expected.identity)) && all(equal(record.evaluation, expected.evaluation)) &&
        all(equal(floatBitsToUint(record.parameters), floatBitsToUint(expected.parameters))) &&
        all(equal(floatBitsToUint(record.shading_position), floatBitsToUint(expected.shading_position))) &&
        all(equal(floatBitsToUint(record.geometric_normal), floatBitsToUint(expected.geometric_normal))) &&
        all(equal(floatBitsToUint(record.shading_normal), floatBitsToUint(expected.shading_normal))) &&
        expected.joint_visibility.w == 1.0f;
    if (!same) { atomicAdd(capture.native_shadow_header.replay_mismatch, 1u); return original_visibility; }
    return expected.joint_visibility.xyz;
  }
  capture.native_shadow_records[index] = record;
  return original_visibility;
}
float3 hybrid_shadow_capture_record(LightData light,
                                  float3 origin,
                                  float3 direction,
                                  uint ray_index,
                                  int ray_count,
                                  int step_count,
                                  bool map_hit,
                                  bool directional,
                                  bool transmission,
                                  bool translucent,
                                  float near_clip,
                                  float3 original_P,
                                  float3 Ng,
                                  float3 N,
                                  float normal_offset,
                                  float geometry_offset)
{
#ifdef MAT_HYBRID_RASTER
  if (!g_hybrid_raster_fragment_owned) { return float3(map_hit ? 0.0f : 1.0f); }
#endif
#ifdef MAT_HYBRID_NODE_QUERIES
  const HybridShadowRayRecord record = hybrid_shadow_record_inputs(light, origin, direction, ray_index, ray_count, step_count, map_hit, directional, transmission, translucent, near_clip, original_P, Ng, N, normal_offset, geometry_offset);
  return hybrid_node_query_shadow(record, float3(map_hit ? 0.0f : 1.0f));
#else
  return hybrid_shadow_capture_record_legacy(light, origin, direction, ray_index, ray_count, step_count, map_hit, directional, transmission, translucent, near_clip, original_P, Ng, N, normal_offset, geometry_offset);
#endif
}
float3 hybrid_shadow_legacy_visibility(float3 joint_visibility, float original_visibility, int ray_count)
{
  [[resource_table]] HybridShadowCapture &capture = resource_table_get(eevee::HybridShadowCapture);
  return capture.native_shadow_capture_enabled == 2 ?
             joint_visibility / float(ray_count) : float3(original_visibility);
}
}  // namespace eevee
