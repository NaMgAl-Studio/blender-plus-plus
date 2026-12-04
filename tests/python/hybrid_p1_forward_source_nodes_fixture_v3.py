"""ADDITIONAL non-vacuous Source screen fixture; old full12 inputs remain intact.
Add a tall deferred screen-intersection panel, not move/delete/retarget the old
marker or change any64/16x16/12+16 material/camera/transport parameters.
Geometric design is frozen before this fixture's first candidate/original run.
"""
import hashlib,importlib.util
from pathlib import Path
import bpy
BASE=Path(__file__).with_name('hybrid_p1_forward_source_nodes_fixture_v2.py')
if hashlib.sha256(BASE.read_bytes()).hexdigest()!='013b73631bd7fa5e7398a92ba0155953515b73dae2926bb47ca8e2776cf2158c':raise RuntimeError('Original full12 source fixture changed')
spec=importlib.util.spec_from_file_location('retained_full12_screen_fixture',BASE);base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
PIXELS,TARGET,CASES,MARKER=base.PIXELS,base.TARGET,base.CASES,base.MARKER
POSITIVE_PANEL='AdditionalSourceScreenIntersectionPanel'
MARKERS=(MARKER,POSITIVE_PANEL)
def build(mode,case,hybrid=False,profile='SOURCE_COMPATIBLE',marker=True):
 scene=base.build(mode,case,hybrid,profile,marker=marker)
 if marker:
  # Existing first marker is untouched. The original small rectangle does not
  # intersect the full-height target rays. This new auxiliary quad covers a
  # separate, declared geometric intersection domain, not an expected color.
  vertices=([(1.75,.4,-1.5),(1.75,2.5,-1.5),(1.75,2.5,1.5),(1.75,.4,1.5)] if mode=='mirror' else
            [(-2.,.4,.35),(2.,.4,.35),(2.,2.5,.35),(-2.,2.5,.35)])
  mesh=bpy.data.meshes.new(POSITIVE_PANEL);mesh.from_pydata(vertices,[],[(0,1,2,3)]);mesh.update()
  ob=bpy.data.objects.new(POSITIVE_PANEL,mesh);scene.collection.objects.link(ob)
  ob.visible_raycast=True
  mat=bpy.data.materials.new(POSITIVE_PANEL);mat.surface_render_method='DITHERED';mat.use_backface_culling=False
  mat.node_tree.nodes.clear()
  for engine in ('EEVEE','CYCLES'):
   output=mat.node_tree.nodes.new('ShaderNodeOutputMaterial');output.target=engine
   diffuse=mat.node_tree.nodes.new('ShaderNodeBsdfDiffuse');diffuse.inputs['Color'].default_value=(.2,.4,.6,1.)
   mat.node_tree.links.new(diffuse.outputs[0],output.inputs['Surface'])
  if hybrid:mat.hybrid_backend='EEVEE';mat.hybrid_node_semantics='SOURCE_COMPATIBLE'
  mesh.materials.append(mat)
 scene['additional_source_screen_positive_panel']=bool(marker)
 bpy.context.view_layer.update();return scene

def settings(scene):return dict(base.settings(scene),additional_screen_panel=bool(scene['additional_source_screen_positive_panel']))
def witness(scene):
 r=base.witness(scene);r.update(additional_screen_panel_present=POSITIVE_PANEL in bpy.data.objects)
 if POSITIVE_PANEL in bpy.data.objects:r['additional_panel_vertices']=[list(v.co) for v in bpy.data.objects[POSITIVE_PANEL].data.vertices]
 return r
