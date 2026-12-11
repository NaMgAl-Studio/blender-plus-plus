# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

from dataclasses import dataclass, field
import json

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import Operator, Panel
from bpy_extras.io_utils import ExportHelper

from .space_alloy_studio import _alloy, start_studio_sync, studio_workspace

if _alloy is not None:
    from bpy_extras import alloy_finishing as finishing


@dataclass
class Inspector:
    meter: object = field(default_factory=lambda: finishing.MeterState())
    page: int = 0


_inspectors = {}


def inspector(key):
    if key not in _inspectors:
        _inspectors[key] = Inspector()
    return _inspectors[key]


def prune(active):
    for key in _inspectors.keys() - active:
        state = _inspectors.pop(key)
        if state.meter.job is not None:
            state.meter.cancel()


def sync_command(context, command, key):
    envelope = json.loads(command)
    scene = finishing.editor_scene(context)
    finishing.validate_handle(envelope["scene"], scene)
    action = envelope["action"]
    kind = action["type"]
    if context.area.type == 'GRAPH_EDITOR':
        op = bpy.ops.graph.alloy_velocity_edit
    elif kind == "save":
        op = bpy.ops.sequencer.alloy_caption_edit
    else:
        state = inspector(key)
        if kind == "cue_page":
            state.page = action["page"]
        elif kind == "measure":
            if context.screen.is_animation_playing:
                raise RuntimeError("Stop playback before measuring the scene range.")
            state.meter.start(scene)
        elif kind == "cancel_measure":
            state.meter.cancel()
        elif kind == "import_fcpxml":
            bpy.ops.sequencer.alloy_import_fcpxml('INVOKE_DEFAULT')
        elif kind == "export_fcpxml":
            bpy.ops.sequencer.alloy_export_fcpxml('INVOKE_DEFAULT')
        elif kind in {"export_srt", "export_vtt"}:
            bpy.ops.sequencer.alloy_export_captions('INVOKE_DEFAULT', format='WEBVTT' if kind == "export_vtt" else 'SRT')
        elif kind == "bridge":
            bpy.ops.scene.alloy_dori_bridge('INVOKE_DEFAULT')
        else:
            raise ValueError("Unknown finishing command.")
        return
    if op('EXEC_DEFAULT', True, command=command) != {'FINISHED'}:
        raise RuntimeError("The finishing edit was not applied.")


class GRAPH_OT_alloy_velocity_edit(Operator):
    bl_idname = "graph.alloy_velocity_edit"
    bl_label = "Edit F-Curve Handle"
    bl_options = {'INTERNAL', 'UNDO'}

    command: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _alloy is not None and context.area is not None and context.area.type == 'GRAPH_EDITOR'

    def execute(self, context):
        try:
            finishing.edit_curve(context, json.loads(self.command))
        except finishing.ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class SEQUENCER_OT_alloy_caption_edit(Operator):
    bl_idname = "sequencer.alloy_caption_edit"
    bl_label = "Edit Caption Cue"
    bl_options = {'INTERNAL', 'UNDO'}

    command: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _alloy is not None and finishing.editor_scene(context) is not None

    def execute(self, context):
        try:
            finishing.edit_caption(context, json.loads(self.command))
        except finishing.ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class SEQUENCER_OT_alloy_export_captions(Operator, ExportHelper):
    bl_idname = "sequencer.alloy_export_captions"
    bl_label = "Export Caption Cues"
    bl_description = "Export unmuted top-level Text strips from the scene frame origin"

    format: EnumProperty(name="Format", items=(
        ('SRT', "SubRip (.srt)", ""), ('WEBVTT', "WebVTT (.vtt)", ""),
    ))
    filter_glob: StringProperty(default="*.srt;*.vtt", options={'HIDDEN'})

    @property
    def filename_ext(self):
        return ".vtt" if self.format == 'WEBVTT' else ".srt"

    @classmethod
    def poll(cls, context):
        scene = finishing.editor_scene(context) if _alloy is not None else None
        return scene is not None and scene.sequence_editor is not None

    def draw(self, _context):
        self.layout.prop(self, "format")

    def execute(self, context):
        try:
            path = bpy.path.ensure_ext(bpy.path.abspath(self.filepath), self.filename_ext)
            count = finishing.export_captions(finishing.editor_scene(context), path, int(self.format == 'WEBVTT'))
        except finishing.ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'INFO'}, f"Exported {count} caption cues")
        return {'FINISHED'}


class SCENE_OT_alloy_dori_bridge(Operator):
    bl_idname = "scene.alloy_dori_bridge"
    bl_label = "Dori Bridge Controls"
    bl_description = "Connect to the authenticated local peer or exchange the current playhead"
    bl_options = {'INTERNAL'}

    action: EnumProperty(name="Action", items=(
        ('CONNECT', "Connect", ""),
        ('DISCONNECT', "Disconnect", ""),
        ('SEND', "Send Playhead", ""),
        ('APPLY', "Apply Peer Playhead", ""),
    ), options={'SKIP_SAVE'})
    project: StringProperty(name="Project ID", maxlen=128)
    writer: BoolProperty(name="Request Transport Writer", default=False)

    @classmethod
    def poll(cls, context):
        return _alloy is not None and finishing.editor_scene(context) is not None

    def invoke(self, context, _event):
        scene = finishing.editor_scene(context)
        bridge = finishing._bridges.get(scene.session_uid)
        if bridge and bridge.client:
            self.action = 'APPLY' if bridge.pending is not None else 'DISCONNECT'
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        layout.label(text=finishing.bridge_status(finishing.editor_scene(context)), translate=False)
        layout.prop(self, "action")
        if self.action == 'CONNECT':
            layout.prop(self, "project")
            layout.prop(self, "writer")

    def execute(self, context):
        try:
            finishing.bridge_command(finishing.editor_scene(context), self.action,
                                     project=self.project, writer=self.writer)
        except finishing.ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


def _draw_status(layout, context):
    layout.label(text=_alloy.studio_spatial_status(), translate=False)
    layout.label(text=finishing.bridge_status(context.scene), translate=False)
    layout.operator("scene.alloy_dori_bridge", icon='LINKED')


class SCENE_PT_alloy_audio_status(Panel):
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "scene"
    bl_label = "Studio Audio and Bridge"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        _draw_status(self.layout, context)


class VIEW3D_PT_alloy_audio_status(Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Studio"
    bl_label = "Audio and Bridge"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        _draw_status(self.layout, context)


class SCREEN_OT_alloy_finishing_workspace(Operator):
    bl_idname = "screen.alloy_finishing_workspace"
    bl_label = "Set Up VSE Finishing Studio"
    bl_description = "Open a VSE Finishing workspace with the Sequencer and a wide Graph Editor"

    @classmethod
    def poll(cls, context):
        return _alloy is not None and not bpy.app.background and context.window is not None

    def execute(self, context):
        def configure(window):
            areas = window.screen.areas
            seq = max((item for item in areas if item.type == 'SEQUENCE_EDITOR'),
                      key=lambda area: area.width * area.height, default=None)
            if seq is None:
                seq = max(areas, key=lambda area: area.width * area.height)
            graph = max((item for item in areas if item.type == 'GRAPH_EDITOR' and item.width >= seq.width // 2),
                        key=lambda area: area.width * area.height, default=None)
            if graph is None:
                before = {area.as_pointer() for area in areas}
                with bpy.context.temp_override(window=window, area=seq):
                    result = bpy.ops.screen.area_split('EXEC_DEFAULT', direction='HORIZONTAL', factor=0.46,
                                                      cursor=(seq.x + seq.width // 2, seq.y + seq.height // 2))
                if result == {'FINISHED'}:
                    added = next(area for area in areas if area.as_pointer() not in before)
                    graph, seq = sorted((seq, added), key=lambda area: area.y)
                else:
                    graph = next((area for area in areas if area.type == 'DOPESHEET_EDITOR' and area.width >= seq.width // 2),
                                 None)
                    if graph is None:
                        print("Could not split the VSE Finishing workspace; keeping the native layout.")
            seq.type = 'SEQUENCE_EDITOR'
            seq.spaces.active.view_type = 'SEQUENCER'
            if window.workspace.sequencer_scene is None:
                window.workspace.sequencer_scene = window.scene
            if graph is not None:
                graph.type = 'GRAPH_EDITOR'
                graph.spaces.active.mode = 'FCURVES'

            def mount():
                if window.workspace.name != "VSE Finishing":
                    return None
                for area in (seq, graph):
                    if area is not None:
                        with bpy.context.temp_override(window=window, area=area):
                            if _alloy.studio_region_state() is False:
                                _alloy.studio_region_set(True)
                start_studio_sync()
                return None

            bpy.app.timers.register(mount, first_interval=0.1)

        try:
            studio_workspace(context, "VSE Finishing", configure)
        except RuntimeError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


@bpy.app.handlers.persistent
def _reset_runtime(_unused=None):
    finishing.clear_bridges()
    prune(set())


def register_runtime():
    if _alloy is not None:
        bpy.app.handlers.load_pre.append(_reset_runtime)


def unregister_runtime():
    if _alloy is not None:
        if _reset_runtime in bpy.app.handlers.load_pre:
            bpy.app.handlers.load_pre.remove(_reset_runtime)
        _reset_runtime()


classes = (
    GRAPH_OT_alloy_velocity_edit,
    SEQUENCER_OT_alloy_caption_edit,
    SEQUENCER_OT_alloy_export_captions,
    SCENE_OT_alloy_dori_bridge,
    SCENE_PT_alloy_audio_status,
    VIEW3D_PT_alloy_audio_status,
    SCREEN_OT_alloy_finishing_workspace,
) if _alloy is not None else ()
