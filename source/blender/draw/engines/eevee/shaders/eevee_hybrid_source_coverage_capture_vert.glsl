/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "infos/eevee_hybrid_source_coverage_infos.hh"

VERTEX_SHADER_CREATE_INFO(eevee_hybrid_source_coverage_capture)
void main()
{
  /* Preserve the original EV object -> view -> projection float32 order.
   * Reassociated CPU MVP/world vertices change hashed floor boundaries. */
  source_capture_interp.P = (source_model * float4(pos, 1.0f)).xyz;
  source_capture_interp.N = nor;
  source_capture_interp.barycentric = barycentric;
  /* Flat, identical at all three vertices: no perspective cancellation of
   * the authoritative triangle frame. They do not change gl_Position. */
  source_capture_interp.vertex0 = triangle_v0;
  source_capture_interp.vertex1 = triangle_v1;
  source_capture_interp.vertex2 = triangle_v2;
  float3 view_position = (source_view * float4(source_capture_interp.P, 1.0f)).xyz;
  gl_Position = source_projection * float4(view_position, 1.0f);
  gl_Position.z = -gl_Position.z; /* The original EV Reverse-Z projection. */
}
