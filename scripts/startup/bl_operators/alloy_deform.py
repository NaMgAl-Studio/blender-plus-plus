# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import sys
import time

import bpy
from bpy.app.handlers import persistent
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import Object, Operator, PropertyGroup, Scene, SpaceView3D


_CLOTH_FIELDS = ("density", "stretch", "area", "bend", "friction", "self_friction")
_CLOTH_PRESETS = {
    'COTTON': (0.20, 12.0, 24.0, 0.001, 0.60, 0.65),
    'SILK': (0.10, 8.0, 16.0, 0.0001, 0.35, 0.30),
    'CHIFFON': (0.07, 6.0, 12.0, 0.00005, 0.30, 0.25),
    'DENIM': (0.40, 25.0, 45.0, 0.004, 0.75, 0.80),
    'LEATHER': (0.65, 45.0, 80.0, 0.015, 0.65, 0.70),
    'CANVAS': (0.50, 35.0, 60.0, 0.008, 0.70, 0.75),
}
_SOFT_BODY_FIELDS = ("volume_density", "young", "poisson", "friction")
_SOFT_BODY_PRESETS = {
    'RUBBER': (1000.0, 100000.0, 0.42, 0.65),
    'JELLY': (1050.0, 18000.0, 0.45, 0.35),
    'FOAM': (180.0, 12000.0, 0.28, 0.70),
    'SILICONE': (1150.0, 250000.0, 0.46, 0.60),
}
_QUALITY_PRESETS = {'FAST': (4, 5), 'BALANCED': (6, 8), 'HIGH': (10, 15)}


class AlloyDeformObjectSettings(PropertyGroup):
    role: EnumProperty(
        name="Role",
        items=(
            ('OFF', "Off", "Leave this object out of the simulation"),
            ('CLOTH', "Cloth", "Deform the surface with membrane and bending constraints"),
            ('SOFT_BODY', "Soft Body", "Deform a tetrahedral cage and transfer it to the surface"),
            ('COLLIDER', "Collider", "Use the animated evaluated mesh as a collision surface"),
        ),
        default='OFF',
    )
    pin_group: StringProperty(name="Pin Group", description="Vertex group selecting attached points")
    pin_threshold: FloatProperty(name="Weight Threshold", default=0.5, min=0.0, max=1.0)
    pin_target: PointerProperty(
        name="Pin Target",
        description="Mesh with matching topology; when unset, follow this object's armature and other deformers",
        type=Object,
        poll=lambda _self, obj: obj.type == 'MESH',
    )
    soft_pins: BoolProperty(name="Soft Attachments", description="Use springs instead of fixed pins")
    attachment: FloatProperty(name="Attachment Stiffness", default=500.0, min=0.0, max=1e8, soft_max=5000.0)
    stiffness_group: StringProperty(name="Stiffness Map")
    density_group: StringProperty(name="Density Map")
    bend_group: StringProperty(name="Bend Map")
    weight_min_scale: FloatProperty(
        name="Minimum Map Scale",
        description="Multiplier at zero weight in a material map (does not affect pins)",
        default=0.1, min=0.01, max=1.0,
    )
    density: FloatProperty(name="Surface Density", default=0.2, min=1e-5, max=1e5, soft_max=5.0)
    stretch: FloatProperty(name="Stretch", default=12.0, min=0.0, max=1e8, soft_max=100.0)
    area: FloatProperty(name="Area", default=24.0, min=0.0, max=1e8, soft_max=100.0)
    bend: FloatProperty(name="Bending", default=0.001, min=0.0, max=1e8, soft_max=0.1, precision=5)
    preserve_rest_angles: BoolProperty(name="Preserve Rest Angles", default=True)
    stitch: FloatProperty(name="Stitch Stiffness", default=10.0, min=0.0, max=1e8, soft_max=100.0)
    volume_density: FloatProperty(name="Volume Density", default=1000.0, min=1e-5, max=1e5, soft_max=3000.0)
    young: FloatProperty(name="Young's Modulus", default=100000.0, min=0.0, max=1e8, soft_max=1e6)
    poisson: FloatProperty(name="Poisson Ratio", default=0.42, min=0.0, max=0.49)
    cage_resolution: IntProperty(name="Cage Resolution", default=4, min=2, max=14)
    friction: FloatProperty(name="Friction", default=0.6, min=0.0, max=1e8, soft_max=2.0)
    self_friction: FloatProperty(name="Self Friction", default=0.65, min=0.0, max=1e8, soft_max=2.0)
    use_plasticity: BoolProperty(name="Plasticity", description="Retain strain that exceeds the yield threshold")
    yield_strain: FloatProperty(name="Yield Strain", default=0.15, min=0.001, max=10.0, soft_max=1.0)
    plastic_flow: FloatProperty(name="Plastic Flow", default=0.1, min=0.0, max=1.0)
    use_tearing: BoolProperty(name="Tearing", description="Remove cloth faces once an edge stretches past the limit")
    tear_ratio: FloatProperty(name="Tear Ratio", default=1.75, min=1.01, max=20.0, soft_max=5.0)


class AlloyDeformSceneSettings(PropertyGroup):
    substeps: IntProperty(name="Substeps", default=4, min=1, max=32)
    iterations: IntProperty(name="Iterations", default=6, min=1, max=64)
    damping: FloatProperty(name="Damping", default=0.5, min=0.0, max=50.0, soft_max=5.0)
    wind: FloatVectorProperty(name="Wind Velocity", size=3, min=-1e6, max=1e6, soft_min=-50.0, soft_max=50.0)
    body_radius: FloatProperty(
        name="Contact Radius", default=0.004, min=1e-5, max=1.0, precision=5, unit='LENGTH',
    )
    body_stiffness: FloatProperty(name="Contact Stiffness", default=2000.0, min=0.0, max=1e7, soft_max=1e4)
    self_collision: BoolProperty(name="Self Collision", description="Collide nonadjacent surfaces of the same body")
    self_radius: FloatProperty(
        name="Self Contact Radius", default=0.002, min=1e-5, max=1.0, precision=5, unit='LENGTH',
    )
    self_stiffness: FloatProperty(name="Self Stiffness", default=1000.0, min=0.0, max=1e7, soft_max=1e4)
    friction_smoothing: FloatProperty(name="Friction Smoothing", default=0.01, min=1e-6, max=1.0, precision=5)
    dat: BoolProperty(
        name="Swept Collision", default=True,
        description="Apply Divide and Truncate to keep overlapping features from crossing between positions",
    )
    joint_dat: BoolProperty(name="Moving Collider Push", description="Let swept colliders push movable points")
    query_radius: FloatProperty(
        name="Contact Search Radius", default=0.012, min=1e-5, max=2.0, precision=5, unit='LENGTH',
    )
    dat_safety: FloatProperty(name="Sweep Safety Factor", default=0.85, min=0.01, max=1.0)
    filter_rings: IntProperty(name="Excluded Neighbor Rings", default=2, min=0, max=4)
    reuse_contacts: BoolProperty(name="Reuse Nearby Contacts", default=True)
    initialization: EnumProperty(
        name="Predictor",
        items=(
            ('ADAPTIVE', "Adaptive", "Predict from previous acceleration"),
            ('INERTIAL', "Inertial", "Predict from velocity"),
            ('GRAVITY', "Gravity", "Predict from velocity and gravity"),
        ),
        default='ADAPTIVE',
    )
    use_neural: BoolProperty(
        name="Neural Optimizer",
        description="Use the verified bundled model or a custom checkpoint instead of the elastic solver",
    )
    checkpoint: StringProperty(
        name="Checkpoint Override",
        subtype='FILE_PATH',
        description="Optional local NPZ weights; leave empty to use the verified bundled model",
    )
    sha256: StringProperty(name="SHA-256", description="Optional checkpoint digest", maxlen=64)
    cache_directory: StringProperty(name="Cache Directory", subtype='DIR_PATH', default="//alloy-deformation")


_active = None
_run_errors = (ValueError, RuntimeError, ReferenceError, OSError, OverflowError)


def _can_run(context):
    return (_active is None and context.mode == 'OBJECT' and
            not (context.screen and context.screen.is_animation_playing))


class _MaterialPreset:
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (_can_run(context) and obj is not None and obj.type == 'MESH' and
                obj.alloy_deform.role == cls.role)

    def execute(self, context):
        settings = context.object.alloy_deform
        for name, value in zip(self.fields, self.presets[self.preset], strict=True):
            setattr(settings, name, value)
        return {'FINISHED'}


class VIEW3D_OT_alloy_deform_cloth_preset(_MaterialPreset, Operator):
    """Set cloth density, elasticity, and friction, leaving the other controls unchanged"""
    bl_idname = "view3d.alloy_deform_cloth_preset"
    bl_label = "Cloth Material Presets"

    role = 'CLOTH'
    fields = _CLOTH_FIELDS
    presets = _CLOTH_PRESETS
    preset: EnumProperty(
        name="Material",
        items=(
            ('COTTON', "Cotton", "Medium-weight woven cloth"),
            ('SILK', "Silk", "Light fabric with low bending stiffness"),
            ('CHIFFON', "Chiffon", "Very light and flexible fabric"),
            ('DENIM', "Denim", "Heavy fabric that resists stretching"),
            ('LEATHER', "Leather", "Dense material with high bending stiffness"),
            ('CANVAS', "Canvas", "Heavy structured fabric"),
        ),
    )


class VIEW3D_OT_alloy_deform_soft_body_preset(_MaterialPreset, Operator):
    """Set soft body density, elasticity, and friction, leaving the other controls unchanged"""
    bl_idname = "view3d.alloy_deform_soft_body_preset"
    bl_label = "Soft Body Material Presets"

    role = 'SOFT_BODY'
    fields = _SOFT_BODY_FIELDS
    presets = _SOFT_BODY_PRESETS
    preset: EnumProperty(
        name="Material",
        items=(
            ('RUBBER', "Rubber", "Elastic rubber"),
            ('JELLY', "Jelly", "Soft gel that holds its volume"),
            ('FOAM', "Foam", "Light and compressible foam"),
            ('SILICONE', "Silicone", "Dense, firm silicone"),
        ),
    )


class VIEW3D_OT_alloy_deform_quality_preset(Operator):
    """Set the number of substeps and iterations without changing other solver settings"""
    bl_idname = "view3d.alloy_deform_quality_preset"
    bl_label = "Quality Presets"
    bl_options = {'UNDO'}

    preset: EnumProperty(
        name="Quality",
        items=(
            ('FAST', "Fast", "Four substeps and five iterations"),
            ('BALANCED', "Balanced", "Six substeps and eight iterations"),
            ('HIGH', "High", "Ten substeps and fifteen iterations"),
        ),
    )

    @classmethod
    def poll(cls, context):
        return _can_run(context)

    def execute(self, context):
        settings = context.scene.alloy_deform
        settings.substeps, settings.iterations = _QUALITY_PRESETS[self.preset]
        return {'FINISHED'}


class _DeformModal:
    _run = None
    _timer = None
    _draw_handle = None
    _batches = None

    def _begin(self, context, mode, directory):
        from bpy_extras.alloy_deform import Run

        self._run = Run(context, mode)
        self._run.open(context, directory)

    def _close_run(self, *, restore=True):
        if self._run is not None:
            run, self._run = self._run, None
            run.close(restore=restore)

    def _draw(self):
        if bpy.context.area is None or bpy.context.area.as_pointer() != self._area or bpy.context.window != self._window:
            return
        import gpu
        from gpu_extras.batch import batch_for_shader

        if self._batches is None:
            self._shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            self._batches = [
                batch_for_shader(self._shader, 'LINES', {"pos": vertices}, indices=edges)
                for vertices, edges in self._run.draw_data if edges
            ]
        self._shader.bind()
        self._shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
        self._shader.uniform_float("lineWidth", 1.25)
        self._shader.uniform_float("color", (0.85, 0.85, 0.85, 1.0))
        for batch in self._batches:
            batch.draw(self._shader)

    def _invoke_modal(self, context, mode, directory=""):
        global _active

        self._wm, self._window = context.window_manager, context.window
        self._area = context.area.as_pointer() if context.area else None
        try:
            self._begin(context, mode, directory)
            self._timer = self._wm.event_timer_add(0.015, window=self._window)
            if mode == 'PREVIEW':
                self._draw_handle = SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_VIEW')
            self._wm.modal_handler_add(self)
        except _run_errors as error:
            self._stop_modal()
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        _active = self
        return {'RUNNING_MODAL'}

    def _running_area(self):
        if self._area is not None and any(window == self._window for window in self._wm.windows):
            return next((area for area in self._window.screen.areas if area.as_pointer() == self._area), None)
        return None

    def _stop_modal(self, *, restore=True):
        global _active

        if _active is self:
            _active = None
        if self._timer is not None:
            self._wm.event_timer_remove(self._timer)
            self._timer = None
        if self._draw_handle is not None:
            SpaceView3D.draw_handler_remove(self._draw_handle, 'WINDOW')
            self._draw_handle = None
            self._batches = None
        area = self._running_area()
        if area is not None:
            area.header_text_set(None)
            area.tag_redraw()
        self._close_run(restore=restore)

    def modal(self, context, event):
        if self._run is None:
            return {'CANCELLED'}
        area = self._running_area()
        if event.type == 'ESC' or (self._run.mode == 'PREVIEW' and (area is None or area.type != 'VIEW_3D')):
            self._stop_modal()
            return {'CANCELLED'}
        if event.type != 'TIMER' or self._run.finished:
            if self._run.mode == 'PREVIEW' and event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
                return {'PASS_THROUGH'}
            return {'RUNNING_MODAL'}

        try:
            if self._run.tick(context):
                self._batches = None
                if area is not None:
                    area.header_text_set(f"Alloy Deform: {self._run.frame} / {self._run.end_frame} (Esc to stop)")
                    area.tag_redraw()
                if self._run.finished and self._run.mode != 'PREVIEW':
                    self._stop_modal()
                    return {'FINISHED'}
        except _run_errors as error:
            self._stop_modal()
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def cancel(self, _context):
        if self._run is not None:
            self._stop_modal()


class VIEW3D_OT_alloy_deform_preview(_DeformModal, Operator):
    """Preview the simulation over the scene range, without changing the source meshes"""
    bl_idname = "view3d.alloy_deform_preview"
    bl_label = "Preview Deformation"

    @classmethod
    def poll(cls, context):
        return _can_run(context) and context.area and context.area.type == 'VIEW_3D' and not bpy.app.background

    def invoke(self, context, _event):
        return self._invoke_modal(context, 'PREVIEW')


class VIEW3D_OT_alloy_deform_bake(_DeformModal, Operator):
    """Bake deformation to new meshes and keep the original objects unchanged"""
    bl_idname = "view3d.alloy_deform_bake"
    bl_label = "Bake Deformation"
    bl_options = {'UNDO'}

    mode: EnumProperty(
        name="Format",
        items=(
            ('PC2', "Point Cache", "Use a Mesh Cache modifier and an external PC2 file per object"),
            ('SHAPE_KEYS', "Shape Keys", "Store the animation in the blend file"),
        ),
        default='PC2',
    )

    @classmethod
    def poll(cls, context):
        return _can_run(context)

    def invoke(self, context, _event):
        return self._invoke_modal(context, self.mode, context.scene.alloy_deform.cache_directory)

    def execute(self, context):
        try:
            self._begin(context, self.mode, context.scene.alloy_deform.cache_directory)
            while not self._run.finished:
                if not self._run.tick(context) and self._run.waiting:
                    time.sleep(0.002)
        except _run_errors as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        finally:
            self._close_run()
        return {'FINISHED'}


@persistent
def _stop_on_file_change(_):
    if _active is not None:
        _active._stop_modal(restore=False)


def _handlers():
    return (bpy.app.handlers.load_pre, bpy.app.handlers.undo_pre, bpy.app.handlers.redo_pre)


def register():
    if not classes:
        return
    Scene.alloy_deform = PointerProperty(type=AlloyDeformSceneSettings)
    Object.alloy_deform = PointerProperty(type=AlloyDeformObjectSettings)
    for handler in _handlers():
        handler.append(_stop_on_file_change)


def unregister():
    if not classes:
        return
    _stop_on_file_change(None)
    for handler in _handlers():
        handler.remove(_stop_on_file_change)
    del Object.alloy_deform
    del Scene.alloy_deform


classes = (
    AlloyDeformObjectSettings,
    AlloyDeformSceneSettings,
    VIEW3D_OT_alloy_deform_cloth_preset,
    VIEW3D_OT_alloy_deform_soft_body_preset,
    VIEW3D_OT_alloy_deform_quality_preset,
    VIEW3D_OT_alloy_deform_preview,
    VIEW3D_OT_alloy_deform_bake,
) if "_alloy" in sys.builtin_module_names else ()
