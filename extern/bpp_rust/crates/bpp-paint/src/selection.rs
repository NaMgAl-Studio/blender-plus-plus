use crate::{MAX_PIXEL_VISITS, PaintError, Patch, Pixel, recipes::scalar};

pub const MAX_SELECTION_POINTS: usize = 65_536;

/// Rasterize the union of even-odd UV contours, including contours that cross UDIM seams.
pub fn rasterize_selection(
    patch: Patch,
    contours: &[&[[f32; 2]]],
    output: &mut [Pixel],
) -> Result<(), PaintError> {
    patch.check(output.len())?;
    if contours.is_empty()
        || contours.len() > MAX_SELECTION_POINTS / 3
        || contours.iter().map(|c| c.len()).sum::<usize>() > MAX_SELECTION_POINTS
    {
        return Err(PaintError::Limit);
    }
    if contours.iter().any(|contour| {
        contour.len() < 3
            || contour
                .iter()
                .flatten()
                .any(|v| !(-1024.0..=1024.0).contains(v))
    }) {
        return Err(PaintError::Geometry);
    }
    output.fill(scalar(0.0));
    let [u, v] = [f32::from(patch.tile.u), f32::from(patch.tile.v)];
    let width = patch.resolution.width as f32;
    let height = patch.resolution.height as f32;
    let rect = patch.rect;
    let mut budget = MAX_PIXEL_VISITS;
    let mut crossings = Vec::new();
    for contour in contours {
        let [lo, hi] = contour
            .iter()
            .fold([f32::INFINITY, f32::NEG_INFINITY], |[lo, hi], p| {
                [lo.min(p[1]), hi.max(p[1])]
            });
        let start = (((lo - v) * height - 0.5).ceil() as u32).max(rect.y);
        let stop = (((hi - v) * height - 0.5).ceil() as u32).min(rect.y + rect.height);
        for y in start..stop {
            budget = budget.checked_sub(contour.len()).ok_or(PaintError::Limit)?;
            let ypos = v + (y as f32 + 0.5) / height;
            crossings.clear();
            for (&a, &b) in contour.iter().zip(contour.iter().cycle().skip(1)) {
                if (a[1] > ypos) != (b[1] > ypos) {
                    crossings.push(a[0] + (ypos - a[1]) / (b[1] - a[1]) * (b[0] - a[0]));
                }
            }
            crossings.sort_unstable_by(f32::total_cmp);
            for pair in crossings.as_chunks::<2>().0 {
                let left = (((pair[0] - u) * width - 0.5).ceil() as u32).max(rect.x);
                let right = (((pair[1] - u) * width - 0.5).ceil() as u32).min(rect.x + rect.width);
                if right > left {
                    let row = (y - rect.y) * rect.width;
                    output[(row + left - rect.x) as usize..(row + right - rect.x) as usize]
                        .fill(scalar(1.0));
                }
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Rect, TileResolution, UdimTile};

    #[test]
    fn concave_contour_crosses_udims_without_selecting_its_notch() {
        let points = [[0.5, 0.0], [1.5, 0.0], [1.5, 1.0], [1.0, 0.5], [0.5, 1.0]];
        for u in 0..=1 {
            let patch = Patch {
                tile: UdimTile { u, v: 0 },
                resolution: TileResolution {
                    width: 8,
                    height: 8,
                },
                rect: Rect {
                    x: 0,
                    y: 0,
                    width: 8,
                    height: 8,
                },
            };
            let mut pixels = [[0.0; 4]; 64];
            rasterize_selection(patch, &[&points], &mut pixels).unwrap();
            let x = if u == 0 { 7 } else { 0 };
            assert_eq!(pixels[x], scalar(1.0));
            assert_eq!(pixels[7 * 8 + x], scalar(0.0));
        }
    }
}
