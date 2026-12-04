/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "eevee_surf_forward.bsl.hh"
#include "eevee_hybrid_raster.bsl.hh"
#include "eevee_hybrid_shadow.bsl.hh"
namespace eevee {
struct HybridForwardParameters {
  [[push_constant]] const int4 forward_expected_key;
  [[push_constant]] const int2 forward_pixel;
};
struct HybridForwardFragOut {
  [[frag_color(0)]] float4 response;
  [[frag_color(1)]] float4 radiance;
  [[frag_color(2)]] float4 native_forward_storage;
  [[frag_color(3)]] uint4 primitive_key;
};
[[fragment]] [[early_fragment_tests]]
void surf_forward_query([[resource_table]] PipelineConstants &pipe,
    [[resource_table]] SurfaceForward &srt,
    [[resource_table]] LightEvalIterator &lights,
    [[resource_table]] LightprobeRenderData &lightprobes,
    [[resource_table]] LightprobePlaneRenderData &lightprobe_planes,
    [[resource_table]] const draw::View &views,
    [[resource_table]] const draw::Model &models,
    [[resource_table]] const draw::Infos &infos,
    [[resource_table]] const UnifiedVolumeData &volumes,
    [[resource_table]] const Uniform &uni,
    [[resource_table]] const Sampling &sampling,
    [[resource_table]] const UtilityTexture &util_tx,
    [[resource_table]] const HybridRaster &context,
    [[resource_table]] const HybridForwardParameters &forward,
    [[resource_table]] HybridShadowCapture & /*shadow_capture*/,
    [[frag_coord]] const float4 frag_co,
    [[out]] HybridForwardFragOut &frag_out,
    [[front_facing]] const bool front_face)
{
  auto &interp_flat = interface_get(eevee_geom_iface_info, interp_flat);
  const draw::ID id{interp_flat.resource_id_raw};
  const uint4 actual_key = uint4(id.resource_id<1>(), uint(forward.forward_expected_key.y),
                                 uint(gl_PrimitiveID) + 1u, 1u);
  g_hybrid_raster_fragment_owned = all(equal(actual_key,uint4(forward.forward_expected_key))) &&
      all(equal(int2(frag_co.xy),forward.forward_pixel));
  hybrid_raster_globals(context);
  g_hybrid_forward_ray_length = context.raster_path.z;
  float4 r,g,b,a;
  float3 radiance, transmittance;
  /* Complete original derivative quad/material/lighting execution. No copied
   * hit attributes, reference data, synthetic primitive or substitute closure. */
  surf_forward_original(pipe,srt,lights,lightprobes,lightprobe_planes,views,models,infos,
      volumes,uni,sampling,util_tx,frag_co,r,g,b,a,front_face,context.raster_path.y,
      radiance,transmittance);
  if (!g_hybrid_raster_fragment_owned) { gpu_discard_fragment(); return; }
  frag_out.response = float4(transmittance,saturate(1.0f-average(transmittance)));
  frag_out.radiance = float4(radiance,1.0f);
  frag_out.native_forward_storage = frag_out.radiance;
  frag_out.primitive_key = actual_key;
}
} // namespace eevee
