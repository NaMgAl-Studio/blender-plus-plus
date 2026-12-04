//! Paint/bake model boundary informed by TextureCraft's `paint`, `bake`, `texel`, `geom`,
//! and `formats` crates; selected `ui-egui` panels serve new studio tools only. Planned
//! cooked outputs stream directly into Blender `Image` (`ImBuf`) datablocks and Principled
//! BSDF sockets using Blender's Vulkan context. Keep native editors intact; preserve
//! MIT/Apache notices and strip ArtCraft names, marks, and assets.

use bpp_ffi::{ImageHandle, ObjectHandle};

/// UDIM tile coordinates, where tile 1001 is `(0, 0)`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct UdimTile {
    pub u: u16,
    pub v: u16,
}

impl UdimTile {
    pub fn number(self) -> Option<u32> {
        if self.u >= 10 {
            return None;
        }
        1001_u32.checked_add(u32::from(self.u) + 10 * u32::from(self.v))
    }

    pub fn from_number(number: u32) -> Option<Self> {
        let offset = number.checked_sub(1001)?;
        let tile = Self {
            u: (offset % 10) as u16,
            v: (offset / 10) as u16,
        };
        (tile.number() == Some(number)).then_some(tile)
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

/// Target data for a future seam-aware projection or mesh-map bake operation.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PaintTarget {
    pub image: ImageHandle,
    pub object: ObjectHandle,
    pub tile: UdimTile,
    pub channel: PbrChannel,
}

/// GPU backend descriptor; resource creation remains owned by Blender's renderer.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PaintGpuTarget {
    pub format: wgpu::TextureFormat,
    pub resolution: TileResolution,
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
