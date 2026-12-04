/* SPDX-FileCopyrightText: 2019-2022 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#ifdef MAT_HYBRID_QUERY
#  include "gpu_shader_hybrid_node_context_lib.glsl"
#endif

[[node]]
void node_light_path(float &is_camera_ray,
                     float &is_shadow_ray,
                     float &is_diffuse_ray,
                     float &is_glossy_ray,
                     float &is_singular_ray,
                     float &is_reflection_ray,
                     float &is_transmission_ray,
                     float &is_volume_scatter_ray,
                     float &ray_length,
                     float &ray_depth,
                     float &diffuse_depth,
                     float &glossy_depth,
                     float &transparent_depth,
                     float &transmission_depth,
                     float &path_depth)
{
#ifdef MAT_HYBRID_QUERY
  if (g_hybrid_node_flags.x == 1u) {
    const uint visibility = g_hybrid_node_flags.y;
    const uint flags = g_hybrid_node_flags.z;
    is_camera_ray = float((visibility & 1u) != 0u);
    is_transmission_ray = float((visibility & 2u) != 0u);
    is_diffuse_ray = float((visibility & 4u) != 0u);
    is_glossy_ray = float((visibility & 8u) != 0u);
    is_volume_scatter_ray = float((visibility & 16u) != 0u);
    is_shadow_ray = float((visibility & 32u) != 0u);
    is_reflection_ray = float((flags & 1u) != 0u);
    is_singular_ray = float((flags & 2u) != 0u);
    /* Native Cycles counts a shadow/emission evaluation one event further. */
    ray_depth = g_hybrid_node_bounces.x + float(is_shadow_ray != 0.0f || (flags & 8u) != 0u);
    transparent_depth = g_hybrid_node_bounces.y;
    diffuse_depth = g_hybrid_node_bounces.z;
    glossy_depth = g_hybrid_node_bounces.w;
    transmission_depth = g_hybrid_node_bounces_extra.x;
    path_depth = g_hybrid_node_bounces_extra.z; /* Original socket is Portal Depth. */
#  ifdef MAT_HYBRID_FORWARD_QUERY
    ray_length = g_hybrid_forward_ray_length;
#  else
    ray_length = g_data.ray_length;
#  endif
    return;
  }
#endif
  /* Supported. */
  is_camera_ray = float(g_data.ray_type == RAY_TYPE_CAMERA);
  is_shadow_ray = float(g_data.ray_type == RAY_TYPE_SHADOW);
  is_diffuse_ray = float(g_data.ray_type == RAY_TYPE_DIFFUSE);
  is_glossy_ray = float(g_data.ray_type == RAY_TYPE_GLOSSY);
  /* Kind of supported. */
  is_singular_ray = is_glossy_ray;
  is_reflection_ray = is_glossy_ray;
  is_transmission_ray = is_glossy_ray;
  ray_depth = g_data.ray_depth;
  diffuse_depth = (is_diffuse_ray == 1.0f) ? g_data.ray_depth : 0.0f;
  glossy_depth = (is_glossy_ray == 1.0f) ? g_data.ray_depth : 0.0f;
  transmission_depth = (is_transmission_ray == 1.0f) ? glossy_depth : 0.0f;
  ray_length = g_data.ray_length;
  /* Not supported. */
  transparent_depth = 0.0f;
  is_volume_scatter_ray = 0.0f;
  path_depth = 0.0f;
}
