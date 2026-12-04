"""Actual VSM shadow graph Light Path vs independent analytic graph controls.
The displacement mode remains a required future positive: current common scene
correctly rejects non-final shader displacement, so it is never counted PASS.
Source shadow policy stays0 in ALL cases; NODE semantics alone selects the
legacy0 versus actual-shadow-event depth1. Never synthetic ray labels or a
full P1/dual180/nonlocal32x48 quality acceptance.
"""
import argparse,hashlib,importlib.util,json,math,os,sys,traceback
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser()
for n in ('out','fixture'):p.add_argument('--'+n,required=True)
p.add_argument('--socket',choices=('Ray Depth','Is Camera Ray','Is Shadow Ray'),required=True)
p.add_argument('--effect',choices=('transparency','displacement'),required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest();r=dict(status='RUNNING',scope='Actual all64 Source VSM EV shadow-node vertex/fragment analytic-control component only; NOT nativeCY pages/full finalgeometry/dual180/fullP1',socket=a.socket,effect=a.effect,actual_stage='fragment_transparency' if a.effect=='transparency' else 'vertex_displacement',process_id=os.getpid(),binary_sha256=sha(bpy.app.binary_path),script_sha256=sha(__file__),fixture_sha256=sha(a.fixture),checks=[],captures=[]);received=[]
class Capture(bpy.types.RenderEngine):
 bl_idname='BLENDERPP_VSM_NODE_CONTEXT';bl_label='Native shadow node depth conformance';bl_use_shading_nodes=True
 def render(self,dg):
  try:
   expected=[];expected_lights=[]
   for inst in dg.object_instances:
    ob=inst.object
    if not inst.show_self:continue
    if ob.type=='LIGHT':
     original=ob.original;parent=inst.parent.original if inst.is_instance and inst.parent else None
     expected_lights.append(dict(object_uid=original.session_uid,light_uid=ob.data.original.session_uid,parent_uid=parent.session_uid if parent else 0,is_instance=bool(inst.is_instance),persistent_id=tuple(inst.persistent_id) if inst.is_instance else (0,)*8,object_name=original.name,light_name=ob.data.original.name,parent_name=parent.name if parent else None))
     continue
    if ob.type!='MESH':continue
    original=ob.original;parent=inst.parent.original if inst.is_instance and inst.parent else None
    key=(original.session_uid,parent.session_uid if parent else 0,bool(inst.is_instance),tuple(inst.persistent_id) if inst.is_instance else (0,)*8)
    me=ob.data;me.calc_loop_triangles();triangles=[]
    for i,tri in enumerate(me.loop_triangles):
     m=ob.material_slots[tri.material_index].material
     triangles.append(dict(primitive_id=i,slot=tri.material_index,material_id=m.original.session_uid,material_name=m.original.name,backend={'EEVEE':1,'CYCLES':2}[m.hybrid_backend],corners=tuple(tri.loops),vertices=tuple(tri.vertices)))
    expected.append(dict(key=key,object_name=original.name,parent_name=parent.name if parent else None,negative=inst.matrix_world.to_3x3().determinant()<0,world_vertices=[list(inst.matrix_world@vert.co) for vert in me.vertices],triangles=triangles))
   received.append(dict(mode=dg.mode,expected=expected,expected_lights=expected_lights,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,7,i) for i in range(64)],0,2,1,None,1,0,0,1)))
  except Exception:received.append(dict(error=traceback.format_exc()))
def check(n,v):
 r['checks'].append(dict(name=n,passed=bool(v)))
 if not v:raise AssertionError(n)
try:
 spec=importlib.util.spec_from_file_location('vsm_original_inputs',a.fixture);fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture);bpy.utils.register_class(Capture);captures={}
 modes=(('SOURCE_PATH','SOURCE_COMPATIBLE',None),('SOURCE_CONST0','SOURCE_COMPATIBLE',0.),('ENHANCED_PATH','ENHANCED',None),('SOURCE_CONST1','SOURCE_COMPATIBLE',1.))
 for label,profile,constant in modes:
  s=fixture.build('root_uniform')
  # Only the dedicated original caster graph differs between independent
  # conformance fixtures. The SSS/geometry/lamp/camera/RNG settings stay intact.
  m=bpy.data.materials['OriginalOpaqueBlocker'];m.hybrid_node_semantics=profile;m.use_transparent_shadow=True
  nodes=m.node_tree.nodes;links=m.node_tree.links;out=next(n for n in nodes if n.bl_idname=='ShaderNodeOutputMaterial');diff=next(n for n in nodes if n.bl_idname=='ShaderNodeBsdfDiffuse')
  path=nodes.new('ShaderNodeLightPath')
  if a.effect=='transparency':
   trans=nodes.new('ShaderNodeBsdfTransparent');mix=nodes.new('ShaderNodeMixShader');links.new(diff.outputs[0],mix.inputs[1]);links.new(trans.outputs[0],mix.inputs[2]);links.new(mix.outputs[0],out.inputs['Surface'])
   # Both original native Source constant controls use a shadow-only mask.
   # Otherwise constant1 also removes CAMERA/SSS occlusion, making a Film
   # comparison against a RayDepth0 camera graph an invalid shadow oracle.
   mask=nodes.new('ShaderNodeMath');mask.operation='MULTIPLY';links.new(path.outputs['Is Shadow Ray'],mask.inputs[0]);links.new(mask.outputs[0],mix.inputs[0])
   if constant is None:links.new(path.outputs[a.socket],mask.inputs[1])
   else:mask.inputs[1].default_value=constant
  else:
   # Gate displacement by Is Shadow Ray, so the camera/deferred/prepass
   # geometry stays identical in the analytic controls and path graph.
   # This tests the actual native VSM vertex shader, not only fragment alpha.
   m.displacement_method='DISPLACEMENT';mask=nodes.new('ShaderNodeMath');mask.operation='MULTIPLY';links.new(path.outputs['Is Shadow Ray'],mask.inputs[0])
   if constant is None:links.new(path.outputs[a.socket],mask.inputs[1])
   else:mask.inputs[1].default_value=constant
   move=nodes.new('ShaderNodeVectorMath');move.operation='SCALE';move.inputs[0].default_value=(4.,0.,0.);links.new(mask.outputs[0],move.inputs[3]);links.new(move.outputs['Vector'],out.inputs['Displacement'])
  # Root still uses its unmodified original SSS graph and actual parent context.
  check(label+'_original_EV_graph_target_retained',all(x.hybrid_backend=='EEVEE' and any(n.bl_idname=='ShaderNodeOutputMaterial' and n.target=='EEVEE' for n in x.node_tree.nodes) for x in bpy.data.materials))
  s.render.engine=Capture.bl_idname;check(label+'_exact_native_callback_engine',s.render.engine==Capture.bl_idname);start=len(received);bpy.ops.render.render();check(label+'_one_actual_RENDER_callback',len(received)==start+1 and received[-1].get('mode')=='RENDER' and 'error' not in received[-1]);data=received[-1]
  file=root/(label+'.json');file.write_text(json.dumps(data,indent=2),encoding='utf8');r['captures'].append(dict(path=str(file),sha256=sha(file)));captures[label]=data
  check(label+'_all64_true_camera_requests',len(data['results'])==64 and [tuple(q['pixel']) for q in data['results']]==[(8,7,i) for i in range(64)])
  for i,q in enumerate(data['results']):
   events=[e for e in q['events'] if e['backend']==1 and not e['shadow_event']];check(label+str(i)+'_native_parent_finished_Film_once',q['status']=='CompleteNativePath' and len(events)==1 and events[0]['native_subsurface_neighbourhood'] and events[0]['native_state_untouched'] and events[0]['resumed_once'] and all(math.isfinite(c) for c in q['combined']))
   e=events[0];check(label+str(i)+'_Source_map_estimator_unchanged_not_Enhanced_segment',e['shadow_policy_id']==0 and e['shadow_policy_version']==1 and e['shadow_owner']==1 and e['joint_shadow_segment_count']==0 and e['shadow_sample_count']==len(e['joint_samples'])>0 and all(x['shadow_policy_id']==0 and x['shadow_policy_version']==1 and x['shadow_owner']==1 for x in e['joint_samples']))
  check(label+'_all_original_quality_settings_intact',s.render.resolution_x==s.render.resolution_y==16 and s.render.resolution_percentage==100 and s.cycles.samples==s.eevee.taa_render_samples==64 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and s.render.filter_size==0)
 # Validate the domain of the analytic controls before comparing Film:
 # every SSS texel's exact caller-resource ownership must be identical in all
 # fixtures. No spatial/color guessing or tolerance is used.
 def owned_masks(label):
  masks=[]
  for q in captures[label]['results']:
   e=next(e for e in q['events'] if e['backend']==1 and not e['shadow_event']);caller=e['source_view_resource_id']&0x7fffffff;ids=e['subsurface_object_ids']
   check(label+'_all_actual_SSS_IDs_are_zero_or_original_parent',caller>0 and len(ids)==256 and all(x in (0,caller) for x in ids))
   masks.append([x==caller for x in ids])
  return masks
 original_masks=owned_masks('SOURCE_CONST0')
 check('all4_controls_and_node_profiles_keep_exact_camera_SSS_coverage_every_texel_all64',all(owned_masks(label)==original_masks for label in captures))
 def films(label):return [q['combined'] for q in captures[label]['results']]
 def hits(label):return [[sample['original_map_hit'] for e in q['events'] if e['backend']==1 and not e['shadow_event'] for sample in e['joint_samples']] for q in captures[label]['results']]
 r['analytic_control_Film_different_samples']=[i for i,(x,y) in enumerate(zip(films('SOURCE_CONST0'),films('SOURCE_CONST1'))) if x!=y]
 check('analytic_opaque_transparent_controls_observably_different_actual_Film',bool(r['analytic_control_Film_different_samples']))
 expected_source,expected_enhanced={'Ray Depth':(0,1),'Is Camera Ray':(0,0),'Is Shadow Ray':(1,1)}[a.socket]
 source_control='SOURCE_CONST0' if expected_source==0 else 'SOURCE_CONST1';enhanced_control='SOURCE_CONST0' if expected_enhanced==0 else 'SOURCE_CONST1'
 check('source_shadow_node_equals_independent_analytic_control_all64_Film_and_map_samples',films('SOURCE_PATH')==films(source_control) and hits('SOURCE_PATH')==hits(source_control))
 r['enhanced_path_matches_legacy0']=films('ENHANCED_PATH')==films('SOURCE_CONST0') and hits('ENHANCED_PATH')==hits('SOURCE_CONST0')
 r['enhanced_path_matches_expected_analytic_control']=films('ENHANCED_PATH')==films(enhanced_control) and hits('ENHANCED_PATH')==hits(enhanced_control)
 check('enhanced_actual_shadow_node_equals_independent_analytic_control_all64_Film_and_map_samples',r['enhanced_path_matches_expected_analytic_control'])
 r['status']='PASS_ACTUAL_VSM_EV_SHADOW_NODE_CONTEXT_ALL64_ANALYTIC_CONTROLS_NOT_FINAL_GEOMETRY_CY_PAGES_OR_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
 if Capture.is_registered:bpy.utils.unregister_class(Capture)
 r['pass_count']=sum(c['passed'] for c in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print('BLENDERPP_VSM_NODE_CONTEXT',r['status'],r['pass_count'])
