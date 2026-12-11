use crate::{PaintError, PbrChannel, Pixel, Rect, TileResolution, UdimTile, unit};

#[derive(Clone, Copy, Debug)]
pub enum Material {
    CastIron,
    Copper,
    BrushedSteel,
    Rust,
    Wood,
}

impl Material {
    pub fn from_index(index: u32) -> Option<Self> {
        [
            Self::CastIron,
            Self::Copper,
            Self::BrushedSteel,
            Self::Rust,
            Self::Wood,
        ]
        .get(index as usize)
        .copied()
    }

    fn height(self, [x, y]: [f32; 2], seed: u32) -> f32 {
        let grain = noise(x * 85.0, y * 85.0, seed);
        match self {
            Self::CastIron => grain.mul_add(0.28, 0.32),
            Self::Copper => noise(x * 33.0, y * 33.0, seed).mul_add(0.12, 0.45),
            Self::BrushedSteel => noise(x * 4.0, y * 340.0, seed).mul_add(0.09, 0.45),
            Self::Rust => noise(x * 17.0, y * 17.0, seed).mul_add(0.33, grain * 0.22),
            Self::Wood => {
                let warp = noise(x * 3.0, y * 8.0, seed);
                0.45 + 0.15 * (37.0 * (x + 0.12 * warp)).sin() + 0.06 * grain
            }
        }
    }

    fn properties(self, [x, y]: [f32; 2], seed: u32) -> ([f32; 3], f32, f32) {
        let h = self.height([x, y], seed);
        let patina = noise(x * 11.0, y * 11.0, seed.wrapping_add(13));
        let (color, metallic, roughness) = match self {
            Self::CastIron => ([0.24, 0.22, 0.20], 0.93, 0.63),
            Self::Copper => {
                let t = ((patina - 0.52) * 3.0).clamp(0.0, 0.8);
                (
                    mix([0.93, 0.48, 0.25], [0.05, 0.32, 0.25], t),
                    1.0 - t,
                    0.28 + 0.5 * t,
                )
            }
            Self::BrushedSteel => ([0.59, 0.61, 0.63], 1.0, 0.27),
            Self::Rust => (mix([0.14, 0.03, 0.009], [0.56, 0.17, 0.034], h), 0.02, 0.81),
            Self::Wood => (mix([0.12, 0.045, 0.015], [0.53, 0.26, 0.09], h), 0.0, 0.61),
        };
        (
            color.map(|c| c * (0.64 + 0.68 * h)),
            metallic,
            (roughness + (h - 0.5) * 0.24).clamp(0.0, 1.0),
        )
    }

    /// Shaded orthographic sphere preview, in display sRGB, with a transparent background.
    pub fn preview(self, size: u32, seed: u32, output: &mut [Pixel]) -> Result<(), PaintError> {
        if !(8..=256).contains(&size) || output.len() != (size * size) as usize {
            return Err(PaintError::Buffer);
        }
        for (i, pixel) in output.iter_mut().enumerate() {
            let x = (2.0 * (i as u32 % size) as f32 + 1.0) / size as f32 - 1.0;
            let y = (2.0 * (i as u32 / size) as f32 + 1.0) / size as f32 - 1.0;
            let z2 = 1.0 - x * x - y * y;
            if z2 <= 0.0 {
                *pixel = [0.0; 4];
                continue;
            }
            let z = z2.sqrt();
            let uv = [
                0.5 + x.atan2(z) / std::f32::consts::TAU,
                0.5 + y.asin() / std::f32::consts::PI,
            ];
            let (color, metal, rough) = self.properties(uv, seed);
            let ndotl = (-0.48 * x + 0.56 * y + 0.675 * z).max(0.0);
            let ndoth = (-0.262 * x + 0.306 * y + 0.915 * z).max(0.0);
            let spec = ndoth.powf(4.0 / (0.018 + rough * rough)) * (0.4 + 0.6 * ndotl);
            let rgb = color.map(|c| {
                let linear = c * (0.18 + ndotl * (1.0 - 0.67 * metal))
                    + spec * (0.04 * (1.0 - metal) + c * metal);
                srgb(linear.min(1.0))
            });
            *pixel = [rgb[0], rgb[1], rgb[2], 1.0];
        }
        Ok(())
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Patch {
    pub tile: UdimTile,
    pub resolution: TileResolution,
    pub rect: Rect,
}

impl Patch {
    pub(crate) fn check(self, length: usize) -> Result<(), PaintError> {
        if self.tile.number().is_none() {
            return Err(PaintError::Geometry);
        }
        if self.rect.pixel_count(self.resolution)? != length {
            return Err(PaintError::Buffer);
        }
        Ok(())
    }

    fn uv(self, index: usize) -> [f32; 2] {
        let i = index as u32;
        [
            f32::from(self.tile.u)
                + ((self.rect.x + i % self.rect.width) as f32 + 0.5) / self.resolution.width as f32,
            f32::from(self.tile.v)
                + ((self.rect.y + i / self.rect.width) as f32 + 0.5)
                    / self.resolution.height as f32,
        ]
    }
}

pub fn generate_material(
    patch: Patch,
    material: Material,
    channel: PbrChannel,
    seed: u32,
    output: &mut [Pixel],
) -> Result<(), PaintError> {
    patch.check(output.len())?;
    for (i, pixel) in output.iter_mut().enumerate() {
        let uv @ [x, y] = patch.uv(i);
        *pixel = match channel {
            PbrChannel::BaseColor => {
                let ([r, g, b], _, _) = material.properties(uv, seed);
                [r, g, b, 1.0]
            }
            PbrChannel::Metallic => scalar(material.properties(uv, seed).1),
            PbrChannel::Roughness => scalar(material.properties(uv, seed).2),
            PbrChannel::Height => scalar(material.height(uv, seed)),
            PbrChannel::Normal => {
                let step = 1.0 / 2048.0;
                let gx =
                    material.height([x - step, y], seed) - material.height([x + step, y], seed);
                let gy =
                    material.height([x, y - step], seed) - material.height([x, y + step], seed);
                let d = 0.5 / gx.hypot(gy).hypot(0.35);
                [0.5 + gx * d, 0.5 + gy * d, 0.5 + 0.35 * d, 1.0]
            }
            PbrChannel::Emission => scalar(0.0),
            PbrChannel::Opacity => scalar(1.0),
        };
    }
    Ok(())
}

#[derive(Clone, Copy, Debug)]
pub enum Generator {
    Curvature,
    AmbientOcclusion,
    EdgeWear,
    Dirt,
    Invert,
    Fill,
}

impl Generator {
    pub fn from_index(index: u32) -> Option<Self> {
        [
            Self::Curvature,
            Self::AmbientOcclusion,
            Self::EdgeWear,
            Self::Dirt,
            Self::Invert,
            Self::Fill,
        ]
        .get(index as usize)
        .copied()
    }
}

#[derive(Clone, Copy, Debug)]
pub struct MaskEffect<'a> {
    pub generator: Generator,
    pub amount: f32,
    pub map: Option<&'a [Pixel]>,
}

pub fn generate_mask(
    patch: Patch,
    effects: &[MaskEffect<'_>],
    seed: u32,
    output: &mut [Pixel],
) -> Result<(), PaintError> {
    patch.check(output.len())?;
    if effects.is_empty() || effects.len() > 16 {
        return Err(PaintError::Limit);
    }
    for effect in effects {
        if !unit(effect.amount) {
            return Err(PaintError::Value);
        }
        if let Some(map) = effect.map {
            if map.len() != output.len() {
                return Err(PaintError::Buffer);
            }
            if map.iter().any(|p| !unit(p[0]) || !unit(p[3])) {
                return Err(PaintError::Value);
            }
        } else if matches!(
            effect.generator,
            Generator::Curvature | Generator::AmbientOcclusion | Generator::EdgeWear
        ) {
            return Err(PaintError::Buffer);
        }
    }
    for (i, pixel) in output.iter_mut().enumerate() {
        let [x, y] = patch.uv(i);
        let mut alpha = 1.0;
        for effect in effects {
            let map = effect.map.map(|m| m[i][0]);
            let covered = effect.map.map_or(1.0, |m| m[i][3]);
            alpha = match effect.generator {
                Generator::Curvature => {
                    alpha * (map.unwrap_or(0.5) - 0.5).abs() * 2.0 * effect.amount * covered
                }
                Generator::AmbientOcclusion => {
                    alpha * (1.0 - map.unwrap_or(1.0)) * effect.amount * covered
                }
                Generator::EdgeWear => {
                    let edge = (2.0 * map.unwrap_or(0.5) - 1.0).max(0.0);
                    alpha
                        * edge
                        * (0.65 + 0.35 * noise(x * 73.0, y * 73.0, seed))
                        * effect.amount
                        * covered
                }
                Generator::Dirt => {
                    let crevice = map.map_or(1.0, |ao| (1.0 - ao) * 0.8 + 0.2);
                    alpha * noise(x * 34.0, y * 34.0, seed) * crevice * effect.amount * covered
                }
                Generator::Invert => alpha + (1.0 - 2.0 * alpha) * effect.amount,
                Generator::Fill => effect.amount,
            };
        }
        *pixel = scalar(alpha);
    }
    Ok(())
}

pub(crate) fn hash(x: i32, y: i32, seed: u32) -> u32 {
    let mut n = (x as u32).wrapping_mul(0x8da6_b343)
        ^ (y as u32).wrapping_mul(0xd816_3841)
        ^ seed.wrapping_mul(0xcb1a_b31f);
    n ^= n >> 16;
    n = n.wrapping_mul(0x7feb_352d);
    n ^ (n >> 15)
}

fn noise(x: f32, y: f32, seed: u32) -> f32 {
    let [ix, iy] = [x.floor() as i32, y.floor() as i32];
    let smooth = |t: f32| t * t * (3.0 - 2.0 * t);
    let [u, v] = [smooth(x - ix as f32), smooth(y - iy as f32)];
    let random = |a, b| (hash(a, b, seed) >> 8) as f32 / 16_777_215.0;
    let lerp = |a, b, t| a * (1.0 - t) + b * t;
    lerp(
        lerp(random(ix, iy), random(ix + 1, iy), u),
        lerp(random(ix, iy + 1), random(ix + 1, iy + 1), u),
        v,
    )
}

fn mix(a: [f32; 3], b: [f32; 3], t: f32) -> [f32; 3] {
    std::array::from_fn(|i| a[i] * (1.0 - t) + b[i] * t)
}

fn srgb(v: f32) -> f32 {
    if v <= 0.003_130_8 {
        v * 12.92
    } else {
        1.055 * v.powf(1.0 / 2.4) - 0.055
    }
}

pub(crate) fn scalar(value: f32) -> Pixel {
    [value, value, value, 1.0]
}

#[cfg(test)]
mod tests {
    use super::*;

    fn patch(x: u32, width: u32) -> Patch {
        Patch {
            tile: UdimTile { u: 2, v: 1 },
            resolution: TileResolution {
                width: 8,
                height: 8,
            },
            rect: Rect {
                x,
                y: 2,
                width,
                height: 1,
            },
        }
    }

    #[test]
    fn recipe_is_independent_of_dirty_rect_and_normals_are_unit_length() {
        let mut all = [[0.0; 4]; 8];
        let mut middle = [[0.0; 4]; 3];
        generate_material(
            patch(0, 8),
            Material::Wood,
            PbrChannel::Normal,
            37,
            &mut all,
        )
        .unwrap();
        generate_material(
            patch(3, 3),
            Material::Wood,
            PbrChannel::Normal,
            37,
            &mut middle,
        )
        .unwrap();
        assert_eq!(middle, all[3..6]);
        assert!(all.iter().all(|p| {
            (p[..3].iter().map(|x| (2.0 * x - 1.0).powi(2)).sum::<f32>() - 1.0).abs() < 1e-5
        }));
    }

    #[test]
    fn mask_effects_are_ordered_and_required_maps_are_not_synthesized() {
        let fill = MaskEffect {
            generator: Generator::Fill,
            amount: 0.25,
            map: None,
        };
        let invert = MaskEffect {
            generator: Generator::Invert,
            amount: 1.0,
            map: None,
        };
        let mut p = [[0.0; 4]; 1];
        generate_mask(patch(0, 1), &[fill, invert], 1, &mut p).unwrap();
        assert_eq!(p[0], scalar(0.75));
        let mut invalid = invert;
        invalid.generator = Generator::EdgeWear;
        assert_eq!(
            generate_mask(patch(0, 1), &[invalid], 1, &mut p),
            Err(PaintError::Buffer)
        );
        assert_eq!(p[0], scalar(0.75));
    }
}
