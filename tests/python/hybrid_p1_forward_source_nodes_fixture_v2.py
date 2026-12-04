"""V2 original GPU Source screen nodes on real mirror/two-glass geometry.
Marker lies inside the query frustum but outside every primary transport ray.
Full frozen16x16/64/12+16 fixture; neither original nor candidate reads colors.
This component is NOT the complete two-profile32x48/nonlocal P1 matrix.
"""
import hashlib
import importlib.util
import math
from pathlib import Path
import bpy

BASE = Path(__file__).with_name('hybrid_p1_forward_semantics_fixture.py')
if hashlib.sha256(BASE.read_bytes()).hexdigest() != '15af475d7a571ab41bb5d7bee362b97c5b0853fcf92a28cc5a04c95f2d18fd9a':
    raise RuntimeError('Frozen real mirror/two-glass fixture changed')
spec = importlib.util.spec_from_file_location('frozen_actual_forward_base', BASE)
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
PIXELS = base.PIXELS
TARGET = base.TARGET
CASES = ('geometry', 'position', 'normal', 'bump', 'nested', 'attributes')
MARKER = 'NativeSourceScreenMarker'


def build(mode, case, hybrid=False, profile='SOURCE_COMPATIBLE', marker=True):
    if mode not in ('mirror', 'glass') or case not in CASES:
        raise ValueError('Unknown native screen-node fixture')
    scene = base.build(mode, 2, hybrid, profile)
    material = bpy.data.objects[TARGET].data.materials[0]
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()
    direction = (-1., .9, 0.) if mode == 'mirror' else (0., 1.5, .5)
    for engine in ('EEVEE', 'CYCLES'):
        out = nodes.new('ShaderNodeOutputMaterial')
        out.target = engine
        emission = nodes.new('ShaderNodeEmission')
        emission.inputs['Strength'].default_value = 1.
        if hybrid and engine == 'CYCLES':
            emission.inputs['Color'].default_value = (9., .125, 9., 1.)
        else:
            ray = nodes.new('ShaderNodeRaycast')
            ray.only_local = False
            ray.inputs['Direction'].default_value = direction
            ray.inputs['Length'].default_value = 6.
            if case == 'geometry':
                combine = nodes.new('ShaderNodeCombineXYZ')
                for name, index in (('Is Hit', 0), ('Self Hit', 1), ('Hit Distance', 2)):
                    links.new(ray.outputs[name], combine.inputs[index])
                color = combine.outputs[0]
            elif case in ('position', 'normal'):
                add = nodes.new('ShaderNodeVectorMath')
                add.operation = 'ADD'
                add.inputs[1].default_value = (5., 5., 5.)
                links.new(ray.outputs['Hit Position' if case == 'position' else 'Hit Normal'], add.inputs[0])
                scale = nodes.new('ShaderNodeVectorMath')
                scale.operation = 'SCALE'
                scale.inputs['Scale'].default_value = .1
                links.new(add.outputs[0], scale.inputs[0])
                color = scale.outputs[0]
            elif case == 'bump':
                dot = nodes.new('ShaderNodeVectorMath')
                dot.operation = 'DOT_PRODUCT'
                dot.inputs[1].default_value = (.2, .3, .4)
                links.new(ray.outputs['Hit Position'], dot.inputs[0])
                bump = nodes.new('ShaderNodeBump')
                bump.inputs['Strength'].default_value = .8
                bump.inputs['Distance'].default_value = .25
                links.new(dot.outputs['Value'], bump.inputs['Height'])
                add = nodes.new('ShaderNodeVectorMath')
                add.operation = 'ADD'
                add.inputs[1].default_value = (1., 1., 1.)
                links.new(bump.outputs['Normal'], add.inputs[0])
                scale = nodes.new('ShaderNodeVectorMath')
                scale.operation = 'SCALE'
                scale.inputs['Scale'].default_value = .5
                links.new(add.outputs[0], scale.inputs[0])
                color = scale.outputs[0]
            elif case == 'nested':
                second = nodes.new('ShaderNodeRaycast')
                second.only_local = False
                second.inputs['Length'].default_value = 6.
                links.new(ray.outputs['Hit Position'], second.inputs['Position'])
                direction_add = nodes.new('ShaderNodeVectorMath')
                direction_add.operation = 'ADD'
                direction_add.inputs[1].default_value = (.1, .2, .3)
                links.new(ray.outputs['Hit Normal'], direction_add.inputs[0])
                links.new(direction_add.outputs[0], second.inputs['Direction'])
                combine = nodes.new('ShaderNodeCombineXYZ')
                for output, index in ((ray.outputs['Is Hit'], 0), (second.outputs['Is Hit'], 1), (second.outputs['Hit Distance'], 2)):
                    links.new(output, combine.inputs[index])
                color = combine.outputs[0]
            else:
                for typ, label, attr in (('FLOAT', 'Scalar', 'SourceScreenScalar'),
                                         ('VECTOR', 'Vector', 'SourceScreenVector'),
                                         ('RGBA', 'Color', 'SourceScreenColor')):
                    ray.sample_attribute_items.new(typ, label)
                    ray.inputs[label].default_value = attr
                combine = nodes.new('ShaderNodeCombineXYZ')
                links.new(ray.outputs['Scalar'], combine.inputs[0])
                split = nodes.new('ShaderNodeSeparateXYZ')
                links.new(ray.outputs['Vector'], split.inputs[0])
                links.new(split.outputs['Y'], combine.inputs[1])
                links.new(ray.outputs['Color Alpha'], combine.inputs[2])
                # This preserves the ORIGINAL Source ZERO attribute definition,
                # not a claim that Enhanced attributes are implemented here.
                color = combine.outputs[0]
            links.new(color, emission.inputs['Color'])
        links.new(emission.outputs[0], out.inputs['Surface'])
    if marker:
        rotation = (0., math.pi / 2., 0.) if mode == 'mirror' else (0., 0., 0.)
        location = (2., .9, 0.) if mode == 'mirror' else (0., .9, .3)
        bpy.ops.mesh.primitive_plane_add(size=.6, location=location, rotation=rotation)
        ob = bpy.context.object
        ob.name = MARKER
        mat = bpy.data.materials.new(MARKER)
        mat.node_tree.nodes.clear()
        for engine in ('EEVEE', 'CYCLES'):
            out = mat.node_tree.nodes.new('ShaderNodeOutputMaterial')
            out.target = engine
            diffuse = mat.node_tree.nodes.new('ShaderNodeBsdfDiffuse')
            diffuse.inputs['Color'].default_value = (.2, .4, .6, 1.)
            mat.node_tree.links.new(diffuse.outputs[0], out.inputs['Surface'])
        if hybrid:
            mat.hybrid_backend = 'EEVEE'
            mat.hybrid_node_semantics = 'SOURCE_COMPATIBLE'
        ob.data.materials.append(mat)
        scalar = ob.data.attributes.new('SourceScreenScalar', 'FLOAT', 'POINT')
        vector = ob.data.attributes.new('SourceScreenVector', 'FLOAT_VECTOR', 'POINT')
        rgba = ob.data.color_attributes.new('SourceScreenColor', 'FLOAT_COLOR', 'POINT')
        for i in range(len(ob.data.vertices)):
            scalar.data[i].value = .25 + .05 * i
            vector.data[i].vector = (.2 + .02 * i, .4, .8)
            rgba.data[i].color = (.3, .5, .7, .9)
    scene['p1_source_nodes_case'] = case
    scene['p1_source_nodes_marker'] = bool(marker)
    bpy.context.view_layer.update()
    return scene


def settings(scene):
    return dict(base.settings(scene), case=scene['p1_source_nodes_case'],
                marker=bool(scene['p1_source_nodes_marker']))


def witness(scene):
    result = base.witness(scene)
    result.update(case=scene['p1_source_nodes_case'], marker_present=MARKER in bpy.data.objects)
    return result
