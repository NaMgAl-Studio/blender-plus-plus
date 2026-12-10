/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

#include <memory>
#include <optional>

#include "BLI_math_vector_types.hh"
#include "GPU_texture.hh"

namespace blender::gpu {

struct FsrFrame {
  Texture *color, *depth, *motion, *reactive, *output;
  float2 jitter;
  float near_clip, far_clip, vertical_fov, meters_per_unit, elapsed_ms;
  bool reset;
};

/** Optional FSR 4.1.1 INT8 context. The caller owns the renderer and presentation. */
class FsrViewport {
  struct Impl;
  std::shared_ptr<Impl> impl_;
  int2 input_extent_{0}, output_extent_{0};
  bool attempted_ = false;

 public:
  FsrViewport();
  ~FsrViewport();
  static bool requested();
  bool prepare(int2 input, int2 output);
  std::optional<float2> jitter(int index) const;
  /** A failed dispatch does not enqueue any vendor commands or change the output. */
  bool dispatch(const FsrFrame &frame);
  void release();
};

}  // namespace blender::gpu
