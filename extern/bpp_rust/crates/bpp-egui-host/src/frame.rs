use egui::epaint::{ImageDelta, Mesh, Primitive};
use egui::{Context, FullOutput, PlatformOutput, Rect, TextureId};

use crate::{FrameGeometry, HostError};

const MAX_VERTICES: usize = 1 << 20;
const MAX_INDICES: usize = 6 * MAX_VERTICES;

/// Integer pixel scissor, relative to the top-left corner of the Blender region.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Scissor {
    pub min: [u32; 2],
    pub size: [u32; 2],
}

impl Scissor {
    fn clip(rect: Rect, frame: FrameGeometry, scale: f32) -> Option<Self> {
        let [x, y] = frame.pixels;
        let min_x = (rect.min.x * scale).floor().clamp(0.0, x as f32) as u32;
        let min_y = (rect.min.y * scale).floor().clamp(0.0, y as f32) as u32;
        let max_x = (rect.max.x * scale).ceil().clamp(0.0, x as f32) as u32;
        let max_y = (rect.max.y * scale).ceil().clamp(0.0, y as f32) as u32;
        (max_x > min_x && max_y > min_y).then(|| Self {
            min: [min_x, min_y],
            size: [max_x - min_x, max_y - min_y],
        })
    }
}

#[derive(Debug)]
pub struct DrawPacket {
    pub scissor: Scissor,
    pub mesh: Mesh,
}

pub struct Frame {
    pub draws: Vec<DrawPacket>,
    pub texture_updates: Vec<(TextureId, ImageDelta)>,
    pub texture_frees: Vec<TextureId>,
    pub platform: PlatformOutput,
    pub pixels_per_point: f32,
    pub repaint_after: std::time::Duration,
}

impl Frame {
    pub(crate) fn new(
        context: &Context,
        rect: FrameGeometry,
        mut output: FullOutput,
    ) -> Result<Self, HostError> {
        let texture_updates = std::mem::take(&mut output.textures_delta.set)
            .into_iter()
            .flat_map(|(id, updates)| updates.into_iter().map(move |update| (id, update)))
            .collect();
        let texture_frees = std::mem::take(&mut output.textures_delta.free)
            .into_iter()
            .collect();
        let mut vertices = 0;
        let mut indices = 0;
        let mut draws = Vec::new();
        for primitive in context.tessellate(output.shapes, output.pixels_per_point) {
            let Primitive::Mesh(mesh) = primitive.primitive else {
                // Custom callbacks have no place in a Blender render graph pass.
                return Err(HostError::Unavailable);
            };
            let Some(scissor) = Scissor::clip(primitive.clip_rect, rect, output.pixels_per_point)
            else {
                continue;
            };
            if mesh.is_empty() {
                continue;
            }
            vertices += mesh.vertices.len();
            indices += mesh.indices.len();
            if vertices > MAX_VERTICES || indices > MAX_INDICES {
                return Err(HostError::Limit);
            }
            draws.push(DrawPacket { scissor, mesh });
        }
        Ok(Self {
            draws,
            texture_updates,
            texture_frees,
            platform: output.platform_output,
            pixels_per_point: output.pixels_per_point,
            repaint_after: output
                .viewport_output
                .get(&egui::ViewportId::ROOT)
                .map_or(std::time::Duration::MAX, |viewport| viewport.repaint_delay),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use egui::{pos2, vec2};

    #[test]
    fn clip_is_rounded_outward_and_clamped_at_fractional_dpi() {
        let size = FrameGeometry {
            pixels: [200, 100],
            pixels_per_point: 1.5,
        };
        let clip = Rect::from_min_size(pos2(-1.0, 2.2), vec2(300.0, 8.0));
        assert_eq!(
            Scissor::clip(clip, size, 1.5),
            Some(Scissor {
                min: [0, 3],
                size: [200, 13],
            })
        );
        let outside = clip.translate(vec2(0.0, 100.0));
        assert_eq!(Scissor::clip(outside, size, 1.5), None);
    }
}
