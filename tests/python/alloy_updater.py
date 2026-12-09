# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bpy
from bl_operators import alloy_update


class AlloyUpdaterTest(unittest.TestCase):
    def test_automatic_checks_are_opt_in_and_persistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "alloy_updates.json"
            with (
                    patch.object(alloy_update, "_settings_path", return_value=path),
                    patch.object(alloy_update, "_automatic", False),
                    patch.object(alloy_update, "_last_check", 0),
            ):
                self.assertEqual(alloy_update._load_settings(), (False, 0))
                alloy_update._save_settings(True, 12345)
                self.assertEqual(alloy_update._load_settings(), (True, 12345))

    def test_native_operator_refuses_network_in_offline_mode(self):
        self.assertTrue(alloy_update.available())
        self.assertFalse(bpy.app.online_access)
        with patch.object(alloy_update.subprocess, "Popen") as worker:
            with self.assertRaisesRegex(RuntimeError, "Online access is disabled"):
                bpy.ops.wm.alloy_check_for_updates()
            worker.assert_not_called()

    def test_handoff_is_kept_inside_the_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            app = root / "blender"
            handoff = root / ".alloy-update" / "handoff-test"
            handoff.mkdir(parents=True)
            (handoff.parent / "handoff-unrelated").mkdir()
            self.assertEqual(alloy_update._handoff_file(app, handoff / "healthy", "healthy"), handoff / "healthy")
            unexpected = root / "handoff-unrelated"
            unexpected.mkdir()
            with self.assertRaisesRegex(ValueError, "Invalid Alloy update handoff"):
                alloy_update._handoff_file(app, unexpected / "healthy", "healthy")

            if os.name == 'nt' and len(root.drive) == 2:
                # Rust's canonicalize returns a verbatim Windows path.
                verbatim = Path("\\\\?\\" + str(handoff / "healthy"))
                self.assertEqual(alloy_update._handoff_file(app, verbatim, "healthy"), handoff / "healthy")
            elif os.name == 'posix':
                alias = handoff.parent / "handoff-alias"
                alias.symlink_to(unexpected, target_is_directory=True)
                with self.assertRaisesRegex(ValueError, "Invalid Alloy update handoff"):
                    alloy_update._handoff_file(app, alias / "healthy", "healthy")

    def test_restart_refuses_unsaved_image_changes_in_saved_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = bpy.data.images.new("Unsaved update test image", 2, 2)
            image.use_fake_user = True
            try:
                bpy.ops.wm.save_as_mainfile(filepath=str(Path(tmp) / "project.blend"), check_existing=False)
                self.assertIsNone(alloy_update._restart_problem())
                image.pixels[0] = 0.5
                self.assertTrue(image.is_dirty)
                self.assertFalse(bpy.data.is_dirty)
                self.assertIn("Save modified", alloy_update._restart_problem())
            finally:
                bpy.data.images.remove(image)


if __name__ == "__main__":
    unittest.main(argv=[__file__])
