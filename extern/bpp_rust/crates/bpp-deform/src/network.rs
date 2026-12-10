// SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
// SPDX-License-Identifier: GPL-3.0-or-later

use crate::{Error, Result, check_cancel};
use glam::Vec3;
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    io::{Cursor, Read},
    sync::atomic::AtomicBool,
};
use zip::{CompressionMethod, ZipArchive};

pub const MAX_CHECKPOINT_BYTES: usize = 16 << 20;
const BUNDLED_CHECKPOINT_SHA256: &str =
    "6665e3b9d8669491e8de8759cb71a579cd96b47b0b83cbb63806e889453727c1";
const MAX_EXPANDED_BYTES: usize = 64 << 20;
const MAX_ENTRY_BYTES: usize = 4_000_000 * 4 + 4096;
const MAX_WIDTH: usize = 512;
const MAX_DEPTH: usize = 8;
const MAX_FEATURES: usize = 8_000_000;

fn invalid(reason: impl Into<String>) -> Error {
    Error::Checkpoint(reason.into())
}

struct Npy<'a> {
    dtype: &'a str,
    shape: Vec<usize>,
    data: &'a [u8],
}

fn npy(bytes: &[u8]) -> Option<Npy<'_>> {
    let version = bytes.strip_prefix(b"\x93NUMPY")?;
    let (length, rest) = match version.get(..2)? {
        [1, 0] => (
            usize::from(u16::from_le_bytes(version.get(2..4)?.try_into().ok()?)),
            &version[4..],
        ),
        [2 | 3, 0] => (
            u32::from_le_bytes(version.get(2..6)?.try_into().ok()?) as usize,
            &version[6..],
        ),
        _ => return None,
    };
    if length > 4096 {
        return None;
    }
    let mut header = str::from_utf8(rest.get(..length)?)
        .ok()?
        .strip_suffix('\n')?
        .trim()
        .strip_prefix('{')?
        .strip_suffix('}')?
        .trim();
    let mut dtype = None;
    let mut shape = None;
    let mut order = false;
    while !header.is_empty() {
        let (key, value) = header.split_once(':')?;
        header = value.trim_start();
        match key.trim() {
            "'descr'" if dtype.is_none() => {
                let (text, after) = header.strip_prefix('\'')?.split_once('\'')?;
                dtype = Some(text);
                header = after;
            }
            "'shape'" if shape.is_none() => {
                let (text, after) = header.strip_prefix('(')?.split_once(')')?;
                let mut dims = Vec::new();
                for axis in text
                    .trim()
                    .trim_end_matches(',')
                    .split(',')
                    .filter(|s| !s.is_empty())
                {
                    let size: usize = axis.trim().parse().ok()?;
                    if size == 0 || size > 4 * MAX_WIDTH || dims.len() == 2 {
                        return None;
                    }
                    dims.push(size);
                }
                shape = Some(dims);
                header = after;
            }
            "'fortran_order'" if !order => {
                header = header.strip_prefix("False")?;
                order = true;
            }
            _ => return None,
        }
        header = header.trim_start();
        if !header.is_empty() {
            header = header.strip_prefix(',')?.trim_start();
        }
    }
    order.then_some(Npy {
        dtype: dtype?,
        shape: shape?,
        data: &rest[length..],
    })
}

#[derive(Deserialize, Default)]
#[serde(default, deny_unknown_fields)]
struct Config {
    width: Option<usize>,
    depth: Option<usize>,
    initial_scale: Option<f32>,
}

fn config(array: Npy<'_>) -> Result<Config> {
    let bad = || invalid("expected scalar ASCII or UTF-32 checkpoint metadata");
    if !array.shape.is_empty() {
        return Err(bad());
    }
    let text = if let Some(digits) = array.dtype.strip_prefix("<U") {
        let size: usize = digits
            .parse()
            .ok()
            .filter(|s| (1..=4096).contains(s))
            .ok_or_else(bad)?;
        if array.data.len() != size * 4 {
            return Err(bad());
        }
        let chars: Option<String> = array
            .data
            .as_chunks::<4>()
            .0
            .iter()
            .map(|&w| char::from_u32(u32::from_le_bytes(w)))
            .collect();
        chars.ok_or_else(bad)?
    } else if let Some(digits) = array.dtype.strip_prefix("|S") {
        let size: usize = digits
            .parse()
            .ok()
            .filter(|s| (1..=4096).contains(s))
            .ok_or_else(bad)?;
        if array.data.len() != size {
            return Err(bad());
        }
        str::from_utf8(array.data).map_err(|_| bad())?.to_string()
    } else {
        return Err(bad());
    };
    serde_json::from_str(text.trim_end_matches('\0')).map_err(|e| invalid(e.to_string()))
}

struct Tensor {
    shape: Vec<usize>,
    values: Vec<f32>,
}

impl Tensor {
    fn read(array: Npy<'_>) -> Option<Self> {
        if array.dtype != "<f4"
            || array.shape.is_empty()
            || array.shape.iter().product::<usize>() * 4 != array.data.len()
        {
            return None;
        }
        let values = array
            .data
            .as_chunks::<4>()
            .0
            .iter()
            .map(|&bytes| {
                let v = f32::from_le_bytes(bytes);
                v.is_finite().then_some(v)
            })
            .collect::<Option<Vec<_>>>()?;
        Some(Self {
            shape: array.shape,
            values,
        })
    }
}

#[derive(Debug)]
struct Dense {
    input: usize,
    weights: Vec<f32>,
    bias: Vec<f32>,
}

impl Dense {
    fn run(&self, values: &[f32], cancel: &AtomicBool) -> Result<Vec<f32>> {
        let width = self.bias.len();
        let mut out = vec![0.0; values.len() / self.input * width];
        for (src, dst) in values
            .chunks(256 * self.input)
            .zip(out.chunks_mut(256 * width))
        {
            check_cancel(cancel)?;
            let m = src.len() / self.input;
            // SAFETY: This is a product of contiguous (m, input) rows with the
            // transposed (width, input) weights. Output is a disjoint (m, width) matrix.
            unsafe {
                matrixmultiply::sgemm(
                    m,
                    self.input,
                    width,
                    1.0,
                    src.as_ptr(),
                    self.input as isize,
                    1,
                    self.weights.as_ptr(),
                    1,
                    self.input as isize,
                    0.0,
                    dst.as_mut_ptr(),
                    width as isize,
                    1,
                );
            }
            for row in dst.chunks_exact_mut(width) {
                row.iter_mut().zip(&self.bias).for_each(|(v, b)| *v += b);
            }
        }
        Ok(out)
    }
}

#[derive(Debug)]
struct Norm {
    scale: Vec<f32>,
    bias: Vec<f32>,
}

impl Norm {
    fn run(&self, mut values: Vec<f32>) -> Vec<f32> {
        let width = self.scale.len();
        for row in values.chunks_exact_mut(width) {
            let mean = row.iter().sum::<f32>() / width as f32;
            let var = row.iter().map(|x| (x - mean) * (x - mean)).sum::<f32>() / width as f32;
            let inv = (var + 1e-5).sqrt().recip();
            for ((x, scale), bias) in row.iter_mut().zip(&self.scale).zip(&self.bias) {
                *x = (*x - mean) * inv * scale + bias;
            }
        }
        values
    }
}

#[derive(Debug)]
struct Layers(Dense, Dense);

impl Layers {
    fn run(
        &self,
        values: &[f32],
        activation: fn(f32) -> f32,
        cancel: &AtomicBool,
    ) -> Result<Vec<f32>> {
        let mut activation_input = self.0.run(values, cancel)?;
        activation_input
            .iter_mut()
            .for_each(|x| *x = activation(*x));
        self.1.run(&activation_input, cancel)
    }
}

#[derive(Debug)]
struct Block {
    before_graph: Norm,
    graph: Dense,
    before_mlp: Norm,
    mlp: Layers,
}

struct Parameters(BTreeMap<String, Tensor>);

impl Parameters {
    fn take(&mut self, key: &str, shape: &[usize]) -> Result<Vec<f32>> {
        let param = self
            .0
            .remove(key)
            .ok_or_else(|| invalid(format!("missing {key}")))?;
        if param.shape != shape {
            return Err(invalid(format!(
                "wrong shape for {key}; expected {shape:?}"
            )));
        }
        Ok(param.values)
    }

    fn dense(&mut self, name: &str, input: usize, width: usize) -> Result<Dense> {
        Ok(Dense {
            input,
            weights: self.take(&format!("{name}.weight"), &[width, input])?,
            bias: self.take(&format!("{name}.bias"), &[width])?,
        })
    }

    fn norm(&mut self, name: &str, width: usize) -> Result<Norm> {
        Ok(Norm {
            scale: self.take(&format!("{name}.weight"), &[width])?,
            bias: self.take(&format!("{name}.bias"), &[width])?,
        })
    }

    fn layers(&mut self, name: &str, input: usize, hidden: usize, output: usize) -> Result<Layers> {
        Ok(Layers(
            self.dense(&format!("{name}.0"), input, hidden)?,
            self.dense(&format!("{name}.2"), hidden, output)?,
        ))
    }
}

#[derive(Debug)]
pub struct Network {
    width: usize,
    initial_scale: f32,
    encoder: Layers,
    blocks: Vec<Block>,
    norm: Norm,
    direction: Layers,
    scale: Layers,
}

#[derive(Clone)]
pub(crate) struct History {
    gradient: Vec<Vec3>,
    pub update: Vec<Vec3>,
    log_scale: Vec3,
}

pub(crate) struct Graph {
    offset: Vec<usize>,
    neighbors: Vec<usize>,
}

impl Graph {
    pub fn new(adjacency: &[Vec<usize>]) -> Self {
        let mut offset = Vec::with_capacity(adjacency.len() + 1);
        let mut neighbors = Vec::new();
        for (i, row) in adjacency.iter().enumerate() {
            offset.push(neighbors.len());
            neighbors.extend(row);
            neighbors.push(i);
        }
        offset.push(neighbors.len());
        Self { offset, neighbors }
    }

    fn mean(&self, data: &[f32], width: usize, cancel: &AtomicBool) -> Result<Vec<f32>> {
        let mut means = vec![0.0; data.len()];
        for (i, range) in self.offset.windows(2).enumerate() {
            if i % 256 == 0 {
                check_cancel(cancel)?;
            }
            let mean = &mut means[i * width..][..width];
            let neighbors = &self.neighbors[range[0]..range[1]];
            for &j in neighbors {
                mean.iter_mut()
                    .zip(&data[j * width..][..width])
                    .for_each(|(a, b)| *a += b);
            }
            let scale = (neighbors.len() as f32).recip();
            mean.iter_mut().for_each(|x| *x *= scale);
        }
        Ok(means)
    }
}

fn silu(x: f32) -> f32 {
    x / (1.0 + (-x.clamp(-40.0, 40.0)).exp())
}

fn gelu(x: f32) -> f32 {
    x * 0.5 * (1.0 + (0.797_884_6 * (x + 0.044_715 * x * x * x)).tanh())
}

fn training_frame(p: Vec3) -> Vec3 {
    Vec3::new(p.x, p.z, -p.y)
}

impl Network {
    /// Load the shipped model. Its digest is pinned here, not read from the installation.
    pub fn load_bundled(bytes: &[u8], cancel: &AtomicBool) -> Result<Self> {
        Self::load(bytes, Some(BUNDLED_CHECKPOINT_SHA256), cancel)
    }

    /// Load a non-executable, little-endian float32 NPY tensor archive.
    /// If supplied, the digest covers the same bytes that are parsed.
    pub fn load(bytes: &[u8], digest: Option<&str>, cancel: &AtomicBool) -> Result<Self> {
        check_cancel(cancel)?;
        if bytes.is_empty() || bytes.len() > MAX_CHECKPOINT_BYTES {
            return Err(invalid("compressed size"));
        }
        if let Some(digest) = digest {
            if digest.len() != 64 || !digest.bytes().all(|b| b.is_ascii_hexdigit()) {
                return Err(invalid("expected a 64-digit SHA-256"));
            }
            let actual = format!("{:x}", Sha256::digest(bytes));
            if !actual.eq_ignore_ascii_case(digest) {
                return Err(invalid("SHA-256 mismatch"));
            }
        }
        let mut zip = ZipArchive::new(Cursor::new(bytes)).map_err(|e| invalid(e.to_string()))?;
        if zip.len() > 15 + 10 * MAX_DEPTH || zip.len() < 24 {
            return Err(invalid("unexpected archive member count"));
        }
        let mut params = BTreeMap::new();
        let mut metadata = None;
        let mut expanded = 0;
        for index in 0..zip.len() {
            check_cancel(cancel)?;
            let file = zip.by_index(index).map_err(|e| invalid(e.to_string()))?;
            let name = file.name().map_err(|e| invalid(e.to_string()))?;
            let name = name
                .strip_suffix(".npy")
                .filter(|n| {
                    !n.is_empty()
                        && n.len() <= 80
                        && n.bytes()
                            .all(|v| v.is_ascii_alphanumeric() || b"._".contains(&v))
                })
                .ok_or_else(|| invalid("unexpected member name"))?
                .to_owned();
            let size = usize::try_from(file.size()).map_err(|_| invalid("member size"))?;
            if size > MAX_ENTRY_BYTES
                || expanded + size > MAX_EXPANDED_BYTES
                || !matches!(
                    file.compression(),
                    CompressionMethod::Stored | CompressionMethod::Deflated
                )
            {
                return Err(invalid("member size or compression"));
            }
            expanded += size;
            let mut data = Vec::with_capacity(size);
            file.take(size as u64 + 1)
                .read_to_end(&mut data)
                .map_err(|e| invalid(e.to_string()))?;
            if data.len() != size {
                return Err(invalid("member size mismatch"));
            }
            let array = npy(&data).ok_or_else(|| invalid(format!("bad NPY header for {name}")))?;
            if name == "__config_json__" {
                if metadata.replace(config(array)?).is_some() {
                    return Err(invalid("duplicate metadata"));
                }
            } else {
                let tensor =
                    Tensor::read(array).ok_or_else(|| invalid(format!("invalid tensor {name}")))?;
                if params.insert(name, tensor).is_some() {
                    return Err(invalid("duplicate tensor"));
                }
            }
        }
        Self::from_params(Parameters(params), metadata.unwrap_or_default())
    }

    fn from_params(mut params: Parameters, config: Config) -> Result<Self> {
        let width = *params
            .0
            .get("input_encoder.0.weight")
            .and_then(|p| p.shape.first())
            .ok_or_else(|| invalid("missing input encoder"))?;
        let depth = params
            .0
            .keys()
            .filter(|n| n.starts_with("blocks.") && n.ends_with(".norm1.weight"))
            .count();
        let initial_scale = config.initial_scale.unwrap_or(1e-4);
        if !(1..=MAX_WIDTH).contains(&width)
            || !(1..=MAX_DEPTH).contains(&depth)
            || config.width.is_some_and(|w| w != width)
            || config.depth.is_some_and(|d| d != depth)
            || !(1e-10..=1.0).contains(&initial_scale)
        {
            return Err(invalid("network dimensions or initial scale"));
        }
        let encoder = params.layers("input_encoder", 9, width, width)?;
        let mut blocks = Vec::with_capacity(depth);
        for i in 0..depth {
            let prefix = format!("blocks.{i}");
            blocks.push(Block {
                before_graph: params.norm(&format!("{prefix}.norm1"), width)?,
                graph: params.dense(&format!("{prefix}.projection"), width, width)?,
                before_mlp: params.norm(&format!("{prefix}.norm2"), width)?,
                mlp: params.layers(&format!("{prefix}.mlp"), width, 4 * width, width)?,
            });
        }
        let norm = params.norm("output_norm", width)?;
        let direction = params.layers("direction_head", width, width, 3)?;
        let scale = params.layers("scale_head", width, width, 3)?;
        if !params.0.is_empty() {
            return Err(invalid("unexpected tensors"));
        }
        Ok(Self {
            width,
            initial_scale,
            encoder,
            blocks,
            norm,
            direction,
            scale,
        })
    }

    pub(crate) fn initial(&self, len: usize) -> Result<History> {
        if len * self.width > MAX_FEATURES {
            return Err(Error::Limit("neural optimizer feature buffer"));
        }
        Ok(History {
            gradient: vec![Vec3::ZERO; len],
            update: vec![Vec3::ZERO; len],
            log_scale: Vec3::splat(self.initial_scale.ln()),
        })
    }

    pub(crate) fn infer(
        &self,
        gradient: &[Vec3],
        pinned: &[bool],
        graph: &Graph,
        history: &mut History,
        cancel: &AtomicBool,
    ) -> Result<Vec<Vec3>> {
        let mut free = 0;
        let raw: Vec<_> = gradient
            .iter()
            .zip(pinned)
            .map(|(&g, &pin)| {
                if pin {
                    Vec3::ZERO
                } else {
                    free += 3;
                    training_frame(g)
                }
            })
            .collect();
        let rms = ((raw
            .iter()
            .map(|g| g.as_dvec3().length_squared())
            .sum::<f64>()
            / free.max(1) as f64)
            .sqrt() as f32)
            .max(f32::MIN_POSITIVE);
        let old_scale = history
            .log_scale
            .map(f32::exp)
            .max(Vec3::splat(f32::MIN_POSITIVE));
        let mut input = Vec::with_capacity(9 * raw.len());
        for (i, g) in raw.iter().enumerate() {
            let (before, update) = if pinned[i] {
                (Vec3::ZERO, Vec3::ZERO)
            } else {
                (history.gradient[i], training_frame(history.update[i]))
            };
            for feature in [*g / rms, before / rms, update / old_scale] {
                input.extend(feature.to_array().map(|x| 10.0 * (0.1 * x).tanh()));
            }
        }
        let mut h = self.encoder.run(&input, silu, cancel)?;
        let width = self.width;
        for block in &self.blocks {
            let mean = graph.mean(&block.before_graph.run(h.clone()), width, cancel)?;
            for (a, b) in h.iter_mut().zip(block.graph.run(&mean, cancel)?) {
                *a += b;
            }
            let normal = block.before_mlp.run(h.clone());
            for (a, b) in h.iter_mut().zip(block.mlp.run(&normal, gelu, cancel)?) {
                *a += b;
            }
        }
        let h = self.norm.run(h);
        let mut pooled = vec![0.0; width];
        for row in h.chunks_exact(width) {
            pooled.iter_mut().zip(row).for_each(|(a, b)| *a += b);
        }
        pooled.iter_mut().for_each(|x| *x /= raw.len() as f32);
        let scale = self.scale.run(&pooled, silu, cancel)?;
        let control = Vec3::new(scale[0], scale[1], scale[2]).map(|x| 2.0 * (x * 0.5).tanh() - 1.0);
        history.log_scale = (history.log_scale + control).max(Vec3::splat(-20.0));
        let multiplier = history.log_scale.map(f32::exp);
        let direction = self.direction.run(&h, silu, cancel)?;
        let update: Vec<_> = direction
            .as_chunks::<3>()
            .0
            .iter()
            .zip(pinned)
            .map(|(d, &pin)| {
                if pin {
                    Vec3::ZERO
                } else {
                    let p = Vec3::new(d[0], d[1], d[2]).map(f32::tanh) * multiplier;
                    Vec3::new(p.x, -p.z, p.y)
                }
            })
            .collect();
        if !multiplier.is_finite() || update.iter().any(|p| !p.is_finite()) {
            return Err(Error::Numerical);
        }
        history.gradient = raw;
        Ok(update)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use zip::{ZipWriter, write::SimpleFileOptions};

    fn tensor(shape: &[usize], fill: f32) -> Vec<u8> {
        let mut header = format!("{{'descr': '<f4', 'fortran_order': False, 'shape': (");
        for n in shape {
            header.push_str(&format!("{n}, "));
        }
        header.push_str("), }\n");
        let mut bytes = b"\x93NUMPY\x01\x00".to_vec();
        bytes.extend((header.len() as u16).to_le_bytes());
        bytes.extend(header.bytes());
        for _ in 0..shape.iter().product::<usize>() {
            bytes.extend(fill.to_le_bytes());
        }
        bytes
    }

    fn build_archive(object_weights: bool) -> Vec<u8> {
        let mut zip = ZipWriter::new(Cursor::new(Vec::new()));
        let options = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
        for (key, outputs, inputs) in [
            ("input_encoder.0", 2, 9),
            ("input_encoder.2", 2, 2),
            ("blocks.0.projection", 2, 2),
            ("blocks.0.mlp.0", 8, 2),
            ("blocks.0.mlp.2", 2, 8),
            ("direction_head.0", 2, 2),
            ("direction_head.2", 3, 2),
            ("scale_head.0", 2, 2),
            ("scale_head.2", 3, 2),
        ] {
            zip.start_file(format!("{key}.weight.npy"), options)
                .unwrap();
            let mut data = tensor(&[outputs, inputs], 0.0);
            if object_weights && key == "input_encoder.0" {
                data[21] = b'|';
                data[22] = b'O';
            }
            zip.write_all(&data).unwrap();
            zip.start_file(format!("{key}.bias.npy"), options).unwrap();
            let v = if key == "direction_head.2" { 0.5 } else { 0.0 };
            zip.write_all(&tensor(&[outputs], v)).unwrap();
        }
        for key in ["blocks.0.norm1", "blocks.0.norm2", "output_norm"] {
            for (suffix, value) in [("weight", 1.0), ("bias", 0.0)] {
                zip.start_file(format!("{key}.{suffix}.npy"), options)
                    .unwrap();
                zip.write_all(&tensor(&[2], value)).unwrap();
            }
        }
        zip.finish().unwrap().into_inner()
    }

    #[test]
    fn safe_checkpoint_checksum_validation_and_direction_inference() {
        let bytes = build_archive(false);
        let digest = format!("{:x}", Sha256::digest(&bytes));
        let cancel = AtomicBool::new(false);
        let network = Network::load(&bytes, Some(&digest), &cancel).unwrap();
        let graph = Graph::new(&[vec![1], vec![0]]);
        let mut history = network.initial(2).unwrap();
        let update = network
            .infer(
                &[Vec3::new(1.0, -2.0, 3.0), Vec3::NEG_Y],
                &[false, true],
                &graph,
                &mut history,
                &cancel,
            )
            .unwrap();
        let amplitude = 1e-4 * (-1.0_f32).exp() * 0.5_f32.tanh();
        assert!(update[0].distance(Vec3::new(amplitude, -amplitude, amplitude)) < 1e-9);
        assert_eq!(update[1], Vec3::ZERO);
        assert!(
            Network::load(&bytes, Some(&"0".repeat(64)), &cancel)
                .unwrap_err()
                .to_string()
                .contains("SHA-256 mismatch")
        );
        assert!(
            Network::load(&build_archive(true), None, &cancel)
                .unwrap_err()
                .to_string()
                .contains("invalid tensor")
        );
    }

    #[test]
    fn bundled_checkpoint_matches_the_manifest_and_rejects_changed_bytes() {
        let mut bytes =
            include_bytes!("../../../../../release/datafiles/models/deform/learned_optimizer.npz")
                .to_vec();
        let manifest =
            include_str!("../../../../../release/datafiles/models/deform/manifest.sha256");
        let (digest, filename) = manifest.trim_end().split_once("  ").unwrap();
        assert_eq!(digest, BUNDLED_CHECKPOINT_SHA256);
        assert_eq!(filename, "learned_optimizer.npz");
        let cancel = AtomicBool::new(false);
        Network::load_bundled(&bytes, &cancel).unwrap();
        bytes[0] ^= 1;
        assert_eq!(
            Network::load_bundled(&bytes, &cancel).unwrap_err(),
            invalid("SHA-256 mismatch")
        );
    }

    #[test]
    fn neighbor_mean_and_dense_inference_use_csr_and_transposed_weights() {
        let cancel = AtomicBool::new(false);
        let graph = Graph::new(&[vec![1], vec![0, 2], vec![1]]);
        let data = [0.0, 2.0, 3.0, 4.0, 9.0, 6.0];
        let result = graph.mean(&data, 2, &cancel).unwrap();
        assert_eq!(result, [1.5, 3.0, 4.0, 4.0, 6.0, 5.0]);
        let layer = Dense {
            input: 2,
            weights: vec![1.0, 2.0, 3.0, 4.0],
            bias: vec![0.5, 0.0],
        };
        assert_eq!(
            layer.run(&result, &cancel).unwrap(),
            [8.0, 16.5, 12.5, 28.0, 16.5, 38.0]
        );
    }
}
