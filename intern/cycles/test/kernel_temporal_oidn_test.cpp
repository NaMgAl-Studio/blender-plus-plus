/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: Apache-2.0 */

#include <gtest/gtest.h>

#include "integrator/temporal_oidn.h"
#include "kernel/film/temporal_oidn.h"

CCL_NAMESPACE_BEGIN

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

CCL_NAMESPACE_END
