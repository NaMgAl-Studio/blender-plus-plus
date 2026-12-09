/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: Apache-2.0 */

#pragma once

#include <cstdint>

#include "util/defines.h"

CCL_NAMESPACE_BEGIN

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
