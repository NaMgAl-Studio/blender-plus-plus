/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Adapted from ashukae/ComfyUI-MangaScreen (MIT License): MangaLevels. */

#ifdef GPU_SHADER
#  pragma once
#  include "gpu_shader_compat.hh"
#endif

#include "gpu_shader_create_info.hh"

GPU_SHADER_CREATE_INFO(compositor_manga_levels)
LOCAL_GROUP_SIZE(16, 16)
PUSH_CONSTANT(float, shadow_cutoff)
PUSH_CONSTANT(float, highlight_cutoff)
PUSH_CONSTANT(float, gamma_val)
PUSH_CONSTANT(int, hdr_rolloff)
SAMPLER(0, sampler2D, input_tx)
IMAGE(0, SFLOAT_16_16_16_16, write, image2D, output_img)
COMPUTE_SOURCE("compositor_manga_levels.glsl")
DO_STATIC_COMPILATION()
GPU_SHADER_CREATE_END()
