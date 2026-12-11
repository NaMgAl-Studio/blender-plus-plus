# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import struct
import tempfile
import time
import unittest
from pathlib import Path

import _alloy
import bpy
from bpy_extras import alloy_matgraph, alloy_material, alloy_paint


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

    def graph_edit(self, **action):
        bpy.context.view_layer.update()
        request = alloy_matgraph.command(bpy.context, **action)
        self.assertEqual(bpy.ops.node.alloy_graph_edit('EXEC_DEFAULT', True, command=json.dumps(request)),
                         {'FINISHED'})

    def test_graph_roundtrip_previews_and_generation_checked_edits(self):
        self.graph_edit(op="initialize")
        old = alloy_matgraph.command(bpy.context, op="move", id=1, at=[10, 10], frame=False)
        before = alloy_matgraph.model(bpy.context)["previews"]["1"]
        self.graph_edit(op="parameter", id=1, key="seed", value=25)
        self.assertNotEqual(alloy_matgraph.model(bpy.context)["previews"]["1"], before)
        with self.assertRaises(ReferenceError):
            alloy_matgraph.edit(bpy.context, old)
        with self.assertRaisesRegex(ValueError, "cycle"):
            alloy_matgraph.edit(bpy.context, alloy_matgraph.command(
                bpy.context, op="connect", source=3, target=3, input="source",
            ))
        self.graph_edit(op="add", kind="reroute", source=2, at=[500, 300])
        self.graph_edit(op="frame", node=4, at=[0, 0])
        self.graph_edit(op="output", name="base_color", node=4)
        before = self.material[alloy_matgraph.KEY]["graph"]
        archive = str(Path(self.directory.name) / "Texture.mcmat")
        alloy_matgraph.export(bpy.context, archive)
        self.graph_edit(op="import", path=archive)
        self.assertEqual(json.loads(before), json.loads(self.material[alloy_matgraph.KEY]["graph"]))
        self.assertFalse(any("BSDF" in label or "Light" in label
                             for _, label in alloy_matgraph.model(bpy.context)["palette"]))

    def test_cook_cancel_and_single_step_bind_undo(self):
        self.graph_edit(op="initialize")
        for name in ("roughness", "metallic", "opacity", "ambient_occlusion", "displacement"):
            self.graph_edit(op="output", name=name, node=1)
        settings = dict(op="cook", size=64, use_ao=True, use_displacement=True)
        bpy.context.view_layer.update()
        uid = alloy_matgraph.start(bpy.context, alloy_matgraph.command(bpy.context, **settings))
        self.assertTrue(alloy_matgraph.pump(bpy.context, uid))
        alloy_matgraph.cancel(bpy.context, alloy_matgraph.command(bpy.context, op="cancel"))
        self.assertFalse(self.shader.inputs["Base Color"].is_linked)

        bpy.ops.ed.undo_push(message="Before Texture Graph cook")
        bpy.context.view_layer.update()
        uid = alloy_matgraph.start(bpy.context, alloy_matgraph.command(bpy.context, **settings))
        deadline = time.monotonic() + 8
        while alloy_matgraph.pump(bpy.context, uid):
            self.assertLess(time.monotonic(), deadline, "Texture Graph job did not complete")
            time.sleep(0.005)
        self.assertEqual(alloy_matgraph._status[uid], "Cooked textures installed")
        source = self.shader.inputs["Base Color"].links[0].from_node
        for socket in ("Roughness", "Metallic", "Alpha", "Normal"):
            self.assertEqual(self.shader.inputs[socket].links[0].from_node, source)
        group = source.node_tree
        self.assertEqual(self.tree.get_output_node('ALL').inputs["Displacement"].links[0].from_node, source)
        self.assertTrue(any(node.type == 'NORMAL_MAP' for node in group.nodes))
        self.assertTrue(any(node.type == 'DISPLACEMENT' for node in group.nodes))
        self.assertTrue(any(node.type == 'MIX_RGB' for node in group.nodes))
        self.assertTrue(all(node.image.packed_files for node in group.nodes if node.type == 'TEX_IMAGE'))
        name = self.material.name
        self.assertEqual(bpy.ops.ed.undo(), {'FINISHED'})
        tree = bpy.data.materials[name].node_tree
        shader = next(node for node in tree.nodes if node.type == 'BSDF_PRINCIPLED')
        self.assertFalse(shader.inputs["Base Color"].is_linked)
        self.assertFalse(tree.get_output_node('ALL').inputs["Displacement"].is_linked)


def test_vulkan_texture_graph():
    import traceback

    import gpu

    assert gpu.platform.backend_type_get() == 'VULKAN'
    fixture = AlloyMaterialTest()
    fixture.setUp()
    fixture.graph_edit(op="initialize")
    window = bpy.context.window
    bpy.context.preferences.view.show_splash = False
    assert bpy.ops.screen.alloy_material_workspace() == {'FINISHED'}
    deadline = time.monotonic() + 20
    models_published = False

    def step():
        nonlocal models_published
        try:
            assert time.monotonic() < deadline, "Texture Graph workspace did not mount"
            area = next((item for item in window.screen.areas if item.ui_type == alloy_matgraph.TREE_TYPE), None)
            if window.workspace.name != "Material Graph" or area is None:
                return 0.1
            with bpy.context.temp_override(window=window, area=area):
                assert area.spaces.active.tree_type == alloy_matgraph.TREE_TYPE
                if _alloy.studio_region_state() is not True:
                    return 0.1
                if not models_published:
                    model = alloy_matgraph.model(bpy.context)
                    assert len(model["previews"]) == 3, model["message"]
                    models_published = _alloy.studio_model_set(json.dumps(model).encode("utf-8"))
                    return 0.2
                path = str(Path(fixture.directory.name) / "texture-graph.png")
                assert bpy.ops.screen.screenshot_area(filepath=path) == {'FINISHED'}
                image = bpy.data.images.load(path)
                try:
                    pixels = image.pixels[:]
                finally:
                    bpy.data.images.remove(image)
                preview = sum(1 for r, g, b in zip(pixels[0::4], pixels[1::4], pixels[2::4])
                              if 0.25 < r < 0.7 and r > g + 0.04 and g > b + 0.04)
                assert preview > 200, f"Gradient Map thumbnail was not visible; {preview} colored pixels"
                assert bpy.ops.screen.alloy_studio_toggle() == {'FINISHED'}
                assert _alloy.studio_region_state() is False
                area.ui_type = 'ShaderNodeTree'
                assert area.spaces.active.tree_type == 'ShaderNodeTree'
            print("Alloy Vulkan Texture Graph readback passed", flush=True)
        except Exception:
            traceback.print_exc()
        fixture.directory.cleanup()
        bpy.ops.wm.quit_blender()
        return None

    bpy.app.timers.register(step, first_interval=0.1)


if __name__ == "__main__":
    if bpy.app.background:
        unittest.main(argv=[__file__])
    else:
        test_vulkan_texture_graph()
