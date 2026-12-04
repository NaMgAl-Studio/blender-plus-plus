/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

#include <array>
#include <cstdint>
#include <span>
#include <string_view>
#include <vector>

namespace blender::render::hybrid {

/* These values are also stored in Material::hybrid_backend. Zero is deliberately unresolved. */
enum class Backend : uint8_t { Unassigned = 0, Eevee = 1, Cycles = 2 };
enum class OutputTarget : uint8_t { All, Eevee, Cycles };
enum class NodeSemantics : uint8_t { SourceCompatible = 0, Enhanced = 1 };
/* Shadow policy is a separate versioned transport choice. A matching numeric
 * NodeSemantics value is NOT permission to select or change this policy. */
enum class ShadowPolicy : uint8_t { SourceCompatible = 0, EnhancedRGB = 1 };
constexpr uint32_t HYBRID_SHADOW_POLICY_VERSION = 1;
struct ShadowPolicySelection {
  ShadowPolicy id = ShadowPolicy::EnhancedRGB;
  uint32_t version = HYBRID_SHADOW_POLICY_VERSION;
  bool operator==(const ShadowPolicySelection &) const = default;
};
enum class ShadowContributionOwner : uint8_t {
  Unassigned = 0,
  OriginalEeveeMapFullDomain = 1,
  CompleteJointSurfaceSegment = 2,
  NativeCyclesShadowPath = 3,
};
bool shadow_policy_valid(const ShadowPolicySelection &selection);
ShadowContributionOwner shadow_policy_sample_owner(const ShadowPolicySelection &selection);
std::string_view shadow_policy_sample_status(const ShadowPolicySelection &selection);
bool shadow_policy_response_valid(const ShadowPolicySelection &requested,
                                  const ShadowPolicySelection &returned,
                                  ShadowContributionOwner owner,
                                  std::string_view status);

struct NodePathContext {
  bool available = false;
  uint32_t visibility = 0, flags = 0; /* neutral Camera/Transmit/Diffuse/Glossy/Volume/Shadow and Reflect/Singular/Transparent/Emission */
  std::array<uint32_t, 7> bounces = {}; /* total, transparent, diffuse, glossy, transmission, volume, portal */
  bool operator==(const NodePathContext &) const = default;
};
/* Node sockets are binary32. Reject unrepresentable depths instead of rounding
 * actual transport, including the native shadow/emission Ray Depth increment. */
bool node_path_context_valid(const NodePathContext &context);
enum class RayKind : uint8_t { Camera, Shadow, Diffuse, Glossy, Transmission, Volume };
enum class Domain : uint8_t {
  Closure,
  ShadedRadiance,
  ShadowTransmittance,
  Attribute,
  VolumeCoefficients,
};
enum class Status : uint8_t {
  Ready,
  Miss,
  UnassignedBackend,
  MissingOutput,
  AmbiguousOutput,
  InvalidGeometry,
  InvalidMaterial,
  InvalidRay,
  StaleScene,
  TimeMismatch,
  InvalidHit,
  UnsupportedEvaluation,
  InvalidShadowPolicy,
};
const char *status_name(Status status);

struct OutputCandidate {
  int identifier;
  OutputTarget target;
  bool active;
};
struct OutputSelection {
  Status status = Status::MissingOutput;
  int identifier = -1;
  OutputTarget target = OutputTarget::All;
};
/* Read-only. Prefer the explicit target, then ALL. Never use the opposite target or pick
 * arbitrarily between ambiguous outputs. This function does not rewrite the node tree. */
OutputSelection select_output(Backend backend, std::span<const OutputCandidate> candidates);

using Vec3 = std::array<double, 3>;
struct MaterialRecord {
  uint64_t id;
  Backend backend;
  OutputSelection output;
  NodeSemantics node_semantics = NodeSemantics::Enhanced;
};
struct Triangle {
  std::array<Vec3, 3> vertices;
  uint64_t instance_id;
  uint64_t primitive_id;
  uint32_t material_index;
};
struct Snapshot {
  uint64_t epoch;
  double time;
  std::vector<MaterialRecord> materials;
  std::vector<Triangle> triangles;
};
struct RayQuery {
  uint64_t epoch;
  double time;
  RayKind kind;
  Backend receiver;
  Vec3 origin;
  Vec3 direction;
  double t_min;
  double t_max;
  uint64_t query_id = 0;
};
struct Hit {
  Status status = Status::Miss;
  uint64_t query_id = 0;
  uint64_t epoch = 0;
  double time = 0;
  uint64_t instance_id = 0;
  uint64_t primitive_id = 0;
  uint32_t material_index = 0;
  double distance = 0;
  Vec3 position = {};
  Vec3 barycentrics = {};
  Vec3 geometric_normal = {};
};

Status validate_snapshot(const Snapshot &snapshot);
/* Correctness prototype for evaluated triangles, not a production BVH. All material backends
 * remain in the same visibility domain. A geometric hit is NOT an opaque shadow or a shaded
 * pixel: the integrator must evaluate transparency/medium/closure using the returned identity. */
Hit intersect(const Snapshot &snapshot, const RayQuery &query);

struct Capability {
  Backend backend;
  RayKind kind;
  Domain domain;
};
struct EvaluationRequest {
  Status status = Status::UnsupportedEvaluation;
  uint64_t query_id = 0;
  Backend backend = Backend::Unassigned;
  Domain domain = Domain::Closure;
  RayKind kind = RayKind::Camera;
  uint64_t epoch = 0;
  double time = 0;
  uint64_t instance_id = 0;
  uint64_t primitive_id = 0;
  uint64_t material_id = 0;
  int output_identifier = -1;
  NodeSemantics node_semantics = NodeSemantics::Enhanced;
  Vec3 position = {};
  Vec3 outgoing_direction = {};
  Vec3 barycentrics = {};
  Vec3 geometric_normal = {};
  ShadowPolicySelection shadow_policy;
};
/* Validates and routes a task; it does not claim that a shader has executed. A real adapter must
 * declare capabilities and complete the request. No adapters are registered by this P1 core. */
EvaluationRequest request_evaluation(const Snapshot &snapshot,
                                     const RayQuery &query,
                                     const Hit &hit,
                                     Domain domain,
                                     std::span<const Capability> capabilities,
                                     ShadowPolicySelection shadow_policy = {});

}  // namespace blender::render::hybrid
