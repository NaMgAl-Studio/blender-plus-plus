# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import tempfile
import unittest
from pathlib import Path

import bpy


class AlloyAudioTest(unittest.TestCase):
    def test_role_storage_copies_and_reopens_without_implicitly_enabling_spatial_audio(self):
        speaker = bpy.data.speakers.new("A")
        self.assertEqual(speaker.alloy_audio_role, 'UNASSIGNED')
        self.assertFalse(speaker.use_alloy_spatial_audio)
        speaker.alloy_audio_role = 'AMBIENCE'
        speaker.alloy_audio_subrole = "Room"

        other = speaker.copy()
        other.name = "B"
        other.alloy_audio_role = 'FOLEY'
        other.use_alloy_spatial_audio = True
        self.assertEqual(speaker.alloy_audio_role, 'AMBIENCE')
        self.assertEqual(other.alloy_audio_subrole, "Room")
        scene = bpy.context.scene
        for source in (speaker, other):
            scene.collection.objects.link(bpy.data.objects.new(source.name, source))
        cube = bpy.data.objects["Cube"]
        self.assertFalse(cube.alloy_acoustic_occluder)
        cube.alloy_acoustic_occluder = True

        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "roles.blend")
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
            self.assertEqual(bpy.data.speakers["A"].alloy_audio_role, 'AMBIENCE')
            self.assertFalse(bpy.data.speakers["A"].use_alloy_spatial_audio)
            self.assertEqual(bpy.data.speakers["B"].alloy_audio_subrole, "Room")
            self.assertTrue(bpy.data.speakers["B"].use_alloy_spatial_audio)
            self.assertTrue(bpy.data.objects["Cube"].alloy_acoustic_occluder)


if __name__ == "__main__":
    unittest.main(argv=[__file__])
