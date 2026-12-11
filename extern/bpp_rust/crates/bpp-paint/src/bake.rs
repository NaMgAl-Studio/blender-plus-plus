use crate::recipes::{hash, scalar};
use crate::{MAX_PIXEL_VISITS, PaintError, Patch, Pixel};

pub const MAX_BAKE_TRIANGLES: usize = 262_144;
const RAY_BUDGET: usize = 4 * MAX_PIXEL_VISITS;

type Vec3 = [f32; 3];

#[derive(Clone, Copy, Debug)]
pub struct BakeVertex {
    pub position: Vec3,
    pub normal: Vec3,
    pub uv: [f32; 2],
}

#[derive(Clone, Copy, Debug)]
pub struct BakeTriangle {
    pub corners: [BakeVertex; 3],
    pub material: u32,
}

#[derive(Clone, Copy, Debug)]
pub enum BakeMap {
    Normal,
    WorldNormal,
    Id,
    AmbientOcclusion,
    Curvature,
    Position,
    Thickness,
}

impl BakeMap {
    pub fn from_index(index: u32) -> Option<Self> {
        [
            Self::Normal,
            Self::WorldNormal,
            Self::Id,
            Self::AmbientOcclusion,
            Self::Curvature,
            Self::Position,
            Self::Thickness,
        ]
        .get(index as usize)
        .copied()
    }
}

#[derive(Clone, Copy, Debug)]
struct Bounds {
    min: Vec3,
    max: Vec3,
}

impl Bounds {
    fn empty() -> Self {
        Self {
            min: [f32::INFINITY; 3],
            max: [f32::NEG_INFINITY; 3],
        }
    }

    fn include(self, point: Vec3) -> Self {
        Self {
            min: std::array::from_fn(|i| self.min[i].min(point[i])),
            max: std::array::from_fn(|i| self.max[i].max(point[i])),
        }
    }

    fn union(self, other: Self) -> Self {
        self.include(other.min).include(other.max)
    }

    fn intersects(self, origin: Vec3, direction: Vec3, max_distance: f32) -> bool {
        let (mut near, mut far) = (0.0_f32, max_distance);
        for i in 0..3 {
            if direction[i].abs() < 1e-9 {
                if origin[i] < self.min[i] || origin[i] > self.max[i] {
                    return false;
                }
                continue;
            }
            let a = (self.min[i] - origin[i]) / direction[i];
            let b = (self.max[i] - origin[i]) / direction[i];
            near = near.max(a.min(b));
            far = far.min(a.max(b));
            if near > far {
                return false;
            }
        }
        true
    }
}

#[derive(Debug)]
enum Node {
    Leaf(Bounds, usize, usize),
    Branch(Bounds, Box<[Node; 2]>),
}

impl Node {
    fn build(boxes: &[Bounds], order: &mut [usize], offset: usize) -> Self {
        let bounds = order
            .iter()
            .fold(Bounds::empty(), |b, &i| b.union(boxes[i]));
        if order.len() <= 8 {
            return Self::Leaf(bounds, offset, order.len());
        }
        let extent = sub(bounds.max, bounds.min);
        let axis = if extent[0] >= extent[1].max(extent[2]) {
            0
        } else if extent[1] >= extent[2] {
            1
        } else {
            2
        };
        let center = |i: usize| boxes[i].min[axis] + boxes[i].max[axis];
        let middle = order.len() / 2;
        order.select_nth_unstable_by(middle, |&a, &b| center(a).total_cmp(&center(b)));
        let (left, right) = order.split_at_mut(middle);
        Self::Branch(
            bounds,
            Box::new([
                Self::build(boxes, left, offset),
                Self::build(boxes, right, offset + middle),
            ]),
        )
    }
}

#[derive(Debug)]
pub struct BakeMesh {
    triangles: Vec<BakeTriangle>,
    root: Node,
    order: Vec<usize>,
    bounds: Bounds,
    scale: f32,
}

impl BakeMesh {
    /// Owns a bounded immutable job snapshot, never pointers to Blender's mesh.
    pub fn new(triangles: &[BakeTriangle]) -> Result<Self, PaintError> {
        if triangles.is_empty() || triangles.len() > MAX_BAKE_TRIANGLES {
            return Err(PaintError::Limit);
        }
        let mut boxes = Vec::with_capacity(triangles.len());
        let mut bounds = Bounds::empty();
        for triangle in triangles {
            let mut local = Bounds::empty();
            for v in triangle.corners {
                if v.position.iter().any(|x| !(-1e9..=1e9).contains(x))
                    || v.normal.iter().any(|x| !(-1.001..=1.001).contains(x))
                    || v.uv.iter().any(|x| !(-1024.0..=1024.0).contains(x))
                {
                    return Err(PaintError::Value);
                }
                local = local.include(v.position);
            }
            boxes.push(local);
            bounds = bounds.union(local);
        }
        let extent = sub(bounds.max, bounds.min);
        let scale = dot(extent, extent).sqrt();
        if scale < 1e-9 {
            return Err(PaintError::Geometry);
        }
        let mut order = (0..triangles.len()).collect::<Vec<_>>();
        let root = Node::build(&boxes, &mut order, 0);
        Ok(Self {
            triangles: triangles.to_vec(),
            root,
            order,
            bounds,
            scale,
        })
    }

    pub fn render(
        &self,
        patch: Patch,
        map: BakeMap,
        output: &mut [Pixel],
    ) -> Result<(), PaintError> {
        patch.check(output.len())?;
        output.fill([0.0; 4]);
        let rect = patch.rect;
        let size = patch.resolution;
        let mut visits = MAX_PIXEL_VISITS;
        let mut rays = RAY_BUDGET;
        for (id, triangle) in self.triangles.iter().enumerate() {
            let [a, b, c] = triangle.corners;
            let local = |uv: [f32; 2]| {
                [
                    (uv[0] - f32::from(patch.tile.u)) * size.width as f32,
                    (uv[1] - f32::from(patch.tile.v)) * size.height as f32,
                ]
            };
            let [p, q, r] = [local(a.uv), local(b.uv), local(c.uv)];
            let pq = [q[0] - p[0], q[1] - p[1]];
            let pr = [r[0] - p[0], r[1] - p[1]];
            let det = det2(pq, pr);
            let e1 = sub(b.position, a.position);
            let e2 = sub(c.position, a.position);
            let Some(face) = normalize(cross(e1, e2)) else {
                continue;
            };
            if det.abs() < 1e-12 {
                continue;
            }
            let pos_u = scaled(sub(scaled(e1, pr[1]), scaled(e2, pq[1])), det.recip());
            let pos_v = scaled(sub(scaled(e2, pq[0]), scaled(e1, pr[0])), det.recip());
            let min = |i: usize| p[i].min(q[i]).min(r[i]).floor() as u32;
            let max = |i: usize| p[i].max(q[i]).max(r[i]).ceil() as u32;
            let x = min(0).max(rect.x)..max(0).min(rect.x + rect.width);
            let y = min(1).max(rect.y)..max(1).min(rect.y + rect.height);
            let work = x.len() * y.len();
            if work == 0 {
                continue;
            }
            visits = visits.checked_sub(work).ok_or(PaintError::Limit)?;
            let interpolate =
                |a: Vec3, b, c, [w, u, v]: Vec3| add(add(scaled(a, w), scaled(b, u)), scaled(c, v));
            for y in y {
                for x in x.clone() {
                    let i = ((y - rect.y) * rect.width + x - rect.x) as usize;
                    if output[i][3] != 0.0 {
                        continue;
                    }
                    let d = [x as f32 + 0.5 - p[0], y as f32 + 0.5 - p[1]];
                    let u = det2(d, pr) / det;
                    let v = det2(pq, d) / det;
                    let w = 1.0 - u - v;
                    if u.min(v).min(w) < -1e-6 {
                        continue;
                    }
                    let coords = [w, u, v];
                    let n = normalize(interpolate(a.normal, b.normal, c.normal, coords))
                        .unwrap_or(face);
                    let position = interpolate(a.position, b.position, c.position, coords);
                    output[i] = match map {
                        BakeMap::Normal => {
                            let (t, b) = basis(face, pos_u);
                            let sign = if dot(b, pos_v) < 0.0 { -1.0 } else { 1.0 };
                            encode_normal([dot(n, t), sign * dot(n, b), dot(n, face)])
                        }
                        BakeMap::WorldNormal => encode_normal(n),
                        BakeMap::Id => {
                            let bits = hash(triangle.material as i32, 917, 4);
                            let component =
                                |ix: u32| 0.2 + 0.8 * ((bits >> ix) & 255) as f32 / 255.0;
                            [component(0), component(8), component(16), 1.0]
                        }
                        BakeMap::Position => {
                            let extent = sub(self.bounds.max, self.bounds.min);
                            let [x, y, z] = std::array::from_fn(|i| {
                                if extent[i] > 1e-9 {
                                    ((position[i] - self.bounds.min[i]) / extent[i]).clamp(0.0, 1.0)
                                } else {
                                    0.5
                                }
                            });
                            [x, y, z, 1.0]
                        }
                        BakeMap::Curvature => {
                            let slope = |edge, na, nb| dot(sub(nb, na), edge) / dot(edge, edge);
                            let k = (slope(e1, a.normal, b.normal) + slope(e2, a.normal, c.normal))
                                * self.scale
                                * 0.25;
                            scalar(0.5 + 0.5 * k.tanh())
                        }
                        BakeMap::AmbientOcclusion => {
                            let (t, b) = basis(n, pos_u);
                            let epsilon = self.scale * 1e-5;
                            let mut clear = 0;
                            for sample in 0..8 {
                                let height = ((sample as f32 + 0.5) / 8.0).sqrt();
                                let radius = (1.0 - height * height).sqrt();
                                let (sin, cos) = (sample as f32 * 2.399_963_1).sin_cos();
                                let direction = add(
                                    scaled(n, height),
                                    add(scaled(t, cos * radius), scaled(b, sin * radius)),
                                );
                                if dot(direction, face) > 0.0
                                    && self
                                        .distance(
                                            add(position, scaled(face, epsilon)),
                                            direction,
                                            id,
                                            self.scale * 0.25,
                                            &mut rays,
                                        )?
                                        .is_none()
                                {
                                    clear += 1;
                                }
                            }
                            scalar(clear as f32 / 8.0)
                        }
                        BakeMap::Thickness => {
                            let distance = self.distance(
                                add(position, scaled(face, -self.scale * 1e-5)),
                                scaled(face, -1.0),
                                id,
                                self.scale,
                                &mut rays,
                            )?;
                            scalar(distance.map_or(0.0, |d| d / self.scale))
                        }
                    };
                }
            }
        }
        if output.iter().all(|p| p[3] == 0.0) {
            return Err(PaintError::Geometry);
        }
        Ok(())
    }

    fn distance(
        &self,
        origin: Vec3,
        direction: Vec3,
        skip: usize,
        max_distance: f32,
        budget: &mut usize,
    ) -> Result<Option<f32>, PaintError> {
        let mut stack = [&self.root; 32];
        let mut count = 1;
        let mut closest = max_distance;
        while count != 0 {
            count -= 1;
            *budget = budget.checked_sub(1).ok_or(PaintError::Limit)?;
            match stack[count] {
                Node::Leaf(bounds, start, length)
                    if bounds.intersects(origin, direction, closest) =>
                {
                    *budget = budget.checked_sub(*length).ok_or(PaintError::Limit)?;
                    for &i in &self.order[*start..*start + *length] {
                        if i != skip
                            && let Some(d) = ray_triangle(origin, direction, self.triangles[i])
                        {
                            closest = closest.min(d);
                        }
                    }
                }
                Node::Branch(bounds, children) if bounds.intersects(origin, direction, closest) => {
                    stack[count] = &children[0];
                    stack[count + 1] = &children[1];
                    count += 2;
                }
                _ => {}
            }
        }
        Ok((closest < max_distance).then_some(closest))
    }
}

fn det2(a: [f32; 2], b: [f32; 2]) -> f32 {
    a[0] * b[1] - a[1] * b[0]
}

fn add(a: Vec3, b: Vec3) -> Vec3 {
    std::array::from_fn(|i| a[i] + b[i])
}

fn sub(a: Vec3, b: Vec3) -> Vec3 {
    std::array::from_fn(|i| a[i] - b[i])
}

fn scaled(v: Vec3, scale: f32) -> Vec3 {
    v.map(|x| x * scale)
}

fn dot(a: Vec3, b: Vec3) -> f32 {
    a.into_iter().zip(b).map(|(x, y)| x * y).sum()
}

fn cross(a: Vec3, b: Vec3) -> Vec3 {
    std::array::from_fn(|i| a[(i + 1) % 3] * b[(i + 2) % 3] - a[(i + 2) % 3] * b[(i + 1) % 3])
}

fn normalize(v: Vec3) -> Option<Vec3> {
    let d = dot(v, v).sqrt();
    (d > 1e-18 && d.is_finite()).then(|| scaled(v, d.recip()))
}

fn basis(normal: Vec3, preferred: Vec3) -> (Vec3, Vec3) {
    let u = sub(preferred, scaled(normal, dot(normal, preferred)));
    let tangent = normalize(u).unwrap_or_else(|| {
        let axis = if normal[0].abs() < 0.8 {
            [1.0, 0.0, 0.0]
        } else {
            [0.0, 1.0, 0.0]
        };
        let v = cross(axis, normal);
        scaled(v, dot(v, v).sqrt().recip())
    });
    (tangent, cross(normal, tangent))
}

fn encode_normal([x, y, z]: Vec3) -> Pixel {
    [0.5 + 0.5 * x, 0.5 + 0.5 * y, 0.5 + 0.5 * z, 1.0]
}

fn ray_triangle(origin: Vec3, ray: Vec3, triangle: BakeTriangle) -> Option<f32> {
    let [a, b, c] = triangle.corners.map(|v| v.position);
    let e1 = sub(b, a);
    let e2 = sub(c, a);
    let h = cross(ray, e2);
    let det = dot(e1, h);
    if det.abs() < 1e-18 {
        return None;
    }
    let s = sub(origin, a);
    let u = dot(s, h) / det;
    let q = cross(s, e1);
    let v = dot(ray, q) / det;
    let d = dot(e2, q) / det;
    (u >= 0.0 && v >= 0.0 && u + v <= 1.0 && d > 0.0).then_some(d)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Rect, TileResolution, UdimTile};

    #[test]
    fn isolated_plane_and_two_sided_slab_produce_distinct_bakes() {
        let triangle = |z, origin| BakeTriangle {
            corners: [[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]].map(|[x, y]| BakeVertex {
                position: [x, y, z],
                normal: [0.0, 0.0, 1.0],
                uv: [x + origin, y],
            }),
            material: 3,
        };
        let isolated = BakeMesh::new(&[triangle(0.0, 1.0)]).unwrap();
        let slab =
            BakeMesh::new(&[triangle(0.0, 1.0), triangle(-0.1, 3.0), triangle(0.1, 4.0)]).unwrap();
        let patch = Patch {
            tile: UdimTile { u: 1, v: 0 },
            resolution: TileResolution {
                width: 8,
                height: 8,
            },
            rect: Rect {
                x: 1,
                y: 1,
                width: 1,
                height: 1,
            },
        };
        let mut out = [[0.0; 4]; 1];
        for (map, expected) in [
            (BakeMap::Normal, [0.5, 0.5, 1.0, 1.0]),
            (BakeMap::WorldNormal, [0.5, 0.5, 1.0, 1.0]),
            (BakeMap::Position, [0.1875, 0.1875, 0.5, 1.0]),
            (BakeMap::Curvature, scalar(0.5)),
            (BakeMap::AmbientOcclusion, scalar(1.0)),
            (BakeMap::Thickness, scalar(0.0)),
        ] {
            isolated.render(patch, map, &mut out).unwrap();
            assert_eq!(out[0], expected);
        }
        slab.render(patch, BakeMap::AmbientOcclusion, &mut out)
            .unwrap();
        assert!(out[0][0] < 1.0);
        slab.render(patch, BakeMap::Thickness, &mut out).unwrap();
        assert!((0.067..0.072).contains(&out[0][0]));
    }
}
