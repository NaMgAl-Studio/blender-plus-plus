# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import struct
import unittest

import _alloy
import bpy
from bpy_extras import alloy_paint_studio as studio


def pixel(image, tile, x, y):
    return struct.unpack("=4f", _alloy.paint_pixels(image, tile, (x, y, 1, 1)))


class AlloyPaintTest(unittest.TestCase):
    def set_up_studio(self):
        mesh = bpy.data.meshes.new("Studio paint mesh")
        mesh.from_pydata(
            [(0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 1, 0), (1, 1, 0), (2, 1, 0)],
            [], [(0, 1, 4, 3), (1, 2, 5, 4)],
        )
        uv = mesh.uv_layers.new(name="Tiles")
        for loop in mesh.loops:
            uv.uv[loop.index].vector = mesh.vertices[loop.vertex_index].co[:2]
        obj = bpy.data.objects.new("Studio paint object", mesh)
        material = bpy.data.materials.new("Studio paint material")
        mesh.materials.append(material)
        bpy.context.collection.objects.link(obj)
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        return material

    def edit(self, **action):
        bpy.context.view_layer.update()
        command = studio.command(bpy.context, **action)
        self.assertEqual(bpy.ops.paint.alloy_studio_edit('EXEC_DEFAULT', True, command=json.dumps(command)),
                         {'FINISHED'})

    def active_entry(self, material):
        state = material[studio.KEY]
        return state["sets"][str(state["active"])]

    def test_texture_sets_rebind_and_selected_native_pixels_follow_stroke_undo(self):
        material = self.set_up_studio()
        bpy.ops.ed.undo_push(message="Before Texture Sets")
        self.edit(op="create", name="First Set", size=64)
        first = studio.model(bpy.context)["active"]
        before = self.active_entry(material)["outputs"]["base_color"]
        self.edit(op="create", name="Second Set", size=64)
        self.assertNotEqual(self.active_entry(material)["outputs"]["base_color"], before)
        stale = studio.command(bpy.context, op="select_channel", channel=2)
        self.edit(op="select_set", id=first)
        with self.assertRaises(ReferenceError):
            studio.apply(bpy.context, stale)
        entry = self.active_entry(material)
        output = entry["outputs"]["base_color"]
        self.assertEqual(output, before)
        self.assertEqual([tile.number for tile in output.tiles], [1001, 1002])
        shader = next(node for node in material.node_tree.nodes if node.type == 'BSDF_PRINCIPLED')
        group = shader.inputs["Base Color"].links[0].from_node.node_tree
        self.assertIn(output, [node.image for node in group.nodes if node.type == 'TEX_IMAGE'])
        self.assertTrue(any(node.type == 'NORMAL_MAP' for node in group.nodes))
        self.edit(op="selection", contours=[[(0, 0), (1.0, 0), (1.0, 1), (0, 1)]])
        canvas = bpy.context.scene.tool_settings.image_paint.canvas
        original = pixel(output, 1001, 63, 32)
        self.assertEqual(_alloy.paint_stroke([
            (canvas, tile, 0, (0.8, 0.1, 0.2, 1.0)) for tile in (1001, 1002)
        ], [(1.0, 0.5, 1.0)], (4.0, 1.0, 1.0, 0.5)), 2)
        self.assertAlmostEqual(pixel(output, 1001, 63, 32)[0], 0.8, places=5)
        self.assertAlmostEqual(pixel(output, 1002, 0, 32)[0], original[0], places=5)
        output_name, canvas_name = output.name, canvas.name
        self.assertEqual(bpy.ops.ed.undo(), {'FINISHED'})
        self.assertEqual(pixel(bpy.data.images[output_name], 1001, 63, 32), original)
        self.assertEqual(pixel(bpy.data.images[canvas_name], 1001, 63, 32), (0.0,) * 4)

    def test_folder_recipe_mask_and_mesh_map_are_native_udims(self):
        material = self.set_up_studio()
        self.edit(op="create", name="Baked Set", size=64)
        self.edit(op="add_layer", kind="folder")
        folder = studio.model(bpy.context)["layer"]
        self.edit(op="recipe", recipe=1)
        recipe = studio.model(bpy.context)["layer"]
        entry = self.active_entry(material)
        self.assertEqual(entry["layers"][str(recipe)]["parent"], folder)
        self.assertEqual(entry["layers"][str(folder)]["blend"], 4)
        self.edit(op="bake", map=3)
        entry = self.active_entry(material)
        ao = entry["maps"]["Ambient Occlusion"]
        self.assertEqual(pixel(ao, 1002, 32, 32), (1.0,) * 4)
        self.edit(op="add_effect", id=recipe, generator=5)
        self.edit(op="set_effect", id=recipe, index=0, amount=0.25)
        self.edit(op="add_effect", id=recipe, generator=4)
        entry = self.active_entry(material)
        mask = entry["layers"][str(recipe)]["mask"]
        self.assertEqual(pixel(mask, 1002, 32, 32), (0.75, 0.75, 0.75, 1.0))
        self.assertEqual(len(mask.packed_files), 2)

    def test_local_asset_categories_and_recipe_preview(self):
        self.assertEqual(bpy.ops.paint.alloy_studio_assets(), {'FINISHED'})
        material = next(item for item in bpy.data.materials if item.get("alloy_paint_asset") == "material:0")
        self.assertEqual(tuple(material.preview.image_size), (64, 64))
        self.assertTrue(material.preview.is_image_custom)
        self.assertGreater(material.preview.image_pixels_float[(32 * 64 + 32) * 4], 0.1)
        assets = [item for collection in (bpy.data.materials, bpy.data.brushes, bpy.data.images)
                  for item in collection if item.get("alloy_paint_asset")]
        self.assertEqual(len({item.asset_data.catalog_id for item in assets}), 6)

    def image(self, name, *, data=False):
        image = bpy.data.images.new(name, 16, 16, alpha=True, float_buffer=True,
                                    is_data=data, tiled=True)
        image.use_fake_user = True
        image.tiles[0].generated_color = (0.0, 0.0, 0.0, 0.0)
        _alloy.paint_add_tile(image, 1002, 16, 16)
        return image

    def test_multichannel_stroke_crosses_udim_seam_and_undoes_together(self):
        color = self.image("Alloy stroke color")
        rough = self.image("Alloy stroke roughness", data=True)
        bpy.ops.ed.undo_push(message="Before Alloy stroke")
        targets = [(image, number, channel, rgba)
                   for image, channel, rgba in ((color, 0, (0.8, 0.1, 0.2, 1.0)),
                                                (rough, 2, (0.7, 0.0, 0.0, 1.0)))
                   for number in (1001, 1002)]
        self.assertEqual(_alloy.paint_stroke(targets, [(1.0, 0.5, 1.0)], (2.0, 1.0, 1.0, 0.5)), 4)
        self.assertAlmostEqual(pixel(color, 1001, 15, 8)[0], 0.8, places=6)
        self.assertEqual(pixel(color, 1001, 15, 8), pixel(color, 1002, 0, 8))
        self.assertAlmostEqual(pixel(rough, 1002, 0, 8)[1], 0.7, places=6)
        self.assertEqual(bpy.ops.ed.undo(), {'FINISHED'})
        self.assertEqual(pixel(bpy.data.images["Alloy stroke color"], 1001, 15, 8), (0.0,) * 4)
        self.assertEqual(pixel(bpy.data.images["Alloy stroke roughness"], 1002, 0, 8), (0.0,) * 4)

    def test_rejected_compose_does_not_write_any_tile(self):
        output = self.image("Alloy composed texture")
        mask = self.image("Alloy mask", data=True)
        bpy.ops.ed.undo_push(message="Before Alloy compose")
        rect = (2, 3, 2, 1)
        base = ((0.8, 0.1, 0.4, 1.0), None, 1.0, 0)
        self.assertEqual(_alloy.paint_compose([
            (mask, 1002, 6, rect, [((0.5, 0.0, 0.0, 1.0), None, 1.0, 0)]),
        ]), 1)
        tinted = ((0.5, 1.0, 1.0, 1.0), mask, 1.0, 1)
        with self.assertRaises(ValueError):
            _alloy.paint_compose([(output, 1002, 0, rect, [base]), (output, 1003, 0, rect, [base])])
        self.assertEqual(pixel(output, 1002, 2, 3), (0.0,) * 4)
        self.assertEqual(_alloy.paint_compose([(output, 1002, 0, rect, [base, tinted])]), 1)
        self.assertAlmostEqual(pixel(output, 1002, 2, 3)[0], 0.6, places=6)
        self.assertEqual(pixel(output, 1002, 2, 2), (0.0,) * 4)


def test_vulkan_paint_workspace():
    """Run in the Vulkan GUI with --enable-event-simulate."""
    import tempfile
    import time
    import traceback
    from pathlib import Path

    import gpu
    from bl_ui.space_toolsystem_common import keymap_from_id

    assert gpu.platform.backend_type_get() == 'VULKAN'
    test = AlloyPaintTest()
    test.set_up_studio()
    window = bpy.context.window
    viewport = next(area for area in window.screen.areas if area.type == 'VIEW_3D')
    with bpy.context.temp_override(window=window, area=viewport):
        assert bpy.ops.object.mode_set(mode='TEXTURE_PAINT') == {'FINISHED'}
    viewport.spaces.active.show_region_ui = True
    bpy.context.preferences.view.show_splash = False
    deadline = time.monotonic() + 25
    phase = "native_sidebar"
    waiting_for = "native panel category"
    native_category = None

    def step():
        nonlocal phase, waiting_for, native_category
        try:
            assert time.monotonic() < deadline, f"Paint workspace timed out during {phase}: {waiting_for}"
            if phase in {"native_sidebar", "hosted_sidebar", "restore_sidebar", "workspace_start"}:
                sidebar = next(region for region in viewport.regions if region.type == 'UI')
                with bpy.context.temp_override(window=window, area=viewport, region=sidebar):
                    if phase == "native_sidebar":
                        native_category = sidebar.active_panel_category
                        if not native_category or sidebar.width < 30 or sidebar.height < 100:
                            return 0.1
                        assert _alloy.studio_region_state() is False
                        assert bpy.ops.screen.alloy_studio_toggle() == {'FINISHED'}
                        phase = "hosted_sidebar"
                    elif phase == "hosted_sidebar":
                        assert _alloy.studio_region_state() is True
                        # Click the hosted canvas and the former native tab gutter.
                        for dx, dy in ((sidebar.width // 2, sidebar.height // 2),
                                       (sidebar.width - 15, sidebar.height - 50)):
                            x, y = sidebar.x + dx, sidebar.y + dy
                            window.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
                            window.event_simulate(type='LEFTMOUSE', value='PRESS', x=x, y=y)
                            window.event_simulate(type='LEFTMOUSE', value='RELEASE', x=x, y=y)
                            window.event_simulate(type='WHEELDOWNMOUSE', value='PRESS', x=x, y=y)
                        phase = "restore_sidebar"
                    elif phase == "restore_sidebar":
                        assert _alloy.studio_region_state() is True
                        assert bpy.ops.screen.alloy_studio_toggle() == {'FINISHED'}
                        phase = "workspace_start"
                    else:
                        assert _alloy.studio_region_state() is False
                        assert viewport.spaces.active.show_region_ui
                        assert sidebar.active_panel_category == native_category
                        assert bpy.ops.screen.alloy_paint_workspace() == {'FINISHED'}
                        phase = "setup"
                        waiting_for = "Texture Paint"
                return 0.25
            if window.workspace.name != "Texture Paint":
                return 0.1
            areas = {area.type: area for area in window.screen.areas}
            for kind, shelf_type in (('VIEW_3D', 'VIEW3D_AST_alloy_paint'),
                                     ('IMAGE_EDITOR', 'IMAGE_AST_alloy_paint')):
                area = areas[kind]
                regions = {region.type: region for region in area.regions}
                with bpy.context.temp_override(window=window, area=area, region=regions['WINDOW']):
                    state = _alloy.studio_region_state()
                    if state is not True:
                        waiting_for = f"{kind} inspector ({state})"
                        return 0.1
                    assert area.spaces.active.show_region_toolbar
                    assert area.spaces.active.show_region_tool_header
                    key = keymap_from_id(bpy.context, kind, "alloy.paint_marquee")
                    keymap = bpy.context.window_manager.keyconfigs.user.keymaps[key]
                    items = [(item.idname, getattr(item.properties, "tool", None)) for item in keymap.keymap_items]
                    assert keymap.space_type == kind and ("paint.alloy_studio_tool", 'MARQUEE') in items, (
                        kind, key, keymap.space_type, items,
                    )
                with bpy.context.temp_override(window=window, area=area, region=regions['ASSET_SHELF']):
                    shelf = bpy.context.asset_shelf
                    if shelf is None or shelf.bl_rna.identifier != shelf_type:
                        waiting_for = f"{kind} shelf ({shelf!r}, {regions['ASSET_SHELF'].height}px)"
                        return 0.1
                    assert shelf.asset_library_reference == 'LOCAL'
                    shelf.search_filter = "Cast Iron"
            assert areas['PROPERTIES'].spaces.active.context == 'TOOL'

            area = areas['IMAGE_EDITOR']
            with bpy.context.temp_override(window=window, area=area):
                assert bpy.context.object.mode == 'TEXTURE_PAINT'
                if phase == "setup":
                    assert bpy.ops.paint.alloy_studio_assets('EXEC_DEFAULT', True) == {'FINISHED'}
                    test.edit(op="create", name="Vulkan Paint Set", size=64)
                    phase = "readback"
                    return 0.25
                assert _alloy.studio_model_set(json.dumps(studio.model(bpy.context)).encode("utf-8"))
                region = next(region for region in area.regions if region.type == 'UI')
                with tempfile.TemporaryDirectory(prefix="alloy-paint-") as directory:
                    path = str(Path(directory) / "inspector.png")
                    assert bpy.ops.screen.screenshot_area(filepath=path) == {'FINISHED'}
                    image = bpy.data.images.load(path)
                    try:
                        width, height = image.size
                        pixels = image.pixels[:]
                        x = region.x - area.x
                        top = min(region.y - area.y + region.height, height)
                        rows = [pixels[4 * (y * width + x):4 * (y * width + min(x + region.width, width))]
                                for y in range(max(0, top - 140), top)]
                    finally:
                        bpy.data.images.remove(image)
                rgb = [row[i:i + 3] for row in rows for i in range(0, len(row), 4)]
                background = sum(r == g == b < 30 / 255 for r, g, b in rgb)
                ink = sum(min(color) > 230 / 255 for color in rgb)
                assert background > len(rgb) // 2 and ink > 20, (background, ink)
                assert bpy.ops.screen.alloy_studio_toggle() == {'FINISHED'}
                assert _alloy.studio_region_state() is False
                test.edit(op="add_layer", kind="folder")
                assert bpy.ops.ed.undo() == {'FINISHED'}
                model = studio.model(bpy.context)
                assert model["active"] is not None and len(model["layers"]) == 2
                assert bpy.context.object.mode == 'TEXTURE_PAINT'
            print("Alloy Vulkan paint workspace readback passed", flush=True)
        except Exception:
            traceback.print_exc()
        bpy.ops.wm.quit_blender()
        return None

    bpy.app.timers.register(step, first_interval=0.1)


if __name__ == "__main__":
    if bpy.app.background:
        unittest.main(argv=[__file__])
    else:
        test_vulkan_paint_workspace()
