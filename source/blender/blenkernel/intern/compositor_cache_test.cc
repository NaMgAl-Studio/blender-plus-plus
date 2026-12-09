/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include "BKE_compositor.hh"
#include "BKE_gtest_base.hh"

#include "DNA_userdef_types.h"

#include "IMB_imbuf.hh"
#include "IMB_imbuf_types.hh"

#include "testing/testing.h"

namespace blender::bke::compositor::tests {

class CompositorCacheTest : public BlenderGTestBase {
  int previous_limit_;

 protected:
  void SetUp() override
  {
    previous_limit_ = U.memcachelimit;
    U.memcachelimit = 1;
  }

  void TearDown() override
  {
    U.memcachelimit = previous_limit_;
  }
};

TEST_F(CompositorCacheTest, InvalidationKeepsReadersAndRejectsOldJobs)
{
  Cache cache;
  const uint64_t generation = cache.generation();
  cache.add_frame(1, 0, generation, IMB_allocImBuf(2, 1, ImBufFlags::ByteData));
  ImBuf *reader = cache.get_frame(1, 0, generation);
  ASSERT_NE(reader, nullptr);

  cache.clear_frames();
  cache.add_frame(1, 0, generation, IMB_allocImBuf(1, 1, ImBufFlags::ByteData));

  EXPECT_EQ(reader->x, 2);
  IMB_freeImBuf(reader);
  EXPECT_TRUE(cache.compute_frame_ranges().is_empty());
}

TEST_F(CompositorCacheTest, FrameRangesSpanNegativeFramesAndDeduplicateViews)
{
  Cache cache;
  const uint64_t generation = cache.generation();
  for (const int frame : {-2, -1, 0, 2}) {
    for (const int view : {0, 1}) {
      cache.add_frame(frame, view, generation, IMB_allocImBuf(1, 1, ImBufFlags::ByteData));
    }
  }

  const Vector<Cache::FrameRange> ranges = cache.compute_frame_ranges();
  ASSERT_EQ(ranges.size(), 2);
  EXPECT_EQ(ranges[0].first_frame, -2);
  EXPECT_EQ(ranges[0].last_frame, 0);
  EXPECT_EQ(ranges[1].first_frame, 2);
  EXPECT_EQ(ranges[1].last_frame, 2);
}

}  // namespace blender::bke::compositor::tests
