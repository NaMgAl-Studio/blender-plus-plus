// SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;

fn sheet(z: f32) -> Vec<Vec3> {
    vec![
        Vec3::new(-1.0, -1.0, z),
        Vec3::new(1.0, -1.0, z),
        Vec3::new(0.0, 1.0, z),
    ]
}

fn cloth(z: f32) -> BodyInput {
    BodyInput {
        role: Role::Cloth,
        vertices: sheet(z),
        triangles: vec![[0, 1, 2]],
        loose_edges: vec![],
        pins: vec![],
        stiffness_map: vec![],
        density_map: vec![],
        bend_map: vec![],
        material: Material::default(),
    }
}

fn cube(center: Vec3) -> BodyInput {
    BodyInput {
        role: Role::SoftBody,
        vertices: (0..8)
            .map(|i| {
                center + 0.1 * Vec3::new((i & 1) as f32, ((i >> 1) & 1) as f32, (i >> 2) as f32)
            })
            .collect(),
        triangles: vec![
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
        ],
        ..cloth(0.0)
    }
}

fn controls(seconds: f32, pins: Vec<Vec<Vec3>>, colliders: Vec<Vec<Vec3>>) -> FrameInput {
    FrameInput {
        seconds,
        pins,
        colliders,
    }
}

fn static_settings() -> Settings {
    Settings {
        gravity: Vec3::ZERO,
        damping: 0.0,
        substeps: 1,
        ..Settings::default()
    }
}

#[test]
fn pinned_cloth_falls_reset_is_exact_and_bad_frames_are_transactional() {
    let cancel = AtomicBool::new(false);
    let mut body = cloth(1.0);
    body.pins = vec![0];
    let mut world = World::new(
        WorldInput {
            bodies: vec![body],
            colliders: vec![],
            settings: Settings::default(),
        },
        None,
        &cancel,
    )
    .unwrap();
    let target = sheet(1.0)[0] + Vec3::X * 0.1;
    let step = || controls(1.0 / 24.0, vec![vec![target]], vec![]);
    assert_eq!(
        world
            .step(controls(0.0, vec![vec![target]], vec![]), &cancel)
            .unwrap_err(),
        Error::Invalid("frame duration, pins or collider coordinates")
    );
    cancel.store(true, Ordering::Relaxed);
    assert_eq!(world.step(step(), &cancel).unwrap_err(), Error::Cancelled);
    cancel.store(false, Ordering::Relaxed);
    let first = world.step(step(), &cancel).unwrap();
    assert_eq!(first.number, 1);
    assert_eq!(first.bodies[0].vertices[0], target);
    assert!(first.bodies[0].vertices[1].z < 1.0);
    assert_eq!(world.step(step(), &cancel).unwrap().number, 2);
    world.reset();
    let replay = world.step(step(), &cancel).unwrap();
    assert_eq!(replay.number, 1);
    assert_eq!(replay.bodies[0].vertices, first.bodies[0].vertices);
}

#[test]
fn numerical_failure_does_not_consume_a_frame_or_change_rest_state() {
    let cancel = AtomicBool::new(false);
    let settings = Settings {
        gravity: Vec3::Z * 100.0,
        initialization: Initialization::Gravity,
        ..static_settings()
    };
    let mut world = World::new(
        WorldInput {
            bodies: vec![cloth(999_999.0)],
            colliders: vec![],
            settings,
        },
        None,
        &cancel,
    )
    .unwrap();
    assert_eq!(
        world
            .step(controls(0.5, vec![vec![]], vec![]), &cancel)
            .unwrap_err(),
        Error::Numerical
    );
    let frame = world
        .step(controls(0.01, vec![vec![]], vec![]), &cancel)
        .unwrap();
    assert_eq!(frame.number, 1);
    assert_eq!(frame.bodies[0].vertices, sheet(999_999.0));
}

#[test]
fn soft_body_uses_a_volume_cage_with_embedded_pins() {
    let cancel = AtomicBool::new(false);
    let mut soft = cube(Vec3::Z);
    soft.pins = vec![7];
    let target = soft.vertices[7] + Vec3::new(0.012, 0.0, 0.024);
    let mut world = World::new(
        WorldInput {
            bodies: vec![soft],
            colliders: vec![],
            settings: Settings {
                iterations: 32,
                substeps: 2,
                ..static_settings()
            },
        },
        None,
        &cancel,
    )
    .unwrap();
    let result = world
        .step(controls(0.2, vec![vec![target]], vec![]), &cancel)
        .unwrap();
    let body = &result.bodies[0];
    assert_eq!(body.vertices.len(), 8);
    assert!(body.solver_vertices > body.vertices.len() && body.elements > body.solver_vertices);
    assert!(body.vertices[7].distance(target) < 1e-6);
    assert!(body.vertices[6].distance(cube(Vec3::Z).vertices[6]) > 1e-5);
    assert!(body.torn_triangles.is_empty());
}

#[test]
fn swept_contacts_stop_a_falling_sheet_and_joint_dat_pushes_it() {
    let cancel = AtomicBool::new(false);
    let floor = |z| ColliderInput {
        vertices: vec![
            Vec3::new(-4.0, -4.0, z),
            Vec3::new(4.0, -4.0, z),
            Vec3::new(0.0, 4.0, z),
        ],
        triangles: vec![[0, 1, 2]],
    };
    let initial = |dat| WorldInput {
        bodies: vec![cloth(0.2)],
        colliders: vec![floor(0.0)],
        settings: Settings {
            dat,
            gravity: Vec3::NEG_Z * 9.81,
            initialization: Initialization::Gravity,
            ..static_settings()
        },
    };
    for dat in [false, true] {
        let mut world = World::new(initial(dat), None, &cancel).unwrap();
        let frame = world
            .step(
                controls(0.5, vec![vec![]], vec![floor(0.0).vertices]),
                &cancel,
            )
            .unwrap();
        assert!(
            frame.bodies[0]
                .vertices
                .iter()
                .all(|p| if dat { p.z >= 0.0 } else { p.z < 0.0 })
        );
    }
    let mut world = World::new(
        WorldInput {
            bodies: vec![cloth(0.0)],
            colliders: vec![floor(-0.5)],
            settings: Settings {
                joint_dat: true,
                ..static_settings()
            },
        },
        None,
        &cancel,
    )
    .unwrap();
    let frame = world
        .step(
            controls(0.04, vec![vec![]], vec![floor(0.5).vertices]),
            &cancel,
        )
        .unwrap();
    assert!(frame.bodies[0].vertices.iter().all(|p| p.z >= 0.5));
}

#[test]
fn same_mesh_contact_can_be_enabled_and_coupled_objects_block_each_other() {
    let cancel = AtomicBool::new(false);
    let settings = Settings {
        gravity: Vec3::NEG_Z * 9.81,
        initialization: Initialization::Gravity,
        ..static_settings()
    };
    for enabled in [false, true] {
        let mut layers = cloth(0.0);
        layers.vertices.extend(sheet(0.1));
        layers.triangles.push([3, 4, 5]);
        layers.pins = vec![0, 1, 2];
        let mut world = World::new(
            WorldInput {
                bodies: vec![layers],
                colliders: vec![],
                settings: Settings {
                    self_collision: enabled,
                    ..settings.clone()
                },
            },
            None,
            &cancel,
        )
        .unwrap();
        let frame = world
            .step(controls(0.4, vec![sheet(0.0)], vec![]), &cancel)
            .unwrap();
        assert!(
            frame.bodies[0].vertices[3..]
                .iter()
                .all(|p| (p.z >= 0.0) == enabled)
        );
    }
    let mut base = cloth(0.0);
    base.pins = vec![0, 1, 2];
    let mut world = World::new(
        WorldInput {
            bodies: vec![base, cube(Vec3::Z * 0.13)],
            colliders: vec![],
            settings,
        },
        None,
        &cancel,
    )
    .unwrap();
    let frame = world
        .step(controls(0.4, vec![sheet(0.0), vec![]], vec![]), &cancel)
        .unwrap();
    assert_eq!(frame.bodies[0].vertices, sheet(0.0));
    assert!(frame.bodies[1].vertices.iter().all(|p| p.z >= 0.0));
    assert!(frame.bodies[1].vertices[0].z < 0.13);
}

#[test]
fn tears_are_irreversible_until_reset_and_only_discard_original_face_indices() {
    let cancel = AtomicBool::new(false);
    let mut body = cloth(0.0);
    body.vertices.push(Vec3::new(2.0, 1.0, 0.0));
    body.triangles.push([1, 3, 2]);
    body.pins = vec![0, 1, 2, 3];
    body.material.tear_ratio = Some(1.5);
    let rest = body.vertices.clone();
    let mut target = rest.clone();
    target[0].x -= 3.0;
    let mut world = World::new(
        WorldInput {
            bodies: vec![body],
            colliders: vec![],
            settings: static_settings(),
        },
        None,
        &cancel,
    )
    .unwrap();
    let tear = world
        .step(controls(0.1, vec![target], vec![]), &cancel)
        .unwrap();
    assert_eq!(tear.bodies[0].torn_triangles, [0]);
    assert!(tear.bodies[0].max_stretch > 2.0);
    let relaxed = world
        .step(controls(0.1, vec![rest.clone()], vec![]), &cancel)
        .unwrap();
    assert_eq!(relaxed.bodies[0].torn_triangles, [0]);
    world.reset();
    assert!(
        world
            .step(controls(0.1, vec![rest], vec![]), &cancel)
            .unwrap()
            .bodies[0]
            .torn_triangles
            .is_empty()
    );
}

#[test]
fn plastic_cloth_updates_the_stress_free_rest_shape() {
    use crate::model::Body;

    let cancel = AtomicBool::new(false);
    let mut body = cloth(0.0);
    body.material.yield_strain = Some(0.1);
    body.material.plastic_flow = 1.0;
    let mut built = Body::build(body, 0, None, &cancel).unwrap();
    built.points[1].x += 0.5;
    let stress = |state| {
        let mut gradient = [Vec3::ZERO; 3];
        built
            .body
            .stress(
                state,
                &built.points,
                &[],
                &mut gradient,
                &mut [0.0; 3],
                &cancel,
            )
            .unwrap();
        gradient.iter().map(|g| g.length()).sum::<f32>()
    };
    let initial = built.state.clone();
    assert!(stress(&initial) > 1.0);
    built
        .body
        .evolve_rest(&mut built.state, &built.points, &cancel)
        .unwrap();
    assert!(stress(&built.state) < 1e-4);
    assert!(stress(&initial) > 1.0);
}

#[test]
fn stitches_and_soft_attachments_exert_forces_without_locking_vertices() {
    let cancel = AtomicBool::new(false);
    for stiffness in [0.0, 250.0] {
        let mut body = cloth(0.0);
        body.vertices.extend(sheet(0.1));
        body.triangles.push([3, 4, 5]);
        body.pins = vec![2];
        body.loose_edges = vec![[0, 3]];
        body.material = Material {
            stretch: 0.0,
            area: 0.0,
            stitch: stiffness,
            soft_pins: true,
            attachment: stiffness,
            ..Material::default()
        };
        let target = body.vertices[2] + Vec3::Z;
        let mut world = World::new(
            WorldInput {
                bodies: vec![body],
                colliders: vec![],
                settings: Settings {
                    dat: false,
                    ..static_settings()
                },
            },
            None,
            &cancel,
        )
        .unwrap();
        let frame = world
            .step(controls(0.1, vec![vec![target]], vec![]), &cancel)
            .unwrap();
        let p = &frame.bodies[0].vertices;
        if stiffness > 0.0 {
            assert!(p[0].distance(p[3]) < 0.04);
            assert!((0.4..0.99).contains(&p[2].z));
        } else {
            assert_eq!(p[0].distance(p[3]), 0.1);
            assert_eq!(p[2].z, 0.0);
        }
    }
}

#[test]
fn wind_moves_a_sheet_and_density_weights_change_its_response() {
    let cancel = AtomicBool::new(false);
    let mut body = cloth(0.0);
    body.material = Material {
        stretch: 0.0,
        area: 0.0,
        ..Material::default()
    };
    body.density_map = vec![1.0, 2.0, 4.0];
    let mut world = World::new(
        WorldInput {
            bodies: vec![body],
            colliders: vec![],
            settings: Settings {
                wind: Vec3::Z * 3.0,
                ..static_settings()
            },
        },
        None,
        &cancel,
    )
    .unwrap();
    let frame = world
        .step(controls(0.1, vec![vec![]], vec![]), &cancel)
        .unwrap();
    let output = &frame.bodies[0].vertices;
    assert!(output[0].z > output[1].z && output[1].z > output[2].z && output[2].z > 0.0);
}

#[test]
fn invalid_topology_and_inconsistent_maps_are_rejected_before_solving() {
    let cancel = AtomicBool::new(false);
    let try_body = |body| {
        World::new(
            WorldInput {
                bodies: vec![body],
                colliders: vec![],
                settings: Settings::default(),
            },
            None,
            &cancel,
        )
        .unwrap_err()
    };
    assert_eq!(
        try_body(BodyInput {
            triangles: vec![[0, 1, 3]],
            ..cloth(0.0)
        }),
        Error::Invalid("mesh coordinates or triangle indices")
    );
    assert_eq!(
        try_body(BodyInput {
            pins: vec![0, 0],
            ..cloth(0.0)
        }),
        Error::Invalid("duplicate or out-of-range pin")
    );
    assert_eq!(
        try_body(BodyInput {
            bend_map: vec![0.5],
            ..cloth(0.0)
        }),
        Error::Invalid("vertex group map size or weight")
    );
    assert_eq!(
        try_body(BodyInput {
            loose_edges: vec![[0, 1]],
            ..cloth(0.0)
        }),
        Error::Invalid("loose edge is duplicated or belongs to a face")
    );
}
