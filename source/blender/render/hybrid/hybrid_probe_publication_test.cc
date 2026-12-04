/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "hybrid_probe_publication.hh"
#include <barrier>
#include <iostream>
#include <thread>
#include <vector>
using namespace blender::render::hybrid;
static void require(bool value) { if (!value) { throw std::runtime_error("probe publication assertion"); } }
using S = ProbePublicationStatus;
static ProbeDependencies deps() { return {41, (uint64_t(1)<<63)+17, 23.999}; }
static ProbeGpuCompletion gpu() { return {6,1,1,12,2,true,true}; }
int main()
{
  int tests=0,failures=0;
  const auto test=[&](const char *name,auto fn) {
    ++tests;try{fn();std::cout<<"PASS "<<name<<'\n';}
    catch(const std::exception &e){++failures;std::cout<<"FAIL "<<name<<" "<<e.what()<<'\n';}
  };
  test("pending_has_no_final_or_preview", [] { ProbePublication p;require(p.begin(deps())==S::Ready); require(p.access(deps(),true)==S::Pending);require(p.access(deps(),false)==S::Pending); });
  test("real_complete_private_not_published", [] { ProbePublication p;p.begin(deps());auto t=p.submit();require(t.owner&&t.generation&&t.job);require(p.complete(t,gpu())==S::Ready);require(p.access(deps(),true)==S::Pending); });
  test("complete_then_publish_then_final", [] { ProbePublication p;p.begin(deps());auto t=p.submit();p.complete(t,gpu());require(p.publish(t)==S::Ready);require(p.access(deps(),true)==S::Ready); });
  test("publish_before_gpu_completion_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();require(p.publish(t)==S::NotCompleted);require(p.access(deps(),true)==S::Pending); });
  test("duplicate_completion_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();p.complete(t,gpu());require(p.complete(t,gpu())==S::Duplicate); });
  test("duplicate_publication_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();p.complete(t,gpu());p.publish(t);require(p.publish(t)==S::Duplicate); });
  test("no_gpu_fence_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();auto g=gpu();g.gpu_fence_waited=false;require(p.complete(t,g)==S::Failed);require(p.publish(t)==S::Failed); });
  test("server_side_fence_without_CPU_finish_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();auto g=gpu();g.gpu_finished=false;require(p.complete(t,g)==S::Failed); });
  test("no_real_world_capture_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();auto g=gpu();g.world_faces=g.world_remaps=g.world_irradiance_updates=0;require(p.complete(t,g)==S::Failed); });
  test("partial_world_faces_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();auto g=gpu();g.world_faces=5;require(p.complete(t,g)==S::Failed); });
  test("missing_world_remap_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();auto g=gpu();g.world_remaps=0;require(p.complete(t,g)==S::Failed); });
  test("missing_world_irradiance_update_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();auto g=gpu();g.world_irradiance_updates=0;require(p.complete(t,g)==S::Failed); });
  test("partial_sphere_probe_faces_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();auto g=gpu();--g.probe_faces;require(p.complete(t,g)==S::Failed); });
  test("probe_counter_overflow_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();auto g=gpu();g.probe_remaps=UINT64_MAX;require(p.complete(t,g)==S::Failed); });
  test("world_two_real_lightpath_captures", [] { ProbePublication p;p.begin(deps());auto t=p.submit();auto g=gpu();g.world_faces=12;g.world_remaps=2;require(p.complete(t,g)==S::Ready);require(p.publish(t)==S::Ready); });
  test("no_local_probe_is_legal", [] { ProbePublication p;p.begin(deps());auto t=p.submit();auto g=gpu();g.probe_faces=g.probe_remaps=0;require(p.complete(t,g)==S::Ready); });
  test("epoch_zero_refused", [] { ProbePublication p;auto d=deps();d.epoch=0;require(p.begin(d)==S::InvalidInput);require(p.submit().job==0); });
  test("default_world_UID_zero_legal", [] { ProbePublication p;auto d=deps();d.world_uid=0;require(p.begin(d)==S::Ready);auto t=p.submit();require(t.dependencies.world_uid==0); });
  test("NaN_dependency_refused_even_fastfp", [] { ProbePublication p;auto d=deps();d.time=std::numeric_limits<double>::quiet_NaN();require(p.begin(d)==S::InvalidInput); });
  test("infinite_dependency_refused_even_fastfp", [] { ProbePublication p;auto d=deps();d.time=std::numeric_limits<double>::infinity();require(p.begin(d)==S::InvalidInput);d.time=-d.time;require(p.access(d,true)==S::InvalidInput); });
  test("uint64_dependencies_exact", [] { ProbePublication p;auto d=deps();d.epoch=UINT64_MAX;d.world_uid=UINT64_MAX-1;p.begin(d);auto t=p.submit();require(t.dependencies==d);p.complete(t,gpu());p.publish(t);require(p.access(d,true)==S::Ready); });
  test("counterfeit_owner_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();++t.owner;require(p.complete(t,gpu())==S::UnknownTicket); });
  test("counterfeit_generation_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();++t.generation;require(p.complete(t,gpu())==S::UnknownTicket); });
  test("counterfeit_job_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();++t.job;require(p.complete(t,gpu())==S::UnknownTicket); });
  test("counterfeit_world_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();++t.dependencies.world_uid;require(p.complete(t,gpu())==S::UnknownTicket); });
  test("counterfeit_time_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();t.dependencies.time+=.125;require(p.complete(t,gpu())==S::UnknownTicket); });
  test("cross_queue_ticket_refused", [] { ProbePublication p,q;p.begin(deps());q.begin(deps());auto t=p.submit();require(q.complete(t,gpu())==S::UnknownTicket); });
  test("cancelled_late_completion_and_publish_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();p.cancel();require(p.complete(t,gpu())==S::Cancelled);require(p.publish(t)==S::Cancelled);require(p.access(deps(),true)==S::Cancelled); });
  test("old_epoch_late_completion_refused", [] { ProbePublication p;p.begin(deps());auto t=p.submit();auto d=deps();++d.epoch;p.begin(d);require(p.complete(t,gpu())==S::Stale);require(p.publish(t)==S::Stale); });
  test("same_dependency_new_generation_old_task_stale", [] { ProbePublication p;p.begin(deps());auto t=p.submit();p.begin(deps());require(p.complete(t,gpu())==S::Stale); });
  test("old_world_new_frame_cannot_satisfy_final", [] { ProbePublication p;p.begin(deps());auto t=p.submit();p.complete(t,gpu());p.publish(t);auto d=deps();++d.world_uid;d.time+=1;p.begin(d);require(p.access(d,true)==S::Stale);require(p.access(d,false)==S::StalePreview);require(p.access(deps(),true)==S::Stale); });
  test("old_ready_preview_does_not_claim_current", [] { ProbePublication p;p.begin(deps());auto t=p.submit();p.complete(t,gpu());p.publish(t);p.cancel();require(p.access(deps(),false)==S::StalePreview);require(p.access(deps(),true)==S::Cancelled); });
  test("same_epoch_out_of_order_old_publish_refused", [] { ProbePublication p;p.begin(deps());auto a=p.submit(),b=p.submit();p.complete(b,gpu());p.publish(b);p.complete(a,gpu());require(p.publish(a)==S::Stale);require(p.access(deps(),true)==S::Ready); });
  test("real_async_late_job_after_epoch_change", [] { ProbePublication p;p.begin(deps());auto t=p.submit();std::barrier entered(2),release(2);S result=S::Ready;std::thread worker([&]{entered.arrive_and_wait();release.arrive_and_wait();result=p.complete(t,gpu());});entered.arrive_and_wait();auto d=deps();++d.epoch;p.begin(d);release.arrive_and_wait();worker.join();require(result==S::Stale);require(p.access(d,true)==S::Pending); });
  test("real_async_delayed_publish_final_waits", [] { ProbePublication p;p.begin(deps());auto t=p.submit();std::barrier complete(2),release(2);S result=S::Failed;std::thread worker([&]{p.complete(t,gpu());complete.arrive_and_wait();release.arrive_and_wait();result=p.publish(t);});complete.arrive_and_wait();require(p.access(deps(),true)==S::Pending);release.arrive_and_wait();worker.join();require(result==S::Ready&&p.access(deps(),true)==S::Ready); });
  test("concurrent_complete_once_only", [] { ProbePublication p;p.begin(deps());auto t=p.submit();std::vector<std::thread> workers;std::atomic<int> ready=0,duplicate=0;for(int i=0;i<8;i++)workers.emplace_back([&]{auto s=p.complete(t,gpu());ready+=s==S::Ready;duplicate+=s==S::Duplicate;});for(auto &w:workers)w.join();require(ready==1&&duplicate==7); });
  std::cout<<"RESULT "<<tests-failures<<"/"<<tests<<" PASS; NOT renderer/phase acceptance\n";
  return failures?1:0;
}
