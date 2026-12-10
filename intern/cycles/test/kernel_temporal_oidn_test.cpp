/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: Apache-2.0 */

#include <gtest/gtest.h>

#include "integrator/temporal_oidn.h"
#include "kernel/film/temporal_oidn.h"

#if defined(WITH_HIP) && defined(WITH_OPENIMAGEDENOISE) && defined(__linux__)
#  include <algorithm>
#  include <cstdlib>
#  include <string_view>

#  include "device/device.h"
#  include "integrator/denoiser_oidn_gpu.h"
#  include "util/profiling.h"
#  include "util/stats.h"
#endif

CCL_NAMESPACE_BEGIN

TEST(alloy_temporal_oidn, excludes_shadow_catcher_pass_not_viewport_approximation)
{
  BufferParams buffer;
  buffer.width = buffer.full_width = buffer.window_width = 256;
  buffer.height = buffer.full_height = buffer.window_height = 128;
  buffer.use_approximate_shadow_catcher = true;

  BufferPass &combined = buffer.passes.emplace_back();
  combined.type = PASS_COMBINED;
  combined.offset = 0;
  buffer.update_passes();
  EXPECT_TRUE(temporal_oidn_supports_buffer(buffer));

  BufferPass &matte = buffer.passes.emplace_back();
  matte.type = PASS_SHADOW_CATCHER_MATTE;
  matte.offset = buffer.pass_stride;
  buffer.update_passes();
  EXPECT_FALSE(temporal_oidn_supports_buffer(buffer));
}

TEST(alloy_temporal_oidn, reprojects_weighted_previous_minus_current_motion)
{
  const int2 extent = make_int2(16, 16);
  const int2 point = make_int2(8, 8);
  const float2 summed_motion = make_float2(-4.0f, 2.0f);
  const int2 previous = temporal_oidn_reproject(point, extent, summed_motion, 2.0f);
  EXPECT_EQ(previous.x, 6);
  EXPECT_EQ(previous.y, 9);
  EXPECT_EQ(temporal_oidn_reproject(point, extent, summed_motion, 0.0f).x, -1);
  EXPECT_EQ(temporal_oidn_reproject(point, extent, make_float2(-10.0f, 0.0f), 1.0f).x, -1);
}

TEST(alloy_temporal_oidn, rejects_disoccluded_and_partially_covered_samples)
{
  const float3 facing = make_float3(0.0f, 0.0f, 1.0f);
  EXPECT_GT(temporal_oidn_confidence(2.0f, 2.0f, facing, facing, 1.0f, 1.0f, 0.0f), 0.0f);
  EXPECT_EQ(temporal_oidn_confidence(2.0f, 3.0f, facing, facing, 1.0f, 1.0f, 0.0f), 0.0f);
  EXPECT_EQ(temporal_oidn_confidence(2.0f, 2.0f, facing, -facing, 1.0f, 1.0f, 0.0f), 0.0f);
  EXPECT_EQ(temporal_oidn_confidence(2.0f, 2.0f, facing, facing, 1.0f, 0.9f, 0.0f), 0.0f);
}

TEST(alloy_temporal_oidn, clamps_bright_history_to_flat_current_neighborhood)
{
  const float3 current = make_float3(0.5f, 1.0f, 2.0f);
  const float3 result = temporal_oidn_blend(current,
                                            make_float3(100.0f, 50.0f, 25.0f),
                                            temporal_oidn_to_ycocg(current),
                                            zero_float3(),
                                            0.85f);
  EXPECT_NEAR(result.x, current.x, 0.004f);
  EXPECT_NEAR(result.y, current.y, 0.004f);
  EXPECT_NEAR(result.z, current.z, 0.004f);
}

TEST(alloy_temporal_oidn, keeps_one_immutable_source_and_rejects_stale_epochs)
{
  TemporalOIDNHistory history;
  history.begin(1, 1, 1);
  EXPECT_EQ(history.previous(), -1);
  const int first = history.current();
  history.publish();

  history.begin(1, 2, 2);
  EXPECT_EQ(history.previous(), first);
  const int second = history.current();
  EXPECT_NE(second, first);
  history.publish();
  history.begin(1, 2, 2);
  EXPECT_EQ(history.previous(), first);
  EXPECT_EQ(history.current(), second);
  history.publish();

  history.begin(1, 2, 3);
  EXPECT_EQ(history.previous(), -1);
  history.publish();
  history.begin(1, 4, 4);
  EXPECT_EQ(history.previous(), -1);
  history.publish();
  history.begin(2, 5, 5);
  EXPECT_EQ(history.previous(), -1);
  history.begin(2, 6, 6);
  EXPECT_EQ(history.previous(), -1);
}

#if defined(WITH_HIP) && defined(WITH_OPENIMAGEDENOISE) && defined(__linux__)
TEST(alloy_temporal_oidn_hip, sends_reprojected_history_to_gpu_oidn)
{
  const char *opt_in = std::getenv("ALLOY_TEMPORAL_OIDN");
  if (!opt_in || std::string_view(opt_in) != "1") {
    GTEST_SKIP() << "Set ALLOY_TEMPORAL_OIDN=1 to run with a HIP device and Cycles kernel.";
  }

  const vector<DeviceInfo> devices = Device::available_devices(DEVICE_MASK_HIP);
  const auto hip = std::find_if(devices.begin(), devices.end(), OIDNDenoiserGPU::is_device_supported);
  ASSERT_NE(hip, devices.end()) << "No HIP device with GPU OpenImageDenoise support";
  Stats stats;
  Profiler profiler;
  auto device = Device::create(*hip, stats, profiler, true);
  ASSERT_TRUE(device);
  ASSERT_FALSE(device->have_error()) << device->error_message();

  BufferParams buffer;
  constexpr int size = 64;
  buffer.width = buffer.full_width = buffer.window_width = size;
  buffer.height = buffer.full_height = buffer.window_height = size;
  buffer.use_approximate_shadow_catcher = true;
  int offset = 0;
  const auto add_pass = [&](const PassType type, const PassMode mode = PassMode::NOISY) {
    BufferPass &pass = buffer.passes.emplace_back();
    pass.type = type;
    pass.mode = mode;
    pass.offset = offset;
    offset += pass.get_info().num_components;
    return pass.offset;
  };
  const int combined = add_pass(PASS_COMBINED);
  const int output = add_pass(PASS_COMBINED, PassMode::DENOISED);
  const int albedo = add_pass(PASS_DENOISING_ALBEDO);
  const int normal = add_pass(PASS_DENOISING_NORMAL);
  const int depth = add_pass(PASS_DEPTH);
  add_pass(PASS_MOTION);
  const int weight = add_pass(PASS_MOTION_WEIGHT);
  buffer.update_passes();
  RenderBuffers render(device.get());
  render.reset(buffer);

  DenoiseParams params;
  params.use = true;
  params.temporal_prefilter = true;
  params.temporal_history_epoch = params.temporal_view_epoch = params.temporal_motion_epoch = 1;
  OIDNDenoiserGPU denoiser(device.get(), params);
  ASSERT_TRUE(denoiser.load_kernels(nullptr)) << device->error_message();
  const auto denoise_frame = [&](const bool first, float &mean) {
    std::fill_n(render.buffer.data(), render.buffer.size(), 0.0f);
    for (int y = 0; y < size; y++) {
      for (int x = 0; x < size; x++) {
        float *pixel = render.buffer.data() + (y * size + x) * buffer.pass_stride;
        const float value = first ? 1.0f : ((x + y) % 2 == 0 ? 0.25f : 0.75f);
        std::fill_n(pixel + combined, 3, value);
        std::fill_n(pixel + albedo, 3, 0.8f);
        pixel[normal + 2] = 1.0f;
        pixel[depth] = 4.0f;
        pixel[weight] = 1.0f;
      }
    }
    render.copy_to_device();
    ASSERT_TRUE(denoiser.denoise_buffer(buffer, buffer, &render, 1, false, {}))
        << device->error_message();
    ASSERT_TRUE(render.copy_from_device());
    mean = 0.0f;
    for (int i = 0; i < size * size; i++) {
      mean += render.buffer.data()[i * buffer.pass_stride + output];
    }
    mean /= size * size;
  };

  float first, temporal, native;
  ASSERT_NO_FATAL_FAILURE(denoise_frame(true, first));
  params.temporal_view_epoch = params.temporal_motion_epoch = 2;
  denoiser.set_params(params);
  ASSERT_NO_FATAL_FAILURE(denoise_frame(false, temporal));
  params.temporal_prefilter = false;
  denoiser.set_params(params);
  ASSERT_NO_FATAL_FAILURE(denoise_frame(false, native));
  EXPECT_GT(temporal, native + 0.05f);
}
#endif

CCL_NAMESPACE_END
