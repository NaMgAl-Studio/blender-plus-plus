"""Additional nonvacuous Bump and two-hit screen Raycast input fixture.
V4 remains immutable, including its failed Bump/nested positive diagnosis.
Only input node wiring and additional geometry change; original renderers,
Raycast/Bump algorithms, quality and transport remain untouched.
"""
import hashlib, importlib.util
from pathlib import Path
import bpy

BASE = Path(__file__).with_name('hybrid_p1_forward_source_nodes_fixture_v4.py')
if hashlib.sha256(BASE.read_bytes()).hexdigest() != 'c78e322de0428429e2ef60aea65f3944b7b5117a0e1affe8ccd42c7519598a57':
    raise RuntimeError('Retained explicit-direction fixture changed')
spec = importlib.util.spec_from_file_location('retained_direction_fixture', BASE)
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
PIXELS, TARGET, CASES, MARKER = base.PIXELS, base.TARGET, base.CASES, base.MARKER
POSITIVE_PANEL = base.POSITIVE_PANEL
SECOND_PANEL = 'AdditionalSecondNativeScreenIntersectionPanel'
MARKERS = (*base.MARKERS, SECOND_PANEL)


def build(mode, case, hybrid=False, profile='SOURCE_COMPATIBLE', marker=True):
    scene = base.build(mode, case, hybrid, profile, marker=marker)
    material = bpy.data.objects[TARGET].data.materials[0]
    if case == 'bump':
        nodes, links = material.node_tree.nodes, material.node_tree.links
        for ray in tuple(nodes):
            if ray.bl_idname != 'ShaderNodeRaycast':
                continue
            # TexCoord outputs carry the original GPU bump differentiation
            # annotation. Transform POINT Object->World gives the same base
            # world position while retaining real derivative dependence through
            # Raycast.Hit Position. No procedural height substitute.
            tex = nodes.new('ShaderNodeTexCoord')
            tex.name = 'DifferentiableOriginalObjectCoordinates'
            transform = nodes.new('ShaderNodeVectorTransform')
            transform.vector_type = 'POINT'
            transform.convert_from = 'OBJECT'
            transform.convert_to = 'WORLD'
            links.new(tex.outputs['Object'], transform.inputs['Vector'])
            links.new(transform.outputs['Vector'], ray.inputs['Position'])
    if case == 'nested' and marker:
        if mode == 'mirror':
            first = bpy.data.objects[POSITIVE_PANEL]
            # The second node still uses the first HIT NORMAL, not a canned
            # direction/hit. Reverse first panel orientation to send it toward
            # a distinct screen-visible second opaque surface.
            old = [tuple(v.co) for v in first.data.vertices]
            first.data.clear_geometry()
            first.data.from_pydata(old, [], [(3, 2, 1, 0)])
            first.data.update()
            vertices = [(1.25,1.1,-1.5),(1.25,2.5,-1.5),
                        (1.25,2.5,1.5),(1.25,1.1,1.5)]
        else:
            vertices = [(-2.,1.,.55),(2.,1.,.55),
                        (2.,2.5,.55),(-2.,2.5,.55)]
        mesh = bpy.data.meshes.new(SECOND_PANEL)
        mesh.from_pydata(vertices, [], [(0,1,2,3)])
        mesh.update()
        ob = bpy.data.objects.new(SECOND_PANEL, mesh)
        scene.collection.objects.link(ob)
        ob.visible_raycast = True
        # Share the real original deferred material, never a proxy color.
        mesh.materials.append(bpy.data.objects[POSITIVE_PANEL].data.materials[0])
    scene['additional_differentiable_bump_input'] = case == 'bump'
    scene['additional_second_screen_surface'] = case == 'nested' and marker
    bpy.context.view_layer.update()
    return scene


def settings(scene):
    return dict(base.settings(scene),
                differentiable_bump_input=bool(scene['additional_differentiable_bump_input']),
                second_screen_surface=bool(scene['additional_second_screen_surface']))


def witness(scene):
    r = base.witness(scene)
    r['second_panel_present'] = SECOND_PANEL in bpy.data.objects
    if SECOND_PANEL in bpy.data.objects:
        r['second_panel_vertices'] = [list(v.co) for v in bpy.data.objects[SECOND_PANEL].data.vertices]
    r['bump_position_sources'] = [dict(name=n.name, linked=n.inputs['Position'].is_linked,
        sources=[l.from_node.bl_idname for l in n.inputs['Position'].links])
        for n in bpy.data.objects[TARGET].data.materials[0].node_tree.nodes
        if n.bl_idname == 'ShaderNodeRaycast']
    return r
