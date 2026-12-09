/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: Apache-2.0 */

#pragma once

#include <cstdint>

#include "session/buffers.h"
#include "util/defines.h"

CCL_NAMESPACE_BEGIN

inline bool temporal_oidn_supports_buffer(const BufferParams &buffer)
{
  /* The viewport enables approximation even when there is no shadow catcher pass. */
  return buffer.width == buffer.full_width && buffer.height == buffer.full_height &&
         buffer.full_x == 0 && buffer.full_y == 0 && buffer.window_x == 0 && buffer.window_y == 0 &&
         buffer.window_width == buffer.width && buffer.window_height == buffer.height &&
         buffer.width > 0 && buffer.height > 0 &&
         int64_t(buffer.width) * buffer.height <= 1920 * 1080 &&
         !buffer.use_transparent_background &&
         buffer.get_pass_offset(PASS_SHADOW_CATCHER_MATTE) == PASS_UNUSED;
}

/* Progressive samples of a view always use the same immutable preceding view. */
class TemporalOIDNHistory {
 public:
  void begin(const uint64_t continuity, const uint64_t view, const uint64_t motion)
  {
    if (!valid_ || continuity_ != continuity) {
      previous_ = -1;
    }
    else if (view_ != view) {
      previous_ = (view == view_ + 1 && motion == motion_ + 1) ? current_ : -1;
      current_ = 1 - current_;
    }
    else if (motion_ != motion) {
      /* The render buffer can now contain motion from both before and after scene sync. */
      previous_ = -1;
    }
    continuity_ = continuity;
    view_ = view;
    motion_ = motion;
    valid_ = false;
  }

  void publish()
  {
    valid_ = true;
  }

  int previous() const
  {
    return previous_;
  }

  int current() const
  {
    return current_;
  }

 private:
  uint64_t continuity_ = 0, view_ = 0, motion_ = 0;
  int previous_ = -1, current_ = 0;
  bool valid_ = false;
};

CCL_NAMESPACE_END
