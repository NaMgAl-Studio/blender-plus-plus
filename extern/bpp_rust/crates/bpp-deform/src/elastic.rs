// SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
// SPDX-License-Identifier: GPL-3.0-or-later

use crate::{MIN_LENGTH, Material};
use glam::{Mat2, Mat3, Vec2, Vec3};
use std::f32::consts::{PI, TAU};

pub(crate) fn triangle_basis([a, b, c]: [Vec3; 3]) -> Option<(Mat2, f32)> {
    let e = b - a;
    let tangent = e.try_normalize()?;
    let d = c - a;
    let width = e.length();
    let height = (d - tangent * tangent.dot(d)).length();
    (width > MIN_LENGTH && height > MIN_LENGTH).then(|| {
        (
            Mat2::from_cols(Vec2::new(width, 0.0), Vec2::new(tangent.dot(d), height)),
            width * height * 0.5,
        )
    })
}

pub(crate) fn tetra_basis([a, b, c, d]: [Vec3; 4]) -> Mat3 {
    Mat3::from_cols(b - a, c - a, d - a)
}

pub(crate) fn triangle_stress(
    points: [Vec3; 3],
    inverse: Mat2,
    area: f32,
    mu: f32,
    bulk: f32,
) -> ([Vec3; 3], f32) {
    let a = points[1] - points[0];
    let b = points[2] - points[0];
    let f = |v: Vec2| a * v.x + b * v.y;
    let (f0, f1) = (f(inverse.x_axis), f(inverse.y_axis));
    let n = f0.cross(f1);
    let j = n.length().max(1e-10);
    let tension = (bulk * (j - 1.0) - mu) / j;
    let p0 = area * (mu * f0 + tension * f1.cross(n));
    let p1 = area * (mu * f1 + tension * n.cross(f0));
    let g1 = p0 * inverse.x_axis.x + p1 * inverse.y_axis.x;
    let g2 = p0 * inverse.x_axis.y + p1 * inverse.y_axis.y;
    let size = inverse.x_axis.length_squared() + inverse.y_axis.length_squared();
    let stiffness = 4.0 * area * size * (mu + bulk * j.max(1.0));
    ([-g1 - g2, g1, g2], stiffness)
}

pub(crate) fn tetra_stress(
    points: [Vec3; 4],
    inverse: Mat3,
    volume: f32,
    material: &Material,
    scale: f32,
) -> ([Vec3; 4], f32) {
    let nu = material.poisson;
    let mu = material.young * scale / (2.0 * (1.0 + nu));
    let lambda = material.young * scale * nu / ((1.0 + nu) * (1.0 - 2.0 * nu)) + mu;
    let f = tetra_basis(points) * inverse;
    let cofactors = Mat3::from_cols(
        f.y_axis.cross(f.z_axis),
        f.z_axis.cross(f.x_axis),
        f.x_axis.cross(f.y_axis),
    );
    let pressure = lambda * (f.determinant() - 1.0) - mu;
    let forces = (f * mu + cofactors * pressure) * inverse.transpose() * volume;
    let (a, b, c) = (forces.x_axis, forces.y_axis, forces.z_axis);
    let size = inverse.x_axis.length_squared()
        + inverse.y_axis.length_squared()
        + inverse.z_axis.length_squared();
    let stiffness = 4.0 * volume * size * (mu + lambda * f.determinant().abs().max(1.0));
    ([-a - b - c, a, b, c], stiffness)
}

fn dihedral([a, b, c, d]: [Vec3; 4]) -> Option<(Vec3, Vec3, Vec3)> {
    let first = (c - a).cross(d - a);
    let second = (d - b).cross(c - b);
    let edge = d - c;
    (first.length() > MIN_LENGTH && second.length() > MIN_LENGTH && edge.length() > MIN_LENGTH)
        .then_some((first, second, edge))
}

pub(crate) fn dihedral_angle(points: [Vec3; 4]) -> Option<f32> {
    let (a, b, e) = dihedral(points)?;
    Some(e.normalize().dot(a.cross(b)).atan2(a.dot(b)))
}

pub(crate) fn angle_delta(angle: f32, rest: f32) -> f32 {
    (angle - rest + PI).rem_euclid(TAU) - PI
}

pub(crate) fn hinge_stress(points: [Vec3; 4], rest: f32, weight: f32) -> Option<([Vec3; 4], f32)> {
    let [a, b, c, d] = points;
    let (n0, n1, axis) = dihedral(points)?;
    let (u, v, t) = (n0.normalize(), n1.normalize(), axis.normalize());
    let cross = u.cross(v);
    let sin = t.dot(cross);
    let cos = u.dot(v);
    let scale = weight * angle_delta(sin.atan2(cos), rest) / (sin * sin + cos * cos).max(1e-12);
    let dc = -sin * scale;
    let ds = cos * scale;
    let projected = |x: Vec3, n: Vec3, length: f32| (x - n * x.dot(n)) / length;
    let da = projected(dc * v + ds * v.cross(t), u, n0.length());
    let db = projected(dc * u + ds * t.cross(u), v, n1.length());
    let de = projected(ds * cross, t, axis.length());
    let g0 = (d - a).cross(da);
    let g1 = da.cross(c - a);
    let g2 = (c - b).cross(db);
    let g3 = db.cross(d - b);
    let stiffness = 4.0
        * weight
        * axis.length_squared()
        * (n0.length_squared().recip() + n1.length_squared().recip());
    Some(([-g0 - g1, -g2 - g3, g0 + g3 - de, g1 + g2 + de], stiffness))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn finite_difference<const N: usize>(
        points: [Vec3; N],
        grad: [Vec3; N],
        energy: impl Fn([Vec3; N]) -> f32,
    ) {
        let step = 0.001;
        for i in 0..N {
            for j in 0..3 {
                let mut plus = points;
                let mut minus = points;
                plus[i][j] += step;
                minus[i][j] -= step;
                let expected = (energy(plus) - energy(minus)) / (2.0 * step);
                assert!(
                    (grad[i][j] - expected).abs() < 0.008,
                    "{} != {expected}",
                    grad[i][j]
                );
            }
        }
    }

    #[test]
    fn membrane_and_hinge_gradients_match_energy() {
        let pts = [Vec3::ZERO, Vec3::X * 1.1, Vec3::new(0.2, 0.9, 0.1)];
        finite_difference(
            pts,
            triangle_stress(pts, Mat2::IDENTITY, 0.5, 2.0, 5.0).0,
            |p| {
                let a = p[1] - p[0];
                let b = p[2] - p[0];
                let strain = a.cross(b).length() - 1.0;
                0.5 * (a.length_squared() + b.length_squared() + 2.5 * strain * strain
                    - 2.0 * strain)
            },
        );
        let hinge = [Vec3::Y, Vec3::new(0.2, -1.0, 0.5), Vec3::ZERO, Vec3::X];
        finite_difference(hinge, hinge_stress(hinge, 0.2, 2.0).unwrap().0, |p| {
            angle_delta(dihedral_angle(p).unwrap(), 0.2).powi(2)
        });
    }

    #[test]
    fn tet_gradient_matches_stable_neo_hookean_energy() {
        let pts = [Vec3::ZERO, Vec3::X * 1.1, Vec3::Y, Vec3::new(0.0, 0.2, 0.9)];
        let material = Material {
            young: 8.0,
            poisson: 0.0,
            ..Material::default()
        };
        finite_difference(
            pts,
            tetra_stress(pts, Mat3::IDENTITY, 1.0 / 6.0, &material, 1.0).0,
            |p| {
                let f = tetra_basis(p);
                let j = f.determinant();
                (f.x_axis.length_squared()
                    + f.y_axis.length_squared()
                    + f.z_axis.length_squared()
                    + (j - 2.0).powi(2))
                    / 3.0
            },
        );
    }
}
