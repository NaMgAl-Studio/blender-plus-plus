use bpp_paint::{
    Blend, Brush, Layer, MAX_LAYERS, MAX_POINTS, MAX_REGION_PIXELS, Mask, PaintError, PbrChannel,
    Pixel, Pixels, Point, Stroke, TileResolution, UdimTile, compose,
};

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct BppPaintRect {
    pub x: u32,
    pub y: u32,
    pub width: u32,
    pub height: u32,
}

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BppPaintStatus {
    Ok,
    NoChange,
    Geometry,
    Buffer,
    Value,
    Limit,
}

impl From<PaintError> for BppPaintStatus {
    fn from(error: PaintError) -> Self {
        match error {
            PaintError::Geometry => Self::Geometry,
            PaintError::Buffer => Self::Buffer,
            PaintError::Value => Self::Value,
            PaintError::Limit => Self::Limit,
        }
    }
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppPaintResult {
    pub status: BppPaintStatus,
    pub rect: BppPaintRect,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppPaintLayer {
    pub image: *const f32,
    pub mask: *const f32,
    pub fill: [f32; 4],
    pub opacity: f32,
    pub blend: u32,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppBrushPoint {
    pub u: f32,
    pub v: f32,
    pub pressure: f32,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppBrushInput {
    pub tile: u32,
    pub width: u32,
    pub height: u32,
    pub channel: u32,
    pub radius: f32,
    pub hardness: f32,
    pub opacity: f32,
    pub spacing: f32,
    pub color: [f32; 4],
}

/// Composite straight RGBA. A null image selects the fill color; a null mask is fully opaque.
///
/// # Safety
/// `layers` contains `layer_count` aligned records. Non-null image/mask arrays contain
/// `pixel_count` RGBA pixels. `output` is an exclusive, initialized RGBA array of the same
/// length and cannot overlap any inputs. All buffers remain valid only for the call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_paint_compose(
    channel: u32,
    layers: *const BppPaintLayer,
    layer_count: usize,
    output: *mut f32,
    pixel_count: usize,
) -> BppPaintStatus {
    let Some(channel) = PbrChannel::from_index(channel) else {
        return BppPaintStatus::Value;
    };
    if layer_count == 0
        || layer_count > MAX_LAYERS
        || pixel_count == 0
        || pixel_count > MAX_REGION_PIXELS
    {
        return BppPaintStatus::Limit;
    }
    if layers.is_null() || output.is_null() {
        return BppPaintStatus::Buffer;
    }
    // SAFETY: The caller provides readable layer views and a non-overlapping output.
    let (layers, output) = unsafe {
        (
            core::slice::from_raw_parts(layers, layer_count),
            core::slice::from_raw_parts_mut(output.cast::<Pixel>(), pixel_count),
        )
    };
    let mut views = Vec::with_capacity(layers.len());
    for layer in layers {
        let Some(blend) = Blend::from_index(layer.blend) else {
            return BppPaintStatus::Value;
        };
        let pixels = if layer.image.is_null() {
            Pixels::Fill(layer.fill)
        } else {
            // SAFETY: The image is a readable RGBA view with pixel_count rows of four floats.
            Pixels::Image(unsafe { core::slice::from_raw_parts(layer.image.cast(), pixel_count) })
        };
        let mask = if layer.mask.is_null() {
            Mask::All
        } else {
            // SAFETY: The mask is a readable RGBA view with pixel_count rows of four floats.
            Mask::Image(unsafe { core::slice::from_raw_parts(layer.mask.cast(), pixel_count) })
        };
        views.push(Layer {
            pixels,
            mask,
            opacity: layer.opacity,
            blend,
        });
    }
    compose(channel, &views, output).map_or_else(Into::into, |()| BppPaintStatus::Ok)
}

/// Query brush damage with a null output or apply to a straight RGBA buffer for that rectangle.
///
/// # Safety
/// `points` is readable for `point_count` elements. Non-null `output` is an initialized,
/// exclusive RGBA buffer containing `pixel_count` pixels and cannot overlap the points.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_paint_stroke(
    input: BppBrushInput,
    points: *const BppBrushPoint,
    point_count: usize,
    output: *mut f32,
    pixel_count: usize,
) -> BppPaintResult {
    let result = |status| BppPaintResult {
        status,
        rect: BppPaintRect::default(),
    };
    let Some(channel) = PbrChannel::from_index(input.channel) else {
        return result(BppPaintStatus::Value);
    };
    let Some(tile) = UdimTile::from_number(input.tile) else {
        return result(BppPaintStatus::Geometry);
    };
    if point_count == 0 || point_count > MAX_POINTS {
        return result(BppPaintStatus::Limit);
    }
    if points.is_null() || (output.is_null() && pixel_count != 0) {
        return result(BppPaintStatus::Buffer);
    }
    // SAFETY: The caller keeps point_count points readable for this call.
    let points = unsafe { core::slice::from_raw_parts(points, point_count) };
    let points = points
        .iter()
        .map(|p| Point {
            uv: [p.u, p.v],
            pressure: p.pressure,
        })
        .collect::<Vec<_>>();
    let resolution = TileResolution {
        width: input.width,
        height: input.height,
    };
    let brush = Brush {
        radius: input.radius,
        hardness: input.hardness,
        opacity: input.opacity,
        spacing: input.spacing,
    };
    let stroke = match Stroke::new(tile, resolution, brush, &points) {
        Ok(stroke) => stroke,
        Err(error) => return result(error.into()),
    };
    let Some(rect) = stroke.damage() else {
        return result(BppPaintStatus::NoChange);
    };
    let status = if output.is_null() {
        BppPaintStatus::Ok
    } else if rect.pixel_count(resolution) != Ok(pixel_count) {
        return result(BppPaintStatus::Buffer);
    } else {
        // SAFETY: The caller supplied an exclusive, initialized output of the validated length.
        let pixels =
            unsafe { core::slice::from_raw_parts_mut(output.cast::<Pixel>(), pixel_count) };
        match stroke.apply(channel, input.color, pixels) {
            Ok(true) => BppPaintStatus::Ok,
            Ok(false) => BppPaintStatus::NoChange,
            Err(error) => return result(error.into()),
        }
    };
    BppPaintResult {
        status,
        rect: BppPaintRect {
            x: rect.x,
            y: rect.y,
            width: rect.width,
            height: rect.height,
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mismatched_stroke_output_is_rejected_before_writing() {
        let input = BppBrushInput {
            tile: 1001,
            width: 16,
            height: 16,
            channel: 0,
            radius: 3.0,
            hardness: 1.0,
            opacity: 1.0,
            spacing: 0.5,
            color: [1.0; 4],
        };
        let point = BppBrushPoint {
            u: 0.5,
            v: 0.5,
            pressure: 1.0,
        };
        let mut pixel = [0.25; 4];
        // SAFETY: Both one-element buffers are valid and do not overlap.
        let result = unsafe { bpp_ffi_paint_stroke(input, &point, 1, pixel.as_mut_ptr(), 1) };
        assert_eq!(result.status, BppPaintStatus::Buffer);
        assert_eq!(pixel, [0.25; 4]);
    }
}
