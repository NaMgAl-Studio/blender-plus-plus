# SPDX-FileCopyrightText: 2026 NaMgAl Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import json

import bpy
from bpy.types import Operator

try:
    import _alloy
except ImportError:  # Blender can be built without the optional studio.
    _alloy = None


def draw_studio_toggle(layout, text):
    state = _alloy.studio_region_state() if _alloy else None
    if state is not None:
        layout.operator("screen.alloy_studio_toggle", text=text, depress=state)
        if state and text == "Texture Sets":
            layout.operator("paint.alloy_studio_assets", text="", icon='ASSET_MANAGER')


def start_studio_sync():
    if _alloy and not bpy.app.timers.is_registered(_sync):
        bpy.app.timers.register(_sync, first_interval=0.05)


_messages = {}


def _sync():
    from bpy_extras import alloy_paint_studio

    active = set()
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type not in {'VIEW_3D', 'IMAGE_EDITOR'}:
                continue
            region = next((item for item in area.regions if item.type == 'WINDOW'), None)
            if region is None:
                continue
            with bpy.context.temp_override(window=window, area=area, region=region):
                if _alloy.studio_region_state() is not True:
                    continue
                key = (window.as_pointer(), area.as_pointer())
                active.add(key)
                command = _alloy.studio_command_take()
                if command is not None:
                    try:
                        result = bpy.ops.paint.alloy_studio_edit('EXEC_DEFAULT', True, command=command.decode("utf-8"))
                        _messages[key] = "" if 'FINISHED' in result else "The paint command was not applied."
                    except RuntimeError as error:
                        _messages[key] = str(error)
                model = alloy_paint_studio.model(bpy.context, _messages.get(key, ""))
                _alloy.studio_model_set(json.dumps(model, ensure_ascii=False).encode("utf-8"))
    for key in _messages.keys() - active:
        del _messages[key]
    return 0.12 if active else None


class SCREEN_OT_alloy_studio_toggle(Operator):
    bl_idname = "screen.alloy_studio_toggle"
    bl_label = "Toggle Studio Region"
    bl_description = "Switch between the native editor region and the Vulkan studio"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, _context):
        return _alloy is not None and _alloy.studio_region_state() is not None

    def execute(self, context):
        try:
            show = not _alloy.studio_region_state()
            _alloy.studio_region_set(show)
            if context.area.type in {'VIEW_3D', 'IMAGE_EDITOR'}:
                if show:
                    context.space_data.show_region_asset_shelf = True
                    start_studio_sync()
        except RuntimeError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (SCREEN_OT_alloy_studio_toggle,)
