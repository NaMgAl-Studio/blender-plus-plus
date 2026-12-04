"""Full original64 native mirror/two-glass Light Path component fixture.
All15 Light Path sockets are evaluated in five RGB groups. These are semantic
components, not a substitute for formal512/five-seed/256+1024/48/nonlocal tests.
The candidate never reads a reference. Its opposite Cycles output is poisoned.
The original Cycles counterpart supplies the independent Enhanced definition.
"""
import hashlib, importlib.util, math
from pathlib import Path
import bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view
BASE = Path(__file__).with_name("hybrid_p1_world_fixture.py")
if hashlib.sha256(BASE.read_bytes()).hexdigest() != "3c541c4c26124254012ff09cf34fa84a2a4b8be31a4a1dda734225555daabf70":
    raise RuntimeError("Frozen base quality/input fixture changed")
spec = importlib.util.spec_from_file_location("unaltered_forward_semantics_base", BASE)
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
PIXELS = base.PIXELS
GROUPS = (("Is Camera Ray", "Is Shadow Ray", "Is Diffuse Ray"),
          ("Is Glossy Ray", "Is Singular Ray", "Is Reflection Ray"),
          ("Is Transmission Ray", "Is Volume Scatter Ray", "Ray Length"),
          ("Ray Depth", "Diffuse Depth", "Glossy Depth"),
          ("Transparent Depth", "Transmission Depth", "Portal Depth"))
TARGET = "ActualForwardNodeTarget"


def build(mode, group, hybrid=False, profile="ENHANCED"):
    if mode not in ("mirror", "glass") or group not in range(5):
        raise ValueError("Unknown actual path or socket group")
    scene = base.build("ev_emission", hybrid)
    bg = next(n for n in scene.world.node_tree.nodes if n.bl_idname == "ShaderNodeBackground")
    bg.inputs["Strength"].default_value = 0.
    scene.eevee.use_raytracing = False
    target = bpy.data.objects["ActualEVOriginalEmission"]
    target.name = TARGET
    material = target.data.materials[0]
    material.name = TARGET
    material.surface_render_method = "BLENDED"
    material.use_backface_culling = False
    if hybrid:
        material.hybrid_node_semantics = profile
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()
    for engine in ("EEVEE", "CYCLES"):
        out = nodes.new("ShaderNodeOutputMaterial")
        out.target = engine
        emission = nodes.new("ShaderNodeEmission")
        emission.inputs["Strength"].default_value = 1.
        if hybrid and engine == "CYCLES":
            emission.inputs["Color"].default_value = (9., .125, 9., 1.)
        else:
            lp = nodes.new("ShaderNodeLightPath")
            pack = nodes.new("ShaderNodeCombineXYZ")
            for index, socket in enumerate(GROUPS[group]):
                links.new(lp.outputs[socket], pack.inputs[index])
            links.new(pack.outputs[0], emission.inputs["Color"])
        links.new(emission.outputs[0], out.inputs["Surface"])
    def cy_material(name, kind):
        mat = bpy.data.materials.new(name)
        mat.node_tree.nodes.clear()
        shader = mat.node_tree.nodes.new(kind)
        shader.inputs["Color"].default_value = (1., 1., 1., 1.)
        shader.inputs["Roughness"].default_value = 0.
        if kind == "ShaderNodeBsdfGlass":
            shader.inputs["IOR"].default_value = 1.45
        out = mat.node_tree.nodes.new("ShaderNodeOutputMaterial")
        out.target = "CYCLES"
        mat.node_tree.links.new(shader.outputs[0], out.inputs["Surface"])
        if hybrid:
            mat.hybrid_backend = "CYCLES"
            mat.hybrid_node_semantics = "SOURCE_COMPATIBLE"
        return mat
    def plane(name, z, mat, rotation=(0., 0., 0.), size=8.):
        bpy.ops.mesh.primitive_plane_add(size=size, location=(0., 0., z), rotation=rotation)
        ob = bpy.context.object
        ob.name = name
        ob.data.materials.append(mat)
    if mode == "mirror":
        # Keep the entire EV plane outside the primary camera frustum.
        for vertex in target.data.vertices:
            vertex.co *= .5
        target.location = (3., 0., 0.)
        target.rotation_euler = (0., -math.pi / 2., 0.)
        plane("ActualOriginalCYMirror", 0., cy_material("ActualOriginalCYMirror", "ShaderNodeBsdfAnisotropic"),
              rotation=(0., math.pi / 4., 0.), size=4.)
    else:
        mat = cy_material("ActualOriginalTwoGlass", "ShaderNodeBsdfGlass")
        plane("ActualOriginalGlassA", 2., mat)
        plane("ActualOriginalGlassB", 1., mat)
    scene.render.engine = "CYCLES"
    scene["actual_forward_semantics_mode"] = mode
    scene["actual_forward_semantics_group"] = group
    bpy.context.view_layer.update()
    return scene


def settings(scene):
    return dict(base.settings(scene), raytracing=scene.eevee.use_raytracing,
                mode=scene["actual_forward_semantics_mode"], group=scene["actual_forward_semantics_group"],
                sockets=list(GROUPS[scene["actual_forward_semantics_group"]]),
                bounces={k: getattr(scene.cycles, k) for k in
                         ("diffuse_bounces", "glossy_bounces", "transmission_bounces", "volume_bounces")})


def witness(scene):
    target = bpy.data.objects[TARGET]
    ndc = [list(world_to_camera_view(scene, scene.camera, target.matrix_world @ Vector(c)))
           for c in target.bound_box]
    separated = any(all(p[axis] < 0 for p in ndc) or all(p[axis] > 1 for p in ndc) for axis in (0, 1))
    return dict(target=TARGET, target_camera_corners=ndc, target_wholly_offscreen=separated,
                objects=[dict(name=o.name, type=o.type, matrix=[list(r) for r in o.matrix_world])
                         for o in scene.objects], lights=sum(o.type == "LIGHT" for o in scene.objects))
