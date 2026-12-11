# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import hashlib
import json
from pathlib import Path
import tempfile
import time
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

    def test_same_verified_font_is_shared_without_reusing_changed_source_bytes(self):
        original = alloy_font.assign(self.obj.data, self.manifest, self.root, "Roboto", "Regular")
        editor = bpy.context.scene.sequence_editor_create()
        strip = editor.strips.new_effect("Verified title", 'TEXT', channel=1, frame_start=1, length=9)
        strip.text = "Title"
        self.assertEqual(alloy_font.assign(strip, self.manifest, self.root, "Roboto", "Regular"), original)
        path = Path(__file__).resolve().parents[1] / "files" / "blenfont" / "noto_fonts" / "NotoSans-Regular.otf"
        replacement = path.read_bytes()
        self.font.write_bytes(replacement)
        digest = hashlib.sha256(replacement).hexdigest()
        line = self.manifest.read_text(encoding="utf-8").replace("Roboto", "Noto Sans").replace(self.sha, digest)
        self.manifest.write_text(line, encoding="utf-8")
        result = alloy_font.assign(strip, self.manifest, self.root, "Noto Sans", "Regular")
        self.assertNotEqual(result, original)
        self.assertEqual(self.obj.data.font, original)
        self.assertEqual(result.packed_file.data, replacement)


def test_vulkan_font_specimens():
    import traceback

    import _alloy
    import gpu
    from bl_ui import space_alloy_fonts

    assert gpu.platform.backend_type_get() == 'VULKAN'
    fixture = AlloyFontTest()
    fixture.setUp()
    window = bpy.context.window
    bpy.context.preferences.view.show_splash = False
    area = next(area for area in window.screen.areas if area.type == 'PROPERTIES')
    area.spaces.active.context = 'DATA'
    path = str(fixture.root / "specimens.png")
    deadline = time.monotonic() + 20
    baseline = None

    def readback():
        assert bpy.ops.screen.screenshot_area(filepath=path) == {'FINISHED'}
        image = bpy.data.images.load(path)
        try:
            return image.size[0], image.pixels[0::4]
        finally:
            bpy.data.images.remove(image)

    def step():
        nonlocal baseline
        try:
            assert time.monotonic() < deadline, "Verified specimen thumbnails were not drawn"
            region = next(region for region in area.regions if region.type == 'WINDOW')
            with bpy.context.temp_override(window=window, area=area, region=region):
                assert space_alloy_fonts.target(bpy.context) == fixture.obj.data
                if _alloy.studio_region_state(True) is False:
                    assert bpy.ops.font.alloy_specimen_toggle() == {'FINISHED'}
                    return 0.2
                model = space_alloy_fonts.model(bpy.context, "")
                if not _alloy.studio_model_set(json.dumps(model).encode("utf-8"), True):
                    return 0.1
                if baseline is None:
                    _, baseline = readback()
                    assert bpy.ops.font.alloy_catalog_open(filepath=str(fixture.manifest)) == {'FINISHED'}
                    return 0.8
                width, pixels = readback()
                streak = 0
                for y in range(0, len(pixels), width):
                    count = sum(after > 0.85 and before < 0.2
                                for before, after in zip(baseline[y:y + width], pixels[y:y + width]))
                    streak = streak + 1 if count >= 12 else 0
                    if streak >= 14:
                        break
                else:
                    return 0.2
                bpy.context.view_layer.update()
                model = space_alloy_fonts.model(bpy.context, "")
                command = {key: model[key] for key in ("target", "revision")}
                command["action"] = dict(type="assign", family="Roboto", style="Regular", sha256=fixture.sha)
                assert bpy.ops.font.alloy_specimen_assign('EXEC_DEFAULT', True, command=json.dumps(command)) == {'FINISHED'}
                assert fixture.obj.data.font["alloy_font_catalog"]["sha256"] == fixture.sha
                assert bpy.ops.font.alloy_specimen_toggle() == {'FINISHED'}
                assert _alloy.studio_region_state(True) is False
            print("Alloy Vulkan Font Specimens readback and native assignment passed", flush=True)
        except Exception:
            traceback.print_exc()
        fixture.doCleanups()
        bpy.ops.wm.quit_blender()
        return None

    bpy.app.timers.register(step, first_interval=0.2)


if __name__ == "__main__":
    if bpy.app.background:
        unittest.main(argv=[__file__])
    else:
        test_vulkan_font_specimens()
