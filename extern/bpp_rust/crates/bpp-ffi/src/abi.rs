//! Stable, allocation-free C entry points for the Blender/Rust integration.

use core::ffi::c_char;
use core::mem::size_of;

use crate::{BlenderHandle, DirtyFlags, HandleError};

/// Version of the C ABI contract, independent of crate semver.
pub const BPP_ABI_VERSION: u32 = 1;

/// C-compatible mirror of the Depsgraph recalc bitmask.
#[repr(transparent)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct BppDirtyMask(pub u32);

impl From<DirtyFlags> for BppDirtyMask {
    fn from(flags: DirtyFlags) -> Self {
        Self(flags.bits())
    }
}

/// ABI metadata exposed for host compatibility checks.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct BppStats {
    pub abi_version: u32,
    pub handle_size: u32,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppStemPlacement {
    pub frame: i64,
    pub delay_seconds: f64,
    pub status: i32,
}

/// Convert the absolute BWF sample timestamp to the previous scene frame and exact residual.
#[unsafe(no_mangle)]
pub extern "C" fn bpp_ffi_place_stem(
    time_reference: u64,
    origin_samples: u64,
    start_frame: i64,
    sample_rate: u32,
    fps_num: u32,
    fps_den: u32,
) -> BppStemPlacement {
    use bpp_bridge::interchange::{BroadcastWave, place_stem};
    match place_stem(
        BroadcastWave {
            time_reference,
            sample_rate,
        },
        origin_samples,
        start_frame,
        fps_num,
        fps_den,
    ) {
        Ok(position) => BppStemPlacement {
            frame: position.frame,
            delay_seconds: position.delay_seconds,
            status: 0,
        },
        Err(_) => BppStemPlacement {
            frame: 0,
            delay_seconds: 0.0,
            status: -1,
        },
    }
}

static VERSION_STRING: &[u8] = b"0.1.0\0";

/// Return the ABI version expected by this Rust library.
#[unsafe(no_mangle)]
pub extern "C" fn bpp_ffi_abi_version() -> u32 {
    BPP_ABI_VERSION
}

/// Return whether a value contains a non-null handle with a recognized kind.
#[unsafe(no_mangle)]
pub extern "C" fn bpp_ffi_handle_is_valid(handle: BlenderHandle) -> bool {
    handle.validate().is_ok()
}

/// Return a stable numeric error for a malformed handle, or zero when it is valid.
#[unsafe(no_mangle)]
pub extern "C" fn bpp_ffi_handle_error(handle: BlenderHandle) -> i32 {
    handle.validate().err().map_or(0, HandleError::code)
}

/// Return the Blender recalc-flag name for a bit index, or null for an unused bit.
#[unsafe(no_mangle)]
pub extern "C" fn bpp_ffi_dirty_flag_name(bit_index: u32) -> *const c_char {
    let name = match bit_index {
        0 => c"TRANSFORM",
        1 => c"GEOMETRY",
        2 => c"ANIMATION",
        3 => c"PSYS_REDO",
        4 => c"PSYS_RESET",
        5 => c"PSYS_CHILD",
        6 => c"PSYS_PHYS",
        7 => c"SHADING",
        9 => c"SELECT",
        10 => c"BASE_FLAGS",
        11 => c"POINT_CACHE",
        12 => c"EDITORS",
        13 => c"SYNC_TO_EVAL",
        14 => c"SEQUENCER_STRIPS",
        15 => c"FRAME_CHANGE",
        16 => c"AUDIO_FPS",
        17 => c"AUDIO_VOLUME",
        18 => c"AUDIO_MUTE",
        19 => c"AUDIO_LISTENER",
        20 => c"AUDIO",
        21 => c"PARAMETERS",
        23 => c"SOURCE",
        24 => c"TAG_FOR_UNDO",
        25 => c"NTREE_OUTPUT",
        26 => c"HIERARCHY",
        _ => return core::ptr::null(),
    };
    name.as_ptr()
}

/// Return the human-readable name for a known handle kind, or null for unknown values.
#[unsafe(no_mangle)]
pub extern "C" fn bpp_ffi_handle_kind_name(kind: u32) -> *const c_char {
    match crate::HandleKind::from_raw(kind) {
        Some(kind) => kind.c_name().as_ptr(),
        None => core::ptr::null(),
    }
}

/// Report the fixed-size ABI structures used by the host.
#[unsafe(no_mangle)]
pub extern "C" fn bpp_ffi_stats() -> BppStats {
    BppStats {
        abi_version: BPP_ABI_VERSION,
        handle_size: size_of::<BlenderHandle>() as u32,
    }
}

/// Return the crate version as a static NUL-terminated string.
#[unsafe(no_mangle)]
pub extern "C" fn bpp_ffi_version() -> *const c_char {
    VERSION_STRING.as_ptr().cast()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::SceneHandle;

    #[test]
    fn abi_functions_report_static_contract() {
        assert_eq!(bpp_ffi_abi_version(), 1);
        assert!(bpp_ffi_handle_is_valid(SceneHandle::new(1, 1).into()));
        assert!(!bpp_ffi_handle_is_valid(BlenderHandle::NULL));
        assert_eq!(bpp_ffi_handle_error(BlenderHandle::NULL), -1);
        assert_eq!(
            bpp_ffi_stats().handle_size as usize,
            size_of::<BlenderHandle>()
        );
        assert!(!bpp_ffi_version().is_null());
    }
}
