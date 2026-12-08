/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include "kernel/hybrid_types.h"
#include "kernel/integrator/intersect_shadow.h"
#include "kernel/integrator/shade_shadow.h"

CCL_NAMESPACE_BEGIN

/* CPU shadow-state adapter, not a second visibility estimator or shadow map.
 * The owning host must authorize EVERY recorded native material before any
 * SVM/OSL execution; EV graphs remain exclusively in the original GPU adapter.
 * Native light sample, self/light primitive IDs, linking, RNG and throughput
 * are all carried by the actual IntegratorShadowStateCPU, not fabricated rays.
 * Volumes/curves still require their own shared authoritative services. */
/* Complete bounded native all-event traversal, with an unbounded host-owned
 * continuation identity list. No altered transparent depth, offset or sampling. */
ccl_device void hybrid_shadow_intersect(KernelGlobals kg, IntegratorShadowState state,
                                        const HybridShadowTraversal *history)
{
  Ray ray = {};
  integrator_state_read_shadow_ray(state, &ray);
  ray.self = history->original_self;
  const uint visibility = integrate_intersect_shadow_visibility(state);
  uint count = 0; float baked_throughput = 1.0f;
  scene_intersect_shadow_all(kg, state, &ray, visibility,
      integrate_shadow_max_transparent_hits(kg, state), &count, &baked_throughput,
      history->processed, history->processed_count, history->record_capacity);
  if (baked_throughput != 1.0f) {
    INTEGRATOR_STATE_WRITE(state, shadow_path, throughput) *= baked_throughput;
  }
  if (baked_throughput == 0.0f) {
    INTEGRATOR_STATE_WRITE(state, shadow_path, packed_num_hits) = 0;
    integrator_shadow_path_terminate(state, DEVICE_KERNEL_INTEGRATOR_INTERSECT_SHADOW);
    return;
  }
  const uint recorded = min(count, history->record_capacity);
  if (recorded) { sort_shadow_intersections(state, recorded); }
  INTEGRATOR_STATE_WRITE(state, shadow_path, packed_num_hits) = count;
  integrator_shadow_path_next(state, DEVICE_KERNEL_INTEGRATOR_INTERSECT_SHADOW,
                              DEVICE_KERNEL_INTEGRATOR_SHADE_SHADOW);
}

ccl_device void hybrid_shadow_surface(KernelGlobals kg,
                                      IntegratorShadowState state,
                                      const HybridShadowInput *input,
                                      HybridShadowOutput *output)
{
  *output = HybridShadowOutput{};
  const uint count = shadow_num_hits_get(INTEGRATOR_STATE(state, shadow_path, packed_num_hits));
  output->num_recorded_hits = min(count, input->record_capacity);
  output->more_hits = count > input->record_capacity;
  if (INTEGRATOR_STATE(state, shadow_path, queued_kernel) != DEVICE_KERNEL_INTEGRATOR_SHADE_SHADOW ||
      input->hit < 0 || input->hit >= output->num_recorded_hits)
  { output->surface.status = HybridSurfaceStatus::ShaderMismatch; return; }

  integrator_state_read_shadow_ray(state, &output->ray);
  integrator_state_read_shadow_ray_self(state, &output->ray);
  auto &surface = output->surface;
  integrator_state_read_shadow_isect(state, &surface.intersection, input->hit);
  ShaderDataTinyStorage storage;
  ShaderData *sd = AS_SHADER_DATA(&storage);
  shader_setup_from_ray(kg, sd, &output->ray, &surface.intersection);
  surface.shader = sd->shader & SHADER_MASK;
  surface.position = sd->P; surface.normal = sd->N; surface.geometric_normal = sd->Ng;
  surface.status = HybridSurfaceStatus::Hit;
  if (input->authorized_shader == SHADER_NONE) { return; }
  if (input->authorized_shader != surface.shader)
  { surface.status = HybridSurfaceStatus::ShaderMismatch; return; }
  /* Medium boundary intervals are a separate required service. No bypass. */
  if (sd->shader_flag & SD_HAS_VOLUME)
  { surface.status = HybridSurfaceStatus::UnsupportedVolume; return; }
  ShaderEvalResult status = SHADER_EVAL_EMPTY;
  const Spectrum T = integrate_transparent_surface_shadow(kg, state, input->hit, status);
  if (status == SHADER_EVAL_CACHE_MISS)
  { surface.status = HybridSurfaceStatus::CacheMiss; return; }
  surface.transmittance = spectrum_to_rgb(T);
  surface.status = HybridSurfaceStatus::Evaluated;
}

/* Caller has already verified generation/request identity and exact native
 * shader. Only the original shadow path is changed; the film is untouched. */
ccl_device bool hybrid_shadow_commit(KernelGlobals kg,
                                      IntegratorShadowState state,
                                      const HybridShadowResponse *response)
{
  HybridShadowInput gate{response->hit, SHADER_NONE, response->record_capacity};
  HybridShadowOutput current;
  hybrid_shadow_surface(kg, state, &gate, &current);
  if (current.surface.status != HybridSurfaceStatus::Hit ||
      current.surface.shader != response->expected_shader ||
      !isfinite_safe(response->transmittance)) { return false; }
  const float3 T = response->transmittance;
  INTEGRATOR_STATE_WRITE(state, shadow_path, throughput) *= rgb_to_spectrum(T);
  INTEGRATOR_STATE_WRITE(state, shadow_path, transparent_bounce) += 1;
  INTEGRATOR_STATE_WRITE(state, shadow_path, rng_offset) += PRNG_BOUNCE_NUM;
  if (is_zero(INTEGRATOR_STATE(state, shadow_path, throughput)) ||
      INTEGRATOR_STATE(state, shadow_path, volume_bounds_bounce) > VOLUME_BOUNDS_MAX)
  {
    integrator_shadow_path_terminate(state, DEVICE_KERNEL_INTEGRATOR_SHADE_SHADOW);
  }
  return true;
}

/* Native buffer capacity remains continuation/backpressure, not path depth.
 * Medium integration must precede this for volume scenes; the current owning
 * host still rejects those explicitly. This does not declare volume support. */
ccl_device void hybrid_shadow_finish(KernelGlobals kg,
                                     IntegratorShadowState state,
                                     ccl_global float *render_buffer,
                                     const uint record_capacity)
{
  if (INTEGRATOR_STATE(state, shadow_path, queued_kernel) != DEVICE_KERNEL_INTEGRATOR_SHADE_SHADOW)
  { return; }
  const uint count = INTEGRATOR_STATE(state, shadow_path, packed_num_hits);
  if (count > record_capacity) {
    const int last = min(count, record_capacity) - 1;
    /* Inclusive boundary. The CPU traversal history, not a spatial offset,
     * prevents duplicates while retaining every still-unprocessed equal-t hit. */
    INTEGRATOR_STATE_WRITE(state, shadow_ray, tmin) =
        INTEGRATOR_STATE_ARRAY(state, shadow_isect, last, t);
    integrator_shadow_path_next(state, DEVICE_KERNEL_INTEGRATOR_SHADE_SHADOW,
                                DEVICE_KERNEL_INTEGRATOR_INTERSECT_SHADOW);
    return;
  }
  /* Owned visibility queries return throughput to the original EV GPU and
   * never allocate/write a second Film. Native CY light paths still commit here. */
  if (render_buffer) {
    guiding_record_direct_light(kg, state);
    film_write_direct_light(kg, state, render_buffer);
  }
  integrator_shadow_path_terminate(state, DEVICE_KERNEL_INTEGRATOR_SHADE_SHADOW);
}

CCL_NAMESPACE_END
