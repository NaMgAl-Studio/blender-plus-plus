//! Periodic texture kernels. Coordinates are evaluated at texel centers.

use crate::Pixel;

pub(crate) fn hash(x: u32, y: u32, seed: u32) -> u32 {
    let mut h = x.wrapping_mul(0x9e37_79b1) ^ y.wrapping_mul(0x85eb_ca77) ^ seed;
    h = (h ^ (h >> 16)).wrapping_mul(0x7feb_352d);
    h = (h ^ (h >> 15)).wrapping_mul(0x846c_a68b);
    h ^ (h >> 16)
}

fn unit(h: u32) -> f32 {
    (h >> 8) as f32 * (1.0 / 16_777_216.0)
}

fn lattice(x: i32, y: i32, period: [u32; 2], seed: u32) -> u32 {
    hash(
        x.rem_euclid(period[0] as i32) as u32,
        y.rem_euclid(period[1] as i32) as u32,
        seed,
    )
}

pub(crate) fn mix(a: Pixel, b: Pixel, t: f32) -> Pixel {
    std::array::from_fn(|c| a[c] * (1.0 - t) + b[c] * t)
}

pub(crate) fn gray(v: f32) -> Pixel {
    [v, v, v, 1.0]
}

pub(crate) fn perlin(uv: [f32; 2], period: [u32; 2], seed: u32) -> f32 {
    let [x, y] = std::array::from_fn(|i| uv[i] * period[i] as f32);
    let (ix, iy) = (x.floor() as i32, y.floor() as i32);
    let (u, v) = (x - ix as f32, y - iy as f32);
    let fade = |t: f32| t * t * t * (t * (t * 6.0 - 15.0) + 10.0);
    let dot = |dx, dy| {
        const DIAG: f32 = std::f32::consts::FRAC_1_SQRT_2;
        const GRADIENTS: [[f32; 2]; 8] = [
            [1.0, 0.0],
            [-1.0, 0.0],
            [0.0, 1.0],
            [0.0, -1.0],
            [DIAG, DIAG],
            [-DIAG, DIAG],
            [DIAG, -DIAG],
            [-DIAG, -DIAG],
        ];
        let [gx, gy] = GRADIENTS[(lattice(ix + dx, iy + dy, period, seed) & 7) as usize];
        gx * (u - dx as f32) + gy * (v - dy as f32)
    };
    let lerp = |a, b, t| a + (b - a) * t;
    lerp(
        lerp(dot(0, 0), dot(1, 0), fade(u)),
        lerp(dot(0, 1), dot(1, 1), fade(u)),
        fade(v),
    )
}

pub(crate) fn worley(uv: [f32; 2], period: [u32; 2], seed: u32) -> [f32; 2] {
    let [x, y] = std::array::from_fn(|i| uv[i] * period[i] as f32);
    let (ix, iy) = (x.floor() as i32, y.floor() as i32);
    let [mut first, mut second] = [f32::INFINITY; 2];
    for sy in iy - 2..=iy + 2 {
        for sx in ix - 2..=ix + 2 {
            let dx = sx as f32 + unit(lattice(sx, sy, period, seed)) - x;
            let dy = sy as f32 + unit(lattice(sx, sy, period, seed ^ 0xec19_ac5f)) - y;
            let d = dx * dx + dy * dy;
            if d < first {
                (first, second) = (d, first);
            } else if d < second {
                second = d;
            }
        }
    }
    [first.sqrt(), second.sqrt()]
}

pub(crate) fn ridged(uv: [f32; 2], cells: [u32; 2], seed: u32, octaves: u8) -> f32 {
    let (mut sum, mut total, mut feedback) = (0.0, 0.0, 1.0);
    for octave in 0..u32::from(octaves) {
        let period = cells.map(|c| c << octave);
        let ridge = (1.0 - perlin(uv, period, seed.wrapping_add(octave)).abs()).powi(2);
        let amplitude = 1.0 / (1 << octave) as f32;
        sum += feedback * ridge * amplitude;
        total += amplitude;
        feedback = (ridge * 2.0).min(1.0);
    }
    (sum / total).clamp(0.0, 1.0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn procedural_lattices_repeat_with_matching_negative_and_positive_coordinates() {
        let first = [-0.125, 0.34375];
        let second = [0.875, -0.65625];
        assert_eq!(perlin(first, [7, 5], 111), perlin(second, [7, 5], 111));
        assert_eq!(worley(first, [7, 5], 111), worley(second, [7, 5], 111));
        assert_eq!(
            ridged(first, [7, 5], 111, 4),
            ridged(second, [7, 5], 111, 4)
        );
        assert_ne!(worley(first, [7, 5], 111), worley(first, [7, 5], 112));
    }
}
