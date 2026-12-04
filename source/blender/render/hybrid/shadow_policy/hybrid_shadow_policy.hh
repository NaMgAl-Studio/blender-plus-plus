/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

#include "../hybrid_contract.hh"

namespace blender::render::hybrid {

/* Contribution recipe is NOT the saved ShadowPolicy or Material::node_semantics.
 * No SourceCompatible policy is implemented or selected by this checker.
 * CandidateMapEVAndSegmentCY is a MECHANICAL ownership recipe only. In
 * particular, EV uses average(g_transmittance) stochastic map coverage; a CY
 * RGB segment is not automatically compatible with that grayscale appearance.
 * Original coverage/filter/RNG and receiver semantics need independent proofs
 * before any renderer may enable a recipe as its actual Source policy.
 * This initial ABI is not an authorization for media or geometry evaluation. */
constexpr uint32_t HYBRID_SHADOW_COMPOSITION_ABI = 1;
enum class ShadowCompositionRecipe : uint8_t {
  CandidateMapEVAndSegmentCY = 0,
  CompleteJointSegment = 1
};
enum class ShadowEstimator : uint8_t { OriginalEeveeMap = 1, NativeSurfaceSegment = 2 };
enum class ShadowBackendDomain : uint8_t { Eevee = 1, Cycles = 2, Both = 3 };

/* Value-owned physical-sample identity. Backend-local primitive/resource IDs
 * cannot substitute for these common IDs. Controls must refer to the very same
 * actual light interval and RNG event, not a re-sampled nearby light ray.
 * Context storage has no draw, Cycles, evaluated-ID or Film pointer. */
struct ShadowSampleContext {
  uint64_t epoch = 0, generation = 0, query_id = 0, path_id = 0;
  uint64_t source_id = 0, light_sample_id = 0;
  uint64_t receiver_id = 0, receiver_primitive_id = 0, receiver_material_id = 0;
  uint64_t light_link_set = 0, shadow_link_set = 0;
  uint32_t sample = 0, rng_seed = 0, rng_dimension = 0;
  double frame_time = 0, shutter_sample = 0;
  Vec3 origin = {}, direction = {};
  double t_min = 0, t_max = 0;
};

/* One UNAVERAGED sample. The source map owns EV casters only and returns one
 * binary coverage draw, not RGB fitted from an EV/CY mean. The paired native
 * segment owns CY casters only. Enhanced owns both domains in ONE segment.
 * Native RGB may exceed one for a legal authored shader: never clamp it here.
 * Caller must independently prove the declared domain matches actual draws /
 * traversal and preserves the source coverage/randomness. This checker alone
 * cannot prove an estimator is unbiased or source-compatible. */
struct ShadowSampleContribution {
  ShadowSampleContext context;
  ShadowCompositionRecipe recipe = ShadowCompositionRecipe::CompleteJointSegment;
  uint32_t composition_version = HYBRID_SHADOW_COMPOSITION_ABI;
  ShadowEstimator estimator = ShadowEstimator::NativeSurfaceSegment;
  ShadowBackendDomain domain = ShadowBackendDomain::Both;
  uint32_t represented_sample_count = 1;
  Vec3 raw_transmittance = {1, 1, 1};
  double coverage_visibility = 1;
};

enum class ShadowCompositionStatus : uint8_t {
  Ready,
  InvalidRecipe,
  InvalidCompositionVersion,
  InvalidSampleContext,
  SampleIdentityMismatch,
  AveragedSamplesForbidden,
  InvalidDomain,
  OverlappingOwners,
  MissingOwner,
  InvalidEstimator,
  InvalidResponse,
  NonFiniteProduct,
};
struct ShadowSampleComposition {
  ShadowCompositionStatus status = ShadowCompositionStatus::MissingOwner;
  Vec3 visibility = {};
};

/* Strict common-sample bookkeeping only. It does not evaluate a material,
 * sample a light, choose the user-facing shadow policy, sum image samples or
 * write Film. Candidate: EV-only map * CY-only segment at the SAME sample;
 * complete-joint: one EV+CY segment, no map multiplication.
 * Ready means this ownership arithmetic is valid, NOT that Source semantics,
 * estimator independence, unbiasedness, filter equivalence or visual quality
 * have been proved. Caller still needs native per-domain execution evidence. */
ShadowSampleComposition compose_shadow_sample(
    const ShadowSampleContext &context,
    ShadowCompositionRecipe recipe,
    uint32_t composition_version,
    std::span<const ShadowSampleContribution> contributions);
const char *shadow_composition_status_name(ShadowCompositionStatus status);

}  // namespace blender::render::hybrid
