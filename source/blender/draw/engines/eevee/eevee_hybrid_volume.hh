/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include <cstdint>
#include <bit>
#include <string>
#include <vector>
#include "BLI_math_vector_types.hh"
#include "GPU_storage_buffer.hh"
#include "GPU_material.hh"
#include "draw_pass.hh"
#include "eevee_hybrid_volume_shared.hh"
namespace blender::eevee {
class Instance;
/* Default-off ORIGINAL volume stage sidecar, not arbitrary point evaluation or
 * the common mixed-medium integrator. All original shader lanes still execute.
 * Diagnostic capture selection NEVER changes image samples/extent/volume grid. */
class HybridVolumeNativeObserver {
  bool configured_ = false, enabled_ = false, failed_ = false;
  std::string output_directory_, failure_;
  std::vector<uint32_t> samples_, completed_;
  int4 selection_ = int4(0, 0, 0, -1);
  int2 capacity_ = int2(0);
  int sample_ = 0;
  uint32_t replays_ = 0, total_replays_ = 0;
  gpu::StorageBuf *header_ = nullptr, *evaluations_ = nullptr, *phases_ = nullptr;
  HybridVolumeObserverHeader counts_ = {};
  std::vector<HybridVolumeNativeEvaluation> evaluation_data_;
  std::vector<HybridVolumeNativePhase> phase_data_;
  std::vector<HybridVolumeNativeEvaluation> overflow_evaluations_;
  void allocate();
  void report();
 public:
  ~HybridVolumeNativeObserver();
  bool active() const { return enabled_; }
  bool healthy() const { return !failed_; }
  void configure(Instance &inst);
  void fail(const std::string &reason);
  template<class PassT> void bind(PassT &pass, GPUMaterial *material,
                                  uint32_t object_session, uint32_t material_session)
  {
    if (!active()) { return; }
    const uint64_t uuid = GPU_material_uuid_get(material);
    pass.bind_ssbo("vol_observer_header", &header_);
    pass.bind_ssbo("vol_observer_evaluations", &evaluations_);
    pass.bind_ssbo("vol_observer_phases", &phases_);
    pass.push_constant("vol_observer_selection", &selection_);
    pass.push_constant("vol_observer_capacity", &capacity_);
    pass.push_constant("vol_observer_sample", &sample_);
    /* Draw Pass has NO uint4 push_constant overload. Keep each uint32 word's
     * exact bits in its supported int4 transport; never convert through float
     * or allow the unsigned vector's implicit conversion to another overload. */
    pass.push_constant("vol_observer_binding",
                       int4(std::bit_cast<int32_t>(object_session),
                            std::bit_cast<int32_t>(material_session),
                            std::bit_cast<int32_t>(uint32_t(uuid)),
                            std::bit_cast<int32_t>(uint32_t(uuid >> 32))));
  }
  void begin_sample(uint32_t sample);
  /* True means retry the SAME original prepass with larger storage; no Film
   * has been written and no RNG advanced. Never authorize partial captures. */
  bool read_and_grow();
  void finish_sample(const int3 &native_grid);
};
}  // namespace blender::eevee
