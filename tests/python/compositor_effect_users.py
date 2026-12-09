# SPDX-FileCopyrightText: 2026 Blender Authors
#
# SPDX-License-Identifier: Apache-2.0

import unittest

import bpy


class CompositorEffectUsersTest(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def test_removing_effects_releases_node_group_users(self):
        scene = bpy.context.scene
        group = bpy.data.node_groups.new("Shared Compositor Effect", "CompositorNodeTree")
        before = group.users
        scene.compositor_effects.new("Effect").node_group = group

        copied_scene = scene.copy()
        self.assertEqual(copied_scene.compositor_effects[0].node_group, group)
        self.assertEqual(group.users, before + 2)

        copied_scene.compositor_effects.remove(copied_scene.compositor_effects[0])
        self.assertEqual(group.users, before + 1)

        scene.compositor_effects.clear()
        self.assertEqual(group.users, before)

    def test_reassigning_a_scene_effect_and_undo_balance_users(self):
        bpy.context.preferences.edit.use_global_undo = True
        groups = bpy.data.node_groups
        old = groups.new("Old Effect", "CompositorNodeTree")
        new = groups.new("New Effect", "CompositorNodeTree")
        old.use_fake_user = new.use_fake_user = True
        effect = bpy.context.scene.compositor_effects.new("Effect")
        effect.node_group = old
        self.assertEqual((old.users, new.users), (2, 1))
        bpy.ops.ed.undo_push()

        effect.node_group = new
        self.assertEqual((old.users, new.users), (1, 2))
        bpy.ops.ed.undo_push()
        self.assertEqual(bpy.ops.ed.undo(), {"FINISHED"})
        self.assertEqual(bpy.context.scene.compositor_effects[0].node_group.name, "Old Effect")
        self.assertEqual(
            (bpy.data.node_groups["Old Effect"].users, bpy.data.node_groups["New Effect"].users),
            (2, 1),
        )

    def test_vse_effect_split_and_scene_copy_balance_node_group_users(self):
        scene = bpy.context.scene
        editor = scene.sequence_editor_create()
        group = bpy.data.node_groups.new("VSE Compositor Effect", "CompositorNodeTree")
        before = group.users
        strip = editor.strips.new_effect("Effect", "COMPOSITOR", 1, 1, length=10)
        strip.node_group = group
        strip.select = True

        area = bpy.context.screen.areas[0]
        area.type = "SEQUENCE_EDITOR"
        area.spaces.active.view_type = "SEQUENCER"
        region = next(region for region in area.regions if region.type == "WINDOW")
        bpy.context.workspace.sequencer_scene = scene
        with bpy.context.temp_override(area=area, region=region):
            self.assertEqual(
                bpy.ops.sequencer.split(frame=6, only_selected=True, side="BOTH"), {"FINISHED"}
            )
        self.assertEqual(len(editor.strips), 2)
        self.assertEqual(group.users, before + 2)

        copied_scene = scene.copy()
        self.assertEqual(group.users, before + 4)
        copied_editor = copied_scene.sequence_editor
        for strip in list(copied_editor.strips):
            copied_editor.strips.remove(strip)
        self.assertEqual(group.users, before + 2)

        for strip in list(editor.strips):
            editor.strips.remove(strip)
        self.assertEqual(group.users, before)


if __name__ == "__main__":
    unittest.main(argv=[__file__])
