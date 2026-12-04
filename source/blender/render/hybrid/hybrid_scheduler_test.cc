/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "hybrid_scheduler.hh"
#include <barrier>
#include <cmath>
#include <iostream>
#include <limits>
#include <thread>
#include <stdexcept>
using namespace blender::render::hybrid;
static void require(bool value) { if (!value) { throw std::runtime_error("scheduler assertion"); } }
static SuspendedTask task(uint64_t id = 1)
{
  SuspendedTask t;
  auto &r = t.request;
  r.status = Status::Ready; r.backend = Backend::Eevee; r.domain = Domain::ShadowTransmittance;
  r.kind = RayKind::Shadow; r.query_id = id; r.epoch = 7; r.time = 1.25;
  r.instance_id = 18; r.primitive_id = 4; r.material_id = 11; r.output_identifier = 19;
  r.position = {1, 2, 3}; r.outgoing_direction = {0, 0, 1}; r.barycentrics = {.2,.3,.5}; r.geometric_normal = {0,0,1};
  auto &p = t.path;
  p.path_id = id; p.throughput = {.1,.25,.8}; p.mis_pdf = .33; p.min_ray_pdf = .19;
  p.rng_seed = 127; p.sample = 31; p.rng_dimension = 999; p.bounces = {64,40,4,5,8,7};
  p.path_flags = 176; p.output_label = 17; p.light_group = 4; p.receiver_id = 29;
  p.light_sample_id = 218; p.light_link_set = 9; p.shadow_link_set = 17;
  p.shutter_sample = .75; p.lens_u = .2; p.lens_v = .8; p.has_differentials = true;
  p.differentials = {{{1,2,3},{4,5,6},{.1,.2,.3},{.4,.5,.6}}};
  p.media = {{18,11,Backend::Eevee},{27,21,Backend::Cycles}};
  return t;
}
static AdapterResult result(const DispatchTask &t)
{ return {t.token, t.saved.request, true, {.1,.2,.3}, .4, "Real adapter test payload"}; }
int main()
{
  int total = 0, failures = 0;
  const auto test = [&](const char *name, auto fn) {
    total++;
    try { fn(); std::cout << "PASS " << name << '\n'; }
    catch (const std::exception &e) { failures++; std::cout << "FAIL " << name << ' ' << e.what() << '\n'; }
  };
  test("full_path_state_exact_roundtrip_and_once_only", [] {
    ReferenceScheduler s(1); auto g=s.begin_generation(7,1.25); auto t=task(); auto b=s.submit_batch(g,{&t,1});
    require(b.status==BatchStatus::Accepted); DispatchTask dispatch;
    require(s.dispatch_batch(b.batch,[&](const auto &d){dispatch=d;require(s.complete(result(d))==BatchStatus::Accepted);})==BatchStatus::Accepted);
    require(s.poll_results(b.batch)==std::vector<TaskState>{TaskState::ReadyToResume}); ResumeTask resumed;
    require(s.consume(dispatch.token,resumed)==BatchStatus::Accepted); require(resumed.saved.path==t.path);
    require(s.consume(dispatch.token,resumed)==BatchStatus::AlreadyConsumed);
    require(s.complete(result(dispatch))==BatchStatus::RejectedResult);
    require(s.release_batch(b.batch)==BatchStatus::Accepted);
    require(s.submit_batch(g,{&t,1}).status==BatchStatus::DuplicateTask);
  });
  test("capacity_backpressure_not_path_depth_limit", [] {
    ReferenceScheduler s(1);auto g=s.begin_generation(7,1.25);auto a=task(),b=task(2);
    auto first=s.submit_batch(g,{&a,1});require(first.status==BatchStatus::Accepted);
    require(s.submit_batch(g,{&b,1}).status==BatchStatus::Backpressure);
    s.cancel_generation(g);require(s.release_batch(first.batch)==BatchStatus::Accepted);
    g=s.begin_generation(7,1.25);require(s.submit_batch(g,{&b,1}).status==BatchStatus::Accepted);
  });
  test("atomic_batch_rejection_no_partial_submission", [] {
    ReferenceScheduler s(2);auto g=s.begin_generation(7,1.25);std::array a{task(),task(2)};a[1].request.backend=Backend::Unassigned;
    require(s.submit_batch(g,a).status==BatchStatus::InvalidInput);require(s.poll_results(1).empty());
    a[1]=task(2);require(s.submit_batch(g,a).status==BatchStatus::Accepted);
  });
  test("duplicate_within_batch", [] {
    ReferenceScheduler s(2);auto g=s.begin_generation(7,1.25);std::array a{task(),task()};require(s.submit_batch(g,a).status==BatchStatus::DuplicateTask);
  });
  test("no_callback_under_scheduler_lock", [] {
    ReferenceScheduler s(1);auto g=s.begin_generation(7,1.25);auto t=task();auto b=s.submit_batch(g,{&t,1});
    s.dispatch_batch(b.batch,[&](const auto &d){require(s.poll_results(b.batch)[0]==TaskState::WaitingAdapter);require(s.cancel_generation(g)==1);require(s.complete(result(d))==BatchStatus::StaleGeneration);});
    require(s.release_batch(b.batch)==BatchStatus::Accepted);
  });
  test("deterministic_waiting_cancel_late_result_reuse", [] {
    ReferenceScheduler s(1);auto g=s.begin_generation(7,1.25);auto t=task();auto b=s.submit_batch(g,{&t,1});
    std::barrier arrived(2), release(2); BatchStatus late=BatchStatus::Accepted;
    std::thread adapter([&]{s.dispatch_batch(b.batch,[&](const auto &d){arrived.arrive_and_wait();release.arrive_and_wait();late=s.complete(result(d));});});
    arrived.arrive_and_wait();require(s.poll_results(b.batch)[0]==TaskState::WaitingAdapter);
    require(s.cancel_generation(g)==1);release.arrive_and_wait();adapter.join();require(late==BatchStatus::StaleGeneration);
    require(s.release_batch(b.batch)==BatchStatus::Accepted);g=s.begin_generation(7,1.25);
    auto fresh=s.submit_batch(g,{&t,1});DispatchTask d;s.dispatch_batch(fresh.batch,[&](const auto &v){d=v;s.complete(result(v));});
    ResumeTask resumed;require(s.consume(d.token,resumed)==BatchStatus::Accepted);require(resumed.saved.path==t.path);
  });
  test("epoch_switch_invalidates_waiting_and_ready", [] {
    ReferenceScheduler s(2);auto g=s.begin_generation(7,1.25);std::array a{task(),task(2)};auto b=s.submit_batch(g,a);std::vector<DispatchTask> d;
    s.dispatch_batch(b.batch,[&](const auto &v){d.push_back(v);});s.complete(result(d[0]));
    auto next=s.begin_generation(8,2.25);require(next>g);
    require(s.poll_results(b.batch)==std::vector<TaskState>{TaskState::Cancelled,TaskState::Cancelled});
    require(s.complete(result(d[1]))==BatchStatus::StaleGeneration);ResumeTask out;
    require(s.consume(d[0].token,out)==BatchStatus::StaleGeneration);require(s.release_batch(b.batch)==BatchStatus::Accepted);
  });
  test("foreign_session_result_rejected", [] {
    ReferenceScheduler s(1),other(1);auto g=s.begin_generation(7,1.25);other.begin_generation(7,1.25);auto t=task();auto b=s.submit_batch(g,{&t,1});
    s.dispatch_batch(b.batch,[&](const auto &d){auto r=result(d);r.token.session=other.session_id();require(s.complete(r)==BatchStatus::StaleGeneration);});
  });
  test("wrong_material_time_domain_position_and_nonfinite_result_rejected", [] {
    ReferenceScheduler s(1);auto g=s.begin_generation(7,1.25);auto t=task();auto b=s.submit_batch(g,{&t,1});
    s.dispatch_batch(b.batch,[&](const auto &d){
      auto r=result(d);r.identity.material_id++;require(s.complete(r)==BatchStatus::RejectedResult);
      r=result(d);r.identity.time+=.01;require(s.complete(r)==BatchStatus::RejectedResult);
      r=result(d);r.identity.domain=Domain::ShadedRadiance;require(s.complete(r)==BatchStatus::RejectedResult);
      r=result(d);r.identity.position[0]+=1;require(s.complete(r)==BatchStatus::RejectedResult);
      r=result(d);r.transmittance[1]=NAN;require(s.complete(r)==BatchStatus::RejectedResult);
      r=result(d);r.coverage=2;require(s.complete(r)==BatchStatus::RejectedResult);
      require(s.complete(result(d))==BatchStatus::Accepted);
    });
  });
  test("release_cannot_drop_inflight_result", [] {
    ReferenceScheduler s(1);auto g=s.begin_generation(7,1.25);auto t=task();auto b=s.submit_batch(g,{&t,1});
    require(s.release_batch(b.batch)==BatchStatus::NotReady);DispatchTask d;s.dispatch_batch(b.batch,[&](const auto &v){d=v;});
    require(s.release_batch(b.batch)==BatchStatus::NotReady);s.complete(result(d));require(s.release_batch(b.batch)==BatchStatus::NotReady);
  });
  test("released_tokens_cannot_complete_new_batch", [] {
    ReferenceScheduler s(1);auto g=s.begin_generation(7,1.25);auto t=task();auto b=s.submit_batch(g,{&t,1});DispatchTask d;
    s.dispatch_batch(b.batch,[&](const auto &v){d=v;s.complete(result(v));});ResumeTask out;s.consume(d.token,out);s.release_batch(b.batch);
    t=task(2);auto fresh=s.submit_batch(g,{&t,1});require(fresh.batch!=b.batch);require(s.complete(result(d))==BatchStatus::RejectedResult);
  });
  test("failure_and_exception_are_consumed_once_not_retried", [] {
    ReferenceScheduler s(1);auto g=s.begin_generation(7,1.25);auto t=task();auto b=s.submit_batch(g,{&t,1});DispatchTask d;int runs=0;
    s.dispatch_batch(b.batch,[&](const auto &v){d=v;runs++;throw std::runtime_error("ShaderCompileFailed");});
    require(s.poll_results(b.batch)[0]==TaskState::Failed);ResumeTask out;require(s.consume(d.token,out)==BatchStatus::AdapterFailure);
    require(out.result.diagnostic=="ShaderCompileFailed");require(s.dispatch_batch(b.batch,[&](const auto &){runs++;})==BatchStatus::NotReady);
    require(runs==1);require(s.consume(d.token,out)==BatchStatus::AlreadyConsumed);require(s.release_batch(b.batch)==BatchStatus::Accepted);
  });
  test("bad_input_context_rejected", [] {
    ReferenceScheduler s(1);auto g=s.begin_generation(7,1.25);auto t=task();
    t.path.shutter_sample=1.01;require(s.submit_batch(g,{&t,1}).status==BatchStatus::InvalidInput);
    t=task();t.path.media[0].backend=Backend::Unassigned;require(s.submit_batch(g,{&t,1}).status==BatchStatus::InvalidInput);
    t=task();t.path.differentials[0][0]=NAN;require(s.submit_batch(g,{&t,1}).status==BatchStatus::InvalidInput);
    t=task();t.request.epoch=8;require(s.submit_batch(g,{&t,1}).status==BatchStatus::InvalidInput);
  });
  test("cancelled_queued_tasks_not_launched", [] {
    ReferenceScheduler s(2);auto g=s.begin_generation(7,1.25);std::array tasks{task(),task(2)};
    auto b=s.submit_batch(g,tasks);int calls=0;
    s.dispatch_batch(b.batch,[&](const auto &d){calls++;require(s.cancel_generation(g)==2);require(s.complete(result(d))==BatchStatus::StaleGeneration);});
    require(calls==1);require(s.release_batch(b.batch)==BatchStatus::Accepted);
  });
  test("old_generation_submit_rejected", [] {
    ReferenceScheduler s(1);auto g=s.begin_generation(7,1.25);s.begin_generation(7,1.25);auto t=task();require(s.submit_batch(g,{&t,1}).status==BatchStatus::StaleGeneration);
  });
  test("radiance_domain_owner_semantic_and_nonfinite_rejected", [] {
    ReferenceScheduler s(1); auto g=s.begin_generation(7,1.25); auto t=task();
    t.request.domain=Domain::ShadedRadiance; t.request.kind=RayKind::Glossy;
    auto b=s.submit_batch(g,{&t,1}); require(b.status==BatchStatus::Accepted);
    s.dispatch_batch(b.batch,[&](const auto &d){
      auto r=result(d); require(s.complete(r)==BatchStatus::RejectedResult);
      r.semantic=ResultSemantic::LocalEmissionRadiance;
      require(s.complete(r)==BatchStatus::RejectedResult);
      r.owner=ContributionOwner::EeveeSurfaceEmission; r.radiance={.4,.8,1.4};
      r.radiance[0]=NAN; require(s.complete(r)==BatchStatus::RejectedResult);
      r.radiance={.4,.8,1.4}; require(s.complete(r)==BatchStatus::Accepted);
      ResumeTask out; require(s.consume(d.token,out)==BatchStatus::Accepted);
      require(out.result.radiance==r.radiance && out.saved.path==t.path);
    });
  });
  test("shadow_domain_cannot_consume_lit_or_emission_payload", [] {
    ReferenceScheduler s(1); auto g=s.begin_generation(7,1.25); auto t=task();
    auto b=s.submit_batch(g,{&t,1});
    s.dispatch_batch(b.batch,[&](const auto &d){
      auto r=result(d); r.semantic=ResultSemantic::LocalEmissionRadiance;
      r.owner=ContributionOwner::EeveeSurfaceEmission;
      require(s.complete(r)==BatchStatus::RejectedResult);
      require(s.complete(result(d))==BatchStatus::Accepted);
    });
  });
  test("forward_lighting_semantic_not_local_emission", [] {
    ReferenceScheduler s(1); auto g=s.begin_generation(7,1.25); auto t=task();
    t.request.domain=Domain::ShadedRadiance; auto b=s.submit_batch(g,{&t,1});
    s.dispatch_batch(b.batch,[&](const auto &d){
      auto r=result(d); r.semantic=ResultSemantic::EeveeLitRadiance;
      r.owner=ContributionOwner::EeveeSurfaceEmission;
      require(s.complete(r)==BatchStatus::RejectedResult);
      r.owner=ContributionOwner::EeveeForwardLighting; r.radiance={.8,1.6,3.2};
      require(s.complete(r)==BatchStatus::Accepted); ResumeTask out;
      require(s.consume(d.token,out)==BatchStatus::Accepted);
      require(out.result.owner==ContributionOwner::EeveeForwardLighting);
      require(out.saved.path==t.path && out.result.radiance==r.radiance);
      require(s.consume(d.token,out)==BatchStatus::AlreadyConsumed);
    });
  });
  test("shadow_cannot_consume_native_forward_lighting", [] {
    ReferenceScheduler s(1); auto g=s.begin_generation(7,1.25); auto t=task();
    auto b=s.submit_batch(g,{&t,1}); s.dispatch_batch(b.batch,[&](const auto &d){
      auto r=result(d); r.semantic=ResultSemantic::EeveeLitRadiance;
      r.owner=ContributionOwner::EeveeForwardLighting;
      require(s.complete(r)==BatchStatus::RejectedResult);
      require(s.complete(result(d))==BatchStatus::Accepted);
    });
  });
  test("cycles_identity_cannot_claim_eevee_radiance_owner", [] {
    ReferenceScheduler s(1); auto g=s.begin_generation(7,1.25); auto t=task();
    t.request.domain=Domain::ShadedRadiance; t.request.backend=Backend::Cycles;
    auto b=s.submit_batch(g,{&t,1}); s.dispatch_batch(b.batch,[&](const auto &d){
      auto r=result(d); r.semantic=ResultSemantic::EeveeLitRadiance;
      r.owner=ContributionOwner::EeveeForwardLighting;
      require(s.complete(r)==BatchStatus::RejectedResult);
      r.semantic=ResultSemantic::LocalEmissionRadiance; r.owner=ContributionOwner::EeveeSurfaceEmission;
      require(s.complete(r)==BatchStatus::RejectedResult);
      r.success=false; r.diagnostic="OriginalCyclesRadianceAdapterUnavailable";
      require(s.complete(r)==BatchStatus::AdapterFailure);
    });
  });
  test("node_profile_identity_is_not_reinterpreted_on_completion", [] {
    ReferenceScheduler s(1); auto g=s.begin_generation(7,1.25); auto t=task();
    t.request.node_semantics=NodeSemantics::SourceCompatible; auto b=s.submit_batch(g,{&t,1});
    require(b.status==BatchStatus::Accepted); s.dispatch_batch(b.batch,[&](const auto &d){
      auto changed=result(d); changed.identity.node_semantics=NodeSemantics::Enhanced;
      require(s.complete(changed)==BatchStatus::RejectedResult);
      require(s.complete(result(d))==BatchStatus::Accepted);
    });
  });
  test("all_real_node_flags_and_depths_survive_suspend_resume", [] {
    ReferenceScheduler s(1); auto g=s.begin_generation(7,1.25); auto t=task();
    t.path.node_path={true,10,2,{11,7,2,3,4,1,5}};
    t.path.bounces={11,7,2,3,4,1}; auto b=s.submit_batch(g,{&t,1});
    require(b.status==BatchStatus::Accepted); s.dispatch_batch(b.batch,[&](const auto &d){
      require(d.saved.path.node_path==t.path.node_path);
      require(s.complete(result(d))==BatchStatus::Accepted); ResumeTask resumed;
      require(s.consume(d.token,resumed)==BatchStatus::Accepted); require(resumed.saved.path==t.path);
    });
  });
  test("unknown_node_profile_or_path_bits_are_explicit_errors", [] {
    ReferenceScheduler s(1); auto g=s.begin_generation(7,1.25); auto t=task();
    t.request.node_semantics=NodeSemantics(255); require(s.submit_batch(g,{&t,1}).status==BatchStatus::InvalidInput);
    t=task();t.path.node_path.available=true;t.path.node_path.visibility=64;
    require(s.submit_batch(g,{&t,1}).status==BatchStatus::InvalidInput);
    t.path.node_path.visibility=1;t.path.node_path.flags=16;
    require(s.submit_batch(g,{&t,1}).status==BatchStatus::InvalidInput);
    t=task();t.path.node_path={true,1,0,{64,40,4,5,8,7,0}};t.path.node_path.bounces[3]++;
    require(s.submit_batch(g,{&t,1}).status==BatchStatus::InvalidInput);
    t=task();t.path.node_path={true,1,0,{64,40,4,5,8,7,16777217}};
    require(s.submit_batch(g,{&t,1}).status==BatchStatus::InvalidInput);
  });
  std::cout << "TOTAL " << total << " FAILED " << failures << " SCOPE batch_state_machine_not_native_path_or_Film\n";
  return failures ? 1 : 0;
}
