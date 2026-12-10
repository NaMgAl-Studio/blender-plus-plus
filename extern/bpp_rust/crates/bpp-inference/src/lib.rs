//! Reusable neural-net tensor-pack loader, SHA-256 verifier, preprocessor, and LRU frame cache.
//!
//! Adapted for Alloy from MIT-licensed Anime2Sketch (`Mukosame/Anime2Sketch`) architecture
//! conventions and `ashukae/ComfyUI-MangaScreen` line-extraction preprocessing.

use sha2::{Digest, Sha256};
use std::collections::VecDeque;
use std::fs;
use std::path::Path;

const MAGIC: &[u8; 8] = b"BPPNN01\0";
const HEADER_BYTES: usize = 64;
const LAYER_HEADER_BYTES: usize = 32;
const DEFAULT_CACHE_CAPACITY: usize = 16;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u32)]
pub enum LayerKind {
    Conv2d = 0,
    ConvTranspose2d = 1,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u32)]
pub enum Activation {
    None = 0,
    LeakyRelu02 = 1,
    Relu = 2,
    Tanh = 3,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u32)]
pub enum NormKind {
    None = 0,
    InstanceNorm2d = 1,
}

#[derive(Clone, Debug)]
pub struct LayerTensor {
    pub kind: LayerKind,
    pub in_c: u32,
    pub out_c: u32,
    pub k: u32,
    pub stride: u32,
    pub pad: u32,
    pub act: Activation,
    pub norm: NormKind,
    pub scales: Vec<f32>,
    pub biases: Vec<f32>,
    pub weights_i8: Vec<i8>,
}

impl LayerTensor {
    /// Dequantizes per-output-channel symmetric `i8` weights into `f32`.
    pub fn dequantize_f32(&self) -> Vec<f32> {
        let mut out = vec![0.0f32; self.weights_i8.len()];
        let k2 = (self.k * self.k) as usize;
        let in_c = self.in_c as usize;
        let out_c = self.out_c as usize;

        match self.kind {
            LayerKind::Conv2d => {
                let per_out = in_c * k2;
                for oc in 0..out_c {
                    let scale = self.scales[oc];
                    let base = oc * per_out;
                    for i in 0..per_out {
                        out[base + i] = self.weights_i8[base + i] as f32 * scale;
                    }
                }
            }
            LayerKind::ConvTranspose2d => {
                let per_in = out_c * k2;
                for ic in 0..in_c {
                    let in_base = ic * per_in;
                    for oc in 0..out_c {
                        let scale = self.scales[oc];
                        let base = in_base + oc * k2;
                        for i in 0..k2 {
                            out[base + i] = self.weights_i8[base + i] as f32 * scale;
                        }
                    }
                }
            }
        }
        out
    }
}

#[derive(Clone, Debug)]
pub struct ModelPack {
    pub version: u32,
    pub arch_id: u32,
    pub in_channels: u32,
    pub out_channels: u32,
    pub quant_mode: u32,
    pub sha256: [u8; 32],
    pub layers: Vec<LayerTensor>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum NnError {
    Io(String),
    InvalidHeader(String),
    ChecksumMismatch { expected: String, actual: String },
    TruncatedData,
}

impl std::fmt::Display for NnError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Io(msg) => write!(f, "I/O error: {msg}"),
            Self::InvalidHeader(msg) => write!(f, "Invalid BPPNN01 header: {msg}"),
            Self::ChecksumMismatch { expected, actual } => {
                write!(f, "SHA-256 mismatch: expected {expected}, got {actual}")
            }
            Self::TruncatedData => write!(f, "Truncated BPPNN01 payload"),
        }
    }
}

impl std::error::Error for NnError {}

fn read_u32_le(bytes: &[u8], offset: usize) -> Result<u32, NnError> {
    let slice = bytes
        .get(offset..offset + 4)
        .ok_or(NnError::TruncatedData)?;
    Ok(u32::from_le_bytes([slice[0], slice[1], slice[2], slice[3]]))
}

fn read_f32_le(bytes: &[u8], offset: usize) -> Result<f32, NnError> {
    let slice = bytes
        .get(offset..offset + 4)
        .ok_or(NnError::TruncatedData)?;
    Ok(f32::from_le_bytes([slice[0], slice[1], slice[2], slice[3]]))
}

pub fn sha256_bytes(data: &[u8]) -> [u8; 32] {
    let mut hasher = Sha256::new();
    hasher.update(data);
    hasher.finalize().into()
}

pub fn hex_encode(digest: &[u8; 32]) -> String {
    let mut out = String::with_capacity(64);
    for b in digest {
        use std::fmt::Write;
        let _ = write!(&mut out, "{b:02x}");
    }
    out
}

impl ModelPack {
    pub fn load_file(path: &Path, expected_sha256_hex: Option<&str>) -> Result<Self, NnError> {
        let bytes = fs::read(path).map_err(|e| NnError::Io(e.to_string()))?;
        Self::from_bytes(&bytes, expected_sha256_hex)
    }

    pub fn from_bytes(bytes: &[u8], expected_sha256_hex: Option<&str>) -> Result<Self, NnError> {
        let sha256 = sha256_bytes(bytes);
        if let Some(expected) = expected_sha256_hex {
            let trimmed = expected.trim().to_ascii_lowercase();
            if !trimmed.is_empty() {
                let actual = hex_encode(&sha256);
                if actual != trimmed {
                    return Err(NnError::ChecksumMismatch {
                        expected: trimmed,
                        actual,
                    });
                }
            }
        }

        if bytes.len() < HEADER_BYTES {
            return Err(NnError::TruncatedData);
        }
        if &bytes[0..8] != MAGIC {
            return Err(NnError::InvalidHeader("bad magic".to_string()));
        }

        let version = read_u32_le(bytes, 8)?;
        let arch_id = read_u32_le(bytes, 12)?;
        let layer_count = read_u32_le(bytes, 16)? as usize;
        let in_channels = read_u32_le(bytes, 20)?;
        let out_channels = read_u32_le(bytes, 24)?;
        let quant_mode = read_u32_le(bytes, 28)?;
        if version != 1 || quant_mode != 1 {
            return Err(NnError::InvalidHeader(format!(
                "unsupported version={version} quant_mode={quant_mode}"
            )));
        }

        let mut offset = HEADER_BYTES;
        let mut layers = Vec::with_capacity(layer_count);
        for _ in 0..layer_count {
            if offset + LAYER_HEADER_BYTES > bytes.len() {
                return Err(NnError::TruncatedData);
            }
            let kind = match read_u32_le(bytes, offset)? {
                0 => LayerKind::Conv2d,
                1 => LayerKind::ConvTranspose2d,
                other => {
                    return Err(NnError::InvalidHeader(format!(
                        "unknown layer kind {other}"
                    )));
                }
            };
            let in_c = read_u32_le(bytes, offset + 4)?;
            let out_c = read_u32_le(bytes, offset + 8)?;
            let k = read_u32_le(bytes, offset + 12)?;
            let stride = read_u32_le(bytes, offset + 16)?;
            let pad = read_u32_le(bytes, offset + 20)?;
            let act = match read_u32_le(bytes, offset + 24)? {
                0 => Activation::None,
                1 => Activation::LeakyRelu02,
                2 => Activation::Relu,
                3 => Activation::Tanh,
                other => {
                    return Err(NnError::InvalidHeader(format!(
                        "unknown activation {other}"
                    )));
                }
            };
            let norm = match read_u32_le(bytes, offset + 28)? {
                0 => NormKind::None,
                1 => NormKind::InstanceNorm2d,
                other => return Err(NnError::InvalidHeader(format!("unknown norm {other}"))),
            };
            offset += LAYER_HEADER_BYTES;

            let out_c_usize = out_c as usize;
            let weight_len = (in_c as usize) * out_c_usize * (k as usize) * (k as usize);
            let need = out_c_usize * 4 + out_c_usize * 4 + weight_len;
            if offset + need > bytes.len() {
                return Err(NnError::TruncatedData);
            }

            let mut scales = Vec::with_capacity(out_c_usize);
            for i in 0..out_c_usize {
                scales.push(read_f32_le(bytes, offset + i * 4)?);
            }
            offset += out_c_usize * 4;

            let mut biases = Vec::with_capacity(out_c_usize);
            for i in 0..out_c_usize {
                biases.push(read_f32_le(bytes, offset + i * 4)?);
            }
            offset += out_c_usize * 4;

            let weights_i8: Vec<i8> = bytes[offset..offset + weight_len]
                .iter()
                .map(|&b| b as i8)
                .collect();
            offset += weight_len;

            layers.push(LayerTensor {
                kind,
                in_c,
                out_c,
                k,
                stride,
                pad,
                act,
                norm,
                scales,
                biases,
                weights_i8,
            });
        }

        Ok(Self {
            version,
            arch_id,
            in_channels,
            out_channels,
            quant_mode,
            sha256,
            layers,
        })
    }
}

#[derive(Clone, Debug)]
pub struct PreprocessedImage {
    pub width: u32,
    pub height: u32,
    pub nchw: Vec<f32>,
}

/// Computes target dimensions clamped to `max_resolution` (default 1280 when `max_resolution > 0`),
/// aligned to `align` (e.g. 256 for 8-level U-Net downsampling).
pub fn clamped_dimensions(src_w: u32, src_h: u32, max_resolution: u32, align: u32) -> (u32, u32) {
    let max_dim = if max_resolution == 0 {
        src_w.max(src_h)
    } else {
        max_resolution
    };
    let longest = src_w.max(src_h).max(1);
    let scale = if longest > max_dim {
        max_dim as f32 / longest as f32
    } else {
        1.0
    };
    let mut w = ((src_w as f32 * scale).round() as u32).max(1);
    let mut h = ((src_h as f32 * scale).round() as u32).max(1);
    if align > 1 {
        w = w.div_ceil(align) * align;
        h = h.div_ceil(align) * align;
    }
    (w, h)
}

pub fn preprocess_rgb(
    rgba: &[f32],
    src_w: u32,
    src_h: u32,
    max_resolution: u32,
    align: u32,
) -> PreprocessedImage {
    let (dst_w, dst_h) = clamped_dimensions(src_w, src_h, max_resolution, align);
    let plane = (dst_w * dst_h) as usize;
    let mut nchw = vec![0.0f32; 3 * plane];

    for dy in 0..dst_h {
        let sy = ((dy as f32 + 0.5) * src_h as f32 / dst_h as f32 - 0.5)
            .clamp(0.0, (src_h.saturating_sub(1)) as f32);
        let y0 = sy.floor() as u32;
        let y1 = (y0 + 1).min(src_h.saturating_sub(1));
        let fy = sy - y0 as f32;

        for dx in 0..dst_w {
            let sx = ((dx as f32 + 0.5) * src_w as f32 / dst_w as f32 - 0.5)
                .clamp(0.0, (src_w.saturating_sub(1)) as f32);
            let x0 = sx.floor() as u32;
            let x1 = (x0 + 1).min(src_w.saturating_sub(1));
            let fx = sx - x0 as f32;

            let i00 = ((y0 * src_w + x0) * 4) as usize;
            let i10 = ((y0 * src_w + x1) * 4) as usize;
            let i01 = ((y1 * src_w + x0) * 4) as usize;
            let i11 = ((y1 * src_w + x1) * 4) as usize;

            let dst_idx = (dy * dst_w + dx) as usize;
            for c in 0..3 {
                let v00 = rgba.get(i00 + c).copied().unwrap_or(0.0);
                let v10 = rgba.get(i10 + c).copied().unwrap_or(0.0);
                let v01 = rgba.get(i01 + c).copied().unwrap_or(0.0);
                let v11 = rgba.get(i11 + c).copied().unwrap_or(0.0);
                let top = v00 + (v10 - v00) * fx;
                let bot = v01 + (v11 - v01) * fx;
                let val = (top + (bot - top) * fy).clamp(0.0, 1.0);
                nchw[c * plane + dst_idx] = val * 2.0 - 1.0;
            }
        }
    }

    PreprocessedImage {
        width: dst_w,
        height: dst_h,
        nchw,
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct CacheKey {
    pub image_hash: u64,
    pub target_resolution: u32,
    pub model_sha256: [u8; 32],
}

#[derive(Debug)]
pub struct FrameCache {
    capacity: usize,
    entries: VecDeque<(CacheKey, Vec<f32>)>,
}

impl FrameCache {
    pub fn new(capacity: usize) -> Self {
        Self {
            capacity: capacity.max(1),
            entries: VecDeque::with_capacity(capacity.max(1)),
        }
    }

    pub fn get(&mut self, key: &CacheKey) -> Option<&[f32]> {
        let pos = self.entries.iter().position(|(k, _)| k == key)?;
        if let Some(entry) = self.entries.remove(pos) {
            self.entries.push_back(entry);
        }
        self.entries.back().map(|(_, v)| v.as_slice())
    }

    pub fn insert(&mut self, key: CacheKey, frame: Vec<f32>) {
        if let Some(pos) = self.entries.iter().position(|(k, _)| *k == key) {
            self.entries.remove(pos);
        } else if self.entries.len() >= self.capacity {
            self.entries.pop_front();
        }
        self.entries.push_back((key, frame));
    }

    pub fn clear(&mut self) {
        self.entries.clear();
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }
}

impl Default for FrameCache {
    fn default() -> Self {
        Self::new(DEFAULT_CACHE_CAPACITY)
    }
}

pub fn hash_rgba(rgba: &[f32], width: u32, height: u32) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for b in width.to_le_bytes().into_iter().chain(height.to_le_bytes()) {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    let step = (rgba.len() / 4096).max(1);
    for &v in rgba.iter().step_by(step) {
        for b in v.to_bits().to_le_bytes() {
            h ^= b as u64;
            h = h.wrapping_mul(0x100000001b3);
        }
    }
    h
}

fn apply_activation(buf: &mut [f32], act: Activation) {
    match act {
        Activation::None => {}
        Activation::LeakyRelu02 => {
            for v in buf {
                if *v < 0.0 {
                    *v *= 0.2;
                }
            }
        }
        Activation::Relu => {
            for v in buf {
                if *v < 0.0 {
                    *v = 0.0;
                }
            }
        }
        Activation::Tanh => {
            for v in buf {
                *v = v.tanh();
            }
        }
    }
}

fn apply_instance_norm(buf: &mut [f32], c: usize, h: usize, w: usize) {
    let plane = h * w;
    if plane == 0 {
        return;
    }
    for ch in 0..c {
        let slice = &mut buf[ch * plane..(ch + 1) * plane];
        let mean = slice.iter().copied().sum::<f32>() / plane as f32;
        let var = slice
            .iter()
            .map(|&v| {
                let d = v - mean;
                d * d
            })
            .sum::<f32>()
            / plane as f32;
        let inv_std = 1.0 / (var + 1e-5).sqrt();
        for v in slice {
            *v = (*v - mean) * inv_std;
        }
    }
}

fn conv2d_cpu(
    layer: &LayerTensor,
    input: &[f32],
    in_h: usize,
    in_w: usize,
) -> (Vec<f32>, usize, usize) {
    let weights = layer.dequantize_f32();
    let k = layer.k as usize;
    let s = layer.stride as usize;
    let p = layer.pad as usize;
    let in_c = layer.in_c as usize;
    let out_c = layer.out_c as usize;
    let out_h = (in_h + 2 * p - k) / s + 1;
    let out_w = (in_w + 2 * p - k) / s + 1;
    let in_plane = in_h * in_w;
    let out_plane = out_h * out_w;
    let mut out = vec![0.0f32; out_c * out_plane];

    for oc in 0..out_c {
        let bias = layer.biases[oc];
        for oy in 0..out_h {
            for ox in 0..out_w {
                let mut acc = bias;
                for ic in 0..in_c {
                    let w_base = (oc * in_c + ic) * k * k;
                    let in_base = ic * in_plane;
                    for ky in 0..k {
                        let iy = oy * s + ky;
                        if iy < p || iy - p >= in_h {
                            continue;
                        }
                        let sy = iy - p;
                        for kx in 0..k {
                            let ix = ox * s + kx;
                            if ix < p || ix - p >= in_w {
                                continue;
                            }
                            let sx = ix - p;
                            acc += input[in_base + sy * in_w + sx] * weights[w_base + ky * k + kx];
                        }
                    }
                }
                out[oc * out_plane + oy * out_w + ox] = acc;
            }
        }
    }

    if layer.norm == NormKind::InstanceNorm2d {
        apply_instance_norm(&mut out, out_c, out_h, out_w);
    }
    (out, out_h, out_w)
}

fn conv_transpose2d_cpu(
    layer: &LayerTensor,
    input: &[f32],
    in_h: usize,
    in_w: usize,
) -> (Vec<f32>, usize, usize) {
    let weights = layer.dequantize_f32();
    let k = layer.k as usize;
    let s = layer.stride as usize;
    let p = layer.pad as usize;
    let in_c = layer.in_c as usize;
    let out_c = layer.out_c as usize;
    let out_h = (in_h - 1) * s - 2 * p + k;
    let out_w = (in_w - 1) * s - 2 * p + k;
    let in_plane = in_h * in_w;
    let out_plane = out_h * out_w;
    let mut out = vec![0.0f32; out_c * out_plane];

    for oc in 0..out_c {
        let bias = layer.biases[oc];
        out[oc * out_plane..(oc + 1) * out_plane].fill(bias);
    }

    for ic in 0..in_c {
        let in_base = ic * in_plane;
        for oc in 0..out_c {
            let w_base = (ic * out_c + oc) * k * k;
            let out_base = oc * out_plane;
            for iy in 0..in_h {
                for ix in 0..in_w {
                    let val = input[in_base + iy * in_w + ix];
                    for ky in 0..k {
                        let oy = iy * s + ky;
                        if oy < p || oy - p >= out_h {
                            continue;
                        }
                        let dy = oy - p;
                        for kx in 0..k {
                            let ox = ix * s + kx;
                            if ox < p || ox - p >= out_w {
                                continue;
                            }
                            let dx = ox - p;
                            out[out_base + dy * out_w + dx] += val * weights[w_base + ky * k + kx];
                        }
                    }
                }
            }
        }
    }

    if layer.norm == NormKind::InstanceNorm2d {
        apply_instance_norm(&mut out, out_c, out_h, out_w);
    }
    (out, out_h, out_w)
}

/// Runs the packed `ModelPack` U-Net on CPU, returning white-on-black line strength `[0, 1]`
/// at `(src_w, src_h)`.
pub fn infer_model_cpu(
    model: &ModelPack,
    rgba: &[f32],
    src_w: u32,
    src_h: u32,
    max_resolution: u32,
) -> Vec<f32> {
    let align = if model.layers.len() >= 16 { 256 } else { 1 };
    let prep = preprocess_rgb(rgba, src_w, src_h, max_resolution, align);
    let mut cur = prep.nchw;
    let mut cur_h = prep.height as usize;
    let mut cur_w = prep.width as usize;

    let half = model.layers.len() / 2;
    let mut skips: Vec<(Vec<f32>, usize, usize)> = Vec::with_capacity(half);

    for (idx, layer) in model.layers.iter().enumerate() {
        apply_activation(&mut cur, layer.act);
        let (next, nh, nw) = match layer.kind {
            LayerKind::Conv2d => conv2d_cpu(layer, &cur, cur_h, cur_w),
            LayerKind::ConvTranspose2d => conv_transpose2d_cpu(layer, &cur, cur_h, cur_w),
        };
        if idx < half {
            if idx + 1 < half {
                skips.push((next.clone(), nh, nw));
            }
            cur = next;
        } else if idx + 1 < model.layers.len() {
            if let Some((skip, sh, sw)) = skips.pop() {
                debug_assert_eq!((sh, sw), (nh, nw));
                let mut cat = Vec::with_capacity(skip.len() + next.len());
                cat.extend_from_slice(&skip);
                cat.extend_from_slice(&next);
                cur = cat;
            } else {
                cur = next;
            }
        } else {
            // Outermost layer finishes with Tanh -> [-1, 1]; invert so dark sketch lines become bright [0, 1].
            cur = next;
            apply_activation(&mut cur, Activation::Tanh);
        }
        cur_h = nh;
        cur_w = nw;
    }

    // Map [-1, 1] sketch (white paper = +1, black ink = -1) to white-on-black [0, 1] pen strength,
    // and resize back to (src_w, src_h).
    let dst_w = src_w as usize;
    let dst_h = src_h as usize;
    let mut out = vec![0.0f32; dst_w * dst_h];
    for dy in 0..dst_h {
        let sy = ((dy as f32 + 0.5) * cur_h as f32 / dst_h as f32 - 0.5)
            .clamp(0.0, (cur_h.saturating_sub(1)) as f32);
        let y0 = sy.floor() as usize;
        let y1 = (y0 + 1).min(cur_h.saturating_sub(1));
        let fy = sy - y0 as f32;
        for dx in 0..dst_w {
            let sx = ((dx as f32 + 0.5) * cur_w as f32 / dst_w as f32 - 0.5)
                .clamp(0.0, (cur_w.saturating_sub(1)) as f32);
            let x0 = sx.floor() as usize;
            let x1 = (x0 + 1).min(cur_w.saturating_sub(1));
            let fx = sx - x0 as f32;
            let v00 = cur[y0 * cur_w + x0];
            let v10 = cur[y0 * cur_w + x1];
            let v01 = cur[y1 * cur_w + x0];
            let v11 = cur[y1 * cur_w + x1];
            let top = v00 + (v10 - v00) * fx;
            let bot = v01 + (v11 - v01) * fx;
            let val = top + (bot - top) * fy;
            out[dy * dst_w + dx] = ((1.0 - val) * 0.5).clamp(0.0, 1.0);
        }
    }
    out
}

/// Deterministic multi-scale Difference-of-Gaussians fallback when no model file is loaded.
pub fn dog_lineart_fallback(rgba: &[f32], width: u32, height: u32) -> Vec<f32> {
    let w = width as usize;
    let h = height as usize;
    let n = w * h;
    let mut luma = vec![0.0f32; n];
    for (i, dst) in luma.iter_mut().enumerate() {
        let r = rgba.get(i * 4).copied().unwrap_or(0.0);
        let g = rgba.get(i * 4 + 1).copied().unwrap_or(0.0);
        let b = rgba.get(i * 4 + 2).copied().unwrap_or(0.0);
        *dst = (0.299 * r + 0.587 * g + 0.114 * b).clamp(0.0, 1.0);
    }

    let box_blur = |src: &[f32], radius: isize| -> Vec<f32> {
        let mut tmp = vec![0.0f32; n];
        let mut dst = vec![0.0f32; n];
        let count = (2 * radius + 1) as f32;
        for y in 0..h {
            for x in 0..w {
                let mut sum = 0.0f32;
                for dx in -radius..=radius {
                    let sx = (x as isize + dx).clamp(0, (w - 1) as isize) as usize;
                    sum += src[y * w + sx];
                }
                tmp[y * w + x] = sum / count;
            }
        }
        for y in 0..h {
            for x in 0..w {
                let mut sum = 0.0f32;
                for dy in -radius..=radius {
                    let sy = (y as isize + dy).clamp(0, (h - 1) as isize) as usize;
                    sum += tmp[sy * w + x];
                }
                dst[y * w + x] = sum / count;
            }
        }
        dst
    };

    let b1 = box_blur(&luma, 1);
    let b3 = box_blur(&luma, 3);
    let mut out = vec![0.0f32; n];
    for i in 0..n {
        let diff = (b3[i] - b1[i]) * 4.5;
        out[i] = diff.clamp(0.0, 1.0);
    }
    out
}

/// Runs cached line-art extraction using `model` if present, otherwise `dog_lineart_fallback`.
pub fn extract_lineart_cached(
    cache: &mut FrameCache,
    model: Option<&ModelPack>,
    rgba: &[f32],
    width: u32,
    height: u32,
    target_resolution: u32,
) -> Vec<f32> {
    let model_sha256 = model.map(|m| m.sha256).unwrap_or([0u8; 32]);
    let key = CacheKey {
        image_hash: hash_rgba(rgba, width, height),
        target_resolution,
        model_sha256,
    };
    if let Some(hit) = cache.get(&key)
        && hit.len() == (width * height) as usize
    {
        return hit.to_vec();
    }
    let result = match model {
        Some(m) => infer_model_cpu(m, rgba, width, height, target_resolution),
        None => dog_lineart_fallback(rgba, width, height),
    };
    cache.insert(key, result.clone());
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    fn synthetic_pack() -> Vec<u8> {
        let mut bytes = Vec::new();
        bytes.extend_from_slice(MAGIC);
        bytes.extend_from_slice(&1u32.to_le_bytes()); // version
        bytes.extend_from_slice(&1u32.to_le_bytes()); // arch_id
        bytes.extend_from_slice(&2u32.to_le_bytes()); // layer_count
        bytes.extend_from_slice(&3u32.to_le_bytes()); // in_c
        bytes.extend_from_slice(&1u32.to_le_bytes()); // out_c
        bytes.extend_from_slice(&1u32.to_le_bytes()); // quant_mode
        bytes.extend_from_slice(&[0u8; 32]);

        // Layer 0: Conv2d 3 -> 2, k=4, s=2, p=1, act=None, norm=None
        for v in [0u32, 3, 2, 4, 2, 1, 0, 0] {
            bytes.extend_from_slice(&v.to_le_bytes());
        }
        bytes.extend_from_slice(&0.01f32.to_le_bytes());
        bytes.extend_from_slice(&0.01f32.to_le_bytes());
        bytes.extend_from_slice(&0.0f32.to_le_bytes());
        bytes.extend_from_slice(&0.0f32.to_le_bytes());
        bytes.extend_from_slice(&vec![10u8; 3 * 2 * 4 * 4]);

        // Layer 1: ConvTranspose2d 2 -> 1, k=4, s=2, p=1, act=Relu, norm=None
        for v in [1u32, 2, 1, 4, 2, 1, 2, 0] {
            bytes.extend_from_slice(&v.to_le_bytes());
        }
        bytes.extend_from_slice(&0.01f32.to_le_bytes());
        bytes.extend_from_slice(&0.0f32.to_le_bytes());
        bytes.extend_from_slice(&vec![5u8; 2 * 1 * 4 * 4]);
        bytes
    }

    #[test]
    fn sha256_verification_accepts_valid_and_rejects_tampered() {
        let mut data = synthetic_pack();
        let digest = hex_encode(&sha256_bytes(&data));
        let pack = ModelPack::from_bytes(&data, Some(&digest)).expect("valid pack");
        assert_eq!(pack.layers.len(), 2);

        data[70] ^= 0xFF;
        let err = ModelPack::from_bytes(&data, Some(&digest)).unwrap_err();
        assert!(matches!(err, NnError::ChecksumMismatch { .. }));
    }

    #[test]
    fn cache_hits_and_invalidates_on_resolution_or_model_change() {
        let data = synthetic_pack();
        let pack = ModelPack::from_bytes(&data, None).unwrap();
        let mut cache = FrameCache::new(2);
        let rgba = vec![0.5f32; 8 * 8 * 4];

        let a = extract_lineart_cached(&mut cache, Some(&pack), &rgba, 8, 8, 1280);
        assert_eq!(cache.len(), 1);
        let b = extract_lineart_cached(&mut cache, Some(&pack), &rgba, 8, 8, 1280);
        assert_eq!(a, b);
        assert_eq!(cache.len(), 1);

        let _c = extract_lineart_cached(&mut cache, Some(&pack), &rgba, 8, 8, 640);
        assert_eq!(cache.len(), 2);

        let _d = extract_lineart_cached(&mut cache, None, &rgba, 8, 8, 640);
        assert_eq!(cache.len(), 2);
    }

    #[test]
    fn dog_fallback_produces_edges_on_step_image() {
        let mut rgba = vec![0.0f32; 16 * 16 * 4];
        for y in 0..16 {
            for x in 8..16 {
                let idx = (y * 16 + x) * 4;
                rgba[idx] = 1.0;
                rgba[idx + 1] = 1.0;
                rgba[idx + 2] = 1.0;
                rgba[idx + 3] = 1.0;
            }
        }
        let lines = dog_lineart_fallback(&rgba, 16, 16);
        assert!(lines.iter().any(|&v| v > 0.1));
    }
}
