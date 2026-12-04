"""Explicit Source map policy -> actual native camera parent -> original SSS.
Original all-EV FULL-term baseline, NOT mixed-CY page coverage or full P1.
Both shadow policies are exercised independently of the chosen NODE profile.
Gold is read only AFTER native rendering; no reference inputs reach renderer.
"""
import argparse,hashlib,importlib.util,json,math,os,struct,sys,traceback
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser()
for n in ('out','fixture','reference','profile'):p.add_argument('--'+n,required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest();load=lambda p:json.loads(Path(p).read_text(encoding='utf8'))
r=dict(status='RUNNING',scope='Actual64 original allEV FULL-source-map baseline and independent policy/node profile only; NOT mixedCY pagecoverage/dual180/nonlocal32x48/quality/P1.',profile=a.profile,binary_sha256=sha(bpy.app.binary_path),script_sha256=sha(__file__),fixture_sha256=sha(a.fixture),checks=[],captures=[],policies={},renderer_received_reference_inputs=False)
received=[];policy=0
class Capture(bpy.types.RenderEngine):
 bl_idname='BLENDERPP_SOURCE_SHADOW_PARENT';bl_label='Original Source shadow parent';bl_use_shading_nodes=True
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
   received.append(dict(mode=dg.mode,expected=expected,expected_lights=expected_lights,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,7,i) for i in range(64)],0,2,1,None,1,0,policy,1)))
  except Exception:received.append(dict(error=traceback.format_exc()))
def check(n,v):
 r['checks'].append(dict(name=n,passed=bool(v)))
 if not v:raise AssertionError(n)
def capture(label):
 d=root/(label+'-actual-views');d.mkdir();stages=root/(label+'-actual-stages');stages.mkdir();old={n:os.environ.get(n) for n in ('BLENDERPP_HYBRID_SSS_PARENT_VIEW_DUMP','BLENDERPP_HYBRID_SSS_PARENT_STAGE_DUMP')}
 os.environ['BLENDERPP_HYBRID_SSS_PARENT_VIEW_DUMP']=d.as_posix();os.environ['BLENDERPP_HYBRID_SSS_PARENT_STAGE_DUMP']=stages.as_posix();before=len(received)
 try:bpy.ops.render.render()
 finally:
  for n,value in old.items():
   if value is None:os.environ.pop(n,None)
   else:os.environ[n]=value
 check(label+'_one_actual_callback',len(received)==before+1)
 data=received[-1];data['actual_parent_views']=[dict(path=str(m),sha256=sha(m),value=load(m)) for m in sorted(d.glob('parent_*_meta.json'),key=lambda f:int(f.name.split('_')[1]))];path=root/(label+'.json');path.write_text(json.dumps(data,indent=2),encoding='utf8');r['captures'].append(dict(path=str(path),sha256=sha(path)));check(label+'_actual_RENDER_no_exception',data.get('mode')=='RENDER' and 'error' not in data);check(label+'_all64_requests_no_subset',len(data['results'])==len(data['actual_parent_views'])==64 and [tuple(q['pixel']) for q in data['results']]==[(8,7,i) for i in range(64)]);return data
try:
 check('node_profile_explicit_independent_choice',a.profile in ('SOURCE_COMPATIBLE','ENHANCED'))
 spec=importlib.util.spec_from_file_location('original_source_shadow_inputs',a.fixture);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f);bpy.utils.register_class(Capture);captures={}
 for requested in (0,1):
  policy=requested;label='SOURCE_MAP' if policy==0 else 'ENHANCED_SEGMENT';s=f.build('root_uniform')
  for m in bpy.data.materials:m.hybrid_node_semantics=a.profile
  check(label+'_all_original_EV_graphs_retained_no_alternate',all(m.hybrid_backend=='EEVEE' and any(n.bl_idname=='ShaderNodeOutputMaterial' and n.target=='EEVEE' for n in m.node_tree.nodes) for m in bpy.data.materials))
  s.render.engine=Capture.bl_idname;check(label+'_exact_registered_engine_not_truncated_or_fallback',s.render.engine==Capture.bl_idname and len(Capture.bl_idname)<32);data=capture(label);captures[policy]=data;positives=0;samples=0
  for i,q in enumerate(data['results']):
   t=label+str(i);check(t+'_complete_real_native_path',q['status']=='CompleteNativePath');events=[e for e in q['events'] if e['backend']==1 and not e['shadow_event']];check(t+'_one_real_original_SSS_parent',len(events)==1 and events[0]['native_subsurface_neighbourhood']);e=events[0];positives+=1
   check(t+'_shadow_policy_not_node_semantics',e['shadow_policy_id']==policy and e['shadow_policy_version']==1 and e['node_semantics']==(0 if a.profile=='SOURCE_COMPATIBLE' else 1));check(t+'_SSS16_FP32_UINT32_real_neighbourhood',e['subsurface_sample_len']==16 and e['subsurface_object_id_bits']==e['subsurface_transport_bits']==32 and e['subsurface_full_texels']==256)
   check(t+'_real_nonzero_physical_light_samples',any(sample['native_light_color_magnitude']>0 for sample in e['joint_samples']))
   expected_owner=1 if policy==0 else 2;check(t+'_whole_contribution_owner_not_partitioned_average',e['shadow_owner']==expected_owner and e['shadow_sample_count']==len(e['joint_samples'])>0 and e['joint_shadow_segment_count']==(0 if policy==0 else len(e['joint_samples'])) and e['joint_visibility_replayed'])
   check(t+'_same_native_state_Film_once',e['native_state_untouched'] and e['resumed_once'] and not e['stale_result_rejected'] and all(math.isfinite(v) for v in e['radiance']) and any(v>0 for v in e['radiance']) and all(abs(q['combined'][c]-e['radiance'][c]*e['throughput'][c])<=3e-5*max(1,abs(q['combined'][c])) for c in range(3)))
   m=data['actual_parent_views'][i]['value'];check(t+'_actual_parent_view_identity_sample',m['sample']==i and m['epoch']==q['epoch'] and m['instance_id']==e['instance_id'] and m['material_id']==e['material_id'] and m['extent']==[16,16] and m['pixel']==[8,7] and m['reference_texture_inputs'] is False)
   for answer in e['joint_samples']:
    check(t+'_sample'+str(samples)+'_same_policy_and_whole_owner',answer['shadow_policy_id']==policy and answer['shadow_policy_version']==1 and answer['shadow_owner']==expected_owner)
    if policy==0:check(t+'_sample'+str(samples)+'_actual_original_map_decision_not_geometry_or_RGB',tuple(answer['joint_visibility'])==((0.,0.,0.) if answer['original_map_hit'] else (1.,1.,1.)))
    samples+=1
  check(label+'_all_original_settings_unchanged',s.render.resolution_x==s.render.resolution_y==16 and s.render.resolution_percentage==100 and s.cycles.samples==s.eevee.taa_render_samples==64 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and s.render.filter_size==0)
  r['policies'][label]=dict(native_positive_requests=positives,actual_shadow_samples=samples)
 # First read the independently generated original outputs after BOTH native
 # policies have completed. Reference data never affects graph/view/shadow work.
 reference=load(a.reference);r['original_reference']=dict(path=str(Path(a.reference).resolve()),sha256=sha(a.reference));check('independent_original_reference_not_candidate_buffers',reference['status']=='CAPTURED_INDEPENDENT_ORIGINAL_ALL_EV_SSS_FP32_AT_ACTUAL_NATIVE_PARENT_VIEWS_NOT_COMPARISON_PASS_OR_P1' and reference['candidate_texture_or_radiance_inputs_used'] is False and reference['checks'] and all(c['passed'] for c in reference['checks']) and reference['pass_count']==len(reference['checks']) and reference['fixture_sha256']==sha(a.fixture) and reference['case']=='root_uniform' and len(reference['samples'])==64)
 check('frozen_actual_original_reference_binary',sha(reference['binary'])==reference['binary_sha256'])
 original_status=load(reference['observer_build_record']);check('frozen_original_observer_build',sha(reference['observer_build_record'])==reference['observer_build_record_sha256'] and original_status['binary_sha256']==reference['binary_sha256'])
 mismatches=[];source=captures[0]
 for i,row in enumerate(reference['samples']):
  check(str(i)+'_original_raw_FP32_metadata_frozen',row['sample']==i and sha(row['metadata'])==row['metadata_sha256'] and sha(row['rgba32'])==row['rgba32_sha256']);meta=load(row['metadata']);actual=source['actual_parent_views'][i]['value']
  check(str(i)+'_exact_actual_view_projection_FLOAT32_bits',struct.pack('<32f',*(meta['view_matrix']+meta['projection_matrix']))==struct.pack('<32f',*(actual['view_matrix']+actual['projection_matrix'])) and meta['extent']==[16,16])
  raw=Path(row['rgba32']).read_bytes();check(str(i)+'_full_original_FP32_transport_not_half',len(raw)==16*16*4*4)
  e=next(e for e in source['results'][i]['events'] if e['backend']==1 and not e['shadow_event']);offset=(7*16+8)*16;expected=raw[offset:offset+12];got=struct.pack('<3f',*e['radiance'])
  if got!=expected:mismatches.append(dict(sample=i,expected=list(struct.unpack('<3f',expected)),actual=e['radiance']))
 r['original_FP32_mismatches']=mismatches;check('all64_actual_Source_parent_FP32_centre_exact_independent_original',not mismatches)
 difference=sum(x['combined']!=y['combined'] for x,y in zip(captures[0]['results'],captures[1]['results']));r['source_enhanced_actual_Film_differences']=difference
 check('explicit_policy_is_not_an_inert_node_profile_alias',difference>0)
 r['status']='PASS_EXPLICIT_SOURCE_MAP_ALL64_ACTUAL_PARENT_FP32_ORIGINAL_AND_SEPARATE_ENHANCED_CONTROL_NOT_MIXEDCY_OR_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
 if Capture.is_registered:bpy.utils.unregister_class(Capture)
 r['pass_count']=sum(c['passed'] for c in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print('BLENDERPP_SOURCE_SHADOW_PARENT',r['status'],r['pass_count'])
