/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Adapted from ashukae/ComfyUI-MangaScreen (MIT License): MangaPanel. */

#include "infos/compositor_manga_panel_infos.hh"

COMPUTE_SHADER_CREATE_INFO(compositor_manga_panel)

#include "gpu_shader_compositor_texture_utilities.glsl"

float hash21(int2 p)
{
  uint n = uint(p.x) * 1597334673u ^ uint(p.y) * 3812015801u;
  n = (n ^ (n >> 13)) * 1274126177u;
  return float(n & 0x00ffffffu) / float(0x01000000u);
}

void main()
{
  int2 texel = int2(gl_GlobalInvocationID.xy);
  int2 size = texture_size(input_tx);
  if (texel.x >= size.x || texel.y >= size.y) {
    return;
  }

  float3 paper_rgb = float3(1.0f, 1.0f, 1.0f);
  float fibre = 0.0f;
  if (paper_mode == 1) {
    /* Warm off-white */
    paper_rgb = float3(251.0f, 250.0f, 247.0f) / 255.0f;
    fibre = 1.5f / 255.0f;
  }
  else if (paper_mode == 2) {
    /* Newsprint / cream */
    paper_rgb = float3(246.0f, 243.0f, 236.0f) / 255.0f;
    fibre = 3.0f / 255.0f;
  }

  float3 base = paper_rgb + fibre * (hash21(texel) - 0.5f) * 2.0f;

  int cw = size.x;
  int ch = size.y;
  if (target_aspect > 0.0f) {
    float cur_aspect = float(size.x) / max(float(size.y), 1.0f);
    if (cur_aspect <= target_aspect) {
      cw = size.x;
      ch = max(int(round(float(size.x) / target_aspect)), 1);
    }
    else {
      ch = size.y;
      cw = max(int(round(float(size.y) * target_aspect)), 1);
    }
    cw = min(cw, size.x);
    ch = min(ch, size.y);
  }

  int x0 = int(round(float(size.x - cw) * clamp(crop_x, 0.0f, 1.0f)));
  int y0 = int(round(float(size.y - ch) * clamp(crop_y, 0.0f, 1.0f)));

  bool in_margin = (texel.x < margin_px || texel.x >= size.x - margin_px ||
                    texel.y < margin_px || texel.y >= size.y - margin_px);

  float ink = 0.0f;
  float alpha = 1.0f;
  if (!in_margin) {
    int inner_w = max(size.x - 2 * margin_px, 1);
    int inner_h = max(size.y - 2 * margin_px, 1);
    int ix = texel.x - margin_px;
    int iy = texel.y - margin_px;
    bool on_border = border_px > 0 && (ix < border_px || ix >= inner_w - border_px ||
                                       iy < border_px || iy >= inner_h - border_px);
    if (on_border) {
      ink = 1.0f;
    }
    else {
      int sx = x0 + int((float(ix) + 0.5f) * float(cw) / float(inner_w));
      int sy = y0 + int((float(iy) + 0.5f) * float(ch) / float(inner_h));
      float4 src = texture_load(input_tx, int2(clamp(sx, 0, size.x - 1), clamp(sy, 0, size.y - 1)));
      float luma = dot(src.rgb, float3(0.299f, 0.587f, 0.114f));
      ink = luma < 0.5f ? 1.0f : 0.0f;
      alpha = src.a;
    }
  }

  if (ink_strength > 0.0f) {
    float mottle = 1.0f - 0.05f * ink_strength * hash21(texel / 4);
    ink *= mottle;
  }

  float3 ink_rgb = float3(26.0f, 25.0f, 28.0f) / 255.0f * ink_strength;
  float3 out_rgb = clamp(mix(base, ink_rgb, ink), 0.0f, 1.0f);
  imageStore(output_img, texel, float4(out_rgb, alpha));
}
