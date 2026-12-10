// SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
// SPDX-License-Identifier: GPL-3.0-or-later

mod cache;
mod cage;
mod collision;
mod elastic;
mod model;
mod network;
mod solver;
mod spatial;
#[cfg(test)]
mod tests;

pub use cache::{append_pc2_sample, pc2_header};
pub use network::{MAX_CHECKPOINT_BYTES, Network};
pub use solver::World;

use glam::Vec3;
use serde::{Deserialize, Serialize};
use std::{
    fmt::{Display, Formatter},
    sync::atomic::{AtomicBool, Ordering},
};

const MAX_POINTS: usize = 200_000;
const MAX_TRIANGLES: usize = 400_000;
const MIN_LENGTH: f32 = 1e-7;

#[derive(Debug, PartialEq, Eq)]
pub enum Error {
    Invalid(&'static str),
    Limit(&'static str),
    Numerical,
    Cancelled,
    Checkpoint(String),
}

impl Display for Error {
    fn fmt(&self, f: &mut Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Invalid(reason) => write!(f, "Invalid deformation input: {reason}"),
            Self::Limit(reason) => write!(f, "Deformation limit exceeded: {reason}"),
            Self::Numerical => f.write_str("Deformation diverged; frame was not applied"),
            Self::Cancelled => f.write_str("Deformation cancelled"),
            Self::Checkpoint(reason) => write!(f, "Invalid deformation checkpoint: {reason}"),
        }
    }
}

impl std::error::Error for Error {}

type Result<T> = std::result::Result<T, Error>;

fn check_cancel(cancel: &AtomicBool) -> Result<()> {
    if cancel.load(Ordering::Relaxed) {
        return Err(Error::Cancelled);
    }
    Ok(())
}

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Role {
    Cloth,
    SoftBody,
}

#[derive(Clone, Copy, Default, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Initialization {
    #[default]
    Adaptive,
    Inertial,
    Gravity,
}

#[derive(Clone, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Material {
    pub density: f32,
    pub stretch: f32,
    pub area: f32,
    pub bend: f32,
    pub preserve_rest_angles: bool,
    pub friction: f32,
    pub self_friction: f32,
    pub volume_density: f32,
    pub young: f32,
    pub poisson: f32,
    pub cage_resolution: u8,
    pub stitch: f32,
    pub soft_pins: bool,
    pub attachment: f32,
    pub yield_strain: Option<f32>,
    pub plastic_flow: f32,
    pub tear_ratio: Option<f32>,
}

impl Default for Material {
    fn default() -> Self {
        Self {
            density: 0.2,
            stretch: 12.0,
            area: 24.0,
            bend: 0.001,
            preserve_rest_angles: true,
            friction: 0.6,
            self_friction: 0.65,
            volume_density: 1_000.0,
            young: 100_000.0,
            poisson: 0.42,
            cage_resolution: 4,
            stitch: 10.0,
            soft_pins: false,
            attachment: 500.0,
            yield_strain: None,
            plastic_flow: 0.10,
            tear_ratio: None,
        }
    }
}

impl Material {
    fn validate(&self) -> Result<()> {
        let nonnegative = [
            self.stretch,
            self.area,
            self.bend,
            self.friction,
            self.self_friction,
            self.young,
            self.stitch,
            self.attachment,
        ];
        if nonnegative.into_iter().any(|v| !(0.0..=1e8).contains(&v))
            || !(1e-5..=1e5).contains(&self.density)
            || !(1e-5..=1e5).contains(&self.volume_density)
            || !(0.0..=0.49).contains(&self.poisson)
            || !(2..=14).contains(&self.cage_resolution)
            || !(0.0..=1.0).contains(&self.plastic_flow)
            || self
                .yield_strain
                .is_some_and(|x| !(0.001..=10.0).contains(&x))
            || self.tear_ratio.is_some_and(|x| !(1.01..=20.0).contains(&x))
        {
            return Err(Error::Invalid("material settings"));
        }
        Ok(())
    }
}

#[derive(Clone, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Settings {
    pub substeps: u8,
    pub iterations: u8,
    pub damping: f32,
    pub gravity: Vec3,
    pub wind: Vec3,
    pub body_radius: f32,
    pub body_stiffness: f32,
    pub self_collision: bool,
    pub self_radius: f32,
    pub self_stiffness: f32,
    pub friction_smoothing: f32,
    pub dat: bool,
    pub joint_dat: bool,
    pub query_radius: f32,
    pub dat_safety: f32,
    pub filter_rings: u8,
    pub reuse_contacts: bool,
    pub initialization: Initialization,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            substeps: 4,
            iterations: 6,
            damping: 0.5,
            gravity: Vec3::new(0.0, 0.0, -9.81),
            wind: Vec3::ZERO,
            body_radius: 0.004,
            body_stiffness: 2_000.0,
            self_collision: false,
            self_radius: 0.002,
            self_stiffness: 1_000.0,
            friction_smoothing: 0.01,
            dat: true,
            joint_dat: false,
            query_radius: 0.012,
            dat_safety: 0.85,
            filter_rings: 2,
            reuse_contacts: true,
            initialization: Initialization::Adaptive,
        }
    }
}

impl Settings {
    fn validate(&self) -> Result<()> {
        if !(1..=32).contains(&self.substeps)
            || !(1..=64).contains(&self.iterations)
            || !(0.0..=50.0).contains(&self.damping)
            || !finite_point(self.gravity)
            || !finite_point(self.wind)
            || !(1e-5..=1.0).contains(&self.body_radius)
            || !(1e-5..=1.0).contains(&self.self_radius)
            || !(0.0..=1e7).contains(&self.body_stiffness)
            || !(0.0..=1e7).contains(&self.self_stiffness)
            || !(1e-6..=1.0).contains(&self.friction_smoothing)
            || !(1e-5..=2.0).contains(&self.query_radius)
            || !(0.01..=1.0).contains(&self.dat_safety)
            || self.filter_rings > 4
        {
            return Err(Error::Invalid("solver settings"));
        }
        Ok(())
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BodyInput {
    pub role: Role,
    pub vertices: Vec<Vec3>,
    pub triangles: Vec<[usize; 3]>,
    #[serde(default)]
    pub loose_edges: Vec<[usize; 2]>,
    #[serde(default)]
    pub pins: Vec<usize>,
    #[serde(default)]
    pub stiffness_map: Vec<f32>,
    #[serde(default)]
    pub density_map: Vec<f32>,
    #[serde(default)]
    pub bend_map: Vec<f32>,
    #[serde(default)]
    pub material: Material,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ColliderInput {
    pub vertices: Vec<Vec3>,
    pub triangles: Vec<[usize; 3]>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct WorldInput {
    #[serde(default)]
    pub settings: Settings,
    pub bodies: Vec<BodyInput>,
    #[serde(default)]
    pub colliders: Vec<ColliderInput>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FrameInput {
    pub seconds: f32,
    pub pins: Vec<Vec<Vec3>>,
    pub colliders: Vec<Vec<Vec3>>,
}

#[derive(Debug, Serialize)]
pub struct BodyFrame {
    pub vertices: Vec<Vec3>,
    pub torn_triangles: Vec<usize>,
    pub max_stretch: f32,
    pub solver_vertices: usize,
    pub elements: usize,
}

#[derive(Debug, Serialize)]
pub struct Frame {
    pub number: u64,
    pub bodies: Vec<BodyFrame>,
}

fn finite_point(p: Vec3) -> bool {
    p.is_finite() && p.abs().max_element() <= 1e6
}

fn unique_indices<const N: usize>(ids: [usize; N], limit: usize) -> bool {
    ids.iter()
        .enumerate()
        .all(|(i, v)| *v < limit && !ids[..i].contains(v))
}

fn mesh_input(vertices: &[Vec3], tris: &[[usize; 3]]) -> Result<()> {
    if vertices.len() > MAX_POINTS || tris.len() > MAX_TRIANGLES {
        return Err(Error::Limit("mesh size"));
    }
    if vertices.is_empty()
        || tris.is_empty()
        || vertices.iter().any(|p| !finite_point(*p))
        || tris.iter().any(|&t| !unique_indices(t, vertices.len()))
    {
        return Err(Error::Invalid("mesh coordinates or triangle indices"));
    }
    Ok(())
}

fn map_value(map: &[f32], index: usize) -> f32 {
    map.get(index).copied().unwrap_or(1.0)
}

fn edge(a: usize, b: usize) -> [usize; 2] {
    [a.min(b), a.max(b)]
}

fn edges_of([a, b, c]: [usize; 3]) -> [[usize; 2]; 3] {
    [edge(a, b), edge(b, c), edge(c, a)]
}
