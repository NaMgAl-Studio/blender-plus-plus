"""V6 STRICT named dependency negative, NEVER Enhanced/Source positive support.
Retain V5 real negative failure and original full12 positives unchanged.
V5 ADDITIONAL explicitly linked Source original per-material forward/deferred screen graph on every original192 parent.
Native Python API tuples stay tuples; JSON host verifiers separately see arrays.
Only declared unsupported domains are negative tests; never positive support.
"""
import argparse,datetime,hashlib,importlib.util,json,sys,traceback
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser()
for n in ('out','fixture','mode','case'):p.add_argument('--'+n,required=True)
p.add_argument('--profile',default='SOURCE_COMPATIBLE',choices=('SOURCE_COMPATIBLE','ENHANCED'))
p.add_argument('--marker',default='on',choices=('on','off'))
p.add_argument('--policy',type=int,default=0,choices=(0,1))
p.add_argument('--expect-refusal',default='')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
r=dict(status='RUNNING',p1_complete=False,may_close_C02=False,formal_quality_accepted=False,final_Beauty_accepted=False,scope='Full192 real mirror/twoGlass native Source screen graph,original attributes ZERO and quad derivative Bump/nested nodes; not complete Enhanced/32x48/nonlocal/P1.',binary=bpy.app.binary_path,binary_sha256=sha(bpy.app.binary_path),script_sha256=sha(__file__),fixture_sha256=sha(a.fixture),mode=a.mode,case=a.case,profile=a.profile,marker=a.marker,shadow_policy=a.policy,expected_refusal=a.expect_refusal,reference_inputs_used_by_renderer=False,checks=[],started_at=datetime.datetime.now().astimezone().isoformat());received=[]
def check(n,v):
    r['checks'].append(dict(name=n,passed=bool(v)))
    if not v:raise AssertionError(n)
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_FORWARD_SCREEN_NODES'
    bl_label='Actual original forward screen node stream'
    bl_use_shading_nodes=True
    def render(self,dg):
        try:
            received.append(dict(mode=dg.mode,world_uid=dg.scene_eval.world.original.session_uid,world_name=dg.scene_eval.world.name,snapshot=json.loads(dg.debug_hybrid_snapshot()),results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(x,y,s) for x,y in fixture.PIXELS for s in range(64)],0,2,1,None,1,0,a.policy,1,2,0,1)))
        except Exception:received.append(dict(error=traceback.format_exc()))
try:
    spec=importlib.util.spec_from_file_location('fixed_native_source_screen_inputs',a.fixture);fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
    scene=fixture.build(a.mode,a.case,True,a.profile,marker=a.marker=='on');r.update(settings=fixture.settings(scene),input_witness=fixture.witness(scene));check('all_effective_Raycast_directions_explicitly_linked',r['input_witness']['effective_direction_nodes'] and all(n['linked'] for n in r['input_witness']['effective_direction_nodes']));check('unchanged_full64_native_quality',r['settings']['samples']==r['settings']['eevee_samples']==64 and r['settings']['max_bounces']==12 and r['settings']['transparent_bounces']==16 and all(x==12 for x in r['settings']['bounces'].values()));check('actual_offscreen_target_mirror',a.mode!='mirror' or r['input_witness']['target_wholly_offscreen'])
    bpy.utils.register_class(Capture);scene.render.engine=Capture.bl_idname;check('complete_actual_RENDER_callback',bpy.ops.render.render()=={'FINISHED'} and len(received)==1 and received[0].get('mode')=='RENDER' and 'error' not in received[0]);data=received[0];path=root/'native192.json';path.write_text(json.dumps(data,indent=2),encoding='utf8');r['capture']=dict(path=str(path),sha256=sha(path))
    check('all192_original_native_camera_requests',[tuple(q['pixel']) for q in data['results']]==[(x,y,s) for x,y in fixture.PIXELS for s in range(64)])
    hits=0;markers=[];canonical=set()
    for i,q in enumerate(data['results']):
        events=[e for e in q['events'] if e['backend']==1 and not e['shadow_event']];check(str(i)+'_at_most_one_real_EV_event',len(events)<=1)
        if not events:check(str(i)+'_genuine_world_miss_not_omitted',q['status']=='CompleteNativePath' and q['combined']==(0.,0.,0.,1.));continue
        e=events[0];hits+=1;ids={int(x['id']):x for x in data['snapshot']['instances']};check(str(i)+'_actual_original_target_or_marker_not_stub',ids[e['instance_id']]['name'] in (fixture.TARGET,*fixture.MARKERS))
        marker=ids[e['instance_id']]['name'] in fixture.MARKERS
        if marker and a.expect_refusal and a.profile=='ENHANCED' and e['status']=='HybridRasterOrderedDependencyOrVolumeNotConnected:MA'+fixture.TARGET:
            spec=importlib.util.spec_from_file_location('strict_negative_dependency',Path(__file__).with_name('modules')/'hybrid_p1_source_negative_dependency.py');guard=importlib.util.module_from_spec(spec);spec.loader.exec_module(guard)
            check(str(i)+'_exact_unsupported_view_dependency_no_state_Film_not_positive_support',guard.validate_dependency_refusal(q,e,data['snapshot'],a.profile,a.expect_refusal,fixture.TARGET,fixture.MARKERS))
            continue
        if marker:
            markers.append(tuple(q['pixel']))
            receipt=e['deferred_query'];bindings=[b for b in e['source_view_primitive_bindings'] if all(b[k]==e[k] for k in ('instance_id','primitive_id','material_id'))]
            check(str(i)+'_actual_original_deferred_not_forced_forward_point_CY_or_SSS',q['status']=='CompleteNativePath' and e['status']=='EeveeGPURadianceResumedNativePath' and e['node_semantics']==0 and e['forward_query']['requested'] is True and e['forward_query']['evaluated'] is False and receipt['version']==1 and receipt['evaluated'] is True and receipt['shader_uuid']==5120 and e['native_subsurface_neighbourhood'] is False and e['subsurface_sample_len']==0 and e['raster_uuid_keys_validated']==2560 and len(bindings)==1 and tuple(receipt['actual_gpu_key'])==(bindings[0]['resource_index'],bindings[0]['material_slot']+1,bindings[0]['batch_primitive']+1,1))
            check(str(i)+'_deferred_same_original_path_single_Film_resume',e['native_state_untouched'] is True and e['resumed_once'] is True and e['bounce']>0 and sum(row['estimator']==7 for row in q['contribution_ledger']['records'])==1 and all(tuple(row['delta'][:3])==(0.,0.,0.) for row in q['contribution_ledger']['records'] if row['estimator']!=7))
            continue
        if a.expect_refusal:
            check(str(i)+'_exact_typed_domain_refusal_not_positive_support',q['status']==a.expect_refusal and e['status']==a.expect_refusal and e['resumed_once'] is False and e['forward_query']['requested'] is True and e['forward_query']['evaluated'] is False and q['combined']==(0.,0.,0.,1.));continue
        receipt=e['forward_query'];check(str(i)+'_full_native_Source_forward_graph_not_owner_only_tape',q['status']=='CompleteNativePath' and e['node_semantics']==0 and e['node_query_submissions']==0 and e['node_query_prefix_replayed'] is False and receipt['requested'] is True and receipt['evaluated'] is True and receipt['shader_uuid']==13328)
        check(str(i)+'_same_original_path_state_single_Film_resume',e['native_state_untouched'] is True and e['resumed_once'] is True and e['bounce']>0 and sum(row['estimator']==7 for row in q['contribution_ledger']['records'])==1 and all(tuple(row['delta'][:3])==(0.,0.,0.) for row in q['contribution_ledger']['records'] if row['estimator']!=7))
        if (a.mode=='mirror' and e['bounce']==e['glossy_bounce']==1) or (a.mode=='glass' and e['bounce']==e['transmission_bounce']==2 and e['glossy_bounce']==0):canonical.add(tuple(q['pixel'][:2]))
    check('real_EV_queries_present',hits>0)
    check('additional_case_keeps_original_marker_not_deleted',a.marker=='off' or fixture.MARKER in bpy.data.objects)
    if not a.expect_refusal:check('additional_domain_has_real_target_chain_not_labelled_probe',(6,7) in canonical)
    check('frozen_settings_unchanged',fixture.settings(scene)==r['settings'] and sha(a.fixture)==r['fixture_sha256'])
    r.update(status='CAPTURED_FULL192_NATIVE_SOURCE_SCREEN_NODES_NOT_ORIGINAL_VERIFIED_OR_P1' if not a.expect_refusal else 'VERIFIED_FULL192_EXPLICIT_SCREEN_DOMAIN_REFUSAL_NOT_POSITIVE_SUPPORT_OR_P1',native_parent_requests=192,EV_events=hits,deferred_marker_parents=markers)
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    if Capture.is_registered:bpy.utils.unregister_class(Capture)
    r.update(pass_count=sum(c['passed'] for c in r['checks']),finished_at=datetime.datetime.now().astimezone().isoformat());(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print(r['status'],r['pass_count'],flush=True)
