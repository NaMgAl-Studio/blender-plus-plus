use bpp_paint::{
    BakeMap, BakeMesh, BakeTriangle, BakeVertex, Blend, Brush, Generator, Layer,
    MAX_BAKE_TRIANGLES, MAX_LAYERS, MAX_POINTS, MAX_REGION_PIXELS, Mask, MaskEffect, Material,
    PaintError, Patch, PbrChannel, Pixel, Pixels, Point, Rect, StackItem, Stroke, TileResolution,
    UdimTile, compose, compose_stack, generate_mask, generate_material,
};
use bpp_paint::{MAX_SELECTION_POINTS, rasterize_selection};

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
pub struct BppPaintStackItem {
    /// 0 = layer, 1 = begin folder, 2 = end folder.
    pub kind: u32,
    /// For a folder, blend 4 means Pass.
    pub layer: BppPaintLayer,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppPaintPatch {
    pub tile: u32,
    pub width: u32,
    pub height: u32,
    pub rect: BppPaintRect,
}

impl BppPaintPatch {
    fn patch(self) -> Result<Patch, BppPaintStatus> {
        let tile = UdimTile::from_number(self.tile).ok_or(BppPaintStatus::Geometry)?;
        Ok(Patch {
            tile,
            resolution: TileResolution {
                width: self.width,
                height: self.height,
            },
            rect: Rect {
                x: self.rect.x,
                y: self.rect.y,
                width: self.rect.width,
                height: self.rect.height,
            },
        })
    }
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppPaintEffect {
    pub generator: u32,
    pub amount: f32,
    pub map: *const f32,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppPaintUv {
    pub uv: [f32; 2],
}

/// # Safety
/// `points` and `lengths` are readable for their given counts. `output` is an initialized
/// exclusive RGBA array of `length` pixels, disjoint from the inputs.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_paint_select(
    patch: BppPaintPatch,
    points: *const BppPaintUv,
    point_count: usize,
    lengths: *const u32,
    contour_count: usize,
    output: *mut f32,
    length: usize,
) -> BppPaintStatus {
    if points.is_null()
        || lengths.is_null()
        || point_count == 0
        || point_count > MAX_SELECTION_POINTS
        || contour_count == 0
        || contour_count > point_count / 3
    {
        return BppPaintStatus::Buffer;
    }
    // SAFETY: The caller provides both readable input arrays. BppPaintUv has one packed [f32; 2].
    let (points, lengths) = unsafe {
        (
            core::slice::from_raw_parts(points.cast::<[f32; 2]>(), point_count),
            core::slice::from_raw_parts(lengths, contour_count),
        )
    };
    let mut contours = Vec::with_capacity(contour_count);
    let mut next = 0;
    for &len in lengths {
        let end = next + len as usize;
        let Some(contour) = points.get(next..end) else {
            return BppPaintStatus::Geometry;
        };
        contours.push(contour);
        next = end;
    }
    if next != point_count {
        return BppPaintStatus::Geometry;
    }
    // SAFETY: The output is exclusive and disjoint from all contour data.
    unsafe {
        render_patch(patch, output, length, |patch, out| {
            rasterize_selection(patch, &contours, out)
        })
    }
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
        // SAFETY: The inputs contain pixel_count pixels per nonnull image and mask.
        let Some(layer) = (unsafe { layer_view(layer, pixel_count) }) else {
            return BppPaintStatus::Value;
        };
        views.push(layer);
    }
    compose(channel, &views, output).map_or_else(Into::into, |()| BppPaintStatus::Ok)
}

unsafe fn pixel_view<'a>(data: *const f32, length: usize) -> Option<&'a [Pixel]> {
    if data.is_null() {
        None
    } else {
        // SAFETY: The caller keeps length pixels readable for the duration of the view.
        Some(unsafe { core::slice::from_raw_parts(data.cast(), length) })
    }
}

unsafe fn layer_view(input: &BppPaintLayer, length: usize) -> Option<Layer<'_>> {
    let blend = Blend::from_index(input.blend)?;
    // SAFETY: Both nonnull views contain length pixels.
    let (image, mask) = unsafe {
        (
            pixel_view(input.image, length),
            pixel_view(input.mask, length),
        )
    };
    Some(Layer {
        pixels: image.map_or(Pixels::Fill(input.fill), Pixels::Image),
        mask: mask.map_or(Mask::All, Mask::Image),
        opacity: input.opacity,
        blend,
    })
}

/// Compose a balanced, bottom-to-top tree of RGBA layers and folder markers.
///
/// # Safety
/// The inputs and output have the same requirements as in `bpp_ffi_paint_compose`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_paint_compose_stack(
    channel: u32,
    stack: *const BppPaintStackItem,
    count: usize,
    output: *mut f32,
    length: usize,
) -> BppPaintStatus {
    let Some(channel) = PbrChannel::from_index(channel) else {
        return BppPaintStatus::Value;
    };
    if count == 0 || count > 2 * MAX_LAYERS || length == 0 || length > MAX_REGION_PIXELS {
        return BppPaintStatus::Limit;
    }
    if stack.is_null() || output.is_null() {
        return BppPaintStatus::Buffer;
    }
    // SAFETY: The input records and exclusive output have the checked lengths.
    let (stack, output) = unsafe {
        (
            core::slice::from_raw_parts(stack, count),
            core::slice::from_raw_parts_mut(output.cast::<Pixel>(), length),
        )
    };
    let mut views = Vec::with_capacity(count);
    for entry in stack {
        let input = &entry.layer;
        views.push(match entry.kind {
            0 => {
                // SAFETY: The caller provides length pixels for each nonnull input.
                let Some(layer) = (unsafe { layer_view(input, length) }) else {
                    return BppPaintStatus::Value;
                };
                StackItem::Layer(layer)
            }
            1 => {
                let blend = Blend::from_index(input.blend);
                if blend.is_none() && input.blend != 4 {
                    return BppPaintStatus::Value;
                }
                // SAFETY: The caller provides length pixels for a nonnull mask.
                let mask = unsafe { pixel_view(input.mask, length) }.map_or(Mask::All, Mask::Image);
                StackItem::Begin {
                    mask,
                    opacity: input.opacity,
                    blend,
                }
            }
            2 => StackItem::End,
            _ => return BppPaintStatus::Value,
        });
    }
    compose_stack(channel, &views, output).map_or_else(Into::into, |()| BppPaintStatus::Ok)
}

unsafe fn render_patch(
    patch: BppPaintPatch,
    output: *mut f32,
    length: usize,
    draw: impl FnOnce(Patch, &mut [Pixel]) -> Result<(), PaintError>,
) -> BppPaintStatus {
    if output.is_null() || length == 0 || length > MAX_REGION_PIXELS {
        return BppPaintStatus::Buffer;
    }
    let patch = match patch.patch() {
        Ok(patch) => patch,
        Err(status) => return status,
    };
    // SAFETY: The caller owns an initialized, exclusive output of length RGBA pixels.
    let output = unsafe { core::slice::from_raw_parts_mut(output.cast::<Pixel>(), length) };
    draw(patch, output).map_or_else(Into::into, |()| BppPaintStatus::Ok)
}

/// Generate one paint material channel for a UDIM rectangle.
///
/// # Safety
/// `output` is initialized, exclusive and readable/writable for `length` aligned RGBA pixels.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_paint_generate_material(
    patch: BppPaintPatch,
    material: u32,
    channel: u32,
    seed: u32,
    output: *mut f32,
    length: usize,
) -> BppPaintStatus {
    let (Some(material), Some(channel)) = (
        Material::from_index(material),
        PbrChannel::from_index(channel),
    ) else {
        return BppPaintStatus::Value;
    };
    // SAFETY: The caller supplies the checked exclusive output.
    unsafe {
        render_patch(patch, output, length, |patch, output| {
            generate_material(patch, material, channel, seed, output)
        })
    }
}

/// Generate one Non-Color mask from ordered fill, invert and mesh-map effects.
///
/// # Safety
/// `effects` is readable for `count` aligned entries. Each nonnull map has `length` pixels.
/// `output` is exclusive and initialized for `length` RGBA pixels and cannot overlap an input.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_paint_generate_mask(
    patch: BppPaintPatch,
    effects: *const BppPaintEffect,
    count: usize,
    seed: u32,
    output: *mut f32,
    length: usize,
) -> BppPaintStatus {
    if effects.is_null() || count == 0 || count > 16 || length == 0 || length > MAX_REGION_PIXELS {
        return BppPaintStatus::Buffer;
    }
    // SAFETY: The caller supplies count effects with readable data.
    let effects = unsafe { core::slice::from_raw_parts(effects, count) };
    let mut stack = Vec::with_capacity(count);
    for effect in effects {
        let Some(generator) = Generator::from_index(effect.generator) else {
            return BppPaintStatus::Value;
        };
        stack.push(MaskEffect {
            generator,
            amount: effect.amount,
            // SAFETY: A nonnull map is readable for length pixels.
            map: unsafe { pixel_view(effect.map, length) },
        });
    }
    // SAFETY: The caller provides the exclusive output disjoint from all maps.
    unsafe {
        render_patch(patch, output, length, |patch, out| {
            generate_mask(patch, &stack, seed, out)
        })
    }
}

/// Render a square sRGB material swatch.
///
/// # Safety
/// `output` is initialized and writable for `size * size` exclusive, aligned RGBA pixels.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_paint_preview(
    material: u32,
    size: u32,
    seed: u32,
    output: *mut f32,
) -> BppPaintStatus {
    let Some(material) = Material::from_index(material) else {
        return BppPaintStatus::Value;
    };
    if output.is_null() || !(8..=256).contains(&size) {
        return BppPaintStatus::Buffer;
    }
    // SAFETY: The caller supplies exclusive initialized pixels for the validated dimensions.
    let output =
        unsafe { core::slice::from_raw_parts_mut(output.cast::<Pixel>(), (size * size) as usize) };
    material
        .preview(size, seed, output)
        .map_or_else(Into::into, |()| BppPaintStatus::Ok)
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppBakeVertex {
    pub position: [f32; 3],
    pub normal: [f32; 3],
    pub uv: [f32; 2],
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct BppBakeTriangle {
    pub corners: [BppBakeVertex; 3],
    pub material: u32,
}

#[derive(Debug)]
pub struct BppBakeMesh(BakeMesh);

/// Build an immutable mesh snapshot for baking.
///
/// # Safety
/// `triangles` points to `count` readable aligned triangles. `output` is a separate writable pointer.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_paint_bake_open(
    triangles: *const BppBakeTriangle,
    count: usize,
    output: *mut *mut BppBakeMesh,
) -> BppPaintStatus {
    // SAFETY: The out parameter is aligned and exclusive.
    let Some(output) = (unsafe { output.as_mut() }) else {
        return BppPaintStatus::Buffer;
    };
    *output = core::ptr::null_mut();
    if triangles.is_null() || count == 0 || count > MAX_BAKE_TRIANGLES {
        return BppPaintStatus::Limit;
    }
    // SAFETY: The caller provides count aligned records.
    let triangles = unsafe { core::slice::from_raw_parts(triangles, count) };
    let triangles = triangles
        .iter()
        .map(|triangle| BakeTriangle {
            corners: triangle.corners.map(|v| BakeVertex {
                position: v.position,
                normal: v.normal,
                uv: v.uv,
            }),
            material: triangle.material,
        })
        .collect::<Vec<_>>();
    match BakeMesh::new(&triangles) {
        Ok(mesh) => {
            *output = Box::into_raw(Box::new(BppBakeMesh(mesh)));
            BppPaintStatus::Ok
        }
        Err(error) => error.into(),
    }
}

/// # Safety
/// `mesh` is null or the live snapshot returned by `bpp_ffi_paint_bake_open`, closed only once.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_paint_bake_close(mesh: *mut BppBakeMesh) {
    if !mesh.is_null() {
        // SAFETY: The snapshot was allocated by this module and is uniquely owned here.
        drop(unsafe { Box::from_raw(mesh) });
    }
}

/// # Safety
/// `mesh` is a live mesh snapshot and `output` is initialized, exclusive and aligned for `length` pixels.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_paint_bake_render(
    mesh: *const BppBakeMesh,
    map: u32,
    patch: BppPaintPatch,
    output: *mut f32,
    length: usize,
) -> BppPaintStatus {
    // SAFETY: The caller keeps the snapshot alive and immutable during the render.
    let (Some(mesh), Some(map)) = (unsafe { mesh.as_ref() }, BakeMap::from_index(map)) else {
        return BppPaintStatus::Value;
    };
    // SAFETY: Caller owns an exclusive initialized buffer of length pixels.
    unsafe {
        render_patch(patch, output, length, |patch, out| {
            mesh.0.render(patch, map, out)
        })
    }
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
    // SAFETY: The original entry point supplies the same views without a stencil.
    unsafe {
        bpp_ffi_paint_stroke_stencil(
            input,
            points,
            point_count,
            output,
            pixel_count,
            core::ptr::null(),
        )
    }
}

/// Paint through an optional Non-Color stencil (the red component is coverage).
///
/// # Safety
/// The inputs satisfy `bpp_ffi_paint_stroke`. If nonnull, `stencil` is disjoint from `output`
/// and has `pixel_count` readable RGBA pixels at the reported damage rectangle.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_paint_stroke_stencil(
    input: BppBrushInput,
    points: *const BppBrushPoint,
    point_count: usize,
    output: *mut f32,
    pixel_count: usize,
    stencil: *const f32,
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
        // SAFETY: The optional stencil contains readable pixels disjoint from the output.
        let stencil = unsafe { pixel_view(stencil, pixel_count) };
        match stroke.apply_stencil(channel, input.color, pixels, stencil) {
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
