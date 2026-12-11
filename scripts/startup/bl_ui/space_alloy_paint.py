# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import json
from array import array
from math import hypot

import bpy
from bpy.props import EnumProperty, IntProperty, IntVectorProperty, StringProperty
from bpy.types import AssetShelf, Operator, WorkSpaceTool

from bpy_extras import alloy_paint_studio as studio
from bpy_extras import alloy_paint_gestures as gestures
from .space_alloy_studio import _alloy, start_studio_sync

ASSET = "alloy_paint_asset"
_ERRORS = (RuntimeError, ValueError, ReferenceError, PermissionError)


def studio_shelf_enabled(context):
    return (_alloy is not None and context.region is not None and
            context.region.type in {'ASSET_SHELF', 'ASSET_SHELF_HEADER'} and
            _alloy.studio_region_state() is True)


def draw_brush_controls(layout, context, brush):
    if _alloy is None or _alloy.studio_region_state() is not True:
        return
    row = layout.row(align=True)
    row.prop(brush, "flow", text="Flow", slider=True)
    row.prop(brush, "spacing", text="Spacing", slider=True)
    paint = context.tool_settings.image_paint
    if context.area.type == 'VIEW_3D':
        row.prop(paint, "use_symmetry_x", text="X", toggle=True)
        row.prop(paint, "use_symmetry_y", text="Y", toggle=True)
        row.prop(paint, "use_symmetry_z", text="Z", toggle=True)
        row.prop(paint, "use_stencil_layer", text="Stencil", toggle=True)


class PAINT_OT_alloy_studio_edit(Operator):
    bl_idname = "paint.alloy_studio_edit"
    bl_label = "Edit Texture Set"
    bl_options = {'INTERNAL', 'UNDO'}

    command: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, _context):
        return _alloy is not None

    def execute(self, context):
        try:
            skipped = studio.apply(context, json.loads(self.command))
        except (*_ERRORS, KeyError, TypeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if skipped:
            self.report({'WARNING'}, f"Preserved user links on: {skipped}")
        return {'FINISHED'}


class PAINT_OT_alloy_studio_live(Operator):
    bl_idname = "paint.alloy_studio_live"
    bl_label = "Update Bound Paint Channels"
    bl_options = {'INTERNAL'}

    source_uid: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    tile: IntProperty(min=1001, max=2000, options={'HIDDEN', 'SKIP_SAVE'})
    rect: IntVectorProperty(size=4, min=0, options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        try:
            studio.live_update(context, int(self.source_uid), self.tile, tuple(self.rect))
        except _ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


TOOL_ITEMS = (
    ('STENCIL', "Projection/Stencil", "brush.paint_texture.mask"),
    ('EYEDROPPER', "Eyedropper", "ops.paint.eyedropper_add"),
    ('PATH', "Vector Path", "ops.curve.pen"),
    ('MARQUEE', "Marquee", "ops.generic.select_box"),
    ('LASSO', "Lasso", "ops.generic.select_lasso"),
    ('POLYGON', "Polygon", "ops.gpencil.primitive_curve"),
    ('ISLAND', "UV Island", "ops.generic.select_circle"),
)


class PAINT_OT_alloy_studio_tool(Operator):
    bl_idname = "paint.alloy_studio_tool"
    bl_label = "Paint Studio Tool"
    bl_options = {'INTERNAL', 'BLOCKING'}

    tool: EnumProperty(items=tuple((key, label, "") for key, label, _ in TOOL_ITEMS))

    @classmethod
    def poll(cls, context):
        return (_alloy is not None and context.region is not None and context.region.type == 'WINDOW' and
                context.area.type in {'VIEW_3D', 'IMAGE_EDITOR'})

    def invoke(self, context, event):
        try:
            self.request = studio.command(context, op="gesture")
            obj, _, entry = studio.gesture_target(context, self.request)
            self.projection = gestures.PaintProjection(context, obj, entry)
            self.points = [self._point(event)]
            if self.tool == 'EYEDROPPER':
                uv, _ = self.projection.uv(self.points[0][:2])
                gestures.sample(context, entry, uv)
                return {'FINISHED'}
            if self.tool == 'ISLAND':
                return self._select(self.projection.island(self.points[0][:2]))
        except _ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.region = context.region.as_pointer()
        self.cursor = self.points[0]
        self.space = type(context.space_data)
        self.handler = self.space.draw_handler_add(self._draw, (), 'WINDOW', 'POST_PIXEL')
        context.area.header_text_set("Click to add points; Enter to confirm; Esc to cancel"
                                     if self.tool == 'POLYGON' else "Release to confirm; Esc to cancel")
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    @staticmethod
    def _point(event):
        return event.mouse_region_x, event.mouse_region_y, event.pressure

    def _draw(self):
        if bpy.context.region is None or bpy.context.region.as_pointer() != self.region:
            return
        import gpu
        from gpu_extras.batch import batch_for_shader

        points = self._outline()
        if len(points) > 1:
            shader = gpu.shader.from_builtin('UNIFORM_COLOR')
            shader.bind()
            shader.uniform_float("color", (0.318, 0.933, 0.988, 1.0))
            batch_for_shader(shader, 'LINE_STRIP', {"pos": points}).draw(shader)

    def _outline(self):
        points = [point[:2] for point in self.points]
        if self.tool == 'MARQUEE':
            (x, y), (u, v) = points[0], self.cursor[:2]
            return [(x, y), (u, y), (u, v), (x, v), (x, y)]
        if self.tool == 'POLYGON':
            return [*points, self.cursor[:2], points[0]]
        if self.tool == 'LASSO':
            return [*points, points[0]]
        return points

    def _close(self, context):
        self.space.draw_handler_remove(self.handler, 'WINDOW')
        context.area.header_text_set(None)
        context.area.tag_redraw()

    def cancel(self, context):
        self._close(context)

    def _select(self, contours):
        self.request["action"] = {"op": "selection", "contours": contours}
        return bpy.ops.paint.alloy_studio_edit('EXEC_DEFAULT', True, command=json.dumps(self.request))

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            self.cancel(context)
            return {'CANCELLED'}
        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            self.cursor = self._point(event)
            if self.tool not in {'POLYGON', 'MARQUEE'}:
                if len(self.points) < 512 and hypot(*(a - b for a, b in zip(self.cursor[:2], self.points[-1][:2]))) >= 2:
                    self.points.append(self.cursor)
            context.area.tag_redraw()
        elif self.tool == 'POLYGON':
            if event.type == 'LEFTMOUSE' and event.value == 'PRESS' and len(self.points) < 512:
                self.points.append(self._point(event))
            if event.type not in {'RET', 'NUMPAD_ENTER'} or event.value != 'PRESS':
                return {'RUNNING_MODAL'}
        elif event.type != 'LEFTMOUSE' or event.value != 'RELEASE':
            return {'RUNNING_MODAL'}
        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            return {'RUNNING_MODAL'}
        self.cursor = self._point(event)
        self._close(context)
        try:
            if self.tool in {'LASSO', 'MARQUEE', 'POLYGON'}:
                contour = self._outline()
                if self.tool == 'POLYGON':
                    contour = [point[:2] for point in self.points]
                if len(contour) < 3:
                    raise ValueError("Draw a closed selection with at least three points")
                return self._select(self.projection.contours(contour))
            samples = [*self.points, self.cursor]
            path = []
            for x, y, pressure in samples:
                uv, _ = self.projection.uv((x, y))
                if uv is None:
                    if path:
                        break
                    continue
                path.append((*uv, pressure))
            if not path:
                raise ValueError("No paint surface under the stroke")
            if self.tool == 'PATH':
                path = gestures.smooth(path)
            studio.paint_path(context, self.request, path, stencil=self.tool == 'STENCIL')
        except _ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


def _preview(data, size, pixels):
    preview = data.preview_ensure()
    preview.is_image_custom = True
    preview.image_size = (size, size)
    preview.image_pixels_float = pixels


def _asset(data, kind, number, catalog):
    data[ASSET] = f"{kind}:{number}"
    data.asset_mark()
    data.asset_data.catalog_id = catalog
    data.asset_data.description = f"Alloy Texture Paint {kind.replace('_', ' ')}"
    data.asset_data.tags.new("Alloy Paint")


def _assets():
    existing = {data.get(ASSET) for datablocks in (bpy.data.materials, bpy.data.brushes, bpy.data.images)
                for data in datablocks if data.asset_data}
    catalogs = [_alloy.paint_asset_catalog(i) for i in range(6)]
    for i, label in enumerate(studio.MATERIALS):
        if f"material:{i}" in existing:
            continue
        data = bpy.data.materials.new(label)
        pixels = memoryview(_alloy.paint_preview(i, 64, 17)).cast("f")
        middle = (32 + 32 * 64) * 4
        data.diffuse_color = pixels[middle:middle + 4]
        _asset(data, "material", i, catalogs[int(i in {1, 3, 4})])
        _preview(data, 64, pixels)
    for i, label in enumerate(studio.EFFECTS):
        if f"mask:{i}" not in existing:
            data = bpy.data.images.new(label, 64, 64, alpha=True)
            _asset(data, "mask", i, catalogs[2])
            pixels = array("f", (c for y in range(64) for x in range(64)
                                  for c in (*((min(x, 63 - x, y, 63 - y) / 31.0,) * 3), 1.0)))
            data.pixels.foreach_set(pixels)
            data.pack()
            _preview(data, 64, pixels)
    for i, label in enumerate(("Soft Brush", "Detail Brush")):
        if f"brush:{i}" not in existing:
            data = bpy.data.brushes.new(label, mode='TEXTURE_PAINT')
            data.size = 35 if i == 0 else 12
            data.spacing = 12 if i == 0 else 8
            _asset(data, "brush", i, catalogs[3])
    for kind, label, category in (("alpha", "Soft Disc", 4), ("gradient", "Linear", 5)):
        if f"{kind}:0" in existing:
            continue
        data = bpy.data.images.new(label, 64, 64, alpha=True, is_data=True)
        values = (max(0.0, 1.0 - hypot(x - 31.5, y - 31.5) / 31.5) if kind == "alpha" else x / 63.0
                  for y in range(64) for x in range(64))
        pixels = array("f", (c for value in values for c in (value, value, value, 1.0)))
        data.pixels.foreach_set(pixels)
        data.pack()
        _asset(data, kind, 0, catalogs[category])
        _preview(data, 64, pixels)


class PAINT_OT_alloy_studio_assets(Operator):
    bl_idname = "paint.alloy_studio_assets"
    bl_label = "Install Local Paint Assets"
    bl_description = "Generate the procedural Alloy assets and catalogs in the current Blender file"
    bl_options = {'INTERNAL', 'UNDO'}

    @classmethod
    def poll(cls, _context):
        return _alloy is not None

    def execute(self, _context):
        try:
            _assets()
        except _ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class PAINT_OT_alloy_asset_activate(Operator):
    bl_idname = "paint.alloy_asset_activate"
    bl_label = "Use Paint Asset"
    bl_options = {'INTERNAL', 'UNDO'}

    asset_library_type: EnumProperty(items=(('LOCAL', "Current File", "", 1),),
                                     options={'HIDDEN', 'SKIP_SAVE'})
    asset_library_identifier: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    relative_asset_identifier: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        group, _, name = self.relative_asset_identifier.partition("/")
        ids = {"Material": bpy.data.materials, "Image": bpy.data.images, "Brush": bpy.data.brushes}.get(group)
        data = ids.get(name) if ids is not None else None
        if data is None or not data.get(ASSET):
            self.report({'ERROR'}, "The selected local paint asset is missing")
            return {'CANCELLED'}
        kind, _, number = data[ASSET].partition(":")
        try:
            index = int(number)
            if kind == "brush":
                return bpy.ops.brush.asset_activate(
                    asset_library_type='LOCAL', relative_asset_identifier=self.relative_asset_identifier,
                )
            if kind == "material":
                request = studio.command(context, op="recipe", recipe=index)
            elif kind == "mask":
                selected = studio.model(context)["layer"]
                if selected is None:
                    raise ValueError("Select a layer to mask")
                request = studio.command(context, op="add_effect", id=selected, generator=index)
            else:
                request = studio.command(context, op="brush_map", kind=kind, image=data.name)
            skipped = studio.apply(context, request)
        except _ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if skipped:
            self.report({'WARNING'}, f"Preserved user links on: {skipped}")
        return {'FINISHED'}


class _PaintAssetShelf:
    bl_options = {'DEFAULT_VISIBLE', 'NO_ASSET_DRAG'}
    bl_activate_operator = "PAINT_OT_alloy_asset_activate"
    bl_default_preview_size = 80

    @classmethod
    def poll(cls, context):
        return studio_shelf_enabled(context)

    @classmethod
    def asset_poll(cls, asset):
        data = asset.local_id
        return data is not None and bool(data.get(ASSET))


class VIEW3D_AST_alloy_paint(_PaintAssetShelf, AssetShelf):
    bl_space_type = 'VIEW_3D'


class IMAGE_AST_alloy_paint(_PaintAssetShelf, AssetShelf):
    bl_space_type = 'IMAGE_EDITOR'


class SCREEN_OT_alloy_paint_workspace(Operator):
    bl_idname = "screen.alloy_paint_workspace"
    bl_label = "Set Up Texture Paint Studio"
    bl_description = "Open Blender's Texture Paint workspace with the Alloy shelf and texture-set inspector"

    @classmethod
    def poll(cls, context):
        return (_alloy is not None and not bpy.app.background and context.window is not None and
                "Texture Paint" in bpy.data.workspaces)

    def execute(self, context):
        window = context.window
        workspace = bpy.data.workspaces["Texture Paint"]
        window.workspace = workspace

        def setup():
            if window not in bpy.context.window_manager.windows[:] or window.workspace != workspace:
                return None
            with bpy.context.temp_override(window=window):
                for area in window.screen.areas:
                    if area.type == 'PROPERTIES':
                        area.spaces.active.context = 'TOOL'
                    if area.type not in {'VIEW_3D', 'IMAGE_EDITOR'}:
                        continue
                    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
                    if region is None:
                        continue
                    with bpy.context.temp_override(area=area, region=region):
                        space = area.spaces.active
                        if area.type == 'IMAGE_EDITOR':
                            space.mode = 'PAINT'
                        space.show_region_toolbar = True
                        space.show_region_tool_header = True
                        if _alloy.studio_region_state() is not None:
                            _alloy.studio_region_set(True)
                            space.show_region_asset_shelf = True
            start_studio_sync()
            return None

        bpy.app.timers.register(setup, first_interval=0.15)
        return {'FINISHED'}


_tools = tuple(
    type(f"{space}_T_alloy_{key.lower()}", (WorkSpaceTool,), {
        "bl_space_type": space,
        "bl_context_mode": mode,
        "bl_idname": f"alloy.paint_{key.lower()}",
        "bl_label": label,
        "bl_icon": icon,
        "bl_operator": "paint.alloy_studio_tool",
        "bl_keymap": (("paint.alloy_studio_tool", {"type": 'LEFTMOUSE', "value": 'PRESS'},
                       {"properties": [("tool", key)]}),),
    })
    for space, mode in (('VIEW_3D', 'PAINT_TEXTURE'), ('IMAGE_EDITOR', 'PAINT'))
    for key, label, icon in TOOL_ITEMS
) if _alloy is not None and not bpy.app.background else ()


def register_runtime():
    if _alloy is not None:
        if studio.pack_edited_tiles not in bpy.app.handlers.save_pre:
            bpy.app.handlers.save_pre.append(studio.pack_edited_tiles)
        for tool in _tools:
            bpy.utils.register_tool(tool)


def unregister_runtime():
    for tool in reversed(_tools):
        bpy.utils.unregister_tool(tool)
    if studio.pack_edited_tiles in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.remove(studio.pack_edited_tiles)


classes = (
    PAINT_OT_alloy_studio_edit,
    PAINT_OT_alloy_studio_live,
    PAINT_OT_alloy_studio_tool,
    PAINT_OT_alloy_studio_assets,
    PAINT_OT_alloy_asset_activate,
    VIEW3D_AST_alloy_paint,
    IMAGE_AST_alloy_paint,
    SCREEN_OT_alloy_paint_workspace,
)
