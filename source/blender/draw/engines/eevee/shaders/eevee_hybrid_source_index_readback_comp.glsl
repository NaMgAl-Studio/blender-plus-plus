/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "infos/eevee_hybrid_source_index_readback_infos.hh"
COMPUTE_SHADER_CREATE_INFO(eevee_hybrid_source_index_readback)
void main()
{
  uint output_index = gl_GlobalInvocationID.x +
                      gl_GlobalInvocationID.y * gl_NumWorkGroups.x * 64u;
  if (output_index >= uint(source_index_count)) { return; }
  uint native_index = uint(source_index_start) + output_index;
  uint corner;
  if (source_index_is_32bit == 1) {
    corner = source_native_indices[native_index];
  }
  else {
    uint packed_indices = source_native_indices[native_index >> 1u];
    corner = (packed_indices >> ((native_index & 1u) * 16u)) & 0xFFFFu;
  }
  source_original_corners[output_index] = corner + uint(source_index_base);
}
