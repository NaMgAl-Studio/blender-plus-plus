# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import sys

from bpy.types import Panel


class _AlloyDeformPanel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Alloy"

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'


class VIEW3D_PT_alloy_deform(_AlloyDeformPanel, Panel):
    bl_label = "Alloy Deform"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        prefs = context.scene.alloy_deform
        obj = context.object
        if obj and obj.type == 'MESH':
            layout.prop(obj.alloy_deform, "role")
        else:
            layout.label(text="Select a mesh to assign a simulation role", icon='MESH_DATA')
        layout.separator()
        layout.operator_context = 'INVOKE_DEFAULT'
        layout.operator("view3d.alloy_deform_preview", icon='PLAY')
        layout.prop(prefs, "cache_directory")
        row = layout.row(align=True)
        row.operator("view3d.alloy_deform_bake", text="Bake PC2", icon='FILE_CACHE').mode = 'PC2'
        row.operator("view3d.alloy_deform_bake", text="Bake Shape Keys", icon='SHAPEKEY_DATA').mode = 'SHAPE_KEYS'


class VIEW3D_PT_alloy_deform_material(_AlloyDeformPanel, Panel):
    bl_label = "Material and Attachments"
    bl_parent_id = "VIEW3D_PT_alloy_deform"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (super().poll(context) and obj and obj.type == 'MESH' and
                obj.alloy_deform.role in {'CLOTH', 'SOFT_BODY'})

    def draw(self, context):
        obj = context.object
        settings = obj.alloy_deform
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        cloth = settings.role == 'CLOTH'
        preset = "view3d.alloy_deform_cloth_preset" if cloth else "view3d.alloy_deform_soft_body_preset"
        layout.operator_menu_enum(preset, "preset", text="Material Presets")
        col = layout.column(align=True)
        for name in (("density", "stretch", "area", "bend", "preserve_rest_angles", "stitch") if cloth else
                     ("volume_density", "young", "poisson", "cage_resolution")):
            col.prop(settings, name)
        col = layout.column(align=True)
        col.prop(settings, "friction")
        col.prop(settings, "self_friction")
        col.prop_search(settings, "stiffness_group", obj, "vertex_groups")
        col.prop_search(settings, "density_group", obj, "vertex_groups")
        if cloth:
            col.prop_search(settings, "bend_group", obj, "vertex_groups")
        if settings.stiffness_group or settings.density_group or (cloth and settings.bend_group):
            col.prop(settings, "weight_min_scale")
        col = layout.column(align=True)
        col.prop_search(settings, "pin_group", obj, "vertex_groups")
        if settings.pin_group:
            col.prop(settings, "pin_threshold")
            col.prop(settings, "pin_target")
            col.prop(settings, "soft_pins")
            if settings.soft_pins:
                col.prop(settings, "attachment")
        col = layout.column(align=True)
        col.prop(settings, "use_plasticity")
        if settings.use_plasticity:
            col.prop(settings, "yield_strain")
            col.prop(settings, "plastic_flow")
        if cloth:
            col.prop(settings, "use_tearing")
            if settings.use_tearing:
                col.prop(settings, "tear_ratio")


class VIEW3D_PT_alloy_deform_solver(_AlloyDeformPanel, Panel):
    bl_label = "Solver and Collision"
    bl_parent_id = "VIEW3D_PT_alloy_deform"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        settings = context.scene.alloy_deform
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.operator_menu_enum("view3d.alloy_deform_quality_preset", "preset")
        col = layout.column(align=True)
        for name in ("substeps", "iterations", "damping", "wind", "initialization"):
            col.prop(settings, name)
        col = layout.column(align=True)
        for name in ("body_radius", "body_stiffness", "friction_smoothing", "query_radius", "reuse_contacts"):
            col.prop(settings, name)
        col.prop(settings, "self_collision")
        if settings.self_collision:
            for name in ("self_radius", "self_stiffness", "filter_rings"):
                col.prop(settings, name)
        col.prop(settings, "dat")
        if settings.dat:
            col.prop(settings, "joint_dat")
            col.prop(settings, "dat_safety")
        col = layout.column(align=True)
        col.prop(settings, "use_neural")
        if settings.use_neural:
            col.prop(settings, "checkpoint")
            if settings.checkpoint:
                col.prop(settings, "sha256")


classes = (
    VIEW3D_PT_alloy_deform,
    VIEW3D_PT_alloy_deform_material,
    VIEW3D_PT_alloy_deform_solver,
) if "_alloy" in sys.builtin_module_names else ()
