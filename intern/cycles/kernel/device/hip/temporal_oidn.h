/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: Apache-2.0 */

#pragma once

#include "kernel/film/temporal_oidn.h"

ccl_gpu_kernel(GPU_KERNEL_BLOCK_NUM_THREADS, GPU_KERNEL_MAX_REGISTERS)
    ccl_gpu_kernel_signature(filter_temporal_oidn,
                             const ccl_global float *render_buffer,
                             const ccl_global float *previous,
                             ccl_global float *current,
                             const int width,
                             const int height,
                             const int stride,
                             const int pass_stride,
                             const int pass_normalized_color,
                             const int pass_noisy_color,
                             const int pass_depth,
                             const int pass_normal,
                             const int pass_motion,
                             const int pass_motion_weight,
                             const int pass_sample_count,
                             const int num_samples)
{
  const int index = ccl_gpu_global_id_x();
  const int y = index / width;
  const int x = index - y * width;
  if (y >= height) {
    return;
  }
  const ccl_global float *pixel = render_buffer + (x + uint64_t(y) * stride) * pass_stride;
  const ccl_global float *normalized = pixel + pass_normalized_color;
  float3 color = make_float3(normalized[0], normalized[1], normalized[2]);
  const ccl_global float *normal_pass = pixel + pass_normal;
  const float3 normal = safe_normalize(
      make_float3(normal_pass[0], normal_pass[1], normal_pass[2]));
  const float depth = pixel[pass_depth];
  const float samples = (pass_sample_count == PASS_UNUSED) ?
                            float(num_samples) :
                            float(__float_as_uint(pixel[pass_sample_count]));
  const float coverage = samples > 0.0f ? 1.0f - pixel[pass_noisy_color + 3] / samples : 0.0f;
  const bool valid = isfinite_safe(color) && isfinite_safe(normal) && isfinite_safe(depth) &&
                     isfinite_safe(coverage) && depth > 0.0f && coverage >= 0.98f &&
                     len_squared(normal) > 0.5f;
  if (previous && valid) {
    const float2 vector = make_float2(pixel[pass_motion], pixel[pass_motion + 1]);
    const int2 sample = temporal_oidn_reproject(
        make_int2(x, y), make_int2(width, height), vector, pixel[pass_motion_weight]);
    if (sample.x >= 0) {
      const ccl_global float *history = previous +
                                        (sample.x + sample.y * width) * TEMPORAL_OIDN_STRIDE;
      const float3 history_color = make_float3(history[0], history[1], history[2]);
      const float confidence = temporal_oidn_confidence(
          depth,
          history[3],
          normal,
          make_float3(history[4], history[5], history[6]),
          coverage,
          history[7],
          len(make_float2(sample.x - x, sample.y - y)));
      if (confidence > 0.0f && isfinite_safe(history_color)) {
        float3 mean = zero_float3();
        float3 sum_sq = zero_float3();
        int count = 0;
        for (int ny = max(y - 1, 0); ny <= min(y + 1, height - 1); ++ny) {
          for (int nx = max(x - 1, 0); nx <= min(x + 1, width - 1); ++nx) {
            const ccl_global float *neighbor = render_buffer +
                                               (nx + uint64_t(ny) * stride) * pass_stride +
                                               pass_normalized_color;
            const float3 rgb = make_float3(neighbor[0], neighbor[1], neighbor[2]);
            if (isfinite_safe(rgb)) {
              const float3 sample_color = temporal_oidn_to_ycocg(rgb);
              const float3 delta = sample_color - mean;
              mean += delta / float(++count);
              sum_sq += delta * (sample_color - mean);
            }
          }
        }
        color = temporal_oidn_blend(color, history_color, mean, sum_sq / float(count), confidence);
      }
    }
  }
  ccl_global float *out = current + index * TEMPORAL_OIDN_STRIDE;
  out[0] = color.x;
  out[1] = color.y;
  out[2] = color.z;
  out[3] = valid ? depth : 0.0f;
  out[4] = normal.x;
  out[5] = normal.y;
  out[6] = normal.z;
  out[7] = coverage;
}
ccl_gpu_kernel_postfix
