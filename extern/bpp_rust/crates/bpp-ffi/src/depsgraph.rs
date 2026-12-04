//! Bit-for-bit `ID_RECALC_*` mirrors for the Blender++/Rust boundary.

/// Recalculation flags from Blender's `DNA_ID.h`.
#[repr(transparent)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub struct DirtyFlags(u32);

impl DirtyFlags {
    pub const NONE: Self = Self(0);
    pub const TRANSFORM: Self = Self(1 << 0);
    pub const GEOMETRY: Self = Self(1 << 1);
    pub const ANIMATION: Self = Self(1 << 2);
    pub const PSYS_REDO: Self = Self(1 << 3);
    pub const PSYS_RESET: Self = Self(1 << 4);
    pub const PSYS_CHILD: Self = Self(1 << 5);
    pub const PSYS_PHYS: Self = Self(1 << 6);
    pub const SHADING: Self = Self(1 << 7);
    pub const SELECT: Self = Self(1 << 9);
    pub const BASE_FLAGS: Self = Self(1 << 10);
    pub const POINT_CACHE: Self = Self(1 << 11);
    pub const EDITORS: Self = Self(1 << 12);
    pub const SYNC_TO_EVAL: Self = Self(1 << 13);
    pub const SEQUENCER_STRIPS: Self = Self(1 << 14);
    pub const FRAME_CHANGE: Self = Self(1 << 15);
    pub const AUDIO_FPS: Self = Self(1 << 16);
    pub const AUDIO_VOLUME: Self = Self(1 << 17);
    pub const AUDIO_MUTE: Self = Self(1 << 18);
    pub const AUDIO_LISTENER: Self = Self(1 << 19);
    pub const AUDIO: Self = Self(1 << 20);
    pub const PARAMETERS: Self = Self(1 << 21);
    pub const SOURCE: Self = Self(1 << 23);
    pub const TAG_FOR_UNDO: Self = Self(1 << 24);
    pub const NTREE_OUTPUT: Self = Self(1 << 25);
    pub const HIERARCHY: Self = Self(1 << 26);
    pub const ALL: Self = Self(u32::MAX);

    pub const fn from_bits_retain(bits: u32) -> Self {
        Self(bits)
    }

    pub const fn bits(self) -> u32 {
        self.0
    }

    pub const fn intersects(self, other: Self) -> bool {
        self.0 & other.0 != 0
    }

    pub const fn contains(self, other: Self) -> bool {
        self.0 & other.0 == other.0
    }
}

impl core::ops::BitOr for DirtyFlags {
    type Output = Self;

    fn bitor(self, rhs: Self) -> Self::Output {
        Self(self.0 | rhs.0)
    }
}

impl core::ops::BitOrAssign for DirtyFlags {
    fn bitor_assign(&mut self, rhs: Self) {
        self.0 |= rhs.0;
    }
}

impl core::ops::BitAnd for DirtyFlags {
    type Output = Self;

    fn bitand(self, rhs: Self) -> Self::Output {
        Self(self.0 & rhs.0)
    }
}

/// One named dirty event, useful when converting a `DirtyFlags` mask to logs or UI messages.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DirtyTag {
    Transform,
    Geometry,
    Animation,
    Shading,
    Sequencer,
    Audio,
}

impl DirtyTag {
    pub const fn flags(self) -> DirtyFlags {
        match self {
            Self::Transform => DirtyFlags::TRANSFORM,
            Self::Geometry => DirtyFlags::GEOMETRY,
            Self::Animation => DirtyFlags::ANIMATION,
            Self::Shading => DirtyFlags::SHADING,
            Self::Sequencer => DirtyFlags::SEQUENCER_STRIPS,
            Self::Audio => DirtyFlags::AUDIO,
        }
    }
}

/// A compact set of dirty bits received for one handle.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct DirtySet(DirtyFlags);

impl DirtySet {
    pub const fn new(flags: DirtyFlags) -> Self {
        Self(flags)
    }

    pub const fn flags(self) -> DirtyFlags {
        self.0
    }

    pub const fn contains(self, tag: DirtyTag) -> bool {
        self.0.contains(tag.flags())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn flags_match_blender_recalc_bits() {
        assert_eq!(DirtyFlags::TRANSFORM.bits(), 1);
        assert_eq!(DirtyFlags::GEOMETRY.bits(), 1 << 1);
        assert_eq!(DirtyFlags::SHADING.bits(), 1 << 7);
        assert_eq!(DirtyFlags::SEQUENCER_STRIPS.bits(), 1 << 14);
        assert!(DirtyFlags::ALL.contains(DirtyFlags::HIERARCHY));
    }

    #[test]
    fn dirty_set_queries_named_tags() {
        let dirty = DirtySet::new(DirtyFlags::TRANSFORM | DirtyFlags::SHADING);
        assert!(dirty.contains(DirtyTag::Transform));
        assert!(!dirty.contains(DirtyTag::Geometry));
    }
}
