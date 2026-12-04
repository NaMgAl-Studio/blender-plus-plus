"""ADDITIONAL explicit effective Raycast Direction, not a renderer semantic change.
Original EV ignores an unlinked Direction default and binds world normals.
Keep both old full12 and previous additive allmiss evidence; wire the intended
constant explicitly, with the same original algorithm and unchanged quality.
"""
import hashlib,importlib.util
from pathlib import Path
import bpy
BASE=Path(__file__).with_name('hybrid_p1_forward_source_nodes_fixture_v3.py')
if hashlib.sha256(BASE.read_bytes()).hexdigest()!='845d34ce6f9f3f6b5a9e61684bf46641f9bba2d3dc1f936c9e0cf9f2af3d9c42':raise RuntimeError('Frozen additive geometry fixture changed')
spec=importlib.util.spec_from_file_location('retained_additive_panel_fixture',BASE);base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
PIXELS,TARGET,CASES,MARKER,MARKERS,POSITIVE_PANEL=base.PIXELS,base.TARGET,base.CASES,base.MARKER,base.MARKERS,base.POSITIVE_PANEL
def build(mode,case,hybrid=False,profile='SOURCE_COMPATIBLE',marker=True):
 scene=base.build(mode,case,hybrid,profile,marker=marker)
 material=bpy.data.objects[TARGET].data.materials[0]
 direction=(-1.,.9,0.) if mode=='mirror' else (0.,1.5,.5)
 for ray in tuple(material.node_tree.nodes):
  if ray.bl_idname!='ShaderNodeRaycast' or ray.inputs['Direction'].is_linked:continue
  constant=material.node_tree.nodes.new('ShaderNodeCombineXYZ');constant.name='ExplicitEffectiveRaycastDirection'
  for socket,value in zip(constant.inputs,direction):socket.default_value=value
  material.node_tree.links.new(constant.outputs[0],ray.inputs['Direction'])
 scene['native_source_effective_direction_explicitly_linked']=True
 bpy.context.view_layer.update();return scene

def settings(scene):return dict(base.settings(scene),raycast_direction_explicitly_linked=bool(scene['native_source_effective_direction_explicitly_linked']))
def witness(scene):
 r=base.witness(scene);r['effective_direction_nodes']=[dict(name=n.name,linked=n.inputs['Direction'].is_linked,sources=[dict(node=l.from_node.bl_idname,name=l.from_node.name) for l in n.inputs['Direction'].links]) for n in bpy.data.objects[TARGET].data.materials[0].node_tree.nodes if n.bl_idname=='ShaderNodeRaycast'];return r
