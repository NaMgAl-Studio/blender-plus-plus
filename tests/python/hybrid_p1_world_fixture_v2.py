"""Keep every original world fixture and ADD actual spatial-world NEE positive.
The ORIGINAL LightManager enables background light sampling only for a spatially
varying shader (or portals). Constant world correctly uses the native forward
background estimator; do not fabricate NEE for it. Not formal P1 acceptance.
"""
import hashlib,importlib.util
from pathlib import Path
import bpy
BASE=Path(__file__).with_name('hybrid_p1_world_fixture.py')
if hashlib.sha256(BASE.read_bytes()).hexdigest()!='3c541c4c26124254012ff09cf34fa84a2a4b8be31a4a1dda734225555daabf70':raise RuntimeError('Frozen base world fixture changed')
spec=importlib.util.spec_from_file_location('unchanged_world_v1_inputs',BASE);base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
CASES=base.CASES+('cy_diffuse_procedural',)
PIXELS=base.PIXELS
SAMPLES=base.SAMPLES
MAX_ABS_COMPONENT=base.MAX_ABS_COMPONENT

def build(case,hybrid=False):
    scene=base.build('cy_diffuse' if case=='cy_diffuse_procedural' else case,hybrid)
    if case=='cy_diffuse_procedural':
        nodes,links=scene.world.node_tree.nodes,scene.world.node_tree.links
        bg=next(n for n in nodes if n.bl_idname=='ShaderNodeBackground')
        coord=nodes.new('ShaderNodeTexCoord');mul=nodes.new('ShaderNodeVectorMath');mul.operation='MULTIPLY_ADD'
        mul.inputs[1].default_value=(.4,.2,.1);mul.inputs[2].default_value=(.5,.4,.3)
        links.new(coord.outputs['Normal'],mul.inputs[0]);links.new(mul.outputs['Vector'],bg.inputs['Color'])
    return scene

def settings(scene):
    return dict(base.settings(scene),world_sampling_method=scene.world.cycles.sampling_method,
        world_has_direction_graph=any(n.bl_idname=='ShaderNodeTexCoord' for n in scene.world.node_tree.nodes))
