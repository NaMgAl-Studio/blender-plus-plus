/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "gpu_shader_hybrid_node_context_lib.glsl"
namespace eevee {
struct HybridRaster {
  [[push_constant]] const int raster_node_semantics;
  [[push_constant]] const int4 raster_node_flags;
  [[push_constant]] const float4 raster_bounces;
  [[push_constant]] const float4 raster_bounces_extra;
  [[push_constant]] const float4 raster_path;
};
void hybrid_raster_globals([[resource_table]] const HybridRaster &context)
{
  g_hybrid_node_flags = uint4(context.raster_node_flags);
  g_hybrid_node_flags.x = uint(context.raster_node_semantics);
  g_hybrid_node_bounces = context.raster_bounces;
  g_hybrid_node_bounces_extra = context.raster_bounces_extra;
}
/* A VSM invocation is a SHADOW evaluation, never the camera/glossy flags
 * of the parent whose state is waiting. Retain that parent's exact depths;
 * node_light_path adds the native shadow-event increment to Ray Depth.
 * This is also called by shadow vertex init_globals before displacement. */
void hybrid_raster_shadow_globals()
{
  [[resource_table]] const HybridRaster &context = resource_table_get(eevee::HybridRaster);
  hybrid_raster_globals(context);
  g_hybrid_node_flags.y = 32u; /* HYBRID_NODE_SHADOW. */
  g_hybrid_node_flags.z = 0u;  /* PATH_RAY_FLAG_NONE for this shadow event. */
}
} // namespace eevee
