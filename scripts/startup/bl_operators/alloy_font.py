# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import sys
from os.path import dirname

import bpy
from bpy.props import EnumProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper


def _target(context):
    if context.area and context.area.type == 'SEQUENCE_EDITOR':
        strip = context.active_strip
        return strip if isinstance(strip, bpy.types.TextStrip) else None
    obj = context.object
    if obj and obj.type == 'FONT' and obj.mode == 'OBJECT':
        return obj.data
    return None


class FONT_OT_alloy_assign_catalog_face(Operator, ImportHelper):
    """Verify a face in a local catalog and pack it into the active text"""
    bl_idname = "font.alloy_assign_catalog_face"
    bl_label = "Assign Verified Font"
    bl_options = {'UNDO'}

    filter_glob: StringProperty(default="*.txt", options={'HIDDEN'})
    font_root: StringProperty(
        name="Catalog Root", subtype='DIR_PATH', description="Defaults to the catalog file's directory",
    )
    family: StringProperty(name="Family", maxlen=128)
    style: StringProperty(name="Style", default="Regular", maxlen=128)
    slot: EnumProperty(
        name="Style Slot",
        items=(
            ('font', "Regular", ""),
            ('font_bold', "Bold", ""),
            ('font_italic', "Italic", ""),
            ('font_bold_italic', "Bold Italic", ""),
        ),
    )

    @classmethod
    def poll(cls, context):
        return _target(context) is not None

    def draw(self, context):
        for prop in ("font_root", "family", "style"):
            self.layout.prop(self, prop)
        if isinstance(_target(context), bpy.types.TextCurve):
            self.layout.prop(self, "slot")

    def execute(self, context):
        from bpy_extras.alloy_font import assign

        target = _target(context)
        path = bpy.path.abspath(self.filepath)
        root = bpy.path.abspath(self.font_root) if self.font_root else dirname(path)
        try:
            assign(target, path, root, self.family, self.style,
                   slot=self.slot if isinstance(target, bpy.types.TextCurve) else 'font')
        except (OSError, TypeError, ValueError, RuntimeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (FONT_OT_alloy_assign_catalog_face,) if "_alloy" in sys.builtin_module_names else ()
