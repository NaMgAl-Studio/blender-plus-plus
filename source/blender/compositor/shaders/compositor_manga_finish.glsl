/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Adapted from ashukae/ComfyUI-MangaScreen (MIT License): MangaFinish. */

#include "infos/compositor_manga_finish_infos.hh"

COMPUTE_SHADER_CREATE_INFO(compositor_manga_finish)

#include "gpu_shader_compositor_texture_utilities.glsl"

float manga_luma(float3 rgb)
{
  float y = max(dot(rgb, float3(0.299f, 0.587f, 0.114f)), 0.0f);
  if (auto_tone_levels != 0) {
    float soft = y / (1.0f + y);
    float normed = clamp((soft - 0.2f) / 0.5f, 0.0f, 1.0f);
    return pow(normed, 1.0f / 1.3f);
  }
  return clamp(y, 0.0f, 1.0f);
}

void main()
{
  int2 texel = int2(gl_GlobalInvocationID.xy);
  int2 size = texture_size(input_tx);
  if (texel.x >= size.x || texel.y >= size.y) {
    return;
  }

  float4 src = texture_load(input_tx, texel);
  float L = manga_luma(src.rgb);

  float sum_local = 0.0f;
  float sum_sq = 0.0f;
  for (int dy = -2; dy <= 2; dy++) {
    for (int dx = -2; dx <= 2; dx++) {
      float nl = manga_luma(texture_load(input_tx, texel + int2(dx, dy)).rgb);
      sum_local += nl;
      sum_sq += nl * nl;
    }
  }
  float V = sum_local / 25.0f;
  float std_v = sqrt(max(sum_sq / 25.0f - V * V, 0.0f));

  bool solid = V < 0.22f;
  bool stroke = (L < V - 0.07f) && (L < 0.65f);
  float pen = has_ink_lines != 0 ? texture_load(pen_tx, texel).r : 0.0f;
  if (has_ink_lines != 0 && pen > ink_threshold) {
    stroke = true;
  }

  float split = 0.5f * (highlight_cutoff + shadow_cutoff);
  float cover = 0.0f;
  int level = 0;
  if (V <= shadow_cutoff) {
    level = 3;
    cover = 1.0f;
  }
  else if (V <= split) {
    level = 2;
    cover = dark_screentone;
  }
  else if (V <= highlight_cutoff) {
    level = 1;
    cover = light_screentone;
  }

  if (tone_contrast > 0.0f && level > 0 && level < 3) {
    float a = clamp((std_v - 0.03f) / 0.05f, 0.0f, 1.0f) * tone_contrast;
    float ramp = clamp((highlight_cutoff - V) / max(highlight_cutoff - shadow_cutoff, 1e-3f),
                       0.0f,
                       1.0f);
    cover = mix(cover, ramp, a);
  }

  float pitch = max(float(size.x) / max(halftone_frequency, 1.0f), 1.0f);
  const float cos45 = 0.70710678f;
  const float sin45 = 0.70710678f;
  const float two_pi = 6.2831853f;
  float hits = 0.0f;
  for (int sy = 0; sy < 3; sy++) {
    for (int sx = 0; sx < 3; sx++) {
      float px = float(texel.x) + (float(sx) + 0.5f) / 3.0f;
      float py = float(texel.y) + (float(sy) + 0.5f) / 3.0f;
      float u = (px * cos45 + py * sin45) / pitch;
      float v = (-px * sin45 + py * cos45) / pitch;
      float spot = 1.0f - (cos(two_pi * u) + cos(two_pi * v) + 2.0f) * 0.25f;
      if (spot < cover) {
        hits += 1.0f;
      }
    }
  }
  bool dot_ink = (hits / 9.0f) > 0.5f;
  bool page_ink = dot_ink || solid || stroke;

  if (white_highlights > 0.0f && level == 3) {
    bool cut = has_ink_lines != 0 ? (pen > (1.0f - white_highlights)) : stroke;
    if (cut) {
      page_ink = false;
    }
  }

  float out_val = page_ink ? 0.0f : 1.0f;
  imageStore(output_img, texel, float4(out_val, out_val, out_val, src.a));
}
