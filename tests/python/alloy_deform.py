# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

from hashlib import sha256
import json
from os import environ
from pathlib import Path
import struct
import tempfile
import time
import unittest
from unittest.mock import patch

import _alloy
import bpy
from bpy_extras.alloy_deform import Run


class AlloyDeformTest(unittest.TestCase):
    def setUp(self):
        self.context = bpy.context
        self.scene = self.context.scene
        for obj in list(self.scene.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        self.scene.frame_start = 5
        self.scene.frame_end = 8
        self.scene.use_gravity = True
        self.scene.frame_set(19, subframe=0.25)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.scene.alloy_deform.cache_directory = self.directory.name

    def mesh(self, name, vertices, faces, role='OFF'):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        self.scene.collection.objects.link(obj)
        obj.alloy_deform.role = role
        return obj

    def output(self, before):
        collection, = set(self.scene.collection.children) - before
        obj, = collection.objects
        return obj

    def evaluated(self, obj, frame):
        self.scene.frame_set(frame)
        return obj.evaluated_get(self.context.evaluated_depsgraph_get())

    def simulate(self):
        run = Run(self.context, 'PREVIEW')
        try:
            run.open(self.context)
            deadline = time.monotonic() + 10.0
            while not run.finished:
                self.assertLess(time.monotonic(), deadline, "Deformation worker did not finish")
                if not run.tick(self.context) and run.waiting:
                    time.sleep(0.002)
            return run.draw_data
        finally:
            run.close()

    def test_neural_mode_uses_the_bundled_model_without_an_override(self):
        self.mesh("Neural Sheet", [(0, 0, 1), (1, 0, 1), (0, 1, 1)], [(0, 1, 2)], 'CLOTH')
        settings = self.scene.alloy_deform
        elastic = self.simulate()
        settings.use_neural = True
        try:
            neural = self.simulate()
            self.assertNotEqual(neural, elastic)
            self.assertLess(neural[0][0][1][2], 1.0)

            model_dir = bpy.utils.system_resource('DATAFILES', path="models/deform")
            self.assertTrue(model_dir, "The checkpoint installation is missing")
            weights = (Path(model_dir) / "learned_optimizer.npz").read_bytes()
            user_models = Path(self.directory.name) / "models" / "deform"
            user_models.mkdir(parents=True)
            with patch.dict(environ, BLENDER_USER_DATAFILES=self.directory.name):
                self.assertEqual(self.simulate(), neural)
                (user_models / "learned_optimizer.npz").write_bytes(weights + b"\0")
                with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                    self.simulate()

            override = Path(self.directory.name) / "override.npz"
            override.write_bytes(weights)
            settings.checkpoint = str(override)
            settings.sha256 = sha256(weights).hexdigest()
            self.assertEqual(self.simulate(), neural)
            settings.sha256 = "0" * 64
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                self.simulate()
        finally:
            settings.use_neural = False
            settings.checkpoint = settings.sha256 = ""

    def test_material_maps_scale_zero_and_partial_weights_without_affecting_pins(self):
        cloth = self.mesh("Painted Sheet", [(0, 0, 1), (1, 0, 1), (0, 1, 1)], [(0, 1, 2)], 'CLOTH')
        group = cloth.vertex_groups.new(name="Paint")
        group.add([1], 0.5, 'REPLACE')
        group.add([2], 1.0, 'REPLACE')
        settings = cloth.alloy_deform
        settings.stiffness_group = settings.density_group = settings.bend_group = settings.pin_group = group.name
        settings.weight_min_scale = 0.25
        settings.pin_threshold = 0.6

        with patch.object(_alloy, "deform_open", wraps=_alloy.deform_open) as open_world:
            self.simulate()
        body, = json.loads(open_world.call_args.args[0])["bodies"]
        self.assertEqual(body["pins"], [2])
        for name in ("stiffness_map", "density_map", "bend_map"):
            self.assertEqual(body[name], [0.25, 0.625, 1.0])

    def test_presets_apply_to_the_active_role_without_changing_other_controls(self):
        cloth = self.mesh("Preset Sheet", [(0, 0, 1), (1, 0, 1), (0, 1, 1)], [(0, 1, 2)], 'CLOTH')
        self.context.view_layer.objects.active = cloth
        settings = cloth.alloy_deform
        settings.stitch = 17.0
        self.assertEqual(bpy.ops.view3d.alloy_deform_cloth_preset(preset='DENIM'), {'FINISHED'})
        self.assertAlmostEqual(settings.density, 0.4)
        self.assertEqual(settings.area, 45.0)
        self.assertEqual(settings.stitch, 17.0)
        self.assertFalse(bpy.ops.view3d.alloy_deform_soft_body_preset.poll())

        settings.role = 'SOFT_BODY'
        self.assertEqual(bpy.ops.view3d.alloy_deform_soft_body_preset(preset='FOAM'), {'FINISHED'})
        self.assertEqual(settings.volume_density, 180.0)
        self.assertEqual(settings.young, 12000.0)
        self.assertEqual(settings.area, 45.0)

        solver = self.scene.alloy_deform
        counts = solver.substeps, solver.iterations
        try:
            self.assertEqual(bpy.ops.view3d.alloy_deform_quality_preset(preset='HIGH'), {'FINISHED'})
            self.assertEqual((solver.substeps, solver.iterations), (10, 15))
        finally:
            solver.substeps, solver.iterations = counts

    def test_point_cache_bakes_animated_pins_in_world_space(self):
        points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
        faces = [(0, 1, 2)]
        cloth = self.mesh("Sheet", points, faces, 'CLOTH')
        target = self.mesh("Moving Pin", points, faces)
        for obj in (cloth, target):
            obj.location = (2.0, -1.0, 1.0)
            obj.rotation_euler.z = 0.7
            obj.scale = (2.0, 0.5, 1.0)
        target.keyframe_insert(data_path="location", frame=5)
        target.location.x = 2.3
        target.keyframe_insert(data_path="location", frame=8)
        group = cloth.vertex_groups.new(name="Pin")
        group.add([0], 1.0, 'REPLACE')
        cloth.alloy_deform.pin_group = group.name
        cloth.alloy_deform.pin_target = target
        self.mesh("Floor", [(-10, -10, 0), (10, -10, 0), (0, 10, 0)], faces, 'COLLIDER')

        before = set(self.scene.collection.children)
        self.assertEqual(bpy.ops.view3d.alloy_deform_bake(mode='PC2'), {'FINISHED'})
        self.assertEqual(self.scene.frame_current, 19)
        self.assertAlmostEqual(self.scene.frame_subframe, 0.25)
        output = self.output(before)
        cache, = output.modifiers
        data = Path(cache.filepath).read_bytes()
        self.assertEqual(struct.unpack("<12siiffi", data[:32]), (b"POINTCACHE2\0", 1, 3, 5.0, 1.0, 4))
        self.assertEqual(len(data), 32 + 12 * 3 * 4)
        self.assertEqual(len(cloth.modifiers), 0)
        self.assertEqual([tuple(v.co) for v in cloth.data.vertices], points)
        first = self.evaluated(output, 5)
        rest = self.evaluated(cloth, 5)
        for a, b in zip(first.data.vertices, rest.data.vertices, strict=True):
            self.assertLess(((first.matrix_world @ a.co) - (rest.matrix_world @ b.co)).length, 1e-6)
        last = self.evaluated(output, 8)
        pinned = last.matrix_world @ last.data.vertices[0].co
        self.assertAlmostEqual(pinned.x, 2.3, places=5)
        self.assertAlmostEqual(pinned.z, 1.0, places=5)
        self.assertLess((last.matrix_world @ last.data.vertices[1].co).z, 1.0)

    def test_shape_key_bake_removes_torn_faces_at_the_recorded_frame(self):
        self.scene.use_gravity = False
        points = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)]
        faces = [(0, 1, 2), (2, 1, 3)]
        cloth = self.mesh("Tear Sheet", points, faces, 'CLOTH')
        target = self.mesh("Tear Target", points, faces)
        target.shape_key_add(name="Basis")
        stretch = target.shape_key_add(name="Stretch")
        stretch.data[0].co.x = -2.0
        for frame, value in [(5, 0), (6, 1), (7, 0)]:
            stretch.value = value
            stretch.keyframe_insert(data_path="value", frame=frame)
        group = cloth.vertex_groups.new(name="All Pins")
        group.add([0, 1, 2, 3], 1.0, 'REPLACE')
        props = cloth.alloy_deform
        props.pin_group, props.pin_target = group.name, target
        props.use_tearing, props.tear_ratio = True, 1.5

        before = set(self.scene.collection.children)
        self.assertEqual(bpy.ops.view3d.alloy_deform_bake(mode='SHAPE_KEYS'), {'FINISHED'})
        result = self.output(before)
        self.assertEqual(len(result.data.shape_keys.key_blocks), 4)
        self.assertIsNone(cloth.data.shape_keys)
        self.assertEqual(len(self.evaluated(result, 5).data.polygons), 2)
        torn = self.evaluated(result, 6)
        self.assertEqual(len(torn.data.polygons), 1)
        self.assertAlmostEqual(torn.data.vertices[0].co.x, -2.0, places=5)
        relaxed = self.evaluated(result, 8)
        self.assertEqual(len(relaxed.data.polygons), 1)
        self.assertAlmostEqual(relaxed.data.vertices[0].co.x, 0.0, places=5)
        self.assertEqual(len(self.evaluated(result, 5).data.polygons), 2)

    def test_topology_change_rolls_back_the_bake_and_cache(self):
        points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
        faces = [(0, 1, 2)]
        self.mesh("Sheet", points, faces, 'CLOTH')
        floor = self.mesh("Changing Floor", points, faces, 'COLLIDER')
        modifier = floor.modifiers.new(name="Changing Topology", type='ARRAY')
        for frame, count in [(5, 1), (6, 2)]:
            modifier.count = count
            modifier.keyframe_insert(data_path="count", frame=frame)
        meshes = set(bpy.data.meshes)
        children = set(self.scene.collection.children)
        run = Run(self.context, 'PC2')
        try:
            run.open(self.context, self.directory.name)
            deadline = time.monotonic() + 10
            with self.assertRaisesRegex(ValueError, "topology changed at frame 6"):
                while not run.finished and time.monotonic() < deadline:
                    if not run.tick(self.context) and run.waiting:
                        time.sleep(0.002)
        finally:
            run.close()
        self.assertEqual(set(bpy.data.meshes), meshes)
        self.assertEqual(set(self.scene.collection.children), children)
        self.assertEqual(list(Path(self.directory.name).iterdir()), [])
        self.assertEqual(self.scene.frame_current, 19)
        self.assertAlmostEqual(self.scene.frame_subframe, 0.25)


if __name__ == "__main__":
    unittest.main(argv=[__file__])
