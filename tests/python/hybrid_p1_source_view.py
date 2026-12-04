"""Actual native camera -> original EV Source screen resources -> same native Film.
EV-only full-prepass components; NOT mixed-CY coverage/Source all32x48/SSS/P1.
"""
import argparse, datetime, hashlib, importlib.util, json, math, sys, traceback, uuid
from pathlib import Path
import bpy, _cycles
from mathutils import Matrix
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root');p.add_argument('--camera-reference',required=True);p.add_argument('--source-reference',required=True);p.add_argument('--camera-sequence',required=True);p.add_argument('--visible-camera-sequence',required=True);p.add_argument('--source-sequence-reference',required=True);p.add_argument('--source-raw-reference',required=True);p.add_argument('--source-geometry-reference',required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
spec=importlib.util.spec_from_file_location('source_view_inputs',Path(__file__).with_name('hybrid_p1_raycast_fixture.py'));f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
reference=json.loads(Path(a.camera_reference).read_text(encoding='utf-8'));assert reference['status']=='PASS_ORIGINAL_CYCLES_CAMERA_REFERENCE' and reference['candidate_used_for_reference'] is False
assert hashlib.sha256(Path(reference['binary']).read_bytes()).hexdigest()==reference['binary_sha256']
report=dict(status='RUNNING',scope='EV-only original full Prepass/true pixel/Source ZERO, original Boolean64 references, Source-lit geometry/forward/NPR+joint shadow components; visible sample0 geometry additionally checked against originalGPU binary32 gold, NOT mixed-CY coverage/all32x48/SSS/full P1',binary=bpy.app.binary_path,binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[])
source_reference=json.loads(Path(a.source_reference).read_text(encoding='utf-8'));assert source_reference['status']=='CAPTURED_INDEPENDENT_SOURCE_AUXILIARY_VIEW_NOT_P1_ACCEPTED' and source_reference['candidate_used_for_reference'] is False
assert hashlib.sha256(Path(source_reference['binary']).read_bytes()).hexdigest()==source_reference['binary_sha256']
assert source_reference['fixture_sha256']==hashlib.sha256(Path(__file__).with_name('hybrid_p1_raycast_fixture.py').read_bytes()).hexdigest()
assert source_reference['camera_reference_sha256']==hashlib.sha256(Path(a.camera_reference).read_bytes()).hexdigest()
source_gold={c['name']:c for c in source_reference['cases']};assert len(source_gold)==28
camera_sequences=[]
for file in (a.camera_sequence,a.visible_camera_sequence):
    seq=json.loads(Path(file).read_text(encoding='utf-8'));assert seq['status']=='CAPTURED_ORIGINAL_COMPLETE_CAMERA64_SEQUENCE_NOT_SOURCE_OR_P1_ACCEPTANCE' and seq['candidate_used_for_reference'] is False and [c['sample'] for c in seq['captures']]==list(range(64)) and seq['samples']==64 and seq['seed']==11
    assert seq['fixture_sha256']==source_reference['fixture_sha256'] and hashlib.sha256(Path(seq['binary']).read_bytes()).hexdigest()==seq['binary_sha256']
    for captured in seq['captures']:
        if 'primary_surface' not in captured:
            # Frozen v1 offscreen sequence: surface identity follows its
            # independently captured exact floor Z, not a candidate default.
            assert seq.get('visible_target',False) is False and abs(captured['position'][2])<=3e-6
            captured['primary_surface']='CallerPlane'
    camera_sequences.append(seq)
sequence_ref=json.loads(Path(a.source_sequence_reference).read_text(encoding='utf-8'));assert sequence_ref['status']=='CAPTURED_INDEPENDENT_SOURCE_ALL64_VIEWS_BOOLEAN_CONTROLS_NOT_P1_ACCEPTED' and sequence_ref['candidate_used_for_reference'] is False and len(sequence_ref['cases'])==256
assert hashlib.sha256(Path(a.camera_sequence).read_bytes()).hexdigest()==sequence_ref['camera_sequence']['sha256']
raw_reference=json.loads(Path(a.source_raw_reference).read_text(encoding='utf-8'));assert raw_reference['status']=='PASS_ORIGINAL_OBSERVATIONAL_GPU_EXACT_SAMPLE_ORACLES_NOT_P1' and raw_reference['candidate_used_for_reference'] is False and all(c['passed'] for c in raw_reference['checks'])
assert raw_reference['sequence_reference_sha256']==hashlib.sha256(Path(a.source_sequence_reference).read_bytes()).hexdigest()
for file,hash_key in (('binary','binary_sha256'),('original_binary','original_binary_sha256'),('capture','capture_sha256'),('log','log_sha256'),('build_config','build_config_sha256'),('instrumented_source','instrumented_source_sha256'),('original_source','original_source_sha256')):
    assert hashlib.sha256(Path(raw_reference[file]).read_bytes()).hexdigest()==raw_reference[hash_key]
raw_gold={c['name']:c for c in raw_reference['cases']};assert sorted(c['sample'] for c in raw_gold.values())==[13,18,30,34,41,59]
sequence_gold={c['name']:c for c in sequence_ref['cases']};report['pending_oracles']=[];report['exact_original_gpu_reference']=dict(path=str(Path(a.source_raw_reference).resolve()),sha256=hashlib.sha256(Path(a.source_raw_reference).read_bytes()).hexdigest(),renderer=raw_reference['binary'],renderer_sha256=raw_reference['binary_sha256'],cases=6,unmodified_algorithm_readback_only=True,candidate_used_for_reference=False)

geometry_reference=json.loads(Path(a.source_geometry_reference).read_text(encoding='utf-8'));assert geometry_reference['status']=='PASS_ORIGINAL_OBSERVATIONAL_GPU_BINARY32_GEOMETRY_NOT_P1' and geometry_reference['candidate_used_for_reference'] is False and all(c['passed'] for c in geometry_reference['checks'])
for file,hash_key in (('binary','binary_sha256'),('original_binary','original_binary_sha256'),('capture','capture_sha256'),('log','log_sha256'),('build_config','build_config_sha256'),('instrumented_source','instrumented_source_sha256'),('original_source','original_source_sha256')):assert hashlib.sha256(Path(geometry_reference[file]).read_bytes()).hexdigest()==geometry_reference[hash_key]
geometry_gold={c['output']:c for c in geometry_reference['geometry_values']};assert set(geometry_gold)=={'Hit Distance','Hit Position','Hit Normal'} and all(c['visible'] and c['sample']==0 for c in geometry_gold.values())
report['exact_original_geometry_reference']=dict(path=str(Path(a.source_geometry_reference).resolve()),sha256=hashlib.sha256(Path(a.source_geometry_reference).read_bytes()).hexdigest(),cases=3,semantic='Original GPU binary32 outputs, not FP16Filmmean; controlled visible sample0 only')
received=[];requests=[(8,8,0)];lighting=0;unlit_values={};source_coverage=1


class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_SOURCE_VIEW';bl_label='Original Source owned full prepass';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(dict(mode=dg.mode,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),requests,0,2,lighting,None,source_coverage)))
        except Exception as exc:received.append(dict(error=str(exc),traceback=traceback.format_exc()))
class MissingSourceResources(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_SOURCE_NO_RESOURCES';bl_label='Source missing resources rejection';bl_use_shading_nodes=True
    def render(self,dg):
        request=dict(origin=[reference['position'][0],reference['position'][1],2],direction=[0,0,-1],kind=1,receiver=2,depth=0)
        try:received.append(dict(bare_source=json.loads(dg.debug_hybrid_eevee_queries(json.dumps(dict(rays=[request]))))))
        except Exception as exc:received.append(dict(error=str(exc),traceback=traceback.format_exc()))
def check(name,value):
    report['checks'].append(dict(name=name,passed=bool(value)))
    if not value:raise AssertionError(name)
def near(actual,expected):return len(actual)==len(expected) and all(math.isfinite(x) and abs(x-y)<=3e-6 for x,y in zip(actual,expected))
def capture(name,complete=True):
    n=len(received);bpy.ops.render.render();check(name+'_one_actual_callback',len(received)==n+1);data=received[-1]
    output=root/(name+'.json');output.write_text(json.dumps(data,indent=2),encoding='utf-8');report['captures'].append(dict(path=str(output),sha256=hashlib.sha256(output.read_bytes()).hexdigest()))
    check(name+'_no_exception','error' not in data);check(name+'_actual_RENDER',data['mode']=='RENDER');check(name+'_all_paths_returned',len(data['results'])==len(requests))
    if complete:check(name+'_native_complete',all(r['status']=='CompleteNativePath' for r in data['results']))
    return data['results']
def build(visible):
    scene,caller,target,material,emission=f.build(False,'EEVEE',seed=11,samples=64,resolution=16);scene.render.engine=Capture.bl_idname;material.hybrid_node_semantics='SOURCE_COMPATIBLE'
    if visible:target.matrix_world=Matrix.Translation((.4,0,1))@Matrix.Diagonal((.2,.2,1,1))@Matrix.Translation((-3,0,-1))
    return scene,caller,target,material,emission

def source_hit_checks(tag,event,check):
    if not event['source_view_ready']:return
    check(tag+'_actual_R32G32_primitive_attachment_and1280_uuid_keys',event['source_view_primitive_id_bits']==32 and event['source_uuid_keys_validated']==1280 and event['source_view_primitive_readback_texels']==event['source_view_extent'][0]*event['source_view_extent'][1])
    objects={b['resource_index']:b for b in event['source_view_object_bindings']}
    mapping={(b['resource_index'],b['material_slot']+1,b['batch_primitive']+1):b for b in event['source_view_primitive_bindings']}
    observed={tuple(k) for k in event['source_view_observed_primitive_keys']}
    check(tag+'_every_GPU_covered_primitive_exactly_authorized',bool(observed) and all(k==(0,0,0) or k in mapping for k in observed))
    nodes=[n for n in event['node_queries'] if n['operation']==4]
    check(tag+'_each_original_Source_node_readonly_actual_executor',nodes and all(n['status']=='CompleteOriginalSourceNodeObservation' and n['actual_executor']=='ORIGINAL_GPU_SOURCE_SCREEN_HIT_IDENTITY' and not n['found'] for n in nodes))
    for i,n in enumerate(nodes):
        key=tuple(n['source_identity']);texel=tuple(n['source_texel'])
        valid=texel[2:]==tuple(event['source_view_extent'])
        if n['is_hit']:
            b=mapping.get(key[:3]);valid=valid and b is not None and key[3]==1 and key[:3] in observed and 0<=texel[0]<texel[2] and 0<=texel[1]<texel[3]
            valid=valid and n['target_instance']==b['instance_id'] and n['target_primitive']==b['primitive_id'] and n['target_material']==b['material_id'] and n['target_backend']==b['backend']
        else:valid=valid and key==(0,0,0,0) and texel[:2]==(0,0) and not any(n[k] for k in ('target_instance','target_primitive','target_material','target_backend','self_hit'))
        check(tag+'_Source_node'+str(i)+'_GPU_texel_full_primitive_identity',valid)

def validate(tag,result,material,expected=None,position_reference=None):
    events=[e for e in result['events'] if e['backend']==1 and not e['shadow_event']];check(tag+'_one_original_EV_source_graph',len(events)==1);event=events[0]
    check(tag+'_owned_full_source_prepass_not_primary_cache',event['source_view_ready'] and tuple(event['source_view_extent'])==(16,16) and tuple(event['source_view_pixel'])==tuple(result['pixel'][:2]) and event['source_view_resource_id']>0 and event['source_view_instances']==2)
    source_hit_checks(tag,event,check)
    check(tag+'_source_profile_and_no_native_world_node_calls',event['node_semantics']==0 and event['node_query_prefix_replayed'] and not any(q['operation'] in (1,2) for q in event['node_queries']))
    check(tag+'_native_camera_from_independent_reference',near(event['position'],position_reference if position_reference is not None else reference['position']))
    check(tag+'_original_state_untouched_and_resume_once',event['native_state_untouched'] and event['resumed_once'])
    if expected is not None:check(tag+'_original_Source_output',near(event['radiance'],expected))
    check(tag+'_same_native_Film_only',near(result['combined'][:3],tuple(c*t for c,t in zip(event['radiance'],event['throughput']))))
    return event
def validate_original_geometry(tag,event,output):
    original=geometry_gold[output];parts=[c for c in geometry_reference['cases'] if c['output']==output]
    check(tag+'_all_five_original_geometry_parts_and_samples_kept',len(parts)==5 and {c['field'] for c in parts}=={'BASE_HI','BASE_LO','MID','LOW_HI','LOW_LO'} and all(c['render_samples']==64 and c['full_Film_unchanged'] and [r['sample'] for r in c['all_original_samples']]==list(range(64)) for c in parts))
    actual=event['radiance'] if output=='Hit Distance' else tuple((v-.5)*10 for v in event['radiance'])
    check(tag+'_independent_original_GPU_binary32_geometry_3e6',near(actual,original['value']))
try:
    bpy.utils.register_class(Capture);bpy.utils.register_class(MissingSourceResources)
    check('independent_original_full28_view_references',len(source_gold)==28 and all(c['extent']==[16,16] and c['pixel']==[8,8] and c['samples']==64 and c['filter_size']==0 for c in source_gold.values()))
    report['source_reference']=dict(path=str(Path(a.source_reference).resolve()),sha256=hashlib.sha256(Path(a.source_reference).read_bytes()).hexdigest(),cases=28,candidate_used_for_reference=False)
    attrs=['Scalar','Vector','Color','Color Alpha','Byte','Byte Alpha','UV','Missing','Missing Alpha']
    for visible in (False,True):
        for output in ('Is Hit','Self Hit','Hit Distance','Hit Position','Hit Normal',*attrs):
            scene,caller,target,material,emission=build(visible);node=f.attach_original_node(material,emission,output,direction=(.4,0,1) if visible else (3,0,1))
            tag=str(visible)+'_'+output.replace(' ','_');result=capture(tag)[0]
            expected=None
            if output in attrs or output=='Self Hit':expected=(0,0,0)
            elif output=='Is Hit':expected=(1,1,1) if visible else (0,0,0)
            elif not visible:expected=(5,5,5) if output=='Hit Distance' else (.5,.5,.5)
            if expected is not None:check(tag+'_independent_original_unchanged_expectation',near(source_gold[tag]['rgba'][:3],expected))
            event=validate(tag,result,material,expected);unlit_values[tag]=event['radiance']
            if visible and output in geometry_gold:validate_original_geometry(tag,event,output)
            if visible and output=='Hit Distance':check(tag+'_finite_positive_source_distance',all(v>0 and math.isfinite(v) for v in event['radiance']))
            check(tag+'_original_user_nodes_preserved',node in list(material.node_tree.nodes) and len(node.sample_attribute_items)==6)
    # Keep the original 28 single-sample checks; add the full original 64 RNG
    # sequence, with independent original position/primary-surface for every
    # sample. Nonextremal original EV means are NEVER rounded into sample gold;
    # the final gate stays failed until every exact per-sample oracle closes.
    for visible in (False,True):
        for output in ('Is Hit','Self Hit'):
            scene,caller,target,material,emission=build(visible);f.attach_original_node(material,emission,output,direction=(.4,0,1) if visible else (3,0,1))
            requests[:]=[(8,8,i) for i in range(64)];tag='full64_'+str(visible)+'_'+output.replace(' ','_');results=capture(tag)
            for i,result in enumerate(results):
                original_camera=camera_sequences[int(visible)]['captures'][i];sample_tag=tag+'_sample'+str(i)
                check(sample_tag+'_sample_identity_preserved',tuple(result['pixel'])==(8,8,i))
                if original_camera['primary_surface']=='RemoteTarget':
                    events=[e for e in result['events'] if e['backend']==1 and not e['shadow_event']];check(sample_tag+'_original_primary_target_not_deleted',len(events)==1)
                    event=events[0];check(sample_tag+'_original_primary_target_material',event['material_id']==target.data.materials[0].session_uid)
                    check(sample_tag+'_original_primary_target_position',near(event['position'],original_camera['position']))
                    check(sample_tag+'_actual_original_target_graph_and_nativeFilm',not event['source_view_ready'] and event['native_state_untouched'] and event['resumed_once'] and not event['node_queries'] and near(event['radiance'],(.1,.2,.3)) and near(result['combined'][:3],(.1,.2,.3)))
                else:
                    original=sequence_gold['sample%02d_'%i+str(visible)+'_'+output.replace(' ','_')]
                    expected=tuple(original['rgba'][:3]) if original['Boolean_extremal_certified'] else None
                    if expected is None and original['name'] in raw_gold:
                        exact=raw_gold[original['name']];check(sample_tag+'_independent_readonly_original_GPU_sample_oracle',exact['sample']==i and exact['render_samples']==64 and exact['original_blend_sha256']==original['blend_sha256'] and exact['full_Film_unchanged'] and [q['sample'] for q in exact['all_original_samples']]==list(range(64)) and exact['raw_GPU_rgba']==exact['all_original_samples'][i]['rgba'])
                        expected=tuple(exact['raw_GPU_rgba'][:3]);check(sample_tag+'_original_GPU_exact_Boolean_not_mean_fit',expected in ((0,0,0),(1,1,1)))

                    event=validate(sample_tag,result,material,expected,original_camera['position'])
                    check(sample_tag+'_native_original_Boolean_type',all(v in (0.0,1.0) for v in event['radiance']) and event['radiance'][0]==event['radiance'][1]==event['radiance'][2])
                    if expected is None:
                        report['pending_oracles'].append(dict(name=sample_tag,native_sample=i,original_RGBA=original['rgba'],candidate_RGBA=event['radiance'],status='NOT_ACCEPTED_EXACT_ORIGINAL_GPU_SAMPLE_ORACLE_REQUIRED_NOT_ROUNDED_OR_FITTED'))

            check(tag+'_original_configuration_preserved',scene.cycles.samples==64 and scene.eevee.taa_render_samples==64 and len(results)==64)
    requests[:]=[(8,8,0)];lighting=1
    # Pure emission must give the identical Source geometry/attributes with
    # original forward resources enabled. This is a metamorphic variant check,
    # not independent numerical geometry/quality acceptance.
    for visible in (False,True):
        for output in ('Is Hit','Self Hit','Hit Distance','Hit Position','Hit Normal',*attrs):
            scene,caller,target,material,emission=build(visible);f.attach_original_node(material,emission,output,direction=(.4,0,1) if visible else (3,0,1))
            base=str(visible)+'_'+output.replace(' ','_');tag='source_lit_'+base;event=validate(tag,capture(tag)[0],material,unlit_values[base])
            check(tag+'_original_source_lit_native_resume',event['status']=='EeveeGPURadianceResumedNativePath')
            if visible and output in geometry_gold:validate_original_geometry(tag,event,output)
    # Actual original Shader-to-RGB and joint native shadow work coexist with
    # Source screen raycast; no original Raycast->native world node service.
    scene,caller,target,material,emission=build(True);node=f.attach_original_node(material,emission,'Is Hit',direction=(.4,0,1))
    nodes=material.node_tree.nodes;links=material.node_tree.links;diff=nodes.new('ShaderNodeBsdfDiffuse');diff.inputs['Color'].default_value=(.7,.3,.2,1)
    rgb=nodes.new('ShaderNodeShaderToRGB');links.new(diff.outputs[0],rgb.inputs[0]);multiply=nodes.new('ShaderNodeVectorMath');multiply.operation='MULTIPLY';links.new(rgb.outputs['Color'],multiply.inputs[0]);links.new(node.outputs['Is Hit'],multiply.inputs[1]);links.new(multiply.outputs[0],emission.inputs['Color'])
    lamp=bpy.data.objects.new('SourceNPRPoint',bpy.data.lights.new('SourceNPRPoint','POINT'));lamp.location=(0,0,5);lamp.data.energy=1000;scene.collection.objects.link(lamp)
    actual=validate('source_screen_with_original_NPR_shadow',capture('source_screen_with_original_NPR_shadow')[0],material)
    check('source_NPR_real_forward_joint_samples_positive',actual['joint_samples'] and any(q['operation']==3 for q in actual['node_queries']) and all(math.isfinite(v) and v>0 for v in actual['radiance']))
    for link in list(multiply.inputs[1].links):links.remove(link)
    multiply.inputs[1].default_value=(1,1,1);control=capture('same_original_NPR_without_Raycast_control')[0];ce=next(e for e in control['events'] if e['backend']==1 and not e['shadow_event'])
    check('source_NPR_control_actual_EV_no_world_node_substitute',ce['status']=='EeveeGPURadianceResumedNativePath' and ce['native_state_untouched'] and ce['resumed_once'] and not any(q['operation'] in (1,2) for q in ce['node_queries']))
    check('source_NPR_Screen_IsHit1_metamorphic_native_radiance',near(actual['radiance'],ce['radiance']))
    check('source_NPR_original_user_nodes_kept',node in list(nodes) and rgb in list(nodes) and len(node.sample_attribute_items)==6)
    lighting=0
    # Same original graph switches Source/Enhanced without permanent ZERO rewrite.
    scene,caller,target,material,emission=build(False);node=f.attach_original_node(material,emission,'Missing Alpha')
    first=validate('source_before_toggle',capture('source_before_toggle')[0],material,(0,0,0))
    material.hybrid_node_semantics='ENHANCED';enhanced=capture('same_graph_enhanced_native_alpha')[0];ee=next(e for e in enhanced['events'] if e['backend']==1 and not e['shadow_event'])
    check('same_graph_real_enhanced_world_value_not_ZERO',ee['node_queries'] and near(ee['radiance'],(1,1,1)))
    material.hybrid_node_semantics='SOURCE_COMPATIBLE';validate('source_after_toggle',capture('source_after_toggle')[0],material,(0,0,0))
    # Preserve missing native coverage as an injected resource negative. With
    # actual service bound, the full view must execute CY and recover normally.
    target.data.materials[0].hybrid_backend='CYCLES';source_coverage=0
    invalid=capture('mixed_CY_coverage_still_required',False)[0]
    check('mixed_source_no_silent_alternate_EV_or_missing_geometry',invalid['status']=='EeveeSourceViewNativeCyclesCoverageUnavailable' and near(invalid['combined'][:3],(0,0,0)) and not any(e['resumed_once'] for e in invalid['events'] if not e['shadow_event']))
    source_coverage=1
    supported=validate('mixed_Source_original_CY_service_bound',capture('mixed_Source_original_CY_service_bound')[0],material,(0,0,0))
    check('mixed_Source_native_view_includes_all_CY_primitives',supported['source_cycles_primitives']==2)
    target.data.materials[0].hybrid_backend='EEVEE';validate('fresh_Source_after_rejection',capture('fresh_Source_after_rejection')[0],material,(0,0,0))
    # The old missing-resource failure remains a real negative, not deleted.
    scene.render.engine=MissingSourceResources.bl_idname;n=len(received);bpy.ops.render.render()
    (root/'missing_Source_callback.json').write_text(json.dumps(dict(engine=scene.render.engine,new_callbacks=received[n:]),indent=2),encoding='utf-8')
    check('missing_source_resources_actual_callback',len(received)==n+1 and 'bare_source' in received[-1])
    bare=received[-1]['bare_source'];(root/'missing_Source_resources.json').write_text(json.dumps(bare,indent=2),encoding='utf-8')
    check('missing_source_resources_explicit_no_black_success',bare['ok'] and bare['results'][0]['status']=='EeveeLightingOrNonlocalServiceUnavailable')
    scene.render.engine=Capture.bl_idname;validate('Source_after_missing_resource_rejection',capture('Source_after_missing_resource_rejection')[0],material,(0,0,0))
    check('all_original64_Boolean_oracles_closed_no_subset_acceptance',not report['pending_oracles'])
    report['status']='PASS_ORIGINAL_EV_FULL_SOURCE_PREPASS_COMPONENTS_NOT_MIXED_CY_OR_FULL_P1'
except Exception:
    report['status']='FAILED';report['traceback']=traceback.format_exc();raise
finally:
    report['script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();report['pass_count']=sum(c['passed'] for c in report['checks']);(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print('BLENDERPP_SOURCE_VIEW_COMPONENT_RESULT',report['status'],report['pass_count'])
