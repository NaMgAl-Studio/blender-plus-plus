/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "infos/eevee_hybrid_source_coverage_infos.hh"
FRAGMENT_SHADER_CREATE_INFO(eevee_hybrid_source_coverage_capture)
void main()
{
  /* Same original vertex arithmetic and GPU edge/subpixel ownership as the
   * commit raster. All derivatives execute on the intact original quad. */
  const float2 uv = source_capture_interp.barycentric;
  /* Native Cycles triangle_point_from_uv uses this same affine geometry
   * definition. Independent smooth P and smooth UV can disagree after a
   * nearly coplanar triangle is clipped. Repair the position producer, not
   * the native geometry guard; preserve the raw raster P separately. */
  const float3 P = source_capture_interp.vertex0 +
      uv.x * (source_capture_interp.vertex1 - source_capture_interp.vertex0) +
      uv.y * (source_capture_interp.vertex2 - source_capture_interp.vertex0);
  float3 D = normalize(P - source_view_origin);
  HybridSourceCoverageFragment fragment;
  fragment.position = float4(P, gl_FrontFacing ? 1.0f : 0.0f);
  fragment.raster_position = float4(source_capture_interp.P, fragment.position.w);
  fragment.direction = float4(D, length(P - source_view_origin));
  fragment.barycentric = float4(uv, 0.0f, 0.0f);
  fragment.dPdx = float4(dFdx(P), 0.0f);
  fragment.dPdy = float4(dFdy(P), 0.0f);
  fragment.dDdx = float4(dFdx(D), 0.0f);
  fragment.dDdy = float4(dFdy(D), 0.0f);
  int2 pixel = int2(gl_FragCoord.xy);
  fragment.identity = uint4(uint2(pixel), 0u, 2u);
  fragment.token = uint4(source_capture_token);
  /* One original triangle, no MSAA, one full-view slot per pixel. Helper
   * invocations cannot commit SSBO side effects. No append/capacity truncation. */
  if (any(lessThan(pixel, int2(0))) || any(greaterThanEqual(pixel, source_capture_extent))) {
    gpu_discard_fragment(); return;
  }
  source_fragments[pixel.y * source_capture_extent.x + pixel.x] = fragment;
  source_capture_dummy = float4(0.0f);
}
