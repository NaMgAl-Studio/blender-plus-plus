# SPDX-FileCopyrightText: 2026 NaMgAl Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import unittest

import _alloy
import bpy


class StudioFallbackTest(unittest.TestCase):
    def test_background_uses_native_editor(self):
        self.assertTrue(bpy.app.background)
        self.assertIsNone(_alloy.studio_region_state())
        self.assertFalse(bpy.ops.screen.alloy_studio_toggle.poll())
        with self.assertRaisesRegex(RuntimeError, "active Vulkan editor"):
            _alloy.studio_region_set(True)

    def test_visibility_requires_bool(self):
        with self.assertRaises(TypeError):
            _alloy.studio_region_set("visible")


def test_vulkan_region():
    """Run with --gpu-backend vulkan in the GUI to check the composited region."""
    import tempfile
    import time
    import traceback
    from pathlib import Path

    import gpu

    assert gpu.platform.backend_type_get() == 'VULKAN'
    window = bpy.context.window
    area = next(area for area in window.screen.areas if area.type == 'VIEW_3D')
    area.ui_type = 'ShaderNodeTree'
    deadline = time.monotonic() + 30
    header = next(region for region in area.regions if region.type == 'HEADER')
    region = next(region for region in area.regions if region.type == 'WINDOW')
    handler = None
    drawn_size = None

    def mark_drawn():
        nonlocal drawn_size
        if bpy.context.area == area:
            drawn_size = gpu.state.active_framebuffer_get().viewport_get()[2:]

    def capture():
        with tempfile.TemporaryDirectory(prefix="alloy-studio-") as directory:
            path = str(Path(directory) / "editor.png")
            assert bpy.ops.screen.screenshot_area(filepath=path) == {'FINISHED'}
            image = bpy.data.images.load(path)
            try:
                image_width, image_height = image.size
                x = region.x - area.x
                top = min(region.y - area.y + region.height, image_height)
                width = min(128, region.width, image_width - x)
                height = min(160, region.height, top)
                pixels = image.pixels[:]
            finally:
                bpy.data.images.remove(image)

        rgba = [
            pixels[offset:offset + 4]
            for y in range(top - height, top)
            for offset in range(4 * (y * image_width + x), 4 * (y * image_width + x + width), 4)
        ]
        # A near-black panel with white text and a blue checker swatch.
        background = sum(1 for r, g, b, _a in rgba if r == g == b < 30 / 255)
        ink = sum(1 for r, g, b, _a in rgba if min(r, g, b) > 230 / 255)
        swatch = sum(1 for r, g, b, _a in rgba if b > g + 70 / 255 and g > r + 16 / 255)
        assert background > width * height // 2 and ink > 3 and swatch > 100, (
            f"Missing studio pixels in {width}x{height} capture: "
            f"background={background}, text={ink}, thumbnail={swatch}"
        )

    def step():
        nonlocal handler
        try:
            with bpy.context.temp_override(window=window, area=area, region=header):
                state = _alloy.studio_region_state()
                assert time.monotonic() < deadline, "Timed out waiting for the hosted shader region"
                if state is None:
                    return 0.1
                if handler is None:
                    assert state is False
                    assert bpy.ops.screen.alloy_studio_toggle() == {'FINISHED'}
                    assert _alloy.studio_region_state() is True
                    handler = bpy.types.SpaceNodeEditor.draw_handler_add(mark_drawn, (), 'WINDOW', 'POST_PIXEL')
                    return 0.1
                if drawn_size is None:
                    return 0.1
                assert drawn_size == (region.width, region.height), (
                    f"Studio drew to a {drawn_size[0]}x{drawn_size[1]} framebuffer "
                    f"for a {region.width}x{region.height} region"
                )
            with bpy.context.temp_override(window=window, area=area):
                capture()
            with bpy.context.temp_override(window=window, area=area, region=header):
                assert bpy.ops.screen.alloy_studio_toggle() == {'FINISHED'}
                assert _alloy.studio_region_state() is False
            print("Alloy Vulkan region readback passed", flush=True)
        except Exception:
            traceback.print_exc()
        if handler is not None:
            bpy.types.SpaceNodeEditor.draw_handler_remove(handler, 'WINDOW')
        bpy.ops.wm.quit_blender()
        return None

    bpy.context.preferences.view.show_splash = False
    bpy.app.timers.register(step, first_interval=0.1)


if __name__ == "__main__":
    if bpy.app.background:
        unittest.main(argv=["blender"])
    else:
        test_vulkan_region()
