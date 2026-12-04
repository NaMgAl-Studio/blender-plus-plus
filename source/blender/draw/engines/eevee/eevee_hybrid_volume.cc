/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "eevee_hybrid_volume.hh"
#include "eevee_hybrid_volume_uuid.hh"
#include "eevee_instance.hh"
#include "BLI_serialize.hh"
#include "GPU_capabilities.hh"
#include "GPU_state.hh"
#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <stdexcept>
#include <tuple>
namespace blender::eevee {
namespace json = io::serialize;
HybridVolumeNativeObserver::~HybridVolumeNativeObserver()
{
  if (header_) { GPU_storagebuf_free(header_); }
  if (evaluations_) { GPU_storagebuf_free(evaluations_); }
  if (phases_) { GPU_storagebuf_free(phases_); }
}
void HybridVolumeNativeObserver::report()
{
  if (output_directory_.empty()) { return; }
  json::DictionaryValue r;
  r.append_str("status", failed_ ? "FAILED_NATIVE_VOLUME_OBSERVER" :
      completed_.size() == samples_.size() ? "CAPTURED_NATIVE_FROXELS_ONLY_NOT_QUERY_MIXED_OR_P1" :
                                            "WAITING_NATIVE_VOLUME_SAMPLES");
  r.append_str("scope", "Original GPU eval_froxel/closure sidecar before medium blending/UFLOAT; not common medium identity, arbitrary point query, mixed integration or image acceptance");
  r.append_int("abi", 1);
  r.append_bool("p1_complete", false);
  r.append_bool("common_medium_identity_authorized", false);
  r.append_str("failure", failure_);
  r.append_int("evaluation_record_bytes", sizeof(HybridVolumeNativeEvaluation));
  r.append_int("phase_record_bytes", sizeof(HybridVolumeNativePhase));
  r.append_int("overflow_replays", total_replays_);
  auto requested = r.append_array("requested_samples");
  for (uint32_t x : samples_) { requested->append_int(x); }
  auto done = r.append_array("captured_samples");
  for (uint32_t x : completed_) { done->append_int(x); }
  auto selection = r.append_array("native_cell_selection");
  selection->append_int(selection_.y); selection->append_int(selection_.z); selection->append_int(selection_.w);
  std::ofstream out(std::filesystem::u8path(output_directory_) / "observer-status.json");
  json::JsonFormatter().serialize(out, r);
  if (!out) { throw std::runtime_error("NativeVolumeObserverStatusWriteFailed"); }
}
void HybridVolumeNativeObserver::fail(const std::string &reason)
{
  failed_ = true; failure_ = reason; selection_.x = 0; report();
}
void HybridVolumeNativeObserver::allocate()
{
  const uint64_t evaluation_bytes = uint64_t(capacity_.x) * sizeof(HybridVolumeNativeEvaluation);
  const uint64_t phase_bytes = uint64_t(capacity_.y) * sizeof(HybridVolumeNativePhase);
  if (capacity_.x < 1 || capacity_.y < 1 ||
      evaluation_bytes > GPU_max_storage_buffer_size() || phase_bytes > GPU_max_storage_buffer_size()) {
    throw std::runtime_error("NativeVolumeObserverStorageCapacityUnsupported");
  }
  if (evaluations_) { GPU_storagebuf_free(evaluations_); evaluations_ = nullptr; }
  if (phases_) { GPU_storagebuf_free(phases_); phases_ = nullptr; }
  evaluations_ = GPU_storagebuf_create_ex(size_t(evaluation_bytes), nullptr, GPU_USAGE_DYNAMIC, "Native EV volume evaluations");
  phases_ = GPU_storagebuf_create_ex(size_t(phase_bytes), nullptr, GPU_USAGE_DYNAMIC, "Native EV volume individual phases");
  if (!evaluations_ || !phases_) { throw std::runtime_error("NativeVolumeObserverStorageAllocationFailed"); }
  evaluation_data_.resize(capacity_.x); phase_data_.resize(capacity_.y);
}
void HybridVolumeNativeObserver::configure(Instance &inst)
{
  if (configured_) { return; }
  configured_ = true;
  const char *path = std::getenv("BLENDERPP_P1_EV_VOLUME_OBSERVER");
  if (!path || !path[0]) { return; }
  /* No implicit mutation of viewport, queries, baking or time/lens semantics. */
  if (inst.is_viewport() || inst.is_hybrid_query || inst.is_baking() ||
      (inst.scene->r.mode & R_MBLUR)) {
    throw std::runtime_error("NativeVolumeObserverRequiresStaticOriginalRender");
  }
  std::ifstream input(std::filesystem::u8path(path));
  const auto value = json::JsonFormatter().deserialize(input);
  const auto *dict = value ? value->as_dictionary_value() : nullptr;
  if (!dict || dict->lookup_int("abi") != 1 || !dict->lookup_str("output_directory")) {
    throw std::runtime_error("NativeVolumeObserverInvalidConfiguration");
  }
  const auto output = std::filesystem::u8path(std::string(*dict->lookup_str("output_directory")));
  if (!output.is_absolute() || std::filesystem::exists(output)) {
    throw std::runtime_error("NativeVolumeObserverRequiresNewAbsoluteDirectory");
  }
  const auto *samples = dict->lookup_array("samples");
  const auto *cell = dict->lookup_array("cell");
  const auto capacity = dict->lookup_int("initial_capacity");
  if (!samples || samples->elements().is_empty() || !cell || cell->elements().size() != 3 ||
      !capacity || *capacity < 1 || *capacity > INT_MAX) {
    throw std::runtime_error("NativeVolumeObserverInvalidSampleCellOrCapacity");
  }
  for (const auto &v : samples->elements()) {
    const auto *n = v->as_int_value();
    if (!n || n->value() < 0 || uint64_t(n->value()) >= inst.sampling.sample_count()) {
      throw std::runtime_error("NativeVolumeObserverSampleOutsideActualSequence");
    }
    samples_.push_back(uint32_t(n->value()));
  }
  std::sort(samples_.begin(), samples_.end());
  if (std::adjacent_find(samples_.begin(), samples_.end()) != samples_.end()) {
    throw std::runtime_error("NativeVolumeObserverDuplicateSample");
  }
  for (int i = 0; i < 3; i++) {
    const auto *n = cell->elements()[i]->as_int_value();
    if (!n || n->value() < (i == 2 ? -1 : 0) || n->value() > INT_MAX) {
      throw std::runtime_error("NativeVolumeObserverInvalidNativeCell");
    }
    selection_[i + 1] = int(n->value());
  }
  capacity_ = int2(int(*capacity));
  allocate();
  header_ = GPU_storagebuf_create_ex(sizeof(counts_), &counts_, GPU_USAGE_DYNAMIC, "Native EV volume header");
  if (!header_) { throw std::runtime_error("NativeVolumeObserverHeaderAllocationFailed"); }
  std::filesystem::create_directory(output);
  output_directory_ = std::string(*dict->lookup_str("output_directory")); enabled_ = true; report();
}
void HybridVolumeNativeObserver::begin_sample(uint32_t sample)
{
  sample_ = int(sample); replays_ = 0; overflow_evaluations_.clear();
  selection_.x = healthy() && std::binary_search(samples_.begin(), samples_.end(), sample) ? 1 : 0;
  if (selection_.x && std::find(completed_.begin(), completed_.end(), sample) != completed_.end()) {
    fail("NativeVolumeObserverDuplicateNativeSample"); return;
  }
  counts_ = {}; GPU_storagebuf_update(header_, &counts_);
}
/* Raw observation order may vary across GPU invocations. Authenticate stored
 * overflow prefixes by actual cell/resource/material/sample, NOT atomic index. */
static auto observation_key(const HybridVolumeNativeEvaluation &v)
{
  return std::tuple(v.froxel_sample.x, v.froxel_sample.y, v.froxel_sample.z,
                    v.froxel_sample.w, v.identity.y, v.identity.z, v.identity.w);
}
bool HybridVolumeNativeObserver::read_and_grow()
{
  if (!selection_.x) { return false; }
  GPU_memory_barrier(GPU_BARRIER_SHADER_STORAGE | GPU_BARRIER_BUFFER_UPDATE);
  GPU_storagebuf_read(header_, &counts_);
  GPU_storagebuf_read(evaluations_, evaluation_data_.data());
  if (counts_.evaluation_overflow != (counts_.evaluations > uint(capacity_.x) ? counts_.evaluations - uint(capacity_.x) : 0u) ||
      counts_.phase_overflow != (counts_.phases > uint(capacity_.y) ? counts_.phases - uint(capacity_.y) : 0u)) {
    fail("NativeVolumeObserverGPUCounterMismatch"); return false;
  }
  const size_t size = std::min(counts_.evaluations, uint(capacity_.x));
  overflow_evaluations_.insert(overflow_evaluations_.end(), evaluation_data_.begin(), evaluation_data_.begin() + size);
  if (!counts_.evaluation_overflow && !counts_.phase_overflow) {
    GPU_storagebuf_read(phases_, phase_data_.data()); return false;
  }
  if (counts_.evaluations > INT_MAX || counts_.phases > INT_MAX) {
    fail("NativeVolumeObserverCounterRangeUnsupported"); return false;
  }
  capacity_.x = std::max(capacity_.x, int(counts_.evaluations));
  capacity_.y = std::max(capacity_.y, int(counts_.phases));
  allocate(); counts_ = {}; GPU_storagebuf_update(header_, &counts_);
  replays_++; total_replays_++; return true;
}
void HybridVolumeNativeObserver::finish_sample(const int3 &grid)
{
  if (!selection_.x || !healthy()) { return; }
  /* Persist every unmodified GPU byte BEFORE strict validation, including
   * failed captures. These files never authorize a partial result. */
  const auto diagnostic_prefix = std::filesystem::u8path(output_directory_) /
                                 ("unvalidated-sample-" + std::to_string(sample_));
  for (const auto &part : {std::tuple("-evaluations.bin", static_cast<const void *>(evaluation_data_.data()),
                                     size_t(counts_.evaluations) * sizeof(HybridVolumeNativeEvaluation)),
                           std::tuple("-phases.bin", static_cast<const void *>(phase_data_.data()),
                                     size_t(counts_.phases) * sizeof(HybridVolumeNativePhase))}) {
    std::ofstream raw(diagnostic_prefix.string() + std::get<0>(part), std::ios::binary);
    raw.write(static_cast<const char *>(std::get<1>(part)), std::streamsize(std::get<2>(part)));
    if (!raw) { throw std::runtime_error("NativeVolumeObserverDiagnosticWriteFailed"); }
  }
  std::map<decltype(observation_key(evaluation_data_[0])), HybridVolumeNativeEvaluation> actual;
  for (uint32_t i = 0; i < counts_.evaluations; i++) {
    const auto &v = evaluation_data_[i];
    const auto uuid = hybrid_volume_shader_uuid_decode(uint64_t(v.shader.x) | (uint64_t(v.shader.y) << 32));
    if (v.identity.x != i || (v.identity.y != 0 && (!v.identity.z || !v.identity.w)) ||
        v.shader.z != 1 || v.froxel_sample.w != uint(sample_) ||
        uuid.status != HybridVolumeShaderUuidStatus::Valid || uuid.mode != HybridVolumeShaderUuidMode::Observer ||
        v.froxel_sample.x >= uint(grid.x) || v.froxel_sample.y >= uint(grid.y) || v.froxel_sample.z >= uint(grid.z) ||
        !actual.emplace(observation_key(v), v).second) {
      fail("NativeVolumeObserverOriginalIdentityMismatch:record=" + std::to_string(i) +
           ":stored_index=" + std::to_string(v.identity.x) +
           ":resource=" + std::to_string(v.identity.y) +
           ":shader_lo=" + std::to_string(v.shader.x) + ":shader_hi=" + std::to_string(v.shader.y) +
           ":abi=" + std::to_string(v.shader.z) + ":sample=" + std::to_string(v.froxel_sample.w) +
           ":cell=" + std::to_string(v.froxel_sample.x) + "," + std::to_string(v.froxel_sample.y) +
           "," + std::to_string(v.froxel_sample.z) + ":grid=" + std::to_string(grid.x) + "," +
           std::to_string(grid.y) + "," + std::to_string(grid.z)); return;
    }
  }
  for (auto old : overflow_evaluations_) {
    auto it = actual.find(observation_key(old));
    if (it == actual.end()) { fail("NativeVolumeObserverReplayLostOriginalCell"); return; }
    auto current = it->second; old.identity.x = current.identity.x = 0;
    if (std::memcmp(&old, &current, sizeof(old)) != 0) {
      fail("NativeVolumeObserverReplayChangedOriginalValues"); return;
    }
  }
  std::vector<uint32_t> phase_counts(counts_.evaluations, 0);
  std::vector<std::vector<bool>> seen(counts_.evaluations);
  for (uint32_t i = 0; i < counts_.evaluations; i++) {
    const float n = evaluation_data_[i].native_phase.z;
    if (!(n >= 0 && n <= counts_.phases && float(uint(n)) == n)) {
      fail("NativeVolumeObserverInvalidOriginalPhaseCount"); return;
    }
    seen[i].resize(uint(n), false);
  }
  for (uint32_t i = 0; i < counts_.phases; i++) {
    const auto &p = phase_data_[i];
    if (p.identity.x >= counts_.evaluations || p.identity.y >= seen[p.identity.x].size() ||
        p.identity.z != 1 || p.identity.w != 1 || seen[p.identity.x][p.identity.y]) {
      fail("NativeVolumeObserverLostDuplicateOrWrongPhase"); return;
    }
    seen[p.identity.x][p.identity.y] = true; phase_counts[p.identity.x]++;
  }
  for (uint32_t i = 0; i < counts_.evaluations; i++) {
    if (phase_counts[i] != seen[i].size()) { fail("NativeVolumeObserverIncompletePhaseComponents"); return; }
  }
  const auto prefix = std::filesystem::u8path(output_directory_) / ("sample-" + std::to_string(sample_));
  const auto write = [&](const char *suffix, const void *data, size_t bytes) {
    std::ofstream out(prefix.string() + suffix, std::ios::binary);
    out.write(static_cast<const char *>(data), std::streamsize(bytes));
    if (!out) { throw std::runtime_error("NativeVolumeObserverCaptureWriteFailed"); }
  };
  write("-evaluations.bin", evaluation_data_.data(), counts_.evaluations * sizeof(HybridVolumeNativeEvaluation));
  write("-phases.bin", phase_data_.data(), counts_.phases * sizeof(HybridVolumeNativePhase));
  json::DictionaryValue meta;
  meta.append_int("abi", 1); meta.append_int("sample", sample_);
  meta.append_int("evaluations", counts_.evaluations); meta.append_int("phases", counts_.phases);
  meta.append_int("overflow_replays", replays_);
  auto extent = meta.append_array("original_native_grid");
  for (int v : {grid.x, grid.y, grid.z}) { extent->append_int(v); }
  std::ofstream metadata(prefix.string() + "-meta.json"); json::JsonFormatter().serialize(metadata, meta);
  if (!metadata) { throw std::runtime_error("NativeVolumeObserverMetadataWriteFailed"); }
  completed_.push_back(uint32_t(sample_)); report();
}
}  // namespace blender::eevee
