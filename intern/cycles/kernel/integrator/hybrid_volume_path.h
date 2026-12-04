/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include "kernel/hybrid_volume_types.h"
#include "kernel/integrator/megakernel.h"

CCL_NAMESPACE_BEGIN

/* Observe real native camera/boundary/BSDF paths, not a synthetic ray/stack.
 * This is a CY-only diagnostic precursor. Each surface and volume continuation
 * is separately authorized by its host. Shadow services remain fail-closed. */
ccl_device void hybrid_volume_path_step(KernelGlobals kg,
                                        IntegratorState state,
                                        float *render_buffer,
                                        const int authorized_shader,
                                        const bool authorized_volume,
                                        HybridVolumePathOutput *output)
{
  *output = HybridVolumePathOutput{};
  if (INTEGRATOR_STATE(&state->shadow, shadow_path, queued_kernel) ||
      INTEGRATOR_STATE(&state->ao, shadow_path, queued_kernel))
  {
    output->status = HybridVolumePathStatus::UnsupportedShadow;
    return;
  }
  const auto queued = DeviceKernel(INTEGRATOR_STATE(state, path, queued_kernel));
  output->queued_kernel = queued;
  if (!queued) {
    output->status = HybridVolumePathStatus::Complete;
    return;
  }
  integrator_state_read_ray(state, &output->ray);
  integrator_state_read_isect(state, &output->intersection);
  if (queued == DEVICE_KERNEL_INTEGRATOR_SHADE_VOLUME ||
      queued == DEVICE_KERNEL_INTEGRATOR_SHADE_VOLUME_RAY_MARCHING)
  {
    if (!authorized_volume) {
      output->status = HybridVolumePathStatus::VolumeReady;
      return;
    }
  }
  if (queued == DEVICE_KERNEL_INTEGRATOR_SHADE_SURFACE ||
      queued == DEVICE_KERNEL_INTEGRATOR_SHADE_SURFACE_RAYTRACE)
  {
    output->shader = intersection_get_shader(kg, &output->intersection);
    if (authorized_shader == SHADER_NONE) {
      output->status = HybridVolumePathStatus::SurfaceReady;
      return;
    }
    if (output->shader != authorized_shader) {
      output->status = HybridVolumePathStatus::ShaderMismatch;
      return;
    }
  }
  switch (queued) {
    case DEVICE_KERNEL_INTEGRATOR_INTERSECT_CLOSEST:
      integrator_intersect_closest(kg, state, render_buffer); break;
    case DEVICE_KERNEL_INTEGRATOR_INTERSECT_VOLUME_STACK:
      integrator_intersect_volume_stack(kg, state); break;
    case DEVICE_KERNEL_INTEGRATOR_SHADE_SURFACE:
      integrator_shade_surface(kg, state, render_buffer); break;
    case DEVICE_KERNEL_INTEGRATOR_SHADE_SURFACE_RAYTRACE:
      integrator_shade_surface_raytrace(kg, state, render_buffer); break;
    case DEVICE_KERNEL_INTEGRATOR_SHADE_VOLUME:
      integrator_shade_volume(kg, state, render_buffer); break;
    case DEVICE_KERNEL_INTEGRATOR_SHADE_VOLUME_RAY_MARCHING:
      integrator_shade_volume_ray_marching(kg, state, render_buffer); break;
    case DEVICE_KERNEL_INTEGRATOR_SHADE_BACKGROUND:
      integrator_shade_background(kg, state, render_buffer); break;
    case DEVICE_KERNEL_INTEGRATOR_SHADE_LIGHT_FORWARD:
      integrator_shade_light_forward(kg, state, render_buffer); break;
    default:
      output->status = HybridVolumePathStatus::UnsupportedKernel; break;
  }
}

CCL_NAMESPACE_END
