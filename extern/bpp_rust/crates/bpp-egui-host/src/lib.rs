//! UI frames for native Blender regions. The host never owns a Vulkan device or queue.

pub mod finishing;
pub mod fonts;
mod frame;
mod input;
pub mod matgraph;
pub mod paint;
mod vulkan;

#[cfg(feature = "launcher")]
pub mod start_screen;

pub use frame::{DrawPacket, Frame, Scissor};
pub use input::{FrameGeometry, InputEvent};
pub use vulkan::BorrowedVulkan;

use egui::{Context, Ui};
use input::RegionInput;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum HostError {
    Invalid,
    Outside,
    Limit,
    Unavailable,
}

#[derive(Clone, Debug)]
pub struct EguiRegionHost {
    context: Context,
    input: RegionInput,
}

impl Default for EguiRegionHost {
    fn default() -> Self {
        let context = Context::default();
        bpp_theme::ThemeTokens::default().apply(&context);
        Self {
            context,
            input: RegionInput::default(),
        }
    }
}

impl EguiRegionHost {
    pub fn context(&self) -> &Context {
        &self.context
    }

    pub fn event(&mut self, rect: FrameGeometry, event: InputEvent) -> Result<(), HostError> {
        self.input.push(rect, event)
    }

    pub fn run_frame(
        &mut self,
        rect: FrameGeometry,
        time_seconds: f64,
        texture_limit: u32,
        mut draw: impl FnMut(&mut Ui),
    ) -> Result<Frame, HostError> {
        let input = self.input.take(rect, time_seconds, texture_limit)?;
        let output = self.context.run_ui(input, |ui| draw(ui));
        Frame::new(&self.context, rect, output)
    }
}
