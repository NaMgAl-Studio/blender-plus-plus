/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include "blender/hybrid.h"
#include "kernel/hybrid_volume_types.h"

struct _object;

CCL_NAMESPACE_BEGIN
struct HybridVolumeEntryCapture {
  HybridVolumeInput input;
  HybridVolumeOutput output;
  vector<HybridVolumePhase> phases;
  uint64_t instance_id = 0, material_id = 0;
  uint64_t state_hash_before = 0, state_hash_after = 0;
  uint64_t film_hash_before = 0, film_hash_after = 0;
  size_t state_bytes = 0, film_bytes = 0;
  bool state_untouched_exact = false, film_untouched_exact = false;
  bool rejected_phase_storage_untouched_exact = false;
};
struct HybridVolumeSegmentCapture {
  int queued_kernel = 0;
  Ray ray = {};
  Intersection intersection = {};
  uint32_t bounce = 0, transparent_bounce = 0, volume_bounce = 0;
  uint32_t glossy_bounce = 0, transmission_bounce = 0;
  uint32_t rng_pixel = 0, rng_offset = 0, sample = 0, flag = 0;
  bool native_stack_initialized = false;
  vector<HybridVolumeEntryCapture> entries;
};
struct HybridVolumeStateField {
  string name, type;
  size_t offset = 0, size = 0;
};
struct HybridVolumeCapture {
  HybridCameraSample pixel;
  uint64_t epoch = 0, generation = 0;
  double frame_time = 0;
  bool observer_enabled = false;
  int fault = 0;
  string status;
  float4 combined = {};
  vector<HybridVolumeSegmentCapture> segments;
  uint64_t final_state_hash = 0, final_film_hash = 0;
  uint64_t original_baseline_state_hash = 0, original_baseline_film_hash = 0;
  bool original_baseline_complete = false;
  bool same_scene_original_state_exact = false, same_scene_original_film_exact = false;
  string final_state_bytes_hex, original_baseline_state_bytes_hex;
  vector<HybridVolumeStateField> state_fields;
};
_object *debug_hybrid_volume_capture_func(_object *, _object *);
const char *hybrid_volume_status_name(HybridVolumeStatus status);
CCL_NAMESPACE_END
