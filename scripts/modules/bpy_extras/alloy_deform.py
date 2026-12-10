# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Main-thread Blender adapters for the Alloy deformation worker."""

from array import array
from contextlib import contextmanager
import json
from pathlib import Path
import sys
from tempfile import mkdtemp

import _alloy
import bpy


_MAX_POINTS = 200_000
_MAX_TRIANGLES = 400_000
_MAX_CHECKPOINT = 16 << 20
_NEVER_TORN = 2_147_483_647

_MATERIAL = (
    "density", "stretch", "area", "bend", "preserve_rest_angles", "friction", "self_friction",
    "volume_density", "young", "poisson", "cage_resolution", "stitch", "soft_pins", "attachment",
    "plastic_flow",
)
_SETTINGS = (
    "substeps", "iterations", "damping", "body_radius", "body_stiffness", "self_collision",
    "self_radius", "self_stiffness", "friction_smoothing", "dat", "joint_dat", "query_radius",
    "dat_safety", "filter_rings", "reuse_contacts",
)


def _encode(payload):
    return json.dumps(payload, allow_nan=False, separators=(",", ":")).encode("ascii")


@contextmanager
def _evaluated_mesh(obj, depsgraph, *, preserve_layers=False):
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh(preserve_all_data_layers=preserve_layers, depsgraph=depsgraph)
    if mesh is None:
        raise ValueError(f"{obj.name}: no evaluated mesh")
    try:
        if len(mesh.vertices) > _MAX_POINTS:
            raise ValueError(f"{obj.name}: too many vertices for Alloy Deform")
        yield evaluated, mesh
    finally:
        evaluated.to_mesh_clear()


def _topology(mesh):
    # Check connectivity as well as point count: equal counts can still address the wrong pins.
    if len(mesh.loops) > 3 * _MAX_TRIANGLES:
        raise ValueError(f"{mesh.name}: too many face corners for Alloy Deform")
    corners = array('i', [0]) * len(mesh.loops)
    sizes = array('i', [0]) * len(mesh.polygons)
    mesh.loops.foreach_get("vertex_index", corners)
    mesh.polygons.foreach_get("loop_total", sizes)
    return len(mesh.vertices), corners, sizes


def _points(evaluated, mesh, indices=None):
    matrix = evaluated.matrix_world
    vertices = mesh.vertices if indices is None else (mesh.vertices[i] for i in indices)
    return [tuple(matrix @ vertex.co) for vertex in vertices]


def _weights(obj, mesh, name):
    if not name:
        return []
    group = obj.vertex_groups.get(name)
    if group is None:
        raise ValueError(f"{obj.name}: vertex group {name!r} does not exist")
    index = group.index
    return [next((g.weight for g in v.groups if g.group == index), 0.0) for v in mesh.vertices]


def _material_map(obj, mesh, name, minimum):
    return [minimum + (1.0 - minimum) * weight for weight in _weights(obj, mesh, name)]


def _local_coordinates(vertices, origin):
    return array('f', (coord - shift for vertex in vertices for coord, shift in zip(vertex, origin)))


def _mesh_triangles(obj, mesh):
    mesh.calc_loop_triangles()
    if not 0 < len(mesh.loop_triangles) <= _MAX_TRIANGLES:
        raise ValueError(f"{obj.name}: expected a mesh with faces within the triangle limit")
    return [tuple(tri.vertices) for tri in mesh.loop_triangles]


def _cache_root(path):
    if not path:
        raise ValueError("Choose a directory for the point cache")
    if path.startswith("//") and not bpy.data.is_saved:
        raise ValueError("Save the blend file or choose an absolute cache directory")
    root = Path(bpy.path.abspath(path))
    if not root.is_absolute():
        raise ValueError("Choose an absolute or blend-relative cache directory")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _checkpoint(settings):
    if not settings.use_neural or not settings.checkpoint:
        return b"", ""
    path = bpy.path.abspath(settings.checkpoint)
    if not path.lower().endswith(".npz"):
        raise ValueError("Choose a non-executable .npz checkpoint")
    with open(path, "rb") as source:
        data = source.read(_MAX_CHECKPOINT + 1)
    if not data or len(data) > _MAX_CHECKPOINT:
        raise ValueError("The checkpoint is empty or exceeds 16 MiB")
    return data, settings.sha256.strip()


class _Body:
    def __init__(self, obj, evaluated, mesh, triangles, preview):
        props = obj.alloy_deform
        self.name = obj.name
        self.origin = tuple(evaluated.matrix_world.translation)
        self.vertices = _points(evaluated, mesh)
        self.triangle_faces = [tri.polygon_index for tri in mesh.loop_triangles]
        self.tear_frames = array('i', [_NEVER_TORN]) * len(mesh.polygons)
        self.loose_edges = [tuple(edge.vertices) for edge in mesh.edges if edge.is_loose]
        self.preview_faces = [tuple(poly.vertices) for poly in mesh.polygons] if preview else []
        self.pins = [i for i, w in enumerate(_weights(obj, mesh, props.pin_group))
                     if w > 0.0 and w >= props.pin_threshold]
        self.target = (props.pin_target or obj) if self.pins else None
        self.mesh = None
        self.cache = None
        self.samples = []
        material = {name: getattr(props, name) for name in _MATERIAL}
        material["yield_strain"] = props.yield_strain if props.use_plasticity else None
        material["tear_ratio"] = props.tear_ratio if props.use_tearing else None
        minimum = props.weight_min_scale
        self.input = {
            "role": props.role.lower(),
            "vertices": self.vertices,
            "triangles": triangles,
            "loose_edges": self.loose_edges,
            "pins": self.pins,
            "material": material,
            "stiffness_map": _material_map(obj, mesh, props.stiffness_group, minimum),
            "density_map": _material_map(obj, mesh, props.density_group, minimum),
            "bend_map": _material_map(obj, mesh, props.bend_group, minimum) if props.role == 'CLOTH' else [],
        }

    def record(self, frame, result, mode):
        vertices = result["vertices"]
        if len(vertices) != len(self.vertices):
            raise RuntimeError("Alloy deformation returned a mismatched vertex count")
        for triangle in result["torn_triangles"]:
            face = self.triangle_faces[triangle]
            self.tear_frames[face] = min(self.tear_frames[face], frame)
        if mode == 'PREVIEW':
            edges = {tuple(sorted(edge)) for edge in self.loose_edges}
            for i, face in enumerate(self.preview_faces):
                if self.tear_frames[i] > frame:
                    edges.update(tuple(sorted((face[j - 1], v))) for j, v in enumerate(face))
            return vertices, sorted(edges)

        coords = _local_coordinates(vertices, self.origin)
        if mode == 'PC2':
            if sys.byteorder != "little":
                coords.byteswap()
            with self.cache.open("ab") as target:
                coords.tofile(target)
        else:
            self.samples.append(coords)
        return None


def _add_tearing(obj, frames, groups):
    if min(frames, default=_NEVER_TORN) == _NEVER_TORN:
        return
    attr = obj.data.attributes.new("alloy_tear_frame", 'INT', 'FACE')
    attr.data.foreach_set("value", frames)
    tree = bpy.data.node_groups.new("Alloy Tear Playback", 'GeometryNodeTree')
    groups.append(tree)
    for direction in ('INPUT', 'OUTPUT'):
        tree.interface.new_socket(name="Geometry", in_out=direction, socket_type='NodeSocketGeometry')
    nodes, links = tree.nodes, tree.links
    src = nodes.new('NodeGroupInput')
    dst = nodes.new('NodeGroupOutput')
    delete = nodes.new('GeometryNodeDeleteGeometry')
    delete.domain, delete.mode = 'FACE', 'ONLY_FACE'
    time = nodes.new('GeometryNodeInputSceneTime')
    read = nodes.new('GeometryNodeInputNamedAttribute')
    read.data_type = 'INT'
    read.inputs["Name"].default_value = attr.name
    compare = nodes.new('FunctionNodeCompare')
    compare.data_type, compare.operation = 'FLOAT', 'GREATER_EQUAL'
    src.location, dst.location = (-520, 120), (320, 120)
    time.location, read.location = (-520, -70), (-520, -215)
    compare.location, delete.location = (-215, -70), (85, 120)
    links.new(src.outputs["Geometry"], delete.inputs["Geometry"])
    links.new(time.outputs["Frame"], compare.inputs["A"])
    links.new(read.outputs["Attribute"], compare.inputs["B"])
    links.new(compare.outputs["Result"], delete.inputs["Selection"])
    links.new(delete.outputs["Geometry"], dst.inputs["Geometry"])
    obj.modifiers.new("Alloy Tear Playback", 'NODES').node_group = tree


def _add_shape_keys(obj, samples, start, actions):
    obj.shape_key_add(name="Basis")
    if len(samples) == 1:
        return
    keys = obj.data.shape_keys
    action = bpy.data.actions.new("Alloy Deformation")
    actions.append(action)
    keys.animation_data_create().action = action
    for i, coords in enumerate(samples[1:], start=1):
        frame = start + i
        key = obj.shape_key_add(name=f"Frame {frame}")
        key.data.foreach_set("co", coords)
        curve = action.fcurve_ensure_for_datablock(keys, key.path_from_id("value"))
        values = [(frame - 1, 0.0), (frame, 1.0)]
        if i + 1 < len(samples):
            values.append((frame + 1, 0.0))
        for time, value in values:
            curve.keyframe_points.insert(time, value, options={'FAST'}).interpolation = 'LINEAR'
        curve.update()


class Run:
    """Sample one Blender frame at a time, and publish only a complete bake."""

    def __init__(self, context, mode):
        self.scene = context.scene
        self.view_layer = context.view_layer
        self.saved_frame = (self.scene.frame_current, self.scene.frame_subframe)
        self.start_frame, self.end_frame = (
            (self.scene.frame_preview_start, self.scene.frame_preview_end)
            if self.scene.use_preview_range else (self.scene.frame_start, self.scene.frame_end)
        )
        self.frame = self.start_frame
        self.mode = mode
        self.seconds = self.scene.render.fps_base / self.scene.render.fps
        self.draw_data = []
        self.bodies = []
        self.colliders = []
        self.topologies = {}
        self.worker = None
        self.waiting = True
        self.finished = False
        self._frame_changed = False
        self._objects = []
        self._groups = []
        self._actions = []
        self._collection = None
        self._directory = None
        self._relative_cache = False

    def open(self, context, cache_directory=""):
        scene = self.scene
        settings = scene.alloy_deform
        specs = {name: getattr(settings, name) for name in _SETTINGS}
        specs["gravity"] = tuple(scene.gravity) if scene.use_gravity else (0, 0, 0)
        specs["wind"] = tuple(settings.wind)
        specs["initialization"] = settings.initialization.lower()
        use_bundled = settings.use_neural and not settings.checkpoint
        checkpoint, sha256 = _checkpoint(settings)
        self._frame_changed = True
        scene.frame_set(self.start_frame)
        depsgraph = context.evaluated_depsgraph_get()
        active = [obj for obj in self.view_layer.objects if obj.alloy_deform.role != 'OFF']
        if not 0 < len(active) <= 64 or not any(obj.alloy_deform.role != 'COLLIDER' for obj in active):
            raise ValueError("Choose at least one cloth or soft body and up to 64 total objects in the active view layer")
        total_points = total_triangles = 0
        collider_inputs = []
        for obj in active:
            if obj.type != 'MESH' or obj.mode != 'OBJECT':
                raise ValueError(f"{obj.name}: use a mesh in Object Mode")
            with _evaluated_mesh(obj, depsgraph, preserve_layers=True) as (evaluated, mesh):
                triangles = _mesh_triangles(obj, mesh)
                total_points += len(mesh.vertices)
                total_triangles += len(triangles)
                if total_points > _MAX_POINTS or total_triangles > _MAX_TRIANGLES:
                    raise ValueError("The combined mesh topology exceeds the Alloy Deform limits")
                self.topologies[obj] = _topology(mesh)
                if obj.alloy_deform.role == 'COLLIDER':
                    self.colliders.append(obj)
                    collider_inputs.append({"vertices": _points(evaluated, mesh), "triangles": triangles})
                else:
                    body = _Body(obj, evaluated, mesh, triangles, self.mode == 'PREVIEW')
                    self.bodies.append(body)
                    if self.mode != 'PREVIEW':
                        body.mesh = bpy.data.meshes.new_from_object(
                            evaluated, preserve_all_data_layers=True, depsgraph=depsgraph,
                        )
                        body.mesh.vertices.foreach_set("co", _local_coordinates(body.vertices, body.origin))
                        body.mesh.update()
                    if body.target and body.target != obj:
                        if body.target.name not in self.view_layer.objects:
                            raise ValueError(f"{obj.name}: pin target must be in the active view layer")
                        if body.target not in self.topologies:
                            with _evaluated_mesh(body.target, depsgraph) as (_evaluated, target):
                                self.topologies[body.target] = _topology(target)
                        if self.topologies[body.target] != self.topologies[obj]:
                            raise ValueError(f"{obj.name}: pin target must have matching vertex order and topology")
        count = self.end_frame - self.start_frame + 1
        positions = sum(len(body.vertices) for body in self.bodies) * count
        if self.mode == 'SHAPE_KEYS' and (count > 240 or positions > 2_000_000):
            raise ValueError("Shape key bake is limited to 240 frames and 2 million point samples; use PC2 instead")
        if self.mode == 'PC2':
            if 12 * positions > 2 << 30:
                raise ValueError("The point cache would exceed 2 GiB; shorten the frame range")
            root = _cache_root(cache_directory)
            self._directory = Path(mkdtemp(prefix="alloy-deform-", dir=root))
            self._relative_cache = cache_directory.startswith("//")
            for i, body in enumerate(self.bodies, start=1):
                body.cache = self._directory / f"body-{i}.pc2"
                body.cache.write_bytes(_alloy.deform_pc2_header(len(body.vertices), self.start_frame, 1.0, count))
        world = _encode({
            "settings": specs, "bodies": [body.input for body in self.bodies], "colliders": collider_inputs,
        })
        self.worker = (_alloy.deform_open_bundled(world) if use_bundled else
                       _alloy.deform_open(world, checkpoint, sha256))
        for body in self.bodies:
            del body.input

    def _submit(self, context):
        self.frame += 1
        self.scene.frame_set(self.frame)
        depsgraph = context.evaluated_depsgraph_get()
        sampled = {}

        def sample(obj):
            if obj not in sampled:
                with _evaluated_mesh(obj, depsgraph) as (evaluated, mesh):
                    if _topology(mesh) != self.topologies[obj]:
                        raise ValueError(f"{obj.name}: evaluated topology changed at frame {self.frame}")
                    sampled[obj] = _points(evaluated, mesh)
            return sampled[obj]

        _alloy.deform_step(self.worker, _encode({
            "seconds": self.seconds,
            "pins": [[sample(body.target)[i] for i in body.pins] if body.pins else [] for body in self.bodies],
            "colliders": [sample(obj) for obj in self.colliders],
        }))
        self.waiting = True

    def tick(self, context):
        """Return True when a new frame was applied; otherwise yield to Blender."""
        if (context.scene != self.scene or context.view_layer != self.view_layer or
                self.scene.frame_current != self.frame or self.scene.frame_subframe != 0.0):
            raise RuntimeError("The Alloy deformation scene, view layer, or frame changed during the run")
        if not self.waiting:
            self._submit(context)
            return False
        event = _alloy.deform_poll(self.worker)
        if event is None:
            return False
        if event is True:
            results = [{"vertices": body.vertices, "torn_triangles": []} for body in self.bodies]
        else:
            result = json.loads(event)
            if result["number"] != self.frame - self.start_frame:
                raise RuntimeError("Alloy deformation returned an out-of-order frame")
            results = result["bodies"]
        self.draw_data = [body.record(self.frame, result, self.mode)
                          for body, result in zip(self.bodies, results, strict=True)]
        if self.frame == self.end_frame:
            if self.mode != 'PREVIEW':
                self._publish()
            self.finished = True
        self.waiting = False
        return True

    def _publish(self):
        self._collection = bpy.data.collections.new("Alloy Deformation")
        self.scene.collection.children.link(self._collection)
        for body in self.bodies:
            obj = bpy.data.objects.new(f"{body.name} - Deformed", body.mesh)
            self._objects.append(obj)
            self._collection.objects.link(obj)
            obj.location = body.origin
            if self.mode == 'PC2':
                cache = obj.modifiers.new("Alloy Point Cache", 'MESH_CACHE')
                cache.cache_format, cache.time_mode = 'PC2', 'FRAME'
                cache.interpolation = 'LINEAR'
                cache.frame_start = self.start_frame
                cache.forward_axis, cache.up_axis = 'POS_Y', 'POS_Z'
                cache.filepath = bpy.path.relpath(str(body.cache)) if self._relative_cache else str(body.cache)
            else:
                _add_shape_keys(obj, body.samples, self.start_frame, self._actions)
            _add_tearing(obj, body.tear_frames, self._groups)

    def close(self, *, restore=True):
        try:
            if self.worker is not None:
                worker, self.worker = self.worker, None
                _alloy.deform_close(worker)
        finally:
            try:
                if not self.finished:
                    for obj in self._objects:
                        bpy.data.objects.remove(obj, do_unlink=True)
                    if self._collection is not None:
                        bpy.data.collections.remove(self._collection)
                    for body in self.bodies:
                        if body.mesh is not None:
                            bpy.data.meshes.remove(body.mesh)
                        if body.cache is not None:
                            body.cache.unlink(missing_ok=True)
                    for group in self._groups:
                        bpy.data.node_groups.remove(group)
                    for action in self._actions:
                        bpy.data.actions.remove(action)
                    if self._directory is not None:
                        self._directory.rmdir()
            finally:
                if restore and self._frame_changed:
                    self.scene.frame_set(self.saved_frame[0], subframe=self.saved_frame[1])
