# SPDX-FileCopyrightText: 2026 Blender Authors
#
# SPDX-License-Identifier: Apache-2.0

import gzip
from pathlib import Path
import struct
import tempfile
import unittest

import bpy


class SpzImportTest(unittest.TestCase):
    header = struct.pack("<III4B", 0x5053474E, 2, 1, 0, 1, 0, 0)

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.temp_dir = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.temp_dir) / "one_gaussian.spz"

    def test_import_gaussian_pointcloud(self):
        position = b"".join(value.to_bytes(3, "little", signed=True) for value in (2, -4, 1))
        opacity_rgb = bytes((255, 128, 128, 128))
        scale = bytes((160, 160, 160))
        rotation = bytes((128, 128, 128))
        self.path.write_bytes(gzip.compress(self.header + position + opacity_rgb + scale + rotation))

        self.assertEqual(bpy.ops.wm.spz_import(filepath=str(self.path)), {"FINISHED"})
        cloud = bpy.context.view_layer.objects.active.data
        self.assertEqual(cloud.type, "GAUSSIAN_SPLAT")
        self.assertEqual(len(cloud.points), 1)
        self.assertEqual(tuple(cloud.points[0].co), (1.0, -0.5, -2.0))
        self.assertEqual(tuple(cloud.attributes["scale"].data[0].vector), (1.0, 1.0, 1.0))
        self.assertIn("rotation", cloud.attributes)
        self.assertIn("radiance:base", cloud.attributes)

    def test_truncated_payload_does_not_create_pointcloud(self):
        self.path.write_bytes(gzip.compress(self.header))

        with self.assertRaisesRegex(RuntimeError, "Error reading Gaussian attribute payload"):
            bpy.ops.wm.spz_import(filepath=str(self.path))
        self.assertEqual(len(bpy.data.pointclouds), 0)
        self.assertEqual(len(bpy.data.objects), 0)


if __name__ == "__main__":
    unittest.main(argv=[__file__])
