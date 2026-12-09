use crate::sync::BppBytes;
use bpp_fonts::{FontCatalog, MAX_MANIFEST_BYTES, MAX_TEXT_BYTES};
use std::{path::Path, ptr, slice};

pub const BPP_FONT_ERROR_BYTES: usize = 512;

#[repr(C)]
#[derive(Debug, Clone, Copy)]
pub struct BppFontRequest {
    pub manifest: BppBytes,
    pub root: BppBytes,
    pub family: BppBytes,
    pub style: BppBytes,
    pub text: BppBytes,
}

#[derive(Debug)]
pub struct BppVerifiedFont {
    bytes: Vec<u8>,
    path: String,
    info: Vec<u8>,
}

#[repr(C)]
#[derive(Debug)]
pub struct BppFontView {
    pub bytes: BppBytes,
    pub path: BppBytes,
    pub info: BppBytes,
}

unsafe fn utf8<'a>(bytes: BppBytes, cap: usize) -> Result<&'a str, String> {
    if bytes.len == 0 {
        return Ok("");
    }
    if bytes.data.is_null() || bytes.len > cap {
        return Err("Invalid or oversized Alloy font input".into());
    }
    // SAFETY: The caller supplies stable, readable bytes for this call.
    let input = unsafe { slice::from_raw_parts(bytes.data, bytes.len) };
    str::from_utf8(input).map_err(|error| error.to_string())
}

fn view(bytes: &[u8]) -> BppBytes {
    BppBytes {
        data: bytes.as_ptr(),
        len: bytes.len(),
    }
}

/// Resolve a local, single-face font. The caller owns the result until close.
///
/// # Safety
/// All byte views remain readable for the call. If non-null, `error` is a distinct
/// writable BPP_FONT_ERROR_BYTES-byte array.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_font_resolve(
    request: BppFontRequest,
    error: *mut u8,
) -> *mut BppVerifiedFont {
    let result: Result<_, String> = (|| {
        // SAFETY: Input strings are borrowed for this call only.
        let (manifest, root, family, style, text) = unsafe {
            (
                utf8(request.manifest, MAX_MANIFEST_BYTES)?,
                utf8(request.root, 4096)?,
                utf8(request.family, 128)?,
                utf8(request.style, 128)?,
                utf8(request.text, MAX_TEXT_BYTES)?,
            )
        };
        if !Path::new(root).is_absolute() {
            return Err("Alloy font resolution requires an absolute catalog root".into());
        }
        let catalog = FontCatalog::parse(manifest).map_err(|e| e.to_string())?;
        let font = catalog
            .resolve(Path::new(root), family, style, text)
            .map_err(|e| e.to_string())?;
        let info = serde_json::to_vec(font.face).map_err(|e| e.to_string())?;
        let path = font
            .source_path
            .into_os_string()
            .into_string()
            .map_err(|_| "Font path is not UTF-8".to_owned())?;
        Ok(BppVerifiedFont {
            bytes: font.bytes,
            path,
            info,
        })
    })();
    match result {
        Ok(font) => Box::into_raw(Box::new(font)),
        Err(detail) => {
            if !error.is_null() {
                let length = detail.floor_char_boundary(detail.len().min(BPP_FONT_ERROR_BYTES - 1));
                // SAFETY: Caller supplies distinct writable storage of the declared capacity.
                unsafe {
                    ptr::copy_nonoverlapping(detail.as_ptr(), error, length);
                    *error.add(length) = 0;
                }
            }
            ptr::null_mut()
        }
    }
}

/// # Safety
/// If non-null, `font` is a live font returned by resolve. Borrowed views expire on close.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_font_view(font: *const BppVerifiedFont) -> BppFontView {
    // SAFETY: The caller keeps the resolved value live while borrowing its fields.
    let Some(font) = (unsafe { font.as_ref() }) else {
        let empty = BppBytes {
            data: ptr::null(),
            len: 0,
        };
        return BppFontView {
            bytes: empty,
            path: empty,
            info: empty,
        };
    };
    BppFontView {
        bytes: view(&font.bytes),
        path: view(font.path.as_bytes()),
        info: view(&font.info),
    }
}

/// # Safety
/// The caller consumes a live, non-null resolve result exactly once after use.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_font_close(font: *mut BppVerifiedFont) {
    if !font.is_null() {
        // SAFETY: This is the unique allocation transferred to the caller by resolve.
        drop(unsafe { Box::from_raw(font) });
    }
}
