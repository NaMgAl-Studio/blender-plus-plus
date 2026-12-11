/* SPDX-FileCopyrightText: 2026 NaMgAl Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

#include <cstdint>

namespace blender {

namespace gpu {
class Batch;
}

struct GPUAlloyVulkanContext {
  uintptr_t physical_device = 0;
  uintptr_t device = 0;
  uintptr_t queue = 0;
  uintptr_t get_device_proc_addr = 0;

  bool operator==(const GPUAlloyVulkanContext &) const = default;
};

/** Borrow the Vulkan handles associated with the active region's native context. */
bool GPU_alloy_studio_context_get(GPUAlloyVulkanContext &r_context);

/** Enqueue into the active framebuffer's indexed graph pass, using native resource tracking. */
void GPU_alloy_studio_draw(gpu::Batch *batch,
                           uint32_t index_first,
                           uint32_t index_count,
                           uintptr_t draw_indexed_proc);

}  // namespace blender
