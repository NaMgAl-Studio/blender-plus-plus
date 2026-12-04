/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "GPU_shader_shared_utils.hh"
#ifndef GPU_SHADER
namespace blender::eevee {
#endif
/* One exact GPU raster fragment per pixel and original triangle. This owned
 * full-view buffer is not a queue: no fragment/transparent layer is truncated.
 * Blank texels are cleared, never inferred by re-intersecting a CPU ray. */
struct [[host_shared]] HybridSourceCoverageFragment {
  /* ABI2: geometry is parameterized by the actual GPU-interpolated
   * barycentrics on this exact original triangle. Keep the separate original
   * raster P for diagnostics; the coverage commit still hashes that original
   * interpolant, never this canonical native-evaluation position. */
  float4 position; /* affine world triangle P, front-facing */
  float4 raster_position; /* unchanged original interpolated world P */
  float4 direction; /* query-view incident direction, hit distance */
  float4 barycentric;
  float4 dPdx, dPdy, dDdx, dDdy;
  uint4 identity; /* exact pixel x/y, reserved0, ABI2; all-zero means absent */
  uint4 token; /* parent query low/high, full-scene triangle batch low/high */
};
#ifndef GPU_SHADER
static_assert(sizeof(HybridSourceCoverageFragment) == 160);
} // namespace blender::eevee
#endif
