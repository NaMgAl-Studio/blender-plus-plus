/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once
#include "gpu_shader_create_info.hh"
GPU_SHADER_CREATE_INFO(eevee_hybrid_source_index_readback)
LOCAL_GROUP_SIZE(64)
PUSH_CONSTANT(int, source_index_start)
PUSH_CONSTANT(int, source_index_count)
PUSH_CONSTANT(int, source_index_base)
PUSH_CONSTANT(int, source_index_is_32bit)
STORAGE_BUF(0, read, uint, source_native_indices[])
STORAGE_BUF(1, write, uint, source_original_corners[])
COMPUTE_SOURCE("eevee_hybrid_source_index_readback_comp.glsl")
DO_STATIC_COMPILATION()
GPU_SHADER_CREATE_END()
