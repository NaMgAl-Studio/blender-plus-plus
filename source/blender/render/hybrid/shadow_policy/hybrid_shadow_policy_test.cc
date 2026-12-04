/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "hybrid_shadow_policy.hh"

#include <algorithm>
#include <array>
#include <cmath>
#include <iostream>
#include <limits>
#include <stdexcept>

namespace h = blender::render::hybrid;
using S = h::ShadowCompositionStatus;
using P = h::ShadowCompositionRecipe;
using E = h::ShadowEstimator;
using D = h::ShadowBackendDomain;
static int checks = 0;
static void check(const char *name, bool value)
{
  if (!value) {
    throw std::runtime_error(name);
  }
  checks++;
}
static h::ShadowSampleContext context()
{
  h::ShadowSampleContext c;
  c.epoch = 1;
  c.generation = 2;
  c.query_id = 3;
  c.path_id = 4;
  c.source_id = 5;
  c.light_sample_id = 6;
  c.receiver_id = 7;
  c.receiver_primitive_id = 0;
  c.receiver_material_id = 8;
  c.sample = 63;
  c.rng_seed = 9;
  c.rng_dimension = 10;
  c.frame_time = 24.0;
  c.shutter_sample = .5;
  c.origin = {0, 0, 1};
  c.direction = {0, 0, 4};
  c.t_min = 0;
  c.t_max = 1;
  return c;
}
static std::array<h::ShadowSampleContribution, 2> source(const h::ShadowSampleContext &c)
{
  std::array<h::ShadowSampleContribution, 2> a;
  for (auto &p : a) {
    p.context = c;
    p.recipe = P::CandidateMapEVAndSegmentCY;
  }
  a[0].domain = D::Eevee;
  a[0].estimator = E::OriginalEeveeMap;
  a[1].domain = D::Cycles;
  a[1].raw_transmittance = {.1, .125, .8};
  return a;
}
int main()
{
  try {
    const auto c = context();
    auto parts = source(c);
    const auto compose = [&](const auto &p) {
      return h::compose_shadow_sample(c, P::CandidateMapEVAndSegmentCY, 1, p);
    };
    auto r = compose(parts);
    check("source_same_sample_disjoint_partitions",
          r.status == S::Ready && r.visibility == parts[1].raw_transmittance);
    parts[0].coverage_visibility = 0;
    r = compose(parts);
    check("source_map_occlusion_applied_once", r.status == S::Ready && r.visibility == h::Vec3{});
    parts = source(c);
    std::reverse(parts.begin(), parts.end());
    r = compose(parts);
    check("source_owner_order_not_backend_order",
          r.status == S::Ready && r.visibility == h::Vec3{.1, .125, .8});
    h::ShadowSampleContribution full;
    full.context = c;
    full.raw_transmittance = {.1, .125, .8};
    r = h::compose_shadow_sample(c, P::CompleteJointSegment, 1, {&full, 1});
    check("enhanced_single_complete_domain",
          r.status == S::Ready && r.visibility == full.raw_transmittance);
    full.raw_transmittance = {2, 4, 8};
    r = h::compose_shadow_sample(c, P::CompleteJointSegment, 1, {&full, 1});
    check("legal_authored_RGB_never_clamped",
          r.status == S::Ready && r.visibility == full.raw_transmittance);
    full.raw_transmittance = {0, 0, 0};
    r = h::compose_shadow_sample(c, P::CompleteJointSegment, 1, {&full, 1});
    check("opaque_is_success_not_failure_black",
          r.status == S::Ready && r.visibility == h::Vec3{});
    check("unknown_policy_no_fallback",
          h::compose_shadow_sample(c, P(255), 1, {}).status == S::InvalidRecipe);
    check("unknown_version_no_fallback",
          h::compose_shadow_sample(c, P::CandidateMapEVAndSegmentCY, 2, {}).status ==
              S::InvalidCompositionVersion);
    check("missing_owners_never_clear",
          compose(std::span<const h::ShadowSampleContribution>{}).status == S::MissingOwner);
    parts = source(c);
    check("missing_CY_not_accepted",
          compose(std::span<const h::ShadowSampleContribution>(parts.data(), 1)).status ==
              S::MissingOwner);
    parts = source(c);
    parts[1] = parts[0];
    check("duplicate_EV_owner_not_squared", compose(parts).status == S::OverlappingOwners);
    parts = source(c);
    parts[1].domain = D::Both;
    check("overlap_full_segment_not_map_product", compose(parts).status == S::OverlappingOwners);
    parts = source(c);
    parts[0].domain = D(4);
    check("unknown_backend_domain_rejected", compose(parts).status == S::InvalidDomain);
    parts = source(c);
    parts[0].estimator = E::NativeSurfaceSegment;
    check("source_map_not_silently_exact_geometry", compose(parts).status == S::InvalidEstimator);
    parts = source(c);
    parts[0].coverage_visibility = .5;
    check("mean_map_not_binary_per_sample", compose(parts).status == S::InvalidResponse);
    parts = source(c);
    parts[1].represented_sample_count = 2;
    check("averaged_CY_not_composable", compose(parts).status == S::AveragedSamplesForbidden);
    parts = source(c);
    parts[0].represented_sample_count = 0;
    check("empty_sample_not_composable", compose(parts).status == S::AveragedSamplesForbidden);
    parts = source(c);
    parts[1].composition_version = 3;
    check("part_version_mismatch", compose(parts).status == S::InvalidCompositionVersion);
    parts = source(c);
    parts[1].recipe = P::CompleteJointSegment;
    check("part_policy_not_node_semantics", compose(parts).status == S::InvalidRecipe);
    parts = source(c);
    parts[1].raw_transmittance[0] = -1;
    check("negative_response_rejected_not_clamped", compose(parts).status == S::InvalidResponse);
    parts = source(c);
    parts[1].raw_transmittance[0] = std::numeric_limits<double>::infinity();
    check("nonfinite_response_rejected", compose(parts).status == S::InvalidResponse);
    parts = source(c);
    parts[1].coverage_visibility = .5;
    check("coverage_already_in_segment_not_multiplied_twice",
          compose(parts).status == S::InvalidResponse);
    parts = source(c);
    parts[0].raw_transmittance = {.5, .5, .5};
    check("source_map_RGB_fit_rejected", compose(parts).status == S::InvalidResponse);
    // The product of means can be wrong even for disjoint casters: preserve
    // correlation at the SAME source sample before any final light average.
    double mean = 0;
    for (int i = 0; i < 2; i++) {
      auto sample = c;
      sample.sample = i;
      sample.light_sample_id = i + 1;
      auto pair = source(sample);
      pair[0].coverage_visibility = double(i);
      pair[1].raw_transmittance = {double(1 - i), double(1 - i), double(1 - i)};
      auto joint = h::compose_shadow_sample(sample, P::CandidateMapEVAndSegmentCY, 1, pair);
      check("joint_correlated_light_sample_ready", joint.status == S::Ready);
      mean += joint.visibility[0] / 2;
    }
    check("same_sample_mean_not_product_of_means", mean == 0 && mean != .5 * .5);
    parts = source(c);
    parts[0].domain = D(0);
    check("unowned_zero_domain_rejected", compose(parts).status == S::InvalidDomain);
    parts = source(c);
    parts[0].estimator = E(255);
    check("unknown_estimator_rejected", compose(parts).status == S::InvalidEstimator);
    parts = source(c);
    check("missing_EV_not_accepted",
          compose(std::span<const h::ShadowSampleContribution>(parts.data() + 1, 1)).status ==
              S::MissingOwner);
    parts = source(c);
    parts[0].coverage_visibility = std::numeric_limits<double>::quiet_NaN();
    check("NaN_coverage_rejected", compose(parts).status == S::InvalidResponse);
    parts = source(c);
    parts[1].raw_transmittance[1] = std::numeric_limits<double>::quiet_NaN();
    check("NaN_RGB_rejected", compose(parts).status == S::InvalidResponse);
    full.raw_transmittance = {1, 1, 1};
    full.estimator = E::OriginalEeveeMap;
    r = h::compose_shadow_sample(c, P::CompleteJointSegment, 1, {&full, 1});
    check("enhanced_never_map_fallback", r.status == S::InvalidEstimator);
    full.estimator = E::NativeSurfaceSegment;
    full.domain = D::Cycles;
    r = h::compose_shadow_sample(c, P::CompleteJointSegment, 1, {&full, 1});
    check("enhanced_requires_one_complete_EV_CY_segment", r.status == S::InvalidEstimator);
    full.domain = D::Both;
    full.coverage_visibility = .5;
    r = h::compose_shadow_sample(c, P::CompleteJointSegment, 1, {&full, 1});
    check("enhanced_no_external_coverage_factor", r.status == S::InvalidResponse);
    full.coverage_visibility = 1;
    std::array duplicate_full = {full, full};
    r = h::compose_shadow_sample(c, P::CompleteJointSegment, 1, duplicate_full);
    check("enhanced_no_duplicate_full_owner", r.status == S::OverlappingOwners);
    auto large = c;
    large.epoch = (1ull << 60) + 3;
    large.source_id = (1ull << 60) + 5;
    large.receiver_id = (1ull << 60) + 7;
    auto large_parts = source(large);
    r = h::compose_shadow_sample(large, P::CandidateMapEVAndSegmentCY, 1, large_parts);
    check("full_uint64_identifiers_not_float_rounded", r.status == S::Ready);
    large_parts[1].context.source_id++;
    r = h::compose_shadow_sample(large, P::CandidateMapEVAndSegmentCY, 1, large_parts);
    check("one_bit_uint64_source_difference_rejected", r.status == S::SampleIdentityMismatch);
    parts = source(c);
    parts[1].context.origin[0] = -0.0;
    check("ray_control_signed_zero_bits_not_silently_rewritten",
          compose(parts).status == S::SampleIdentityMismatch);
    // Every physical identity/RNG/link/time/ray control has a negative case.
    auto identity_case = [&](auto mutate) {
      auto pair = source(c);
      mutate(pair[1].context);
      return compose(pair).status == S::SampleIdentityMismatch;
    };
#define INTEGER_CASE(field) \
  check(#field "_mismatch_rejected", identity_case([](auto &x) { x.field++; }))
    INTEGER_CASE(epoch);
    INTEGER_CASE(generation);
    INTEGER_CASE(query_id);
    INTEGER_CASE(path_id);
    INTEGER_CASE(source_id);
    INTEGER_CASE(light_sample_id);
    INTEGER_CASE(receiver_id);
    INTEGER_CASE(receiver_primitive_id);
    INTEGER_CASE(receiver_material_id);
    INTEGER_CASE(light_link_set);
    INTEGER_CASE(shadow_link_set);
    INTEGER_CASE(sample);
    INTEGER_CASE(rng_seed);
    INTEGER_CASE(rng_dimension);
#undef INTEGER_CASE
    for (int i = 0; i < 3; i++) {
      check("origin_oneULP_rejected", identity_case([&](auto &x) {
              x.origin[i] = std::nextafter(x.origin[i], std::numeric_limits<double>::infinity());
            }));
      check("direction_oneULP_rejected", identity_case([&](auto &x) {
              x.direction[i] = std::nextafter(x.direction[i],
                                              std::numeric_limits<double>::infinity());
            }));
    }
    check("time_oneULP_rejected",
          identity_case([](auto &x) { x.frame_time = std::nextafter(x.frame_time, 25.0); }));
    check("shutter_oneULP_rejected", identity_case([](auto &x) {
            x.shutter_sample = std::nextafter(x.shutter_sample, 1.0);
          }));
    check("tmin_oneULP_rejected",
          identity_case([](auto &x) { x.t_min = std::nextafter(x.t_min, 1.0); }));
    check("tmax_oneULP_rejected",
          identity_case([](auto &x) { x.t_max = std::nextafter(x.t_max, 2.0); }));
    auto bad = c;
    bad.direction = {0, 0, 0};
    check("invalid_actual_interval_rejected",
          h::compose_shadow_sample(bad, P::CandidateMapEVAndSegmentCY, 1, {}).status ==
              S::InvalidSampleContext);
    bad = c;
    bad.shutter_sample = std::numeric_limits<double>::quiet_NaN();
    check("NaN_shutter_rejected",
          h::compose_shadow_sample(bad, P::CandidateMapEVAndSegmentCY, 1, {}).status ==
              S::InvalidSampleContext);
    bad = c;
    bad.epoch = 0;
    check("unbound_epoch_rejected",
          h::compose_shadow_sample(bad, P::CandidateMapEVAndSegmentCY, 1, {}).status ==
              S::InvalidSampleContext);
    bad = c;
    bad.receiver_material_id = 0;
    check("unbound_material_rejected",
          h::compose_shadow_sample(bad, P::CandidateMapEVAndSegmentCY, 1, {}).status ==
              S::InvalidSampleContext);
    bad = c;
    bad.shutter_sample = 1.001;
    check("out_of_shutter_rejected",
          h::compose_shadow_sample(bad, P::CandidateMapEVAndSegmentCY, 1, {}).status ==
              S::InvalidSampleContext);
    bad = c;
    bad.t_max = bad.t_min;
    check("empty_ray_interval_rejected",
          h::compose_shadow_sample(bad, P::CandidateMapEVAndSegmentCY, 1, {}).status ==
              S::InvalidSampleContext);
    bad = c;
    bad.origin[0] = std::numeric_limits<double>::infinity();
    check("infinite_ray_origin_rejected",
          h::compose_shadow_sample(bad, P::CandidateMapEVAndSegmentCY, 1, {}).status ==
              S::InvalidSampleContext);
    check("unknown_status_is_not_ready",
          std::string(h::shadow_composition_status_name(S(255))) ==
              "UnknownShadowCompositionStatus");
    std::cout << "PASS_SHADOW_SURFACE_SAMPLE_COMPOSITION_CONTRACT_NOT_RENDERING_OR_P1 " << checks
              << "\n";
    return 0;
  }
  catch (const std::exception &e) {
    std::cerr << "FAIL_SHADOW_SURFACE_SAMPLE_COMPOSITION " << checks << " " << e.what() << "\n";
    return 1;
  }
}
