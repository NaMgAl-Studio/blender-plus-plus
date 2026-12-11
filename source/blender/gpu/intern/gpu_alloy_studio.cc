/* SPDX-FileCopyrightText: 2026 NaMgAl Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include "GPU_alloy_studio.hh"
#include "GPU_context.hh"
#include "GPU_init_exit.hh"

#ifdef WITH_VULKAN_BACKEND
#  include "vk_batch.hh"
#  include "vk_context.hh"
#endif

namespace blender {

bool GPU_alloy_studio_context_get(GPUAlloyVulkanContext &r_context)
{
#ifdef WITH_VULKAN_BACKEND
  if (GPU_is_init() && GPU_context_active_get() && GPU_backend_get_type() == GPU_BACKEND_VULKAN) {
    gpu::VKContext *context = gpu::VKContext::get();
    GHOST_VulkanHandles handles = {};
    if (context && context->ghost_vulkan_handles_get(handles)) {
      r_context = {reinterpret_cast<uintptr_t>(handles.physical_device),
                   reinterpret_cast<uintptr_t>(handles.device),
                   reinterpret_cast<uintptr_t>(handles.queue),
                   reinterpret_cast<uintptr_t>(vkGetDeviceProcAddr)};
      return true;
    }
  }
#endif
  r_context = {};
  return false;
}

void GPU_alloy_studio_draw([[maybe_unused]] gpu::Batch *batch,
                           [[maybe_unused]] const uint32_t index_first,
                           [[maybe_unused]] const uint32_t index_count,
                           [[maybe_unused]] const uintptr_t draw_indexed_proc)
{
#ifdef WITH_VULKAN_BACKEND
  BLI_assert(GPU_backend_get_type() == GPU_BACKEND_VULKAN);
  BLI_assert(draw_indexed_proc != 0 && index_count != 0 && batch->elem != nullptr);
  gpu::unwrap(batch)->draw_with_dispatch(
      index_first, index_count, 0, 1, reinterpret_cast<PFN_vkCmdDrawIndexed>(draw_indexed_proc));
#endif
}

}  // namespace blender
