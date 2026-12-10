// SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
// SPDX-License-Identifier: GPL-3.0-or-later

use crate::{
    BodyFrame, BodyInput, Error, MAX_TRIANGLES, Material, Network, Result, Role,
    cage::{Binding, Cage},
    check_cancel, edge, edges_of,
    elastic::{
        angle_delta, dihedral_angle, hinge_stress, tetra_basis, tetra_stress, triangle_basis,
        triangle_stress,
    },
    map_value, mesh_input,
    network::{Graph, History},
    unique_indices,
};
use glam::{Mat2, Mat3, Vec3};
use std::{
    collections::{BTreeMap, BTreeSet},
    ops::Range,
    sync::atomic::AtomicBool,
};

struct Element<const N: usize> {
    ids: [usize; N],
    size: f32,
    scale: f32,
}

struct Hinge {
    element: Element<4>,
    faces: [usize; 2],
}

#[derive(Clone)]
struct MembraneRest {
    basis: Mat2,
    inverse: Mat2,
    torn: bool,
}

#[derive(Clone)]
struct VolumeRest {
    basis: Mat3,
    inverse: Mat3,
}

#[derive(Clone)]
pub(crate) struct BodyState {
    membranes: Vec<MembraneRest>,
    volumes: Vec<VolumeRest>,
    angles: Vec<f32>,
    pub history: Option<History>,
}

pub(crate) struct Body {
    pub range: Range<usize>,
    pub material: Material,
    pub pins: Vec<Binding>,
    pub locked: Vec<bool>,
    pub graph: Option<Graph>,
    surface: Vec<[usize; 3]>,
    skin: Option<Vec<Binding>>,
    membranes: Vec<Element<3>>,
    volumes: Vec<Element<4>>,
    hinges: Vec<Hinge>,
    stitches: Vec<[usize; 2]>,
    render_edges: Vec<([usize; 2], f32)>,
}

pub(crate) struct BuiltBody {
    pub body: Body,
    pub points: Vec<Vec3>,
    pub mass: Vec<f32>,
    pub adjacency: Vec<Vec<usize>>,
    pub state: BodyState,
}

pub(crate) fn gather<const N: usize>(points: &[Vec3], ids: [usize; N]) -> [Vec3; N] {
    ids.map(|i| points[i])
}

fn accumulate<const N: usize>(
    ids: [usize; N],
    (forces, curvature): ([Vec3; N], f32),
    gradient: &mut [Vec3],
    diagonal: &mut [f32],
) {
    for (i, f) in ids.into_iter().zip(forces) {
        gradient[i] += f;
        diagonal[i] += curvature;
    }
}

fn average<const N: usize>(map: &[f32], ids: [usize; N]) -> f32 {
    ids.into_iter().map(|i| map_value(map, i)).sum::<f32>() / N as f32
}

fn intrinsic_tet(basis: Mat3) -> Option<Mat3> {
    let x = basis.x_axis.try_normalize()?;
    let z = x.cross(basis.y_axis).try_normalize()?;
    let y = z.cross(x);
    let front = Mat3::from_cols(x, y, z).transpose() * basis;
    (front.is_finite() && front.z_axis.z > 0.0).then_some(front)
}

fn strained<const N: usize>(rest: [Vec3; N], current: [Vec3; N], threshold: f32) -> bool {
    (1..N).any(|i| {
        (0..i).any(|j| {
            (current[i].distance(current[j]) / rest[i].distance(rest[j]) - 1.0).abs() > threshold
        })
    })
}

fn triangle_points(basis: Mat2) -> [Vec3; 3] {
    [
        Vec3::ZERO,
        basis.x_axis.extend(0.0),
        basis.y_axis.extend(0.0),
    ]
}

fn tet_points(basis: Mat3) -> [Vec3; 4] {
    [Vec3::ZERO, basis.x_axis, basis.y_axis, basis.z_axis]
}

impl Body {
    pub fn build(
        input: BodyInput,
        offset: usize,
        network: Option<&Network>,
        cancel: &AtomicBool,
    ) -> Result<BuiltBody> {
        let BodyInput {
            role,
            vertices,
            triangles,
            loose_edges,
            pins,
            stiffness_map,
            density_map,
            bend_map,
            material,
        } = input;
        mesh_input(&vertices, &triangles)?;
        material.validate()?;
        let len = vertices.len();
        if loose_edges.len() > MAX_TRIANGLES || pins.len() > len {
            return Err(Error::Limit("pins or loose edges"));
        }
        for map in [&stiffness_map, &density_map, &bend_map] {
            if !map.is_empty()
                && (map.len() != len || map.iter().any(|w| !(0.0..=10.0).contains(w)))
            {
                return Err(Error::Invalid("vertex group map size or weight"));
            }
        }
        if pins.iter().any(|&i| i >= len)
            || pins.iter().copied().collect::<BTreeSet<_>>().len() != pins.len()
        {
            return Err(Error::Invalid("duplicate or out-of-range pin"));
        }

        let mut seen = BTreeSet::new();
        let mut render_edges = BTreeSet::new();
        let mut cloth_bases = Vec::new();
        for (i, &ids) in triangles.iter().enumerate() {
            if i % 2048 == 0 {
                check_cancel(cancel)?;
            }
            let mut key = ids;
            key.sort_unstable();
            if !seen.insert(key) {
                return Err(Error::Invalid("duplicate triangle"));
            }
            let basis = triangle_basis(gather(&vertices, ids))
                .ok_or(Error::Invalid("degenerate rest triangle"))?;
            if matches!(role, Role::Cloth) {
                cloth_bases.push(basis);
            }
            render_edges.extend(edges_of(ids));
        }
        let mut stitches = BTreeSet::new();
        for ids in loose_edges {
            if !unique_indices(ids, len) {
                return Err(Error::Invalid("loose edge indices"));
            }
            let ids = edge(ids[0], ids[1]);
            if render_edges.contains(&ids) || !stitches.insert(ids) {
                return Err(Error::Invalid(
                    "loose edge is duplicated or belongs to a face",
                ));
            }
        }
        let render_edges = render_edges
            .into_iter()
            .map(|ids| {
                let [a, b] = gather(&vertices, ids);
                (ids, a.distance(b))
            })
            .collect();

        let mut body = Self {
            range: offset..offset,
            material,
            pins: Vec::new(),
            locked: Vec::new(),
            graph: None,
            surface: Vec::new(),
            skin: None,
            membranes: Vec::new(),
            volumes: Vec::new(),
            hinges: Vec::new(),
            stitches: Vec::new(),
            render_edges,
        };
        let mut state = BodyState {
            membranes: Vec::new(),
            volumes: Vec::new(),
            angles: Vec::new(),
            history: None,
        };
        let mut connections = BTreeSet::new();
        let (points, mut mass) = match role {
            Role::Cloth => {
                let mut mass = vec![0.0; len];
                connections.extend(stitches.iter().copied());
                body.stitches = stitches.into_iter().collect();
                let mut edges = BTreeMap::<_, Vec<_>>::new();
                for (i, (ids, (basis, area))) in
                    triangles.iter().copied().zip(cloth_bases).enumerate()
                {
                    if i % 2048 == 0 {
                        check_cancel(cancel)?;
                    }
                    body.membranes.push(Element {
                        ids,
                        size: area,
                        scale: average(&stiffness_map, ids),
                    });
                    state.membranes.push(MembraneRest {
                        basis,
                        inverse: basis.inverse(),
                        torn: false,
                    });
                    for [a, b, opposite] in
                        [ids, [ids[1], ids[2], ids[0]], [ids[2], ids[0], ids[1]]]
                    {
                        let side = edge(a, b);
                        edges.entry(side).or_default().push((i, opposite, area));
                        connections.insert(side);
                        mass[opposite] += area
                            * body.material.density
                            * map_value(&density_map, opposite).max(0.01)
                            / 3.0;
                    }
                }
                for ([a, b], uses) in edges {
                    if let &[(first, c, area1), (second, d, area2)] = uses.as_slice() {
                        let ids = [c, d, a, b];
                        let angle = dihedral_angle(gather(&vertices, ids))
                            .ok_or(Error::Invalid("degenerate rest hinge"))?;
                        let length_sq = vertices[a].distance_squared(vertices[b]);
                        body.hinges.push(Hinge {
                            element: Element {
                                ids,
                                size: length_sq / (area1 + area2),
                                scale: average(&bend_map, ids),
                            },
                            faces: [first, second],
                        });
                        state.angles.push(if body.material.preserve_rest_angles {
                            angle
                        } else {
                            0.0
                        });
                    }
                }
                body.locked = vec![false; len];
                for i in pins {
                    body.pins.push(Binding {
                        ids: [i; 4],
                        weight: [1.0, 0.0, 0.0, 0.0],
                    });
                    body.locked[i] = !body.material.soft_pins;
                }
                body.surface = triangles;
                (vertices, mass)
            }
            Role::SoftBody => {
                let cage =
                    Cage::build(&vertices, &triangles, body.material.cage_resolution, cancel)?;
                let stiffness = cage.map_scales(&vertices, &stiffness_map);
                let density = cage.map_scales(&vertices, &density_map);
                let mut mass = vec![0.0; cage.vertices.len()];
                for ids in cage.tets {
                    let basis = intrinsic_tet(tetra_basis(gather(&cage.vertices, ids)))
                        .ok_or(Error::Invalid("degenerate rest tetrahedron"))?;
                    let volume = basis.determinant() / 6.0;
                    let inverse = basis.inverse();
                    if volume <= 0.0 || !inverse.is_finite() {
                        return Err(Error::Invalid("degenerate rest tetrahedron"));
                    }
                    body.volumes.push(Element {
                        ids,
                        size: volume,
                        scale: average(&stiffness, ids),
                    });
                    state.volumes.push(VolumeRest { basis, inverse });
                    for (j, &a) in ids.iter().enumerate() {
                        mass[a] +=
                            volume * body.material.volume_density * density[a].max(0.01) / 4.0;
                        connections.extend(ids[..j].iter().map(|&b| edge(a, b)));
                    }
                }
                body.surface = cage.surface;
                body.pins = pins.into_iter().map(|i| cage.skin[i]).collect();
                body.skin = Some(cage.skin);
                body.locked = vec![false; cage.vertices.len()];
                (cage.vertices, mass)
            }
        };
        let mean_mass = mass.iter().sum::<f32>() / mass.len() as f32;
        if !mean_mass.is_finite() || mean_mass <= 0.0 {
            return Err(Error::Invalid("mesh mass"));
        }
        for value in &mut mass {
            *value = if *value > 0.0 { *value } else { mean_mass };
            *value = value.max(1e-12);
        }
        let mut adjacency = vec![Vec::new(); points.len()];
        for [a, b] in connections {
            adjacency[a].push(b);
            adjacency[b].push(a);
        }
        if let Some(network) = network {
            state.history = Some(network.initial(points.len())?);
            body.graph = Some(Graph::new(&adjacency));
        }
        body.range.end += points.len();
        Ok(BuiltBody {
            body,
            points,
            mass,
            adjacency,
            state,
        })
    }

    pub fn faces<'a>(&'a self, state: &'a BodyState) -> impl Iterator<Item = [usize; 3]> + 'a {
        self.surface
            .iter()
            .copied()
            .enumerate()
            .filter_map(|(i, ids)| (!state.membranes.get(i).is_some_and(|r| r.torn)).then_some(ids))
    }

    pub fn surface_count(&self) -> usize {
        self.surface.len()
    }

    pub fn prescribe(&self, x: &mut [Vec3], targets: &[Vec3], inverse_mass: &[f32]) {
        if self.material.soft_pins || self.pins.is_empty() {
            return;
        }
        if self.skin.is_none() {
            for (pin, &target) in self.pins.iter().zip(targets) {
                x[pin.ids[0]] = target;
            }
            return;
        }
        // A cage pin constrains the embedded render vertex, not the nearest grid node.
        for _ in 0..8 {
            for (pin, &target) in self.pins.iter().zip(targets) {
                let weights = pin.ids.map(|i| inverse_mass[i]);
                let compliance = (0..4)
                    .map(|i| weights[i] * pin.weight[i].powi(2))
                    .sum::<f32>();
                let correction = (target - pin.evaluate(x)) / compliance;
                for (i, mass) in weights.into_iter().enumerate() {
                    x[pin.ids[i]] += correction * (mass * pin.weight[i]);
                }
            }
        }
    }

    pub fn stress(
        &self,
        state: &BodyState,
        positions: &[Vec3],
        targets: &[Vec3],
        gradient: &mut [Vec3],
        diagonal: &mut [f32],
        cancel: &AtomicBool,
    ) -> Result<()> {
        for (i, (element, rest)) in self.membranes.iter().zip(&state.membranes).enumerate() {
            if i % 2048 == 0 {
                check_cancel(cancel)?;
            }
            if !rest.torn {
                let force = triangle_stress(
                    gather(positions, element.ids),
                    rest.inverse,
                    element.size,
                    self.material.stretch * element.scale,
                    self.material.area * element.scale,
                );
                accumulate(element.ids, force, gradient, diagonal);
            }
        }
        for (i, (element, rest)) in self.volumes.iter().zip(&state.volumes).enumerate() {
            if i % 2048 == 0 {
                check_cancel(cancel)?;
            }
            let force = tetra_stress(
                gather(positions, element.ids),
                rest.inverse,
                element.size,
                &self.material,
                element.scale,
            );
            accumulate(element.ids, force, gradient, diagonal);
        }
        if self.material.bend > 0.0 {
            for (i, (hinge, &angle)) in self.hinges.iter().zip(&state.angles).enumerate() {
                if i % 2048 == 0 {
                    check_cancel(cancel)?;
                }
                let e = &hinge.element;
                if hinge.faces.iter().all(|&i| !state.membranes[i].torn)
                    && let Some(force) = hinge_stress(
                        gather(positions, e.ids),
                        angle,
                        self.material.bend * e.size * e.scale,
                    )
                {
                    accumulate(e.ids, force, gradient, diagonal);
                }
            }
        }
        for &[a, b] in &self.stitches {
            let force = self.material.stitch * (positions[a] - positions[b]);
            accumulate(
                [a, b],
                ([force, -force], 2.0 * self.material.stitch),
                gradient,
                diagonal,
            );
        }
        if self.material.soft_pins {
            for (binding, &target) in self.pins.iter().zip(targets) {
                let force = self.material.attachment * (binding.evaluate(positions) - target);
                for (i, w) in binding.ids.into_iter().zip(binding.weight) {
                    gradient[i] += w * force;
                    diagonal[i] += self.material.attachment * w.abs();
                }
            }
        }
        Ok(())
    }

    pub fn evolve_rest(
        &self,
        state: &mut BodyState,
        x: &[Vec3],
        cancel: &AtomicBool,
    ) -> Result<()> {
        let yield_strain = self.material.yield_strain;
        let flow = self.material.plastic_flow;
        let tear = self.material.tear_ratio;
        if yield_strain.is_none() && tear.is_none() {
            return Ok(());
        }
        for (i, (element, rest)) in self.membranes.iter().zip(&mut state.membranes).enumerate() {
            if i % 2048 == 0 {
                check_cancel(cancel)?;
            }
            if rest.torn {
                continue;
            }
            let deformed = gather(x, element.ids);
            let before = triangle_points(rest.basis);
            if tear.is_some_and(|r| {
                [[0, 1], [1, 2], [2, 0]].into_iter().any(|[a, b]| {
                    deformed[a].distance(deformed[b]) > r * before[a].distance(before[b])
                })
            }) {
                rest.torn = true;
            } else if let Some(limit) = yield_strain
                && strained(before, deformed, limit)
                && let Some((basis, _)) = triangle_basis(deformed)
            {
                rest.basis = rest.basis * (1.0 - flow) + basis * flow;
                rest.inverse = rest.basis.inverse();
            }
        }
        if let Some(limit) = yield_strain {
            for (i, (element, rest)) in self.volumes.iter().zip(&mut state.volumes).enumerate() {
                if i % 2048 == 0 {
                    check_cancel(cancel)?;
                }
                let deformed = gather(x, element.ids);
                if strained(tet_points(rest.basis), deformed, limit)
                    && let Some(basis) = intrinsic_tet(tetra_basis(deformed))
                {
                    let next = rest.basis * (1.0 - flow) + basis * flow;
                    let inverse = next.inverse();
                    if inverse.is_finite() {
                        rest.basis = next;
                        rest.inverse = inverse;
                    }
                }
            }
            for (hinge, rest) in self.hinges.iter().zip(&mut state.angles) {
                if hinge.faces.iter().all(|&i| !state.membranes[i].torn)
                    && let Some(angle) = dihedral_angle(gather(x, hinge.element.ids))
                {
                    let delta = angle_delta(angle, *rest);
                    if delta.abs() > limit {
                        *rest = angle_delta(*rest + flow * delta, 0.0);
                    }
                }
            }
        }
        Ok(())
    }

    pub fn frame(&self, state: &BodyState, points: &[Vec3]) -> BodyFrame {
        let x = &points[self.range.clone()];
        let vertices = match &self.skin {
            Some(skin) => skin.iter().map(|b| b.evaluate(x)).collect(),
            None => x.to_vec(),
        };
        let max_stretch = self
            .render_edges
            .iter()
            .map(|&(ids, rest)| {
                let [a, b] = gather(&vertices, ids);
                a.distance(b) / rest
            })
            .fold(0.0, f32::max);
        let torn_triangles = state
            .membranes
            .iter()
            .enumerate()
            .filter_map(|(i, r)| r.torn.then_some(i))
            .collect();
        BodyFrame {
            vertices,
            torn_triangles,
            max_stretch,
            solver_vertices: x.len(),
            elements: self.membranes.len() + self.volumes.len(),
        }
    }
}
