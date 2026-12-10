// SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
// SPDX-License-Identifier: GPL-3.0-or-later

use crate::{
    Error, Result, check_cancel,
    collision::triangle_weights,
    elastic::tetra_basis,
    spatial::{Bounds, Bvh},
};
use glam::Vec3;
use std::{collections::BTreeMap, ops::ControlFlow, sync::atomic::AtomicBool};

#[derive(Clone, Copy)]
pub(crate) struct Binding {
    pub ids: [usize; 4],
    pub weight: [f32; 4],
}

impl Binding {
    pub fn evaluate(self, points: &[Vec3]) -> Vec3 {
        let first = points[self.ids[0]];
        first
            + (1..4)
                .map(|i| (points[self.ids[i]] - first) * self.weight[i])
                .sum::<Vec3>()
    }
}

pub(crate) struct Cage {
    pub vertices: Vec<Vec3>,
    pub tets: Vec<[usize; 4]>,
    pub surface: Vec<[usize; 3]>,
    pub skin: Vec<Binding>,
}

struct Grid {
    lo: Vec3,
    pitch: Vec3,
    cells: [usize; 3],
}

impl Grid {
    fn index(&self, [x, y, z]: [usize; 3]) -> usize {
        (z * self.cells[1] + y) * self.cells[0] + x
    }

    fn coordinates(&self, index: usize) -> [usize; 3] {
        [
            index % self.cells[0],
            index / self.cells[0] % self.cells[1],
            index / (self.cells[0] * self.cells[1]),
        ]
    }

    fn cell(&self, p: Vec3) -> usize {
        let q = ((p - self.lo) / self.pitch).max(Vec3::ZERO);
        self.index(std::array::from_fn(|i| {
            (q[i] as usize).min(self.cells[i] - 1)
        }))
    }

    fn position(&self, p: [usize; 3]) -> Vec3 {
        self.lo + self.pitch * Vec3::new(p[0] as f32, p[1] as f32, p[2] as f32)
    }
}

fn ray_hit(p: Vec3, dir: Vec3, [a, b, c]: [Vec3; 3]) -> Option<f32> {
    let e = b - a;
    let f = c - a;
    let h = dir.cross(f);
    let det = e.dot(h);
    if det.abs() < 1e-12 {
        return None;
    }
    let r = p - a;
    let u = r.dot(h) / det;
    let v = dir.dot(r.cross(e)) / det;
    let t = f.dot(r.cross(e)) / det;
    (u >= 0.0 && v >= 0.0 && u + v <= 1.0 && t > 0.0).then_some(t)
}

// Five tets per cell; the central tet uses alternating cube diagonals so
// occupied neighbors share the same triangulation.
const PATTERNS: [[[usize; 4]; 5]; 2] = [
    [
        [0, 1, 3, 5],
        [0, 3, 2, 6],
        [0, 5, 4, 6],
        [3, 7, 5, 6],
        [0, 3, 5, 6],
    ],
    [
        [1, 3, 2, 7],
        [0, 1, 2, 4],
        [1, 5, 4, 7],
        [2, 4, 6, 7],
        [1, 2, 4, 7],
    ],
];

impl Cage {
    pub fn build(
        positions: &[Vec3],
        triangles: &[[usize; 3]],
        resolution: u8,
        cancel: &AtomicBool,
    ) -> Result<Self> {
        let bounds = Bounds::swept([0], positions, positions);
        let (lo, hi) = positions
            .iter()
            .fold((bounds.lo, bounds.hi), |(lo, hi), &p| {
                (lo.min(p), hi.max(p))
            });
        // Minimum thickness also keeps grid points distinct in f32 on translated meshes.
        let roundoff = 16.0 * f32::EPSILON * lo.abs().max(hi.abs());
        let pad = (hi - lo).max(Vec3::splat(0.001)) * 0.04 + roundoff;
        let span = (hi + pad) - (lo - pad);
        let cells = (span * (f32::from(resolution) / span.max_element()))
            .round()
            .max(Vec3::splat(2.0));
        let grid = Grid {
            lo: lo - pad,
            pitch: span / cells,
            cells: [cells.x as usize, cells.y as usize, cells.z as usize],
        };
        let count = grid.cells.iter().product();
        let mut occupied = vec![false; count];
        for &p in positions {
            occupied[grid.cell(p)] = true;
        }
        let tree = Bvh::new(
            triangles
                .iter()
                .map(|&face| Bounds::swept(face, positions, positions)),
        );
        let direction = Vec3::new(0.371_39, 0.557_09, 0.742_78).normalize();
        let radius = 0.75 * grid.pitch.length();
        let mut work = 0;
        for (i, active) in occupied.iter_mut().enumerate() {
            check_cancel(cancel)?;
            if *active {
                continue;
            }
            let p = grid.position(grid.coordinates(i)) + 0.5 * grid.pitch;
            let nearby = tree.visit(
                |b| b.distance_squared(p) <= radius * radius,
                |face| {
                    work += 1;
                    if work > 16_000_000 {
                        return ControlFlow::Break(Err(Error::Limit("soft body voxelization")));
                    }
                    let vertices = triangles[face].map(|id| positions[id]);
                    let [_, u, v] = triangle_weights(p, vertices);
                    let closest = vertices[0]
                        + u * (vertices[1] - vertices[0])
                        + v * (vertices[2] - vertices[0]);
                    if closest.distance_squared(p) <= radius * radius {
                        ControlFlow::Break(Ok(()))
                    } else {
                        ControlFlow::Continue(())
                    }
                },
            );
            if let ControlFlow::Break(result) = nearby {
                result?;
                *active = true;
                continue;
            }
            let mut hits = Vec::new();
            if let ControlFlow::Break(error) = tree.visit(
                |b| b.intersects_ray(p, direction.recip()),
                |face| {
                    work += 1;
                    if work > 16_000_000 {
                        return ControlFlow::Break(Error::Limit("soft body voxelization"));
                    }
                    if let Some(t) = ray_hit(p, direction, triangles[face].map(|id| positions[id]))
                    {
                        hits.push(t);
                    }
                    ControlFlow::Continue(())
                },
            ) {
                return Err(error);
            }
            hits.sort_unstable_by(f32::total_cmp);
            hits.dedup_by(|a, b| (*a - *b).abs() <= 8.0 * f32::EPSILON * a.abs().max(b.abs()));
            *active = hits.len() % 2 == 1;
        }

        let mut vertices = Vec::new();
        let mut tets = Vec::new();
        let mut nodes = BTreeMap::new();
        let mut offsets = vec![0; occupied.len()];
        for (i, active) in occupied.into_iter().enumerate() {
            if !active {
                continue;
            }
            let cell = grid.coordinates(i);
            let corners: [usize; 8] = std::array::from_fn(|corner| {
                let point = std::array::from_fn(|axis| cell[axis] + ((corner >> axis) & 1));
                *nodes.entry(point).or_insert_with(|| {
                    let index = vertices.len();
                    vertices.push(grid.position(point));
                    index
                })
            });
            offsets[i] = tets.len();
            for tet in PATTERNS[cell.iter().sum::<usize>() % 2] {
                let mut ids = tet.map(|corner| corners[corner]);
                let det = tetra_basis(ids.map(|id| vertices[id])).determinant();
                if det == 0.0 || !det.is_finite() {
                    return Err(Error::Invalid("degenerate soft body cage"));
                }
                if det < 0.0 {
                    ids.swap(1, 2);
                }
                tets.push(ids);
            }
        }

        let inverse: Vec<_> = tets
            .iter()
            .map(|ids| tetra_basis(ids.map(|i| vertices[i])).inverse())
            .collect();
        let mut skin = Vec::with_capacity(positions.len());
        for (i, &p) in positions.iter().enumerate() {
            if i % 2048 == 0 {
                check_cancel(cancel)?;
            }
            let first = offsets[grid.cell(p)];
            let (binding, min) = (first..first + 5)
                .map(|i| {
                    let ids = tets[i];
                    let abc = inverse[i] * (p - vertices[ids[0]]);
                    let w = [1.0 - abc.element_sum(), abc.x, abc.y, abc.z];
                    (
                        Binding { ids, weight: w },
                        w.into_iter().fold(f32::INFINITY, f32::min),
                    )
                })
                .max_by(|a, b| a.1.total_cmp(&b.1))
                .unwrap();
            if min < -0.001 || !binding.evaluate(&vertices).is_finite() {
                return Err(Error::Invalid(
                    "could not bind a vertex to its soft body cage",
                ));
            }
            skin.push(binding);
        }

        let mut faces = BTreeMap::new();
        for &[a, b, c, d] in &tets {
            for face in [[b, c, d], [a, d, c], [a, b, d], [a, c, b]] {
                let mut key = face;
                key.sort_unstable();
                if faces.remove(&key).is_none() {
                    faces.insert(key, face);
                }
            }
        }
        let surface = faces.into_values().collect();
        Ok(Self {
            vertices,
            tets,
            surface,
            skin,
        })
    }

    pub fn map_scales(&self, surface: &[Vec3], values: &[f32]) -> Vec<f32> {
        if values.is_empty() {
            return vec![1.0; self.vertices.len()];
        }
        let tree = Bvh::new(surface.iter().copied().map(Bounds::point));
        let mut sums = vec![(0.0, 0.0); self.vertices.len()];
        for (&binding, &v) in self.skin.iter().zip(values) {
            for (i, w) in binding.ids.into_iter().zip(binding.weight) {
                sums[i].0 += w.abs() * v;
                sums[i].1 += w.abs();
            }
        }
        sums.into_iter()
            .enumerate()
            .map(|(i, (sum, weight))| {
                if weight > 1e-8 {
                    sum / weight
                } else {
                    let p = self.vertices[i];
                    values[tree.nearest(p, |j| surface[j].distance_squared(p)).unwrap()]
                }
            })
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn conforming_cage_preserves_surface_and_skinning_is_affine() {
        let vertices: [Vec3; 8] = std::array::from_fn(|i| {
            Vec3::new((i & 1) as f32, ((i >> 1) & 1) as f32, ((i >> 2) & 1) as f32)
        });
        let faces = [
            [0, 3, 1],
            [0, 2, 3],
            [4, 5, 7],
            [4, 7, 6],
            [0, 1, 5],
            [0, 5, 4],
            [2, 7, 3],
            [2, 6, 7],
            [0, 4, 6],
            [0, 6, 2],
            [1, 3, 7],
            [1, 7, 5],
        ];
        let cage = Cage::build(&vertices, &faces, 3, &AtomicBool::new(false)).unwrap();
        assert_eq!(cage.tets.len(), 3 * 3 * 3 * 5);
        assert_eq!(cage.surface.len(), 6 * 3 * 3 * 2);
        let moved: Vec<_> = cage.vertices.iter().map(|p| *p * 2.0 + Vec3::Z).collect();
        for (binding, vertex) in cage.skin.iter().zip(vertices) {
            assert!(binding.evaluate(&moved).distance(vertex * 2.0 + Vec3::Z) < 1e-5);
        }
    }
}
