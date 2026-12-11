//! Frame-space cubic handles matching Blender F-Curve segment evaluation.

pub type Point = [f32; 2];

#[derive(Clone, Copy, Debug)]
pub struct Cubic([Point; 4]);

impl Cubic {
    pub fn new(start: Point, mut right: Point, mut left: Point, end: Point) -> Option<Self> {
        let span = end[0] - start[0];
        if span <= 0.0
            || ![start, right, left, end]
                .iter()
                .flatten()
                .all(|x| x.is_finite())
        {
            return None;
        }
        for (key, handle) in [(start, &mut right), (end, &mut left)] {
            let dx = (handle[0] - key[0]).abs();
            if dx > span {
                let scale = span / dx;
                *handle = [
                    key[0] + (handle[0] - key[0]) * scale,
                    key[1] + (handle[1] - key[1]) * scale,
                ];
            }
        }
        Some(Self([start, right, left, end]))
    }

    /// Cubic position and local value change per frame at Bézier parameter `t`.
    pub fn sample(self, t: f32) -> (Point, Option<f32>) {
        let [a, b, c, d] = self.0;
        let q = 1.0 - t;
        let position = |i: usize| {
            a[i] * q.powi(3) + 3.0 * b[i] * q * q * t + 3.0 * c[i] * q * t * t + d[i] * t.powi(3)
        };
        let tangent =
            |i: usize| (b[i] - a[i]) * q * q + 2.0 * (c[i] - b[i]) * q * t + (d[i] - c[i]) * t * t;
        let dx = tangent(0);
        let slope = (dx > f32::EPSILON)
            .then(|| tangent(1) / dx)
            .filter(|x| x.is_finite());
        ([position(0), position(1)], slope)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn velocity_uses_time_derivative_and_native_handle_clamping() {
        let cubic = Cubic::new([2.0, 7.0], [9.0, 21.0], [4.0, 7.0], [5.0, 13.0]).unwrap();
        assert_eq!(cubic.sample(0.0), ([2.0, 7.0], Some(2.0)));
        assert_eq!(cubic.sample(1.0), ([5.0, 13.0], Some(6.0)));
        let (point, rate) = cubic.sample(0.5);
        assert!((point[0] - 4.25).abs() < 1e-6 && rate.unwrap().abs() < 1e-6);
    }
}
