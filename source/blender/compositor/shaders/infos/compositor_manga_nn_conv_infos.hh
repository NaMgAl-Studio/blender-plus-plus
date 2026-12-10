/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/* Adapted from Mukosame/Anime2Sketch (MIT License) layer conventions. */

#ifdef GPU_SHADER
#  pragma once
#  include "gpu_shader_compat.hh"
#endif

#include "gpu_shader_create_info.hh"

GPU_SHADER_CREATE_INFO(compositor_manga_nn_conv)
LOCAL_GROUP_SIZE(16, 16)
PUSH_CONSTANT(int, in_w)
PUSH_CONSTANT(int, in_h)
PUSH_CONSTANT(int, out_w)
PUSH_CONSTANT(int, out_h)
PUSH_CONSTANT(int, in_c)
PUSH_CONSTANT(int, out_c)
PUSH_CONSTANT(int, kernel_size)
PUSH_CONSTANT(int, stride)
PUSH_CONSTANT(int, pad)
PUSH_CONSTANT(int, act_mode)
STORAGE_BUF(0, read, float, input_buf[])
STORAGE_BUF(1, read, float, weight_buf[])
STORAGE_BUF(2, read, float, bias_buf[])
STORAGE_BUF(3, write, float, output_buf[])
COMPUTE_SOURCE("compositor_manga_nn_conv.glsl")
DO_STATIC_COMPILATION()
GPU_SHADER_CREATE_END()
