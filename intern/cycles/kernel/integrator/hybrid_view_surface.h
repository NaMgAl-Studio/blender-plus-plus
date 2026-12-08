/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include "kernel/hybrid_types.h"
#include "kernel/geom/shader_data.h"
#include "kernel/integrator/surface_shader.h"
#include "kernel/integrator/state_util.h"
CCL_NAMESPACE_BEGIN
/* Primitive-scoped native geometry + original full surface SVM/OSL. Unlike the
 * shadow adapter, path visibility/flags and ALL depths are the actual caller's.
 * The supplied state is a private copy and no render buffer is ever supplied. */
ccl_device void hybrid_view_surface_evaluate(KernelGlobals kg,
    IntegratorState state, const HybridViewSurfaceInput *input, HybridSurfaceOutput *output)
{
  *output = HybridSurfaceOutput{};
  const int object = input->object, prim = input->primitive;
  if (object == OBJECT_NONE || prim == PRIM_NONE || input->expected_shader == SHADER_NONE ||
      !isfinite_safe(input->ray.P) || !isfinite_safe(input->ray.D)) {
    output->status = HybridSurfaceStatus::ShaderMismatch; return;
  }
  const uint visibility = INTEGRATOR_STATE(state, path, visibility);
  if (!(kernel_data_fetch(objects, object).visibility & visibility)) { return; }
  const uint object_flag = kernel_data_fetch(object_flag, object);
  if (object_flag & SD_OBJECT_MOTION) {
    output->status = HybridSurfaceStatus::UnsupportedGeometry; return;
  }
  if (!isfinite_safe(input->position) || !isfinite_safe(input->dPdx) ||
      !isfinite_safe(input->dPdy) || !isfinite_safe(input->dDdx) ||
      !isfinite_safe(input->dDdy) || !isfinite_safe(input->u) ||
      !isfinite_safe(input->v) || !isfinite_safe(input->distance) || input->distance < 0) {
    output->status = HybridSurfaceStatus::ShaderMismatch; return;
  }
  /* GPU fixed-point edge ownership and CPU ray/triangle edge ownership are
   * different. Re-intersecting here creates real cracks between two valid
   * rasterized faces. Exact mapped barycentrics authorize the native primitive. */
  output->intersection = {input->distance, input->u, input->v, prim, object, PRIMITIVE_TRIANGLE};
  ShaderData sd;
  shader_setup_from_ray(kg, &sd, &input->ray, &output->intersection);
  output->shader = sd.shader & SHADER_MASK;
  output->position = sd.P; output->normal = sd.N; output->geometric_normal = sd.Ng;
  if (output->shader != input->expected_shader) {
    output->status = HybridSurfaceStatus::ShaderMismatch; return;
  }
  if (sd.shader_flag & SD_HAS_VOLUME) {
    output->status = HybridSurfaceStatus::UnsupportedVolume; return;
  }
  const float tolerance = 1e-5f * max(1.0f, input->distance);
  if (!isfinite_safe(sd.P) || fabsf(sd.P.x - input->position.x) > tolerance ||
      fabsf(sd.P.y - input->position.y) > tolerance ||
      fabsf(sd.P.z - input->position.z) > tolerance) {
    output->status = HybridSurfaceStatus::UnsupportedGeometry; return;
  }
  /* Native normals, shader, UV and attribute lookup remain native. This is the
   * full SURFACE SVM/OSL mask and actual parent flags, NOT SURFACE_SHADOW. */
  sd.P = input->position;
#ifdef __RAY_DIFFERENTIALS__
  const differential3 dP{input->dPdx, input->dPdy};
  const differential3 dD{input->dDdx, input->dDdy};
  sd.dP = differential_make_compact(dP);
  sd.dI = differential_make_compact(dD);
  differential_dudv(&sd.du, &sd.dv, sd.dPdu, sd.dPdv, dP, sd.Ng);
#endif
  integrator_state_write_ray(state, &input->ray);
  surface_shader_eval<KERNEL_FEATURE_NODE_MASK_SURFACE>(kg, state, &sd, nullptr,
      PathRayVisibility(visibility), INTEGRATOR_STATE(state, path, flag));
  if (sd.flag & SD_CACHE_MISS) {
    output->status = HybridSurfaceStatus::CacheMiss; return;
  }
  if (sd.flag & SD_RAY_PORTAL) {
    output->status = HybridSurfaceStatus::UnsupportedPortal; return;
  }
  output->transmittance = spectrum_to_rgb(surface_shader_transparency(&sd));
  output->status = HybridSurfaceStatus::Evaluated;
}
CCL_NAMESPACE_END
