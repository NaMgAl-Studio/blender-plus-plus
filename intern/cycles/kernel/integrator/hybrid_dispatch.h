/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include "kernel/hybrid_types.h"
#include "kernel/integrator/megakernel.h"

CCL_NAMESPACE_BEGIN
/* CPU-only single-step adapter. At EVERY surface dispatch, authorization is
 * checked before native SVM/OSL. Empty EV metadata shaders are NEVER executed.
 * Shadow/nonlocal integration is a separate work item, not a fallback. */
ccl_device void hybrid_path_step(KernelGlobals kg,
                                 IntegratorState state,
                                 ccl_global float *render_buffer,
                                 const int authorized_shader,
                                 HybridPathOutput *output)
{
  *output = HybridPathOutput{};
  /* Match original megakernel priority. Return before any recorded shadow
   * material is evaluated: the host must authorize the true backend first. */
  for (int selector = 0; selector < 2; selector++) {
    IntegratorShadowState shadow = selector == 0 ? &state->shadow : &state->ao;
    const auto queued = DeviceKernel(INTEGRATOR_STATE(shadow, shadow_path, queued_kernel));
    if (!queued || queued == DEVICE_KERNEL_INTEGRATOR_SHADOW_PATH_MNEE_PENDING) { continue; }
    output->queued_kernel = queued; output->shadow_state = selector;
    switch (queued) {
      case DEVICE_KERNEL_INTEGRATOR_INTERSECT_SHADOW:
        integrator_state_read_shadow_ray(shadow, &output->ray);
        integrator_state_read_shadow_ray_self(shadow, &output->ray);
        output->status = HybridPathStatus::ShadowIntersectReady; return;
      case DEVICE_KERNEL_INTEGRATOR_SHADE_SHADOW:
        output->status = HybridPathStatus::ShadowSurfaceReady; return;
      case DEVICE_KERNEL_INTEGRATOR_SHADE_LIGHT_NEE:
        integrator_shade_light_nee(kg, shadow, render_buffer); return;
      default: output->status = HybridPathStatus::UnsupportedShadow; return;
    }
  }
  const auto queued = DeviceKernel(INTEGRATOR_STATE(state, path, queued_kernel));
  output->queued_kernel = queued;
  if (!queued) { output->status = HybridPathStatus::Complete; return; }
  if (queued == DEVICE_KERNEL_INTEGRATOR_SHADE_SURFACE ||
      queued == DEVICE_KERNEL_INTEGRATOR_SHADE_SURFACE_RAYTRACE)
  {
    ShaderData sd;
    integrate_surface_shader_setup(kg, state, &sd);
    auto &surface = output->surface;
    integrator_state_read_isect(state, &surface.intersection);
    integrator_state_read_ray(state, &output->ray);
    surface.shader = sd.shader & SHADER_MASK;
    surface.position = sd.P; surface.normal = sd.N; surface.geometric_normal = sd.Ng;
    surface.status = HybridSurfaceStatus::Hit;
    if (authorized_shader == SHADER_NONE) {
      output->status = HybridPathStatus::SurfaceReady;
      return; /* Native state and Film have not changed. */
    }
    if (authorized_shader != surface.shader) {
      output->status = HybridPathStatus::ShaderMismatch; return;
    }
  }
  switch (queued) {
    case DEVICE_KERNEL_INTEGRATOR_INTERSECT_CLOSEST:
      integrator_intersect_closest(kg, state, render_buffer); break;
    case DEVICE_KERNEL_INTEGRATOR_SHADE_BACKGROUND:
      integrator_shade_background(kg, state, render_buffer); break;
    case DEVICE_KERNEL_INTEGRATOR_SHADE_SURFACE:
      integrator_shade_surface(kg, state, render_buffer); break;
    case DEVICE_KERNEL_INTEGRATOR_SHADE_SURFACE_RAYTRACE:
      integrator_shade_surface_raytrace(kg, state, render_buffer); break;
    case DEVICE_KERNEL_INTEGRATOR_SHADE_LIGHT_FORWARD:
      integrator_shade_light_forward(kg, state, render_buffer); break;
    default:
      output->status = HybridPathStatus::UnsupportedKernel; break;
  }
}

/* Local original EV emission + transparency only in this increment. This is NOT
 * an NPR lighting implementation. A result is committed once after generation,
 * request and untouched-native-state checks by the owning host adapter. */
ccl_device void hybrid_path_resume(KernelGlobals kg,
                                   IntegratorState state,
                                   ccl_global float *render_buffer,
                                   const HybridPathResponse *response,
                                   HybridPathOutput *output)
{
  const auto queued = DeviceKernel(INTEGRATOR_STATE(state, path, queued_kernel));
  if (queued != DEVICE_KERNEL_INTEGRATOR_SHADE_SURFACE &&
      queued != DEVICE_KERNEL_INTEGRATOR_SHADE_SURFACE_RAYTRACE)
  { *output = HybridPathOutput{}; output->status = HybridPathStatus::ShaderMismatch; return; }
  hybrid_path_step(kg, state, render_buffer, SHADER_NONE, output);
  if (output->status != HybridPathStatus::SurfaceReady) { return; }
  if (output->surface.shader != response->expected_shader) {
    output->status = HybridPathStatus::ShaderMismatch; return;
  }
  /* Keep the original graph's raw RGB, including legal HDR values. Coverage
   * has its own bounded field; do not silently clamp/restrict RGB to [0,1]. */
  if (!isfinite_safe(response->radiance) || !isfinite_safe(response->transmittance))
  { output->status = HybridPathStatus::InvalidResponse; return; }
  const auto current = DeviceKernel(output->queued_kernel);
  const uint32_t flag = INTEGRATOR_STATE(state, path, flag);
  Spectrum contribution = INTEGRATOR_STATE(state, path, throughput) *
                          rgb_to_spectrum(response->radiance);
  film_clamp_light(kg, &contribution, INTEGRATOR_STATE(state, path, bounce) - 1);
  /* Combined contribution only. An EV lit response is not registered as an
   * emissive mesh light, and is never written via film_write_surface_emission. */
  film_write_combined_pass(kg, INTEGRATOR_STATE(state, path, visibility), flag,
      INTEGRATOR_STATE(state, path, sample), contribution,
      film_pass_pixel_render_buffer(kg, state, render_buffer));
  if (integrate_surface_terminate(state, flag) || is_zero(response->transmittance)) {
    integrator_path_terminate(kg, state, render_buffer, current);
  }
  else {
    INTEGRATOR_STATE_WRITE(state, path, throughput) *= rgb_to_spectrum(response->transmittance);
    INTEGRATOR_STATE_WRITE(state, ray, tmin) =
        intersection_t_offset(output->surface.intersection.t);
    path_state_next(kg, state, LABEL_TRANSMIT | LABEL_TRANSPARENT, SD_TRANSPARENT);
    integrator_path_next(state, current, DEVICE_KERNEL_INTEGRATOR_INTERSECT_CLOSEST);
  }
  output->status = HybridPathStatus::Advanced;
}
CCL_NAMESPACE_END
