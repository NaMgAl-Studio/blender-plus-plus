/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "infos/eevee_geom_infos.hh"
#include "gpu_shader_hybrid_node_context_lib.glsl"
namespace eevee {
struct HybridQuery {
  [[legacy_info]] ShaderCreateInfo eevee_geom_iface_info;
  [[push_constant]] const float4 query_position;
  [[push_constant]] const float4 query_normal;
  [[push_constant]] const float4 query_geometric_normal;
  [[push_constant]] const float4 query_barycentrics;
  [[push_constant]] const float4 query_path;
  [[push_constant]] const float4 query_screen;
  /* material profile, real renderer-neutral visibility, flags, context ABI1. */
  /* draw::Pass uploads signed integer vectors; these nonnegative bit fields
   * must use that matching type, not an unsupported uvec4 uniform upload. */
  [[push_constant]] const int4 query_node_flags;
  [[push_constant]] const float4 query_bounces;
  [[push_constant]] const float4 query_bounces_extra;
};
struct HybridQueryVertexInput {
  [[attribute(0)]] float3 pos;
  [[attribute(1)]] float3 nor;
};
}  // namespace eevee
