//! Bounded interchange and finishing math. Blender's native Sequencer owns edits and pixels.

mod captions;
mod fcpxml;
mod loudness;
mod time;
pub mod velocity;

pub use captions::{Caption, CaptionFormat, MAX_CAPTION_BYTES, write_captions};
pub use fcpxml::{Clip, Marker, Media, Timeline, read_fcpxml, write_fcpxml};
pub use loudness::{Loudness, MAX_METER_FRAMES, METER_RATE, Meter};
pub use time::Time;

use std::fmt;

pub const MAX_XML_BYTES: usize = 2 * 1024 * 1024;

#[derive(Debug, PartialEq, Eq)]
pub enum EditError {
    Limit(&'static str),
    Time,
    Format(String),
    InvalidGrade,
    InvalidCaption(&'static str),
    InvalidAudio(&'static str),
}

impl fmt::Display for EditError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Limit(what) => write!(f, "FCPXML {what} exceeds the interchange limit"),
            Self::Time => f.write_str("invalid or out-of-range FCPXML rational time"),
            Self::Format(detail) => write!(f, "FCPXML: {detail}"),
            Self::InvalidGrade => {
                f.write_str("grade requires finite exposure and blend values within bounds")
            }
            Self::InvalidCaption(detail) => write!(f, "Caption export: {detail}"),
            Self::InvalidAudio(detail) => write!(f, "Role meter: {detail}"),
        }
    }
}

impl std::error::Error for EditError {}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Exposure {
    stops: f32,
    blend: f32,
}

impl Exposure {
    pub fn new(stops: f32, blend: f32) -> Result<Self, EditError> {
        if !(-10.0..=10.0).contains(&stops) || !(0.0..=1.0).contains(&blend) {
            return Err(EditError::InvalidGrade);
        }
        Ok(Self { stops, blend })
    }

    /// The multiplier composes an exposure and a linear interpolation with the original.
    pub fn gain(self) -> f32 {
        1.0 + (self.stops.exp2() - 1.0) * self.blend
    }

    /// Scene-linear premultiplied RGBA, without display transforms or clamping HDR values.
    pub fn apply(self, [r, g, b, a]: [f32; 4]) -> [f32; 4] {
        let gain = self.gain();
        [r * gain, g * gain, b * gain, a]
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exposure_blends_in_linear_light_preserving_coverage_and_hdr() {
        assert_eq!(
            Exposure::new(2.0, 0.5)
                .unwrap()
                .apply([0.25, 0.5, -0.125, 0.25]),
            [0.625, 1.25, -0.3125, 0.25],
        );
        assert!(Exposure::new(1.0, f32::NAN).is_err());
    }
}
