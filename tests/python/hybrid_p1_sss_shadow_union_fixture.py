"""Two genuinely partially overlapping source-shadow casters; original settings.
Adds a second real mesh, never removes the original scene or changes quality.
Both original EV analytic graphs are installed here for the independent stock
renderer. The mixed test assigns exactly one original graph to native CY.
"""
import hashlib,importlib.util
from pathlib import Path
BASE=Path(__file__).with_name('hybrid_p1_sss_shadow_domain_fixture.py')
BASE_SHA256='ee1d6877b51ce6dfa6d126dceaeb1e0288bb80ae95a11325f3f51174958a1d4d'
if hashlib.sha256(BASE.read_bytes()).hexdigest()!=BASE_SHA256:raise RuntimeError('Shadow domain fixture changed')
spec=importlib.util.spec_from_file_location('unchanged_shadow_domain_fixture',BASE);domain=importlib.util.module_from_spec(spec);spec.loader.exec_module(domain)
original=domain.original
CASES=original.CASES
def build(case,engine='BLENDER_EEVEE'):
 import bpy
 scene=domain.build(case,engine)
 bpy.ops.mesh.primitive_cube_add(size=.45,location=(.75,.15,.75));cube=bpy.context.object;cube.name='OriginalSecondCaster'
 material=bpy.data.materials.new('OriginalSecondOpaqueBlocker');cube.data.materials.append(material)
 for name in ('OriginalOpaqueBlocker','OriginalSecondOpaqueBlocker'):
  m=bpy.data.materials[name]
  if hasattr(m,'hybrid_backend'):m.hybrid_backend='EEVEE'
  if hasattr(m,'hybrid_node_semantics'):m.hybrid_node_semantics='SOURCE_COMPATIBLE'
  m.use_transparent_shadow=True;n=m.node_tree.nodes;l=m.node_tree.links;n.clear()
  diffuse=n.new('ShaderNodeBsdfDiffuse');diffuse.inputs['Color'].default_value=(0,0,0,1);transparent=n.new('ShaderNodeBsdfTransparent');transparent.inputs['Color'].default_value=(.2,.5,.8,1);mix=n.new('ShaderNodeMixShader');path=n.new('ShaderNodeLightPath');out=n.new('ShaderNodeOutputMaterial');out.target='EEVEE'
  l.new(path.outputs['Is Shadow Ray'],mix.inputs[0]);l.new(diffuse.outputs[0],mix.inputs[1]);l.new(transparent.outputs[0],mix.inputs[2]);l.new(mix.outputs[0],out.inputs['Surface'])
 return scene
