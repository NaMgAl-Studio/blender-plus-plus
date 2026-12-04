/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include <atomic>
#include <bit>
#include <cmath>
#include <cstdint>
#include <limits>
#include <map>
#include <mutex>
#include <stdexcept>

namespace blender::render::hybrid {
/* P1 conservatively versions ALL geometry/material/light/world dependencies by
 * the actual full scene epoch. It is not an incremental dependency hash and
 * must not be reused for a different evaluated scene, frame or world ID. */
struct ProbeDependencies {
  uint64_t epoch = 0, world_uid = 0;
  double time = 0;
  bool operator==(const ProbeDependencies &) const = default;
};
struct ProbeTicket {
  uint64_t owner = 0, generation = 0, job = 0;
  ProbeDependencies dependencies;
  bool operator==(const ProbeTicket &) const = default;
};
/* Counts come from ORIGINAL CaptureView world/probe draw and remap sites, not
 * scene object counts or requested work. Fence is waited by the GPU owner. */
struct ProbeGpuCompletion {
  uint64_t world_faces = 0, world_remaps = 0, world_irradiance_updates = 0;
  uint64_t probe_faces = 0, probe_remaps = 0;
  bool gpu_fence_waited = false, gpu_finished = false;
};
enum class ProbePublicationStatus : uint8_t {
  Ready, Pending, Stale, Cancelled, Failed, Duplicate, UnknownTicket,
  InvalidInput, NotCompleted, StalePreview,
};
class ProbePublication {
  enum class State : uint8_t { Pending, Complete, Published, Failed };
  struct Job { ProbeTicket ticket; State state = State::Pending; };
  mutable std::mutex mutex_;
  inline static std::atomic<uint64_t> next_owner_{1};
  static uint64_t allocate_owner()
  {
    uint64_t value = next_owner_.load();
    for (;;) {
      if (!value || value == std::numeric_limits<uint64_t>::max()) {
        throw std::overflow_error("Probe owner exhausted");
      }
      if (next_owner_.compare_exchange_weak(value, value + 1)) { return value; }
    }
  }
  const uint64_t owner_ = allocate_owner();
  uint64_t generation_ = 0, next_job_ = 1;
  ProbeDependencies dependencies_;
  bool active_ = false;
  std::map<uint64_t, Job> jobs_;
  ProbeTicket published_;
  static bool valid(const ProbeDependencies &d) { return d.epoch != 0 && (std::bit_cast<uint64_t>(d.time) & 0x7ff0000000000000ULL) != 0x7ff0000000000000ULL; }
  ProbePublicationStatus find_locked(const ProbeTicket &ticket, Job *&job)
  {
    const auto found = jobs_.find(ticket.job);
    if (ticket.owner != owner_ || found == jobs_.end() || found->second.ticket != ticket) {
      return ProbePublicationStatus::UnknownTicket;
    }
    job = &found->second;
    if (!active_) { return ProbePublicationStatus::Cancelled; }
    if (ticket.generation != generation_ || ticket.dependencies != dependencies_) {
      return ProbePublicationStatus::Stale;
    }
    return ProbePublicationStatus::Ready;
  }
 public:
  ProbePublication() { if (!owner_) { throw std::overflow_error("Probe owner exhausted"); } }
  ProbePublicationStatus begin(const ProbeDependencies &dependencies)
  {
    if (!valid(dependencies)) { return ProbePublicationStatus::InvalidInput; }
    std::lock_guard lock(mutex_);
    if (generation_ == std::numeric_limits<uint64_t>::max()) {
      throw std::overflow_error("Probe generation exhausted");
    }
    dependencies_ = dependencies;
    ++generation_;
    active_ = true;
    return ProbePublicationStatus::Ready;
  }
  ProbeTicket submit()
  {
    std::lock_guard lock(mutex_);
    if (!active_) { return {}; }
    if (!next_job_) { throw std::overflow_error("Probe jobs exhausted"); }
    ProbeTicket ticket{owner_, generation_, next_job_++, dependencies_};
    jobs_.emplace(ticket.job, Job{ticket});
    return ticket;
  }
  void cancel()
  {
    std::lock_guard lock(mutex_);
    active_ = false;
  }
  ProbePublicationStatus complete(const ProbeTicket &ticket, const ProbeGpuCompletion &gpu)
  {
    std::lock_guard lock(mutex_);
    Job *job = nullptr;
    const auto status = find_locked(ticket, job);
    if (status != ProbePublicationStatus::Ready) { return status; }
    if (job->state != State::Pending) { return ProbePublicationStatus::Duplicate; }
    const bool world = gpu.world_remaps != 0 && gpu.world_remaps <= 2 &&
        gpu.world_faces == 6 * gpu.world_remaps && gpu.world_irradiance_updates == 1;
    const bool probes = gpu.probe_remaps <= std::numeric_limits<uint64_t>::max() / 6 &&
        gpu.probe_faces == 6 * gpu.probe_remaps;
    if (!gpu.gpu_fence_waited || !gpu.gpu_finished || !world || !probes) {
      job->state = State::Failed;
      return ProbePublicationStatus::Failed;
    }
    job->state = State::Complete;
    return ProbePublicationStatus::Ready;
  }
  ProbePublicationStatus publish(const ProbeTicket &ticket)
  {
    std::lock_guard lock(mutex_);
    Job *job = nullptr;
    const auto status = find_locked(ticket, job);
    if (status != ProbePublicationStatus::Ready) { return status; }
    if (job->state == State::Published) { return ProbePublicationStatus::Duplicate; }
    if (job->state == State::Failed) { return ProbePublicationStatus::Failed; }
    if (job->state != State::Complete) { return ProbePublicationStatus::NotCompleted; }
    /* Later completion must not replace a newer published job in SAME epoch. */
    if (published_.generation == ticket.generation && published_.job > ticket.job) {
      return ProbePublicationStatus::Stale;
    }
    job->state = State::Published;
    published_ = ticket;
    return ProbePublicationStatus::Ready;
  }
  ProbePublicationStatus access(const ProbeDependencies &required, const bool final_render) const
  {
    if (!valid(required)) { return ProbePublicationStatus::InvalidInput; }
    std::lock_guard lock(mutex_);
    if (published_.job && active_ && published_.generation == generation_ &&
        published_.dependencies == dependencies_ && required == dependencies_) {
      return ProbePublicationStatus::Ready;
    }
    if (!final_render && published_.job) { return ProbePublicationStatus::StalePreview; }
    if (!active_) { return ProbePublicationStatus::Cancelled; }
    return published_.job ? ProbePublicationStatus::Stale : ProbePublicationStatus::Pending;
  }
};
}  // namespace blender::render::hybrid
