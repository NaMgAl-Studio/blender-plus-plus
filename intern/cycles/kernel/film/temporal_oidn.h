/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: Apache-2.0 */

#pragma once

#include "util/math.h"

CCL_NAMESPACE_BEGIN

/* Packed RGB, linear depth, unit normal and coverage. OIDN reads RGB with this stride. */
constexpr int TEMPORAL_OIDN_STRIDE = 8;

ccl_device_inline float3 temporal_oidn_to_ycocg(const float3 rgb)
{
  return make_float3(0.25f * rgb.x + 0.5f * rgb.y + 0.25f * rgb.z,
                     0.5f * (rgb.x - rgb.z),
                     -0.25f * rgb.x + 0.5f * rgb.y - 0.25f * rgb.z);
}

ccl_device_inline float3 temporal_oidn_to_rgb(const float3 color)
{
  return make_float3(color.x + color.y - color.z, color.x + color.z, color.x - color.y - color.z);
}

ccl_device_inline int2 temporal_oidn_reproject(const int2 texel,
                                               const int2 extent,
                                               const float2 motion_sum,
                                               const float weight)
{
  if (!(weight > 0.0f) || !isfinite_safe(weight)) {
    return make_int2(-1, -1);
  }
  const float2 motion = motion_sum / weight;
  if (!isfinite_safe(motion.x) || !isfinite_safe(motion.y) || len_squared(motion) > sqr(64.0f)) {
    return make_int2(-1, -1);
  }
  /* PASS_MOTION's first pair is previous minus current, in render pixels. */
  const float2 sample = make_float2(texel.x + 0.5f, texel.y + 0.5f) + motion;
  if (sample.x < 0.0f || sample.y < 0.0f || sample.x >= extent.x || sample.y >= extent.y) {
    return make_int2(-1, -1);
  }
  return make_int2(int(sample.x), int(sample.y));
}

ccl_device_inline float temporal_oidn_confidence(const float depth,
                                                 const float previous_depth,
                                                 const float3 normal,
                                                 const float3 previous_normal,
                                                 const float coverage,
                                                 const float previous_coverage,
                                                 const float distance)
{
  if (!(depth > 0.0f && previous_depth > 0.0f && coverage >= 0.98f && previous_coverage >= 0.98f))
  {
    return 0.0f;
  }
  const float depth_error = fabsf(depth - previous_depth) / max(depth, previous_depth);
  const float normal_match = dot(normal, previous_normal);
  if (!(depth_error < 0.03f && normal_match > 0.9f && fabsf(coverage - previous_coverage) < 0.02f))
  {
    return 0.0f;
  }
  return 0.85f * (1.0f - depth_error / 0.03f) * saturatef((normal_match - 0.9f) * 10.0f) /
         (1.0f + 0.1f * distance);
}

ccl_device_inline float3 temporal_oidn_blend(const float3 current,
                                             const float3 previous,
                                             const float3 mean,
                                             const float3 variance,
                                             const float confidence)
{
  const float3 sigma = make_float3(sqrtf(max(variance.x, 0.0f) + 1.0e-6f),
                                   sqrtf(max(variance.y, 0.0f) + 1.0e-6f),
                                   sqrtf(max(variance.z, 0.0f) + 1.0e-6f));
  const float3 clamped = clamp(
      temporal_oidn_to_ycocg(previous), mean - 1.25f * sigma, mean + 1.25f * sigma);
  const float3 filtered = mix(current, temporal_oidn_to_rgb(clamped), confidence);
  return isfinite_safe(filtered) ? max(filtered, zero_float3()) : current;
}

CCL_NAMESPACE_END
