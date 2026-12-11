# SPDX-FileCopyrightText: 2026 NaMgAl Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import json
from time import monotonic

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


def studio_workspace(context, name, configure):
    window = context.window
    workspace = bpy.data.workspaces.get(name)
    if workspace is None:
        before = set(bpy.data.workspaces)
        if bpy.ops.workspace.duplicate() != {'FINISHED'}:
            raise RuntimeError(f"Could not create the {name} workspace")
        workspace, = set(bpy.data.workspaces) - before
        workspace.name = name
    window.workspace = workspace
    deadline = monotonic() + 3.0

    def setup():
        if window not in bpy.context.window_manager.windows[:]:
            return None
        if window.workspace != workspace:
            if monotonic() >= deadline:
                print(f"Could not activate the {name} workspace")
                return None
            return 0.05
        with bpy.context.temp_override(window=window):
            configure(window)
        start_studio_sync()
        return None

    bpy.app.timers.register(setup, first_interval=0.1)


_messages = {}
_graph_regions = set()


def _sync():
    from bpy_extras import alloy_matgraph, alloy_paint_studio
    from bpy_extras import alloy_finishing as finishing
    from . import space_alloy_finishing, space_alloy_fonts
    from .space_alloy_material import sync_command

    active = set()
    inspectors = set()
    graph_regions = set()
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type not in {'VIEW_3D', 'IMAGE_EDITOR', 'NODE_EDITOR',
                                 'GRAPH_EDITOR', 'SEQUENCE_EDITOR', 'PROPERTIES'}:
                continue
            region = next((item for item in area.regions if item.type == 'WINDOW'), None)
            if region is None:
                continue
            with bpy.context.temp_override(window=window, area=area, region=region):
                key = (window.as_pointer(), area.as_pointer())
                show_fonts = (area.type in {'PROPERTIES', 'SEQUENCE_EDITOR'} and
                              _alloy.studio_region_state(True) is True)
                if show_fonts and space_alloy_fonts.target(bpy.context) is None:
                    _alloy.studio_region_set(False, True)
                elif show_fonts:
                    font_key = (*key, "font")
                    command = _alloy.studio_command_take(True)
                    if command is not None:
                        try:
                            space_alloy_fonts.sync_command(command.decode("utf-8"))
                            _messages[font_key] = ""
                        except finishing.ERRORS as error:
                            _messages[font_key] = str(error)
                    if _alloy.studio_region_state(True) is True:
                        active.add(font_key)
                        model = space_alloy_fonts.model(bpy.context, _messages.get(font_key, ""))
                        _alloy.studio_model_set(json.dumps(model, ensure_ascii=False).encode("utf-8"), True)
                if area.type == 'PROPERTIES':
                    continue
                is_graph = area.type == 'NODE_EDITOR' and area.spaces.active.tree_type == alloy_matgraph.TREE_TYPE
                if area.type == 'NODE_EDITOR' and not is_graph:
                    if key in _graph_regions and _alloy.studio_region_state() is True:
                        _alloy.studio_region_set(False)
                    continue
                if _alloy.studio_region_state() is not True:
                    continue
                active.add(key)
                is_finishing = area.type in {'GRAPH_EDITOR', 'SEQUENCE_EDITOR'}
                if is_graph:
                    graph_regions.add(key)
                command = _alloy.studio_command_take()
                if command is not None:
                    try:
                        if is_graph:
                            sync_command(bpy.context, command)
                            _messages[key] = ""
                        elif is_finishing:
                            space_alloy_finishing.sync_command(bpy.context, command.decode("utf-8"), key)
                            _messages[key] = ""
                        else:
                            result = bpy.ops.paint.alloy_studio_edit('EXEC_DEFAULT', True, command=command.decode("utf-8"))
                            _messages[key] = "" if 'FINISHED' in result else "The paint command was not applied."
                    except (alloy_matgraph.ERRORS + finishing.ERRORS) as error:
                        _messages[key] = str(error)
                message = _messages.get(key, "")
                if area.type == 'GRAPH_EDITOR':
                    model = finishing.curve_model(bpy.context, message)
                elif area.type == 'SEQUENCE_EDITOR':
                    inspectors.add(key)
                    state = space_alloy_finishing.inspector(key)
                    model = finishing.inspector_model(bpy.context, state.meter, state.page, message)
                else:
                    adapter = alloy_matgraph if is_graph else alloy_paint_studio
                    model = adapter.model(bpy.context, message)
                _alloy.studio_model_set(json.dumps(model, ensure_ascii=False).encode("utf-8"))
    space_alloy_finishing.prune(inspectors)
    for key in _messages.keys() - active:
        del _messages[key]
    _graph_regions.clear()
    _graph_regions.update(graph_regions)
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
            if show:
                start_studio_sync()
        except RuntimeError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (SCREEN_OT_alloy_studio_toggle,)
