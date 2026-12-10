// SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
// SPDX-License-Identifier: GPL-3.0-or-later

use crate::{Error, MAX_POINTS, Result};
use glam::Vec3;

pub fn pc2_header(points: u32, start: f32, rate: f32, samples: u32) -> Result<[u8; 32]> {
    if !(1..=MAX_POINTS as u32).contains(&points)
        || !(-1_048_574.0..=1_048_574.0).contains(&start)
        || !(1e-4..=1_000.0).contains(&rate)
        || !(1..=i32::MAX as u32).contains(&samples)
    {
        return Err(Error::Invalid("point cache dimensions or sample rate"));
    }
    let mut header = [0; 32];
    header[..12].copy_from_slice(b"POINTCACHE2\0");
    for (out, word) in header[12..].as_chunks_mut::<4>().0.iter_mut().zip([
        1,
        points,
        start.to_bits(),
        rate.to_bits(),
        samples,
    ]) {
        out.copy_from_slice(&word.to_le_bytes());
    }
    Ok(header)
}

pub fn append_pc2_sample(out: &mut Vec<u8>, sample: &[Vec3]) -> Result<()> {
    if sample.is_empty() || sample.len() > MAX_POINTS || sample.iter().any(|p| !p.is_finite()) {
        return Err(Error::Invalid("point cache sample"));
    }
    out.reserve(sample.len() * 12);
    for point in sample {
        for value in point.to_array() {
            out.extend(value.to_le_bytes());
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn writes_native_point_cache_layout_and_rejects_bad_samples() {
        let mut buffer = pc2_header(2, 4.0, 1.0, 1).unwrap().to_vec();
        append_pc2_sample(&mut buffer, &[Vec3::Z, Vec3::splat(-0.75)]).unwrap();
        assert_eq!(&buffer[..12], b"POINTCACHE2\0");
        assert_eq!(buffer.len(), 56);
        assert_eq!(&buffer[16..24], &[2, 0, 0, 0, 0, 0, 128, 64]);
        assert_eq!(
            f32::from_le_bytes(buffer[52..56].try_into().unwrap()),
            -0.75
        );
        assert!(append_pc2_sample(&mut buffer, &[Vec3::NAN]).is_err());
        assert_eq!(buffer.len(), 56);
    }
}
