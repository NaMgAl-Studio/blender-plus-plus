/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include "kernel/types.h"

CCL_NAMESPACE_BEGIN

/* CPU risk-prototype ABI. Not a GPU capability declaration or a beauty integrator.
 * Intersect first, resolve the original material on the host, then explicitly authorize
 * Cycles evaluation of that exact shader. An EV hit must never enter SVM/OSL. */
struct HybridSurfaceInput {
  Ray ray;
  int evaluate_shader = SHADER_NONE;
  uint seed = 0;
  uint sample = 0;
  uint rng_offset = 0;
  uint16_t bounce = 0;
  uint16_t transparent_bounce = 0;
  uint16_t diffuse_bounce = 0;
  uint16_t glossy_bounce = 0;
  uint16_t transmission_bounce = 0;
};

/* Native full SURFACE evaluation at an authorized GPU raster fragment. The
 * caller state is private; this never authorizes an EV graph in CY. */
struct HybridViewSurfaceInput {
  Ray ray = {};
  int object = OBJECT_NONE, primitive = PRIM_NONE, expected_shader = SHADER_NONE;
  float u = 0, v = 0, distance = 0;
  float3 position = {}, dPdx = {}, dPdy = {}, dDdx = {}, dDdy = {};
};

/* Exact GPU-raster fragment on an authorized native triangle. The owning host
 * supplies the actual lamp-view ray/time and native shadow-parent state. Full
 * GPU derivatives are converted to the native compact representation only
 * inside the kernel; UV derivatives retain the real raster quad. */
struct HybridShadowPageInput {
  Ray ray = {};
  int object = OBJECT_NONE, primitive = PRIM_NONE, expected_shader = SHADER_NONE;
  float u = 0, v = 0, distance = 0;
  float3 position = {}, dPdx = {}, dPdy = {}, dDdx = {}, dDdy = {};
};

enum class HybridSurfaceStatus {
  Miss,
  Hit,
  Evaluated,
  ShaderMismatch,
  UnsupportedGeometry,
  UnsupportedVolume,
  UnsupportedPortal,
  CacheMiss,
};

struct HybridSurfaceOutput {
  HybridSurfaceStatus status = HybridSurfaceStatus::Miss;
  Intersection intersection = {};
  int shader = SHADER_NONE;
  float3 position = {};
  float3 normal = {};
  float3 geometric_normal = {};
  float3 transmittance = {};
};

/* A real CPU integrator step. The entire IntegratorStateCPU remains adapter-owned;
 * no reconstructed probe ray substitutes for a camera/BSDF-generated path. */
enum class HybridPathStatus { Advanced, SurfaceReady, Complete, UnsupportedShadow,
                              UnsupportedKernel, ShaderMismatch, InvalidResponse,
                              ShadowIntersectReady, ShadowSurfaceReady };
struct HybridPathOutput {
  HybridPathStatus status = HybridPathStatus::Advanced;
  int queued_kernel = 0;
  int shadow_state = -1; /* 0 regular light, 1 native AO; never a fabricated path */
  HybridSurfaceOutput surface;
  Ray ray = {};
};
struct HybridPathResponse {
  int expected_shader = SHADER_NONE;
  float3 radiance = {};
  float3 transmittance = {};
};

/* CPU adapter-owned traversal history. The original self and light IDs survive
 * multiple native all-event traversals, including >buffer-capacity co-planar
 * surfaces. Only these exact processed intersections are skipped. */
struct HybridShadowTraversal {
  const Intersection *processed = nullptr;
  uint processed_count = 0;
  RaySelfPrimitives original_self = {};
  uint record_capacity = 32; /* backpressure quantum, NEVER a transparent depth */
};
struct HybridShadowInput { int hit = 0; int authorized_shader = SHADER_NONE; uint record_capacity = 32; };
struct HybridShadowOutput {
  HybridSurfaceOutput surface;
  Ray ray = {};
  int num_recorded_hits = 0;
  bool more_hits = false;
};
struct HybridShadowResponse {
  int hit = 0;
  int expected_shader = SHADER_NONE;
  float3 transmittance = {};
  uint record_capacity = 32;
};
/* Adapter-owned synchronous node service. No ShaderData/GPU pointers cross epochs. */
struct HybridRaycastAttributeInput { uint64_t id = 0; uint8_t output_type = 0; };
struct HybridRaycastAttributeOutput { float3 value = {}; bool found = false; };
struct HybridRaycastInput {
  Ray caller_ray = {};
  Intersection caller_intersection = {};
  int expected_caller_shader = SHADER_NONE;
  float3 position = {}, direction = {};
  float distance = 0, bump_filter_width = 0;
  bool only_local = false;
  const HybridRaycastAttributeInput *attributes = nullptr;
  uint attribute_count = 0;
};
enum class HybridRaycastStatus { InvalidInput, CallerMismatch, Miss, Hit, UnsupportedKernel };
struct HybridRaycastOutput {
  HybridRaycastStatus status = HybridRaycastStatus::InvalidInput;
  HybridSurfaceOutput caller, hit;
  bool self_hit = false;
  float hit_distance = 0;
  float3 hit_position = {}, hit_normal = {};
};
CCL_NAMESPACE_END
