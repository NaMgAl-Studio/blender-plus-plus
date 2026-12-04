/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
/* Keep only one runtime-generated nodetree dependency in this shader root. */
#include "eevee_surf_deferred.bsl.hh"
#include "eevee_hybrid_raster.bsl.hh"
namespace eevee {
/* Only the query deferred variant samples these immutable prepass attachments.
 * Ordinary EV, prepass writes, original SSS setup16/convolve and quantization
 * are unchanged. Sampler slots are reserved before material allocation. */
struct HybridRasterVisibility {
  [[sampler(20)]] usampler2D raster_object_id_tx;
  [[sampler(21)]] usampler2D raster_primitive_key_tx;
  [[push_constant]] const int raster_material_slot;
};
[[fragment]] [[early_fragment_tests]]
void surf_deferred_query([[resource_table]] const HybridRaster &context,
                        [[resource_table]] const HybridRasterVisibility &visibility,
                        [[resource_table]] PipelineConstants &pipe,
                        [[resource_table]] SurfaceDeferred &srt,
                        [[resource_table]] gbuffer::PackParameters &gbuf_params,
                        [[resource_table]] RenderPassOutput &render_passes,
                        [[resource_table]] CryptomatteOutput &cryptomatte,
                        [[resource_table]] const draw::Infos &infos,
                        [[resource_table]] const draw::View &views,
                        [[resource_table]] const Uniform &uni,
                        [[resource_table]] const Sampling &sampling,
                        [[resource_table]] const UtilityTexture &util_tx,
                        [[frag_coord]] const float4 frag_co,
                        [[out]] DeferredFragOut &frag_out,
                        [[front_facing]] const bool front_face)
{
  auto &interp_flat = interface_get(eevee_geom_iface_info, interp_flat);
  const draw::ID id{interp_flat.resource_id_raw};
  const uint raster_object = id.resource_id<1>();
  const int2 texel = int2(frag_co.xy);
  const uint covered_object = texelFetch(visibility.raster_object_id_tx,texel,0).r;
  const uint2 covered_primitive = texelFetch(visibility.raster_primitive_key_tx,texel,0).rg;
  /* Do not discard before init_globals/displacement/material/thickness:
   * derivatives need the original complete pixel quad, including non-owners.
   * All three exact covered-key tests still authorize the final commit. */
  g_hybrid_raster_fragment_owned = covered_object == raster_object &&
      covered_primitive.x == uint(visibility.raster_material_slot) &&
      covered_primitive.y == uint(gl_PrimitiveID) + 1u;
  hybrid_raster_globals(context);
  surf_deferred_original(pipe,srt,gbuf_params,render_passes,cryptomatte,infos,views,uni,
                         sampling,util_tx,frag_co,frag_out.radiance,frag_out.gbuf_header,frag_out.gbuf_normal,
                         frag_out.gbuf_closure1,frag_out.gbuf_closure2,front_face,context.raster_path.y);
}
} // namespace eevee
