/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Adapted from ashukae/ComfyUI-MangaScreen (MIT License): MangaPanel. */

#ifdef GPU_SHADER
#  pragma once
#  include "gpu_shader_compat.hh"
#endif

#include "gpu_shader_create_info.hh"

GPU_SHADER_CREATE_INFO(compositor_manga_panel)
LOCAL_GROUP_SIZE(16, 16)
PUSH_CONSTANT(float, target_aspect)
PUSH_CONSTANT(float, crop_x)
PUSH_CONSTANT(float, crop_y)
PUSH_CONSTANT(int, border_px)
PUSH_CONSTANT(int, margin_px)
PUSH_CONSTANT(int, paper_mode)
PUSH_CONSTANT(float, ink_strength)
SAMPLER(0, sampler2D, input_tx)
IMAGE(0, SFLOAT_16_16_16_16, write, image2D, output_img)
COMPUTE_SOURCE("compositor_manga_panel.glsl")
DO_STATIC_COMPILATION()
GPU_SHADER_CREATE_END()
