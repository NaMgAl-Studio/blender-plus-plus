/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Adapted from Mukosame/Anime2Sketch (MIT License) layer conventions. */

#include "infos/compositor_manga_nn_conv_infos.hh"

COMPUTE_SHADER_CREATE_INFO(compositor_manga_nn_conv)

float apply_act(float v, int mode)
{
  if (mode == 1) {
    return v < 0.0f ? v * 0.2f : v;
  }
  if (mode == 2) {
    return max(v, 0.0f);
  }
  if (mode == 3) {
    return tanh(v);
  }
  return v;
}

void main()
{
  int ox = int(gl_GlobalInvocationID.x);
  int oy = int(gl_GlobalInvocationID.y);
  int oc = int(gl_GlobalInvocationID.z);
  if (ox >= out_w || oy >= out_h || oc >= out_c) {
    return;
  }

  float acc = bias_buf[oc];
  int in_plane = in_w * in_h;
  int k2 = kernel_size * kernel_size;
  for (int ic = 0; ic < in_c; ic++) {
    int w_base = (oc * in_c + ic) * k2;
    int in_base = ic * in_plane;
    for (int ky = 0; ky < kernel_size; ky++) {
      int iy = oy * stride + ky - pad;
      if (iy < 0 || iy >= in_h) {
        continue;
      }
      for (int kx = 0; kx < kernel_size; kx++) {
        int ix = ox * stride + kx - pad;
        if (ix < 0 || ix >= in_w) {
          continue;
        }
        acc += input_buf[in_base + iy * in_w + ix] * weight_buf[w_base + ky * kernel_size + kx];
      }
    }
  }

  output_buf[oc * (out_w * out_h) + oy * out_w + ox] = apply_act(acc, act_mode);
}
