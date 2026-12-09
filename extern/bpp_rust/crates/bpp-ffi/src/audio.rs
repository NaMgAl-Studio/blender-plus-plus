use crate::sync::BppBytes;
use bpp_audio::SteamAudioLibrary;
use std::{
    ffi::{CStr, c_char, c_void},
    path::Path,
    ptr, slice, str,
};

pub const BPP_AUDIO_TAPS: usize = 512;
pub const BPP_AUDIO_TRANSITION: usize = 128;
pub const BPP_AUDIO_ERROR_BYTES: usize = 512;
const SIZE: usize = 2 * BPP_AUDIO_TAPS;
const _: () = assert!(SIZE == bpp_audio::IMPULSE_SIZE);
const _: () = assert!(BPP_AUDIO_TRANSITION == bpp_audio::TRANSITION);

#[derive(Debug)]
pub struct BppAudioSdk(SteamAudioLibrary);

/// # Safety
/// Path bytes must be readable and point to an explicitly trusted SDK installation.
/// `error` is a writable buffer of BPP_AUDIO_ERROR_BYTES, disjoint from the input.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_audio_sdk_open(
    path: BppBytes,
    error: *mut c_char,
) -> *mut BppAudioSdk {
    let result = (|| {
        if path.data.is_null() || !(1..=16_384).contains(&path.len) {
            return Err("Invalid Steam Audio SDK path".into());
        }
        // SAFETY: Caller provides the checked number of readable path bytes.
        let path = str::from_utf8(unsafe { slice::from_raw_parts(path.data, path.len) })
            .map_err(|_| "Steam Audio SDK path is not UTF-8")?;
        // SAFETY: Caller has opted in to this specific, trusted library.
        unsafe { SteamAudioLibrary::open(Path::new(path)) }
    })();
    match result {
        Ok(sdk) => Box::into_raw(Box::new(BppAudioSdk(sdk))),
        Err(message) => {
            if !error.is_null() {
                let count =
                    message.floor_char_boundary(message.len().min(BPP_AUDIO_ERROR_BYTES - 1));
                // SAFETY: Error storage is writable for BPP_AUDIO_ERROR_BYTES.
                unsafe {
                    ptr::copy_nonoverlapping(message.as_ptr(), error.cast(), count);
                    *error.add(count) = 0;
                }
            }
            ptr::null_mut()
        }
    }
}

/// # Safety
/// `sdk` is live and `name` is a readable NUL-terminated SDK symbol. Use the result
/// with the SDK signature only while the library is open.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_audio_sdk_symbol(
    sdk: *const BppAudioSdk,
    name: *const c_char,
) -> *mut c_void {
    if sdk.is_null() || name.is_null() {
        return ptr::null_mut();
    }
    // SAFETY: The caller supplies a live SDK handle and an SDK symbol with the official signature.
    unsafe { (*sdk).0.entry(CStr::from_ptr(name)) }.unwrap_or(ptr::null_mut())
}

/// # Safety
/// Consumes a handle previously returned by `bpp_ffi_audio_sdk_open`. Release SDK objects first.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_audio_sdk_close(sdk: *mut BppAudioSdk) {
    if !sdk.is_null() {
        // SAFETY: Caller has finished with the handle and all retrieved symbols.
        drop(unsafe { Box::from_raw(sdk) });
    }
}

/// Fixed-size stereo convolution. No allocation, I/O, locks, or SDK calls.
///
/// # Safety
/// `history`, `old`, and `current` each reference 2 * BPP_AUDIO_TAPS floats. `input`
/// references `frames` floats; `output` references `2 * frames` floats. `cursor` and
/// `fade` point to initialized state. Writable buffers may not overlap other inputs.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_audio_convolve(
    history: *mut f32,
    cursor: *mut usize,
    old: *const f32,
    current: *const f32,
    fade: *mut usize,
    input: *const f32,
    output: *mut f32,
    frames: usize,
) -> bool {
    if frames == 0
        || frames > 1024
        || history.is_null()
        || old.is_null()
        || current.is_null()
        || cursor.is_null()
        || fade.is_null()
        || input.is_null()
        || output.is_null()
    {
        return false;
    }
    // SAFETY: The caller supplies the disjoint, fixed-size state and sample buffers.
    unsafe {
        if *fade > BPP_AUDIO_TRANSITION || *cursor >= BPP_AUDIO_TAPS {
            return false;
        }
        bpp_audio::convolve(
            &mut *history.cast::<[f32; SIZE]>(),
            &mut *cursor,
            &*old.cast::<[f32; SIZE]>(),
            &*current.cast::<[f32; SIZE]>(),
            &mut *fade,
            slice::from_raw_parts(input, frames),
            slice::from_raw_parts_mut(output, 2 * frames),
        );
    }
    true
}
