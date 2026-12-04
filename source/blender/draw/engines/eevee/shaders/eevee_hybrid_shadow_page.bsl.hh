/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "infos/eevee_hybrid_shadow_page_infos.hh"
#include "eevee_hybrid_shadow_page_shared.hh"
#include "eevee_defines.hh"
#include "eevee_shadow_shared.hh"
#include "eevee_shadow_tilemap_lib.bsl.hh"
#include "eevee_sampling_lib.bsl.hh"
#include "eevee_reverse_z_lib.bsl.hh"
#include "draw_view.bsl.hh"
#include "gpu_shader_math_vector_reduce_lib.glsl"

namespace eevee::hybrid::shadow_page {
struct Parameters {
  [[legacy_info]] ShaderCreateInfo eevee_hybrid_shadow_page_iface_info;
  [[push_constant]] const float4x4 page_model;
  [[push_constant]] const int page_view_index;
  [[push_constant]] const int page_capture_capacity;
  [[push_constant]] const int4 page_expected_token;
  [[storage(0, read)]] const ShadowRenderView (&page_render_views)[SHADOW_VIEW_MAX];
  [[storage(1, read)]] const uint (&page_render_map)[SHADOW_RENDER_MAP_SIZE];
  [[storage(2, read_write)]] HybridShadowPageHeader &page_header;
  [[storage(3, read_write)]] HybridShadowPageFragment (&page_fragments)[];
};
struct VertexInput {
  [[attribute(0)]] float3 pos;
  [[attribute(1)]] float2 barycentric;
};
/* Verbatim native shadow geometry arithmetic. A consumer must guard these
 * bodies against eevee_surf_common before accepting a source revision. */
float3 position_vector_get(float3 view_position, ShadowRenderView view)
{
  if (view.is_directional) {
    return float3(0.0f, 0.0f, -view_position.z - view.clip_near);
  }
  return view_position;
}
float3 clip_vector_get(float3 view_position, float clip_distance_inv)
{
  if (clip_distance_inv == 0.0f) {
    return float3(2.0f);
  }
  return view_position * clip_distance_inv;
}
[[vertex]] [[clip_control]]
void capture_vert([[resource_table]] const Parameters &srt,
                  [[resource_table]] const draw::View &views,
                  [[in]] const VertexInput &vertex,
                  [[position]] float4 &position,
                  [[viewport_index]] int &viewport)
{
  const ViewMatrices view = views.get(uint(srt.page_view_index));
  const ShadowRenderView shadow = srt.page_render_views[srt.page_view_index];
  auto &interp = interface_get(eevee_hybrid_shadow_page_iface_info, page_interp);
  /* Same object -> world -> view -> projection operation order as the original
   * mesh shadow vertex shader. No CPU MVP or world-vertex reassociation. */
  interp.P = (srt.page_model * float4(vertex.pos, 1.0f)).xyz;
  interp.barycentric = vertex.barycentric;
  const float3 vP = view.point_world_to_view(interp.P);
  interp.shadow_position = position_vector_get(vP, shadow);
  interp.clip_vector = clip_vector_get(vP, shadow.clip_distance_inv);
  position = reverse_z::transform(view.point_view_to_homogenous(vP));
  viewport = int(shadow.viewport_index);
}
[[fragment]]
void capture_frag([[resource_table]] Parameters &srt,
                  [[resource_table]] const draw::View &views,
                  [[resource_table]] const Sampling &sampling,
                  [[front_facing]] const bool front_face,
                  [[frag_coord]] const float4 frag_co)
{
  auto &interp = interface_get(eevee_hybrid_shadow_page_iface_info, page_interp);
  const ViewMatrices view = views.get(uint(srt.page_view_index));
  const ShadowRenderView shadow = srt.page_render_views[srt.page_view_index];
  const float distance = length(interp.shadow_position);
  const float3 D = -view.world_incident_vector(interp.P);
  /* Preserve helper invocations until EVERY derivative has been computed. */
  const float3 dx = gpu_dfdx(interp.P), dy = gpu_dfdy(interp.P);
  const float3 ddx = gpu_dfdx(D), ddy = gpu_dfdy(D);
  const float3 origin = shadow.is_directional ? interp.P - D * distance : view.position();
  const float noise = sampling.rng_1D_get(SAMPLING_TRANSPARENCY);
  const float threshold = pcg4d(float4(interp.P, noise)).x;
  if (dot(interp.clip_vector, interp.clip_vector) < 1.0f) {
    gpu_discard_fragment(); return;
  }
  const int2 texel = int2(frag_co.xy);
  const int2 tile = texel >> SHADOW_PAGE_LOD;
  const uint page_packed = srt.page_render_map[shadow_render_page_index_get(srt.page_view_index, tile)];
  if (page_packed >= SHADOW_MAX_PAGE) { return; } /* Native out-of-bounds atlas write. */
  if (srt.page_header.abi != 1u ||
      !all(equal(srt.page_header.token, uint4(srt.page_expected_token)))) {
    atomicAdd(srt.page_header.invalid, 1u); return;
  }
  const uint index = atomicAdd(srt.page_header.count, 1u);
  if (index >= uint(srt.page_capture_capacity)) {
    atomicAdd(srt.page_header.overflow, 1u); return;
  }
  const uint3 page = shadow_page_unpack(page_packed);
  const uint2 local = uint2(texel) & uint2(SHADOW_PAGE_RES - 1);
  HybridShadowPageFragment fragment;
  fragment.position = float4(interp.P, front_face ? 1.0f : 0.0f);
  fragment.origin = float4(origin, distance);
  fragment.direction = float4(D, threshold);
  fragment.barycentric = float4(interp.barycentric, 0.0f, 0.0f);
  fragment.dPdx = float4(dx, 0.0f); fragment.dPdy = float4(dy, 0.0f);
  fragment.dDdx = float4(ddx, 0.0f); fragment.dDdy = float4(ddy, 0.0f);
  fragment.atlas_depth = uint4((page.xy << SHADOW_PAGE_LOD) | local,
                               page.z, floatBitsToUint(distance) + 2u);
  fragment.identity = uint4(uint(srt.page_view_index), uint2(texel), 1u);
  srt.page_fragments[index] = fragment;
}
struct Replay {
  [[push_constant]] const int page_response_count;
  [[push_constant]] const int4 page_expected_token;
  [[push_constant]] const bool page_debug_cost;
  [[storage(2, read_write)]] HybridShadowPageHeader &page_header;
  [[storage(3, read)]] const HybridShadowPageFragment (&page_fragments)[];
  /* Original native CY raw RGB, w=1 ONLY after full host identity authorization.
   * This is a transport buffer, not an EV material or a fitted shadow colour. */
  [[storage(4, read)]] const float4 (&page_native_transparency)[];
  [[storage(5, read_write)]] HybridShadowPageReplayStats &page_replay_stats;
  [[image(0, read_write, UINT_32)]] uimage2DArrayAtomic page_atlas_img;
};
/* Preflight has NO atlas writes. The host must finish/read this pass,
 * reject any error, and revalidate generation before authorizing commit. */
[[compute, local_size(64), texture_atomic]]
void validate_comp([[resource_table]] Replay &srt,
                   [[global_invocation_id]] const uint3 global_id)
{
  const uint index = global_id.x;
  if (index >= uint(srt.page_response_count)) { return; }
  const HybridShadowPageFragment fragment = srt.page_fragments[index];
  const float4 native_rgb = srt.page_native_transparency[index];
  const uint3 extent = uint3(imageSize(srt.page_atlas_img));
  if (srt.page_header.abi != 1u || srt.page_header.overflow != 0u ||
      srt.page_header.invalid != 0u || srt.page_header.count != uint(srt.page_response_count) ||
      !all(equal(srt.page_header.token, uint4(srt.page_expected_token))) ||
      fragment.identity.w != 1u || fragment.identity.x >= uint(SHADOW_VIEW_MAX) ||
      any(greaterThanEqual(fragment.atlas_depth.xyz, extent)) ||
      native_rgb.w != 1.0f || any(isnan(native_rgb)) || any(isinf(native_rgb))) {
    atomicAdd(srt.page_header.invalid, 1u);
  }
}
[[compute, local_size(64), texture_atomic]]
void replay_comp([[resource_table]] Replay &srt,
                 [[global_invocation_id]] const uint3 global_id)
{
  const uint index = global_id.x;
  if (index >= uint(srt.page_response_count)) { return; }
  const HybridShadowPageFragment fragment = srt.page_fragments[index];
  const float4 native_rgb = srt.page_native_transparency[index];
  if (srt.page_header.abi != 1u || srt.page_header.overflow != 0u ||
      srt.page_header.invalid != 0u || srt.page_header.count != uint(srt.page_response_count) ||
      !all(equal(srt.page_header.token, uint4(srt.page_expected_token))) ||
      fragment.identity.w != 1u || native_rgb.w != 1.0f) {
    atomicAdd(srt.page_header.invalid, 1u); return;
  }
  /* EXACT original Source coverage comparison, never EV-map * CY-RGB. */
  if (average(native_rgb.xyz) > fragment.direction.w) {
    atomicAdd(srt.page_replay_stats.transparent_discards, 1u); return;
  }
  atomicAdd(srt.page_replay_stats.depth_writes, 1u);
  const int3 texel = int3(fragment.atlas_depth.xyz);
  if (srt.page_debug_cost) {
    imageAtomicAdd(srt.page_atlas_img, texel, 1u);
    atomicAdd(srt.page_replay_stats.depth_changed, 1u);
  }
  else {
    const uint previous = imageAtomicMin(srt.page_atlas_img, texel, fragment.atlas_depth.w);
    if (previous > fragment.atlas_depth.w) {
      atomicAdd(srt.page_replay_stats.depth_changed, 1u);
    }
  }
}
PipelineGraphic capture(capture_vert, capture_frag);
PipelineCompute validate(validate_comp);
PipelineCompute replay(replay_comp);
} // namespace eevee::hybrid::shadow_page
