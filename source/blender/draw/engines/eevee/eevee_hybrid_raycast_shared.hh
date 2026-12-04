/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "eevee_hybrid_shadow_shared.hh"
#ifndef GPU_SHADER
namespace blender::eevee {
#endif
/* Ordered query-tape ABI1. This is distinct from native-shadow observation ABI3.
 * Shader operation 1=world geometry, 2=world attribute, 3=original light-shadow sample.
 * 4=read-only Source screen observation, payload1: shadow.identity is actual
 * (GPUobject,slot+1,batchPrimitive+1,1) on hit/zero on miss; shadow.evaluation
 * is (hitTexelX,hitTexelY,viewWidth,viewHeight). Record layout/ABI1 unchanged. */
struct [[host_shared]] HybridNodeQueryHeader {
  uint count;
  uint prefix_size;
  uint pending;
  uint replay_mismatch;
};
struct [[host_shared]] HybridNodeQueryRecord {
  uint4 identity; /* operation, compiler metadata index, geometry parent, ABI1. */
  float4 origin; /* xyz input Position, w Length. */
  float4 direction; /* xyz input Direction, w Only Local (0/1). */
  struct HybridShadowRayRecord shadow;
  float4 result; /* geometry hit/self/distance, or shadow RGB; w=authorization. */
  float4 hit_position;
  float4 hit_normal;
  float4 attribute_value; /* native value.xyz; w=found. Missing alpha is not always zero. */
};
#ifndef GPU_SHADER
static_assert(sizeof(HybridNodeQueryHeader) == 16);
static_assert(sizeof(HybridNodeQueryRecord) == 256);
}  // namespace blender::eevee
#endif
