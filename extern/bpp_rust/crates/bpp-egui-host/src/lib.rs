//! Planned host draws studio-tool regions into Blender's active Vulkan swapchain/command
//! buffer through `egui-ash` or `egui-wgpu`, sharing Blender's `VkDevice` and `VkQueue`.
//! It must not create another device, queue, swapchain, or frame loop; native `bl_ui` panels
//! and editors remain intact. Audited upstreams contribute selected `ui-egui` widgets only,
//! not their `eframe` shells. Preserve MIT/Apache notices and omit ArtCraft branding.

pub mod start_screen;

use bpp_ffi::BlenderHandle;

/// Backend selected by the native Blender window/context.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GraphicsBackend {
    Vulkan,
}

/// GPU handles supplied by the owning Blender renderer; this crate does not own them.
#[derive(Clone, Copy)]
pub struct VulkanContext<'a> {
    pub instance: &'a ash::Instance,
    pub device: &'a ash::Device,
    pub color_format: wgpu::TextureFormat,
}

/// An editor region mounted into the Blender window.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Region {
    pub id: u64,
    pub owner: BlenderHandle,
    pub min: [f32; 2],
    pub size: [f32; 2],
}

impl Region {
    pub fn is_valid(self) -> bool {
        self.id != 0
            && self.owner.validate().is_ok()
            && self.min.into_iter().chain(self.size).all(f32::is_finite)
            && self.size.into_iter().all(|length| length >= 0.0)
    }
}

/// UI state is recreated per frame; domain changes are sent back as commands by the host.
#[derive(Clone, Debug, Default)]
pub struct EguiRegionHost {
    context: egui::Context,
}

impl EguiRegionHost {
    pub fn context(&self) -> &egui::Context {
        &self.context
    }

    pub fn run_frame(
        &self,
        input: egui::RawInput,
        mut draw: impl FnMut(&egui::Context),
    ) -> egui::FullOutput {
        self.context.run_ui(input, |ui| draw(ui.ctx()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use bpp_ffi::SceneHandle;

    #[test]
    fn region_rejects_non_finite_or_null_data() {
        let valid = Region {
            id: 1,
            owner: SceneHandle::new(1, 1).into(),
            min: [0.0, 0.0],
            size: [128.0, 64.0],
        };
        assert!(valid.is_valid());
        assert!(
            !Region {
                size: [f32::NAN, 1.0],
                ..valid
            }
            .is_valid()
        );
        assert!(
            !Region {
                owner: BlenderHandle::NULL,
                ..valid
            }
            .is_valid()
        );
    }
}
