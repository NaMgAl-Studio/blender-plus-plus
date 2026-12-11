# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import sys
from os.path import dirname

import bpy
from bpy.props import FloatProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ExportHelper, ImportHelper


def _notes(operator, notes):
    if notes:
        tail = f" ({len(notes) - 1} more in the system console)" if len(notes) > 1 else ""
        operator.report({'WARNING'}, notes[0] + tail)
        for note in notes:
            print("Alloy FCPXML:", note)


class SEQUENCER_OT_alloy_import_fcpxml(Operator, ImportHelper):
    """Import FCPXML 1.9-1.11 media clips into unused Sequencer channels"""
    bl_idname = "sequencer.alloy_import_fcpxml"
    bl_label = "Import FCPXML"
    bl_options = {'UNDO'}

    filename_ext = ".fcpxml"
    filter_glob: StringProperty(default="*.fcpxml", options={'HIDDEN'})
    media_root: StringProperty(
        name="Media Root", subtype='DIR_PATH', description="Defaults to the file's directory",
    )

    @classmethod
    def poll(cls, context):
        return context.scene is not None and context.area and context.area.type == 'SEQUENCE_EDITOR'

    def draw(self, _context):
        self.layout.prop(self, "media_root")

    def execute(self, context):
        from bpy_extras.alloy_vse import import_timeline

        path = bpy.path.abspath(self.filepath)
        root = bpy.path.abspath(self.media_root) if self.media_root else dirname(path)
        try:
            _created, notes = import_timeline(context.sequencer_scene or context.scene, path, media_root=root)
        except (OSError, ValueError, RuntimeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        _notes(self, notes)
        return {'FINISHED'}


class SEQUENCER_OT_alloy_export_fcpxml(Operator, ExportHelper):
    """Export the supported media strips and timeline markers as FCPXML 1.11"""
    bl_idname = "sequencer.alloy_export_fcpxml"
    bl_label = "Export FCPXML"
    filename_ext = ".fcpxml"
    filter_glob: StringProperty(default="*.fcpxml", options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return bool(context.area and context.area.type == 'SEQUENCE_EDITOR' and
                    (context.sequencer_scene or context.scene).sequence_editor)

    def execute(self, context):
        from bpy_extras.alloy_vse import export_timeline

        try:
            notes = export_timeline(context.sequencer_scene or context.scene, bpy.path.abspath(self.filepath))
        except (OSError, ValueError, RuntimeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        _notes(self, notes)
        return {'FINISHED'}


class SEQUENCER_OT_alloy_linear_exposure(Operator):
    """Add an animatable compositor modifier that grades RGB in scene-linear light"""
    bl_idname = "sequencer.alloy_linear_exposure"
    bl_label = "Add Linear Exposure"
    bl_options = {'REGISTER', 'UNDO'}

    exposure: FloatProperty(name="Exposure", min=-10.0, max=10.0, default=1.0)
    blend: FloatProperty(name="Blend", min=0.0, max=1.0, default=1.0, subtype='FACTOR')

    @classmethod
    def poll(cls, context):
        return bool(context.area and context.area.type == 'SEQUENCE_EDITOR' and context.active_strip and
                    context.active_strip.type != 'SOUND')

    def execute(self, context):
        from bpy_extras.alloy_vse import add_exposure

        try:
            add_exposure(context.scene, context.active_strip, self.exposure, self.blend)
        except (ValueError, RuntimeError, PermissionError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (
    SEQUENCER_OT_alloy_import_fcpxml,
    SEQUENCER_OT_alloy_export_fcpxml,
    SEQUENCER_OT_alloy_linear_exposure,
) if "_alloy" in sys.builtin_module_names else ()
