/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include "kernel/bvh/bvh.h"
#include "kernel/geom/shader_data.h"
#include "kernel/hybrid_types.h"
#include "kernel/integrator/surface_shader.h"

CCL_NAMESPACE_BEGIN

/* Native Cycles surface-shadow evaluation, not a geometric visibility boolean.
 * This prototype is deliberately separate from the beauty kernel until the EV adapter and
 * contribution ownership are implemented. It does not evaluate a medium segment. */
ccl_device void hybrid_surface_evaluate(KernelGlobals kg,
                                        const HybridSurfaceInput *input,
                                        HybridSurfaceOutput *output)
{
  *output = HybridSurfaceOutput{};
  if (!scene_intersect(kg, &input->ray, PATH_RAY_VISIBILITY_SHADOW, &output->intersection)) {
    return;
  }
  if (!(output->intersection.type & PRIMITIVE_TRIANGLE)) {
    output->status = HybridSurfaceStatus::UnsupportedGeometry;
    return;
  }
  ShaderData sd;
  shader_setup_from_ray(kg, &sd, &input->ray, &output->intersection);
  output->shader = sd.shader & SHADER_MASK;
  output->position = sd.P;
  output->normal = sd.N;
  output->geometric_normal = sd.Ng;
  output->status = HybridSurfaceStatus::Hit;
  if (input->evaluate_shader == SHADER_NONE) {
    return;
  }
  if (input->evaluate_shader != output->shader) {
    output->status = HybridSurfaceStatus::ShaderMismatch;
    return;
  }
  if (sd.shader_flag & SD_HAS_VOLUME) {
    output->status = HybridSurfaceStatus::UnsupportedVolume;
    return;
  }

  IntegratorShadowStateCPU storage = {};
  IntegratorShadowState state = &storage;
  storage.shadow_path.rng_pixel = input->seed;
  storage.shadow_path.sample = input->sample;
  storage.shadow_path.rng_offset = input->rng_offset;
  storage.shadow_path.bounce = input->bounce;
  storage.shadow_path.transparent_bounce = input->transparent_bounce;
  storage.shadow_path.diffuse_bounce = input->diffuse_bounce;
  storage.shadow_path.glossy_bounce = input->glossy_bounce;
  storage.shadow_path.transmission_bounce = input->transmission_bounce;
  storage.shadow_path.visibility = PATH_RAY_VISIBILITY_SHADOW;
  storage.shadow_volume_stack[0].shader = SHADER_NONE;
  integrator_state_write_shadow_ray(state, &input->ray);
  surface_shader_eval<KERNEL_FEATURE_NODE_MASK_SURFACE_SHADOW>(
      kg, state, &sd, nullptr, PATH_RAY_VISIBILITY_SHADOW, PATH_RAY_FLAG_NONE);
  if (sd.flag & SD_CACHE_MISS) {
    output->status = HybridSurfaceStatus::CacheMiss;
    return;
  }
  if (sd.flag & SD_RAY_PORTAL) {
    output->status = HybridSurfaceStatus::UnsupportedPortal;
    return;
  }
  output->transmittance = spectrum_to_rgb(surface_shader_transparency(&sd));
  output->status = HybridSurfaceStatus::Evaluated;
}

CCL_NAMESPACE_END
