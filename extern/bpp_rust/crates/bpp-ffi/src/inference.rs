//! C ABI bindings for `bpp-inference` tensor-pack loading, weight export, and cached line-art inference.

use crate::sync::BppBytes;
use bpp_inference::{FrameCache, ModelPack, extract_lineart_cached};
use std::ffi::c_char;
use std::path::Path;
use std::slice;
use std::sync::{Mutex, OnceLock};

#[derive(Debug)]
pub struct BppInferenceModel {
    pack: ModelPack,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppInferenceLayerInfo {
    pub kind: u32,
    pub in_c: u32,
    pub out_c: u32,
    pub k: u32,
    pub stride: u32,
    pub pad: u32,
    pub act: u32,
    pub norm: u32,
    pub weight_count: usize,
}

fn frame_cache() -> &'static Mutex<FrameCache> {
    static CACHE: OnceLock<Mutex<FrameCache>> = OnceLock::new();
    CACHE.get_or_init(|| Mutex::new(FrameCache::default()))
}

unsafe fn write_error(error: *mut c_char, msg: &str) {
    if error.is_null() {
        return;
    }
    let bytes = msg.as_bytes();
    let len = bytes.len().min(255);
    // SAFETY: Caller provides a 256-byte error buffer when non-null.
    unsafe {
        let dst = slice::from_raw_parts_mut(error.cast::<u8>(), 256);
        dst[..len].copy_from_slice(&bytes[..len]);
        dst[len] = 0;
    }
}

/// Loads a `BPPNN01` tensor pack from disk and verifies its optional SHA-256 hex digest.
///
/// # Safety
/// - `path` and `expected_sha256_hex` must be valid byte slices when non-null.
/// - `error`, if non-null, must point to at least 256 writable bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_inference_open_model(
    path: BppBytes,
    expected_sha256_hex: BppBytes,
    error: *mut c_char,
) -> *mut BppInferenceModel {
    if path.data.is_null() || path.len == 0 {
        // SAFETY: Caller guarantees `error` points to 256 writable bytes when non-null.
        unsafe { write_error(error, "empty model path") };
        return std::ptr::null_mut();
    }
    // SAFETY: Caller guarantees `path` and `expected_sha256_hex` point to valid byte slices.
    let path_str = unsafe {
        let slice = slice::from_raw_parts(path.data, path.len);
        match std::str::from_utf8(slice) {
            Ok(s) => s,
            Err(e) => {
                write_error(error, &e.to_string());
                return std::ptr::null_mut();
            }
        }
    };
    let expected = if !expected_sha256_hex.data.is_null() && expected_sha256_hex.len > 0 {
        // SAFETY: Valid UTF-8 hex slice when non-null.
        let s = unsafe { slice::from_raw_parts(expected_sha256_hex.data, expected_sha256_hex.len) };
        std::str::from_utf8(s).ok()
    } else {
        None
    };

    match ModelPack::load_file(Path::new(path_str), expected) {
        Ok(pack) => Box::into_raw(Box::new(BppInferenceModel { pack })),
        Err(e) => {
            // SAFETY: Caller guarantees `error` points to 256 writable bytes when non-null.
            unsafe { write_error(error, &e.to_string()) };
            std::ptr::null_mut()
        }
    }
}

/// Closes a model handle previously returned by `bpp_inference_open_model`.
///
/// # Safety
/// - `model` must be null or a pointer returned by `bpp_inference_open_model` that has not been closed.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_inference_close_model(model: *mut BppInferenceModel) {
    if !model.is_null() {
        // SAFETY: `model` was allocated via `Box::into_raw` in `bpp_inference_open_model`.
        unsafe { drop(Box::from_raw(model)) };
    }
}

/// Returns the number of layers in `model`, or `0` if `model` is null.
///
/// # Safety
/// - `model` must be null or a valid pointer returned by `bpp_inference_open_model`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_inference_layer_count(model: *const BppInferenceModel) -> u32 {
    if model.is_null() {
        return 0;
    }
    // SAFETY: Non-null `BppInferenceModel` pointer.
    let m = unsafe { &*model };
    m.pack.layers.len() as u32
}

/// Writes layer metadata for layer `index` into `out_info`.
///
/// # Safety
/// - `model` must be null or a valid pointer returned by `bpp_inference_open_model`.
/// - `out_info` must be valid for writes when non-null.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_inference_layer_info(
    model: *const BppInferenceModel,
    index: u32,
    out_info: *mut BppInferenceLayerInfo,
) -> bool {
    if model.is_null() || out_info.is_null() {
        return false;
    }
    // SAFETY: Non-null `model` and `out_info`.
    let m = unsafe { &*model };
    let Some(layer) = m.pack.layers.get(index as usize) else {
        return false;
    };
    // SAFETY: `out_info` is valid for writes.
    unsafe {
        *out_info = BppInferenceLayerInfo {
            kind: layer.kind as u32,
            in_c: layer.in_c,
            out_c: layer.out_c,
            k: layer.k,
            stride: layer.stride,
            pad: layer.pad,
            act: layer.act as u32,
            norm: layer.norm as u32,
            weight_count: layer.weights_i8.len(),
        };
    }
    true
}

/// Dequantizes and copies layer `index` weights and biases into caller-provided buffers.
///
/// # Safety
/// - `model` must be null or a valid pointer returned by `bpp_inference_open_model`.
/// - `out_weights` and `out_biases`, when non-null, must have capacity for `max_weights` and `max_biases` floats.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_inference_layer_weights_f32(
    model: *const BppInferenceModel,
    index: u32,
    out_weights: *mut f32,
    max_weights: usize,
    out_biases: *mut f32,
    max_biases: usize,
) -> usize {
    if model.is_null() {
        return 0;
    }
    // SAFETY: Non-null `model`.
    let m = unsafe { &*model };
    let Some(layer) = m.pack.layers.get(index as usize) else {
        return 0;
    };
    let weights = layer.dequantize_f32();
    if !out_weights.is_null() && max_weights >= weights.len() {
        // SAFETY: Caller guarantees `out_weights` has at least `max_weights` elements.
        unsafe {
            slice::from_raw_parts_mut(out_weights, weights.len()).copy_from_slice(&weights);
        }
    }
    if !out_biases.is_null() && max_biases >= layer.biases.len() {
        // SAFETY: Caller guarantees `out_biases` has at least `max_biases` elements.
        unsafe {
            slice::from_raw_parts_mut(out_biases, layer.biases.len())
                .copy_from_slice(&layer.biases);
        }
    }
    weights.len()
}

/// Runs cached line-art extraction (or deterministic DoG fallback when `model` is null).
///
/// # Safety
/// - `model` must be null or a valid pointer returned by `bpp_inference_open_model`.
/// - `rgba` must point to `width * height * 4` floats and `out_lines` to `width * height` floats.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_inference_extract_lineart(
    model: *const BppInferenceModel,
    rgba: *const f32,
    width: u32,
    height: u32,
    target_resolution: u32,
    out_lines: *mut f32,
) -> bool {
    if rgba.is_null() || out_lines.is_null() || width == 0 || height == 0 {
        return false;
    }
    let pixel_count = (width as usize).saturating_mul(height as usize);
    // SAFETY: Caller guarantees `rgba` has `4 * pixel_count` floats and `out_lines` has `pixel_count`.
    let rgba_slice = unsafe { slice::from_raw_parts(rgba, pixel_count * 4) };
    let model_ref = if model.is_null() {
        None
    } else {
        // SAFETY: Non-null `BppInferenceModel`.
        Some(unsafe { &(*model).pack })
    };

    let Ok(mut cache) = frame_cache().lock() else {
        return false;
    };
    let result = extract_lineart_cached(
        &mut cache,
        model_ref,
        rgba_slice,
        width,
        height,
        target_resolution,
    );
    // SAFETY: `out_lines` has `pixel_count` floats.
    unsafe {
        slice::from_raw_parts_mut(out_lines, pixel_count).copy_from_slice(&result);
    }
    true
}

/// Returns a null-terminated ASCII identifier for the active line-art inference backend.
#[unsafe(no_mangle)]
pub extern "C" fn bpp_inference_active_backend(model: *const BppInferenceModel) -> *const c_char {
    if model.is_null() {
        c"cpu-dog-fallback".as_ptr()
    } else {
        c"cpu-unet".as_ptr()
    }
}

/// Clears the bounded LRU inference frame cache.
#[unsafe(no_mangle)]
pub extern "C" fn bpp_inference_clear_cache() {
    if let Ok(mut cache) = frame_cache().lock() {
        cache.clear();
    }
}
