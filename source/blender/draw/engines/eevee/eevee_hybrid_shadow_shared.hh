/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "GPU_shader_shared_utils.hh"
#ifndef GPU_SHADER
namespace blender::eevee {
#endif
/* ABI v3: original samples plus a separately owned joint visibility. Light index
 * is the native culled-buffer index, NOT a resolved source-object identity. */
struct [[host_shared]] HybridShadowCaptureHeader {
  uint count;
  uint replay_mismatch;
  uint _pad1;
  uint _pad2;
};
struct [[host_shared]] HybridShadowRayRecord {
  float4 origin;
  float4 direction;
  /* light buffer index, native ray index, native ray count, native step count. */
  uint4 identity;
  /* original map hit, directional/transmission/translucent bits, light type, ABI. */
  uint4 evaluation;
  float4 parameters; /* original near clip, native color magnitude, reserved. */
  /* ABI v2 diagnostics of the original inputs before shadow bias. */
  float4 shading_position; /* xyz: original P; w: normal terminator offset. */
  float4 geometric_normal; /* xyz: original Ng; w: geometry terminator offset. */
  float4 shading_normal;
  /* xyz: complete joint-segment RGB; w=1 only after host authorization.
   * This is never multiplied by the original map-hit result. */
  float4 joint_visibility;
};
#ifndef GPU_SHADER
static_assert(sizeof(HybridShadowCaptureHeader) == 16);
static_assert(sizeof(HybridShadowRayRecord) == 144);
}  // namespace blender::eevee
#endif
