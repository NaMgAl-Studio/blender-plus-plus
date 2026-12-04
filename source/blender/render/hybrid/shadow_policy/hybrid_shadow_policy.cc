/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "hybrid_shadow_policy.hh"

#include <bit>
#include <cmath>

namespace blender::render::hybrid {
namespace {
bool finite_vector(const Vec3 &v)
{
  return std::isfinite(v[0]) && std::isfinite(v[1]) && std::isfinite(v[2]);
}
bool valid_context(const ShadowSampleContext &c)
{
  return c.epoch && c.generation && c.query_id && c.path_id && c.source_id && c.light_sample_id &&
         c.receiver_id && c.receiver_material_id && std::isfinite(c.frame_time) &&
         std::isfinite(c.shutter_sample) && c.shutter_sample >= 0 && c.shutter_sample <= 1 &&
         finite_vector(c.origin) && finite_vector(c.direction) &&
         (c.direction[0] != 0 || c.direction[1] != 0 || c.direction[2] != 0) &&
         std::isfinite(c.t_min) && std::isfinite(c.t_max) && c.t_min >= 0 && c.t_max > c.t_min;
}
bool same_bits(double a, double b)
{
  return std::bit_cast<uint64_t>(a) == std::bit_cast<uint64_t>(b);
}
bool same_context(const ShadowSampleContext &a, const ShadowSampleContext &b)
{
  if (a.epoch != b.epoch || a.generation != b.generation || a.query_id != b.query_id ||
      a.path_id != b.path_id || a.source_id != b.source_id ||
      a.light_sample_id != b.light_sample_id || a.receiver_id != b.receiver_id ||
      a.receiver_primitive_id != b.receiver_primitive_id ||
      a.receiver_material_id != b.receiver_material_id || a.light_link_set != b.light_link_set ||
      a.shadow_link_set != b.shadow_link_set || a.sample != b.sample || a.rng_seed != b.rng_seed ||
      a.rng_dimension != b.rng_dimension || !same_bits(a.frame_time, b.frame_time) ||
      !same_bits(a.shutter_sample, b.shutter_sample) || !same_bits(a.t_min, b.t_min) ||
      !same_bits(a.t_max, b.t_max))
  {
    return false;
  }
  for (int i = 0; i < 3; i++) {
    if (!same_bits(a.origin[i], b.origin[i]) || !same_bits(a.direction[i], b.direction[i])) {
      return false;
    }
  }
  return true;
}
}  // namespace

ShadowSampleComposition compose_shadow_sample(
    const ShadowSampleContext &context,
    ShadowCompositionRecipe recipe,
    uint32_t composition_version,
    std::span<const ShadowSampleContribution> contributions)
{
  using S = ShadowCompositionStatus;
  const auto fail = [](S status) { return ShadowSampleComposition{status, {}}; };
  if (recipe != ShadowCompositionRecipe::CandidateMapEVAndSegmentCY &&
      recipe != ShadowCompositionRecipe::CompleteJointSegment)
  {
    return fail(S::InvalidRecipe);
  }
  if (composition_version != HYBRID_SHADOW_COMPOSITION_ABI) {
    return fail(S::InvalidCompositionVersion);
  }
  if (!valid_context(context)) {
    return fail(S::InvalidSampleContext);
  }
  Vec3 visibility = {1, 1, 1};
  uint8_t owned = 0;
  for (const ShadowSampleContribution &part : contributions) {
    if (part.recipe != recipe) {
      return fail(S::InvalidRecipe);
    }
    if (part.composition_version != composition_version) {
      return fail(S::InvalidCompositionVersion);
    }
    if (!valid_context(part.context) || !same_context(part.context, context)) {
      return fail(S::SampleIdentityMismatch);
    }
    if (part.represented_sample_count != 1) {
      return fail(S::AveragedSamplesForbidden);
    }
    const uint8_t mask = uint8_t(part.domain);
    if (mask == 0 || (mask & ~uint8_t(ShadowBackendDomain::Both)) != 0) {
      return fail(S::InvalidDomain);
    }
    if ((owned & mask) != 0) {
      return fail(S::OverlappingOwners);
    }
    if (!finite_vector(part.raw_transmittance) || part.raw_transmittance[0] < 0 ||
        part.raw_transmittance[1] < 0 || part.raw_transmittance[2] < 0 ||
        !std::isfinite(part.coverage_visibility))
    {
      return fail(S::InvalidResponse);
    }
    if (recipe == ShadowCompositionRecipe::CandidateMapEVAndSegmentCY) {
      if (part.estimator == ShadowEstimator::OriginalEeveeMap) {
        if (part.domain != ShadowBackendDomain::Eevee) {
          return fail(S::InvalidEstimator);
        }
        if (part.raw_transmittance != Vec3{1, 1, 1} ||
            (part.coverage_visibility != 0 && part.coverage_visibility != 1))
        {
          return fail(S::InvalidResponse);
        }
      }
      else if (part.estimator != ShadowEstimator::NativeSurfaceSegment ||
               part.domain != ShadowBackendDomain::Cycles)
      {
        return fail(S::InvalidEstimator);
      }
      else if (part.coverage_visibility != 1) {
        return fail(S::InvalidResponse);
      }
    }
    else if (part.estimator != ShadowEstimator::NativeSurfaceSegment ||
             part.domain != ShadowBackendDomain::Both)
    {
      return fail(S::InvalidEstimator);
    }
    else if (part.coverage_visibility != 1) {
      return fail(S::InvalidResponse);
    }
    owned |= mask;
    for (int i = 0; i < 3; i++) {
      visibility[i] *= part.raw_transmittance[i] * part.coverage_visibility;
      if (!std::isfinite(visibility[i])) {
        return fail(S::NonFiniteProduct);
      }
    }
  }
  if (owned != uint8_t(ShadowBackendDomain::Both)) {
    return fail(S::MissingOwner);
  }
  return {S::Ready, visibility};
}

const char *shadow_composition_status_name(ShadowCompositionStatus status)
{
  switch (status) {
#define NAME(value) \
  case ShadowCompositionStatus::value: \
    return #value
    NAME(Ready);
    NAME(InvalidRecipe);
    NAME(InvalidCompositionVersion);
    NAME(InvalidSampleContext);
    NAME(SampleIdentityMismatch);
    NAME(AveragedSamplesForbidden);
    NAME(InvalidDomain);
    NAME(OverlappingOwners);
    NAME(MissingOwner);
    NAME(InvalidEstimator);
    NAME(InvalidResponse);
    NAME(NonFiniteProduct);
#undef NAME
  }
  return "UnknownShadowCompositionStatus";
}
}  // namespace blender::render::hybrid
