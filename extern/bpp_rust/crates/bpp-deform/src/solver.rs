// SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
// SPDX-License-Identifier: GPL-3.0-or-later

use crate::{
    Error, Frame, FrameInput, Initialization, MAX_POINTS, MAX_TRIANGLES, Network, Result, Settings,
    WorldInput, check_cancel,
    collision::{ContactCache, ContactMesh, Surface},
    finite_point, mesh_input,
    model::{Body, BodyState, BuiltBody, gather},
};
use glam::Vec3;
use std::{fmt, ops::Range, sync::atomic::AtomicBool};

const MAX_OBJECTS: usize = 64;
const MAX_FILTER_LINKS: usize = 4_000_000;

struct Collider {
    range: Range<usize>,
    faces: Vec<[usize; 3]>,
}

#[derive(Clone)]
struct State {
    frame: u64,
    points: Vec<Vec3>,
    velocity: Vec<Vec3>,
    previous_velocity: Vec<Vec3>,
    pin_targets: Vec<Vec<Vec3>>,
    bodies: Vec<BodyState>,
}

/// A coupled simulation in Blender's Z-up world space. Each accepted call to `step` advances
/// one complete frame; failed or cancelled calls leave positions, velocities and rest state intact.
pub struct World {
    settings: Settings,
    network: Option<Network>,
    bodies: Vec<Body>,
    colliders: Vec<Collider>,
    mass: Vec<f32>,
    mobility: Vec<f32>,
    owners: Vec<usize>,
    surfaces: Vec<Surface>,
    filters: Vec<Vec<usize>>,
    initial: State,
    state: State,
}

impl fmt::Debug for World {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("World")
            .field("frame", &self.state.frame)
            .field("bodies", &self.bodies.len())
            .field("colliders", &self.colliders.len())
            .finish_non_exhaustive()
    }
}

fn append_filters(
    output: &mut [Vec<usize>],
    adjacency: &[Vec<usize>],
    offset: usize,
    rings: u8,
    remaining: &mut usize,
    cancel: &AtomicBool,
) -> Result<()> {
    if rings == 0 {
        return Ok(());
    }
    let mut seen = vec![0; adjacency.len()];
    for i in 0..adjacency.len() {
        if i % 128 == 0 {
            check_cancel(cancel)?;
        }
        let tag = i + 1;
        seen[i] = tag;
        let mut visit = vec![i];
        let mut from = 0;
        for _ in 0..rings {
            let until = visit.len();
            if from == until {
                break;
            }
            for j in from..until {
                for &neighbor in &adjacency[visit[j]] {
                    if seen[neighbor] != tag {
                        seen[neighbor] = tag;
                        *remaining = remaining
                            .checked_sub(1)
                            .ok_or(Error::Limit("contact filter links"))?;
                        visit.push(neighbor);
                    }
                }
            }
            from = until;
        }
        let filter = &mut output[offset + i];
        filter.extend(visit[1..].iter().map(|&j| offset + j));
        filter.sort_unstable();
    }
    Ok(())
}

fn ensure_points(points: &[Vec3]) -> Result<()> {
    if points.iter().any(|&p| !finite_point(p)) {
        return Err(Error::Numerical);
    }
    Ok(())
}

impl World {
    pub fn new(input: WorldInput, network: Option<Network>, cancel: &AtomicBool) -> Result<Self> {
        check_cancel(cancel)?;
        let WorldInput {
            settings,
            bodies,
            colliders,
        } = input;
        settings.validate()?;
        if bodies.is_empty() {
            return Err(Error::Invalid("expected at least one deforming mesh"));
        }
        if bodies.len() + colliders.len() > MAX_OBJECTS {
            return Err(Error::Limit("objects per simulation"));
        }
        let input_points = bodies
            .iter()
            .map(|b| b.vertices.len())
            .chain(colliders.iter().map(|b| b.vertices.len()))
            .sum::<usize>();
        let input_faces = bodies
            .iter()
            .map(|b| b.triangles.len())
            .chain(colliders.iter().map(|b| b.triangles.len()))
            .sum::<usize>();
        if input_points > MAX_POINTS || input_faces > MAX_TRIANGLES {
            return Err(Error::Limit("combined input topology"));
        }
        let mut state = State {
            frame: 0,
            points: Vec::new(),
            velocity: Vec::new(),
            previous_velocity: Vec::new(),
            pin_targets: Vec::new(),
            bodies: Vec::new(),
        };
        let mut world_bodies = Vec::with_capacity(bodies.len());
        let mut world_colliders = Vec::with_capacity(colliders.len());
        let mut mass = Vec::new();
        let mut mobility = Vec::new();
        let mut owners = Vec::new();
        let mut surfaces = Vec::new();
        let mut filters = Vec::new();
        let mut remaining_filters = MAX_FILTER_LINKS;
        let mut face_count = 0;
        for input in bodies {
            let index = world_bodies.len();
            let offset = state.points.len();
            let BuiltBody {
                body,
                points,
                mass: body_mass,
                adjacency,
                state: rest,
            } = Body::build(input, offset, network.as_ref(), cancel)?;
            face_count += body.surface_count();
            if body.range.end > MAX_POINTS || face_count > MAX_TRIANGLES {
                return Err(Error::Limit("combined simulation topology"));
            }
            ensure_points(&points)?;
            if settings.self_collision {
                filters.resize_with(body.range.end, Vec::new);
                append_filters(
                    &mut filters,
                    &adjacency,
                    offset,
                    settings.filter_rings,
                    &mut remaining_filters,
                    cancel,
                )?;
            }
            owners.resize(body.range.end, index);
            surfaces.push(Surface {
                movable: true,
                friction: body.material.friction,
                self_friction: body.material.self_friction,
            });
            mobility.extend(
                body_mass.iter().zip(&body.locked).map(
                    |(m, &locked)| {
                        if locked { 0.0 } else { m.recip() }
                    },
                ),
            );
            mass.extend(body_mass);
            state
                .pin_targets
                .push(body.pins.iter().map(|p| p.evaluate(&points)).collect());
            state.bodies.push(rest);
            state.points.extend(points);
            world_bodies.push(body);
        }
        state.velocity.resize(mass.len(), Vec3::ZERO);
        state.previous_velocity = state.velocity.clone();
        for collider in colliders {
            check_cancel(cancel)?;
            mesh_input(&collider.vertices, &collider.triangles)?;
            let start = state.points.len();
            let end = start + collider.vertices.len();
            face_count += collider.triangles.len();
            if end > MAX_POINTS || face_count > MAX_TRIANGLES {
                return Err(Error::Limit("combined simulation topology"));
            }
            state.points.extend(collider.vertices);
            owners.resize(end, surfaces.len());
            surfaces.push(Surface {
                movable: false,
                friction: 0.0,
                self_friction: 0.0,
            });
            world_colliders.push(Collider {
                range: start..end,
                faces: collider
                    .triangles
                    .into_iter()
                    .map(|f| f.map(|i| start + i))
                    .collect(),
            });
        }
        check_cancel(cancel)?;
        Ok(Self {
            settings,
            network,
            bodies: world_bodies,
            colliders: world_colliders,
            mass,
            mobility,
            owners,
            surfaces,
            filters,
            initial: state.clone(),
            state,
        })
    }

    pub fn reset(&mut self) {
        self.state.clone_from(&self.initial);
    }

    pub fn step(&mut self, input: FrameInput, cancel: &AtomicBool) -> Result<Frame> {
        check_cancel(cancel)?;
        if !(1e-5..=1.0).contains(&input.seconds)
            || input.pins.len() != self.bodies.len()
            || input.colliders.len() != self.colliders.len()
            || input
                .pins
                .iter()
                .zip(&self.bodies)
                .any(|(p, b)| p.len() != b.pins.len())
            || input
                .colliders
                .iter()
                .zip(&self.colliders)
                .any(|(p, c)| p.len() != c.range.len())
            || input
                .pins
                .iter()
                .chain(&input.colliders)
                .flatten()
                .any(|&p| !finite_point(p))
        {
            return Err(Error::Invalid(
                "frame duration, pins or collider coordinates",
            ));
        }
        let mut next = self.state.clone();
        let dt = input.seconds / f32::from(self.settings.substeps);
        for i in 1..=self.settings.substeps {
            let fraction = f32::from(i) / f32::from(self.settings.substeps);
            let pins: Vec<Vec<Vec3>> = self
                .state
                .pin_targets
                .iter()
                .zip(&input.pins)
                .map(|(old, new)| {
                    old.iter()
                        .zip(new)
                        .map(|(a, &b)| {
                            if fraction == 1.0 {
                                b
                            } else {
                                a.lerp(b, fraction)
                            }
                        })
                        .collect()
                })
                .collect();
            let mut controls = next.points.clone();
            for (c, target) in self.colliders.iter().zip(&input.colliders) {
                for ((dst, old), &end) in controls[c.range.clone()]
                    .iter_mut()
                    .zip(&self.state.points[c.range.clone()])
                    .zip(target)
                {
                    *dst = if fraction == 1.0 {
                        end
                    } else {
                        old.lerp(end, fraction)
                    };
                }
            }
            self.substep(&mut next, controls, &pins, dt, cancel)?;
        }
        next.frame = next
            .frame
            .checked_add(1)
            .ok_or(Error::Limit("frame counter"))?;
        next.pin_targets = input.pins;
        let bodies: Vec<_> = self
            .bodies
            .iter()
            .zip(&next.bodies)
            .map(|(body, rest)| body.frame(rest, &next.points))
            .collect();
        for body in &bodies {
            ensure_points(&body.vertices)?;
            if !body.max_stretch.is_finite() {
                return Err(Error::Numerical);
            }
        }
        check_cancel(cancel)?;
        let number = next.frame;
        self.state = next;
        Ok(Frame { number, bodies })
    }

    fn contact_mesh<'a>(&'a self, state: &State) -> Option<ContactMesh<'a>> {
        if self.surfaces.len() == 1 && !self.settings.self_collision {
            return None;
        }
        let faces = self
            .bodies
            .iter()
            .zip(&state.bodies)
            .flat_map(|(b, r)| b.faces(r).map(|f| f.map(|i| b.range.start + i)))
            .chain(self.colliders.iter().flat_map(|c| c.faces.iter().copied()))
            .collect();
        Some(ContactMesh::new(
            faces,
            &self.owners,
            &self.surfaces,
            &self.filters,
            &self.settings,
        ))
    }

    fn prescribe(&self, x: &mut [Vec3], pins: &[Vec<Vec3>]) {
        for (b, targets) in self.bodies.iter().zip(pins) {
            let range = b.range.clone();
            b.prescribe(&mut x[range.clone()], targets, &self.mobility[range]);
        }
    }

    fn project(
        &self,
        mesh: Option<&ContactMesh<'_>>,
        start: &[Vec3],
        proposed: &mut [Vec3],
        cancel: &AtomicBool,
    ) -> Result<()> {
        ensure_points(proposed)?;
        let Some(mesh) = mesh.filter(|_| self.settings.dat) else {
            return Ok(());
        };
        let contacts = mesh.contacts(start, proposed, 0.0, cancel)?;
        let mut fractions = vec![1.0; self.mass.len()];
        for (i, contact) in contacts.iter().enumerate() {
            if i % 2048 == 0 {
                check_cancel(cancel)?;
            }
            contact.truncate(
                start,
                proposed,
                &self.mobility,
                self.settings.dat_safety,
                &mut fractions,
            );
        }
        for (i, fraction) in fractions.into_iter().enumerate() {
            if fraction < 1.0 {
                proposed[i] = start[i].lerp(proposed[i], fraction);
            }
        }
        if self.settings.joint_dat {
            for (i, contact) in contacts.iter().enumerate() {
                if i % 2048 == 0 {
                    check_cancel(cancel)?;
                }
                contact.push_moving_collider(start, proposed, &self.mobility);
            }
        }
        ensure_points(proposed)
    }

    fn substep(
        &self,
        state: &mut State,
        mut candidate: Vec<Vec3>,
        pins: &[Vec<Vec3>],
        dt: f32,
        cancel: &AtomicBool,
    ) -> Result<()> {
        check_cancel(cancel)?;
        let mesh = self.contact_mesh(state);
        let start = &state.points;
        let n = self.mass.len();
        let damping = (-self.settings.damping * dt).exp();
        let g = self.settings.gravity;
        let down = g.normalize_or_zero();
        let gravity_step = g * (dt * dt);
        let mut inertial = Vec::with_capacity(n);
        for (i, p) in candidate[..n].iter_mut().enumerate() {
            let predicted = start[i] + state.velocity[i] * (dt * damping);
            inertial.push(predicted);
            *p = predicted
                + match self.settings.initialization {
                    Initialization::Inertial => Vec3::ZERO,
                    Initialization::Gravity => gravity_step,
                    Initialization::Adaptive => {
                        let change =
                            (state.velocity[i] - state.previous_velocity[i]).dot(down) * dt;
                        down * change.clamp(0.0, gravity_step.length())
                    }
                };
        }
        self.prescribe(&mut candidate, pins);
        self.project(mesh.as_ref(), start, &mut candidate, cancel)?;

        let mut external: Vec<_> = self.mass.iter().map(|&m| m * g).collect();
        if self.settings.wind != Vec3::ZERO {
            for (body, rest) in self.bodies.iter().zip(&state.bodies) {
                for (i, face) in body.faces(rest).enumerate() {
                    if i % 2048 == 0 {
                        check_cancel(cancel)?;
                    }
                    let ids = face.map(|i| i + body.range.start);
                    let [a, b, c] = gather(start, ids);
                    let normal_times_area = 0.5 * (b - a).cross(c - a);
                    let velocity = gather(&state.velocity, ids).into_iter().sum::<Vec3>() / 3.0;
                    let speed =
                        (self.settings.wind - velocity).dot(normal_times_area.normalize_or_zero());
                    let pressure = normal_times_area * (speed * speed.abs() / 6.0);
                    for j in ids {
                        external[j] += pressure;
                    }
                }
            }
        }
        let diagonal_mass: Vec<_> = self.mass.iter().map(|m| m / (dt * dt)).collect();
        let mut gradient = vec![Vec3::ZERO; n];
        let mut diagonal = vec![0.0; n];
        let mut cache: Option<ContactCache> = None;
        for _ in 0..self.settings.iterations {
            check_cancel(cancel)?;
            diagonal.copy_from_slice(&diagonal_mass);
            for i in 0..n {
                gradient[i] = (candidate[i] - inertial[i]) * diagonal_mass[i] - external[i];
            }
            for ((b, rest), targets) in self.bodies.iter().zip(&state.bodies).zip(pins) {
                let range = b.range.clone();
                b.stress(
                    rest,
                    &candidate[range.clone()],
                    targets,
                    &mut gradient[range.clone()],
                    &mut diagonal[range],
                    cancel,
                )?;
            }
            if let Some(mesh) = &mesh {
                if !self.settings.reuse_contacts
                    || !cache.as_ref().is_some_and(|c| c.contains(&candidate))
                {
                    cache = Some(ContactCache::new(mesh, &candidate, cancel)?);
                }
                if let Some(cache) = &cache {
                    for (i, contact) in cache.contacts().iter().enumerate() {
                        if i % 2048 == 0 {
                            check_cancel(cancel)?;
                        }
                        contact.forces(
                            &candidate,
                            start,
                            self.settings.friction_smoothing,
                            &mut gradient,
                            &mut diagonal,
                        );
                    }
                }
            }
            if gradient.iter().any(|g| !g.is_finite()) || diagonal.iter().any(|d| !d.is_finite()) {
                return Err(Error::Numerical);
            }
            let mut proposal = candidate.clone();
            if let Some(network) = &self.network {
                for (body, rest) in self.bodies.iter().zip(&mut state.bodies) {
                    let range = body.range.clone();
                    if let (Some(graph), Some(history)) = (&body.graph, &mut rest.history) {
                        let update = network.infer(
                            &gradient[range.clone()],
                            &body.locked,
                            graph,
                            history,
                            cancel,
                        )?;
                        for (p, delta) in proposal[range].iter_mut().zip(update) {
                            *p += delta;
                        }
                    }
                }
            } else {
                for i in 0..n {
                    if self.mobility[i] != 0.0 {
                        proposal[i] -= (0.8 / diagonal[i]) * gradient[i];
                    }
                }
            }
            self.prescribe(&mut proposal, pins);
            self.project(mesh.as_ref(), &candidate, &mut proposal, cancel)?;
            for (b, rest) in self.bodies.iter().zip(&mut state.bodies) {
                if let Some(history) = &mut rest.history {
                    let range = b.range.clone();
                    for ((displacement, a), b) in history
                        .update
                        .iter_mut()
                        .zip(&candidate[range.clone()])
                        .zip(&proposal[range])
                    {
                        *displacement = *b - *a;
                    }
                }
            }
            candidate = proposal;
        }
        for (b, rest) in self.bodies.iter().zip(&mut state.bodies) {
            b.evolve_rest(rest, &candidate[b.range.clone()], cancel)?;
        }
        state.previous_velocity.copy_from_slice(&state.velocity);
        for i in 0..n {
            state.velocity[i] = (candidate[i] - start[i]) / dt;
        }
        state.points = candidate;
        Ok(())
    }
}
