/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include "kernel/hybrid_volume_types.h"
#include "kernel/integrator/volume_shader.h"

CCL_NAMESPACE_BEGIN

/* Copy only initialized native phase parameters. ShaderClosure has spare
 * storage which is NOT a serialization format and may contain uninitialized
 * bytes, especially for parameter-free Rayleigh. */
ccl_device_inline HybridVolumeStatus hybrid_volume_copy_phase(
    const ShaderClosure &source, ShaderVolumeClosure *target, uint *parameter_count)
{
  *target = ShaderVolumeClosure{};
  *parameter_count = 0;
  target->weight = source.weight;
  target->type = source.type;
  target->sample_weight = source.sample_weight;
  switch (source.type) {
    case CLOSURE_VOLUME_HENYEY_GREENSTEIN_ID:
      target->param[0] = reinterpret_cast<const HenyeyGreensteinVolume *>(&source)->g;
      *parameter_count = 1;
      break;
    case CLOSURE_VOLUME_DRAINE_ID: {
      const auto *value = reinterpret_cast<const DraineVolume *>(&source);
      target->param[0] = value->g;
      target->param[1] = value->alpha;
      *parameter_count = 2;
      break;
    }
    case CLOSURE_VOLUME_FOURNIER_FORAND_ID: {
      const auto *value = reinterpret_cast<const FournierForandVolume *>(&source);
      target->param[0] = value->c1;
      target->param[1] = value->c2;
      target->param[2] = value->c3;
      *parameter_count = 3;
      break;
    }
    case CLOSURE_VOLUME_RAYLEIGH_ID:
      break;
    default:
      return HybridVolumeStatus::UnsupportedNativePhase;
  }
  if (!isfinite_safe(spectrum_to_rgb(target->weight)) ||
      reduce_min(spectrum_to_rgb(target->weight)) < 0 ||
      !isfinite_safe(target->sample_weight) || target->sample_weight < 0)
  {
    return HybridVolumeStatus::NonFiniteCoefficients;
  }
  for (uint i = 0; i < *parameter_count; i++) {
    if (!isfinite_safe(target->param[i])) {
      return HybridVolumeStatus::NonFiniteCoefficients;
    }
  }
  return HybridVolumeStatus::Evaluated;
}

/* Read-only, single ORIGINAL stack-entry coefficient evaluation. This is not
 * boundary discovery, a volume integrator, or a Film write. It must be wired to
 * a live native state and authenticated host snapshot; an isolated compile is
 * not evidence that a hybrid renderer has executed it. */
ccl_device void hybrid_volume_coefficients_evaluate(
    KernelGlobals kg,
    ConstIntegratorState state,
    const HybridVolumeInput *input,
    HybridVolumeOutput *output,
    HybridVolumePhase *phases,
    const uint phase_capacity)
{
  *output = HybridVolumeOutput{};
#if defined(__VOLUME__) && !defined(__KERNEL_GPU__)
  if (input && input->version != HYBRID_VOLUME_ABI_VERSION) {
    output->status = HybridVolumeStatus::VersionMismatch;
    return;
  }
  if (!state || !input || !input->epoch || !input->generation || !input->request_id ||
      !input->medium_id)
  {
    return;
  }
  const auto queued = DeviceKernel(INTEGRATOR_STATE(state, path, queued_kernel));
  if (queued != DEVICE_KERNEL_INTEGRATOR_SHADE_VOLUME &&
      queued != DEVICE_KERNEL_INTEGRATOR_SHADE_VOLUME_RAY_MARCHING)
  {
    output->status = HybridVolumeStatus::NativeVolumeStageRequired;
    return;
  }
  output->epoch = input->epoch;
  output->generation = input->generation;
  output->request_id = input->request_id;
  output->medium_id = input->medium_id;
  if (input->authorized_backend != 2) {
    output->status = HybridVolumeStatus::UnauthorizedBackend;
    return;
  }
  if (input->stack_index < 0 || input->stack_index >= kernel_data.volume_stack_size ||
      input->expected_shader < 0 || input->expected_shader >= kg->shaders.width)
  {
    return;
  }
  VolumeStack entry = {};
  for (int i = 0; i <= input->stack_index; i++) {
    entry = volume_stack_read<false>(state, i);
    if (entry.shader == SHADER_NONE) {
      output->status = HybridVolumeStatus::StackEntryMismatch;
      return;
    }
  }
  if (entry.object != input->expected_object) {
    output->status = HybridVolumeStatus::StackEntryMismatch;
    return;
  }
  if ((entry.shader & SHADER_MASK) != input->expected_shader) {
    output->status = HybridVolumeStatus::ShaderMismatch;
    return;
  }
  if (entry.object != OBJECT_NONE && (entry.object < 0 || entry.object >= kg->objects.width)) {
    return;
  }
  if (!(kernel_data_fetch(shaders, input->expected_shader).flags & SD_HAS_VOLUME)) {
    output->status = HybridVolumeStatus::MissingVolumeOutput;
    return;
  }
  Ray ray;
  integrator_state_read_ray(state, &ray);
  const float end = INTEGRATOR_STATE(state, isect, prim) == PRIM_NONE ?
                        ray.tmax : fminf(ray.tmax, INTEGRATOR_STATE(state, isect, t));
  if (!isfinite_safe(input->distance) || !isfinite_safe(ray.P) ||
      !isfinite_safe(ray.D) || !isfinite_safe(ray.time) ||
      input->distance < ray.tmin || input->distance > end)
  {
    return;
  }
  ray.tmin = input->distance;
  ShaderData sd;
  shader_setup_from_volume(&sd, &ray, entry.object);
  sd.num_closure = 0;
  sd.num_closure_left = kernel_data.max_closures;
  sd.flag = SD_IS_VOLUME_SHADER_EVAL;
  sd.object_flag = 0;
  sd.closure_emission_background = zero_spectrum();
  sd.closure_transparent_extinction = zero_spectrum();
  const PathRayVisibility visibility = INTEGRATOR_STATE(state, path, visibility);
  /* Same stochastic texture seed and primary-transmit visibility as native
   * shade_volume_setup + volume_integrate. Do not consume a path RNG dimension
   * or mutate the waiting original state in order to supply this context. */
  sd.lcg_state = lcg_state_init(INTEGRATOR_STATE(state, path, rng_pixel),
                                INTEGRATOR_STATE(state, path, rng_offset),
                                INTEGRATOR_STATE(state, path, sample),
                                0x15b4f88d);
  const uint32_t flags = INTEGRATOR_STATE(state, path, flag) |
      (INTEGRATOR_STATE(state, path, bounce) == 0 ? PATH_RAY_VOLUME_PRIMARY_TRANSMIT : 0);
#  ifdef __OSL__
  output->shader_execution_backend = (kernel_data.kernel_features & KERNEL_FEATURE_OSL_SHADING) ? 2 : 1;
#  else
  output->shader_execution_backend = 1;
#  endif
  if (!volume_shader_eval_entry<false, KERNEL_FEATURE_NODE_MASK_VOLUME>(
          kg, state, &sd, entry, visibility, flags))
  {
    output->status = HybridVolumeStatus::StackEntryMismatch;
    return;
  }
  if (sd.flag & SD_CACHE_MISS) {
    output->status = HybridVolumeStatus::CacheMiss;
    return;
  }
  uint required = 0;
  float3 scattering = zero_float3();
  for (int i = 0; i < sd.num_closure; i++) {
    if (CLOSURE_IS_VOLUME_SCATTER(sd.closure[i].type)) {
      ShaderVolumeClosure value;
      uint count;
      const auto status = hybrid_volume_copy_phase(sd.closure[i], &value, &count);
      if (status != HybridVolumeStatus::Evaluated) {
        output->status = status;
        return;
      }
      required++;
      scattering += spectrum_to_rgb(sd.closure[i].weight);
    }
  }
  output->required_phase_capacity = required;
  if (required > phase_capacity || (required && !phases)) {
    output->status = HybridVolumeStatus::InsufficientPhaseCapacity;
    return;
  }
  const float3 extinction = (sd.flag & SD_EXTINCTION) ?
                                spectrum_to_rgb(sd.closure_transparent_extinction) :
                                zero_float3();
  const float3 emission = (sd.flag & SD_EMISSION) ?
                              spectrum_to_rgb(sd.closure_emission_background) :
                              zero_float3();
  if (!isfinite_safe(extinction) || !isfinite_safe(scattering) || !isfinite_safe(emission) ||
      reduce_min(extinction) < 0 || reduce_min(scattering) < 0 || reduce_min(emission) < 0)
  {
    output->status = HybridVolumeStatus::NonFiniteCoefficients;
    return;
  }
  /* Commit only after every validation. Closure values are exactly the native
   * original values; do not merge different g values or store a mean phase. */
  uint count = 0;
  for (int i = 0; i < sd.num_closure; i++) {
    if (!CLOSURE_IS_VOLUME_SCATTER(sd.closure[i].type)) {
      continue;
    }
    phases[count] = HybridVolumePhase{};
    hybrid_volume_copy_phase(
        sd.closure[i], &phases[count].closure, &phases[count].parameter_count);
    phases[count].medium_id = input->medium_id;
    phases[count].object = entry.object;
    phases[count].shader = input->expected_shader;
    count++;
  }
  output->object = entry.object;
  output->shader = input->expected_shader;
  output->phase_count = count;
  output->position = sd.P;
  output->extinction = extinction;
  output->scattering = scattering;
  output->emission = emission;
  output->ray_time = ray.time;
  output->shader_flags = sd.flag;
  output->status = HybridVolumeStatus::Evaluated;
#else
  output->status = HybridVolumeStatus::UnsupportedKernel;
#endif
}

CCL_NAMESPACE_END
