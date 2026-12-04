/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

#include "hybrid_contract.hh"
#include <functional>
#include <map>
#include <mutex>
#include <optional>
#include <set>
#include <string>

namespace blender::render::hybrid {

/* Internal reference ABI. No ShaderData, evaluated ID or GPU pointer may escape
 * an adapter through these values. Not a device-resident integrator or Film. */
constexpr uint32_t HYBRID_BATCH_ABI_VERSION = 6;
enum class ResultSemantic : uint8_t { ShadowResponse, LocalEmissionRadiance, EeveeLitRadiance };
enum class ContributionOwner : uint8_t { SurfaceTransmission, EeveeSurfaceEmission, EeveeForwardLighting, EeveeDeferredSubsurface };
enum class TaskState : uint8_t { Runnable, WaitingAdapter, ReadyToResume, Resumed, Cancelled, Failed };
enum class BatchStatus : uint8_t { Accepted, InvalidInput, StaleGeneration, Backpressure, DuplicateTask, UnknownBatch, NotReady, AlreadyConsumed, RejectedResult, AdapterFailure };

struct MediumIdentity {
  uint64_t instance_id = 0;
  uint64_t material_id = 0;
  Backend backend = Backend::Unassigned;
  bool operator==(const MediumIdentity &) const = default;
};
struct PathContinuation {
  uint64_t path_id = 0;
  Vec3 throughput = {1, 1, 1};
  double mis_pdf = 1;
  double min_ray_pdf = 1;
  uint32_t rng_seed = 0, sample = 0, rng_dimension = 0;
  std::array<uint32_t, 6> bounces = {}; /* total, transparent, diffuse, glossy, transmission, volume */
  uint32_t path_flags = 0, output_label = 0, light_group = 0;
  uint64_t receiver_id = 0, light_sample_id = 0, light_link_set = 0, shadow_link_set = 0;
  double shutter_sample = 0, lens_u = 0, lens_v = 0;
  bool has_differentials = false;
  std::array<Vec3, 4> differentials = {}; /* dPdx/dPdy/dDdx/dDdy */
  std::vector<MediumIdentity> media;
  NodePathContext node_path;
  bool operator==(const PathContinuation &) const = default;
};
struct SuspendedTask {
  EvaluationRequest request;
  PathContinuation path;
};
struct TaskToken {
  uint64_t session = 0, generation = 0, batch = 0;
  uint32_t index = 0;
  bool operator==(const TaskToken &) const = default;
};
struct DispatchTask {
  TaskToken token;
  SuspendedTask saved;
};
struct AdapterResult {
  TaskToken token;
  EvaluationRequest identity;
  bool success = false;
  Vec3 transmittance = {};
  double coverage = 0;
  std::string diagnostic;
  Vec3 radiance = {};
  ResultSemantic semantic = ResultSemantic::ShadowResponse;
  ContributionOwner owner = ContributionOwner::SurfaceTransmission;
};
struct ResumeTask {
  SuspendedTask saved;
  AdapterResult result;
};
struct BatchReceipt {
  BatchStatus status = BatchStatus::InvalidInput;
  uint64_t batch = 0;
};

/* Thread-safe bookkeeping only. GPU/CPU execution is ALWAYS outside mutex_.
 * Queue capacity means explicit backpressure, never a bounce/feature limit.
 * No automatic shader retries: adapters can have externally visible side effects.
 * Lifetime: caller joins adapter work before destruction; completion by token is
 * rejected after cancel/release, including callbacks from another scheduler. */
class ReferenceScheduler {
 public:
  explicit ReferenceScheduler(size_t capacity);
  uint64_t begin_generation(uint64_t epoch, double time);
  BatchReceipt submit_batch(uint64_t generation, std::span<const SuspendedTask> tasks);
  BatchStatus dispatch_batch(uint64_t batch, const std::function<void(const DispatchTask &)> &submit);
  BatchStatus complete(const AdapterResult &result);
  std::vector<TaskState> poll_results(uint64_t batch) const;
  BatchStatus consume(const TaskToken &token, ResumeTask &out);
  size_t cancel_generation(uint64_t generation);
  BatchStatus release_batch(uint64_t batch);
  uint64_t session_id() const { return session_; }

 private:
  struct Entry {
    DispatchTask task;
    TaskState state = TaskState::Runnable;
    std::optional<AdapterResult> result;
  };
  const uint64_t session_;
  const size_t capacity_;
  mutable std::mutex mutex_;
  uint64_t generation_ = 0, epoch_ = 0, next_batch_ = 1;
  double time_ = 0;
  bool cancelled_ = true;
  size_t resident_ = 0;
  std::map<uint64_t, std::vector<Entry>> batches_;
  std::set<std::pair<uint64_t, uint64_t>> seen_tasks_;
};

}  // namespace blender::render::hybrid
