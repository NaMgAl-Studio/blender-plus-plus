"""Real original EV light/NPR samples -> native mixed shadow segment -> same Film.
RGB transport identities are analytic subchecks, not dual-policy180 or quality acceptance.
"""
import argparse, datetime, hashlib, importlib.util, json, math, sys, traceback, uuid
from pathlib import Path
import bpy, _cycles
p=argparse.ArgumentParser(); g=p.add_mutually_exclusive_group(required=True); g.add_argument('--out'); g.add_argument('--out-root')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8])
root.mkdir(parents=True,exist_ok=False)
def module(name,file):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).with_name(file)); value=importlib.util.module_from_spec(spec); spec.loader.exec_module(value); return value
s=module('joint_shadow_inputs','hybrid_p1_shadow_fixture.py')
f=module('joint_lighting_inputs','hybrid_p1_lighting_fixture.py')
report={'status':'RUNNING','scope':'Original GPU interval single-owner enhanced RGB shadows and native camera Film subchecks; NOT source-compatibility,180,nonlocal/media/shutter or full P1',
        'binary':bpy.app.binary_path,'binary_sha256':hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),'checks':[],'captures':[]}
received=[]; requests=[]; lighting=1; map_blocked_positive_joint=0
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_JOINT_SHADOW'; bl_label='Original EV joint visibility'; bl_use_shading_nodes=True
    def render(self,dg):
        try: received.append({'mode':dg.mode,'results':_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),requests,0,2,lighting)})
        except Exception as e: received.append({'error':str(e),'traceback':traceback.format_exc()})
def check(name,value):
    report['checks'].append({'name':name,'passed':bool(value)})
    if not value: raise AssertionError(name)
def near(value,expected,tol=3e-5):
    return len(value)==len(expected) and all(math.isfinite(x) and abs(x-y)<=tol*max(1,abs(y)) for x,y in zip(value,expected))
def interval_oracle(case,sample):
    # Independent geometric intersection of the unchanged canonical input planes
    # with the actual ORIGINAL GPU interval, never with candidate hit/visibility.
    layers={'TWO_RGB':[(1.5,s.COLORS[0]),(2.5,s.COLORS[1])],
            'COINCIDENT':[(2,s.COLORS[0]),(2,s.COLORS[1])],
            'OPAQUE':[(2,(0,0,0))]}[case]
    result=[1.,1.,1.]; origin=sample['origin']; direction=sample['direction']
    for z,color in layers:
        if direction[2]==0: continue
        t=(z-origin[2])/direction[2]
        if 0<=t<=1 and all(abs(origin[c]+t*direction[c])<=.5 for c in (0,1)):
            result=[x*y for x,y in zip(result,color)]
    return result
def run(name,expect_complete=True):
    before=len(received); bpy.ops.render.render(); check(name+'_callback',len(received)==before+1)
    data=received[-1]; path=root/(name+'.json'); path.write_text(json.dumps(data,indent=2),encoding='utf-8'); report['captures'].append(str(path))
    check(name+'_no_exception','error' not in data)
    if expect_complete: check(name+'_all_real_camera_paths_complete',all(r['status']=='CompleteNativePath' for r in data['results']))
    return data['results']
def build(case,lamp,shader,backends=('EEVEE','CYCLES')):
    scene,blockers=s.build(case,lamp,backends,True,11,64)
    scene.eevee.taa_render_samples=64; scene.eevee.shadow_ray_count=4; scene.eevee.shadow_step_count=16
    scene.eevee.clamp_surface_direct=scene.eevee.clamp_surface_indirect=0
    scene.eevee.direct_light_intensity=scene.eevee.indirect_light_intensity=1
    receiver=bpy.data.objects['Receiver']; receiver.data.materials.clear(); receiver.data.materials.append(f.material('RealEVReceiver_'+shader,shader))
    scene.render.engine=Capture.bl_idname
    # Fixed interior receiver ROI; the canonical (8,8) native filtered ray is
    # outside the SUN blocker footprint, so it is not an all-layer identity.
    requests[:]=[(8,7,i) for i in range(4)]
    return scene,blockers
def settings(scene):
    return (scene.cycles.samples,scene.cycles.max_bounces,scene.cycles.transparent_max_bounces,
            scene.eevee.taa_render_samples,scene.eevee.shadow_ray_count,scene.eevee.shadow_step_count,
            scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage)
try:
    bpy.utils.register_class(Capture)
    for lamp in ('POINT','AREA','SUN'):
        for shader in ('DIFFUSE','NPR','NESTED_NPR'):
            name=lamp+'_'+shader
            scene,_=build('CLEAR',lamp,shader); original=settings(scene); clear=run(name+'_CLEAR')
            check(name+'_nonzero_original_ev_lighting',all(all(v>0 and math.isfinite(v) for v in r['combined'][:3]) for r in clear))
            clear_ev=[e for r in clear for e in r['events'] if not e['shadow_event'] and e['backend']==1]
            check(name+'_GPU_union_restored_once',len(clear_ev)==len(requests) and all(e['joint_visibility_replayed'] and e['joint_shadow_segment_count']>0 and e['native_state_untouched'] and e['resumed_once'] for e in clear_ev))
            check(name+'_clear_settings_unchanged',settings(scene)==original)
            for case,expected in (('TWO_RGB',(.1,.125,.8)),('COINCIDENT',(.1,.125,.8)),('OPAQUE',(0,0,0))):
                for backends in (('EEVEE','CYCLES'),('CYCLES','EEVEE')):
                    scene,blockers=build(case,lamp,shader,backends); original=settings(scene)
                    data=run(name+'_'+case+'_'+'_'.join(backends))
                    for sample,(r,empty) in enumerate(zip(data,clear)):
                        main_event=next(e for e in r['events'] if not e['shadow_event'] and e['backend']==1)
                        originals=[v for v in main_event['joint_samples'] if v['native_light_color_magnitude']>0]
                        check(name+'_'+case+'_'+str(sample)+'_'+backends[0]+'_all_original_GPU_samples_kept',len(originals)==4*{'DIFFUSE':1,'NPR':2,'NESTED_NPR':3}[shader] and all([v['native_ray_index'] for v in originals[start:start+4]]==[0,1,2,3] and all(v['native_ray_count']==4 for v in originals[start:start+4]) for start in range(0,len(originals),4)))
                        expected_samples=[interval_oracle(case,v) for v in originals]
                        for index,(v,oracle) in enumerate(zip(originals,expected_samples)):
                            check(name+'_'+case+'_'+str(sample)+'_'+backends[0]+'_independent_interval_'+str(index),near(v['joint_visibility'],oracle))
                            if v['original_map_hit'] and all(x>0 for x in oracle): map_blocked_positive_joint+=1
                        expected_ratio=[sum(v[c] for v in expected_samples)/len(expected_samples) for c in range(3)]
                        ratio=[x/y for x,y in zip(r['combined'][:3],empty['combined'][:3])]
                        check(name+'_'+case+'_'+str(sample)+'_'+backends[0]+'_analytic_RGB_interval_identity',near(ratio,expected_ratio))
                    main=[e for r in data for e in r['events'] if not e['shadow_event'] and e['backend']==1]
                    check(name+'_'+case+'_'+backends[0]+'_single_visibility_owner',all(e['joint_visibility_replayed'] and e['joint_shadow_segment_count']>0 and e['native_state_untouched'] and e['resumed_once'] for e in main))
                    events=[e for r in data for e in r['events'] if e['joint_shadow_event']]
                    if case!='OPAQUE':
                        ev=[e for e in events if e['backend']==1]; cy=[e for e in events if e['backend']==2]
                        check(name+'_'+case+'_'+backends[0]+'_original_EV_shader_execution',bool(ev) and all(e['status']=='OriginalGPUIntervalExecutedOriginalEeveeShadowShader' and e['resumed_once'] for e in ev))
                        check(name+'_'+case+'_'+backends[0]+'_original_CY_shader_execution',bool(cy) and all(e['status']=='OriginalGPUIntervalExecutedNativeCyclesShadowShader' and e['resumed_once'] for e in cy))
                        check(name+'_'+case+'_'+backends[0]+'_full_source_receiver_identity',all(e['light_source_id'] and e['receiver_id'] and e['light_object']>=0 and e['light_sample_id'] for e in events))
                    check(name+'_'+case+'_'+backends[0]+'_settings_unchanged',settings(scene)==original)
    check('original_map_hit_not_multiplied_again',map_blocked_positive_joint>0)
    # Genuine CY-generated secondary paths to lit original EV NPR. These do
    # not substitute labelled probe rays for a real mirror or Glass closure.
    from mathutils import Vector
    def cy_material(kind):
        m=bpy.data.materials.new('OriginalCY_'+kind); m.hybrid_backend='CYCLES'; m.node_tree.nodes.clear()
        out=m.node_tree.nodes.new('ShaderNodeOutputMaterial'); out.target='CYCLES'
        node=m.node_tree.nodes.new('ShaderNodeBsdfAnisotropic' if kind=='MIRROR' else 'ShaderNodeBsdfGlass')
        node.inputs['Color'].default_value=(1,1,1,1); node.inputs['Roughness'].default_value=0
        if kind=='GLASS': node.inputs['IOR'].default_value=1.45
        m.node_tree.links.new(node.outputs[0],out.inputs['Surface'])
        wrong=m.node_tree.nodes.new('ShaderNodeOutputMaterial'); wrong.target='EEVEE'
        emission=m.node_tree.nodes.new('ShaderNodeEmission'); emission.inputs['Color'].default_value=(9,0,9,1)
        m.node_tree.links.new(emission.outputs[0],wrong.inputs['Surface']); return m
    def plane(name,position,rotation,material,size):
        bpy.ops.mesh.primitive_plane_add(size=size,location=position,rotation=rotation)
        obj=bpy.context.object; obj.name=name; obj.data.materials.append(material); return obj
    for kind in ('MIRROR','GLASS'):
        for shader in ('NPR','NESTED_NPR'):
            scene,_=build('CLEAR','POINT',shader)
            bpy.data.objects.remove(bpy.data.objects['Receiver'],do_unlink=True)
            scene.camera.location=(0,0,5); scene.camera.rotation_euler=(0,0,0)
            native=cy_material(kind); ev=f.material('SecondaryOriginalEV_'+shader,shader)
            if kind=='MIRROR':
                plane('RealNativeMirror',(0,0,0),(0,math.pi/4,0),native,4)
                target=plane('LitOffscreenEV',(3,0,0),(0,-math.pi/2,0),ev,4)
                requests[:]=[(8,8,0),(9,8,0),(8,9,1)]
                check('lit_mirror_target_outside_main_camera',abs(target.location.x/5)>math.tan(scene.camera.data.angle_x/2))
            else:
                plane('OriginalGlass1',(0,0,2),(0,0,0),native,20)
                plane('OriginalGlass2',(0,0,1),(0,0,0),native,20)
                target=plane('LitEVThroughGlass',(0,0,0),(0,0,0),ev,20)
                bpy.data.objects['CanonicalLight'].location=(2,0,.5)
                requests[:]=[(8,8,i) for i in range(8)]
            original=settings(scene); data=run('real_'+kind+'_lit_'+shader)
            positive=[r for r in data if any(e['backend']==1 and not e['shadow_event'] for e in r['events'])]
            check(kind+'_'+shader+'_real_secondary_positive_exists',bool(positive))
            for sample,r in enumerate(positive):
                event=next(e for e in r['events'] if e['backend']==1 and not e['shadow_event'])
                check(kind+'_'+shader+'_'+str(sample)+'_actual_original_bounce',event['bounce']>0 and (event['glossy_bounce']==1 if kind=='MIRROR' else event['transmission_bounce']>=2))
                check(kind+'_'+shader+'_'+str(sample)+'_lit_GPU_and_visibility_owner',event['joint_visibility_replayed'] and event['joint_shadow_segment_count']>0 and event['resumed_once'] and event['native_state_untouched'] and all(v>0 for v in event['radiance']))
                expected=[x*y for x,y in zip(event['throughput'],event['radiance'])]
                check(kind+'_'+shader+'_'+str(sample)+'_same_original_Film_commit_once',near(r['combined'][:3],expected))
                check(kind+'_'+shader+'_'+str(sample)+'_real_native_differentials_and_rng',event['dD']>0 and event['rng_offset']>0 and event['mis_pdf']>0)
            check(kind+'_'+shader+'_secondary_settings_unchanged',settings(scene)==original)
    # Retain explicit old local capability rejection without the new opt-in.
    scene,_=build('TWO_RGB','POINT','NPR'); lighting=0; negative=run('old_local_mode_explicit_rejection',False)
    check('no_implicit_lighting_upgrade',all(r['status']=='EeveeSurfaceLightingServiceUnavailable' for r in negative))
    lighting=1; positive=run('same_process_original_service_recovery')
    check('same_process_local_error_did_not_poison_service',all(r['status']=='CompleteNativePath' for r in positive))
    report['status']='PASS_JOINT_RGB_TRANSPORT_SUBCHECKS_NOT_P1'
except Exception:
    report['status']='FAILED'; report['traceback']=traceback.format_exc(); raise
finally:
    report['pass_count']=sum(c['passed'] for c in report['checks'])
    (root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('BLENDERPP_JOINT_SHADOW_RESULT',report['status'],report['pass_count'])
