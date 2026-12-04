/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

#include <cstdint>

namespace blender::eevee {
/* The existing material shader UUID uses bits0..13. In particular pipeline
 * bits4..7 already contain16 values: appending pipeline16 would alias the
 * displacement bit8. Volume query/independent observer are default-off tags,
 * not new pipeline enum values. This prerequisite is NOT a volume evaluator. */
constexpr uint64_t HYBRID_VOLUME_QUERY_UUID_TAG = uint64_t(1) << 14;
constexpr uint64_t HYBRID_VOLUME_OBSERVER_UUID_TAG = uint64_t(1) << 15;
constexpr uint64_t HYBRID_VOLUME_NATIVE_UUID_MASK = (uint64_t(1) << 14) - 1;
enum class HybridVolumeShaderUuidMode : uint8_t { Native = 0, Coefficients = 1, Observer = 2 };
enum class HybridVolumeShaderUuidStatus : uint8_t {
  Valid, InvalidMode, UnknownNativeBits, AlreadyTagged, ConflictingTags,
};
struct HybridVolumeShaderUuid {
  HybridVolumeShaderUuidStatus status = HybridVolumeShaderUuidStatus::InvalidMode;
  uint64_t uuid = 0, native_uuid = 0;
  HybridVolumeShaderUuidMode mode = HybridVolumeShaderUuidMode::Native;
};
constexpr HybridVolumeShaderUuid hybrid_volume_shader_uuid_from_native(
    const uint64_t native_uuid, const HybridVolumeShaderUuidMode mode)
{
  HybridVolumeShaderUuid result;
  if (uint8_t(mode) > uint8_t(HybridVolumeShaderUuidMode::Observer)) {
    return result;
  }
  if (native_uuid & (HYBRID_VOLUME_QUERY_UUID_TAG | HYBRID_VOLUME_OBSERVER_UUID_TAG)) {
    result.status = HybridVolumeShaderUuidStatus::AlreadyTagged; return result;
  }
  if (native_uuid & ~HYBRID_VOLUME_NATIVE_UUID_MASK) {
    result.status = HybridVolumeShaderUuidStatus::UnknownNativeBits; return result;
  }
  result.status = HybridVolumeShaderUuidStatus::Valid;
  result.native_uuid = native_uuid; result.uuid = native_uuid; result.mode = mode;
  if (mode == HybridVolumeShaderUuidMode::Coefficients) { result.uuid |= HYBRID_VOLUME_QUERY_UUID_TAG; }
  if (mode == HybridVolumeShaderUuidMode::Observer) { result.uuid |= HYBRID_VOLUME_OBSERVER_UUID_TAG; }
  return result;
}
constexpr HybridVolumeShaderUuid hybrid_volume_shader_uuid_decode(const uint64_t uuid)
{
  HybridVolumeShaderUuid result;
  if (uuid & ~(HYBRID_VOLUME_NATIVE_UUID_MASK | HYBRID_VOLUME_QUERY_UUID_TAG | HYBRID_VOLUME_OBSERVER_UUID_TAG)) {
    result.status = HybridVolumeShaderUuidStatus::UnknownNativeBits; return result;
  }
  const bool query = (uuid & HYBRID_VOLUME_QUERY_UUID_TAG) != 0;
  const bool observer = (uuid & HYBRID_VOLUME_OBSERVER_UUID_TAG) != 0;
  if (query && observer) { result.status = HybridVolumeShaderUuidStatus::ConflictingTags; return result; }
  result.status = HybridVolumeShaderUuidStatus::Valid; result.uuid = uuid;
  result.native_uuid = uuid & HYBRID_VOLUME_NATIVE_UUID_MASK;
  result.mode = query ? HybridVolumeShaderUuidMode::Coefficients : observer ? HybridVolumeShaderUuidMode::Observer : HybridVolumeShaderUuidMode::Native;
  return result;
}
}  // namespace blender::eevee
