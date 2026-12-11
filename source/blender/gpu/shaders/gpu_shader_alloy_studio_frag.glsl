/* SPDX-FileCopyrightText: 2026 NaMgAl Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include "infos/gpu_shader_alloy_studio_infos.hh"

FRAGMENT_SHADER_CREATE_INFO(gpu_shader_alloy_studio)

#include "gpu_shader_colorspace_lib.glsl"

void main()
{
  float4 rgba = vertex_color * texture(atlas, atlas_uv);
  if (rgba.a > 0.0f) {
    frag_color = blender_srgb_to_framebuffer_space(float4(rgba.rgb / rgba.a, rgba.a));
    frag_color.rgb *= rgba.a;
  }
  else {
    frag_color = blender_srgb_to_framebuffer_space(rgba);
  }
}
