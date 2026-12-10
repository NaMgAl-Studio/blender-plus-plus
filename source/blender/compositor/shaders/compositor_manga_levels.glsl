/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Adapted from ashukae/ComfyUI-MangaScreen (MIT License): MangaLevels. */

#include "infos/compositor_manga_levels_infos.hh"

COMPUTE_SHADER_CREATE_INFO(compositor_manga_levels)

#include "gpu_shader_compositor_texture_utilities.glsl"

void main()
{
  int2 texel = int2(gl_GlobalInvocationID.xy);
  int2 size = texture_size(input_tx);
  if (texel.x >= size.x || texel.y >= size.y) {
    return;
  }

  float4 src = texture_load(input_tx, texel);
  float y = max(dot(src.rgb, float3(0.299f, 0.587f, 0.114f)), 0.0f);
  if (hdr_rolloff != 0) {
    y = y / (1.0f + y);
  }
  float denom = max(highlight_cutoff - shadow_cutoff, 1e-3f);
  float normed = clamp((y - shadow_cutoff) / denom, 0.0f, 1.0f);
  float out_v = pow(normed, 1.0f / max(gamma_val, 0.1f));
  imageStore(output_img, texel, float4(out_v, out_v, out_v, src.a));
}
