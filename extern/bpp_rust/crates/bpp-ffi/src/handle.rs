//! Opaque, kind-checked references to Blender datablocks.
//!
//! A handle mirrors what `BKE_id_*` returns to C: an index into Blender's own bookkeeping
//! plus a generation counter that invalidates stale handles after a datablock is freed and
//! its slot is reused. Rust never dereferences it.

use core::ffi::CStr;
use core::fmt;

/// Which datablock type a [`BlenderHandle`] refers to.
///
/// The discriminants are part of the C ABI (`BppHandle::kind`) and must not be reordered.
#[repr(u32)]
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum HandleKind {
    /// `Scene` (`DNA_scene_types.h`).
    Scene = 1,
    /// `Object`.
    Object = 2,
    /// `Material`.
    Material = 3,
    /// `Image` (`DNA_image_types.h`).
    Image = 4,
    /// `Sequence` — a VSE strip.
    Sequence = 5,
    /// `Speaker` (`DNA_speaker_types.h`).
    Speaker = 6,
    Action = 7,
    Curve = 8,
}

impl HandleKind {
    /// Decode a raw kind emitted by the C++ side. Unknown values are rejected rather than
    /// reinterpreted, so a new Blender datablock cannot silently masquerade as `Object`.
    pub const fn from_raw(raw: u32) -> Option<Self> {
        match raw {
            1 => Some(Self::Scene),
            2 => Some(Self::Object),
            3 => Some(Self::Material),
            4 => Some(Self::Image),
            5 => Some(Self::Sequence),
            6 => Some(Self::Speaker),
            7 => Some(Self::Action),
            8 => Some(Self::Curve),
            _ => None,
        }
    }

    /// The DNA identifier (`Scene`, `Object`, ...) used in log lines and RNA paths.
    pub const fn name(self) -> &'static str {
        match self {
            Self::Scene => "Scene",
            Self::Object => "Object",
            Self::Material => "Material",
            Self::Image => "Image",
            Self::Sequence => "Sequence",
            Self::Speaker => "Speaker",
            Self::Action => "Action",
            Self::Curve => "Curve",
        }
    }

    /// NUL-terminated spelling, for the C ABI.
    pub const fn c_name(self) -> &'static CStr {
        match self {
            Self::Scene => c"Scene",
            Self::Object => c"Object",
            Self::Material => c"Material",
            Self::Image => c"Image",
            Self::Sequence => c"Sequence",
            Self::Speaker => c"Speaker",
            Self::Action => c"Action",
            Self::Curve => c"Curve",
        }
    }
}

impl fmt::Display for HandleKind {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.name())
    }
}

/// A validated Blender-side index.
#[repr(transparent)]
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct RawId(u32);

impl RawId {
    /// Index as delivered by the C++ side.
    pub const fn get(self) -> u32 {
        self.0
    }
}

/// Why a [`BlenderHandle`] could not be used.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum HandleError {
    /// The handle was never filled in (all-zero), e.g. an optional datablock that is unset.
    Null,
    /// The handle is non-null but its `kind` field is not a [`HandleKind`].
    UnknownKind(u32),
    /// A typed wrapper received a handle of a different datablock type.
    KindMismatch {
        /// The type the caller required.
        expected: HandleKind,
        /// The type the handle actually carries.
        found: HandleKind,
    },
}

impl HandleError {
    /// The datablock type the caller asked for, when the mismatch is known.
    pub const fn expected(self) -> Option<HandleKind> {
        match self {
            Self::KindMismatch { expected, .. } => Some(expected),
            _ => None,
        }
    }

    /// Stable, allocation-free error code for the C ABI and for structured logging.
    pub const fn code(self) -> i32 {
        match self {
            Self::Null => -1,
            Self::UnknownKind(_) => -2,
            Self::KindMismatch { .. } => -3,
        }
    }
}

impl fmt::Display for HandleError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Null => f.write_str("null Blender handle"),
            Self::UnknownKind(raw) => write!(f, "unknown Blender handle kind {raw}"),
            Self::KindMismatch { expected, found } => {
                write!(f, "expected a {expected} handle, got a {found} handle")
            }
        }
    }
}

impl std::error::Error for HandleError {}

/// Opaque reference to one datablock living in the C++ core.
///
/// `#[repr(C)]` because it crosses the ABI by value; the layout is documented in
/// `include/bpp_rust.h` as `BppHandle`.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct BlenderHandle {
    /// Blender-side index; `0` means "unset".
    pub id: u32,
    /// A [`HandleKind`] discriminant.
    pub kind: u32,
    /// Bumped whenever Blender reuses `id` for a different datablock.
    pub generation: u32,
}

impl BlenderHandle {
    /// The all-zero handle, `BppHandle{0, 0, 0}`.
    pub const NULL: Self = Self {
        id: 0,
        kind: 0,
        generation: 0,
    };

    /// Build a handle for `kind` from an index and a generation counter.
    pub const fn new(kind: HandleKind, id: u32, generation: u32) -> Self {
        Self {
            id,
            kind: kind as u32,
            generation,
        }
    }

    /// `true` for [`Self::NULL`] and for any zero index.
    pub const fn is_null(self) -> bool {
        self.id == 0
    }

    /// Resolve the kind, rejecting values the Rust side does not know about.
    pub const fn kind(self) -> Result<HandleKind, HandleError> {
        match HandleKind::from_raw(self.kind) {
            Some(kind) => Ok(kind),
            None => Err(HandleError::UnknownKind(self.kind)),
        }
    }

    /// Full validation used by the C entry point and by every typed wrapper.
    pub const fn validate(self) -> Result<RawId, HandleError> {
        if self.is_null() {
            return Err(HandleError::Null);
        }
        match self.kind() {
            Ok(_) => Ok(RawId(self.id)),
            Err(err) => Err(err),
        }
    }
}

macro_rules! typed_handles {
    ($($(#[$meta:meta])* $name:ident => $kind:ident),* $(,)?) => {$(
        $(#[$meta])*
        #[repr(transparent)]
        #[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
        pub struct $name(BlenderHandle);

        impl $name {
            /// The single datablock type this wrapper accepts.
            pub const KIND: HandleKind = HandleKind::$kind;

            /// Wrap `id`/`generation` without touching Blender memory.
            pub const fn new(id: u32, generation: u32) -> Self {
                Self(BlenderHandle::new(Self::KIND, id, generation))
            }

            /// Check that `handle` really is a [`Self::KIND`] handle.
            pub const fn from_raw(handle: BlenderHandle) -> Result<Self, HandleError> {
                match handle.kind() {
                    Ok(kind) => {
                        if kind as u32 == Self::KIND as u32 {
                            if handle.is_null() {
                                Err(HandleError::Null)
                            } else {
                                Ok(Self(handle))
                            }
                        } else {
                            Err(HandleError::KindMismatch { expected: Self::KIND, found: kind })
                        }
                    }
                    Err(err) => Err(err),
                }
            }

            /// The untyped handle, for the C ABI.
            pub const fn raw(self) -> BlenderHandle {
                self.0
            }

            /// Blender-side index.
            pub const fn id(self) -> u32 {
                self.0.id
            }

            /// Generation cookie guarding against slot reuse.
            pub const fn generation(self) -> u32 {
                self.0.generation
            }

            /// `true` when this handle points at nothing.
            pub const fn is_null(self) -> bool {
                self.0.is_null()
            }
        }

        impl From<$name> for BlenderHandle {
            fn from(value: $name) -> Self {
                value.0
            }
        }

        impl TryFrom<BlenderHandle> for $name {
            type Error = HandleError;

            fn try_from(handle: BlenderHandle) -> Result<Self, Self::Error> {
                Self::from_raw(handle)
            }
        }
    )*};
}

typed_handles! {
    /// A `Scene` datablock: the render, view-layer and Depsgraph root.
    SceneHandle => Scene,
    /// An `Object` datablock: transform, evaluated geometry, modifier stack.
    ObjectHandle => Object,
    /// A `Material` datablock: the shader node tree shared by EEVEE and Cycles.
    MaterialHandle => Material,
    /// An `Image` datablock: viewport, UDIM tile and render-result pixels.
    ImageHandle => Image,
    /// A `Sequence` strip in the Video Sequencer (`bpp-vse`'s editorial model).
    SequenceHandle => Sequence,
    /// A `Speaker` datablock, the anchor for Steam Audio sources.
    SpeakerHandle => Speaker,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn null_handle_is_rejected() {
        assert!(BlenderHandle::NULL.is_null());
        assert_eq!(
            BlenderHandle::NULL.validate().unwrap_err(),
            HandleError::Null
        );
    }

    #[test]
    fn unknown_kind_is_not_reinterpreted() {
        let handle = BlenderHandle {
            id: 12,
            kind: 99,
            generation: 1,
        };
        assert_eq!(handle.validate().unwrap_err(), HandleError::UnknownKind(99));
    }

    #[test]
    fn kind_mismatch_reports_both_sides() {
        let scene: BlenderHandle = SceneHandle::new(3, 2).into();
        let err = MaterialHandle::from_raw(scene).unwrap_err();
        assert_eq!(
            err,
            HandleError::KindMismatch {
                expected: HandleKind::Material,
                found: HandleKind::Scene,
            }
        );
        assert_eq!(err.code(), -3);
        assert_eq!(
            err.to_string(),
            "expected a Material handle, got a Scene handle"
        );
    }

    #[test]
    fn typed_round_trip_preserves_identity() {
        let image = ImageHandle::new(900, 4);
        let raw = image.raw();
        assert_eq!(ImageHandle::try_from(raw).expect("same kind"), image);
        assert_eq!(image.id(), 900);
        assert_eq!(image.generation(), 4);
        assert!(!image.is_null());
    }

    #[test]
    fn null_typed_handle_is_rejected() {
        let raw = BlenderHandle::new(HandleKind::Object, 0, 0);
        assert_eq!(ObjectHandle::from_raw(raw).unwrap_err(), HandleError::Null);
    }
}
