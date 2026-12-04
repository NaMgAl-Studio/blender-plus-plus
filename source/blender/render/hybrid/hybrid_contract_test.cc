/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "hybrid_contract.hh"

#include <algorithm>
#include <cmath>
#include <functional>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <utility>

using namespace blender::render::hybrid;

static void require(const bool value, const char *message)
{
  if (!value) {
    throw std::runtime_error(message);
  }
}
static void near(const double actual, const double expected, const double tolerance = 1e-10)
{
  require(std::isfinite(actual) && std::abs(actual - expected) <= tolerance, "numeric mismatch");
}
static MaterialRecord material(const uint64_t id, const Backend backend)
{
  const OutputTarget target = backend == Backend::Eevee ? OutputTarget::Eevee :
                                                          OutputTarget::Cycles;
  return {id, backend, {Status::Ready, int(id), target}};
}
static Triangle triangle(const double z, const uint32_t material_index = 0)
{
  return {{{{-2, -2, z}, {2, -2, z}, {0, 2, z}}}, 10, 20, material_index};
}
static Snapshot scene()
{
  return {7, 1.25, {material(11, Backend::Eevee), material(22, Backend::Cycles)}, {triangle(2)}};
}
static RayQuery ray()
{
  return {7, 1.25, RayKind::Camera, Backend::Cycles, {0, 0, 0}, {0, 0, 1}, 0.001, 100, 1};
}

int main()
{
  const std::pair<const char *, std::function<void()>> tests[] = {
      {"exact_output_overrides_all",
       [] {
         const OutputCandidate outputs[] = {{1, OutputTarget::All, true},
                                            {2, OutputTarget::Eevee, true},
                                            {3, OutputTarget::Cycles, true}};
         require(select_output(Backend::Eevee, outputs).identifier == 2, "EV output");
         require(select_output(Backend::Cycles, outputs).identifier == 3, "CY output");
       }},
      {"all_output_fallback_is_explicit",
       [] {
         const OutputCandidate outputs[] = {{9, OutputTarget::All, true}};
         const auto selection = select_output(Backend::Cycles, outputs);
         require(selection.status == Status::Ready && selection.target == OutputTarget::All,
                 "ALL selection");
       }},
      {"opposite_output_never_used",
       [] {
         const OutputCandidate outputs[] = {{9, OutputTarget::Eevee, true}};
         require(select_output(Backend::Cycles, outputs).status == Status::MissingOutput,
                 "No opposite-target fallback");
       }},
      {"unassigned_backend_rejected",
       [] {
         require(select_output(Backend::Unassigned, {}).status == Status::UnassignedBackend,
                 "No inference from global engine");
       }},
      {"ambiguous_outputs_rejected",
       [] {
         const OutputCandidate outputs[] = {{1, OutputTarget::Eevee, true},
                                            {2, OutputTarget::Eevee, true}};
         require(select_output(Backend::Eevee, outputs).status == Status::AmbiguousOutput,
                 "Do not silently pick one active output");
         const OutputCandidate inactive[] = {{1, OutputTarget::All, false},
                                             {2, OutputTarget::All, false}};
         require(select_output(Backend::Cycles, inactive).status == Status::AmbiguousOutput,
                 "Do not silently pick one inactive output");
       }},
      {"unique_active_and_single_inactive_outputs",
       [] {
         const OutputCandidate outputs[] = {{1, OutputTarget::Eevee, false},
                                            {2, OutputTarget::Eevee, true}};
         require(select_output(Backend::Eevee, outputs).identifier == 2, "active preference");
         const OutputCandidate inactive[] = {{3, OutputTarget::Cycles, false}};
         require(select_output(Backend::Cycles, inactive).identifier == 3, "single inactive");
       }},
      {"four_way_geometry_visibility_not_shadow_shading",
       [] {
         for (const auto receiver : {Backend::Eevee, Backend::Cycles}) {
           for (const auto caster : {Backend::Eevee, Backend::Cycles}) {
             auto s = scene();
             s.materials[0] = material(11, caster);
             auto q = ray();
             q.receiver = receiver;
             q.kind = RayKind::Shadow;
             const Hit hit = intersect(s, q);
             require(hit.status == Status::Ready, "Opposite backend must remain visible");
             near(hit.distance, 2);
             require(s.materials[hit.material_index].backend == caster, "caster identity");
             require(request_evaluation(s, q, hit, Domain::ShadowTransmittance, {}).status ==
                         Status::UnsupportedEvaluation,
                     "A geometric hit cannot silently become opaque or a shadow result");
           }
         }
       }},
      {"nearest_hit_across_material_backends",
       [] {
         auto s = scene();
         auto back = triangle(4, 1);
         back.primitive_id = 21;
         s.triangles.insert(s.triangles.begin(), back);
         const auto hit = intersect(s, ray());
         require(hit.status == Status::Ready && hit.material_index == 0, "nearest EV hit");
       }},
      {"same_instance_two_material_faces",
       [] {
         auto s = scene();
         auto left = triangle(2, 0), right = triangle(2, 1);
         for (auto &v : left.vertices) {
           v[0] -= 3;
         }
         for (auto &v : right.vertices) {
           v[0] += 3;
         }
         right.primitive_id = 21;
         s.triangles = {left, right};
         auto q = ray();
         q.origin[0] = -3;
         require(intersect(s, q).material_index == 0, "left EV face");
         q.origin[0] = 3;
         const auto hit = intersect(s, q);
         require(hit.status == Status::Ready && hit.material_index == 1, "right CY face");
       }},
      {"bounded_ray_and_miss",
       [] {
         auto q = ray();
         q.t_max = 1.9;
         require(intersect(scene(), q).status == Status::Miss, "bounded interval");
         q.t_min = 0;
         q.t_max = 10;
         q.origin[0] = 10;
         require(intersect(scene(), q).status == Status::Miss, "spatial miss");
       }},
      {"nonunit_direction_has_world_distance",
       [] {
         auto q = ray();
         q.direction = {0, 0, 7};
         const auto hit = intersect(scene(), q);
         require(hit.status == Status::Ready, "nonunit hit");
         near(hit.distance, 2);
         near(hit.position[2], 2);
         near(hit.barycentrics[0] + hit.barycentrics[1] + hit.barycentrics[2], 1);
       }},
      {"stale_scene_and_mismatched_time_rejected",
       [] {
         auto q = ray();
         q.epoch = 6;
         require(intersect(scene(), q).status == Status::StaleScene, "epoch");
         q.epoch = 7;
         q.time += 0.1;
         require(intersect(scene(), q).status == Status::TimeMismatch, "time");
       }},
      {"invalid_material_and_duplicate_identity_rejected",
       [] {
         auto s = scene();
         s.triangles[0].material_index = 99;
         require(intersect(s, ray()).status == Status::InvalidMaterial, "bad material index");
         s = scene();
         s.materials[1].id = s.materials[0].id;
         require(validate_snapshot(s) == Status::InvalidMaterial, "material ID collision");
         s = scene();
         s.triangles.push_back(s.triangles[0]);
         require(validate_snapshot(s) == Status::InvalidGeometry, "primitive ID collision");
       }},
      {"invalid_rays_rejected",
       [] {
         auto q = ray();
         q.direction = {0, 0, 0};
         require(intersect(scene(), q).status == Status::InvalidRay, "zero direction");
         q = ray();
         q.origin[0] = std::numeric_limits<double>::quiet_NaN();
         require(intersect(scene(), q).status == Status::InvalidRay, "NaN origin");
         q = ray();
         q.t_min = -1;
         require(intersect(scene(), q).status == Status::InvalidRay, "negative interval");
       }},
      {"small_geometry_not_discarded_by_absolute_epsilon",
       [] {
         auto s = scene();
         for (auto &v : s.triangles[0].vertices) {
           v[0] *= 1e-9;
           v[1] *= 1e-9;
         }
         require(intersect(s, ray()).status == Status::Ready, "tiny triangle");
       }},
      {"large_world_translation",
       [] {
         auto s = scene();
         for (auto &v : s.triangles[0].vertices) {
           v[0] += 1e9;
         }
         auto q = ray();
         q.origin[0] += 1e9;
         const auto hit = intersect(s, q);
         require(hit.status == Status::Ready, "large coordinates");
         near(hit.distance, 2);
       }},
      {"backface_geometry_is_not_hidden",
       [] {
         auto s = scene();
         std::swap(s.triangles[0].vertices[0], s.triangles[0].vertices[1]);
         require(intersect(s, ray()).status == Status::Ready, "backface hit");
       }},
      {"tie_breaking_stable_under_order_change",
       [] {
         auto s = scene();
         auto other = s.triangles[0];
         other.instance_id = 5;
         s.triangles.push_back(other);
         require(intersect(s, ray()).instance_id == 5, "stable identity tie break");
         std::reverse(s.triangles.begin(), s.triangles.end());
         require(intersect(s, ray()).instance_id == 5, "order-independent tie break");
       }},
      {"secondary_hit_routes_to_hit_material_not_receiver",
       [] {
         auto s = scene();
         auto q = ray();
         q.kind = RayKind::Glossy;
         const Capability capability[] = {
             {Backend::Eevee, RayKind::Glossy, Domain::ShadedRadiance}};
         const auto request = request_evaluation(
             s, q, intersect(s, q), Domain::ShadedRadiance, capability);
         require(request.status == Status::Ready && request.backend == Backend::Eevee,
                 "secondary EV routing");
         require(request.material_id == 11 && request.output_identifier == 11, "actual identity");
         near(request.outgoing_direction[2], -1);
       }},
      {"capabilities_do_not_leak_between_domains_or_ray_kinds",
       [] {
         const auto s = scene();
         auto q = ray();
         const Capability capability[] = {{Backend::Eevee, RayKind::Camera, Domain::Closure}};
         require(request_evaluation(s, q, intersect(s, q), Domain::ShadedRadiance, capability)
                         .status == Status::UnsupportedEvaluation,
                 "closure is not shaded radiance");
         q.kind = RayKind::Shadow;
         require(request_evaluation(s, q, intersect(s, q), Domain::Closure, capability).status ==
                     Status::UnsupportedEvaluation,
                 "camera support does not imply shadow support");
       }},
      {"stale_and_foreign_hits_rejected",
       [] {
         const auto s = scene();
         const auto q = ray();
         auto hit = intersect(s, q);
         hit.epoch--;
         require(request_evaluation(s, q, hit, Domain::Closure, {}).status == Status::StaleScene,
                 "old hit");
         hit = intersect(s, q);
         hit.material_index = 1;
         require(request_evaluation(s, q, hit, Domain::Closure, {}).status == Status::InvalidHit,
                 "foreign material on primitive");
       }},
      {"foreign_query_hit_rejected",
       [] {
         const auto s = scene();
         auto q = ray();
         const auto hit = intersect(s, q);
         q.query_id = 99;
         require(request_evaluation(s, q, hit, Domain::Closure, {}).status == Status::InvalidHit,
                 "query identity must match even within one epoch");
       }},
      {"node_semantics_profile_routes_with_material_not_view",
       [] {
         auto s = scene(); auto q = ray(); auto hit = intersect(s, q);
         const Capability cap{s.materials[hit.material_index].backend, q.kind, Domain::ShadowTransmittance};
         s.materials[hit.material_index].node_semantics = NodeSemantics::SourceCompatible;
         auto request = request_evaluation(s,q,hit,cap.domain,{&cap,1});
         require(request.status==Status::Ready && request.node_semantics==NodeSemantics::SourceCompatible, "source profile lost");
         s.materials[hit.material_index].node_semantics = NodeSemantics::Enhanced;
         request = request_evaluation(s,q,hit,cap.domain,{&cap,1});
         require(request.status==Status::Ready && request.node_semantics==NodeSemantics::Enhanced, "enhanced profile lost");
       }},
      {"unknown_node_semantics_is_invalid_material",
       [] {
         auto s=scene();s.materials[0].node_semantics=NodeSemantics(255);
         require(validate_snapshot(s)==Status::InvalidMaterial, "unknown profile accepted");
       }},
      {"node_depth_binary32_boundary_is_explicit",
       [] {
         NodePathContext c{true,1,0,{16777216,7,2,3,4,1,5}};
         require(node_path_context_valid(c), "exact binary32 boundary rejected");
         c.visibility=32;require(!node_path_context_valid(c), "shadow increment would silently round");
         c.visibility=1;c.flags=8;require(!node_path_context_valid(c), "emission increment would silently round");
         c.flags=0;c.bounces[0]--;require(node_path_context_valid(c), "largest shadow-compatible exact depth rejected");
         c.bounces[6]=16777217;require(!node_path_context_valid(c), "portal depth silently rounded");
       }},
      {"nonfinite_geometry_rejected",
       [] {
         auto s = scene();
         s.triangles[0].vertices[0][0] = std::numeric_limits<double>::infinity();
         require(intersect(s, ray()).status == Status::InvalidGeometry, "infinite vertex");
       }},
  };
  int failures = 0;
  for (const auto &[name, test] : tests) {
    try {
      test();
      std::cout << "PASS " << name << '\n';
    }
    catch (const std::exception &error) {
      failures++;
      std::cout << "FAIL " << name << ": " << error.what() << '\n';
    }
  }
  std::cout << "TOTAL " << std::size(tests) << " FAILED " << failures
            << " SCOPE contract_geometry_routing_only_not_hybrid_rendering\n";
  return failures == 0 ? 0 : 1;
}
