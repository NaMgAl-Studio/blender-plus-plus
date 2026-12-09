/* SPDX-FileCopyrightText: 2017-2023 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/**
 * Depth shader that can stochastically discard transparent pixel.
 */
#pragma once

#include "infos/eevee_geom_infos.hh"
#include "infos/eevee_nodetree_infos.hh"

FRAGMENT_SHADER_CREATE_INFO(eevee_nodetree)
FRAGMENT_SHADER_CREATE_INFO(eevee_clip_plane)
FRAGMENT_SHADER_CREATE_INFO(eevee_geom_iface_info)

#include "draw_curves_lib.glsl"   /* IWYU pragma: export. For nodetree functions. */
#include "draw_gsplat_lib.bsl.hh" /* IWYU pragma: export. For nodetree functions. */

#include "eevee_nodetree_frag_lib.glsl"
#include "eevee_sampling_lib.bsl.hh"
#include "eevee_surf_common.bsl.hh"
#include "eevee_transparency.bsl.hh"
#include "eevee_utility_tx.bsl.hh"
#include "eevee_velocity.bsl.hh"

float4 closure_to_rgba_depth(Closure /*cl*/)
{
  float4 out_color;
  out_color.rgb = g_emission;
  out_color.a = saturate(1.0f - average(g_transmittance));

  /* Reset for the next closure tree. */
  closure_weights_reset(0.0f);

  return out_color;
}

namespace eevee {

struct SurfaceDepth {
  [[legacy_info]] ShaderCreateInfo eevee_geom_iface_info;
};

/* WORKAROUND(fclem): This is not supposed to be needed.
 * But Metal still writes to the velocity buffer if the frag output is defined. And conditions are
 * not yet supported on in/out. */
template<bool with_velocity> struct SurfaceDepthFragOut {};

template<> struct SurfaceDepthFragOut<false> {
  [[frag_color(PREPASS_FRAG_OUT_NORMAL)]] float4 normal;
  [[frag_color(PREPASS_FRAG_OUT_OB_ID)]] uint object_id;
};

template<> struct SurfaceDepthFragOut<true> {
  [[frag_color(PREPASS_FRAG_OUT_NORMAL)]] float4 normal;
  [[frag_color(PREPASS_FRAG_OUT_OB_ID)]] uint object_id;
  [[frag_color(PREPASS_FRAG_OUT_VELOCITY)]] float4 velocity;
};

/* Same original transparency/hash/clip expression order for ordinary and
 * Source-only fragments. A fragment entry point is never called as a helper. */
bool surf_depth_discard_context([[resource_table]] PipelineConstants &pipe,
                                [[resource_table]] const Uniform &uni,
                                [[resource_table]] const Sampling &sampling,
                                [[resource_table]] const draw::View &views,
                                bool front_face, float ray_depth_override)
{
  if (pipe.use_transparency) [[static_branch]] {
    const ViewMatrices view = views.get(0);
    init_globals(uni, view, front_face);
    if (ray_depth_override >= 0.0f) { g_data.ray_depth = ray_depth_override; }

    nodetree_surface(0.0f);
    gsplat_transmittance();

    float noise_offset = sampling.rng_1D_get(SAMPLING_TRANSPARENCY);
    float threshold = hashed_transparency::alpha_threshold(
        uni.pipeline_buf.alpha_hash_scale, noise_offset, g_data.P);
    float transparency = average(g_transmittance);

    if (transparency > threshold) {
      return true;
    }
  }

  if (pipe.use_clip_plane) [[static_branch]] {
    auto &clip_interp = interface_get(eevee_clip_plane, clip_interp);
    /* Do not use hardware clip planes as they modify the rasterization (some GPUs add vertices).
     * This would in turn create a discrepancy between the pre-pass depth and the G-buffer depth
     * which exhibits missing pixels data. */
    if (clip_interp.clip_distance > 0.0f) {
      return true;
    }
  }

  return false;
}
bool surf_depth_original_discard([[resource_table]] PipelineConstants &pipe,
                                [[resource_table]] const Uniform &uni,
                                [[resource_table]] const Sampling &sampling,
                                [[resource_table]] const draw::View &views,
                                bool front_face)
{
  return surf_depth_discard_context(pipe,uni,sampling,views,front_face,-1.0f);
}

void surf_depth_original_geometry([[resource_table]] const Uniform &uni,
                                  float4 &normal, uint &object_id)
{
  /* Always written, but may be optimized out by frame-buffer/subpass setup. */
  normal.rgb = normalize(interp.N) * 0.5f + 0.5f;
  object_id = uni.pipeline_buf.hybrid_source_identity ?
                           interp_flat.resource_id_raw :
                           (interp_flat.resource_id_raw & uint(0xFFFF));
}

template<bool with_velocity>
[[fragment]]
void surf_depth([[resource_table]] PipelineConstants &pipe,
                [[resource_table]] SurfaceDepth & /*srt*/,
                [[resource_table]] const Uniform &uni,
                [[resource_table]] const Sampling &sampling,
                [[resource_table]] const UtilityTexture & /*util_tx*/,
                [[resource_table]] const draw::View &views,
                [[frag_coord]] const float4 /*frag_co*/,
                [[out]] SurfaceDepthFragOut<with_velocity> &frag_out,
                [[front_facing]] const bool front_face)
{
  if (surf_depth_original_discard(pipe, uni, sampling, views, front_face)) {
    gpu_discard_fragment();
    return;
  }

  if constexpr (with_velocity) {
    if (pipe.use_velocity) [[static_branch]] {
      /* clang-format off */ /* Multi-line define messes up line index. */
      [[resource_table]] const GeometryVelocity &geo_vel = resource_table_get(eevee::GeometryVelocity);
      /* clang-format on */
      [[resource_table]] const CameraVelocity &cam_vel = geo_vel.camera;
      const auto &motion = interface_get(eevee_velocity_iface_info, motion);
      frag_out.velocity = cam_vel.surface_velocity(
          interp.P + motion.prev, interp.P, interp.P + motion.next);
      frag_out.velocity = velocity::pack(frag_out.velocity);
    }
  }

  surf_depth_original_geometry(uni, frag_out.normal, frag_out.object_id);
}

template void surf_depth<true>(PipelineConstants &,
                               SurfaceDepth &,
                               const Uniform &,
                               const Sampling &,
                               const UtilityTexture &,
                               const draw::View &,
                               const float4,
                               SurfaceDepthFragOut<true> &,
                               const bool);
template void surf_depth<false>(PipelineConstants &,
                                SurfaceDepth &,
                                const Uniform &,
                                const Sampling &,
                                const UtilityTexture &,
                                const draw::View &,
                                const float4,
                                SurfaceDepthFragOut<false> &,
                                const bool);


/* Only the adapter-owned Source framebuffer has this uint2 attachment.
 * Ordinary velocity output and all ordinary fragment entry names remain intact. */
struct SourceDepthParameters {
  [[push_constant]] const int source_material_slot;
};
struct SourceDepthFragOut {
  [[frag_color(PREPASS_FRAG_OUT_NORMAL)]] float4 normal;
  [[frag_color(PREPASS_FRAG_OUT_OB_ID)]] uint object_id;
  [[frag_color(2)]] uint2 primitive_key;
};
[[fragment]] void surf_depth_source([[resource_table]] PipelineConstants &pipe,
                                    [[resource_table]] SurfaceDepth & /*srt*/,
                                    [[resource_table]] const SourceDepthParameters &source,
                                    [[resource_table]] const Uniform &uni,
                                    [[resource_table]] const Sampling &sampling,
                                    [[resource_table]] const UtilityTexture & /*util_tx*/,
                                    [[resource_table]] const draw::View &views,
                                    [[frag_coord]] const float4 /*frag_co*/,
                                    [[out]] SourceDepthFragOut &frag_out,
                                    [[front_facing]] const bool front_face)
{
  if (surf_depth_original_discard(pipe, uni, sampling, views, front_face)) {
    gpu_discard_fragment();
    return;
  }
  surf_depth_original_geometry(uni, frag_out.normal, frag_out.object_id);
  frag_out.primitive_key = uint2(uint(source.source_material_slot), uint(gl_PrimitiveID) + 1u);
}

}  // namespace eevee
