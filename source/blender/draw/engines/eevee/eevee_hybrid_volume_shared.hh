/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "GPU_shader_shared_utils.hh"
#ifndef GPU_SHADER
namespace blender::eevee {
#endif
/* ABI1, observational ORIGINAL eval_froxel, before medium blending/UFLOAT.
 * Native draw resource/session IDs are NOT cross-render common medium IDs. */
struct [[host_shared]] HybridVolumeObserverHeader {
  uint evaluations;
  uint phases;
  uint evaluation_overflow;
  uint phase_overflow;
};
struct [[host_shared]] HybridVolumeNativeEvaluation {
  uint4 identity; /* evaluation index, native resource, object session, material session. */
  uint4 shader; /* full UUID low/high words, ABI1, actual volume-object flag. */
  uint4 froxel_sample; /* actual native xyz cell and native sequence index. */
  float4 world_position;
  float4 local_position;
  float4 orco_position;
  float4 scattering;
  float4 absorption;
  float4 emission;
  float4 native_phase; /* native weighted-g sum, density scale, phase count, jitter. */
};
struct [[host_shared]] HybridVolumeNativePhase {
  uint4 identity; /* evaluation index, real closure ordinal, native EV HG, ABI1. */
  float4 scattering_weight; /* RAW original closure RGB and original weight. */
  float4 anisotropy; /* RAW original g; reserved zero. Never average phase components. */
};
#ifndef GPU_SHADER
static_assert(sizeof(HybridVolumeObserverHeader) == 16);
static_assert(sizeof(HybridVolumeNativeEvaluation) == 160);
static_assert(sizeof(HybridVolumeNativePhase) == 48);
}  // namespace blender::eevee
#endif
