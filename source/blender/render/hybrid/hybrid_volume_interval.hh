/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <numbers>
#include <span>
#include <utility>
#include <vector>

#include "hybrid_contract.hh"

namespace blender::render::hybrid {

/* Evaluated, homogeneous intervals only. A caller must evaluate actual native
 * density fields and final boundaries at this epoch/time before calling this
 * core. This is not a volume adapter, renderer, Film writer, or density proxy. */
enum class VolumeIntervalStatus : uint8_t {
  Ready,
  InvalidContext,
  StaleEpoch,
  TimeMismatch,
  InvalidInterval,
  InvalidMedium,
  UnsupportedDensityField,
  DuplicateActiveMedium,
  NonFiniteResult,
  InvalidPhaseSample,
  NoScattering,
};

struct VolumeIntervalContext {
  uint64_t epoch = 0, generation = 0, path_id = 0;
  double time = 0, start = 0, end = 0;
};

struct VolumeMediumInterval {
  uint64_t medium_id = 0, epoch = 0;
  Backend backend = Backend::Unassigned;
  double time = 0, enter = 0, leave = 0;
  Vec3 sigma_a = {}, sigma_s = {}, emission = {};
  double anisotropy = 0;
  bool homogeneous = true;
};

struct VolumePhaseComponent {
  uint64_t medium_id = 0;
  Backend backend = Backend::Unassigned;
  Vec3 sigma_s = {};
  double anisotropy = 0;
};

struct VolumeIntervalSegment {
  double start = 0, end = 0;
  Vec3 sigma_a = {}, sigma_s = {}, emission = {};
  Vec3 transmittance = {1, 1, 1};
  Vec3 integrated_emission = {};
  /* Retain every component, including non-scattering ones, with lossless IDs.
   * No average-g closure or duplicate EV/CY extinction approximation. */
  std::vector<VolumePhaseComponent> components;
};

struct VolumeIntervalResult {
  VolumeIntervalStatus status = VolumeIntervalStatus::InvalidContext;
  VolumeIntervalContext context;
  Vec3 transmittance = {1, 1, 1};
  Vec3 integrated_emission = {};
  std::vector<VolumeIntervalSegment> segments;
};

inline bool volume_rgb_valid(const Vec3 &value)
{
  return std::all_of(value.begin(), value.end(), [](double v) {
    return std::isfinite(v) && v >= 0;
  });
}

inline VolumeIntervalResult integrate_volume_intervals(
    const VolumeIntervalContext &context, std::span<const VolumeMediumInterval> media)
{
  VolumeIntervalResult result;
  result.context = context;
  /* On any failure return no partially accepted attenuation/emission. */
  auto fail = [&](VolumeIntervalStatus status) {
    VolumeIntervalResult failed;
    failed.context = context;
    failed.status = status;
    return failed;
  };
  if (!context.epoch || !context.generation || !context.path_id ||
      !std::isfinite(context.time))
  {
    return fail(VolumeIntervalStatus::InvalidContext);
  }
  if (!std::isfinite(context.start) || !std::isfinite(context.end) || context.start < 0 ||
      context.end < context.start)
  {
    return fail(VolumeIntervalStatus::InvalidInterval);
  }
  std::vector<double> boundaries = {context.start, context.end};
  for (const auto &medium : media) {
    if (medium.epoch != context.epoch) {
      return fail(VolumeIntervalStatus::StaleEpoch);
    }
    if (!std::isfinite(medium.time) || medium.time != context.time) {
      return fail(VolumeIntervalStatus::TimeMismatch);
    }
    if (!medium.medium_id ||
        (medium.backend != Backend::Eevee && medium.backend != Backend::Cycles) ||
        !volume_rgb_valid(medium.sigma_a) || !volume_rgb_valid(medium.sigma_s) ||
        !volume_rgb_valid(medium.emission) || !std::isfinite(medium.anisotropy) ||
        std::abs(medium.anisotropy) >= 1)
    {
      return fail(VolumeIntervalStatus::InvalidMedium);
    }
    if (!medium.homogeneous) {
      return fail(VolumeIntervalStatus::UnsupportedDensityField);
    }
    if (!std::isfinite(medium.enter) || !std::isfinite(medium.leave) ||
        medium.leave <= medium.enter)
    {
      return fail(VolumeIntervalStatus::InvalidInterval);
    }
    const double start = std::max(context.start, medium.enter);
    const double end = std::min(context.end, medium.leave);
    if (start < end) {
      boundaries.push_back(start);
      boundaries.push_back(end);
    }
  }
  std::sort(boundaries.begin(), boundaries.end());
  /* Do not epsilon-merge distinct boundaries or drop narrow intervals. */
  boundaries.erase(std::unique(boundaries.begin(), boundaries.end()), boundaries.end());
  for (size_t i = 1; i < boundaries.size(); i++) {
    VolumeIntervalSegment segment;
    segment.start = boundaries[i - 1];
    segment.end = boundaries[i];
    std::vector<const VolumeMediumInterval *> active;
    for (const auto &medium : media) {
      if (medium.enter <= segment.start && medium.leave >= segment.end) {
        active.push_back(&medium);
      }
    }
    /* Stable sums and component selection independent of backend input order. */
    std::sort(active.begin(), active.end(), [](const auto *a, const auto *b) {
      return a->medium_id < b->medium_id;
    });
    for (size_t j = 0; j < active.size(); j++) {
      const auto &medium = *active[j];
      if (j && active[j - 1]->medium_id == medium.medium_id) {
        return fail(VolumeIntervalStatus::DuplicateActiveMedium);
      }
      segment.components.push_back(
          {medium.medium_id, medium.backend, medium.sigma_s, medium.anisotropy});
      for (int channel = 0; channel < 3; channel++) {
        segment.sigma_a[channel] += medium.sigma_a[channel];
        segment.sigma_s[channel] += medium.sigma_s[channel];
        segment.emission[channel] += medium.emission[channel];
      }
    }
    if (!volume_rgb_valid(segment.sigma_a) || !volume_rgb_valid(segment.sigma_s) ||
        !volume_rgb_valid(segment.emission))
    {
      return fail(VolumeIntervalStatus::NonFiniteResult);
    }
    const double length = segment.end - segment.start;
    for (int channel = 0; channel < 3; channel++) {
      const double sigma = segment.sigma_a[channel] + segment.sigma_s[channel];
      if (!std::isfinite(sigma)) {
        return fail(VolumeIntervalStatus::NonFiniteResult);
      }
      const double optical_depth = sigma * length;
      segment.transmittance[channel] = std::exp(-optical_depth);
      /* expm1 retains the actual small-extinction limit. Infinite optical
       * depth from finite operands legitimately yields zero transmittance. */
      const double integral = sigma == 0 || optical_depth == 0 ?
                                  length :
                                  -std::expm1(-optical_depth) / sigma;
      segment.integrated_emission[channel] = segment.emission[channel] * integral;
      result.integrated_emission[channel] += result.transmittance[channel] *
                                            segment.integrated_emission[channel];
      result.transmittance[channel] *= segment.transmittance[channel];
    }
    if (!volume_rgb_valid(segment.integrated_emission) ||
        !volume_rgb_valid(result.integrated_emission) ||
        !volume_rgb_valid(result.transmittance))
    {
      return fail(VolumeIntervalStatus::NonFiniteResult);
    }
    result.segments.push_back(std::move(segment));
  }
  result.status = VolumeIntervalStatus::Ready;
  return result;
}

struct VolumePhaseEvaluation {
  VolumeIntervalStatus status = VolumeIntervalStatus::InvalidPhaseSample;
  /* RGB scattering density includes sigma_s, not an already integrated color. */
  Vec3 scattering_density = {};
  double pdf = 0;
};

inline double volume_hg_phase(double cosine, double anisotropy)
{
  /* Stable even at the valid representable neighbors of |g|=1. */
  const double edge = 1 - std::abs(anisotropy);
  const double denominator = edge * edge +
                             2 * std::abs(anisotropy) *
                                 (1 - std::copysign(1.0, anisotropy) * cosine);
  return ((1 - anisotropy) * (1 + anisotropy)) /
         (4 * std::numbers::pi * denominator * std::sqrt(denominator));
}

inline VolumePhaseEvaluation evaluate_volume_phase(
    std::span<const VolumePhaseComponent> components, double cosine)
{
  VolumePhaseEvaluation result;
  if (!std::isfinite(cosine) || cosine < -1 || cosine > 1) {
    return result;
  }
  /* Scale weights first so a valid HDR sigma_s does not overflow when RGB
   * channels are summed. Each RGB component retains its own HG closure. */
  double scale = 0;
  std::vector<uint64_t> ids;
  for (const auto &component : components) {
    if (!component.medium_id ||
        (component.backend != Backend::Eevee && component.backend != Backend::Cycles) ||
        !volume_rgb_valid(component.sigma_s) || !std::isfinite(component.anisotropy) ||
        std::abs(component.anisotropy) >= 1 ||
        std::find(ids.begin(), ids.end(), component.medium_id) != ids.end())
    {
      return result;
    }
    ids.push_back(component.medium_id);
    scale = std::max(scale, *std::max_element(component.sigma_s.begin(), component.sigma_s.end()));
  }
  if (scale == 0) {
    result.status = VolumeIntervalStatus::NoScattering;
    return result;
  }
  double total_weight = 0;
  for (const auto &component : components) {
    double weight = 0;
    const double phase = volume_hg_phase(cosine, component.anisotropy);
    for (int channel = 0; channel < 3; channel++) {
      weight += component.sigma_s[channel] / scale;
      result.scattering_density[channel] += component.sigma_s[channel] * phase;
    }
    result.pdf += weight * phase;
    total_weight += weight;
  }
  result.pdf /= total_weight;
  result.status = volume_rgb_valid(result.scattering_density) && std::isfinite(result.pdf) &&
                          result.pdf > 0 ?
                      VolumeIntervalStatus::Ready :
                      VolumeIntervalStatus::NonFiniteResult;
  if (result.status != VolumeIntervalStatus::Ready) {
    result.scattering_density = {};
    result.pdf = 0;
  }
  return result;
}

struct VolumePhaseSample {
  VolumeIntervalStatus status = VolumeIntervalStatus::InvalidPhaseSample;
  uint64_t selected_medium_id = 0;
  Backend selected_backend = Backend::Unassigned;
  double cosine = 0, azimuth = 0, pdf = 0;
  Vec3 scattering_density = {}, weight = {};
};

/* Three caller-owned uniform dimensions; never mutate native RNG state here.
 * Cosine is relative to the incoming PROPAGATION direction. The adapter must
 * bind its own direction convention/frame and actual continuation state. */
inline VolumePhaseSample sample_volume_phase(std::span<const VolumePhaseComponent> components,
                                            double select,
                                            double polar,
                                            double azimuth)
{
  VolumePhaseSample result;
  for (const double u : {select, polar, azimuth}) {
    if (!std::isfinite(u) || u < 0 || u >= 1) {
      return result;
    }
  }
  const auto validation = evaluate_volume_phase(components, 0);
  if (validation.status != VolumeIntervalStatus::Ready) {
    result.status = validation.status;
    return result;
  }
  double scale = 0, total = 0;
  for (const auto &component : components) {
    scale = std::max(scale, *std::max_element(component.sigma_s.begin(), component.sigma_s.end()));
  }
  for (const auto &component : components) {
    for (double s : component.sigma_s) {
      total += s / scale;
    }
  }
  const VolumePhaseComponent *chosen = nullptr;
  double cumulative = 0;
  for (const auto &component : components) {
    double weight = 0;
    for (double s : component.sigma_s) {
      weight += s / scale;
    }
    if (weight == 0) {
      continue;
    }
    chosen = &component; /* Rounding-safe last nonzero CDF fallback. */
    cumulative += weight;
    if (select * total < cumulative) {
      break;
    }
  }
  const double g = chosen->anisotropy;
  const double v = 1 - 2 * polar;
  const double denominator = 1 + g * v;
  /* Algebraically identical HG inverse CDF without subtracting nearly equal
   * numbers near g=0. No isotropic threshold or average-anisotropy shortcut. */
  const double ratio = ((1 - g) * (1 + g)) / denominator;
  const double cosine = std::abs(g) >= 0.125 ?
                            (1 + g * g - ratio * ratio) / (2 * g) :
                            (v * (1 + g * g) +
                             0.5 * g * ((3 + v * v) + g * g * (v * v - 1))) /
                                (denominator * denominator);
  result.cosine = std::clamp(cosine, -1.0, 1.0);
  result.azimuth = 2 * std::numbers::pi * azimuth;
  const auto value = evaluate_volume_phase(components, result.cosine);
  result.status = value.status;
  if (value.status != VolumeIntervalStatus::Ready) {
    return result;
  }
  result.selected_medium_id = chosen->medium_id;
  result.selected_backend = chosen->backend;
  result.pdf = value.pdf;
  result.scattering_density = value.scattering_density;
  for (int channel = 0; channel < 3; channel++) {
    result.weight[channel] = value.scattering_density[channel] / value.pdf;
  }
  if (!volume_rgb_valid(result.weight)) {
    return VolumePhaseSample{VolumeIntervalStatus::NonFiniteResult};
  }
  return result;
}

}  // namespace blender::render::hybrid
