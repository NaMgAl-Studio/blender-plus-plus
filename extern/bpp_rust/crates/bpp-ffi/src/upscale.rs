use crate::sync::BppBytes;
use bpp_upscale::FsrProvider;
use std::{
    ffi::{c_char, c_void},
    path::Path,
    ptr, slice, str,
};

pub const BPP_FSR_ERROR_BYTES: usize = 512;
pub const BPP_FSR_CREATE: usize = 0;
pub const BPP_FSR_DESTROY: usize = 1;
pub const BPP_FSR_QUERY: usize = 2;
pub const BPP_FSR_DISPATCH: usize = 3;

#[derive(Debug)]
pub struct BppFsrProvider(FsrProvider);

/// # Safety
/// `path` names an explicitly trusted local provider, with `len` readable UTF-8 bytes.
/// `error`, if non-null, is disjoint and writable for BPP_FSR_ERROR_BYTES.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_fsr_open(
    path: BppBytes,
    error: *mut c_char,
) -> *mut BppFsrProvider {
    let result = (|| {
        if path.data.is_null() || !(1..=16_384).contains(&path.len) {
            return Err("Invalid FSR Vulkan provider path".to_owned());
        }
        // SAFETY: Caller provides the checked number of readable bytes.
        let bytes = unsafe { slice::from_raw_parts(path.data, path.len) };
        let path = str::from_utf8(bytes).map_err(|_| "FSR Vulkan provider path is not UTF-8")?;
        // SAFETY: The caller vouches for the library chosen by the user.
        unsafe { FsrProvider::open(Path::new(path)) }.map_err(|error| error.to_string())
    })();
    match result {
        Ok(provider) => Box::into_raw(Box::new(BppFsrProvider(provider))),
        Err(message) => {
            if !error.is_null() {
                let len = message.floor_char_boundary(message.len().min(BPP_FSR_ERROR_BYTES - 1));
                // SAFETY: The caller supplied disjoint writable error storage.
                unsafe {
                    ptr::copy_nonoverlapping(message.as_ptr(), error.cast(), len);
                    *error.add(len) = 0;
                }
            }
            ptr::null_mut()
        }
    }
}

/// # Safety
/// `provider`, if non-null, is a live provider handle. Use the address only with the
/// corresponding FidelityFX signature and before closing the handle.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_fsr_entry(
    provider: *const BppFsrProvider,
    entry: usize,
) -> *const c_void {
    // SAFETY: The caller provides a live or null handle.
    unsafe { provider.as_ref() }
        .and_then(|provider| provider.0.entry(entry))
        .unwrap_or(ptr::null())
}

/// # Safety
/// `provider` must have been returned from `bpp_ffi_fsr_open`, or be null.
/// Release the provider's contexts before consuming the handle.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_fsr_close(provider: *mut BppFsrProvider) {
    if !provider.is_null() {
        // SAFETY: The caller transfers ownership of a live handle.
        drop(unsafe { Box::from_raw(provider) });
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::ffi::CStr;

    #[test]
    fn rejects_sdk_dll_through_native_boundary() {
        let path = b"amd_fidelityfx_upscaler_dx12.dll";
        let mut error = [0; BPP_FSR_ERROR_BYTES];
        // SAFETY: Both buffers are live and disjoint; the path is rejected before any load.
        let handle = unsafe {
            bpp_ffi_fsr_open(
                BppBytes {
                    data: path.as_ptr(),
                    len: path.len(),
                },
                error.as_mut_ptr(),
            )
        };
        assert!(handle.is_null());
        // SAFETY: The error buffer is initialized with zeros and the call NUL-terminates it.
        let message = unsafe { CStr::from_ptr(error.as_ptr()) }.to_str().unwrap();
        if let Some(name) = bpp_upscale::fsr_provider_filename() {
            assert!(message.contains(name), "{message}");
        } else {
            assert!(message.contains("x86-64"), "{message}");
        }
    }
}
