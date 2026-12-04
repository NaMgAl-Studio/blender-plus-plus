/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "hybrid_scheduler.hh"
#include <atomic>
#include <cmath>
#include <set>
#include <stdexcept>

namespace blender::render::hybrid {
static std::atomic<uint64_t> next_session{1};
static bool finite_vec(const Vec3 &v)
{
  return std::isfinite(v[0]) && std::isfinite(v[1]) && std::isfinite(v[2]);
}
static bool same_identity(const EvaluationRequest &a, const EvaluationRequest &b)
{
  return a.status == b.status && a.query_id == b.query_id && a.backend == b.backend &&
         a.domain == b.domain && a.kind == b.kind && a.epoch == b.epoch && a.time == b.time &&
         a.instance_id == b.instance_id && a.primitive_id == b.primitive_id &&
         a.material_id == b.material_id && a.output_identifier == b.output_identifier &&
         a.node_semantics == b.node_semantics && a.shadow_policy == b.shadow_policy &&
         a.position == b.position && a.outgoing_direction == b.outgoing_direction &&
         a.barycentrics == b.barycentrics && a.geometric_normal == b.geometric_normal;
}
static bool valid_task(const SuspendedTask &task, uint64_t epoch, double time)
{
  const auto &r = task.request;
  const auto &p = task.path;
  if (r.status != Status::Ready || !r.query_id || !p.path_id || r.epoch != epoch ||
      r.time != time || (r.backend != Backend::Eevee && r.backend != Backend::Cycles) ||
      r.domain > Domain::VolumeCoefficients || r.kind > RayKind::Volume || !r.material_id ||
      r.output_identifier < 0 || !finite_vec(r.position) || !finite_vec(r.outgoing_direction) ||
      !finite_vec(r.barycentrics) || !finite_vec(r.geometric_normal) ||
      !finite_vec(p.throughput) || !std::isfinite(p.mis_pdf) || p.mis_pdf < 0 ||
      !std::isfinite(p.min_ray_pdf) || p.min_ray_pdf < 0 ||
      !std::isfinite(p.shutter_sample) || p.shutter_sample < 0 || p.shutter_sample > 1 ||
      !std::isfinite(p.lens_u) || p.lens_u < 0 || p.lens_u > 1 ||
      !std::isfinite(p.lens_v) || p.lens_v < 0 || p.lens_v > 1)
  { return false; }
  if ((r.node_semantics != NodeSemantics::SourceCompatible && r.node_semantics != NodeSemantics::Enhanced) ||
      !node_path_context_valid(p.node_path) || !shadow_policy_valid(r.shadow_policy)) { return false; }
  if (p.node_path.available) {
    for (size_t i = 0; i < p.bounces.size(); i++) {
      if (p.node_path.bounces[i] != p.bounces[i]) { return false; }
    }
  }
  for (const auto &v : p.differentials) { if (!finite_vec(v)) { return false; } }
  for (const auto &m : p.media) {
    if (!m.instance_id || !m.material_id ||
        (m.backend != Backend::Eevee && m.backend != Backend::Cycles)) { return false; }
  }
  return true;
}
ReferenceScheduler::ReferenceScheduler(size_t capacity)
    : session_(next_session.fetch_add(1)), capacity_(capacity)
{
  if (!capacity) { throw std::invalid_argument("Hybrid scheduler capacity must be positive"); }
}
uint64_t ReferenceScheduler::begin_generation(uint64_t epoch, double time)
{
  if (!epoch || !std::isfinite(time)) { throw std::invalid_argument("Invalid scene epoch/time"); }
  const std::lock_guard lock(mutex_);
  for (auto &[id, entries] : batches_) {
    for (auto &entry : entries) {
      if (entry.state == TaskState::Runnable || entry.state == TaskState::WaitingAdapter ||
          entry.state == TaskState::ReadyToResume) { entry.state = TaskState::Cancelled; entry.result.reset(); }
    }
  }
  generation_++; epoch_ = epoch; time_ = time; cancelled_ = false; seen_tasks_.clear();
  return generation_;
}
BatchReceipt ReferenceScheduler::submit_batch(uint64_t generation, std::span<const SuspendedTask> tasks)
{
  const std::lock_guard lock(mutex_);
  if (generation != generation_ || cancelled_) { return {BatchStatus::StaleGeneration}; }
  if (tasks.empty()) { return {BatchStatus::InvalidInput}; }
  std::set<std::pair<uint64_t, uint64_t>> identities;
  for (const auto &task : tasks) {
    if (!valid_task(task, epoch_, time_)) { return {BatchStatus::InvalidInput}; }
    if (!identities.emplace(task.path.path_id, task.request.query_id).second) {
      return {BatchStatus::DuplicateTask};
    }
  }
  for (const auto &identity : identities) {
    if (seen_tasks_.contains(identity)) { return {BatchStatus::DuplicateTask}; }
  }
  if (tasks.size() > capacity_ - resident_) { return {BatchStatus::Backpressure}; }
  const uint64_t id = next_batch_++;
  auto &entries = batches_[id]; entries.reserve(tasks.size());
  for (const auto &task : tasks) {
    entries.push_back({{{session_, generation, id, uint32_t(entries.size())}, task}, TaskState::Runnable, {}});
  }
  seen_tasks_.insert(identities.begin(), identities.end());
  resident_ += tasks.size();
  return {BatchStatus::Accepted, id};
}
BatchStatus ReferenceScheduler::dispatch_batch(uint64_t batch, const std::function<void(const DispatchTask &)> &submit)
{
  if (!submit) { return BatchStatus::InvalidInput; }
  std::vector<DispatchTask> pending;
  {
    const std::lock_guard lock(mutex_);
    const auto found = batches_.find(batch);
    if (found == batches_.end()) { return BatchStatus::UnknownBatch; }
    for (auto &entry : found->second) {
      if (entry.state == TaskState::Runnable) {
        entry.state = TaskState::WaitingAdapter; pending.push_back(entry.task);
      }
    }
  }
  for (const auto &task : pending) {
    {
      const std::lock_guard lock(mutex_);
      const auto found = batches_.find(task.token.batch);
      if (cancelled_ || task.token.generation != generation_ || found == batches_.end() ||
          task.token.index >= found->second.size() ||
          found->second[task.token.index].state != TaskState::WaitingAdapter) { continue; }
    }
    /* Cancellation can race with a dispatch already handed to an adapter. The
     * completion token still cannot mutate a cancelled generation. */
    try { submit(task); }
    catch (const std::exception &error) {
      complete({task.token, task.saved.request, false, {}, 0, error.what()});
    }
    catch (...) { complete({task.token, task.saved.request, false, {}, 0, "Unknown adapter exception"}); }
  }
  return pending.empty() ? BatchStatus::NotReady : BatchStatus::Accepted;
}
BatchStatus ReferenceScheduler::complete(const AdapterResult &result)
{
  const std::lock_guard lock(mutex_);
  const auto &token = result.token;
  if (token.session != session_ || token.generation != generation_ || cancelled_) {
    return BatchStatus::StaleGeneration;
  }
  const auto found = batches_.find(token.batch);
  if (found == batches_.end() || token.index >= found->second.size()) { return BatchStatus::RejectedResult; }
  auto &entry = found->second[token.index];
  if (entry.task.token != token || entry.state != TaskState::WaitingAdapter ||
      !same_identity(entry.task.saved.request, result.identity) ||
      (result.success && (!finite_vec(result.transmittance) || !finite_vec(result.radiance) || !std::isfinite(result.coverage) ||
                         result.coverage < 0 || result.coverage > 1)) ||
      (!result.success && result.diagnostic.empty())) { return BatchStatus::RejectedResult; }
  if (result.success &&
      ((entry.task.saved.request.domain == Domain::ShadedRadiance &&
        (entry.task.saved.request.backend != Backend::Eevee ||
        !((result.semantic == ResultSemantic::LocalEmissionRadiance &&
           result.owner == ContributionOwner::EeveeSurfaceEmission) ||
          (result.semantic == ResultSemantic::EeveeLitRadiance &&
           (result.owner == ContributionOwner::EeveeForwardLighting ||
            result.owner == ContributionOwner::EeveeDeferredSubsurface))))) ||
       (entry.task.saved.request.domain == Domain::ShadowTransmittance &&
        (result.semantic != ResultSemantic::ShadowResponse ||
         result.owner != ContributionOwner::SurfaceTransmission))))
  { return BatchStatus::RejectedResult; }
  entry.result = result;
  entry.state = result.success ? TaskState::ReadyToResume : TaskState::Failed;
  return result.success ? BatchStatus::Accepted : BatchStatus::AdapterFailure;
}
std::vector<TaskState> ReferenceScheduler::poll_results(uint64_t batch) const
{
  const std::lock_guard lock(mutex_);
  std::vector<TaskState> result;
  const auto found = batches_.find(batch);
  if (found != batches_.end()) { for (const auto &entry : found->second) { result.push_back(entry.state); } }
  return result;
}
BatchStatus ReferenceScheduler::consume(const TaskToken &token, ResumeTask &out)
{
  const std::lock_guard lock(mutex_);
  if (token.session != session_ || token.generation != generation_ || cancelled_) { return BatchStatus::StaleGeneration; }
  const auto found = batches_.find(token.batch);
  if (found == batches_.end() || token.index >= found->second.size()) { return BatchStatus::UnknownBatch; }
  auto &entry = found->second[token.index];
  if (entry.task.token != token) { return BatchStatus::RejectedResult; }
  if (entry.state == TaskState::Resumed) { return BatchStatus::AlreadyConsumed; }
  if (entry.state != TaskState::ReadyToResume && entry.state != TaskState::Failed) { return BatchStatus::NotReady; }
  out = {entry.task.saved, *entry.result};
  const bool success = entry.state == TaskState::ReadyToResume;
  entry.state = TaskState::Resumed;
  return success ? BatchStatus::Accepted : BatchStatus::AdapterFailure;
}
size_t ReferenceScheduler::cancel_generation(uint64_t generation)
{
  const std::lock_guard lock(mutex_);
  if (generation != generation_) { return 0; }
  cancelled_ = true;
  size_t count = 0;
  for (auto &[id, entries] : batches_) {
    for (auto &entry : entries) {
      if (entry.task.token.generation == generation &&
          (entry.state == TaskState::Runnable || entry.state == TaskState::WaitingAdapter || entry.state == TaskState::ReadyToResume)) {
        entry.state = TaskState::Cancelled; entry.result.reset(); count++;
      }
    }
  }
  return count;
}
BatchStatus ReferenceScheduler::release_batch(uint64_t batch)
{
  const std::lock_guard lock(mutex_);
  const auto found = batches_.find(batch);
  if (found == batches_.end()) { return BatchStatus::UnknownBatch; }
  for (const auto &entry : found->second) {
    if (entry.state != TaskState::Resumed && entry.state != TaskState::Cancelled) { return BatchStatus::NotReady; }
  }
  resident_ -= found->second.size(); batches_.erase(found);
  return BatchStatus::Accepted;
}
}  // namespace blender::render::hybrid
