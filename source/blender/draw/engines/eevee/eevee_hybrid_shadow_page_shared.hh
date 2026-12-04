/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "GPU_shader_shared_utils.hh"
#ifndef GPU_SHADER
namespace blender::eevee {
#endif
/* A page/primitive batch token is separate from the parent query. Counts are
 * backpressure, never permission to truncate native VSM fragments. */
struct [[host_shared]] HybridShadowPageHeader {
  uint count, overflow, invalid, abi;
  uint4 token; /* batch low/high, parent-query low/high; exact integers. */
};
struct [[host_shared]] HybridShadowPageFragment {
  float4 position; /* exact native raster P; w = front-facing */
  float4 origin; /* actual lamp-view ray origin; w = hit distance */
  float4 direction; /* native incident direction; w = original PCG threshold */
  float4 barycentric; /* original triangle weights u/v, reserved */
  float4 dPdx, dPdy, dDdx, dDdy; /* real quad derivatives, not zero probes */
  uint4 atlas_depth; /* native physical page xyz and original depth bits+2 ULP */
  uint4 identity; /* native shadow view, exact raster pixel x/y, ABI1 */
};
struct [[host_shared]] HybridShadowPageReplayStats {
  uint depth_writes, depth_changed, transparent_discards, _pad0;
};
#ifndef GPU_SHADER
static_assert(sizeof(HybridShadowPageHeader) == 32);
static_assert(sizeof(HybridShadowPageFragment) == 160);
} // namespace blender::eevee
#endif
