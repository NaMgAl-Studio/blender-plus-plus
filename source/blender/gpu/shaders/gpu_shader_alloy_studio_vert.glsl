/* SPDX-FileCopyrightText: 2026 NaMgAl Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include "infos/gpu_shader_alloy_studio_infos.hh"

VERTEX_SHADER_CREATE_INFO(gpu_shader_alloy_studio)

void main()
{
  gl_Position = ModelViewProjectionMatrix * float4(position, 0.0f, 1.0f);
  atlas_uv = uv;
  vertex_color = color;
}
