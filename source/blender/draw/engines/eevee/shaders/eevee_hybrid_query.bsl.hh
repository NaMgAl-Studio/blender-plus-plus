/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "infos/eevee_geom_infos.hh"
#include "infos/eevee_nodetree_infos.hh"
FRAGMENT_SHADER_CREATE_INFO(eevee_nodetree)
#include "eevee_hybrid_query_shared.bsl.hh"
#include "eevee_hybrid_shadow.bsl.hh"
#include "eevee_hybrid_raycast.bsl.hh"
#include "draw_model.bsl.hh"
#include "draw_view.bsl.hh"
#ifdef MAT_HYBRID_SOURCE_VIEW
#  include "draw_intersect_lib.glsl"
#endif
#include "eevee_forward_lib.bsl.hh"
#include "eevee_sampling_lib.bsl.hh"
#include "eevee_nodetree_frag_lib.glsl"
#include "eevee_pipeline.bsl.hh"
#include "eevee_uniform.bsl.hh"
#include "gpu_shader_math_vector_safe_lib.glsl"
#include "gpu_shader_math_vector_reduce_lib.glsl"

/* The local variant never advertises lighting support. The lit variant calls
 * the original forward evaluator, including each nested Shader to RGB closure. */
Thickness g_thickness_hybrid;
float4 closure_to_rgba_hybrid_query(Closure /*cl*/)
{
#ifdef MAT_HYBRID_LIGHTING
  [[resource_table]] const draw::View &views = resource_table_get(draw::View);
  [[resource_table]] const eevee::HybridQuery &query = resource_table_get(eevee::HybridQuery);
  [[resource_table]] const eevee::Sampling &sampling = resource_table_get(eevee::Sampling);
  [[resource_table]] const UtilityTexture &util_tx = resource_table_get(UtilityTexture);
  auto &interp_flat = interface_get(eevee_geom_iface_info, interp_flat);
  const draw::ID id{interp_flat.resource_id_raw};
  float3 radiance, transmittance;
  eevee::forward_lighting_eval(views.get(0), id.resource_id<1>(), g_thickness_hybrid,
                              query.query_screen.xy, radiance, transmittance);
  const float noise = util_tx.fetch(query.query_screen.xy, UTIL_BLUE_NOISE_LAYER).r;
  closure_weights_reset(fract(noise + sampling.rng_1D_get(SAMPLING_CLOSURE)));
  return float4(radiance, saturate(1.0f - average(transmittance)));
#else
  float4 value = float4(g_emission, saturate(1.0f - average(g_transmittance)));
  closure_weights_reset(0.0f);
  return value;
#endif
}
namespace eevee {
struct HybridQueryFragmentOutput {
  [[frag_color(0)]] float4 response;
  [[frag_color(1)]] float4 radiance;
};
[[fragment]] void hybrid_query_fragment([[resource_table]] const HybridQuery &query,
    [[resource_table]] const PipelineConstants & /*pipeline*/,
                                        [[resource_table]] const draw::View &views,
                                        [[out]] HybridQueryFragmentOutput &frag_out)
{
  /* The actual hit and path, not a main-camera cached pixel. */
  g_hybrid_node_flags = uint4(query.query_node_flags);
  g_hybrid_node_bounces = query.query_bounces;
  g_hybrid_node_bounces_extra = query.query_bounces_extra;
  g_data.P = query.query_position.xyz;
  g_data.N = g_data.Ni = query.query_normal.xyz;
  g_data.Ng = query.query_geometric_normal.xyz;
  g_data.ray_type = uint(query.query_path.x);
  g_data.ray_depth = query.query_path.y;
  /* Dynamic material node functions use this same real query-view resource.
   * Declare it at the BSL entry: generated nodetree calls are not a static
   * create-info dependency and otherwise view buffers can remain absent. */
  g_data.ray_length = distance(g_data.P, views.get(view_id_get()).position());
  g_data.barycentric_coords = query.query_barycentrics.xy;
  g_data.barycentric_dists = float3(0.0f);
  g_data.is_strand = false;
  g_data.hair_diameter = 0.0f;
  g_data.hair_strand_id = 0;
  nodetree_surface(query.query_path.w);
  frag_out.response = float4(g_transmittance, saturate(1.0f - average(g_transmittance)));
  frag_out.radiance = float4(g_emission, 1.0f);
}
struct HybridQueryLightingOutput {
  [[frag_color(0)]] float4 response;
  [[frag_color(1)]] float4 radiance;
  [[frag_color(2)]] float4 native_forward_storage;
};
[[fragment]] void hybrid_query_lighting_fragment(
    [[resource_table]] const HybridQuery &query,
    [[resource_table]] const PipelineConstants & /*pipeline*/,
    [[resource_table]] HybridShadowCapture & /*shadow_capture*/,
    [[resource_table]] LightEvalIterator & /*lights*/,
    [[resource_table]] LightprobeRenderData & /*lightprobes*/,
    [[resource_table]] LightprobePlaneRenderData & /*lightprobe_planes*/,
    [[resource_table]] const draw::View &views,
    [[resource_table]] const draw::Model & /*models*/,
    [[resource_table]] const draw::Infos & /*infos*/,
    [[resource_table]] const Uniform & /*uni*/,
    [[resource_table]] const Sampling &sampling,
    [[resource_table]] const UtilityTexture &util_tx,
    [[out]] HybridQueryLightingOutput &lighting_out)
{
  /* The actual hit and path, not a main-camera cached pixel. */
  g_hybrid_node_flags = uint4(query.query_node_flags);
  g_hybrid_node_bounces = query.query_bounces;
  g_hybrid_node_bounces_extra = query.query_bounces_extra;
  g_data.P = query.query_position.xyz;
  g_data.N = g_data.Ni = query.query_normal.xyz;
  g_data.Ng = query.query_geometric_normal.xyz;
  g_data.ray_type = uint(query.query_path.x);
  g_data.ray_depth = query.query_path.y;
  /* Dynamic material node functions use this same real query-view resource.
   * Declare it at the BSL entry: generated nodetree calls are not a static
   * create-info dependency and otherwise view buffers can remain absent. */
  g_data.ray_length = distance(g_data.P, views.get(view_id_get()).position());
  g_data.barycentric_coords = query.query_barycentrics.xy;
  g_data.barycentric_dists = float3(0.0f);
  g_data.is_strand = false;
  g_data.hair_diameter = 0.0f;
  g_data.hair_strand_id = 0;
  g_thickness_hybrid = Thickness::from(nodetree_thickness(), thickness_mode);
  const float noise = util_tx.fetch(query.query_screen.xy, UTIL_BLUE_NOISE_LAYER).r;
  const float closure_rand = fract(noise + sampling.rng_1D_get(SAMPLING_CLOSURE));
  nodetree_surface(closure_rand);
  lighting_out.response = float4(g_transmittance, saturate(1.0f - average(g_transmittance)));
  auto &interp_flat = interface_get(eevee_geom_iface_info, interp_flat);
  const draw::ID id{interp_flat.resource_id_raw};
  float3 radiance, transmittance;
  forward_lighting_eval(views.get(0), id.resource_id<1>(), g_thickness_hybrid,
                        query.query_screen.xy, radiance, transmittance);
  lighting_out.radiance = float4(radiance, 1.0f);
  /* Match original RenderBuffers::color_format without quantizing transport. */
  lighting_out.native_forward_storage = lighting_out.radiance;
}
[[fragment]] void hybrid_query_nodes_fragment([[resource_table]] const HybridQuery &query,
    [[resource_table]] const PipelineConstants & /*pipeline*/,
                                        [[resource_table]] HybridNodeQueryCapture & /*node_capture*/,
                                        [[resource_table]] const draw::View &views,
                                        [[out]] HybridQueryFragmentOutput &frag_out)
{
  /* The actual hit and path, not a main-camera cached pixel. */
  g_hybrid_node_flags = uint4(query.query_node_flags);
  g_hybrid_node_bounces = query.query_bounces;
  g_hybrid_node_bounces_extra = query.query_bounces_extra;
  g_data.P = query.query_position.xyz;
  g_data.N = g_data.Ni = query.query_normal.xyz;
  g_data.Ng = query.query_geometric_normal.xyz;
  g_data.ray_type = uint(query.query_path.x);
  g_data.ray_depth = query.query_path.y;
  /* Dynamic material node functions use this same real query-view resource.
   * Declare it at the BSL entry: generated nodetree calls are not a static
   * create-info dependency and otherwise view buffers can remain absent. */
  g_data.ray_length = distance(g_data.P, views.get(view_id_get()).position());
  g_data.barycentric_coords = query.query_barycentrics.xy;
  g_data.barycentric_dists = float3(0.0f);
  g_data.is_strand = false;
  g_data.hair_diameter = 0.0f;
  g_data.hair_strand_id = 0;
  nodetree_surface(query.query_path.w);
  frag_out.response = float4(g_transmittance, saturate(1.0f - average(g_transmittance)));
  frag_out.radiance = float4(g_emission, 1.0f);
}
[[fragment]] void hybrid_query_source_fragment([[resource_table]] const HybridQuery &query,
    [[resource_table]] const PipelineConstants & /*pipeline*/,
                                        [[resource_table]] HybridNodeQueryCapture & /*node_capture*/,
                                        [[resource_table]] const Uniform & /*uniforms*/,
                                        [[resource_table]] const Sampling & /*sampling*/,
                                        [[resource_table]] const UtilityTexture & /*utility*/,
                                        [[resource_table]] const draw::View &views,
                                        [[out]] HybridQueryFragmentOutput &frag_out)
{
  /* The actual hit and path, not a main-camera cached pixel. */
  g_hybrid_node_flags = uint4(query.query_node_flags);
  g_hybrid_node_bounces = query.query_bounces;
  g_hybrid_node_bounces_extra = query.query_bounces_extra;
  g_data.P = query.query_position.xyz;
  g_data.N = g_data.Ni = query.query_normal.xyz;
  g_data.Ng = query.query_geometric_normal.xyz;
  g_data.ray_type = uint(query.query_path.x);
  g_data.ray_depth = query.query_path.y;
  /* Dynamic material node functions use this same real query-view resource.
   * Declare it at the BSL entry: generated nodetree calls are not a static
   * create-info dependency and otherwise view buffers can remain absent. */
  g_data.ray_length = distance(g_data.P, views.get(view_id_get()).position());
  g_data.barycentric_coords = query.query_barycentrics.xy;
  g_data.barycentric_dists = float3(0.0f);
  g_data.is_strand = false;
  g_data.hair_diameter = 0.0f;
  g_data.hair_strand_id = 0;
  nodetree_surface(query.query_path.w);
  frag_out.response = float4(g_transmittance, saturate(1.0f - average(g_transmittance)));
  frag_out.radiance = float4(g_emission, 1.0f);
}
[[fragment]] void hybrid_query_nodes_lighting_fragment(
    [[resource_table]] const HybridQuery &query,
    [[resource_table]] const PipelineConstants & /*pipeline*/,
    [[resource_table]] HybridNodeQueryCapture & /*node_capture*/,
    [[resource_table]] LightEvalIterator & /*lights*/,
    [[resource_table]] LightprobeRenderData & /*lightprobes*/,
    [[resource_table]] LightprobePlaneRenderData & /*lightprobe_planes*/,
    [[resource_table]] const draw::View &views,
    [[resource_table]] const draw::Model & /*models*/,
    [[resource_table]] const draw::Infos & /*infos*/,
    [[resource_table]] const Uniform & /*uni*/,
    [[resource_table]] const Sampling &sampling,
    [[resource_table]] const UtilityTexture &util_tx,
    [[out]] HybridQueryLightingOutput &lighting_out)
{
  /* The actual hit and path, not a main-camera cached pixel. */
  g_hybrid_node_flags = uint4(query.query_node_flags);
  g_hybrid_node_bounces = query.query_bounces;
  g_hybrid_node_bounces_extra = query.query_bounces_extra;
  g_data.P = query.query_position.xyz;
  g_data.N = g_data.Ni = query.query_normal.xyz;
  g_data.Ng = query.query_geometric_normal.xyz;
  g_data.ray_type = uint(query.query_path.x);
  g_data.ray_depth = query.query_path.y;
  /* Dynamic material node functions use this same real query-view resource.
   * Declare it at the BSL entry: generated nodetree calls are not a static
   * create-info dependency and otherwise view buffers can remain absent. */
  g_data.ray_length = distance(g_data.P, views.get(view_id_get()).position());
  g_data.barycentric_coords = query.query_barycentrics.xy;
  g_data.barycentric_dists = float3(0.0f);
  g_data.is_strand = false;
  g_data.hair_diameter = 0.0f;
  g_data.hair_strand_id = 0;
  g_thickness_hybrid = Thickness::from(nodetree_thickness(), thickness_mode);
  const float noise = util_tx.fetch(query.query_screen.xy, UTIL_BLUE_NOISE_LAYER).r;
  const float closure_rand = fract(noise + sampling.rng_1D_get(SAMPLING_CLOSURE));
  nodetree_surface(closure_rand);
  lighting_out.response = float4(g_transmittance, saturate(1.0f - average(g_transmittance)));
  auto &interp_flat = interface_get(eevee_geom_iface_info, interp_flat);
  const draw::ID id{interp_flat.resource_id_raw};
  float3 radiance, transmittance;
  forward_lighting_eval(views.get(0), id.resource_id<1>(), g_thickness_hybrid,
                        query.query_screen.xy, radiance, transmittance);
  lighting_out.radiance = float4(radiance, 1.0f);
  /* Match original RenderBuffers::color_format without quantizing transport. */
  lighting_out.native_forward_storage = lighting_out.radiance;
}
}  // namespace eevee
