# SPDX-FileCopyrightText: 2026 NaMgAl Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

from bpy.types import Operator

try:
    import _alloy
except ImportError:  # Blender can be built without the optional studio.
    _alloy = None


def draw_studio_toggle(layout, text):
    state = _alloy.studio_region_state() if _alloy else None
    if state is not None:
        layout.operator("screen.alloy_studio_toggle", text=text, depress=state)


class SCREEN_OT_alloy_studio_toggle(Operator):
    bl_idname = "screen.alloy_studio_toggle"
    bl_label = "Toggle Studio Region"
    bl_description = "Switch between the native editor region and the Vulkan studio"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, _context):
        return _alloy is not None and _alloy.studio_region_state() is not None

    def execute(self, _context):
        try:
            _alloy.studio_region_set(not _alloy.studio_region_state())
        except RuntimeError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (SCREEN_OT_alloy_studio_toggle,)
