/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
/* The current shader dependency processor resolves actual includes before
 * injecting create-info resources. TYPEDEF_SOURCE alone does not register a
 * shared type dependency for this legacy GLSL root. Keep the host header out
 * of ordinary create-info C++ compilation, as in the native gpencil infos. */
#ifdef GPU_SHADER
#  include "eevee_hybrid_source_coverage_shared.hh"
#endif
#include "gpu_shader_create_info.hh"
GPU_SHADER_NAMED_INTERFACE_INFO(eevee_hybrid_source_coverage_iface, source_interp)
SMOOTH(float3, P)
SMOOTH(float3, N)
SMOOTH(float2, barycentric)
GPU_SHADER_NAMED_INTERFACE_END(source_interp)
GPU_SHADER_CREATE_INFO(eevee_hybrid_source_coverage)
VERTEX_IN(0, float3, pos)
VERTEX_IN(1, float3, nor)
VERTEX_IN(2, float2, barycentric)
VERTEX_OUT(eevee_hybrid_source_coverage_iface)
PUSH_CONSTANT(float4x4, source_model)
PUSH_CONSTANT(float4x4, source_view)
PUSH_CONSTANT(float4x4, source_projection)
PUSH_CONSTANT(int, source_object_id)
PUSH_CONSTANT(int2, source_primitive_key)
PUSH_CONSTANT(float, source_hash_scale)
PUSH_CONSTANT(float, source_hash_offset)
SAMPLER(0, sampler2D, source_native_response)
FRAGMENT_OUT(0, float4, source_normal)
FRAGMENT_OUT(1, uint, source_id)
FRAGMENT_OUT(2, uint2, source_primitive)
BUILTINS(BuiltinBits::CLIP_CONTROL)
VERTEX_SOURCE("eevee_hybrid_source_coverage_vert.glsl")
FRAGMENT_SOURCE("eevee_hybrid_source_coverage_frag.glsl")
DO_STATIC_COMPILATION()
GPU_SHADER_CREATE_END()

GPU_SHADER_NAMED_INTERFACE_INFO(eevee_hybrid_source_coverage_capture_iface, source_capture_interp)
SMOOTH(float3, P)
SMOOTH(float3, N)
SMOOTH(float2, barycentric)
FLAT(float3, vertex0)
FLAT(float3, vertex1)
FLAT(float3, vertex2)
GPU_SHADER_NAMED_INTERFACE_END(source_capture_interp)

GPU_SHADER_CREATE_INFO(eevee_hybrid_source_coverage_capture)
TYPEDEF_SOURCE("eevee_hybrid_source_coverage_shared.hh")
VERTEX_IN(0, float3, pos)
VERTEX_IN(1, float3, nor)
VERTEX_IN(2, float2, barycentric)
VERTEX_IN(3, float3, triangle_v0)
VERTEX_IN(4, float3, triangle_v1)
VERTEX_IN(5, float3, triangle_v2)
VERTEX_OUT(eevee_hybrid_source_coverage_capture_iface)
PUSH_CONSTANT(float4x4, source_model)
PUSH_CONSTANT(float4x4, source_view)
PUSH_CONSTANT(float4x4, source_projection)
PUSH_CONSTANT(float3, source_view_origin)
PUSH_CONSTANT(int2, source_capture_extent)
PUSH_CONSTANT(int4, source_capture_token)
STORAGE_BUF(0, write, HybridSourceCoverageFragment, source_fragments[])
FRAGMENT_OUT(0, float4, source_capture_dummy)
BUILTINS(BuiltinBits::CLIP_CONTROL)
VERTEX_SOURCE("eevee_hybrid_source_coverage_capture_vert.glsl")
FRAGMENT_SOURCE("eevee_hybrid_source_coverage_capture_frag.glsl")
DO_STATIC_COMPILATION()
GPU_SHADER_CREATE_END()
