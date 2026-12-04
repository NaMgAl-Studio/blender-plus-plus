/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "infos/eevee_hybrid_source_coverage_infos.hh"

FRAGMENT_SHADER_CREATE_INFO(eevee_hybrid_source_coverage)
#include "eevee_transparency.bsl.hh"
void main()
{
  float4 native_response = texelFetch(source_native_response, int2(gl_FragCoord.xy), 0);
  /* Same original rasterized P derivatives / native hashed-coverage function.
   * Only the transparent RGB is evaluated by its actual original CY graph. */
  float threshold = eevee::hashed_transparency::alpha_threshold(
      source_hash_scale, source_hash_offset, source_interp.P);
  /* Derivatives above must execute before divergent native-hit discards. */
  if (native_response.w != 1.0f) { gpu_discard_fragment(); return; }
  if (dot(native_response.rgb, float3(1.0f / 3.0f)) > threshold) {
    gpu_discard_fragment(); return;
  }
  source_normal = float4(normalize(source_interp.N) * 0.5f + 0.5f, 0.0f);
  source_id = uint(source_object_id);
  source_primitive = uint2(source_primitive_key);
}
