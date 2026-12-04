/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "hybrid_contract.hh"

#include <algorithm>
#include <cmath>
#include <limits>
#include <tuple>
#include <unordered_set>

namespace blender::render::hybrid {

bool shadow_policy_valid(const ShadowPolicySelection &selection)
{
  return selection.version == HYBRID_SHADOW_POLICY_VERSION &&
         (selection.id == ShadowPolicy::SourceCompatible || selection.id == ShadowPolicy::EnhancedRGB);
}
ShadowContributionOwner shadow_policy_sample_owner(const ShadowPolicySelection &selection)
{
  if (!shadow_policy_valid(selection)) { return ShadowContributionOwner::Unassigned; }
  return selection.id == ShadowPolicy::SourceCompatible ?
             ShadowContributionOwner::OriginalEeveeMapFullDomain :
             ShadowContributionOwner::CompleteJointSurfaceSegment;
}
std::string_view shadow_policy_sample_status(const ShadowPolicySelection &selection)
{
  if (!shadow_policy_valid(selection)) { return "InvalidShadowPolicy"; }
  return selection.id == ShadowPolicy::SourceCompatible ?
             "CompleteOriginalEeveeMapShadowSample" : "CompleteJointSurfaceShadowSegment";
}
bool shadow_policy_response_valid(const ShadowPolicySelection &requested,
                                  const ShadowPolicySelection &returned,
                                  const ShadowContributionOwner owner,
                                  const std::string_view status)
{
  return shadow_policy_valid(requested) && requested == returned &&
         owner == shadow_policy_sample_owner(requested) &&
         status == shadow_policy_sample_status(requested);
}

bool node_path_context_valid(const NodePathContext &context)
{
  if (!context.available) { return true; }
  if (!context.visibility || (context.visibility & ~63u) || (context.flags & ~15u)) { return false; }
  constexpr uint32_t largest_exact_binary32_integer = 1u << 24;
  for (const uint32_t count : context.bounces) {
    if (count > largest_exact_binary32_integer) { return false; }
  }
  if (((context.visibility & 32u) || (context.flags & 8u)) &&
      context.bounces[0] == largest_exact_binary32_integer) { return false; }
  return true;
}

const char *status_name(const Status status)
{
  switch (status) {
#define CASE(value) \
  case Status::value: \
    return #value
    CASE(Ready);
    CASE(Miss);
    CASE(UnassignedBackend);
    CASE(MissingOutput);
    CASE(AmbiguousOutput);
    CASE(InvalidGeometry);
    CASE(InvalidMaterial);
    CASE(InvalidRay);
    CASE(StaleScene);
    CASE(TimeMismatch);
    CASE(InvalidHit);
    CASE(UnsupportedEvaluation);
    CASE(InvalidShadowPolicy);
#undef CASE
  }
  return "UnknownStatus";
}

static bool valid_backend(const Backend backend)
{
  return backend == Backend::Eevee || backend == Backend::Cycles;
}

OutputSelection select_output(const Backend backend,
                              const std::span<const OutputCandidate> candidates)
{
  if (!valid_backend(backend)) {
    return {Status::UnassignedBackend};
  }
  const OutputTarget exact = backend == Backend::Eevee ? OutputTarget::Eevee :
                                                         OutputTarget::Cycles;
  for (const OutputTarget target : {exact, OutputTarget::All}) {
    int count = 0, active_count = 0;
    const OutputCandidate *first = nullptr, *active = nullptr;
    for (const OutputCandidate &candidate : candidates) {
      if (candidate.target != target) {
        continue;
      }
      count++;
      first = &candidate;
      if (candidate.active) {
        active_count++;
        active = &candidate;
      }
    }
    if (active_count == 1 || (count == 1 && active_count == 0)) {
      const OutputCandidate &selected = active ? *active : *first;
      return {Status::Ready, selected.identifier, target};
    }
    if (count != 0) {
      return {Status::AmbiguousOutput};
    }
  }
  return {Status::MissingOutput};
}

static bool finite(const Vec3 &v)
{
  return std::isfinite(v[0]) && std::isfinite(v[1]) && std::isfinite(v[2]);
}
static Vec3 subtract(const Vec3 &a, const Vec3 &b)
{
  return {a[0] - b[0], a[1] - b[1], a[2] - b[2]};
}
static Vec3 cross(const Vec3 &a, const Vec3 &b)
{
  return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
}
static double dot(const Vec3 &a, const Vec3 &b)
{
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}
static double length(const Vec3 &v)
{
  return std::hypot(v[0], v[1], v[2]);
}

Status validate_snapshot(const Snapshot &snapshot)
{
  if (snapshot.epoch == 0 || !std::isfinite(snapshot.time)) {
    return Status::InvalidGeometry;
  }
  std::unordered_set<uint64_t> material_ids;
  for (const MaterialRecord &material : snapshot.materials) {
    if (material.node_semantics != NodeSemantics::SourceCompatible &&
        material.node_semantics != NodeSemantics::Enhanced) { return Status::InvalidMaterial; }
    if (!material_ids.insert(material.id).second) {
      return Status::InvalidMaterial;
    }
    if (!valid_backend(material.backend)) {
      return Status::UnassignedBackend;
    }
    if (material.output.status != Status::Ready) {
      return material.output.status;
    }
    if (material.output.identifier < 0 ||
        (material.output.target != OutputTarget::All &&
         material.output.target !=
             (material.backend == Backend::Eevee ? OutputTarget::Eevee : OutputTarget::Cycles)))
    {
      return Status::InvalidMaterial;
    }
  }
  std::vector<std::pair<uint64_t, uint64_t>> identities;
  identities.reserve(snapshot.triangles.size());
  for (const Triangle &triangle : snapshot.triangles) {
    if (triangle.material_index >= snapshot.materials.size()) {
      return Status::InvalidMaterial;
    }
    if (!finite(triangle.vertices[0]) || !finite(triangle.vertices[1]) ||
        !finite(triangle.vertices[2]))
    {
      return Status::InvalidGeometry;
    }
    identities.emplace_back(triangle.instance_id, triangle.primitive_id);
  }
  std::sort(identities.begin(), identities.end());
  if (std::adjacent_find(identities.begin(), identities.end()) != identities.end()) {
    return Status::InvalidGeometry;
  }
  return Status::Ready;
}

static Status validate_query(const Snapshot &snapshot, const RayQuery &query)
{
  if (query.epoch != snapshot.epoch) {
    return Status::StaleScene;
  }
  if (!std::isfinite(query.time) || query.time != snapshot.time) {
    return Status::TimeMismatch;
  }
  if (!valid_backend(query.receiver)) {
    return Status::UnassignedBackend;
  }
  if (query.query_id == 0 || !finite(query.origin) || !finite(query.direction) ||
      length(query.direction) == 0 || !std::isfinite(length(query.direction)) ||
      !std::isfinite(query.t_min) || !std::isfinite(query.t_max) || query.t_min < 0 ||
      query.t_max < query.t_min || query.kind > RayKind::Volume)
  {
    return Status::InvalidRay;
  }
  return Status::Ready;
}

Hit intersect(const Snapshot &snapshot, const RayQuery &query)
{
  Hit result;
  result.query_id = query.query_id;
  result.epoch = snapshot.epoch;
  result.time = snapshot.time;
  result.status = validate_snapshot(snapshot);
  if (result.status != Status::Ready) {
    return result;
  }
  result.status = validate_query(snapshot, query);
  if (result.status != Status::Ready) {
    return result;
  }
  const double norm = length(query.direction);
  const Vec3 direction = {
      query.direction[0] / norm, query.direction[1] / norm, query.direction[2] / norm};
  result.status = Status::Miss;
  double nearest = query.t_max;
  for (const Triangle &triangle : snapshot.triangles) {
    const Vec3 edge1 = subtract(triangle.vertices[1], triangle.vertices[0]);
    const Vec3 edge2 = subtract(triangle.vertices[2], triangle.vertices[0]);
    const Vec3 p = cross(direction, edge2);
    const double determinant = dot(edge1, p);
    if (!finite(edge1) || !finite(edge2) || !finite(p) || !std::isfinite(determinant)) {
      result.status = Status::InvalidGeometry;
      return result;
    }
    /* No fixed world-scale epsilon: that would discard small but valid geometry. Degenerate
     * triangles and exactly parallel rays do not intersect. Robust production BVH remains P3. */
    if (determinant == 0) {
      continue;
    }
    const Vec3 from_vertex = subtract(query.origin, triangle.vertices[0]);
    const double u = dot(from_vertex, p) / determinant;
    if (!std::isfinite(u)) {
      result.status = Status::InvalidGeometry;
      return result;
    }
    if (u < 0 || u > 1) {
      continue;
    }
    const Vec3 q = cross(from_vertex, edge1);
    const double v = dot(direction, q) / determinant;
    if (!std::isfinite(v)) {
      result.status = Status::InvalidGeometry;
      return result;
    }
    if (v < 0 || u + v > 1) {
      continue;
    }
    const double distance = dot(edge2, q) / determinant;
    if (!std::isfinite(distance) || distance < query.t_min || distance > nearest) {
      continue;
    }
    if (result.status == Status::Ready && distance == nearest &&
        std::tie(triangle.instance_id, triangle.primitive_id) >=
            std::tie(result.instance_id, result.primitive_id))
    {
      continue;
    }
    nearest = distance;
    result.status = Status::Ready;
    result.instance_id = triangle.instance_id;
    result.primitive_id = triangle.primitive_id;
    result.material_index = triangle.material_index;
    result.distance = distance;
    result.barycentrics = {1 - u - v, u, v};
    const Vec3 normal = cross(edge1, edge2);
    const double normal_length = length(normal);
    if (!finite(normal) || !std::isfinite(normal_length) || normal_length == 0) {
      result.status = Status::InvalidGeometry;
      return result;
    }
    for (int i = 0; i != 3; i++) {
      result.geometric_normal[i] = normal[i] / normal_length;
    }
    for (int i = 0; i != 3; i++) {
      result.position[i] = query.origin[i] + distance * direction[i];
    }
  }
  return result;
}

EvaluationRequest request_evaluation(const Snapshot &snapshot,
                                     const RayQuery &query,
                                     const Hit &hit,
                                     const Domain domain,
                                     const std::span<const Capability> capabilities,
                                     const ShadowPolicySelection shadow_policy)
{
  EvaluationRequest request;
  request.shadow_policy = shadow_policy;
  if (!shadow_policy_valid(shadow_policy)) {
    request.status=Status::InvalidShadowPolicy;return request;
  }
  request.domain = domain;
  request.query_id = query.query_id;
  request.kind = query.kind;
  request.status = validate_snapshot(snapshot);
  if (request.status != Status::Ready) {
    return request;
  }
  request.status = validate_query(snapshot, query);
  if (request.status != Status::Ready) {
    return request;
  }
  if (hit.epoch != snapshot.epoch) {
    request.status = Status::StaleScene;
    return request;
  }
  if (hit.time != snapshot.time) {
    request.status = Status::TimeMismatch;
    return request;
  }
  if (hit.query_id != query.query_id || hit.status != Status::Ready ||
      hit.material_index >= snapshot.materials.size() || !finite(hit.position) ||
      domain > Domain::VolumeCoefficients)
  {
    request.status = Status::InvalidHit;
    return request;
  }
  const auto primitive = std::find_if(
      snapshot.triangles.begin(), snapshot.triangles.end(), [&](const Triangle &triangle) {
        return triangle.instance_id == hit.instance_id &&
               triangle.primitive_id == hit.primitive_id &&
               triangle.material_index == hit.material_index;
      });
  if (primitive == snapshot.triangles.end()) {
    request.status = Status::InvalidHit;
    return request;
  }
  const MaterialRecord &material = snapshot.materials[hit.material_index];
  if (!valid_backend(material.backend)) {
    request.status = Status::UnassignedBackend;
    return request;
  }
  if (material.output.status != Status::Ready) {
    request.status = material.output.status;
    return request;
  }
  request.backend = material.backend;
  request.epoch = snapshot.epoch;
  request.time = snapshot.time;
  request.instance_id = hit.instance_id;
  request.primitive_id = hit.primitive_id;
  request.material_id = material.id;
  request.output_identifier = material.output.identifier;
  request.node_semantics = material.node_semantics;
  request.position = hit.position;
  request.barycentrics = hit.barycentrics;
  request.geometric_normal = hit.geometric_normal;
  const double norm = length(query.direction);
  for (int i = 0; i != 3; i++) {
    request.outgoing_direction[i] = -query.direction[i] / norm;
  }
  request.status = Status::UnsupportedEvaluation;
  for (const Capability &capability : capabilities) {
    if (capability.backend == material.backend && capability.kind == query.kind &&
        capability.domain == domain)
    {
      request.status = Status::Ready;
      break;
    }
  }
  return request;
}

}  // namespace blender::render::hybrid
