/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "../hybrid_scheduler.hh"
#include <iostream>
#include <stdexcept>
#include <type_traits>
namespace h = blender::render::hybrid;
static int checks = 0;
static void check(const char *label, bool ok)
{
  if (!ok)
    throw std::runtime_error(label);
  checks++;
}
static_assert(!std::is_convertible_v<h::NodeSemantics, h::ShadowPolicy>);
int main()
{
  try {
    const h::ShadowPolicySelection source{h::ShadowPolicy::SourceCompatible, 1},
        enhanced{h::ShadowPolicy::EnhancedRGB, 1};
    check("explicit_shadow_Source_valid", h::shadow_policy_valid(source));
    check("explicit_shadow_Enhanced_valid", h::shadow_policy_valid(enhanced));
    check("old_default_Enhanced_unchanged", h::ShadowPolicySelection{} == enhanced);
    check("unknown_shadow_policy_rejected", !h::shadow_policy_valid({h::ShadowPolicy(255), 1}));
    check("version_zero_rejected",
          !h::shadow_policy_valid({h::ShadowPolicy::SourceCompatible, 0}));
    check("unknown_version_rejected", !h::shadow_policy_valid({h::ShadowPolicy::EnhancedRGB, 2}));
    check("Source_owner_full_original_map",
          h::shadow_policy_sample_owner(source) ==
              h::ShadowContributionOwner::OriginalEeveeMapFullDomain);
    check("Enhanced_owner_full_joint_segment",
          h::shadow_policy_sample_owner(enhanced) ==
              h::ShadowContributionOwner::CompleteJointSurfaceSegment);
    check("unknown_policy_no_owner_fallback",
          h::shadow_policy_sample_owner({h::ShadowPolicy(255), 1}) ==
              h::ShadowContributionOwner::Unassigned);
    check("Source_status_not_segment_label",
          h::shadow_policy_sample_status(source) == "CompleteOriginalEeveeMapShadowSample");
    check("Enhanced_status_unchanged",
          h::shadow_policy_sample_status(enhanced) == "CompleteJointSurfaceShadowSegment");
    check("source_response_complete",
          h::shadow_policy_response_valid(source,
                                          source,
                                          h::ShadowContributionOwner::OriginalEeveeMapFullDomain,
                                          "CompleteOriginalEeveeMapShadowSample"));
    check("enhanced_response_complete",
          h::shadow_policy_response_valid(enhanced,
                                          enhanced,
                                          h::ShadowContributionOwner::CompleteJointSurfaceSegment,
                                          "CompleteJointSurfaceShadowSegment"));
    check("reply_policy_swap_rejected",
          !h::shadow_policy_response_valid(source,
                                           enhanced,
                                           h::ShadowContributionOwner::OriginalEeveeMapFullDomain,
                                           "CompleteOriginalEeveeMapShadowSample"));
    check("reply_owner_swap_rejected",
          !h::shadow_policy_response_valid(source,
                                           source,
                                           h::ShadowContributionOwner::CompleteJointSurfaceSegment,
                                           "CompleteOriginalEeveeMapShadowSample"));
    check("reply_status_swap_rejected",
          !h::shadow_policy_response_valid(source,
                                           source,
                                           h::ShadowContributionOwner::OriginalEeveeMapFullDomain,
                                           "CompleteJointSurfaceShadowSegment"));
    check("reply_version_swap_rejected",
          !h::shadow_policy_response_valid(source,
                                           {h::ShadowPolicy::SourceCompatible, 2},
                                           h::ShadowContributionOwner::OriginalEeveeMapFullDomain,
                                           "CompleteOriginalEeveeMapShadowSample"));
    check("CY_path_owner_not_EV_map_reply",
          !h::shadow_policy_response_valid(source,
                                           source,
                                           h::ShadowContributionOwner::NativeCyclesShadowPath,
                                           "CompleteOriginalEeveeMapShadowSample"));
    check("ABI6_carries_shadow_selection", h::HYBRID_BATCH_ABI_VERSION == 6);
    h::Snapshot snapshot{9,
                         24.0,
                         {{7, h::Backend::Eevee, {h::Status::Ready, 1, h::OutputTarget::Eevee}}},
                         {{{h::Vec3{-2, -2, 0}, h::Vec3{2, -2, 0}, h::Vec3{0, 2, 0}}, 11, 0, 0}}};
    const h::RayQuery ray{
        9, 24.0, h::RayKind::Camera, h::Backend::Eevee, {0, 0, 1}, {0, 0, -1}, 0, 2, 23};
    const auto hit = h::intersect(snapshot, ray);
    check("actual_common_geometry_hit", hit.status == h::Status::Ready);
    const h::Capability cap{h::Backend::Eevee, h::RayKind::Camera, h::Domain::ShadedRadiance};
    for (const auto node : {h::NodeSemantics::SourceCompatible, h::NodeSemantics::Enhanced}) {
      snapshot.materials[0].node_semantics = node;
      const auto old = h::request_evaluation(snapshot, ray, hit, cap.domain, {&cap, 1});
      check("nodeprofile_does_not_select_shadow_policy",
            old.shadow_policy == enhanced && old.node_semantics == node);
      for (const auto selection : {source, enhanced}) {
        auto request = h::request_evaluation(snapshot, ray, hit, cap.domain, {&cap, 1}, selection);
        check("all_four_node_shadow_pairs_route_independently",
              request.status == h::Status::Ready && request.node_semantics == node &&
                  request.shadow_policy == selection);
        h::PathContinuation path;
        path.path_id = 29;
        h::SuspendedTask task{request, path};
        h::ReferenceScheduler scheduler(1);
        const auto generation = scheduler.begin_generation(9, 24);
        auto batch = scheduler.submit_batch(generation, {&task, 1});
        check("policy_frozen_in_real_scheduler_submission",
              batch.status == h::BatchStatus::Accepted);
        h::TaskToken token;
        auto dispatched = scheduler.dispatch_batch(batch.batch, [&](const h::DispatchTask &work) {
          token = work.token;
          h::AdapterResult response{work.token, work.saved.request, true, {}, 1, ""};
          response.semantic = h::ResultSemantic::EeveeLitRadiance;
          response.owner = h::ContributionOwner::EeveeForwardLighting;
          response.radiance = {.2, .3, .4};
          response.identity.shadow_policy = (selection == source ? enhanced : source);
          check("same_epoch_query_different_shadow_policy_rejected",
                scheduler.complete(response) == h::BatchStatus::RejectedResult);
          response.identity = work.saved.request;
          response.identity.shadow_policy.version = 2;
          check("same_epoch_query_different_shadow_version_rejected",
                scheduler.complete(response) == h::BatchStatus::RejectedResult);
          response.identity = work.saved.request;
          check("exact_policy_result_accepted",
                scheduler.complete(response) == h::BatchStatus::Accepted);
        });
        check("scheduler_dispatch_not_under_adapter_lock", dispatched == h::BatchStatus::Accepted);
        h::ResumeTask resumed;
        check("same_policy_resumed_once",
              scheduler.consume(token, resumed) == h::BatchStatus::Accepted &&
                  resumed.saved.request.shadow_policy == selection &&
                  resumed.saved.request.node_semantics == node);
        check("policy_batch_released",
              scheduler.release_batch(batch.batch) == h::BatchStatus::Accepted);
      }
    }
    auto invalid = h::request_evaluation(
        snapshot, ray, hit, cap.domain, {&cap, 1}, {h::ShadowPolicy(255), 1});
    check("invalid_policy_request_not_ready", invalid.status == h::Status::InvalidShadowPolicy);
    invalid = h::request_evaluation(
        snapshot, ray, hit, cap.domain, {&cap, 1}, {h::ShadowPolicy::SourceCompatible, 2});
    check("invalid_version_request_not_ready", invalid.status == h::Status::InvalidShadowPolicy);
    auto valid = h::request_evaluation(snapshot, ray, hit, cap.domain, {&cap, 1}, source);
    valid.shadow_policy.version = 0;
    h::PathContinuation path;
    path.path_id = 31;
    h::SuspendedTask task{valid, path};
    h::ReferenceScheduler scheduler(1);
    const auto generation = scheduler.begin_generation(9, 24);
    check("invalid_policy_task_not_submitted",
          scheduler.submit_batch(generation, {&task, 1}).status == h::BatchStatus::InvalidInput);
    std::cout << "PASS_EXPLICIT_SHADOW_POLICY_IDENTITY_AND_SCHEDULER_NOT_RENDERING_OR_P1 "
              << checks << "\n";
    return 0;
  }
  catch (const std::exception &e) {
    std::cerr << "FAIL_SHADOW_POLICY_IDENTITY " << checks << " " << e.what() << "\n";
    return 1;
  }
}
