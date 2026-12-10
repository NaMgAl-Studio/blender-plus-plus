# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import struct
import tempfile
import unittest
from pathlib import Path

import _alloy
import bpy
from bpy_extras import alloy_material, alloy_paint


class AlloyMaterialTest(unittest.TestCase):
    def setUp(self):
        bpy.ops.mesh.primitive_plane_add()
        self.obj = bpy.context.object
        self.mesh = self.obj.data
        self.material = bpy.data.materials.new("Alloy material test")
        self.obj.data.materials.append(self.material)
        self.material.use_nodes = True
        self.tree = self.material.node_tree
        self.shader = next(node for node in self.tree.nodes if node.type == 'BSDF_PRINCIPLED')
        self.uv = self.mesh.uv_layers.active.name
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def graph(self, *, input_image=False):
        source = Path(self.directory.name) / "test.json"
        source.write_text(json.dumps({
            "tileable": True,
            "nodes": [
                {"id": 1, "op": {"kind": "solid", "value": [0.25, 0.5, 0.75, 0.5]}},
                {"id": 2, "op": {"kind": "image", "name": "mask"} if input_image else
                 {"kind": "solid", "value": [0.625, 0.625, 0.625, 1]}},
                {"id": 3, "op": {"kind": "normal", "source": 2, "strength": 1}},
            ],
            "outputs": {"base_color": 1, "roughness": 2, "normal": 3},
        }), encoding="utf-8")
        return str(source)

    def test_mixed_pbr_binding_preserves_user_link_and_undo(self):
        rgb = self.tree.nodes.new('ShaderNodeRGB')
        self.tree.links.new(rgb.outputs[0], self.shader.inputs["Base Color"])
        material_name = self.material.name
        bpy.ops.ed.undo_push(message="Before Alloy material import")
        self.assertEqual(
            bpy.ops.node.alloy_import_material(
                'EXEC_DEFAULT', True, filepath=self.graph(), resolution=(4, 2), udims="1001,1002",
            ),
            {'FINISHED'},
        )
        self.assertEqual(self.shader.inputs["Base Color"].links[0].from_node, rgb)
        binding = self.shader.inputs["Roughness"].links[0].from_node
        group = binding.node_tree
        self.assertTrue(any(node.type == 'NORMAL_MAP' for node in group.nodes))
        images = {node.label: node.image for node in group.nodes if node.type == 'TEX_IMAGE'}
        self.assertFalse(images["Base Color"].colorspace_settings.is_data)
        self.assertTrue(images["Roughness"].colorspace_settings.is_data)
        self.assertEqual(len(images["Roughness"].packed_files), 2)
        self.assertEqual(
            struct.unpack("=4f", _alloy.paint_pixels(images["Roughness"], 1002, (0, 0, 1, 1))),
            (0.625, 0.625, 0.625, 1.0),
        )
        self.assertEqual(bpy.ops.ed.undo(), {'FINISHED'})
        restored = bpy.data.materials[material_name].node_tree
        shader = next(node for node in restored.nodes if node.type == 'BSDF_PRINCIPLED')
        self.assertFalse(shader.inputs["Roughness"].is_linked)
        self.assertEqual(shader.inputs["Base Color"].links[0].from_node.type, 'RGB')

    def test_missing_input_udim_does_not_replace_a_binding(self):
        (existing, _skipped), _unmapped = alloy_material.cook_and_bind(
            self.material, self.mesh, self.uv, self.graph(), (4, 2), (1001,),
        )
        mask = alloy_paint.new_image("Input mask", (4, 2), (1001,), data=True)
        image_count = len(bpy.data.images)
        with self.assertRaisesRegex(ValueError, "no RGBA UDIM 1002"):
            alloy_material.cook_and_bind(
                self.material, self.mesh, self.uv, self.graph(input_image=True), (4, 2), (1001, 1002),
                inputs={"mask": mask},
            )
        self.assertEqual(len(bpy.data.images), image_count)
        self.assertEqual(self.shader.inputs["Roughness"].links[0].from_node, existing)


if __name__ == "__main__":
    unittest.main(argv=[__file__])
