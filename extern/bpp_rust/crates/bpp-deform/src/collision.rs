// SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
// SPDX-License-Identifier: GPL-3.0-or-later

use crate::{
    Error, Result, Settings, check_cancel, edges_of,
    spatial::{Bounds, Bvh},
};
use glam::Vec3;
use std::{collections::BTreeSet, ops::ControlFlow, sync::atomic::AtomicBool};

const MAX_PAIRS: usize = 750_000;
const MAX_TESTS: usize = 16_000_000;
const MIN_GAP: f32 = 1e-7;

fn segment_parameter(p: Vec3, a: Vec3, b: Vec3) -> f32 {
    let e = b - a;
    ((p - a).dot(e) / e.length_squared().max(1e-30)).clamp(0.0, 1.0)
}

pub(crate) fn triangle_weights(p: Vec3, [a, b, c]: [Vec3; 3]) -> [f32; 3] {
    let u = b - a;
    let v = c - a;
    let n = u.cross(v);
    let det = n.length_squared();
    if det > 1e-30 {
        let s = (p - a).cross(v).dot(n) / det;
        let t = u.cross(p - a).dot(n) / det;
        let w = 1.0 - s - t;
        if s >= 0.0 && t >= 0.0 && w >= 0.0 {
            return [w, s, t];
        }
    }
    let s = segment_parameter(p, a, b);
    let t = segment_parameter(p, b, c);
    let u = segment_parameter(p, c, a);
    let options = [
        (p.distance_squared(a.lerp(b, s)), [1.0 - s, s, 0.0]),
        (p.distance_squared(b.lerp(c, t)), [0.0, 1.0 - t, t]),
        (p.distance_squared(c.lerp(a, u)), [u, 0.0, 1.0 - u]),
    ];
    options
        .into_iter()
        .min_by(|a, b| a.0.total_cmp(&b.0))
        .unwrap()
        .1
}

fn segment_pair([a, b]: [Vec3; 2], [c, d]: [Vec3; 2]) -> (f32, f32) {
    let u = b - a;
    let v = d - c;
    let axis = u.cross(v);
    let det = axis.length_squared();
    if det > 1e-12 * (u.length_squared() * v.length_squared()).max(1e-30) {
        let s = (c - a).cross(v).dot(axis) / det;
        let t = (c - a).cross(u).dot(axis) / det;
        if (0.0..=1.0).contains(&s) && (0.0..=1.0).contains(&t) {
            return (s, t);
        }
    }
    let options = [
        (0.0, segment_parameter(a, c, d)),
        (1.0, segment_parameter(b, c, d)),
        (segment_parameter(c, a, b), 0.0),
        (segment_parameter(d, a, b), 1.0),
    ];
    options
        .into_iter()
        .min_by(|&(s, t), &(u, v)| {
            a.lerp(b, s)
                .distance_squared(c.lerp(d, t))
                .total_cmp(&a.lerp(b, u).distance_squared(c.lerp(d, v)))
        })
        .unwrap()
}

#[derive(Clone, Copy)]
enum Pair {
    VertexTriangle(usize, [usize; 3]),
    EdgeEdge([usize; 2], [usize; 2]),
}

struct Stencil {
    ids: [usize; 4],
    weight: [f32; 4],
    hint: Vec3,
}

impl Stencil {
    fn relative(&self, points: &[Vec3]) -> Vec3 {
        // Use a local origin to avoid cancelling world-space coordinates far from zero.
        let origin = points[self.ids[0]];
        (1..4)
            .map(|i| (points[self.ids[i]] - origin) * self.weight[i])
            .sum()
    }
}

impl Pair {
    fn stencil(self, points: &[Vec3]) -> Stencil {
        match self {
            Self::VertexTriangle(v, face) => {
                let tri = face.map(|id| points[id]);
                let [a, b, c] = triangle_weights(points[v], tri);
                Stencil {
                    ids: [v, face[0], face[1], face[2]],
                    weight: [1.0, -a, -b, -c],
                    hint: (tri[1] - tri[0]).cross(tri[2] - tri[0]),
                }
            }
            Self::EdgeEdge(a, b) => {
                let x = a.map(|id| points[id]);
                let y = b.map(|id| points[id]);
                let (s, t) = segment_pair(x, y);
                Stencil {
                    ids: [a[0], a[1], b[0], b[1]],
                    weight: [1.0 - s, s, t - 1.0, -t],
                    hint: (x[1] - x[0]).cross(y[1] - y[0]),
                }
            }
        }
    }

    fn sides(&self) -> (&[usize], &[usize]) {
        match self {
            Self::VertexTriangle(v, t) => (std::slice::from_ref(v), t),
            Self::EdgeEdge(a, b) => (a, b),
        }
    }
}

#[derive(Clone, Copy)]
pub(crate) struct Surface {
    pub movable: bool,
    pub friction: f32,
    pub self_friction: f32,
}

pub(crate) struct ContactMesh<'a> {
    faces: Vec<[usize; 3]>,
    edges: Vec<[usize; 2]>,
    points: Vec<usize>,
    owners: &'a [usize],
    surfaces: &'a [Surface],
    filters: &'a [Vec<usize>],
    settings: &'a Settings,
}

impl<'a> ContactMesh<'a> {
    pub fn new(
        faces: Vec<[usize; 3]>,
        owners: &'a [usize],
        surfaces: &'a [Surface],
        filters: &'a [Vec<usize>],
        settings: &'a Settings,
    ) -> Self {
        let edges: BTreeSet<_> = faces.iter().flat_map(|&tri| edges_of(tri)).collect();
        let points: BTreeSet<_> = edges.iter().flatten().copied().collect();
        Self {
            faces,
            edges: edges.into_iter().collect(),
            points: points.into_iter().collect(),
            owners,
            surfaces,
            filters,
            settings,
        }
    }

    fn same_surface_allowed(&self, a: &[usize], b: &[usize]) -> bool {
        self.settings.self_collision
            && a.iter().all(|i| {
                b.iter()
                    .all(|j| i != j && self.filters[*i].binary_search(j).is_err())
            })
    }

    fn contact(&self, pair: Pair) -> Option<Contact> {
        let (a, b) = pair.sides();
        let (i, j) = (self.owners[a[0]], self.owners[b[0]]);
        let (s, t) = (self.surfaces[i], self.surfaces[j]);
        if (!s.movable && !t.movable) || (i == j && !self.same_surface_allowed(a, b)) {
            return None;
        }
        let against_collider = !s.movable || !t.movable;
        let (radius, stiffness, friction) = if against_collider {
            let dynamic = if s.movable { s } else { t };
            (
                self.settings.body_radius,
                self.settings.body_stiffness,
                dynamic.friction,
            )
        } else {
            let mu = if i == j {
                s.self_friction
            } else {
                0.5 * (s.friction + t.friction)
            };
            (self.settings.self_radius, self.settings.self_stiffness, mu)
        };
        Some(Contact {
            pair,
            radius,
            stiffness,
            friction,
            against_collider,
        })
    }

    pub fn contacts(
        &self,
        start: &[Vec3],
        end: &[Vec3],
        padding: f32,
        cancel: &AtomicBool,
    ) -> Result<Vec<Contact>> {
        if self.surfaces.len() == 1 && !self.settings.self_collision {
            return Ok(Vec::new());
        }
        let face_tree = Bvh::new(self.faces.iter().map(|&tri| Bounds::swept(tri, start, end)));
        let edge_bounds: Vec<_> = self
            .edges
            .iter()
            .map(|&e| Bounds::swept(e, start, end))
            .collect();
        let edge_tree = Bvh::new(edge_bounds.iter().copied());
        let mut candidates = Vec::new();
        let mut visited = 0;
        let mut add = |pair| {
            visited += 1;
            if visited % 4096 == 0
                && let Err(error) = check_cancel(cancel)
            {
                return ControlFlow::Break(error);
            }
            if visited > MAX_TESTS || candidates.len() >= MAX_PAIRS {
                return ControlFlow::Break(Error::Limit("dense surface contacts"));
            }
            if let Some(contact) = self.contact(pair) {
                candidates.push(contact);
            }
            ControlFlow::Continue(())
        };
        for (index, &v) in self.points.iter().enumerate() {
            if index % 2048 == 0 {
                check_cancel(cancel)?;
            }
            let bounds = Bounds::swept([v], start, end).padded(padding);
            if let ControlFlow::Break(error) = face_tree.visit(
                |b| bounds.overlaps(b),
                |i| add(Pair::VertexTriangle(v, self.faces[i])),
            ) {
                return Err(error);
            }
        }
        for (i, &e) in self.edges.iter().enumerate() {
            if i % 2048 == 0 {
                check_cancel(cancel)?;
            }
            let bounds = edge_bounds[i].padded(padding);
            if let ControlFlow::Break(error) = edge_tree.visit(
                |b| bounds.overlaps(b),
                |j| {
                    if j > i {
                        add(Pair::EdgeEdge(e, self.edges[j]))
                    } else {
                        ControlFlow::Continue(())
                    }
                },
            ) {
                return Err(error);
            }
        }
        Ok(candidates)
    }
}

pub(crate) struct Contact {
    pair: Pair,
    radius: f32,
    stiffness: f32,
    friction: f32,
    pub against_collider: bool,
}

impl Contact {
    pub fn forces(
        &self,
        points: &[Vec3],
        previous: &[Vec3],
        smoothing: f32,
        gradient: &mut [Vec3],
        diagonal: &mut [f32],
    ) {
        if self.stiffness == 0.0 {
            return;
        }
        let s = self.pair.stencil(points);
        let delta = s.relative(points);
        if delta.length_squared() >= self.radius * self.radius {
            return;
        }
        let prior = s.relative(previous);
        let Some(normal) = delta
            .try_normalize()
            .filter(|_| delta.length_squared() > MIN_GAP * MIN_GAP)
            .or_else(|| prior.try_normalize())
            .or_else(|| s.hint.try_normalize())
        else {
            return;
        };
        let compression = (self.radius - delta.length()).max(0.0);
        let load = self.stiffness * compression * compression / self.radius;
        let motion = delta - prior;
        let tangent = motion - normal * motion.dot(normal);
        let speed = tangent.length();
        let fraction = (speed / smoothing).min(1.0);
        let force = -load * normal
            + tangent.normalize_or_zero() * (self.friction * load * fraction * (2.0 - fraction));
        let stiffness = 2.0 * self.stiffness * compression / self.radius;
        for (id, w) in s.ids.into_iter().zip(s.weight) {
            if id < gradient.len() {
                gradient[id] += force * w;
                diagonal[id] += (stiffness + self.friction * load / speed.max(smoothing)) * w * w;
            }
        }
    }

    fn separator(&self, start: &[Vec3]) -> Option<(Vec3, f32, f32, f32)> {
        let (a, b) = self.pair.sides();
        let origin = start[b[0]];
        let s = self.pair.stencil(start);
        let delta = s.relative(start);
        let normal = delta.try_normalize().or_else(|| s.hint.try_normalize())?;
        let left = a
            .iter()
            .map(|&i| normal.dot(start[i] - origin))
            .fold(f32::INFINITY, f32::min);
        let right = b
            .iter()
            .map(|&i| normal.dot(start[i] - origin))
            .fold(f32::NEG_INFINITY, f32::max);
        let scale = a
            .iter()
            .chain(b)
            .map(|&i| (start[i] - origin).abs().max_element())
            .fold(1.0, f32::max);
        let margin = MIN_GAP.max(4.0 * f32::EPSILON * scale);
        (left >= right - margin).then_some((normal, left, right, margin))
    }

    pub fn truncate(
        &self,
        start: &[Vec3],
        end: &[Vec3],
        mobility: &[f32],
        safety: f32,
        fractions: &mut [f32],
    ) {
        let Some((n, left, right, margin)) = self.separator(start) else {
            return;
        };
        let (a, b) = self.pair.sides();
        let origin = start[b[0]];
        let motion = |i| n.dot(end[i] - start[i]);
        let fixed = |i| mobility.get(i).is_none_or(|&w| w == 0.0);
        let toward_a = a.iter().map(|&i| -motion(i)).fold(0.0, f32::max);
        let toward_b = b.iter().map(|&i| motion(i)).fold(0.0, f32::max);
        let fixed_a = a
            .iter()
            .filter(|&&i| fixed(i))
            .map(|&i| -motion(i))
            .fold(0.0, f32::max);
        let fixed_b = b
            .iter()
            .filter(|&&i| fixed(i))
            .map(|&i| motion(i))
            .fold(0.0, f32::max);
        let gap = (left - right).max(0.0);
        let split = if fixed_a > 0.0 {
            left - fixed_a.min(gap)
        } else if fixed_b > 0.0 {
            right + fixed_b.min(gap)
        } else if a.iter().all(|&i| fixed(i)) {
            left
        } else if b.iter().all(|&i| fixed(i)) {
            right
        } else {
            let ratio = (toward_b / (toward_a + toward_b).max(MIN_GAP)).clamp(0.05, 0.95);
            right + ratio * gap
        };
        for (ids, sign) in [(a, 1.0), (b, -1.0)] {
            for &i in ids {
                let approach = -sign * motion(i);
                if !fixed(i) && approach > 0.0 {
                    let allowance = (sign * (n.dot(start[i] - origin) - split) - margin).max(0.0);
                    let fraction = allowance / approach;
                    if fraction < 1.0 {
                        fractions[i] = fractions[i].min(fraction * safety);
                    }
                }
            }
        }
    }

    // Prescribed collider motion cannot be truncated. Push free nodes to the
    // original side of the swept feature, leaving the prescribed trajectory intact.
    pub fn push_moving_collider(
        &self,
        start: &[Vec3],
        target: &mut [Vec3],
        inverse_mass: &[f32],
    ) -> bool {
        let (a, b) = self.pair.sides();
        if !self.against_collider {
            return false;
        }
        let Some((normal, pre_a, pre_b, margin)) = self.separator(start) else {
            return false;
        };
        let (fixed, dynamic, sign) = if a[0] >= inverse_mass.len() {
            (a, b, -1.0)
        } else {
            (b, a, 1.0)
        };
        if fixed.iter().all(|&i| start[i] == target[i]) {
            return false;
        }
        let origin = start[fixed[0]];
        let outward = normal * sign;
        let fixed_end = fixed
            .iter()
            .map(|&i| outward.dot(target[i] - origin))
            .fold(f32::NEG_INFINITY, f32::max);
        let fixed_start = fixed
            .iter()
            .map(|&i| outward.dot(start[i] - origin))
            .fold(f32::NEG_INFINITY, f32::max);
        if fixed_end <= fixed_start {
            return false;
        }
        // Bound the influence to the local swept contact, not the entire plane
        // of a distant triangle which happens to have a large swept AABB.
        let stencil = self.pair.stencil(target);
        let relative = stencil.relative(target);
        let tangent = relative - normal * normal.dot(relative);
        if tangent.length_squared() > self.radius * self.radius
            || pre_a - pre_b > (fixed_end - fixed_start) + self.radius
        {
            return false;
        }
        let mut changed = false;
        for &i in dynamic {
            if inverse_mass[i] > 0.0 {
                let correction = fixed_end + margin - outward.dot(target[i] - origin);
                if correction > 0.0 {
                    target[i] += correction * outward;
                    changed = true;
                }
            }
        }
        changed
    }
}

pub(crate) struct ContactCache {
    origin: Vec<Vec3>,
    contacts: Vec<Contact>,
    budget: f32,
}

impl ContactCache {
    pub fn new(mesh: &ContactMesh<'_>, points: &[Vec3], cancel: &AtomicBool) -> Result<Self> {
        let padding = mesh.settings.body_radius.max(mesh.settings.self_radius);
        let skin = mesh.settings.query_radius;
        Ok(Self {
            origin: points.to_vec(),
            contacts: mesh.contacts(points, points, padding + skin, cancel)?,
            budget: 0.5 * skin,
        })
    }

    pub fn contains(&self, points: &[Vec3]) -> bool {
        let limit = self.budget * self.budget;
        self.origin
            .iter()
            .zip(points)
            .all(|(a, b)| a.distance_squared(*b) <= limit)
    }

    pub fn contacts(&self) -> &[Contact] {
        &self.contacts
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn swept_features_cannot_cross_a_separating_plane() {
        let start = [Vec3::Z, -Vec3::X - Vec3::Y, Vec3::X - Vec3::Y, Vec3::Y];
        let mut end = start;
        end[0] = -Vec3::Z * 3.0;
        let pair = Pair::VertexTriangle(0, [1, 2, 3]);
        let contact = Contact {
            pair,
            radius: 0.01,
            stiffness: 10.0,
            friction: 0.0,
            against_collider: true,
        };
        let mut fraction = [1.0];
        contact.truncate(&start, &end, &[1.0], 0.9, &mut fraction);
        assert!((0.2..0.25).contains(&fraction[0]));
        assert!(start[0].lerp(end[0], fraction[0]).z > 0.0);

        let start = [-Vec3::X, Vec3::X, -Vec3::Y + Vec3::Z, Vec3::Y + Vec3::Z];
        let mut end = start;
        end[2].z = -1.0;
        end[3].z = -1.0;
        let pair = Pair::EdgeEdge([0, 1], [2, 3]);
        let contact = Contact {
            pair,
            against_collider: false,
            ..contact
        };
        let mut fractions = [1.0; 4];
        contact.truncate(&start, &end, &[1.0; 4], 0.9, &mut fractions);
        assert_eq!(&fractions[..2], &[1.0, 1.0]);
        assert!((0.4..0.5).contains(&fractions[2]));
        assert_eq!(fractions[2], fractions[3]);
    }

    #[test]
    fn broad_phase_cache_rejects_motion_outside_its_skin() {
        let positions = [
            Vec3::Z * 0.006,
            -Vec3::X - Vec3::Y,
            Vec3::X - Vec3::Y,
            Vec3::Y,
            Vec3::X + Vec3::Z,
            Vec3::Y + Vec3::Z,
        ];
        let settings = Settings::default();
        let mesh = ContactMesh::new(
            vec![[0, 4, 5], [1, 2, 3]],
            &[0, 1, 1, 1, 0, 0],
            &[
                Surface {
                    movable: true,
                    friction: 0.6,
                    self_friction: 0.5,
                },
                Surface {
                    movable: false,
                    friction: 0.0,
                    self_friction: 0.0,
                },
            ],
            &[],
            &settings,
        );
        let cache = ContactCache::new(&mesh, &positions, &AtomicBool::new(false)).unwrap();
        assert!(cache.contains(&positions));
        assert!(
            cache
                .contacts()
                .iter()
                .any(|c| matches!(c.pair, Pair::VertexTriangle(0, [1, 2, 3])))
        );
        let mut moved = positions;
        moved[0].z += settings.query_radius;
        assert!(!cache.contains(&moved));
    }
}
