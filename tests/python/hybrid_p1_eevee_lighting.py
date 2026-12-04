"""Original EV forward-lighting point queries against independent stock captures.
No full P1 matrix, native CY secondary path or mixed receiver support is claimed.
"""
import argparse, datetime, hashlib, importlib.util, json, math, sys, traceback, uuid
from pathlib import Path
import bpy
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True)
g.add_argument('--out');g.add_argument('--out-root');p.add_argument('--references',required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
out=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8])
out.mkdir(parents=True,exist_ok=False)
fixture_path=Path(__file__).with_name('hybrid_p1_lighting_fixture.py')
spec=importlib.util.spec_from_file_location('fixture',fixture_path);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
refs_path=Path(a.references).resolve()/'references.json';refs=json.loads(refs_path.read_text(encoding='utf-8'))
report=dict(status='RUNNING',scope='Original native EV forward resource/Shader to RGB point subchecks vs stock FP16 intermediate, raw FP32 preserved; not full P1',
            binary=bpy.app.binary_path,binary_sha256=sha(bpy.app.binary_path),fixture_sha256=sha(fixture_path),
            references=str(refs_path),reference_manifest_sha256=sha(refs_path),checks=[],captures=[])
requests=[];responses=[];film_diagnostic_requested=False
def check(name,value):
    report['checks'].append(dict(name=name,passed=bool(value)))
    if not value:raise AssertionError(name)
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_EEVEE_LIGHTING';bl_label='Blender++ independent original EV lighting query'
    bl_use_shading_nodes=True
    def render(self,depsgraph):
        try:responses.append(json.loads(depsgraph.debug_hybrid_eevee_queries(json.dumps(dict(rays=requests,native_film_diagnostic=film_diagnostic_requested)))))
        except Exception as e:responses.append(dict(error=str(e),traceback=traceback.format_exc()))
def capture(name,rays,film_diagnostic=False,expected_batch_errors=None):
    global film_diagnostic_requested
    film_diagnostic_requested=film_diagnostic
    requests[:]=rays;before=len(responses);bpy.ops.render.render();check(name+'_callback',len(responses)==before+1)
    data=responses[-1];path=out/(name+'.json');path.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
    report['captures'].append(dict(name=name,path=str(path),sha256=sha(path)))
    check(name+'_no_exception','error' not in data);check(name+'_render_context',data.get('mode')=='RENDER')
    if expected_batch_errors is not None:
        check(name+'_batch_rejected',data.get('ok') is False)
        check(name+'_exact_batch_error',data.get('errors')==expected_batch_errors)
        check(name+'_no_shader_substitution',data.get('results')==[])
    else:
        check(name+'_batch_ok',data.get('ok'));check(name+'_count',len(data.get('results',[]))==len(rays))
    return data
try:
    check('native_query_api','debug_hybrid_eevee_queries' in bpy.types.Depsgraph.bl_rna.functions)
    check('independent_binary',refs['binary_sha256']!=report['binary_sha256'])
    check('stock_binary_unmodified_hash',sha(refs['binary'])==refs['binary_sha256'])
    check('same_frozen_fixture',refs['fixture_sha256']==report['fixture_sha256'])
    check('same_frozen_point_tolerance',refs['relative_tolerance']==f.RELATIVE_TOLERANCE)
    check('all_required_independent_cases',[r['case'] for r in refs['cases']]==f.CASES)
    bpy.ops.wm.read_factory_settings(use_empty=True);bpy.utils.register_class(Capture)
    for ref in refs['cases']:
        case=ref['case'];name=case['name'];check(name+'_reference_exr_hash',sha(ref['exr'])==ref['exr_sha256'])
        check(name+'_reference_blend_hash',sha(ref['blend'])==ref['blend_sha256'])
        scene,receiver,lamp=f.build(case,Capture.bl_idname);before=f.settings(scene)
        check(name+'_identical_point_settings',before==ref['settings'])
        origin=list(scene.camera.location);scene.view_layers[0].update()
        analytic_ray=f.pixel_ray(scene)
        check(name+'_independent_reference_camera_unchanged',analytic_ray==ref['analytic_camera_ray'])
        oracle=ref['position_oracle']
        check(name+'_position_not_cached_radiance',oracle.get('semantic')=='ORIGINAL_GPU_SHADING_POSITION_BINARY32_NOT_RADIANCE')
        check(name+'_position_encoding_complete',set(oracle['captures'])=={'BASE_HI','BASE_LO','MID','LOW_HI','LOW_LO'})
        for field,capture_record in oracle['captures'].items():
            check(name+'_position_'+field+'_original_exr_hash',sha(capture_record['exr'])==capture_record['sha256'])
        point=oracle['position']
        check(name+'_reference_position_on_receiver',len(point)==3 and point[2]==0 and all(math.isfinite(v) and -4<=v<=4 for v in point[:2]))
        actual_ray=dict(analytic_ray)
        actual_ray['direction']=[p-o for p,o in zip(point,actual_ray['origin'])]
        check(name+'_same_original_gpu_shading_point',actual_ray==ref['query_ray'])
        base=dict(**actual_ray,kind=0,receiver=1,domain=1,depth=0,lighting_owner=1)
        samples=[dict(base,lighting_sample=s) for s in range(f.SAMPLES)]
        data=capture(name,samples,film_diagnostic=True);values=data['results']
        check(name+'_all_real_native_forward',all(r.get('status')=='EvaluatedEeveeGPU' and r.get('actual_executor')=='EEVEE_GPU_NATIVE_FORWARD_LIGHTING' for r in values))
        check(name+'_each_original_sample',all(r.get('lighting_owner')==1 and r.get('lighting_sample')==s for s,r in enumerate(values)))
        check(name+'_native_query_pixel_identity',all(r.get('lighting_width')==actual_ray['lighting_width'] and r.get('lighting_height')==actual_ray['lighting_height'] and r.get('lighting_pixel_x')==actual_ray['lighting_pixel_x'] and r.get('lighting_pixel_y')==actual_ray['lighting_pixel_y'] for r in values))
        check(name+'_all_finite',all(len(r.get('radiance',[]))==3 and all(math.isfinite(v) for v in r['radiance']) for r in values))
        mean=[math.fsum(r['radiance'][i] for r in values)/f.SAMPLES for i in range(3)]
        expected=ref['rgba'][:3]
        # Read the real native GPU forward attachment, not a CPU-fitted rounding
        # model. Raw FP32 transport remains independently captured and unchanged.
        check(name+'_original_forward_attachment_format',all(r.get('native_forward_storage_format')=='RenderBuffers::color_format=SFLOAT_16_16_16_16' for r in values))
        stored=[math.fsum(r['native_forward_storage_radiance'][i] for r in values)/f.SAMPLES for i in range(3)]
        # Original Combined EXR includes original Film history/luma/FP16 storage.
        # Compare at that same stage, not a simple average of pre-Film attachments.
        film=data.get('native_film_diagnostic',{})
        check(name+'_original_GPU_Film_executor',film.get('status')=='EvaluatedOriginalEeveeGPUFilmDiagnostic')
        check(name+'_Film_diagnostic_not_transport',film.get('semantic')=='DIAGNOSTIC_ORIGINAL_GPU_FILM_NOT_TRANSPORT')
        check(name+'_Film_complete_original_sample_sequence',film.get('sample_count')==f.SAMPLES)
        resolved=film.get('rgba',[])
        check(name+'_Film_original_opaque_alpha',len(resolved)==4 and resolved[3]==1)
        error=[abs(x-y) for x,y in zip(resolved[:3],expected)]
        report['captures'][-1].update(raw_fp32_mean=mean,native_fp16_storage=stored,native_GPU_Film=resolved,reference_radiance=expected,max_abs=max(error))
        check(name+'_original_EV_point_reference',all(e<=f.RELATIVE_TOLERANCE*max(1,abs(v)) for e,v in zip(error,expected)))
        if name=='SUN_DIFFUSE_CLEAR':
            analytic=[.3*1.5/math.pi,.6*.8*1.5/math.pi,.9*.6*1.5/math.pi]
            check(name+'_raw_FP32_Lambert_oracle',all(abs(x-y)<=f.RELATIVE_TOLERANCE for x,y in zip(mean,analytic)))
        check(name+'_no_sampling_resolution_filter_change',f.settings(scene)==before)
        scene.camera.location=(100,100,100)  # Target is genuinely outside the main camera view.
        offscreen=capture(name+'_offscreen',[dict(base,lighting_sample=0)])['results'][0]
        check(name+'_independent_query_view',offscreen.get('status')=='EvaluatedEeveeGPU' and all(abs(x-y)<=2e-6*max(1,abs(y)) for x,y in zip(offscreen.get('radiance',[]),values[0]['radiance'])))
        scene.camera.location=origin
    # Same lighting samples, no arbitrary candidate-supplied radiance or fitted Film.
    for suffix,rays in (
        ('incomplete',samples[:-1]),
        ('reordered',list(reversed(samples))),
        ('duplicate',[samples[0]]*f.SAMPLES),
        ('mixed_pixel',[dict(r,lighting_pixel_x=7) if i==1 else r for i,r in enumerate(samples)])):
        invalid_film=capture('invalid_native_Film_'+suffix,rays,film_diagnostic=True)
        check('native_Film_'+suffix+'_not_accepted',invalid_film.get('native_film_diagnostic',{}).get('status') in {'InvalidNativeFilmDiagnosticBatch','NativeFilmDiagnosticRequiresCompleteOriginalSampleSequence'} and 'rgba' not in invalid_film['native_film_diagnostic'])
    scene,receiver,lamp=f.build(f.CASES[1],Capture.bl_idname)
    base=dict(origin=[0,0,5],direction=[0,0,-1],kind=0,receiver=1,domain=1,depth=0,lighting_owner=1,lighting_pixel_spread=.045)
    invalid=capture('invalid_lighting_context',[dict(base,lighting_sample=f.SAMPLES),dict(base,lighting_owner=2),dict(base,lighting_sample=-1),dict(base,domain=2),dict(base,lighting_width=0),dict(base,lighting_width=16,lighting_height=16,lighting_pixel_x=16),dict(base,lighting_width=1.5)])
    check('sample_not_silently_clamped',invalid['results'][0]['status']=='InvalidEeveeLightingSample')
    check('invalid_owner_not_defaulted',invalid['results'][1]['status']=='InvalidQueryInput')
    check('invalid_negative_sample_not_defaulted',invalid['results'][2]['status']=='InvalidQueryInput')
    check('lighting_pipeline_not_claimed_as_original_shadow_shader',invalid['results'][3]['status']=='EeveeLightingQueryDomainUnavailable')
    check('invalid_view_extent_not_defaulted',invalid['results'][4]['status']=='InvalidEeveeQueryScreenContext')
    check('outside_pixel_not_clamped',invalid['results'][5]['status']=='InvalidEeveeQueryScreenContext')
    check('fractional_extent_not_defaulted',invalid['results'][6]['status']=='InvalidQueryInput')
    receiver.data.materials[0].hybrid_backend='CYCLES'
    capture('missing_CY_output_not_EV_fallback',[base],expected_batch_errors=['NativeEVReceiver: MaterialOutput: MissingOutput'])
    # A no-CY-as-EV adapter control must have a valid original CY output;
    # otherwise the common-scene MissingOutput guard fires before the adapter.
    cy_output=receiver.data.materials[0].node_tree.nodes.new('ShaderNodeOutputMaterial');cy_output.target='CYCLES'
    cy_shader=receiver.data.materials[0].node_tree.nodes.new('ShaderNodeEmission')
    cy_shader.inputs['Color'].default_value=(9,0,9,1)
    receiver.data.materials[0].node_tree.links.new(cy_shader.outputs[0],cy_output.inputs['Surface'])
    refused=capture('no_CY_graph_as_EV',[base])['results'][0]
    check('actual_CY_not_translated',refused['status']=='NotEeveeMaterial' and 'radiance' not in refused)
    receiver.data.materials[0].hybrid_backend='EEVEE'
    bpy.ops.mesh.primitive_plane_add(size=1,location=(0,0,2));blocker=bpy.context.object
    blocker.data.materials.append(f.material('CYRequiresOriginalShadow','OPAQUE'));blocker.data.materials[0].hybrid_backend='CYCLES'
    blocker_output=blocker.data.materials[0].node_tree.nodes.new('ShaderNodeOutputMaterial');blocker_output.target='CYCLES'
    blocker_shader=blocker.data.materials[0].node_tree.nodes.new('ShaderNodeBsdfDiffuse')
    blocker.data.materials[0].node_tree.links.new(blocker_shader.outputs[0],blocker_output.inputs['Surface'])
    direct_cy=capture('mixed_direct_CY_hit_not_EV',[base])['results'][0]
    check('mixed_direct_CY_not_evaluated_as_EV',direct_cy['status']=='NotEeveeMaterial' and direct_cy['backend']==2 and 'radiance' not in direct_cy)
    # Look obliquely at the actual EV receiver. The CY blocker still intersects
    # its light segment, not the camera segment. Do not relabel a CY camera hit
    # as the EV-receiver/mixed-resource capability check.
    mixed_ray=dict(base);mixed_ray.update(f.pixel_ray(scene))
    mixed=capture('mixed_resources_not_fake_supported',[mixed_ray])['results'][0]
    check('mixed_guard_actual_EV_receiver',mixed.get('backend')==1 and mixed.get('material_id')==str(receiver.data.materials[0].session_uid))
    check('mixed_shadow_service_not_substituted',mixed['status']=='EeveeQueryMixedLightingServiceUnavailable' and 'radiance' not in mixed)
    bpy.data.objects.remove(blocker,do_unlink=True)
    scene,receiver,lamp=f.build(next(c for c in f.CASES if c['name']=='SUN_NPR_CLEAR'),Capture.bl_idname)
    mat=receiver.data.materials[0];nodes=mat.node_tree.nodes;links=mat.node_tree.links
    rgb=next(n for n in nodes if n.bl_idname=='ShaderNodeShaderToRGB')
    emission=next(n for n in nodes if n.type=='EMISSION')
    separate=nodes.new('ShaderNodeSeparateColor');separate.mode='RGB'
    threshold=nodes.new('ShaderNodeMath');threshold.operation='GREATER_THAN';threshold.inputs[1].default_value=.1
    mix=nodes.new('ShaderNodeMixRGB');mix.blend_type='MIX'
    mix.inputs[1].default_value=(.8,.02,.03,1);mix.inputs[2].default_value=(.1,.5,.9,1)
    links.new(rgb.outputs['Color'],separate.inputs['Color']);links.new(separate.outputs['Red'],threshold.inputs[0])
    links.new(threshold.outputs[0],mix.inputs[0]);links.new(mix.outputs[0],emission.inputs['Color'])
    lamp.data.energy=.6
    second=bpy.data.objects.new('SecondNativeSun',lamp.data.copy());scene.collection.objects.link(second)
    second.matrix_world=lamp.matrix_world.copy();second.data.energy=.6
    combined=capture('native_NPR_after_two_light_sum',[base])['results'][0]
    check('NPR_original_aggregation_before_nonlinear_threshold',combined.get('status')=='EvaluatedEeveeGPU' and all(abs(x-y)<=2e-6 for x,y in zip(combined.get('radiance',[]),(.1,.5,.9))))
    second.data.energy=0
    single=capture('native_NPR_single_light_ablation',[base])['results'][0]
    check('NPR_light_ablation_recomputes_before_threshold',single.get('status')=='EvaluatedEeveeGPU' and all(abs(x-y)<=2e-6 for x,y in zip(single.get('radiance',[]),(.8,.02,.03))))
    second.data.energy=.6
    restored=capture('native_NPR_restore_not_stale',[base])['results'][0]
    check('NPR_resource_update_not_cached_color',restored.get('status')=='EvaluatedEeveeGPU' and restored.get('radiance')==combined.get('radiance'))
    nodes.clear();output=nodes.new('ShaderNodeOutputMaterial');output.target='EEVEE'
    hdr=nodes.new('ShaderNodeEmission');hdr.inputs['Color'].default_value=(2,1.5,1,1)
    hdr.inputs['Strength'].default_value=65536;links.new(hdr.outputs[0],output.inputs['Surface'])
    huge=capture('native_FP32_HDR_not_limited_by_diagnostic_FP16',[base])['results'][0]
    check('valid_HDR_raw_transport_not_failed_or_clamped',huge.get('status')=='EvaluatedEeveeGPU' and huge.get('radiance')==[131072.0,98304.0,65536.0])
    check('original_FP16_overflow_explicit_without_invalid_JSON',huge.get('native_forward_storage_status') in {'OriginalFP16AttachmentOverflow','OriginalFP16AttachmentRangeExceeded'} and huge.get('native_forward_storage_input_in_range') is False)
    if huge.get('native_forward_storage_status')=='OriginalFP16AttachmentOverflow':
        check('nonfinite_diagnostic_not_serialized', 'native_forward_storage_radiance' not in huge)
    else:
        check('hardware_finite_saturation_explicit_not_transport_clamp',len(huge.get('native_forward_storage_radiance',[]))==3 and all(math.isfinite(v) and abs(v)<=65504 for v in huge['native_forward_storage_radiance']) and huge['radiance']==[131072.0,98304.0,65536.0])
    nodes.clear();output=nodes.new('ShaderNodeOutputMaterial');output.target='EEVEE'
    holdout=nodes.new('ShaderNodeHoldout');links.new(holdout.outputs[0],output.inputs['Surface'])
    unavailable=capture('holdout_not_ignored_by_point_lighting',[base])['results'][0]
    check('holdout_no_fake_surface_success',unavailable.get('status')=='EeveeQueryHoldoutOrAOVServiceUnavailable' and 'radiance' not in unavailable)
    report['status']='PASS_NATIVE_EEVEE_LIGHTING_POINT_SUBCHECKS_NOT_P1_COMPLETE'
except Exception:
    report['status']='FAILED';report['traceback']=traceback.format_exc();raise
finally:
    report['pass_count']=sum(c['passed'] for c in report['checks'])
    (out/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print('BLENDERPP_EEVEE_NATIVE_LIGHTING_RESULT',report['status'],report['pass_count'])
