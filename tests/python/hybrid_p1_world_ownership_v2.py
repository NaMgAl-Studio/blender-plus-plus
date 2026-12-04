"""Actual native world/Film ownership component on original CPU paths + GPU EV.
Independent references are NEVER passed into _cycles or a shader. Every source
is toggled in actual scene input; ledger observes one original Film, not a second
beauty accumulator. This does not close R05/GI/probes/quality/P1.
"""
import argparse,datetime,hashlib,importlib.util,json,math,struct,sys,traceback
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser()
for key in ('out','fixture','reference'):p.add_argument('--'+key,required=True)
p.add_argument('--case',required=True);a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
r=dict(status='RUNNING',scope='Actual native world + single Film event ownership component; NOT full GI/world/probe policies,formal image quality,180/32x48/mixed media/time/faults/P1.',p1_complete=False,may_close_R05=False,formal_quality_accepted=False,case=a.case,binary=bpy.app.binary_path,binary_sha256=sha(bpy.app.binary_path),fixture_sha256=sha(a.fixture),script_sha256=sha(__file__),checks=[],captures=[],reference_inputs_passed_to_renderer=False,started_at=datetime.datetime.now().astimezone().isoformat())
received=[];requests=[];world_owner=2

def check(name,value):
 r['checks'].append(dict(name=name,passed=bool(value)))
 if not value:raise AssertionError(name)

def bits(value):return struct.pack('<4f',*value)
def f32(x):return struct.unpack('<f',struct.pack('<f',x))[0]
class Capture(bpy.types.RenderEngine):
 bl_idname='BLENDERPP_WORLD_OWNERSHIP';bl_label='Actual native world ownership component';bl_use_shading_nodes=True
 def render(self,dg):
  try:
   received.append(dict(mode=dg.mode,expected_world_uid=dg.scene_eval.world.original.session_uid,
     results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),
        bpy.data.as_pointer(),dg.as_pointer(),requests,0,2,int(a.case=='ev_world_diffuse'),None,1,0,1,1,world_owner)))
  except Exception as e:received.append(dict(error=str(e),error_type=type(e).__name__,traceback=traceback.format_exc()))

def capture(label,expected_error=None):
 n=len(received);op=bpy.ops.render.render();r.setdefault('callback_observations',[]).append(dict(label=label,operator=list(op),engine=bpy.context.scene.render.engine,scenes=[dict(name=s.name,engine=s.render.engine,camera=s.camera.name if s.camera else None) for s in bpy.data.scenes],before=n,after=len(received),errors=[d.get("error") for d in received if "error" in d]));check(label+'_one_real_render_callback',len(received)==n+1)
 data=received[-1];file=root/(label+'.json');file.write_text(json.dumps(data,indent=2),encoding='utf8');r['captures'].append(dict(path=str(file),sha256=sha(file)))
 if expected_error:
  check(label+'_typed_explicit_refusal',expected_error in data.get('error',''));return data
 check(label+'_real_render_no_error',data.get('mode')=='RENDER' and 'error' not in data)
 check(label+'_all_actual_requests_in_order_no_subset',[tuple(q['pixel']) for q in data['results']]==requests)
 return data
try:
 spec=importlib.util.spec_from_file_location('frozen_world_component_inputs',a.fixture);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f);scene=f.build(a.case,True)
 r['settings']=f.settings(scene);bpy.utils.register_class(Capture);scene.render.engine=Capture.bl_idname
 check("actual_engine_id_fits_DNA_and_roundtrips",len(Capture.bl_idname.encode())<32 and scene.render.engine==Capture.bl_idname)
 requests[:]=[(x,y,i) for x,y in f.PIXELS for i in range(64)]
 world_owner=0;capture('unassigned_original_world_still_refused','NativeHybridWorldOwnershipUnavailable')
 world_owner=1;capture('unknown_world_owner_still_refused','Native world owner must be explicit')
 world_owner=2;data=capture('actual_world_owned_full64')
 combined=[];estimator_counts={};backend_counts={};positive_world=positive_ev=positive_native_direct=0
 for index,q in enumerate(data['results']):
  label=str(index);check(label+'_original_native_path_completed',q['status']=='CompleteNativePath')
  ledger=q['contribution_ledger'];rows=ledger['records'];check(label+'_explicit_owner_version_and_original_world_identity',ledger['version']==1 and ledger['world_owner']==2 and ledger['world_uid']==data['expected_world_uid']>0 and bool(rows))
  check(label+'_unique_operation_identity_no_double_consume',[x['operation'] for x in rows]==list(range(1,len(rows)+1)))
  tail=[0.,0.,0.,0.];identity=None
  for j,row in enumerate(rows):
   tag=label+'_'+str(j)
   check(tag+'_exact_before_after_Film_chain',bits(row['before'])==bits(tail))
   check(tag+'_exact_double_delta_no_clamp',list(row['delta'])==[float(y)-float(x) for x,y in zip(row['before'],row['after'])] and all(math.isfinite(x) for x in row['delta']))
   check(tag+'_executor_semantic_owner_not_lightID_dedup',1<=row['estimator']<=7 and row['backend']==(1 if row['estimator']==7 else 2))
   check(tag+'_epoch_path_sample_frame_bound',row['epoch']==q['epoch'] and row['sample']==q['pixel'][2] and row['frame_time']==q['time'] and row['path_id']==index+1 and row['generation']>0)
   current=(row['epoch'],row['generation'],row['path_id'],row['sample'],row['frame_time'])
   check(tag+'_all_events_same_actual_request_identity',identity is None or current==identity);identity=current
   if row['estimator']==3:
    check(tag+'_native_world_shader_identity_not_fake_light',row['world_uid']==data['expected_world_uid']);positive_world+=any(x>0 for x in row['delta'][:3])
   if row['estimator']==7:
    check(tag+'_EV_original_response_has_real_material',row['material_id']>0);positive_ev+=any(x>0 for x in row['delta'][:3])
   if row['estimator'] in (5,6):positive_native_direct+=any(x>0 for x in row['delta'][:3])
   tail=row['after'];estimator_counts[row['estimator']]=estimator_counts.get(row['estimator'],0)+1;backend_counts[row['backend']]=backend_counts.get(row['backend'],0)+1
  check(label+'_all_observed_deltas_reconstruct_raw_Film',all(math.fsum(row['delta'][c] for row in rows)==tail[c] for c in range(4)))
  check(label+'_original_single_Combined_with_native_alpha_not_second_beauty',bits(q['combined'])==bits([*tail[:3],f32(1-tail[3])]))
  combined.append(q['combined'])
 check('original_fixture_samples_bounces_resolution_and_world_unchanged',f.settings(scene)==r['settings'])
 # Only now read ORIGINAL radiance for comparison; no references in actual
 # renderer arguments. No signal/ledger is used to produce any pixel.
 refpath=Path(a.reference).resolve();ref=json.loads(refpath.read_text(encoding='utf8'))
 check('independent_original64_actual_before_candidate',ref['status']=='CAPTURED_INDEPENDENT_ORIGINAL_WORLD64_NOT_CANDIDATE_OR_FORMAL_P1_ACCEPTANCE' and ref['candidate_inputs_used'] is False and ref['case']==a.case and ref['fixture_sha256']==r['fixture_sha256'] and ref['settings']==r['settings'] and ref['binary_sha256']!=r['binary_sha256'] and sha(ref['binary'])==ref['binary_sha256'] and sha(ref['exr'])==ref['exr_sha256'] and ref['pass_count']==len(ref['checks']) and all(c['passed'] is True for c in ref['checks']) and datetime.datetime.fromisoformat(ref['finished_at'])<datetime.datetime.fromisoformat(r['started_at']))
 averages=[]
 for i,(x,y) in enumerate(f.PIXELS):
  values=[math.fsum(v[c] for v in combined[i*64:(i+1)*64])/64 for c in range(4)]
  expected=ref['pixel_averages'][i];check(str(i)+'_same_declared_pixel',expected['pixel']==[x,y]);errors=[abs(c-o) for c,o in zip(values,expected['rgba'])]
  check(str(i)+'_full64_original_RGBA_component_envelope_frozen_before_execution',max(errors)<=f.MAX_ABS_COMPONENT)
  averages.append(dict(pixel=[x,y],rgba=values,original=expected['rgba'],max_abs=max(errors)))
 if a.case=='procedural':check('actual_procedural_world_direction_graph_not_mean_color',len({tuple(v['rgba']) for v in averages})==len(f.PIXELS))
 if a.case=='off':check('turned_off_actual_world_zero_RGB',all(all(v==0 for v in value['rgba'][:3]) for value in averages))
 if a.case in ('constant','procedural','transparent_world','two_transparent_world','cy_mirror','cy_two_glass'):check('real_background_Film_owner_positive',positive_world>0)
 if a.case in ('ev_emission','glass_to_EV','ev_world_diffuse'):check('original_EV_graph_contribution_positive',positive_ev>0)
 if a.case=='cy_diffuse':check('constant_world_original_forward_background_estimator_not_fabricated_NEE',positive_world>0 and positive_native_direct==0)
 if a.case=='cy_diffuse_procedural':check('world_sampling_actual_native_NEE_or_shadow_Film_contribution',positive_native_direct>0)
 r.update(status='PASS_NATIVE_WORLD_SINGLE_FILM_OWNERSHIP_COMPONENT_FULL64_ORIGINAL_NOT_R05_OR_P1',actual_native_parent_requests=len(requests),pixel_averages=averages,estimator_counts=estimator_counts,backend_counts=backend_counts,positive_world_events=positive_world,positive_EV_events=positive_ev,positive_native_direct_events=positive_native_direct,reference=dict(path=str(refpath),sha256=sha(refpath)),scoped_max_abs=f.MAX_ABS_COMPONENT)
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
 if Capture.is_registered:bpy.utils.unregister_class(Capture)
 r.update(pass_count=sum(c['passed'] for c in r['checks']),finished_at=datetime.datetime.now().astimezone().isoformat());(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print(r['status'],r['pass_count'],flush=True)
