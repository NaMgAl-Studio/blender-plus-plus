/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "gpu_shader_create_info.hh"
GPU_SHADER_NAMED_INTERFACE_INFO(eevee_hybrid_shadow_page_iface, page_interp)
SMOOTH(float3, P)
SMOOTH(float3, shadow_position)
SMOOTH(float3, clip_vector)
SMOOTH(float2, barycentric)
GPU_SHADER_NAMED_INTERFACE_END(page_interp)
GPU_SHADER_CREATE_INFO(eevee_hybrid_shadow_page_iface_info)
VERTEX_OUT(eevee_hybrid_shadow_page_iface)
GPU_SHADER_CREATE_END()
