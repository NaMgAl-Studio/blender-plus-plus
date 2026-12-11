# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import json

import bpy
from bpy.props import BoolProperty, IntProperty, StringProperty
from bpy.types import NodeTree, Operator
from bpy_extras import alloy_matgraph as graph
from bpy_extras.io_utils import ExportHelper, ImportHelper

from .space_alloy_studio import _alloy, draw_studio_toggle, studio_workspace


class AlloyTextureGraphTree(NodeTree):
    bl_idname = graph.TREE_TYPE
    bl_label = "Texture Graph"
    bl_icon = 'TEXTURE'


class _GraphOperator:
    @classmethod
    def poll(cls, context):
        if _alloy is None:
            return False
        try:
            graph._target(context)
        except ValueError as error:
            cls.poll_message_set(str(error))
            return False
        return True

    def submit(self, context, **action):
        try:
            graph.edit(context, graph.command(context, **action))
        except graph.ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class NODE_OT_alloy_graph_edit(_GraphOperator, Operator):
    bl_idname = "node.alloy_graph_edit"
    bl_label = "Edit Texture Graph"
    bl_options = {'INTERNAL', 'UNDO'}

    command: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        if not self.command:
            return self.submit(context, op="initialize")
        try:
            graph.edit(context, json.loads(self.command))
        except graph.ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class NODE_OT_alloy_graph_import(_GraphOperator, Operator, ImportHelper):
    bl_idname = "node.alloy_graph_import"
    bl_label = "Import Texture Graph"
    bl_description = "Read Alloy JSON, an SBS subset or a bounded MCMAT package into the active material"
    bl_options = {'UNDO'}

    filter_glob: StringProperty(default="*.json;*.sbs;*.mcmat", options={'HIDDEN'})

    def execute(self, context):
        return self.submit(context, op="import", path=self.filepath)


class NODE_OT_alloy_graph_export(_GraphOperator, Operator, ExportHelper):
    bl_idname = "node.alloy_graph_export"
    bl_label = "Export Texture Graph"
    bl_description = "Export an Alloy MCMAT archive (no embedded Blender images)"
    filename_ext = ".mcmat"
    filter_glob: StringProperty(default="*.mcmat", options={'HIDDEN'})

    def execute(self, context):
        try:
            graph.export(context, self.filepath)
        except graph.ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class NODE_OT_alloy_graph_image(_GraphOperator, Operator):
    bl_idname = "node.alloy_graph_image"
    bl_label = "Bind Graph Image Input"
    bl_description = "Connect a named external graph input to a Blender UDIM image"
    bl_options = {'UNDO'}

    input_name: StringProperty(name="Input Name")
    image: StringProperty(name="Tiled Image")

    def invoke(self, context, _event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, _context):
        self.layout.prop(self, "input_name")
        self.layout.prop_search(self, "image", bpy.data, "images")

    def execute(self, context):
        return self.submit(context, op="image", name=self.input_name, image=self.image)


class NODE_OT_alloy_graph_cook(_GraphOperator, Operator):
    bl_idname = "node.alloy_graph_cook"
    bl_label = "Cook and Bind Texture Graph"

    size: IntProperty(name="Tile Size", default=256, min=64, max=1024)
    use_ao: BoolProperty(name="Apply Ambient Occlusion")
    use_displacement: BoolProperty(name="Use Material Displacement")

    def invoke(self, context, _event):
        state = graph._state(context.active_object.active_material)
        for key in graph._GRAPH_FLAGS:
            setattr(self, key, state[key])
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        try:
            graph.start(context, graph.command(context, op="cook",
                                               **{key: getattr(self, key) for key in graph._GRAPH_FLAGS}))
        except graph.ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class NODE_OT_alloy_graph_commit(_GraphOperator, Operator):
    bl_idname = "node.alloy_graph_commit"
    bl_label = "Install Cooked Texture Graph"
    bl_options = {'INTERNAL', 'UNDO'}

    target: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        try:
            skipped = graph.commit(context, int(self.target))
        except graph.ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if skipped:
            self.report({'WARNING'}, f"Preserved user links on: {', '.join(skipped)}")
        return {'FINISHED'}


def sync_command(context, data):
    command = json.loads(data)
    operation = command["action"]["op"]
    if operation == "cook":
        graph.start(context, command)
    elif operation == "cancel":
        graph.cancel(context, command)
    else:
        result = bpy.ops.node.alloy_graph_edit('EXEC_DEFAULT', True, command=data.decode("utf-8"))
        if 'FINISHED' not in result:
            raise RuntimeError("The Texture Graph command was not applied")


def draw_graph_header(context, layout):
    draw_studio_toggle(layout, "Studio Canvas")
    material = context.active_object.active_material if context.active_object else None
    if material and not material.get(graph.KEY):
        layout.operator("node.alloy_graph_edit", text="New", icon='ADD')
    layout.operator("node.alloy_graph_import", text="Import")
    layout.operator("node.alloy_graph_export", text="Export")
    layout.operator("node.alloy_graph_image", text="Image Input")
    if _alloy.studio_region_state() is not True:
        layout.operator("node.alloy_graph_cook", text="Cook")
        if _alloy.studio_region_state() is None:
            layout.label(text="Vulkan required for the interactive canvas")


class SCREEN_OT_alloy_material_workspace(Operator):
    bl_idname = "screen.alloy_material_workspace"
    bl_label = "Set Up Material Graph Studio"
    bl_description = "Create or open a Material Graph workspace with the procedural Texture Graph"

    @classmethod
    def poll(cls, context):
        return _alloy is not None and not bpy.app.background and context.window is not None

    def execute(self, context):
        def configure(window):
            areas = window.screen.areas
            area = next((item for item in areas if item.type == 'NODE_EDITOR' and
                         item.spaces.active.tree_type in {'ShaderNodeTree', graph.TREE_TYPE}), None)
            if area is None:
                area = max(areas, key=lambda item: item.width * item.height)
            area.ui_type = graph.TREE_TYPE
            area.spaces.active.show_region_toolbar = False
            area.spaces.active.show_region_ui = False
            with bpy.context.temp_override(window=window, area=area):
                if _alloy.studio_region_state() is False:
                    _alloy.studio_region_set(True)

        try:
            studio_workspace(context, "Material Graph", configure)
        except RuntimeError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


def register_runtime():
    if _alloy is not None:
        bpy.app.handlers.load_pre.append(graph.clear_runtime)


def unregister_runtime():
    if graph.clear_runtime in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(graph.clear_runtime)
    graph.clear_runtime()


classes = (
    AlloyTextureGraphTree,
    NODE_OT_alloy_graph_edit,
    NODE_OT_alloy_graph_import,
    NODE_OT_alloy_graph_export,
    NODE_OT_alloy_graph_image,
    NODE_OT_alloy_graph_cook,
    NODE_OT_alloy_graph_commit,
    SCREEN_OT_alloy_material_workspace,
) if _alloy is not None else ()
