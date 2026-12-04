/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include <array>
#include <cstdint>
#include <string>
#include "BLI_math_matrix_types.hh"
#include "eevee_light_shared.hh"
namespace blender::eevee {
enum class HybridLightSourceKind : uint8_t {
  Unresolved = 0, Object = 1, WorldCombined = 2, WorldDiffuse = 3, WorldGlossy = 4,
};
/* Value-owned source identity. No evaluated-ID/dupli/GPU pointer crosses an
 * epoch. Names are diagnostics, never keys. A compact ID never replaces the
 * complete object/parent/persistent/source-component key. */
struct HybridLightSource {
  HybridLightSourceKind kind = HybridLightSourceKind::Unresolved;
  uint64_t id = 0;
  uint32_t object_uid = 0, light_uid = 0, parent_uid = 0, world_uid = 0;
  bool is_instance = false;
  std::array<int, 8> persistent_id = {};
  float4x4 object_to_world = float4x4::identity();
  std::string object_name;
};
struct HybridCulledLightSource {
  HybridLightSource source;
  /* Exact current GPU table, including world extraction and sample jitter.
   * No average-color/power or mathematical re-lighting substitute. */
  LightData native_data = {};
  uint32_t input_index = 0, culled_index = 0;
  int32_t select_index = -1;
  float native_sort_distance = 0;
};
}  // namespace blender::eevee
