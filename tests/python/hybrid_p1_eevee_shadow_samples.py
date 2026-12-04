"""Observe actual original EV shadow samples; not mixed visibility acceptance.
GPU observations must not change transport, original settings or sample identity.
"""
import argparse,datetime,hashlib,importlib.util,json,math,sys,traceback,uuid
from pathlib import Path
import bpy
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root');p.add_argument('--references',required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);out=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False)
fixture=Path(__file__).with_name('hybrid_p1_lighting_fixture.py');spec=importlib.util.spec_from_file_location('fixture',fixture);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
ref_path=Path(a.references).resolve()/'references.json';refs=json.loads(ref_path.read_text(encoding='utf-8'))
report=dict(status='RUNNING',scope='Real EV GPU original shadow-ray observation/backpressure only; NOT common shadow ownership or mixed EV receiver support',binary=bpy.app.binary_path,binary_sha256=sha(bpy.app.binary_path),fixture_sha256=sha(fixture),references_sha256=sha(ref_path),checks=[],captures=[])
requests=[];received=[];option=False
def check(name,value):
 report['checks'].append(dict(name=name,passed=bool(value)))
 if not value:raise AssertionError(name)
class Capture(bpy.types.RenderEngine):
 bl_idname='BLENDERPP_TEST_EV_SHADOW_RAYS';bl_label='Native EV shadow sample observation';bl_use_shading_nodes=True
 def render(self,depsgraph):
  try:
   oracle=[]
   for instance in depsgraph.object_instances:
    if instance.object.type!='LIGHT':continue
    ob=instance.object.original
    parent=instance.parent.original if instance.is_instance and instance.parent else None
    oracle.append(dict(object_id=str(ob.session_uid),light_data_id=str(ob.data.session_uid),parent_id=str(parent.session_uid) if parent else '0',is_instance=bool(instance.is_instance),persistent_id=list(instance.persistent_id) if instance.is_instance else [0]*8))
   data=json.loads(depsgraph.debug_hybrid_eevee_queries(json.dumps(dict(rays=requests,native_film_diagnostic=option))))
   data['oracle_original_light_instances']=oracle
   received.append(data)
  except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def capture(name,rays,film_option=False,expected_error=None):
 global option
 option=film_option;requests[:]=rays;n=len(received);check(name+'_actual_engine_identity',bpy.context.scene.render.engine==Capture.bl_idname);bpy.ops.render.render();check(name+'_callback',len(received)==n+1);data=received[-1]
 path=out/(name+'.json');path.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8');report['captures'].append(dict(name=name,path=str(path),sha256=sha(path)))
 check(name+'_no_exception','error' not in data);check(name+'_actual_render_context',data.get('mode')=='RENDER')
 if expected_error:
  check(name+'_exact_root_error',data.get('ok') is False and data.get('errors')==[expected_error] and data.get('results')==[]);return data
 check(name+'_batch_ok',data.get('ok') is True);check(name+'_count',len(data.get('results',[]))==len(rays));return data['results']
try:
 check('native_query_api','debug_hybrid_eevee_queries' in bpy.types.Depsgraph.bl_rna.functions)
 check('independent_stock_binary',refs['binary_sha256']!=report['binary_sha256'] and sha(refs['binary'])==refs['binary_sha256'])
 check('same_frozen_point_fixture',refs['fixture_sha256']==report['fixture_sha256'])
 bpy.ops.wm.read_factory_settings(use_empty=True);bpy.utils.register_class(Capture)
 replay_cases=0
 for ref in refs['cases']:
  name=ref['case']['name'];scene,receiver,lamp=f.build(ref['case'],Capture.bl_idname)
  # An additional explicitly-declared stress group, NOT changing the original
  # point-reference suite. Native maximum four rays forces capacity=1 replay.
  scene.eevee.shadow_ray_count=4
  settings=f.settings(scene);native_settings=(scene.eevee.shadow_ray_count,scene.eevee.shadow_step_count)
  ray=dict(**ref['query_ray'],kind=0,receiver=1,domain=1,depth=0,lighting_owner=1,lighting_sample=7)
  plain,captured,small,again=capture(name,[ray,dict(ray,lighting_shadow_capture=True),dict(ray,lighting_shadow_capture=True,lighting_shadow_capacity=1),dict(ray,lighting_shadow_capture=True,lighting_shadow_capacity=1)])
  check(name+'_all_actual_forward',all(r.get('status')=='EvaluatedEeveeGPU' and r.get('actual_executor')=='EEVEE_GPU_NATIVE_FORWARD_LIGHTING' for r in (plain,captured,small,again)))
  check(name+'_default_no_capture_claim','native_shadow_rays' not in plain and 'native_shadow_capture_status' not in plain)
  for mode,record in (('normal',captured),('backpressure',small),('repeat',again)):
   check(name+'_'+mode+'_capture_complete',record.get('native_shadow_capture_status')=='CompleteOriginalEeveeShadowSampleObservation' and record.get('native_shadow_capture_semantic')=='ORIGINAL_GPU_SHADOW_RAYS_NOT_MIXED_VISIBILITY')
   check(name+'_'+mode+'_transport_bit_identical',record.get('radiance')==plain.get('radiance') and record.get('transmittance')==plain.get('transmittance') and record.get('coverage')==plain.get('coverage') and record.get('native_forward_storage_radiance')==plain.get('native_forward_storage_radiance'))
  check(name+'_original_GPU_source_identity_resolved',all(r.get('native_light_source_status')=='ResolvedOriginalGPUSelectSortFullIdentity' for r in (captured,small,again)))
  check(name+'_source_table_not_changed_by_backpressure',captured.get('native_light_sources')==small.get('native_light_sources')==again.get('native_light_sources'))
  sources=captured.get('native_light_sources',[])
  check(name+'_unique_complete_source_ids',len(sources)>0 and len({s['source_id'] for s in sources})==len(sources))
  actual=[s for s in sources if s['source_kind']=='OBJECT']
  check(name+'_actual_Object_and_Light_UID_not_type_colour_guess',len(actual)==1 and actual[0]['object_id']==str(lamp.session_uid) and actual[0]['light_data_id']==str(lamp.data.session_uid) and not actual[0]['is_instance'] and actual[0]['parent_id']=='0' and actual[0]['persistent_id']==[0]*8)
  worlds=[s for s in sources if s['source_kind'].startswith('WORLD_')]
  check(name+'_native_world_component_not_dummy_object',all(s['object_id']=='0' and s['light_data_id']=='0' and s['world_id']=='0' for s in worlds))
  source_by_index={s['native_culled_light_index']:s for s in sources}
  records=captured.get('native_shadow_rays',[])
  check(name+'_nonempty_original_shadows',len(records)>0)
  check(name+'_no_capture_loss_or_unstable_replay',small['native_shadow_rays']==records and again['native_shadow_rays']==records)
  check(name+'_storage_is_not_feature_limit',small.get('native_shadow_capture_replays',0)>0 and len(records)>1);replay_cases+=1
  check(name+'_complete_original_ray_groups',len(records)%4==0 and all([r['native_ray_index'] for r in records[start:start+4]]==[0,1,2,3] for start in range(0,len(records),4)))
  check(name+'_actual_nonzero_fixture_lamp_present',any(r['native_light_color_magnitude']>0 and r['native_light_type'] in ({0,1} if ref['case']['lamp']=='SUN' else {20} if ref['case']['lamp']=='AREA' else {10,11}) for r in records))
  check(name+'_original_sampling_settings_unchanged',f.settings(scene)==settings and (scene.eevee.shadow_ray_count,scene.eevee.shadow_step_count)==native_settings)
  for index,r in enumerate(records):
   prefix=name+'_ray_'+str(index)
   source=source_by_index.get(r['native_culled_light_index'])
   check(prefix+'_exact_native_source_binding',source is not None and r['light_source_id']==source['source_id'] and source['native_light_type']==r['native_light_type'] and len(source['native_color'])==3 and max(abs(v) for v in source['native_color'])==r['native_light_color_magnitude'])
   check(prefix+'_full_RGB_power_link_tables_preserved',len(source['native_power'])==4 and len(source['persistent_id'])==8 and 0<=int(source['native_light_link_membership'])<2**64 and 0<=int(source['native_shadow_link_membership'])<2**64)
   check(prefix+'_ABI_and_original_parameters',r.get('record_abi')==3 and r.get('native_ray_count')==4 and r.get('native_step_count')==native_settings[1] and type(r.get('original_map_hit')) is bool)
   check(prefix+'_finite_exact_interval',len(r['origin'])==len(r['direction'])==3 and all(math.isfinite(v) for v in r['origin']+r['direction']) and math.isfinite(r['length']) and r['length']>0 and abs(math.sqrt(math.fsum(v*v for v in r['direction']))-r['length'])<=2e-6*max(1,r['length']))
   check(prefix+'_receiver_point_bias_only',math.dist(r['origin'],ref['position_oracle']['position'])<.05)
   expected_types={0,1} if ref['case']['lamp']=='SUN' else {20} if ref['case']['lamp']=='AREA' else {10,11}
   explicit_lamp=r['native_light_type'] in expected_types and r['domain_flags']==(1 if ref['case']['lamp']=='SUN' else 0)
   # Original EV still calls shadow evaluation for its native dormant world-sun
   # entry (zero color), even when this fixture has no World. Keep those rays,
   # prove zero contribution, and do not infer a source identity from type alone.
   dormant_native_world=r['native_light_type'] in {0,1} and r['domain_flags']==1 and r['native_light_color_magnitude']==0
   check(prefix+'_native_light_domain',explicit_lamp or dormant_native_world)
   check(prefix+'_nonzero_light_not_misclassified_as_dormant',r['native_light_color_magnitude']==0 or explicit_lamp)
   if r['native_light_type']==20:
    # The original punctual generator clips by radial distance to the source,
    # NOT a fixed world-Z near plane. Extrapolate its sampled direction to the
    # actual shape plane, then independently verify the original clip formula.
    check(prefix+'_original_area_direction_towards_shape',r['direction'][2]>0)
    to_plane=(5-r['origin'][2])/r['direction'][2]
    shape=[p+to_plane*d for p,d in zip(r['origin'],r['direction'])]
    check(prefix+'_original_area_shape_near_clipped_endpoint',abs(shape[0])<=.251 and abs(shape[1])<=.251 and abs(shape[2]-5)<=2e-6 and to_plane>=1-2e-6)
    source_distance=math.dist(r['origin'],(0,0,5))
    unclipped=math.dist(r['origin'],shape)
    clip_distance=max(0,source_distance-r['native_clip_near'])
    expected_length=unclipped*min(1,1e-6+clip_distance/unclipped)
    check(prefix+'_original_radial_near_clip_formula',abs(r['length']-expected_length)<=2e-6*max(1,expected_length))
 check('all_15_cases_real_backpressure',replay_cases==len(f.CASES)==15)
 # Actual GPU source attribution stresses: same colour/pose/data must not merge.
 scene,receiver,lamp=f.build(f.CASES[0],Capture.bl_idname)
 ray=dict(**refs['cases'][0]['query_ray'],kind=0,receiver=1,domain=1,depth=0,lighting_owner=1,lighting_sample=7,lighting_shadow_capture=True,lighting_shadow_capacity=1)
 one=capture('single_source_identity',[ray])[0]
 twin=bpy.data.objects.new('IdenticalPhysicalLamp',lamp.data);scene.collection.objects.link(twin);twin.matrix_world=lamp.matrix_world.copy()
 two=capture('identical_pose_colour_shared_data_distinct_UIDs',[ray])[0]
 check('identical_sources_real_forward',two['status']=='EvaluatedEeveeGPU')
 actual=[s for s in two['native_light_sources'] if s['source_kind']=='OBJECT']
 check('identical_sources_not_merged_or_colour_matched',len(actual)==2 and {s['object_id'] for s in actual}=={str(lamp.session_uid),str(twin.session_uid)} and {s['light_data_id'] for s in actual}=={str(lamp.data.session_uid)} and len({s['source_id'] for s in actual})==2)
 check('identical_source_contributions_not_deduplicated',all(abs(x-2*y)<=2e-6*max(1,abs(2*y)) for x,y in zip(two['radiance'],one['radiance'])))
 locals_sorted=sorted(actual,key=lambda s:s['native_culled_light_index'])
 check('actual_GPU_equal_Z_append_tie_preserved',len({s['native_sort_distance'] for s in actual})==1 and [s['native_select_index'] for s in locals_sorted]==sorted(s['native_select_index'] for s in actual))
 twin.location.z+=1
 moved=capture('actual_GPU_source_sort_after_motion',[ray])[0]
 moved_sources=[s for s in moved['native_light_sources'] if s['source_kind']=='OBJECT']
 check('source_ID_stable_not_transform_hash', {s['object_id']:s['source_id'] for s in moved_sources}=={s['object_id']:s['source_id'] for s in actual})
 check('actual_GPU_Z_order_not_scene_object_iteration', [s['native_sort_distance'] for s in sorted(moved_sources,key=lambda s:s['native_culled_light_index'])]==sorted(s['native_sort_distance'] for s in moved_sources))
 lamp.data.energy=0
 off=capture('zero_power_sources_not_fake_visible',[ray])[0]
 check('native_zero_power_cull_not_silent_source_replacement',off['status']=='EvaluatedEeveeGPU' and all(s['source_kind']!='OBJECT' for s in off['native_light_sources']))
 # Two real collection instances with the same original lamp/data, distinct parent/pid.
 scene,receiver,lamp=f.build(f.CASES[0],Capture.bl_idname)
 collection=bpy.data.collections.new('RealLampPrototype')
 scene.collection.objects.unlink(lamp);collection.objects.link(lamp)
 parents=[]
 for name,z in [('RealLightInstanceA',0),('RealLightInstanceB',.5)]:
  parent=bpy.data.objects.new(name,None);scene.collection.objects.link(parent)
  parent.instance_type='COLLECTION';parent.instance_collection=collection;parent.location.z=z;parents.append(parent)
 instanced=capture('actual_collection_light_instances',[ray])[0]
 check('collection_sources_actual_forward',instanced['status']=='EvaluatedEeveeGPU')
 sources=[s for s in instanced['native_light_sources'] if s['source_kind']=='OBJECT']
 check('collection_full_instance_key_not_original_object_only',len(sources)==2 and all(s['is_instance'] and s['object_id']==str(lamp.session_uid) and s['light_data_id']==str(lamp.data.session_uid) and len(s['persistent_id'])==8 for s in sources) and {s['parent_id'] for s in sources}=={str(p.session_uid) for p in parents} and len({s['source_id'] for s in sources})==2)
 oracle=received[-1]['oracle_original_light_instances']
 identity=lambda s:(s['object_id'],s['light_data_id'],s['parent_id'],s['is_instance'],tuple(s['persistent_id']))
 check('collection_key_matches_authoritative_render_depsgraph',{identity(s) for s in sources}=={identity(s) for s in oracle})
 # Native light and shadow membership sets must remain distinct and source-associated.
 scene,receiver,lamp=f.build(f.CASES[0],Capture.bl_idname)
 baseline=capture('unlinked_native_source_sets',[ray])[0]
 receiver_set=bpy.data.collections.new('DeclaredReceiverSet');receiver_set.objects.link(receiver)
 lamp.light_linking.receiver_collection=receiver_set
 linked=capture('real_native_light_linking_set',[ray])[0]
 ls=next(s for s in linked['native_light_sources'] if s['source_kind']=='OBJECT')
 bs=next(s for s in baseline['native_light_sources'] if s['source_kind']=='OBJECT')
 check('actual_receiver_link_set_not_lost',linked['status']=='EvaluatedEeveeGPU' and ls['native_light_link_membership']!=bs['native_light_link_membership'] and ls['source_id']==bs['source_id'])
 blocker_set=bpy.data.collections.new('DeclaredEmptyBlockerSet');lamp.light_linking.blocker_collection=blocker_set
 shadow_linked=capture('real_native_shadow_linking_set',[ray])[0]
 ss=next(s for s in shadow_linked['native_light_sources'] if s['source_kind']=='OBJECT')
 check('empty_blocker_collection_preserves_original_no_partition',shadow_linked['status']=='EvaluatedEeveeGPU' and ss['native_shadow_link_membership']==ls['native_shadow_link_membership'] and ss['native_light_link_membership']==ls['native_light_link_membership'] and ss['source_id']==ls['source_id'])
 blocker_set.objects.link(receiver)
 shadow_linked=capture('real_nonempty_native_shadow_linking_set',[ray])[0]
 ss=next(s for s in shadow_linked['native_light_sources'] if s['source_kind']=='OBJECT')
 check('actual_shadow_set_independent_from_light_set',shadow_linked['status']=='EvaluatedEeveeGPU' and ss['native_shadow_link_membership']!=ls['native_shadow_link_membership'] and ss['native_light_link_membership']==ls['native_light_link_membership'] and ss['source_id']==ls['source_id'])
 scene.camera.location=(100,100,100)
 outside=capture('source_identity_main_camera_offscreen',[ray])[0]
 check('source_identity_not_main_camera_cached',outside['status']=='EvaluatedEeveeGPU' and outside['native_light_sources']==shadow_linked['native_light_sources'] and outside['radiance']==shadow_linked['radiance'])
 scene,receiver,lamp=f.build(f.CASES[0],Capture.bl_idname);ray=dict(**refs['cases'][0]['query_ray'],kind=0,receiver=1,domain=1,depth=0,lighting_owner=1)
 invalid=capture('invalid_capture_options',[dict(ray,lighting_shadow_capture='yes'),dict(ray,lighting_shadow_capacity=1.5),dict(ray,lighting_shadow_capture=True,lighting_shadow_capacity=0),dict(ray,lighting_shadow_capture=True,lighting_owner=0)])
 check('malformed_capture_bool_not_defaulted',invalid[0]['status']=='InvalidQueryInput')
 check('fractional_capacity_not_defaulted',invalid[1]['status']=='InvalidQueryInput')
 check('zero_capacity_not_clamped',invalid[2]['status']=='InvalidNativeShadowCaptureCapacity')
 check('local_query_not_falsely_native_shadow_capture',invalid[3]['status']=='EeveeNativeShadowCaptureRequiresLighting')
 capture('malformed_Film_bool',[ray],film_option='yes',expected_error='InvalidNativeFilmDiagnosticOption')
 report['status']='PASS_NATIVE_EV_SHADOW_SAMPLE_OBSERVATION_NOT_MIXED_ACCEPTANCE'
except Exception:
 report['status']='FAILED';report['traceback']=traceback.format_exc();raise
finally:
 report['pass_count']=sum(c['passed'] for c in report['checks']);(out/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8');print('BLENDERPP_NATIVE_EV_SHADOW_SAMPLES',report['status'],report['pass_count'])
