/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include "kernel/hybrid_types.h"
#include "kernel/geom/shader_data.h"
#include "kernel/integrator/surface_shader.h"
#include "kernel/integrator/state_util.h"
CCL_NAMESPACE_BEGIN

/* This is the original SURFACE_SHADOW SVM/OSL evaluator, not the full surface
 * view-coverage evaluator. It only uses a private shadow state and never has a
 * Film argument. GPU barycentrics identify the same final native primitive;
 * no ray re-intersection can discard a boundary fragment due to rounding. */
ccl_device void hybrid_shadow_page_evaluate(KernelGlobals kg, IntegratorShadowState state,
    const HybridShadowPageInput *input, HybridSurfaceOutput *output)
{
  *output = HybridSurfaceOutput{};
  if (input->object == OBJECT_NONE || input->primitive == PRIM_NONE ||
      input->expected_shader == SHADER_NONE || !isfinite_safe(input->position) ||
      !isfinite_safe(input->ray.P) || !isfinite_safe(input->ray.D) ||
      !isfinite_safe(input->dPdx) || !isfinite_safe(input->dPdy) ||
      !isfinite_safe(input->dDdx) || !isfinite_safe(input->dDdy) ||
      !isfinite_safe(input->u) || !isfinite_safe(input->v) ||
      !isfinite_safe(input->distance) || input->distance < 0.0f) {
    output->status = HybridSurfaceStatus::ShaderMismatch; return;
  }
  if (kernel_data_fetch(object_flag, input->object) & SD_OBJECT_MOTION) {
    output->status = HybridSurfaceStatus::UnsupportedGeometry; return;
  }
  output->intersection = {input->distance, input->u, input->v,
      input->primitive, input->object, PRIMITIVE_TRIANGLE};
  ShaderDataTinyStorage storage;
  ShaderData *sd = AS_SHADER_DATA(&storage);
  shader_setup_from_ray(kg, sd, &input->ray, &output->intersection);
  output->shader = sd->shader & SHADER_MASK;
  output->position = sd->P; output->normal = sd->N; output->geometric_normal = sd->Ng;
  if (output->shader != input->expected_shader) {
    output->status = HybridSurfaceStatus::ShaderMismatch; return;
  }
  if (sd->shader_flag & SD_HAS_VOLUME) {
    output->status = HybridSurfaceStatus::UnsupportedVolume; return;
  }
  /* Compare the ACTUAL native final triangle before adopting raster P. A
   * matching session/primitive index alone is not geometric correspondence. */
  const float tolerance = 1e-5f * max(1.0f, input->distance);
  if (!isfinite_safe(sd->P) || fabsf(sd->P.x - input->position.x) > tolerance ||
      fabsf(sd->P.y - input->position.y) > tolerance ||
      fabsf(sd->P.z - input->position.z) > tolerance) {
    output->status = HybridSurfaceStatus::UnsupportedGeometry; return;
  }
  /* ShaderData normals, UV, attributes and shader remain native. Position and
   * its derivatives are the actual shadow raster globals, not a camera cache.
   * Native ShaderData dP/dI are compact scalar fields, not differential3. */
  const differential3 dP{input->dPdx, input->dPdy};
  const differential3 dD{input->dDdx, input->dDdy};
  sd->P = input->position;
#ifdef __RAY_DIFFERENTIALS__
  sd->dP = differential_make_compact(dP);
  sd->dI = differential_make_compact(dD);
  differential_dudv(&sd->du, &sd->dv, sd->dPdu, sd->dPdv, dP, sd->Ng);
#endif
  surface_shader_eval<KERNEL_FEATURE_NODE_MASK_SURFACE_SHADOW>(kg, state, sd, nullptr,
      PATH_RAY_VISIBILITY_SHADOW, PATH_RAY_FLAG_NONE);
  if (sd->flag & SD_CACHE_MISS) {
    output->status = HybridSurfaceStatus::CacheMiss; return;
  }
  if (sd->flag & SD_RAY_PORTAL) {
    output->status = HybridSurfaceStatus::UnsupportedPortal; return;
  }
  output->position = sd->P;
  output->transmittance = spectrum_to_rgb(surface_shader_transparency(sd));
  output->status = HybridSurfaceStatus::Evaluated;
}
CCL_NAMESPACE_END
