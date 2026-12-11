# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

from array import array
import json
import math
import tempfile
import time
import unittest
import wave
from pathlib import Path

import _alloy
import bpy
from bpy_extras import alloy_finishing, alloy_vse


class AlloyVseTest(unittest.TestCase):
    def setUp(self):
        self.scene = bpy.context.scene
        self.scene.sequence_editor_clear()
        self.scene.timeline_markers.clear()
        self.scene.render.fps = 24
        self.scene.render.fps_base = 1.0
        self.scene.frame_start = 10
        self.editor = self.scene.sequence_editor_create()
        self.original = self.editor.strips.new_effect("Original", 'COLOR', 2, 10, length=12)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def project(self, asset):
        path = self.root / "test.fcpxml"
        path.write_text(f"""<fcpxml version="1.11"><resources>
          <format id="r1" frameDuration="1/24s"/>
          <asset id="mic" name="Field sound" start="100s" hasAudio="1" duration="2s">
            <media-rep kind="original-media" src="{asset.as_uri()}"/>
          </asset>
          </resources><project name="Field edit"><sequence format="r1" tcStart="3600s">
          <spine><asset-clip ref="mic" lane="-1" offset="7201/2s" start="401/4s" duration="1s" audioRole="dialogue.Boom">
          <marker start="201/2s" value="Cut"/></asset-clip></spine>
          </sequence></project></fcpxml>""", encoding="utf-8")
        return path

    def test_native_audio_trim_and_export_preserve_frame_addresses(self):
        asset = self.root / "Field sound.wav"
        with wave.open(str(asset), "wb") as wav:
            wav.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
            wav.writeframes(bytes(2 * 48000 * 2))
        channel = next(channel for channel in self.editor.channels if channel.number == 3)
        channel.lock = True
        created, notes = alloy_vse.import_timeline(self.scene, self.project(asset), media_root=self.root)
        self.assertEqual(notes, [])
        self.assertEqual(len(created), 1)
        strip = created[0]
        self.assertEqual((strip.content_start, strip.frame_final_start, strip.frame_final_end), (16, 22, 46))
        self.assertEqual(strip.channel, 4)
        self.assertEqual((strip.alloy_audio_role, strip.alloy_audio_subrole), ('DIALOGUE', "Boom"))
        self.assertFalse(hasattr(strip.sound, "alloy_audio_role"))
        self.assertEqual(self.original.channel, 2)
        self.assertEqual(self.scene.timeline_markers["Cut"].frame, 28)

        output = self.root / "result.fcpxml"
        notes = alloy_vse.export_timeline(self.scene, output)
        self.assertEqual(len(notes), 1)
        plan = json.loads(_alloy.vse_fcpxml(0, output.read_bytes()))
        self.assertEqual(plan["clips"][0]["source"], {"num": 1, "den": 4})
        self.assertEqual(plan["clips"][0]["offset"], {"num": 1, "den": 2})
        self.assertEqual(plan["clips"][0]["role"], "dialogue.Boom")

    def test_missing_media_causes_no_strip_or_marker_edit(self):
        with self.assertRaises(FileNotFoundError):
            alloy_vse.import_timeline(self.scene, self.project(self.root / "missing.wav"), media_root=self.root)
        self.assertEqual(list(self.editor.strips), [self.original])
        self.assertFalse(self.scene.timeline_markers)

    def test_unreadable_audio_does_not_create_a_sound_or_strip(self):
        asset = self.root / "invalid.wav"
        asset.write_bytes(b"not a wave file")
        sounds = set(bpy.data.sounds)
        with self.assertRaisesRegex(ValueError, "Could not decode FCPXML audio"):
            alloy_vse.import_timeline(self.scene, self.project(asset), media_root=self.root)
        self.assertEqual(set(bpy.data.sounds), sounds)
        self.assertEqual(list(self.editor.strips), [self.original])

    def test_grade_is_native_and_does_not_move_the_strip(self):
        frame_range = self.original.frame_final_start, self.original.frame_final_end
        mod = alloy_vse.add_exposure(self.scene, self.original, 2.0, 0.5)
        self.assertEqual(mod.type, 'COMPOSITOR')
        items = mod.node_group.interface.items_tree
        self.assertAlmostEqual(items["Exposure"].default_value, math.log2(2.5), places=6)
        self.assertEqual(len(mod.node_group.links), 3)
        self.assertEqual((self.original.frame_final_start, self.original.frame_final_end), frame_range)
        self.original.lock = True
        with self.assertRaisesRegex(ValueError, "locked"):
            alloy_vse.add_exposure(self.scene, self.original, 1.0, 1.0)
        self.assertEqual(len(self.original.modifiers), 1)

    def test_caption_uses_native_exclusive_range_and_one_undo_step(self):
        strip = self.editor.strips.new_effect("Caption", 'TEXT', channel=3, frame_start=16, length=24)
        strip.text = "Before"
        name = strip.name
        bpy.ops.ed.undo_push(message="Before caption edit")
        bpy.context.view_layer.update()
        command = dict(
            scene=_alloy.snapshot(self.scene), revision=alloy_finishing._caption_revision(self.scene),
            action=dict(type="save", name=name, text="After\nCaption", start=58, end=82),
        )
        self.assertEqual(
            bpy.ops.sequencer.alloy_caption_edit('EXEC_DEFAULT', True, command=json.dumps(command)),
            {'FINISHED'},
        )
        self.assertEqual((strip.frame_final_start, strip.frame_final_end, strip.text), (58, 82, "After\nCaption"))
        with self.assertRaises(ReferenceError):
            alloy_finishing.edit_caption(bpy.context, command)
        muted = self.editor.strips.new_effect("Muted", 'TEXT', channel=4, frame_start=10, length=24)
        muted.text = "Do not export"
        muted.mute = True
        for format_index, suffix, timestamp in [
            (0, ".srt", "00:00:02,000 --> 00:00:03,000"),
            (1, ".vtt", "00:00:02.000 --> 00:00:03.000"),
        ]:
            path = self.root / ("captions" + suffix)
            self.assertEqual(alloy_finishing.export_captions(self.scene, path, format_index), 1)
            self.assertIn(timestamp + "\nAfter\nCaption", path.read_text(encoding="utf-8"))
        self.assertEqual(bpy.ops.ed.undo(), {'FINISHED'})
        strip = bpy.context.scene.sequence_editor.strips[name]
        self.assertEqual((strip.frame_final_start, strip.frame_final_end, strip.text), (16, 40, "Before"))

    def test_role_bus_analysis_uses_native_gain_automation_and_mute(self):
        asset = self.root / "Stereo tone.wav"
        pcm = array('h', (int(3276 * math.sin(math.tau * i / 48)) for i in range(48000))) * 2
        stereo = array('h', (sample for sample in pcm for _channel in range(2)))
        with wave.open(str(asset), "wb") as wav:
            wav.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
            wav.writeframes(stereo.tobytes())
        self.scene.frame_end = 57
        dialogue = self.editor.strips.new_sound("Dialog", str(asset), channel=3, frame_start=10)
        dialogue.alloy_audio_role = 'DIALOGUE'
        dialogue.volume = 0.5
        dialogue.keyframe_insert(data_path="volume", frame=10)
        dialogue.keyframe_insert(data_path="volume", frame=57)
        score = self.editor.strips.new_sound("Score", str(asset), channel=4, frame_start=10)
        score.alloy_audio_role = 'SCORE'
        foley = self.editor.strips.new_sound("Foley", str(asset), channel=5, frame_start=10)
        foley.alloy_audio_role = 'FOLEY'
        next(channel for channel in self.editor.channels if channel.number == 5).mute = True
        try:
            job = _alloy.vse_meter_start(self.scene)
        except NotImplementedError as error:
            self.skipTest(str(error))

        def complete(job):
            deadline = time.monotonic() + 10
            while True:
                status, _progress, result = _alloy.vse_meter_poll(job)
                if status != "running":
                    return status, result
                self.assertLess(time.monotonic(), deadline, "Role measurement did not finish")
                time.sleep(0.005)

        status, results = complete(job)
        self.assertEqual(status, "ready")
        self.assertEqual(results[1], (None, None))
        for reduced, original in zip(results[0], results[3]):
            self.assertAlmostEqual(original - reduced, 20 * math.log10(2.0), delta=0.15)
        self.assertAlmostEqual(results[3][0], -20.0, delta=0.15)
        self.assertAlmostEqual(results[3][1], -20.0, delta=0.2)
        job = _alloy.vse_meter_start(self.scene)
        _alloy.vse_meter_cancel(job)
        self.assertEqual(complete(job), ("canceled", None))


def test_vulkan_finishing():
    import traceback

    import gpu

    assert gpu.platform.backend_type_get() == 'VULKAN'
    fixture = AlloyVseTest()
    fixture.setUp()
    title = fixture.editor.strips.new_effect("Caption", 'TEXT', channel=3, frame_start=10, length=24)
    title.text = "Native caption"
    obj = bpy.context.object
    obj_name = obj.name
    for frame, value in [(10, 0.0), (46, 2.0)]:
        obj.location.x = value
        obj.keyframe_insert(data_path="location", index=0, frame=frame)
    window = bpy.context.window
    bpy.context.preferences.view.show_splash = False
    bpy.context.preferences.view.smooth_view = 0
    assert bpy.ops.screen.alloy_finishing_workspace() == {'FINISHED'}
    deadline = time.monotonic() + 20
    published = False

    def readback(area):
        path = str(fixture.root / (area.type + ".png"))
        with bpy.context.temp_override(window=window, area=area):
            assert bpy.ops.screen.screenshot_area(filepath=path) == {'FINISHED'}
        image = bpy.data.images.load(path)
        try:
            pixels = image.pixels[:]
            return pixels[0::4], pixels[1::4], pixels[2::4]
        finally:
            bpy.data.images.remove(image)

    def step():
        nonlocal published
        try:
            assert time.monotonic() < deadline, "VSE Finishing workspace did not show the native curve"
            if window.workspace.name != "VSE Finishing":
                return 0.1
            graph = next((area for area in window.screen.areas if area.type == 'GRAPH_EDITOR'), None)
            seq = next((area for area in window.screen.areas if area.type == 'SEQUENCE_EDITOR'), None)
            if graph is None or seq is None:
                return 0.1
            region = next(region for region in graph.regions if region.type == 'WINDOW')
            with bpy.context.temp_override(window=window, area=graph, region=region):
                if _alloy.studio_region_state() is not True:
                    return 0.1
                if _alloy.studio_active_curve() is None:
                    bpy.ops.graph.view_all()
                    x, y = region.view2d.view_to_region(10.0, 0.0, clip=False)
                    bpy.ops.graph.clickselect(mouse_x=x, mouse_y=y)
                    return 0.2
                model = alloy_finishing.curve_model(bpy.context)
                assert len(model["keys"]) == 2, model
                if not published:
                    published = _alloy.studio_model_set(json.dumps(model).encode("utf-8"))
                    return 0.2
            pixels = readback(graph)
            assert sum(g > 0.6 and b > 0.6 and r + 0.25 < g for r, g, b in zip(*pixels)) > 120, (
                "Velocity spline was not visible"
            )
            with bpy.context.temp_override(window=window, area=seq):
                assert _alloy.studio_region_state() is True
                assert bpy.context.sequencer_scene.sequence_editor.strips.get(title.name) == title
            pixels = readback(seq)
            assert sum(0.07 < r < 0.09 and r == g == b for r, g, b in zip(*pixels)) > 1000, (
                "Finishing sidebar was not visible"
            )
            bpy.ops.ed.undo_push(message="Before velocity edit")
            with bpy.context.temp_override(window=window, area=graph, region=region):
                bpy.context.view_layer.update()
                model = alloy_finishing.curve_model(bpy.context)
                before = model["keys"][0]["right"]
                command = {key: model[key] for key in ("scene", "owner", "revision")}
                command["action"] = dict(type="handle", index=0, side="right", point=(18.0, 0.75))
                assert bpy.ops.graph.alloy_velocity_edit('EXEC_DEFAULT', True, command=json.dumps(command)) == {'FINISHED'}
                assert tuple(_alloy.studio_active_curve().keyframe_points[0].handle_right) == (18.0, 0.75)
            assert bpy.ops.ed.undo() == {'FINISHED'}
            fcurve = bpy.data.objects[obj_name].animation_data.action.layers[0].strips[0].channelbags[0].fcurves[0]
            assert tuple(fcurve.keyframe_points[0].handle_right) == before
            print("Alloy Vulkan Finishing readback and velocity undo passed", flush=True)
        except Exception:
            traceback.print_exc()
        fixture.doCleanups()
        bpy.ops.wm.quit_blender()
        return None

    bpy.app.timers.register(step, first_interval=0.1)


if __name__ == "__main__":
    if bpy.app.background:
        unittest.main(argv=[__file__])
    else:
        test_vulkan_finishing()
