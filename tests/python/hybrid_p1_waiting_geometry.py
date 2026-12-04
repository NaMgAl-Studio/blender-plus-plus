"""Deterministic actual RENDER geometry change while a native EV task waits.
No arbitrary callback/helper, linked-ID mutation or stale Film write is allowed.
"""
import argparse, datetime, hashlib, json, os, subprocess, sys, traceback, uuid
from pathlib import Path
import bpy, _cycles
p=argparse.ArgumentParser(); g=p.add_mutually_exclusive_group(required=True); g.add_argument('--out'); g.add_argument('--out-root'); p.add_argument('--cold-only',action='store_true')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]); root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8])
root.mkdir(parents=True,exist_ok=False)
report={'status':'RUNNING','scope':'One controlled real camera path, actual transform/evaluated vertex update while WaitingAdapter, context release/stale callback/same-process fresh session; NOT full render UI cancellation or all P1',
        'binary':bpy.app.binary_path,'binary_sha256':hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),'checks':[],'captures':[]}
requests=[(8,8,0)]; barrier=0; received=[]
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_WAIT_GEOM'; bl_label='Native waiting geometry'; bl_use_shading_nodes=True
    def render(self,dg):
        try: received.append({'mode':dg.mode,'results':_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),requests,barrier)})
        except Exception as e: received.append({'error':str(e),'traceback':traceback.format_exc()})
def check(name,value):
    report['checks'].append({'name':name,'passed':bool(value)})
    if not value: raise AssertionError(name)
def near(v,w,tol=3e-6): return len(v)==len(w) and all(abs(x-y)<=tol for x,y in zip(v,w))
def run(name,expected_error=None):
    count=len(received); bpy.ops.render.render(); check(name+'_callback',len(received)==count+1)
    data=received[-1]; path=root/(name+'.json'); path.write_text(json.dumps(data,indent=2),encoding='utf-8'); report['captures'].append(str(path))
    if expected_error: check(name+'_explicit_error',expected_error in data.get('error','')); return data
    check(name+'_no_exception','error' not in data); check(name+'_actual_RENDER',data['mode']=='RENDER'); return data['results'][0]
def scene_fixture(location_x=0):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene; scene.render.engine=Capture.bl_idname; scene.world=None
    scene.render.resolution_x=scene.render.resolution_y=16; scene.render.resolution_percentage=100
    scene.cycles.device='CPU'; scene.cycles.samples=64; scene.cycles.use_adaptive_sampling=False; scene.cycles.use_denoising=False
    scene.cycles.max_bounces=12; scene.cycles.transparent_max_bounces=16; scene.cycles.use_light_tree=False
    scene.cycles.pixel_filter_type='BLACKMAN_HARRIS'; scene.cycles.filter_width=1.5; scene.cycles.use_pixel_jitter=False
    camera=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera')); scene.collection.objects.link(camera); camera.location.z=5; camera.data.lens=50; scene.camera=camera
    material=bpy.data.materials.new('OriginalEV_UV'); material.hybrid_backend='EEVEE'; material.node_tree.nodes.clear()
    nodes=material.node_tree.nodes; links=material.node_tree.links; output=nodes.new('ShaderNodeOutputMaterial'); output.target='EEVEE'
    uv=nodes.new('ShaderNodeTexCoord'); emission=nodes.new('ShaderNodeEmission'); emission.inputs['Strength'].default_value=1
    links.new(uv.outputs['UV'],emission.inputs['Color']); links.new(emission.outputs[0],output.inputs['Surface'])
    wrong=nodes.new('ShaderNodeOutputMaterial'); wrong.target='CYCLES'; opposite=nodes.new('ShaderNodeEmission'); opposite.inputs['Color'].default_value=(9,0,9,1); links.new(opposite.outputs[0],wrong.inputs['Surface'])
    bpy.ops.mesh.primitive_plane_add(size=4,location=(location_x,0,0)); target=bpy.context.object; target.name='BLENDERPP_TEST_WAIT_GEOMETRY'; target.data.materials.append(material)
    return scene,target
def event(result): return next(e for e in result['events'] if e['backend']==1 and not e['shadow_event'])
try:
    bpy.ops.wm.read_factory_settings(use_empty=True); bpy.utils.register_class(Capture)
    if a.cold_only:
        scene,target=scene_fixture(.125); cold=run('separate_process_original_GPU_UV'); cold_event=event(cold)
        expected=((cold_event['position'][0]-.125)/4+.5,cold_event['position'][1]/4+.5,0)
        check('cold_process_complete_independent_UV',cold['status']=='CompleteNativePath' and near(cold['combined'][:3],expected))
        report['cold_result']=cold; report['fixture_source_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        report['status']='PASS_COLD_WAIT_GEOMETRY_REFERENCE_SAME_PROGRAM'
    else:
        # Only this exact project test is executed: same hashed binary, empty
        # startup, autoexec disabled, explicit arguments, no shell/user helper.
        source=Path(__file__).resolve(); binary=Path(bpy.app.binary_path).resolve()
        command=[str(binary),'--background','--factory-startup','--disable-autoexec','--debug-memory','--python-exit-code','17','--python',str(source),'--','--out',str(root/'cold-process'),'--cold-only']
        options={}
        if os.name=='nt':
            startup=subprocess.STARTUPINFO(); startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW; startup.wShowWindow=subprocess.SW_HIDE
            options={'startupinfo':startup,'creationflags':subprocess.CREATE_NO_WINDOW}
        with (root/'cold-process.log').open('w',encoding='utf-8') as stream:
            completed=subprocess.run(command,stdout=stream,stderr=subprocess.STDOUT,**options)
        report['cold_command']={'argv':command,'exit_code':completed.returncode,'shell':False,'project_test_only':True}
        check('fresh_process_cold_reference_exit_zero',completed.returncode==0)
        independent=json.loads((root/'cold-process/results.json').read_text(encoding='utf-8'))
        check('fresh_process_same_executable',independent['binary_sha256']==report['binary_sha256'] and hashlib.sha256(binary.read_bytes()).hexdigest()==report['binary_sha256'])
        check('fresh_process_same_input_generator',independent['fixture_source_sha256']==hashlib.sha256(source.read_bytes()).hexdigest())
        check('fresh_process_all_checks_passed',independent['status']=='PASS_COLD_WAIT_GEOMETRY_REFERENCE_SAME_PROGRAM' and all(c['passed'] for c in independent['checks']))
        scene,target=scene_fixture(); original_settings=(scene.cycles.samples,scene.cycles.max_bounces,scene.cycles.transparent_max_bounces,scene.render.resolution_percentage)
        baseline=run('baseline_original_GPU_UV'); e=event(baseline)
        check('baseline_complete_native_Film',baseline['status']=='CompleteNativePath' and e['native_state_untouched'] and e['resumed_once'])
        expected=(e['position'][0]/4+.5,e['position'][1]/4+.5,0)
        check('baseline_independent_input_UV',near(e['radiance'],expected) and near(baseline['combined'][:3],expected))
        barrier=3; cancelled=run('actual_geometry_while_waiting'); e=event(cancelled)
        check('true_evaluated_vertices_changed',e['waiting_geometry_changed'] and near(e['waiting_geometry_delta'],(.125,0,0)))
        check('owned_GPU_context_released_before_graph_update',e['waiting_context_released'])
        check('real_new_epoch_not_manual_increment',e['invalidated_by_epoch']>cancelled['epoch'])
        check('actual_original_object_updated',near(target.location,(.125,0,0)))
        check('old_callback_rejected_after_geometry_update',cancelled['status']=='CancelledWaitingEeveeOldResultRejected' and e['stale_result_rejected'])
        check('no_old_native_state_or_Film_mutation',e['native_state_untouched'] and not e['resumed_once'] and near(cancelled['combined'][:3],(0,0,0)))
        barrier=0; restarted=run('same_process_new_geometry_restart'); fresh=event(restarted)
        check('fresh_session_complete',restarted['status']=='CompleteNativePath' and fresh['resumed_once'] and fresh['native_state_untouched'])
        expected=((fresh['position'][0]-.125)/4+.5,fresh['position'][1]/4+.5,0)
        check('new_geometry_independent_UV_not_old_cache',near(fresh['radiance'],expected) and near(restarted['combined'][:3],expected) and not near(restarted['combined'][:3],baseline['combined'][:3]))
        check('new_generation_fresh_epoch',restarted['epoch']>e['invalidated_by_epoch'])
        check('settings_not_lowered',original_settings==(scene.cycles.samples,scene.cycles.max_bounces,scene.cycles.transparent_max_bounces,scene.render.resolution_percentage))
        # Explicit debug-fixture allow-list: an unrelated local object must not move.
        target.name='NOT_A_CONTROLLED_FIXTURE'; barrier=3; denied=run('unlisted_object_not_mutated'); denied_event=event(denied)
        check('unlisted_scene_has_explicit_status',denied['status']=='WaitingGeometryFixtureNotWhitelisted' and not denied_event['waiting_geometry_changed'] and near(target.location,(.125,0,0)))
        requests[:]=[(8,8,0),(9,8,0)]; run('controlled_barrier_not_multi_path',expected_error='requires one controlled native path')
        requests[:]=[(8,8,0)]; barrier=0
        scene,target=scene_fixture(.125); cold=run('factory_cold_scene_same_geometry')
        check('same_process_restart_matches_cold_scene',cold['status']=='CompleteNativePath' and near(cold['combined'],restarted['combined']))
        check('same_process_restart_matches_fresh_process',near(restarted['combined'],independent['cold_result']['combined']))
        report['status']='PASS_ACTUAL_WAITING_GEOMETRY_SUBCHECK_NOT_FULL_P1'
except Exception:
    report['status']='FAILED'; report['traceback']=traceback.format_exc(); raise
finally:
    report['pass_count']=sum(c['passed'] for c in report['checks']); (root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('BLENDERPP_WAIT_GEOMETRY_RESULT',report['status'],report['pass_count'])
