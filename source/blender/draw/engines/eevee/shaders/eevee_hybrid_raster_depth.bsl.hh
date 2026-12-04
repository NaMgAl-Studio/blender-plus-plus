/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
/* Depth and deferred roots must not include each other, even conditionally. */
#include "eevee_surf_depth.bsl.hh"
#include "eevee_hybrid_raster.bsl.hh"
namespace eevee {
[[fragment]]
void surf_depth_query([[resource_table]] const HybridRaster &context,
                      [[resource_table]] PipelineConstants &pipe,
                      [[resource_table]] SurfaceDepth & /*srt*/,
                      [[resource_table]] const Uniform &uni,
                      [[resource_table]] const Sampling &sampling,
                      [[resource_table]] const UtilityTexture & /*util_tx*/,
                      [[resource_table]] const draw::View &views,
                      [[frag_coord]] const float4 /*frag_co*/,
                      [[out]] SurfaceDepthFragOut<false> &frag_out,
                      [[front_facing]] const bool front_face)
{
  hybrid_raster_globals(context);
  if (surf_depth_discard_context(pipe,uni,sampling,views,front_face,context.raster_path.y)) {
    gpu_discard_fragment(); return;
  }
  surf_depth_original_geometry(uni,frag_out.normal,frag_out.object_id);
}
[[fragment]]
void surf_depth_source_query([[resource_table]] const HybridRaster &context,
                             [[resource_table]] PipelineConstants &pipe,
                             [[resource_table]] SurfaceDepth & /*srt*/,
                             [[resource_table]] const SourceDepthParameters &source,
                             [[resource_table]] const Uniform &uni,
                             [[resource_table]] const Sampling &sampling,
                             [[resource_table]] const UtilityTexture & /*util_tx*/,
                             [[resource_table]] const draw::View &views,
                             [[frag_coord]] const float4 /*frag_co*/,
                             [[out]] SourceDepthFragOut &frag_out,
                             [[front_facing]] const bool front_face)
{
  hybrid_raster_globals(context);
  if (surf_depth_discard_context(pipe,uni,sampling,views,front_face,context.raster_path.y)) {
    gpu_discard_fragment(); return;
  }
  surf_depth_original_geometry(uni,frag_out.normal,frag_out.object_id);
  frag_out.primitive_key = uint2(uint(source.source_material_slot),uint(gl_PrimitiveID)+1u);
}
} // namespace eevee
