/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "eevee_hybrid_volume_shared.hh"
namespace eevee {
struct HybridVolumeNativeObserver {
  [[push_constant]] const int4 vol_observer_selection; /* enabled,x,y,z(-1=all). */
  [[push_constant]] const int2 vol_observer_capacity;
  [[push_constant]] const int4 vol_observer_binding; /* object/material session,UUIDlo/hi. */
  [[push_constant]] const int vol_observer_sample;
  [[storage(0, read_write)]] HybridVolumeObserverHeader &vol_observer_header;
  [[storage(1, read_write)]] HybridVolumeNativeEvaluation (&vol_observer_evaluations)[];
  [[storage(2, read_write)]] HybridVolumeNativePhase (&vol_observer_phases)[];
};
}  // namespace eevee
#ifdef MAT_HYBRID_VOLUME_OBSERVER
uint g_native_volume_observation = 0xffffffffu;
uint g_native_volume_phase_ordinal = 0u;
void hybrid_volume_native_observer_begin(int3 froxel)
{
  [[resource_table]] eevee::HybridVolumeNativeObserver &tap = resource_table_get(eevee::HybridVolumeNativeObserver);
  g_native_volume_observation = 0xffffffffu;
  g_native_volume_phase_ordinal = 0u;
  const int4 s = tap.vol_observer_selection;
  if (s.x == 0 || froxel.x != s.y || froxel.y != s.z || (s.w >= 0 && froxel.z != s.w)) { return; }
  const uint index = atomicAdd(tap.vol_observer_header.evaluations, 1u);
  if (index >= uint(tap.vol_observer_capacity.x)) {
    atomicAdd(tap.vol_observer_header.evaluation_overflow, 1u); return;
  }
  g_native_volume_observation = index;
}
void hybrid_volume_native_observer_phase(float3 scattering, float weight, float g)
{
  [[resource_table]] eevee::HybridVolumeNativeObserver &tap = resource_table_get(eevee::HybridVolumeNativeObserver);
  if (g_native_volume_observation == 0xffffffffu) { return; }
  const uint ordinal = g_native_volume_phase_ordinal++;
  const uint index = atomicAdd(tap.vol_observer_header.phases, 1u);
  if (index >= uint(tap.vol_observer_capacity.y)) {
    atomicAdd(tap.vol_observer_header.phase_overflow, 1u); return;
  }
  HybridVolumeNativePhase p;
  p.identity = uint4(g_native_volume_observation, ordinal, 1u, 1u);
  p.scattering_weight = float4(scattering, weight);
  p.anisotropy = float4(g, 0.0f, 0.0f, 0.0f);
  tap.vol_observer_phases[index] = p;
}
void hybrid_volume_native_observer_end(int3 froxel, uint resource_id, float3 wP, float3 lP,
                                      float3 orco, float3 scattering, float3 absorption,
                                      float3 emission, float native_g_sum, float density_scale,
                                      float jitter, bool is_volume_object)
{
  [[resource_table]] eevee::HybridVolumeNativeObserver &tap = resource_table_get(eevee::HybridVolumeNativeObserver);
  if (g_native_volume_observation == 0xffffffffu) { return; }
  HybridVolumeNativeEvaluation r;
  r.identity = uint4(g_native_volume_observation, resource_id, uint2(tap.vol_observer_binding.xy));
  r.shader = uint4(uint2(tap.vol_observer_binding.zw), 1u, is_volume_object ? 1u : 0u);
  r.froxel_sample = uint4(uint3(froxel), uint(tap.vol_observer_sample));
  r.world_position = float4(wP, 0.0f);
  r.local_position = float4(lP, 0.0f);
  r.orco_position = float4(orco, 0.0f);
  r.scattering = float4(scattering, 0.0f);
  r.absorption = float4(absorption, 0.0f);
  r.emission = float4(emission, 0.0f);
  r.native_phase = float4(native_g_sum, density_scale, float(g_native_volume_phase_ordinal), jitter);
  tap.vol_observer_evaluations[g_native_volume_observation] = r;
  g_native_volume_observation = 0xffffffffu;
}
#endif
