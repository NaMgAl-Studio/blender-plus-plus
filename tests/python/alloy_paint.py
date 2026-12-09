# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import struct
import unittest

import _alloy
import bpy


def pixel(image, tile, x, y):
    return struct.unpack("=4f", _alloy.paint_pixels(image, tile, (x, y, 1, 1)))


class AlloyPaintTest(unittest.TestCase):
    def image(self, name, *, data=False):
        image = bpy.data.images.new(name, 16, 16, alpha=True, float_buffer=True,
                                    is_data=data, tiled=True)
        image.use_fake_user = True
        image.tiles[0].generated_color = (0.0, 0.0, 0.0, 0.0)
        _alloy.paint_add_tile(image, 1002, 16, 16)
        return image

    def test_multichannel_stroke_crosses_udim_seam_and_undoes_together(self):
        color = self.image("Alloy stroke color")
        rough = self.image("Alloy stroke roughness", data=True)
        bpy.ops.ed.undo_push(message="Before Alloy stroke")
        targets = [(image, number, channel, rgba)
                   for image, channel, rgba in ((color, 0, (0.8, 0.1, 0.2, 1.0)),
                                                (rough, 2, (0.7, 0.0, 0.0, 1.0)))
                   for number in (1001, 1002)]
        self.assertEqual(_alloy.paint_stroke(targets, [(1.0, 0.5, 1.0)], (2.0, 1.0, 1.0, 0.5)), 4)
        self.assertAlmostEqual(pixel(color, 1001, 15, 8)[0], 0.8, places=6)
        self.assertEqual(pixel(color, 1001, 15, 8), pixel(color, 1002, 0, 8))
        self.assertAlmostEqual(pixel(rough, 1002, 0, 8)[1], 0.7, places=6)
        self.assertEqual(bpy.ops.ed.undo(), {'FINISHED'})
        self.assertEqual(pixel(bpy.data.images["Alloy stroke color"], 1001, 15, 8), (0.0,) * 4)
        self.assertEqual(pixel(bpy.data.images["Alloy stroke roughness"], 1002, 0, 8), (0.0,) * 4)

    def test_rejected_compose_does_not_write_any_tile(self):
        output = self.image("Alloy composed texture")
        mask = self.image("Alloy mask", data=True)
        bpy.ops.ed.undo_push(message="Before Alloy compose")
        rect = (2, 3, 2, 1)
        base = ((0.8, 0.1, 0.4, 1.0), None, 1.0, 0)
        self.assertEqual(_alloy.paint_compose([
            (mask, 1002, 6, rect, [((0.5, 0.0, 0.0, 1.0), None, 1.0, 0)]),
        ]), 1)
        tinted = ((0.5, 1.0, 1.0, 1.0), mask, 1.0, 1)
        with self.assertRaises(ValueError):
            _alloy.paint_compose([(output, 1002, 0, rect, [base]), (output, 1003, 0, rect, [base])])
        self.assertEqual(pixel(output, 1002, 2, 3), (0.0,) * 4)
        self.assertEqual(_alloy.paint_compose([(output, 1002, 0, rect, [base, tinted])]), 1)
        self.assertAlmostEqual(pixel(output, 1002, 2, 3)[0], 0.6, places=6)
        self.assertEqual(pixel(output, 1002, 2, 2), (0.0,) * 4)


if __name__ == "__main__":
    unittest.main(argv=[__file__])
