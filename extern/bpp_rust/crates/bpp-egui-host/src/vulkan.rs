use ash::vk::{self, Handle};

use crate::HostError;

/// A dispatch table borrowed from GHOST. Allocations, submissions and synchronization belong
/// to Blender; the native indexed render-graph node consumes the resolved Vulkan entry point.
#[derive(Clone, Copy)]
pub struct BorrowedVulkan {
    _physical_device: vk::PhysicalDevice,
    _device: vk::Device,
    _queue: vk::Queue,
    draw_indexed: vk::PFN_vkCmdDrawIndexed,
}

impl BorrowedVulkan {
    /// # Safety
    /// Nonzero handles must belong to the same live GHOST Vulkan context. The resolver must be
    /// that context's `vkGetDeviceProcAddr`. The resolved function is only valid until teardown.
    pub unsafe fn from_raw(
        physical_device: usize,
        device: usize,
        queue: usize,
        resolver: usize,
    ) -> Result<Self, HostError> {
        if [physical_device, device, queue, resolver].contains(&0) {
            return Err(HostError::Unavailable);
        }
        // SAFETY: The loader address and device were supplied by the owning Vulkan backend.
        let resolve: vk::PFN_vkGetDeviceProcAddr = unsafe { std::mem::transmute(resolver) };
        let device = vk::Device::from_raw(device as u64);
        // SAFETY: The caller supplies a live device and the command name is static.
        let proc_addr = unsafe { resolve(device, c"vkCmdDrawIndexed".as_ptr()) }
            .ok_or(HostError::Unavailable)?;
        // SAFETY: Vulkan returned the typed entry point for exactly this command.
        let draw_indexed = unsafe {
            std::mem::transmute::<unsafe extern "system" fn(), vk::PFN_vkCmdDrawIndexed>(proc_addr)
        };
        Ok(Self {
            _physical_device: vk::PhysicalDevice::from_raw(physical_device as u64),
            _device: device,
            _queue: vk::Queue::from_raw(queue as u64),
            draw_indexed,
        })
    }

    pub fn draw_indexed_proc(self) -> usize {
        self.draw_indexed as usize
    }
}
