"""Genuine all-CY path/stack coefficient observer subchecks, NOT mixed volume/P1.
512/five seeds/256+1024/12+16 settings stay fixed. A finite stream of real
camera samples tests the native service; it is NOT a full-image acceptance.
"""
import argparse, datetime, hashlib, importlib.util, json, math, struct, sys, traceback, uuid
from pathlib import Path
import bpy, _cycles

parser=argparse.ArgumentParser()
group=parser.add_mutually_exclusive_group(required=True)
group.add_argument('--out');group.add_argument('--out-root')
parser.add_argument('--preflight',action='store_true')
parser.add_argument('--resume-absorption',type=Path)
a=parser.parse_args(sys.argv[sys.argv.index('--')+1:])
root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8])
root.mkdir(parents=True,exist_ok=False)
path=Path(__file__).with_name('hybrid_p1_volume_fixture.py')
spec=importlib.util.spec_from_file_location('native_volume_fixture',path)
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
report=dict(status='RUNNING',p1_complete=False,mixed_volume_executed=False,full_image_acceptance=False,
            scope='Actual all-CY native camera/boundary/BSDF volume-stack SVM/OSL coefficient service, observer neutrality and exact error subchecks only. Not EV adapter/mixed transport/common shutter or P1.',
            binary=bpy.app.binary_path,binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),
            preflight_only=a.preflight,checks=[],captures=[])
received=[];requests=[];observer=1;fault=0
f32=lambda x:struct.unpack('<f',struct.pack('<f',x))[0]
def check(name,value):
    report['checks'].append(dict(name=name,passed=bool(value)))
    if not value:raise AssertionError(name)
def save():
    report['pass_count']=sum(c['passed'] for c in report['checks'])
    (root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf8')
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_NATIVE_VOLUME'
    bl_label='Native volume coefficient diagnostic, not mixed renderer'
    bl_use_shading_nodes=True
    def render(self,depsgraph):
        try:received.append(dict(mode=depsgraph.mode,results=_cycles.debug_hybrid_volume_capture(
            self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),
            depsgraph.as_pointer(),requests,observer,fault)))
        except Exception as error:received.append(dict(error=str(error),traceback=traceback.format_exc()))
def settings(scene):
    return dict(engine=scene.render.engine,resolution=[scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage],
                seed=scene.cycles.seed,samples=scene.cycles.samples,max_bounces=scene.cycles.max_bounces,
                transparent_max_bounces=scene.cycles.transparent_max_bounces,volume_bounces=scene.cycles.volume_bounces,
                adaptive=scene.cycles.use_adaptive_sampling,denoise=scene.cycles.use_denoising,
                device=scene.cycles.device,shading_system=scene.cycles.shading_system,motion=scene.render.use_motion_blur,
                filter=[scene.cycles.pixel_filter_type,scene.cycles.filter_width,scene.cycles.use_pixel_jitter])
def capture(name,expected_error=None):
    scene=bpy.context.scene;before=settings(scene);count=len(received);returned=bpy.ops.render.render()
    check(name+'_render_operator_finished',returned=={'FINISHED'})
    check(name+'_engine_id_not_truncated',scene.render.engine==Capture.bl_idname)
    check(name+'_one_callback',len(received)==count+1)
    data=received[-1];target=root/(name+'.json');target.write_text(json.dumps(data,indent=2),encoding='utf8')
    report['captures'].append(dict(name=name,path=str(target),sha256=hashlib.sha256(target.read_bytes()).hexdigest(),settings=before))
    check(name+'_settings_untouched',before==settings(scene))
    if expected_error:
        check(name+'_precise_expected_error',expected_error in data.get('error',''));save();return None
    check(name+'_no_error','error' not in data)
    check(name+'_render_graph',data['mode']=='RENDER')
    check(name+'_original_camera_count',len(data['results'])==len(requests))
    for index,result in enumerate(data['results']):
        check(name+'_'+str(index)+'_actual_pixel',tuple(result['pixel'])==requests[index])
        check(name+'_'+str(index)+'_native_complete',result['status']=='CompleteNativeCYVolumePath')
        check(name+'_'+str(index)+'_same_scene_original_megakernel_complete',result['original_baseline_complete'])
        check(name+'_'+str(index)+'_same_scene_original_megakernel_Film_exact',result['same_scene_original_film_exact'])
        check(name+'_'+str(index)+'_same_scene_original_megakernel_state_exact',result['same_scene_original_state_exact'])
    save();return data['results']
def build(name,seed=0,samples=256):
    scene=fixture.build(name,seed=seed,samples=samples,hybrid=False)
    for material in bpy.data.materials:material.hybrid_backend='CYCLES'
    scene.render.engine=Capture.bl_idname
    requests[:]=[(256,256,0),(256,256,samples//2),(256,256,samples-1)]
    return scene
def entries(results):
    return [entry for result in results for segment in result['segments'] for entry in segment['entries']]
def neutral(name,off,on):
    check(name+'_same_native_combined_and_Film',all(x['combined']==y['combined'] and x['final_film_hash']==y['final_film_hash'] for x,y in zip(off,on)))
    check(name+'_same_native_final_state',all(x['final_state_hash']==y['final_state_hash'] for x,y in zip(off,on)))
    for x,y in zip(off,on):
        check(name+'_same_all_segment_context',len(x['segments'])==len(y['segments']) and all(
            {k:v for k,v in l.items() if k!='entries'}=={k:v for k,v in r.items() if k!='entries'}
            for l,r in zip(x['segments'],y['segments'])))
    for i,entry in enumerate(entries(on)):
        prefix=name+'_entry'+str(i)
        check(prefix+'_version_and_success',entry['version']==2 and entry['status']=='Evaluated')
        check(prefix+'_actual_native_shader_branch',entry['shader_execution_backend']==(2 if bpy.context.scene.cycles.shading_system else 1))
        check(prefix+'_live_state_and_entire_Film_exact',entry['state_untouched_exact'] and entry['film_untouched_exact'] and entry['state_bytes']>0 and entry['film_bytes']>=512*512*4*4 and entry['state_hash_before']==entry['state_hash_after'] and entry['film_hash_before']==entry['film_hash_after'])
        check(prefix+'_actual_reply_identity',all(entry[k]==entry['reply_identity'][k] for k in ('epoch','generation','request_id','medium_id','object','shader')))
        check(prefix+'_positive_uint64_ids',all(type(entry[k]) is int and 0<entry[k]<2**64 for k in ('epoch','generation','request_id','medium_id','instance_id','material_id')))
        check(prefix+'_on_real_ray_interval',all(math.isfinite(v) for field in ('position','extinction','scattering','emission') for v in entry[field]))
    return entries(on)
def observe_pair(name):
    global observer,fault
    fault=0;observer=0;off=capture(name+'-off');observer=1;on=capture(name+'-on')
    return neutral(name,off,on),on
try:
    bpy.ops.wm.read_factory_settings(use_empty=True);bpy.utils.register_class(Capture)
    cases=('overlap_inside',) if a.preflight else fixture.CASES
    seeds=(0,) if a.preflight else fixture.specification.SEEDS
    samples_list=(256,) if a.preflight else fixture.specification.SAMPLES
    if a.resume_absorption:
        check('resume_not_preflight',not a.preflight)
        previous=json.loads((a.resume_absorption/'results.json').read_text(encoding='utf8'))
        check('resume_only_exact_setup_socket_failure_after_all_absorption',previous['status']=='FAILED' and previous['traceback'].rstrip().endswith('KeyError: \'bpy_prop_collection[key]: key "Anisotropy" not found\'') and len(previous['captures'])==100 and all(x['passed'] for x in previous['checks']))
        check('resume_identical_actual_native9_binary',previous['binary_sha256']==report['binary_sha256'] and Path(previous['binary']).resolve()==Path(bpy.app.binary_path).resolve())
        names={case+'-seed'+str(seed)+'-samples'+str(samples)+'-'+mode for case in fixture.CASES for seed in fixture.specification.SEEDS for samples in fixture.specification.SAMPLES for mode in ('off','on')}
        check('resume_all100_original_captures_preserved',len(names)==100 and {x['name'] for x in previous['captures']}==names)
        for row in previous['captures']:
            path=Path(row['path']);check('resume_immutable_capture_'+row['name'],path.parent.resolve()==a.resume_absorption.resolve() and hashlib.sha256(path.read_bytes()).hexdigest()==row['sha256'])
        report['resumed_absorption_from']=dict(path=str(a.resume_absorption/'results.json'),sha256=hashlib.sha256((a.resume_absorption/'results.json').read_bytes()).hexdigest(),status='FAILED_RETAINED_SETUP_SOCKET_FAILURE_ONLY',all100_absorption_captures_kept=True)
        report['source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        report['checks'].extend(previous['checks']);report['captures'].extend(previous['captures']);cases=()
    for case in cases:
      for seed in seeds:
       for samples in samples_list:
        scene=build(case,seed,samples)
        native_coefficients={material.session_uid:tuple(f32(1-f32(node.inputs['Color'].default_value[c])) for c in range(3))
            for material in bpy.data.materials for out in material.node_tree.nodes if out.bl_idname=='ShaderNodeOutputMaterial' and out.target=='CYCLES'
            for node in [out.inputs['Volume'].links[0].from_node]}
        found,on=observe_pair(case+'-seed'+str(seed)+'-samples'+str(samples))
        check(case+'_genuine_volume_or_vacuum',bool(found)==(case!='vacuum_outside'))
        for entry in found:
            check('native_absorption_exact_RNA_binary32_'+str(entry['request_id']),tuple(entry['extinction'])==native_coefficients[entry['material_id']] and tuple(entry['scattering'])==(0,0,0) and tuple(entry['emission'])==(0,0,0) and entry['phases']==[])
        if case.startswith('overlap'):
            check(case+'_simultaneous_two_distinct_native_media',any(len({e['medium_id'] for e in s['entries']})==2 for r in on for s in r['segments']))
        if found:
            check(case+'_actual_uint64_not_float_rounded',any(e['medium_id']>2**53 and e['instance_id']>2**53 for e in found))
    if not a.preflight:
        # One native material containing several genuinely different closures.
        # The EV graph is kept but is never used by this all-CY service.
        scene=build('single_inside');material=next(iter(bpy.data.materials));tree=material.node_tree
        output=next(n for n in tree.nodes if n.bl_idname=='ShaderNodeOutputMaterial' and n.target=='CYCLES')
        previous=output.inputs['Volume'].links[0].from_socket
        for phase,g in [('HENYEY_GREENSTEIN',-.3),('HENYEY_GREENSTEIN',.7),('RAYLEIGH',0),('DRAINE',.4),('FOURNIER_FORAND',0)]:
            scatter=tree.nodes.new('ShaderNodeVolumeScatter');scatter.phase=phase
            scatter.inputs['Color'].default_value=(.2,.4,.6,1);scatter.inputs['Density'].default_value=.01
            if phase in ('HENYEY_GREENSTEIN','DRAINE'):
                scatter.inputs['Anisotropy'].default_value=g
            else:
                check('native_'+phase+'_has_no_anisotropy_socket', 'Anisotropy' not in scatter.inputs)
            add=tree.nodes.new('ShaderNodeAddShader');tree.links.new(previous,add.inputs[0]);tree.links.new(scatter.outputs[0],add.inputs[1]);previous=add.outputs[0]
        emission=tree.nodes.new('ShaderNodeEmission');emission.inputs['Color'].default_value=(.1,.2,.3,1);emission.inputs['Strength'].default_value=.25
        add=tree.nodes.new('ShaderNodeAddShader');tree.links.new(previous,add.inputs[0]);tree.links.new(emission.outputs[0],add.inputs[1]);tree.links.new(add.outputs[0],output.inputs['Volume'])
        found,on=observe_pair('native-five-phase-emission-SVM')
        check('genuine_distinct_five_phase_closures',bool(found) and all(e['phase_count']==5 and len({p['type'] for p in e['phases']})==4 for e in found))
        for entry in found:
            one_parameter=[p['parameters'][0] for p in entry['phases'] if p['parameter_count']==1]
            check('no_averaged_HG_'+str(entry['request_id']),sorted(one_parameter)==sorted([f32(-.3),f32(.7)]))
            check('native_initialized_phase_storage_'+str(entry['request_id']),all(all(math.isfinite(v) for v in p['parameters']) and all(v==0 for v in p['parameters'][p['parameter_count']:]) for p in entry['phases']))
            check('native_real_emission_'+str(entry['request_id']),tuple(entry['emission'])==(f32(.1*.25),f32(.2*.25),f32(.3*.25)))
            check('phase_keeps_original_medium_identity_'+str(entry['request_id']),all(p['medium_id']==entry['medium_id'] and p['object']==entry['object'] and p['shader']==entry['shader'] for p in entry['phases']))
        requests[:]=[(256,256,0)]
        for mode,status in {1:'VersionMismatch',2:'UnauthorizedBackend',3:'InvalidInput',4:'StackEntryMismatch',5:'ShaderMismatch',6:'InvalidInput',7:'InsufficientPhaseCapacity',8:'InvalidInput',9:'NativeVolumeStageRequired'}.items():
            observer=1;fault=mode;negative=capture('fault'+str(mode));values=entries(negative)
            check('fault'+str(mode)+'_nonempty_exact_typed_rejection',bool(values) and all(e['status']==status for e in values))
            check('fault'+str(mode)+'_no_partial_phase_state_or_Film',all(e['phase_count']==0 and e['phases']==[] and e['rejected_phase_storage_untouched_exact'] and e['state_untouched_exact'] and e['film_untouched_exact'] for e in values))
        fault=0
        requests[:]=[(256,256,0),(256,256,128),(256,256,255)]
        scene.cycles.shading_system=True
        found,on=observe_pair('native-five-phase-emission-OSL')
        check('actual_OSL_volume_not_shader_constant_substitute',bool(found) and all(e['phase_count']==5 and len({p['type'] for p in e['phases']})==4 for e in found))
        scene=build('single_inside');material=next(iter(bpy.data.materials));tree=material.node_tree
        out=next(n for n in tree.nodes if n.bl_idname=='ShaderNodeOutputMaterial' and n.target=='CYCLES');absorption=out.inputs['Volume'].links[0].from_node
        geometry=tree.nodes.new('ShaderNodeNewGeometry');separate=tree.nodes.new('ShaderNodeSeparateXYZ');tree.links.new(geometry.outputs['Position'],separate.inputs[0])
        multiply=tree.nodes.new('ShaderNodeMath');multiply.operation='MULTIPLY';multiply.inputs[1].default_value=.1;tree.links.new(separate.outputs['Z'],multiply.inputs[0])
        add=tree.nodes.new('ShaderNodeMath');add.operation='ADD';add.inputs[1].default_value=2.;tree.links.new(multiply.outputs[0],add.inputs[0]);tree.links.new(add.outputs[0],absorption.inputs['Density'])
        found,on=observe_pair('native-heterogeneous-world-position-SVM')
        check('heterogeneous_actual_different_shader_positions',len({tuple(e['position']) for e in found})>=3)
        check('heterogeneous_density_is_not_constant_proxy',len({tuple(e['extinction']) for e in found})>=3)
        # Host/API guards must not clear old service limitations to pass this diagnostic.
        material.hybrid_backend='EEVEE';capture('EV-volume-not-compiled-as-CY',expected_error='AllUsedMaterialsExplicitCY');material.hybrid_backend='CYCLES'
        scene.cycles.device='GPU';capture('CPU-fallback-forbidden',expected_error='ExplicitCPU_NoFallback');scene.cycles.device='CPU'
        requests[:]=[(512,0,0)];capture('native-pixel-range',expected_error='PixelOrSampleOutOfConfiguredRange')
        requests[:]=[(256,256,scene.cycles.samples)];capture('native-sample-range',expected_error='PixelOrSampleOutOfConfiguredRange')
    report['status']='VERIFIED_NATIVE_CY_VOLUME_SERVICE_PREFLIGHT_ONLY_NOT_MIXED_OR_P1' if a.preflight else 'VERIFIED_NATIVE_CY_VOLUME_COEFFICIENTS_OBSERVER_ERRORS_ONLY_NOT_MIXED_TRANSPORT_SHUTTER_OR_P1'
except Exception:
    report.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    report['finished_at']=datetime.datetime.now().astimezone().isoformat();save()
    print('BLENDERPP_NATIVE_VOLUME',report['status'],report['pass_count'],flush=True)
