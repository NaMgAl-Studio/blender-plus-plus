/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include "kernel/types.h"

CCL_NAMESPACE_BEGIN

/* CPU volume-coefficient service ABI. The host authenticates epoch/generation
 * and backend/material mapping before dispatch. Kernels never accept an EV
 * material as a native Cycles volume, and never fabricate a volume stack. */
constexpr uint HYBRID_VOLUME_ABI_VERSION = 2;

enum class HybridVolumeStatus {
  VersionMismatch,
  NativeVolumeStageRequired,
  InvalidInput,
  UnsupportedKernel,
  UnauthorizedBackend,
  StackEntryMismatch,
  ShaderMismatch,
  CacheMiss,
  MissingVolumeOutput,
  UnsupportedNativePhase,
  InsufficientPhaseCapacity,
  NonFiniteCoefficients,
  Evaluated,
};
struct HybridVolumeInput {
  uint version = HYBRID_VOLUME_ABI_VERSION;
  uint64_t epoch = 0, generation = 0, request_id = 0, medium_id = 0;
  int authorized_backend = 0; /* Exactly2=Cycles, not a node-semantics profile. */
  int stack_index = -1;
  int expected_object = OBJECT_NONE;
  int expected_shader = SHADER_NONE;
  float distance = 0; /* Point on the ORIGINAL current ray, not a new probe ray. */
};
struct HybridVolumePhase {
  /* Copy the native phase value, including closure type, RGB weight and all
   * original parameters. No pointer into ShaderData crosses this boundary. */
  ShaderVolumeClosure closure = {};
  uint parameter_count = 0;
  uint64_t medium_id = 0;
  int object = OBJECT_NONE, shader = SHADER_NONE;
};
struct HybridVolumeOutput {
  uint version = HYBRID_VOLUME_ABI_VERSION;
  HybridVolumeStatus status = HybridVolumeStatus::InvalidInput;
  uint64_t epoch = 0, generation = 0, request_id = 0, medium_id = 0;
  int object = OBJECT_NONE, shader = SHADER_NONE;
  uint required_phase_capacity = 0, phase_count = 0;
  float3 position = {}, extinction = {}, scattering = {}, emission = {};
  float ray_time = 0;
  uint shader_flags = 0;
  uint shader_execution_backend = 0; /* 1=SVM, 2=OSL; actual native kernel branch. */
};

/* Native CPU path stepping for the all-CY coefficient observer only. The host
 * must authenticate ALL original material graphs before calling this. This
 * does not grant permission to run an EV volume through a Cycles graph. */
enum class HybridVolumePathStatus {
  Advanced, Complete, SurfaceReady, VolumeReady, ShaderMismatch,
  UnsupportedKernel, UnsupportedShadow,
};
struct HybridVolumePathOutput {
  HybridVolumePathStatus status = HybridVolumePathStatus::Advanced;
  int queued_kernel = 0, shader = SHADER_NONE;
  Ray ray = {};
  Intersection intersection = {};
};

CCL_NAMESPACE_END
