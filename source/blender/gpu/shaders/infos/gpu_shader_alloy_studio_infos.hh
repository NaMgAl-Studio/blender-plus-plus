/* SPDX-FileCopyrightText: 2026 NaMgAl Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#ifdef GPU_SHADER
#  pragma once
#  include "gpu_shader_compat.hh"
#  include "gpu_srgb_to_framebuffer_space_infos.hh"
#endif

#include "gpu_shader_create_info.hh"

GPU_SHADER_INTERFACE_INFO(alloy_studio_iface)
SMOOTH(float2, atlas_uv)
SMOOTH(float4, vertex_color)
GPU_SHADER_INTERFACE_END()

GPU_SHADER_CREATE_INFO(gpu_shader_alloy_studio)
VERTEX_IN(0, float2, position)
VERTEX_IN(1, float2, uv)
VERTEX_IN(2, float4, color)
VERTEX_OUT(alloy_studio_iface)
FRAGMENT_OUT(0, float4, frag_color)
PUSH_CONSTANT(float4x4, ModelViewProjectionMatrix)
SAMPLER(0, sampler2D, atlas)
ADDITIONAL_INFO(gpu_srgb_to_framebuffer_space)
VERTEX_SOURCE("gpu_shader_alloy_studio_vert.glsl")
FRAGMENT_SOURCE("gpu_shader_alloy_studio_frag.glsl")
GPU_SHADER_CREATE_END()
