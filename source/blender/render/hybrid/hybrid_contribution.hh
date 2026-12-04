/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

#include <array>
#include <bit>
#include <cmath>
#include <cstdint>
#include <vector>

namespace blender::render::hybrid {

/* An observation of the ORIGINAL single Film write, not a second accumulator,
 * an additive pass claim, or an emissive/light-sampling registration. */
enum class FilmEstimator : uint8_t {
  NativeIntersection = 1,
  NativeSurface = 2,
  NativeBackground = 3,
  NativeForwardLight = 4,
  NativeNextEventLight = 5,
  NativeShadowFinish = 6,
  EeveeShadedResponse = 7,
};
struct FilmContribution {
  uint64_t operation = 0, epoch = 0, generation = 0, path_id = 0;
  uint64_t material_id = 0, world_uid = 0;
  uint32_t sample = 0, bounce = 0, transparent_bounce = 0, flags = 0;
  uint32_t rng_pixel = 0, rng_dimension = 0;
  int native_kernel = 0, native_light_object = -1, native_light_primitive = -1;
  int shadow_state = -1;
  uint8_t backend = 0;
  FilmEstimator estimator = FilmEstimator::NativeIntersection;
  double frame_time = 0;
  float ray_time = 0;
  float mis_pdf = 0;
  std::array<float, 4> before = {}, after = {};
  std::array<double, 4> delta = {};
};

class FilmContributionLedger {
  std::array<float, 4> tail_ = {};
  std::vector<FilmContribution> records_;
 public:
  static bool same_bits(const std::array<float, 4> &a, const std::array<float, 4> &b)
  {
    for (int i=0; i<4; i++) {
      if (std::bit_cast<uint32_t>(a[i]) != std::bit_cast<uint32_t>(b[i])) { return false; }
    }
    return true;
  }
  bool append(FilmContribution row)
  {
    const bool ev = row.estimator == FilmEstimator::EeveeShadedResponse;
    const auto role = uint8_t(row.estimator);
    if (role < 1 || role > 7 || row.backend != (ev ? 1 : 2) || !row.epoch ||
        !row.generation || !row.path_id || row.operation != records_.size()+1 ||
        !std::isfinite(row.frame_time) || !std::isfinite(row.ray_time) ||
        !std::isfinite(row.mis_pdf) || !same_bits(row.before, tail_)) {
      return false;
    }
    if (!records_.empty()) {
      const auto &first=records_.front();
      if (row.epoch!=first.epoch || row.generation!=first.generation ||
          row.path_id!=first.path_id || row.sample!=first.sample ||
          row.frame_time!=first.frame_time) { return false; }
    }
    for (int i=0; i<4; i++) {
      if (!std::isfinite(row.before[i]) || !std::isfinite(row.after[i])) { return false; }
      /* Convert BEFORE subtraction: keep even tiny binary32 Film deltas in
       * binary64, without clamping signs/HDR or recomputing any illumination. */
      row.delta[i]=double(row.after[i])-double(row.before[i]);
    }
    records_.push_back(row);
    tail_=row.after;
    return true;
  }
  bool complete(const std::array<float, 4> &actual_raw_combined) const
  {
    for (float value : actual_raw_combined) {
      if (!std::isfinite(value)) { return false; }
    }
    return same_bits(tail_, actual_raw_combined);
  }
  const std::vector<FilmContribution> &records() const { return records_; }
};
}  // namespace blender::render::hybrid
