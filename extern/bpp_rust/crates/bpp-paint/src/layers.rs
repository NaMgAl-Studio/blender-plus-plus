use crate::{
    MAX_LAYERS, MAX_PIXEL_VISITS, MAX_REGION_PIXELS, PaintError, PbrChannel, Pixel, unit,
    valid_pixel,
};

#[derive(Clone, Copy, Debug)]
pub enum Blend {
    Over,
    Multiply,
    Screen,
    Add,
}

impl Blend {
    pub fn from_index(index: u32) -> Option<Self> {
        [Self::Over, Self::Multiply, Self::Screen, Self::Add]
            .get(index as usize)
            .copied()
    }

    fn eval(self, base: f32, source: f32) -> f32 {
        match self {
            Self::Over => source,
            Self::Multiply => base * source,
            Self::Screen => base + source - base * source,
            Self::Add => base + source,
        }
        .clamp(-65504.0, 65504.0)
    }
}

#[derive(Clone, Copy, Debug)]
pub enum Pixels<'a> {
    Fill(Pixel),
    Image(&'a [Pixel]),
}

#[derive(Clone, Copy, Debug)]
pub enum Mask<'a> {
    All,
    Image(&'a [Pixel]),
}

#[derive(Clone, Copy, Debug)]
pub struct Layer<'a> {
    pub pixels: Pixels<'a>,
    pub mask: Mask<'a>,
    pub opacity: f32,
    pub blend: Blend,
}

#[derive(Clone, Copy, Debug)]
pub enum StackItem<'a> {
    Layer(Layer<'a>),
    Begin {
        mask: Mask<'a>,
        opacity: f32,
        /// None lets the children blend directly with layers below the folder.
        blend: Option<Blend>,
    },
    End,
}

const MAX_FOLDER_DEPTH: usize = 8;

pub fn compose(
    channel: PbrChannel,
    layers: &[Layer<'_>],
    output: &mut [Pixel],
) -> Result<(), PaintError> {
    if layers.len() > MAX_LAYERS {
        return Err(PaintError::Limit);
    }
    let stack = layers
        .iter()
        .copied()
        .map(StackItem::Layer)
        .collect::<Vec<_>>();
    compose_stack(channel, &stack, output)
}

fn validate_mask(mask: Mask<'_>, opacity: f32, len: usize) -> Result<(), PaintError> {
    if !unit(opacity) {
        return Err(PaintError::Value);
    }
    match mask {
        Mask::All => Ok(()),
        Mask::Image(pixels) if pixels.len() != len => Err(PaintError::Buffer),
        Mask::Image(pixels) if pixels.iter().any(|pixel| !unit(pixel[0])) => Err(PaintError::Value),
        Mask::Image(_) => Ok(()),
    }
}

fn coverage(mask: Mask<'_>, opacity: f32, index: usize) -> f32 {
    match mask {
        Mask::All => opacity,
        Mask::Image(data) => opacity * data[index][0],
    }
}

pub fn compose_stack(
    channel: PbrChannel,
    stack: &[StackItem<'_>],
    output: &mut [Pixel],
) -> Result<(), PaintError> {
    let len = output.len();
    if len == 0
        || len > MAX_REGION_PIXELS
        || stack.is_empty()
        || stack.len() > 2 * MAX_LAYERS
        || len * stack.len() > MAX_PIXEL_VISITS
    {
        return Err(PaintError::Limit);
    }
    let mut layers = 0;
    let mut depth = 0;
    for layer in stack {
        match *layer {
            StackItem::Layer(layer) => {
                match layer.pixels {
                    Pixels::Fill(color) if !valid_pixel(color) => return Err(PaintError::Value),
                    Pixels::Image(pixels) if pixels.len() != len => return Err(PaintError::Buffer),
                    Pixels::Image(pixels) if !pixels.iter().copied().all(valid_pixel) => {
                        return Err(PaintError::Value);
                    }
                    _ => {}
                }
                validate_mask(layer.mask, layer.opacity, len)?;
                layers += 1;
            }
            StackItem::Begin { mask, opacity, .. } => {
                validate_mask(mask, opacity, len)?;
                depth += 1;
                layers += 1;
                if depth > MAX_FOLDER_DEPTH {
                    return Err(PaintError::Limit);
                }
            }
            StackItem::End if depth == 0 => return Err(PaintError::Geometry),
            StackItem::End => depth -= 1,
        }
    }
    if depth != 0 {
        return Err(PaintError::Geometry);
    }
    if layers > MAX_LAYERS {
        return Err(PaintError::Limit);
    }
    for (i, pixel) in output.iter_mut().enumerate() {
        let mut dst = [0.0; 4];
        let mut parents = [([0.0; 4], 0.0, None); MAX_FOLDER_DEPTH];
        for layer in stack {
            match *layer {
                StackItem::Layer(layer) => {
                    let source = match layer.pixels {
                        Pixels::Fill(fill) => fill,
                        Pixels::Image(data) => data[i],
                    };
                    over(
                        &mut dst,
                        source,
                        coverage(layer.mask, layer.opacity, i),
                        layer.blend,
                    );
                }
                StackItem::Begin {
                    mask,
                    opacity,
                    blend,
                } => {
                    parents[depth] = (dst, coverage(mask, opacity, i), blend);
                    depth += 1;
                    if blend.is_some() {
                        dst = [0.0; 4];
                    }
                }
                StackItem::End => {
                    depth -= 1;
                    let (mut parent, amount, blend) = parents[depth];
                    if let Some(blend) = blend {
                        over(&mut parent, dst, amount, blend);
                        dst = parent;
                    } else {
                        let before = (1.0 - amount) * parent[3];
                        let after = amount * dst[3];
                        let alpha = before + after;
                        if alpha > 0.0 {
                            dst = std::array::from_fn(|c| {
                                if c == 3 {
                                    alpha
                                } else {
                                    (before * parent[c] + after * dst[c]) / alpha
                                }
                            });
                        } else {
                            dst = [0.0; 4];
                        }
                    }
                }
            }
        }
        *pixel = finish(channel, dst);
    }
    Ok(())
}

pub(crate) fn over(base: &mut Pixel, source: Pixel, coverage: f32, blend: Blend) {
    let src_alpha = coverage * source[3];
    if src_alpha == 0.0 {
        return;
    }
    let base_alpha = base[3];
    let alpha = src_alpha + base_alpha * (1.0 - src_alpha);
    for c in 0..3 {
        let blended = blend.eval(base[c], source[c]);
        let src = (1.0 - base_alpha) * source[c] + base_alpha * blended;
        base[c] = (src_alpha * src + (1.0 - src_alpha) * base_alpha * base[c]) / alpha;
    }
    base[3] = alpha.min(1.0);
}

pub(crate) fn finish(channel: PbrChannel, mut pixel: Pixel) -> Pixel {
    match channel {
        PbrChannel::BaseColor | PbrChannel::Emission => (),
        PbrChannel::Height => {
            pixel[1] = pixel[0];
            pixel[2] = pixel[0];
        }
        PbrChannel::Metallic | PbrChannel::Roughness | PbrChannel::Opacity => {
            let value = pixel[0].clamp(0.0, 1.0);
            pixel[..3].fill(value);
        }
        PbrChannel::Normal => {
            let direction = pixel[..3].iter().map(|v| 2.0 * v.clamp(0.0, 1.0) - 1.0);
            let len = direction.clone().map(|v| v * v).sum::<f32>().sqrt();
            if pixel[3] == 0.0 || len < f32::EPSILON {
                pixel[..3].copy_from_slice(&[0.5, 0.5, 1.0]);
            } else {
                for value in &mut pixel[..3] {
                    *value = 0.5 + (value.clamp(0.0, 1.0) - 0.5) / len;
                }
            }
        }
    }
    pixel
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn masked_multiply_is_linear_and_respects_transparent_layers() {
        let layers = [
            Layer {
                pixels: Pixels::Fill([0.8, 0.2, 0.4, 0.5]),
                mask: Mask::All,
                opacity: 1.0,
                blend: Blend::Over,
            },
            Layer {
                pixels: Pixels::Fill([0.5, 0.3, 0.5, 1.0]),
                mask: Mask::Image(&[[0.5; 4], [0.0; 4]]),
                opacity: 1.0,
                blend: Blend::Multiply,
            },
        ];
        let mut result = [[0.0; 4]; 2];
        compose(PbrChannel::BaseColor, &layers, &mut result).unwrap();
        assert!((result[0][0] - (0.5 * 0.45 + 0.5 * 0.5 * 0.8) / 0.75).abs() < 1e-6);
        assert_eq!(result[0][3], 0.75);
        assert_eq!(result[1], [0.8, 0.2, 0.4, 0.5]);
    }

    #[test]
    fn invalid_mask_does_not_modify_the_destination() {
        let layers = [Layer {
            pixels: Pixels::Fill([1.0; 4]),
            mask: Mask::Image(&[[0.5; 4], [f32::NAN; 4]]),
            opacity: 1.0,
            blend: Blend::Over,
        }];
        let mut result = [[0.25; 4]; 2];
        assert_eq!(
            compose(PbrChannel::BaseColor, &layers, &mut result),
            Err(PaintError::Value)
        );
        assert_eq!(result, [[0.25; 4]; 2]);
    }

    #[test]
    fn blends_encoded_normals_then_renormalizes() {
        let layers = [
            Layer {
                pixels: Pixels::Fill([0.5, 0.5, 1.0, 1.0]),
                mask: Mask::All,
                opacity: 1.0,
                blend: Blend::Over,
            },
            Layer {
                pixels: Pixels::Fill([1.0, 0.5, 0.5, 1.0]),
                mask: Mask::All,
                opacity: 0.5,
                blend: Blend::Over,
            },
        ];
        let mut result = [[0.0; 4]];
        compose(PbrChannel::Normal, &layers, &mut result).unwrap();
        let [x, y, z, a] = result[0];
        assert!((x - (0.5 + 0.5 / 2.0_f32.sqrt())).abs() < 1e-6);
        assert_eq!(y, 0.5);
        assert_eq!(x, z);
        assert_eq!(a, 1.0);
    }

    #[test]
    fn pass_folder_blends_children_against_the_lower_stack() {
        let leaf = |gray, blend| {
            StackItem::Layer(Layer {
                pixels: Pixels::Fill([gray, gray, gray, 1.0]),
                mask: Mask::All,
                opacity: 1.0,
                blend,
            })
        };
        let group = |blend| {
            [
                leaf(0.25, Blend::Over),
                StackItem::Begin {
                    mask: Mask::All,
                    opacity: 0.5,
                    blend,
                },
                leaf(0.5, Blend::Multiply),
                StackItem::End,
            ]
        };
        let mut result = [[0.0; 4]];
        compose_stack(PbrChannel::BaseColor, &group(None), &mut result).unwrap();
        assert_eq!(result, [[0.1875, 0.1875, 0.1875, 1.0]]);
        compose_stack(
            PbrChannel::BaseColor,
            &group(Some(Blend::Over)),
            &mut result,
        )
        .unwrap();
        assert_eq!(result, [[0.375, 0.375, 0.375, 1.0]]);
        assert_eq!(
            compose_stack(PbrChannel::BaseColor, &group(None)[..3], &mut result),
            Err(PaintError::Geometry)
        );
        assert_eq!(result, [[0.375, 0.375, 0.375, 1.0]]);
    }
}
