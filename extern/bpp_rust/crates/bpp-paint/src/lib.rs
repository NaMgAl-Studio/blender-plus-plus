//! CPU paint operations on bounded rectangles of straight scene-linear or raw RGBA.
//! The host owns the image, UV projection, undo, and GPU synchronization.

mod bake;
mod brush;
mod layers;
mod recipes;
mod selection;

pub use bake::{BakeMap, BakeMesh, BakeTriangle, BakeVertex, MAX_BAKE_TRIANGLES};
pub use brush::{Brush, Point, Stroke};
pub use layers::{Blend, Layer, Mask, Pixels, StackItem, compose, compose_stack};
pub use recipes::{Generator, MaskEffect, Material, Patch, generate_mask, generate_material};
pub use selection::{MAX_SELECTION_POINTS, rasterize_selection};

pub type Pixel = [f32; 4];

pub const MAX_REGION_PIXELS: usize = 1024 * 1024;
pub const MAX_LAYERS: usize = 32;
pub const MAX_POINTS: usize = 4096;
const MAX_PIXEL_VISITS: usize = 16 * MAX_REGION_PIXELS;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PaintError {
    Geometry,
    Buffer,
    Value,
    Limit,
}

/// UDIM tile coordinates, where tile 1001 is `(0, 0)`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct UdimTile {
    pub u: u16,
    pub v: u16,
}

impl UdimTile {
    pub fn number(self) -> Option<u32> {
        if self.u >= 10 || self.v >= 100 {
            return None;
        }
        1001_u32.checked_add(u32::from(self.u) + 10 * u32::from(self.v))
    }

    pub fn from_number(number: u32) -> Option<Self> {
        let offset = number.checked_sub(1001).filter(|offset| *offset < 1000)?;
        Some(Self {
            u: (offset % 10) as u16,
            v: (offset / 10) as u16,
        })
    }
}

/// Supported channels for a multi-channel PBR layer.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PbrChannel {
    BaseColor,
    Metallic,
    Roughness,
    Normal,
    Height,
    Emission,
    Opacity,
}

impl PbrChannel {
    pub fn from_index(index: u32) -> Option<Self> {
        [
            Self::BaseColor,
            Self::Metallic,
            Self::Roughness,
            Self::Normal,
            Self::Height,
            Self::Emission,
            Self::Opacity,
        ]
        .get(index as usize)
        .copied()
    }
}

/// Resolution is deliberately bounded to Blender's current 8K tile target.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct TileResolution {
    pub width: u32,
    pub height: u32,
}

impl TileResolution {
    pub const MAX_DIMENSION: u32 = 8192;

    pub fn is_supported(self) -> bool {
        self.width > 0
            && self.height > 0
            && self.width <= Self::MAX_DIMENSION
            && self.height <= Self::MAX_DIMENSION
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Rect {
    pub x: u32,
    pub y: u32,
    pub width: u32,
    pub height: u32,
}

impl Rect {
    pub fn pixel_count(self, resolution: TileResolution) -> Result<usize, PaintError> {
        if !resolution.is_supported()
            || self.width == 0
            || self.height == 0
            || self
                .x
                .checked_add(self.width)
                .is_none_or(|x| x > resolution.width)
            || self
                .y
                .checked_add(self.height)
                .is_none_or(|y| y > resolution.height)
        {
            return Err(PaintError::Geometry);
        }
        let len = self.width as usize * self.height as usize;
        if len > MAX_REGION_PIXELS {
            return Err(PaintError::Limit);
        }
        Ok(len)
    }
}

fn unit(value: f32) -> bool {
    (0.0..=1.0).contains(&value)
}

fn valid_pixel([r, g, b, a]: Pixel) -> bool {
    [r, g, b]
        .into_iter()
        .all(|v| v.is_finite() && v.abs() <= 65504.0)
        && unit(a)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn udim_numbers_round_trip() {
        for tile in [
            UdimTile { u: 0, v: 0 },
            UdimTile { u: 9, v: 0 },
            UdimTile { u: 3, v: 2 },
        ] {
            assert_eq!(UdimTile::from_number(tile.number().unwrap()), Some(tile));
        }
        assert_eq!(UdimTile { u: 10, v: 0 }.number(), None);
        assert_eq!(UdimTile::from_number(1000), None);
    }

    #[test]
    fn tile_size_is_bounded() {
        assert!(
            TileResolution {
                width: 8192,
                height: 4096
            }
            .is_supported()
        );
        assert!(
            !TileResolution {
                width: 16384,
                height: 1024
            }
            .is_supported()
        );
    }
}
