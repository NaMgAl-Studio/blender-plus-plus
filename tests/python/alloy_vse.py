# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import math
import tempfile
import unittest
import wave
from pathlib import Path

import _alloy
import bpy
from bpy_extras import alloy_vse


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


if __name__ == "__main__":
    unittest.main(argv=[__file__])
