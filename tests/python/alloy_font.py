# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import hashlib
from pathlib import Path
import tempfile
import unittest

import bpy
from bpy_extras import alloy_font


class AlloyFontTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.font = self.root / "title.ttf"
        raw = (Path(__file__).resolve().parents[1] / "files" / "blenfont" / "Roboto.ttf").read_bytes()
        self.font.write_bytes(raw)
        self.sha = hashlib.sha256(raw).hexdigest()
        (self.root / "LICENSE.txt").write_text("License reference for the existing test fixture\n", encoding="utf-8")
        self.manifest = self.root / "manifest.txt"
        self.manifest.write_text(
            f"Roboto | Regular | title.ttf | Latn, Grek, Cyrl | Apache-2.0 | LICENSE.txt | "
            f"{self.sha} | https://example.invalid/font\n",
            encoding="utf-8",
        )
        bpy.ops.object.text_add()
        self.obj = bpy.context.object
        self.obj.data.body = "Title Ελληνικά Текст"

    def test_native_font_and_title_reload_without_source_file(self):
        bpy.ops.ed.undo_push(message="Before verified font")
        self.assertEqual(
            bpy.ops.font.alloy_assign_catalog_face(filepath=str(self.manifest), family="Roboto"),
            {'FINISHED'},
        )
        editor = bpy.context.scene.sequence_editor_create()
        strip = editor.strips.new_effect("Verified title", 'TEXT', channel=1, frame_start=1, length=9)
        strip.text = self.obj.data.body
        strip_font = alloy_font.assign(strip, self.manifest, self.root, "Roboto", "Regular")
        self.assertIsNotNone(strip_font.packed_file)
        self.assertEqual(self.obj.data.font["alloy_font_catalog"]["sha256"], self.sha)

        filepath = self.root / "title.blend"
        name = self.obj.name
        bpy.ops.wm.save_as_mainfile(filepath=str(filepath))
        self.font.unlink()
        bpy.ops.wm.open_mainfile(filepath=str(filepath), load_ui=False)
        obj = bpy.data.objects[name]
        strip = bpy.context.scene.sequence_editor.strips["Verified title"]
        self.assertEqual(obj.data.font["alloy_font_catalog"]["sha256"], self.sha)
        self.assertEqual(strip.font["alloy_font_catalog"]["sha256"], self.sha)
        self.assertIsNotNone(obj.data.font.packed_file)
        self.assertIsNotNone(strip.font.packed_file)
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        self.assertGreater(evaluated.dimensions.x, 0.0)

    def test_substituted_face_keeps_the_previous_assignment(self):
        original = self.obj.data.font
        raw = self.font.read_bytes()
        self.font.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            alloy_font.assign(self.obj.data, self.manifest, self.root, "Roboto", "Regular")
        self.assertEqual(self.obj.data.font, original)


if __name__ == "__main__":
    unittest.main(argv=[__file__])
