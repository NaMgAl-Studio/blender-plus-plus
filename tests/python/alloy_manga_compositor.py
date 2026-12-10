# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import os
import tempfile
import unittest

import bpy


class AlloyMangaCompositorTest(unittest.TestCase):
    def test_bundled_lineart_model_present(self):
        models_dir = bpy.utils.system_resource("DATAFILES", path="models")
        if not models_dir:
            self.skipTest("DATAFILES/models not installed in test environment")
        lineart_bin = os.path.join(models_dir, "lineart", "ink_lineart.bin")
        manifest = os.path.join(models_dir, "lineart", "manifest.sha256")
        if os.path.exists(lineart_bin):
            self.assertTrue(os.path.exists(manifest))

    def test_manga_pipeline_nodes_render_non_black(self):
        scene = bpy.context.scene
        scene.use_nodes = True
        tree = bpy.data.node_groups.new("MangaTestCompositor", "CompositorNodeTree")
        tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        scene.compositing_node_group = tree

        img = bpy.data.images.new("MangaTestInput", width=64, height=64, alpha=True)
        pixels = [0.0] * (64 * 64 * 4)
        for y in range(64):
            for x in range(64):
                idx = (y * 64 + x) * 4
                val = 0.9 if (x // 8 + y // 8) % 2 == 0 else 0.1
                pixels[idx] = val
                pixels[idx + 1] = val
                pixels[idx + 2] = val
                pixels[idx + 3] = 1.0
        img.pixels.foreach_set(pixels)

        src_node = tree.nodes.new("CompositorNodeImage")
        src_node.image = img

        levels = tree.nodes.new("CompositorNodeMangaLevels")
        self.assertAlmostEqual(levels.inputs["Shadow Cutoff"].default_value, 0.2, places=4)
        self.assertAlmostEqual(levels.inputs["Highlight Cutoff"].default_value, 0.7, places=4)
        self.assertAlmostEqual(levels.inputs["Gamma"].default_value, 1.3, places=4)
        self.assertTrue(levels.inputs["HDR Highlight Roll-Off"].default_value)

        lineart = tree.nodes.new("CompositorNodeMangaLineArt")
        self.assertEqual(lineart.inputs["Target Width"].default_value, 1280)
        self.assertFalse(lineart.inputs["Invert Lines"].default_value)
        lineart.inputs["Target Width"].default_value = 64

        finish = tree.nodes.new("CompositorNodeMangaFinish")
        self.assertEqual(finish.inputs["Halftone Frequency"].default_value, 250)
        self.assertAlmostEqual(finish.inputs["Highlight Cutoff"].default_value, 0.8, places=4)
        self.assertAlmostEqual(finish.inputs["Shadow Cutoff"].default_value, 0.3, places=4)
        self.assertAlmostEqual(finish.inputs["Light Screentone"].default_value, 0.18, places=4)
        self.assertAlmostEqual(finish.inputs["Dark Screentone"].default_value, 0.42, places=4)

        panel = tree.nodes.new("CompositorNodeMangaPanel")
        self.assertEqual(panel.inputs["Border Width"].default_value, 5)
        self.assertEqual(panel.inputs["Page Margin"].default_value, 60)

        comp = tree.nodes.new("NodeGroupOutput")

        tree.links.new(src_node.outputs["Image"], levels.inputs["Image"])
        tree.links.new(levels.outputs["Image"], lineart.inputs["Image"])
        tree.links.new(levels.outputs["Image"], finish.inputs["Image"])
        tree.links.new(lineart.outputs["Lines"], finish.inputs["Ink Lines"])
        tree.links.new(finish.outputs["Image"], panel.inputs["Image"])
        tree.links.new(panel.outputs["Image"], comp.inputs["Image"])

        scene.render.resolution_x = 64
        scene.render.resolution_y = 64
        scene.render.resolution_percentage = 100
        with tempfile.TemporaryDirectory() as tmpdir:
            scene.render.filepath = os.path.join(tmpdir, "manga_out.png")
            scene.render.image_settings.file_format = "PNG"
            bpy.ops.render.render(write_still=True)
            self.assertTrue(os.path.exists(scene.render.filepath))

            out_img = bpy.data.images.load(scene.render.filepath)
            out_px = list(out_img.pixels)
            self.assertEqual(len(out_px), 64 * 64 * 4)
            self.assertGreater(max(out_px), 0.5)


if __name__ == "__main__":
    import sys

    sys.argv = [__file__] + (
        sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    )
    unittest.main()
