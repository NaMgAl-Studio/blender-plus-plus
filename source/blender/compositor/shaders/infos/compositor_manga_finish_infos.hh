/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Adapted from ashukae/ComfyUI-MangaScreen (MIT License): MangaFinish. */

#ifdef GPU_SHADER
#  pragma once
#  include "gpu_shader_compat.hh"
#endif

#include "gpu_shader_create_info.hh"

GPU_SHADER_CREATE_INFO(compositor_manga_finish)
LOCAL_GROUP_SIZE(16, 16)
PUSH_CONSTANT(int, auto_tone_levels)
PUSH_CONSTANT(float, halftone_frequency)
PUSH_CONSTANT(float, highlight_cutoff)
PUSH_CONSTANT(float, shadow_cutoff)
PUSH_CONSTANT(float, light_screentone)
PUSH_CONSTANT(float, dark_screentone)
PUSH_CONSTANT(float, tone_contrast)
PUSH_CONSTANT(float, ink_threshold)
PUSH_CONSTANT(float, white_highlights)
PUSH_CONSTANT(int, has_ink_lines)
SAMPLER(0, sampler2D, input_tx)
SAMPLER(1, sampler2D, pen_tx)
IMAGE(0, SFLOAT_16_16_16_16, write, image2D, output_img)
COMPUTE_SOURCE("compositor_manga_finish.glsl")
DO_STATIC_COMPILATION()
GPU_SHADER_CREATE_END()
