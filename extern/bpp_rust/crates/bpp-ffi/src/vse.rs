use crate::sync::BppBytes;
use bpp_vse::{
    Caption, CaptionFormat, Exposure, MAX_CAPTION_BYTES, MAX_XML_BYTES, Meter, read_fcpxml,
    write_captions, write_fcpxml,
};
use std::{ptr, slice};

pub const BPP_VSE_ERROR_BYTES: usize = 512;

#[derive(Debug)]
pub struct BppVseBlob {
    bytes: Vec<u8>,
}

#[repr(C)]
#[derive(Debug)]
pub struct BppVsePayload {
    pub value: *mut BppVseBlob,
    pub bytes: BppBytes,
}

/// Translate XML to a bounded native edit plan (mode 0) or turn an edit plan into XML (mode 1).
///
/// # Safety
/// `input` is a readable buffer for this call; `error`, if present, is a disjoint
/// BPP_VSE_ERROR_BYTES-byte writable array. The byte view lives until value is freed.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_vse_fcpxml(
    mode: u32,
    input: BppBytes,
    error: *mut u8,
) -> BppVsePayload {
    let result: Result<Vec<u8>, String> = (|| {
        if input.data.is_null() || input.len == 0 || input.len > MAX_XML_BYTES {
            return Err("Invalid or oversized FCPXML payload".into());
        }
        // SAFETY: The caller guarantees readability and the length is bounded above.
        let bytes = unsafe { slice::from_raw_parts(input.data, input.len) };
        match mode {
            0 => {
                let xml = str::from_utf8(bytes).map_err(|e| e.to_string())?;
                let plan = read_fcpxml(xml).map_err(|e| e.to_string())?;
                serde_json::to_vec(&plan).map_err(|e| e.to_string())
            }
            1 => {
                let plan = serde_json::from_slice(bytes).map_err(|e| e.to_string())?;
                write_fcpxml(&plan)
                    .map(String::into_bytes)
                    .map_err(|e| e.to_string())
            }
            _ => Err("Unknown FCPXML conversion mode".into()),
        }
    })();
    payload(result, error)
}

fn payload(result: Result<Vec<u8>, String>, error: *mut u8) -> BppVsePayload {
    match result {
        Ok(bytes) => {
            let value = Box::new(BppVseBlob { bytes });
            let bytes = BppBytes {
                data: value.bytes.as_ptr(),
                len: value.bytes.len(),
            };
            BppVsePayload {
                value: Box::into_raw(value),
                bytes,
            }
        }
        Err(detail) => {
            if !error.is_null() {
                let len = detail.floor_char_boundary(detail.len().min(BPP_VSE_ERROR_BYTES - 1));
                // SAFETY: The caller supplies writable storage of the declared capacity.
                unsafe {
                    ptr::copy_nonoverlapping(detail.as_ptr(), error, len);
                    *error.add(len) = 0;
                }
            }
            BppVsePayload {
                value: ptr::null_mut(),
                bytes: BppBytes {
                    data: ptr::null(),
                    len: 0,
                },
            }
        }
    }
}

/// # Safety
/// `input` and `error` follow the same borrowing contract as `bpp_ffi_vse_fcpxml`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_vse_captions(
    format: u32,
    input: BppBytes,
    error: *mut u8,
) -> BppVsePayload {
    let result = (|| {
        if input.data.is_null() || input.len == 0 || input.len > MAX_CAPTION_BYTES {
            return Err("Invalid or oversized subtitle cue plan".into());
        }
        let format = match format {
            0 => CaptionFormat::SubRip,
            1 => CaptionFormat::WebVtt,
            _ => return Err("Unknown subtitle format".into()),
        };
        // SAFETY: The caller supplies a readable byte view, bounded above.
        let data = unsafe { slice::from_raw_parts(input.data, input.len) };
        let cues: Vec<Caption> = serde_json::from_slice(data).map_err(|e| e.to_string())?;
        write_captions(cues, format)
            .map(String::into_bytes)
            .map_err(|e| e.to_string())
    })();
    payload(result, error)
}

/// # Safety
/// Free the unique value from `bpp_ffi_vse_fcpxml` after reading the byte view.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_vse_free(value: *mut BppVseBlob) {
    if !value.is_null() {
        // SAFETY: Caller consumes the unique allocation from bpp_ffi_vse_fcpxml.
        drop(unsafe { Box::from_raw(value) });
    }
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppVseExposure {
    pub valid: bool,
    pub effective_stops: f32,
}

#[unsafe(no_mangle)]
pub extern "C" fn bpp_ffi_vse_exposure(stops: f32, blend: f32) -> BppVseExposure {
    match Exposure::new(stops, blend) {
        Ok(exposure) => BppVseExposure {
            valid: true,
            effective_stops: exposure.gain().log2(),
        },
        Err(_) => BppVseExposure {
            valid: false,
            effective_stops: 0.0,
        },
    }
}

#[derive(Debug)]
pub struct BppVseMeter(Meter);

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppVseLoudness {
    pub has_lufs: bool,
    pub has_dbtp: bool,
    pub lufs: f64,
    pub dbtp: f64,
}

#[unsafe(no_mangle)]
pub extern "C" fn bpp_ffi_vse_meter_open(channels: u32) -> *mut BppVseMeter {
    Meter::new(channels as usize).map_or(ptr::null_mut(), |meter| {
        Box::into_raw(Box::new(BppVseMeter(meter)))
    })
}

/// # Safety
/// `meter` is live and exclusive. `pcm` points to `samples` interleaved 48 kHz floats.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_vse_meter_push(
    meter: *mut BppVseMeter,
    pcm: *const f32,
    samples: usize,
) -> bool {
    if pcm.is_null() || samples > 131_072 {
        return false;
    }
    // SAFETY: The caller owns the meter and guarantees the sample view is readable.
    let (Some(meter), data) = (unsafe { meter.as_mut() }, unsafe {
        slice::from_raw_parts(pcm, samples)
    }) else {
        return false;
    };
    meter.0.push(data).is_ok()
}

/// # Safety
/// `meter` is a unique, non-null value returned from open. This consumes it.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_vse_meter_finish(meter: *mut BppVseMeter) -> BppVseLoudness {
    // SAFETY: The caller transfers ownership of the non-null allocation.
    let meter = unsafe { Box::from_raw(meter) };
    let result = meter.0.finish();
    BppVseLoudness {
        has_lufs: result.integrated_lufs.is_some(),
        has_dbtp: result.true_peak_dbtp.is_some(),
        lufs: result.integrated_lufs.unwrap_or(0.0),
        dbtp: result.true_peak_dbtp.unwrap_or(0.0),
    }
}

/// # Safety
/// If non-null, `meter` is a unique, unfinished value returned from open.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_vse_meter_close(meter: *mut BppVseMeter) {
    if !meter.is_null() {
        // SAFETY: The caller consumes the unique allocation.
        drop(unsafe { Box::from_raw(meter) });
    }
}
