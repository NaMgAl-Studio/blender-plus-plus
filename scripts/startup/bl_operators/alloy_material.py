# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import sys

import bpy
from bpy.props import BoolProperty, IntVectorProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper


def _context(context):
    obj = context.object
    if obj and obj.type == 'MESH' and obj.mode == 'OBJECT':
        material = obj.active_material
        space = context.space_data
        if space and space.type == 'NODE_EDITOR' and space.edit_tree != getattr(material, "node_tree", None):
            return None, None
        return material, obj.data
    return None, None


class NODE_OT_alloy_import_material(Operator, ImportHelper):
    """Cook an Alloy JSON, SBS, or MCMAT texture package into the active material"""
    bl_idname = "node.alloy_import_material"
    bl_label = "Cook Alloy Material"
    bl_options = {'UNDO'}

    filter_glob: StringProperty(default="*.json;*.sbs;*.mcmat", options={'HIDDEN'})
    resolution: IntVectorProperty(name="Resolution", size=2, default=(512, 512), min=1, max=8192)
    udims: StringProperty(name="UDIM Tiles", default="1001", description="Comma-separated tile numbers")
    apply_ao: BoolProperty(name="Multiply Ambient Occlusion", default=False)

    @classmethod
    def poll(cls, context):
        material, mesh = _context(context)
        return material is not None and mesh.uv_layers.active is not None

    def draw(self, _context):
        self.layout.prop(self, "resolution")
        self.layout.prop(self, "udims")
        self.layout.prop(self, "apply_ao")

    def execute(self, context):
        from bpy_extras.alloy_material import cook_and_bind

        material, mesh = _context(context)
        try:
            if len(self.udims) > 128:
                raise ValueError("Too many material UDIMs")
            tiles = [int(tile) for tile in self.udims.split(",")]
            (_node, skipped), unmapped = cook_and_bind(
                material, mesh, mesh.uv_layers.active.name, bpy.path.abspath(self.filepath),
                tuple(self.resolution), tiles, frame=context.scene.frame_current, use_ao=self.apply_ao,
            )
        except (OSError, ValueError, RuntimeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if skipped:
            self.report({'WARNING'}, "Preserved linked inputs: " + ", ".join(skipped))
        if unmapped:
            self.report({'WARNING'}, "Unmapped outputs: " + ", ".join(unmapped))
        return {'FINISHED'}


class NODE_OT_alloy_bind_paint_textures(Operator):
    """Connect the active material's saved paint textures without replacing user links"""
    bl_idname = "node.alloy_bind_paint_textures"
    bl_label = "Bind Alloy Paint Textures"
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        return _context(context)[0] is not None

    def execute(self, context):
        from bpy_extras.alloy_paint import bind_outputs

        try:
            _, skipped = bind_outputs(_context(context)[0])
        except (ValueError, RuntimeError, PermissionError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if skipped:
            self.report({'WARNING'}, "Preserved linked inputs: " + ", ".join(skipped))
        return {'FINISHED'}


class NODE_OT_alloy_remove_material_binding(Operator):
    """Remove the selected Alloy binding without deleting its texture images"""
    bl_idname = "node.alloy_remove_material_binding"
    bl_label = "Remove Alloy Texture Binding"
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        material, _mesh = _context(context)
        return bool(material and material.node_tree and material.node_tree.nodes.active)

    def execute(self, context):
        from bpy_extras.alloy_material import remove

        material, _mesh = _context(context)
        try:
            remove(material, material.node_tree.nodes.active)
        except (ValueError, RuntimeError, PermissionError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (
    NODE_OT_alloy_import_material,
    NODE_OT_alloy_bind_paint_textures,
    NODE_OT_alloy_remove_material_binding,
) if "_alloy" in sys.builtin_module_names else ()
