# SPDX-FileCopyrightText: 2026 Blender Authors
#
# SPDX-License-Identifier: Apache-2.0

import unittest

import bpy


class SequencerOverlapTest(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.scene = bpy.context.scene
        self.editor = self.scene.sequence_editor_create()
        self.area = bpy.context.screen.areas[0]
        self.area.type = "SEQUENCE_EDITOR"
        self.area.spaces.active.view_type = "SEQUENCER"
        self.region = next(region for region in self.area.regions if region.type == "WINDOW")
        bpy.context.workspace.sequencer_scene = self.scene
        bpy.context.preferences.edit.use_global_undo = True
        self.scene.tool_settings.use_snap_sequencer = False
        settings = self.scene.tool_settings.sequencer_tool_settings
        settings.ripple_all_channels = True
        settings.ripple_insert = False

    def add_strips(self, lock_channel=2, lock_frame=11):
        selected = self.editor.strips.new_effect("Edited", "COLOR", 1, 1, length=10)
        self.editor.strips.new_effect("Neighbor", "COLOR", 1, 12, length=10)
        locked = self.editor.strips.new_effect("Locked", "COLOR", lock_channel, lock_frame, length=10)
        locked.lock = True
        for strip in self.editor.strips:
            strip.select = strip == selected
            strip.select_left_handle = False
            strip.select_right_handle = False
        self.editor.active_strip = selected

    def strip_starts(self):
        strips = bpy.context.scene.sequence_editor.strips
        return tuple(strips[name].left_handle for name in ("Edited", "Neighbor", "Locked"))

    def test_ripple_respects_strip_lock_on_another_channel(self):
        self.add_strips()
        self.scene.tool_settings.sequencer_tool_settings.overlap_mode = "RIPPLE"
        with bpy.context.temp_override(area=self.area, region=self.region):
            self.assertEqual(bpy.ops.transform.seq_slide(value=(6, 0)), {"FINISHED"})
        self.assertEqual(self.strip_starts(), (7, 17, 11))

    def test_ripple_does_not_move_neighbor_into_locked_strip(self):
        self.add_strips(lock_channel=1, lock_frame=24)
        self.scene.tool_settings.sequencer_tool_settings.overlap_mode = "RIPPLE"
        with bpy.context.temp_override(area=self.area, region=self.region):
            self.assertEqual(bpy.ops.transform.seq_slide(value=(6, 0)), {"FINISHED"})
        self.assertEqual(self.strip_starts()[1:], (12, 24))
        self.assertNotEqual(self.editor.strips["Edited"].channel, 1)

    def test_expand_respects_strip_lock_and_undo(self):
        self.add_strips()
        self.scene.tool_settings.sequencer_tool_settings.overlap_mode = "EXPAND"
        with bpy.context.temp_override(area=self.area, region=self.region):
            # The background undo stack is initialized by the first explicit push.
            bpy.ops.ed.undo_push()
            self.assertEqual(bpy.ops.transform.seq_slide(value=(6, 0)), {"FINISHED"})
            self.assertEqual(self.strip_starts(), (7, 17, 11))
            bpy.ops.ed.undo_push()
            self.assertEqual(bpy.ops.ed.undo(), {"FINISHED"})
            self.assertEqual(self.strip_starts(), (1, 12, 11))
            self.assertEqual(bpy.ops.ed.redo(), {"FINISHED"})
            self.assertEqual(self.strip_starts(), (7, 17, 11))

    def test_box_blade_failed_right_split_preserves_strips(self):
        source = self.editor.strips.new_effect("Source", "COLOR", 1, 60, length=40)
        effect = self.editor.strips.new_effect("Blur", "GAUSSIAN_BLUR", 2, 60, input1=source)
        effect.lock = True
        before = sorted(
            (strip.name, strip.left_handle, strip.right_handle) for strip in self.editor.strips
        )
        with bpy.context.temp_override(area=self.area, region=self.region):
            bpy.ops.sequencer.view_all()
            xmin, ymin = self.region.view2d.view_to_region(58, 1.1, clip=False)
            xmax, ymax = self.region.view2d.view_to_region(80, 1.9, clip=False)
            self.assertGreater(xmax, xmin)
            self.assertGreater(ymax, ymin)
            self.assertEqual(
                bpy.ops.sequencer.box_blade(xmin=xmin, ymin=ymin, xmax=xmax, ymax=ymax),
                {"CANCELLED"},
            )
        self.assertEqual(
            sorted((strip.name, strip.left_handle, strip.right_handle) for strip in self.editor.strips),
            before,
        )

    def test_box_blade_checks_both_boundaries_before_cutting(self):
        first = self.editor.strips.new_effect("First", "COLOR", 1, 50, length=60)
        second = self.editor.strips.new_effect("Second", "COLOR", 2, 75, length=35)
        self.editor.strips.new_effect("Transition", "CROSS", 3, 75, input1=first, input2=second)
        before = sorted((strip.name, strip.left_handle, strip.right_handle) for strip in self.editor.strips)
        with bpy.context.temp_override(area=self.area, region=self.region):
            bpy.ops.sequencer.view_all()
            xmin, ymin = self.region.view2d.view_to_region(60, 1.1, clip=False)
            xmax, ymax = self.region.view2d.view_to_region(90, 1.9, clip=False)
            self.assertEqual(
                bpy.ops.sequencer.box_blade(xmin=xmin, ymin=ymin, xmax=xmax, ymax=ymax),
                {"CANCELLED"},
            )
        self.assertEqual(
            sorted((strip.name, strip.left_handle, strip.right_handle) for strip in self.editor.strips),
            before,
        )

    def test_ripple_delete_does_not_trim_or_shift_locked_channel(self):
        edited = self.editor.strips.new_effect("Edited", "COLOR", 1, 1, length=10)
        moved = self.editor.strips.new_effect("Moved", "COLOR", 1, 13, length=10)
        trim = self.editor.strips.new_effect("No Trim", "COLOR", 2, 4, length=10)
        shift = self.editor.strips.new_effect("No Shift", "COLOR", 2, 16, length=10)
        self.editor.channels["Channel 2"].lock = True
        for strip in self.editor.strips:
            strip.select = strip == edited
        with bpy.context.temp_override(area=self.area, region=self.region):
            self.assertEqual(
                bpy.ops.sequencer.ripple_delete(all_channels=True, clear_ranges=True), {"FINISHED"}
            )
        self.assertEqual(
            (moved.left_handle, trim.left_handle, trim.right_handle, shift.left_handle),
            (3, 4, 14, 16),
        )


if __name__ == "__main__":
    unittest.main(argv=[__file__])
