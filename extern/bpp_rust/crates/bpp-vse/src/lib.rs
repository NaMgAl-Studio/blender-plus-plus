//! VSE data-model boundary informed by FilmCraft's `time`, `edit`, `media`, `interchange`,
//! and `audio-dsp` crates; its `ui-egui` is a source of selected tool widgets only. Blender's
//! native VSE and editors remain intact, and GPU work must share Blender's Vulkan context.
//! Preserve MIT/Apache notices for any adapted code and remove ArtCraft marks, copy, and assets.

use bpp_ffi::SequenceHandle;

/// A color sample represented in scene-linear RGB with straight alpha.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct LinearRgba {
    pub red: f32,
    pub green: f32,
    pub blue: f32,
    pub alpha: f32,
}

pub fn srgb_to_linear(channel: f32) -> f32 {
    let channel = channel.clamp(0.0, 1.0);
    if channel <= 0.04045 {
        channel / 12.92
    } else {
        ((channel + 0.055) / 1.055).powf(2.4)
    }
}

pub fn linear_to_srgb(channel: f32) -> f32 {
    let channel = channel.max(0.0);
    if channel <= 0.003_130_8 {
        channel * 12.92
    } else {
        1.055 * channel.powf(1.0 / 2.4) - 0.055
    }
}

/// Three-point editorial operation, expressed in frame coordinates.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ThreePointEdit {
    pub source_in: i64,
    pub source_out: i64,
    pub timeline_at: i64,
}

impl ThreePointEdit {
    pub fn duration(self) -> Option<i64> {
        self.source_out
            .checked_sub(self.source_in)
            .filter(|duration| *duration > 0)
    }
}

/// Link to the corresponding Blender strip without taking ownership of the strip.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct StripRef {
    pub handle: SequenceHandle,
    pub edit: ThreePointEdit,
}

/// Interchange formats supported by the planned VSE interchange layer.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum InterchangeFormat {
    Fcpxml,
    OpenTimelineIo,
}

/// GPU composition backend selected by Blender's host.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct CompositorBackend {
    pub output_format: wgpu::TextureFormat,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn srgb_transfer_round_trips() {
        for value in [0.0, 0.01, 0.2, 0.5, 1.0] {
            let recovered = linear_to_srgb(srgb_to_linear(value));
            assert!((recovered - value).abs() < 1e-5);
        }
    }

    #[test]
    fn three_point_edit_requires_positive_duration() {
        assert_eq!(
            ThreePointEdit {
                source_in: 10,
                source_out: 50,
                timeline_at: 300,
            }
            .duration(),
            Some(40)
        );
        assert_eq!(
            ThreePointEdit {
                source_in: 50,
                source_out: 10,
                timeline_at: 0,
            }
            .duration(),
            None
        );
    }
}
