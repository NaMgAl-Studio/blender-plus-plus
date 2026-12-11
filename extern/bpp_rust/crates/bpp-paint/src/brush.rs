use crate::layers::{Blend, finish, over};
use crate::{
    MAX_PIXEL_VISITS, MAX_POINTS, PaintError, PbrChannel, Pixel, Rect, TileResolution, UdimTile,
    unit, valid_pixel,
};

#[derive(Clone, Copy, Debug)]
pub struct Point {
    pub uv: [f32; 2],
    pub pressure: f32,
}

#[derive(Clone, Copy, Debug)]
pub struct Brush {
    pub radius: f32,
    pub hardness: f32,
    pub opacity: f32,
    pub spacing: f32,
}

#[derive(Clone, Copy, Debug)]
struct Dab {
    x: f32,
    y: f32,
    pressure: f32,
}

#[derive(Debug)]
pub struct Stroke {
    brush: Brush,
    dabs: Vec<Dab>,
    resolution: TileResolution,
    damage: Option<Rect>,
}

impl Stroke {
    pub fn new(
        tile: UdimTile,
        resolution: TileResolution,
        brush: Brush,
        points: &[Point],
    ) -> Result<Self, PaintError> {
        if tile.number().is_none() || !resolution.is_supported() {
            return Err(PaintError::Geometry);
        }
        if points.is_empty() || points.len() > MAX_POINTS {
            return Err(PaintError::Limit);
        }
        if !(0.5..=1024.0).contains(&brush.radius)
            || !unit(brush.hardness)
            || !unit(brush.opacity)
            || !(0.01..=1.0).contains(&brush.spacing)
            || points.iter().any(|p| {
                !(-1.0..=11.0).contains(&p.uv[0])
                    || !(-1.0..=101.0).contains(&p.uv[1])
                    || !unit(p.pressure)
            })
        {
            return Err(PaintError::Value);
        }
        let project = |p: Point| Dab {
            x: (p.uv[0] - f32::from(tile.u)) * resolution.width as f32,
            y: (p.uv[1] - f32::from(tile.v)) * resolution.height as f32,
            pressure: p.pressure,
        };
        let mut stroke = Self {
            brush,
            dabs: Vec::new(),
            resolution,
            damage: None,
        };
        let mut last = project(points[0]);
        stroke.push(last)?;
        let spacing = (brush.radius * brush.spacing).max(0.5);
        let mut samples = 1;
        for point in &points[1..] {
            let next = project(*point);
            let dx = next.x - last.x;
            let dy = next.y - last.y;
            let steps = (dx.hypot(dy) / spacing).ceil().max(1.0) as usize;
            samples += steps;
            if samples > MAX_POINTS {
                return Err(PaintError::Limit);
            }
            for i in 1..=steps {
                let t = i as f32 / steps as f32;
                stroke.push(Dab {
                    x: last.x + dx * t,
                    y: last.y + dy * t,
                    pressure: last.pressure + (next.pressure - last.pressure) * t,
                })?;
            }
            last = next;
        }
        if let Some(rect) = stroke.damage {
            rect.pixel_count(resolution)?;
        }
        Ok(stroke)
    }

    fn push(&mut self, dab: Dab) -> Result<(), PaintError> {
        if dab.pressure <= 0.0 || self.brush.opacity == 0.0 {
            return Ok(());
        }
        if let Some(rect) = bounds(dab, self.brush.radius, self.resolution) {
            if self.dabs.len() == MAX_POINTS {
                return Err(PaintError::Limit);
            }
            self.dabs.push(dab);
            self.damage = Some(self.damage.map_or(rect, |r| {
                let x = r.x.min(rect.x);
                let y = r.y.min(rect.y);
                Rect {
                    x,
                    y,
                    width: (r.x + r.width).max(rect.x + rect.width) - x,
                    height: (r.y + r.height).max(rect.y + rect.height) - y,
                }
            }));
        }
        Ok(())
    }

    pub fn damage(&self) -> Option<Rect> {
        self.damage
    }

    pub fn apply(
        &self,
        channel: PbrChannel,
        color: Pixel,
        pixels: &mut [Pixel],
    ) -> Result<bool, PaintError> {
        self.apply_stencil(channel, color, pixels, None)
    }

    pub fn apply_stencil(
        &self,
        channel: PbrChannel,
        color: Pixel,
        pixels: &mut [Pixel],
        stencil: Option<&[Pixel]>,
    ) -> Result<bool, PaintError> {
        let Some(rect) = self.damage else {
            return Ok(false);
        };
        let len = rect.pixel_count(self.resolution)?;
        if pixels.len() != len || stencil.is_some_and(|mask| mask.len() != len) {
            return Err(PaintError::Buffer);
        }
        if !valid_pixel(color)
            || !pixels.iter().copied().all(valid_pixel)
            || stencil.is_some_and(|mask| mask.iter().any(|p| !unit(p[0])))
        {
            return Err(PaintError::Value);
        }
        let mut coverage = vec![0.0_f32; len];
        let mut visits = 0;
        let radius = self.brush.radius;
        for &dab in &self.dabs {
            let Some(area) = bounds(dab, radius, self.resolution) else {
                continue;
            };
            visits += area.width as usize * area.height as usize;
            if visits > MAX_PIXEL_VISITS {
                return Err(PaintError::Limit);
            }
            for y in area.y..area.y + area.height {
                for x in area.x..area.x + area.width {
                    let distance = (x as f32 + 0.5 - dab.x).hypot(y as f32 + 0.5 - dab.y) / radius;
                    if distance > 1.0 {
                        continue;
                    }
                    let falloff = if distance <= self.brush.hardness {
                        1.0
                    } else {
                        (1.0 - distance) / (1.0 - self.brush.hardness)
                    };
                    let i = ((y - rect.y) * rect.width + x - rect.x) as usize;
                    coverage[i] = coverage[i].max(falloff * dab.pressure * self.brush.opacity);
                }
            }
        }
        let mut changed = false;
        for (i, (pixel, amount)) in pixels.iter_mut().zip(coverage).enumerate() {
            let amount = amount * stencil.map_or(1.0, |mask| mask[i][0]);
            if amount * color[3] > 0.0 {
                let mut painted = *pixel;
                over(&mut painted, color, amount, Blend::Over);
                painted = finish(channel, painted);
                changed |= *pixel != painted;
                *pixel = painted;
            }
        }
        Ok(changed)
    }
}

fn bounds(dab: Dab, radius: f32, size: TileResolution) -> Option<Rect> {
    let x = ((dab.x - radius).floor() as u32).min(size.width);
    let y = ((dab.y - radius).floor() as u32).min(size.height);
    let end_x = ((dab.x + radius).ceil() as u32).min(size.width);
    let end_y = ((dab.y + radius).ceil() as u32).min(size.height);
    (end_x > x && end_y > y).then_some(Rect {
        x,
        y,
        width: end_x - x,
        height: end_y - y,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pressure_and_falloff_match_across_an_8k_udim_seam() {
        let size = TileResolution {
            width: 8192,
            height: 8192,
        };
        let path = [Point {
            uv: [1.0, 0.5],
            pressure: 0.5,
        }];
        let brush = Brush {
            radius: 3.0,
            hardness: 0.4,
            opacity: 1.0,
            spacing: 0.5,
        };
        let mut edges = Vec::new();
        for u in 0..2 {
            let stroke = Stroke::new(UdimTile { u, v: 0 }, size, brush, &path).unwrap();
            let rect = stroke.damage().unwrap();
            assert_eq!((rect.width, rect.height), (3, 6));
            let mut pixels = vec![[0.0; 4]; rect.pixel_count(size).unwrap()];
            assert!(
                stroke
                    .apply(PbrChannel::BaseColor, [1.0, 0.0, 0.0, 1.0], &mut pixels)
                    .unwrap()
            );
            let x = if u == 0 { rect.width - 1 } else { 0 };
            edges.push(pixels[(3 * rect.width + x) as usize]);
        }
        assert_eq!(edges, vec![[1.0, 0.0, 0.0, 0.5]; 2]);
    }

    #[test]
    fn spaced_dabs_cover_a_segment_and_leave_outside_pixels_alone() {
        let size = TileResolution {
            width: 32,
            height: 32,
        };
        let path = [
            Point {
                uv: [0.25, 0.5],
                pressure: 1.0,
            },
            Point {
                uv: [0.75, 0.5],
                pressure: 1.0,
            },
        ];
        let brush = Brush {
            radius: 3.0,
            hardness: 1.0,
            opacity: 0.75,
            spacing: 0.5,
        };
        let stroke = Stroke::new(UdimTile { u: 0, v: 0 }, size, brush, &path).unwrap();
        let rect = stroke.damage().unwrap();
        let mut pixels = vec![[0.0; 4]; rect.pixel_count(size).unwrap()];
        stroke
            .apply(PbrChannel::Roughness, [0.6, 0.0, 0.0, 1.0], &mut pixels)
            .unwrap();
        assert_eq!(pixels[0], [0.0; 4]);
        for x in 8..24 {
            let p = pixels[((16 - rect.y) * rect.width + x - rect.x) as usize];
            assert_eq!(p[3], 0.75);
            assert!((p[2] - 0.6).abs() < 1e-6);
        }
    }
}
