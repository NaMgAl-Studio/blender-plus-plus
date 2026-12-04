"""Actual Cycles camera/BSDF -> EV GPU -> original native Film subchecks.
Not a claim of P1 completion, NPR lighting, mixed media or full image quality."""
import argparse, datetime, hashlib, json, math, sys, traceback, uuid
from pathlib import Path
import bpy, _cycles
from mathutils import Vector
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True)
g.add_argument('--out');g.add_argument('--out-root');p.add_argument('--camera-reference',required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8])
root.mkdir(parents=True,exist_ok=False)
reference_path=Path(a.camera_reference).resolve()
reference=json.loads(reference_path.read_text(encoding='utf-8'))
assert reference['status']=='PASS_ORIGINAL_CYCLES_CAMERA_REFERENCE' and reference['candidate_used_for_reference'] is False
assert reference['binary_sha256']!=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest()
assert hashlib.sha256(Path(reference['binary']).read_bytes()).hexdigest()==reference['binary_sha256']
assert hashlib.sha256((reference_path.parent/'camera-position.exr').read_bytes()).hexdigest()==reference['exr_sha256']
assert hashlib.sha256((reference_path.parent/'camera-position.blend').read_bytes()).hexdigest()==reference['fixture_sha256']
report={'status':'RUNNING','scope':'Actual native camera/BSDF suspension and emission/transparent EV GPU original-graph/native Film subchecks only; full P1 remains open',
        'binary':bpy.app.binary_path,'binary_sha256':hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),'checks':[],'captures':[]}
report['camera_reference']={'path':str(reference_path),'sha256':hashlib.sha256(reference_path.read_bytes()).hexdigest(),
    'original_binary_sha256':reference['binary_sha256'],'position':reference['position'],'candidate_calibration':False}
pixels=[(8,8,0)];barrier=0;received=[]
def check(name,value):
    report['checks'].append({'name':name,'passed':bool(value)})
    if not value: raise AssertionError(name)
def near(a,b,tol=3e-6):return len(a)==len(b) and all(abs(x-y)<=tol for x,y in zip(a,b))
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_NATIVE_PATH';bl_label='Native paths risk subcheck';bl_use_shading_nodes=True
    def render(self,depsgraph):
        try: received.append({'mode':depsgraph.mode,'results':_cycles.debug_hybrid_native_paths(
            self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),depsgraph.as_pointer(),pixels,barrier)})
        except Exception as e:received.append({'error':str(e),'traceback':traceback.format_exc()})
def capture(name,requests=None,error=None):
    pixels[:]=requests or [(8,8,0)];n=len(received);bpy.ops.render.render()
    check(name+'_callback',len(received)==n+1);data=received[-1]
    path=root/(name+'.json');path.write_text(json.dumps(data,indent=2),encoding='utf-8')
    report['captures'].append({'name':name,'path':str(path)})
    if error:check(name+'_expected_error',error in data.get('error',''));return data
    check(name+'_no_error','error' not in data);check(name+'_render_depsgraph',data['mode']=='RENDER')
    check(name+'_count',len(data['results'])==len(pixels));return data['results']
def material(name,backend,kind='EMISSION',color=(.2,.4,.7),strength=2):
    m=bpy.data.materials.new(name);m.hybrid_backend=backend;m.node_tree.nodes.clear();graphs={}
    for target in ('EEVEE','CYCLES'):
        out=m.node_tree.nodes.new('ShaderNodeOutputMaterial');out.target=target
        # Deliberately incompatible opposite output proves no cross-engine graph substitution.
        actual=kind if target==backend else 'EMISSION'
        node_type={'EMISSION':'ShaderNodeEmission','MIRROR':'ShaderNodeBsdfAnisotropic',
                   'GLASS':'ShaderNodeBsdfGlass','TRANSPARENT':'ShaderNodeBsdfTransparent','DIFFUSE':'ShaderNodeBsdfDiffuse'}[actual]
        shader=m.node_tree.nodes.new(node_type)
        if target==backend:
            shader.inputs['Color'].default_value=(*color,1)
            if actual=='EMISSION':shader.inputs['Strength'].default_value=strength
            if actual in ('MIRROR','GLASS'):shader.inputs['Roughness'].default_value=0
            if actual=='GLASS':shader.inputs['IOR'].default_value=1.45
        else:shader.inputs['Color'].default_value=(9,0,9,1)
        m.node_tree.links.new(shader.outputs[0],out.inputs['Surface']);graphs[target]=(shader,out)
    return m,graphs
def plane(name,location,rotation,mat,size=4):
    bpy.ops.mesh.primitive_plane_add(size=size,location=location,rotation=rotation)
    ob=bpy.context.object;ob.name=name;ob.data.materials.append(mat);return ob
def clear_surfaces():
    for ob in list(bpy.context.scene.objects):
        if ob.type=='MESH':bpy.data.objects.remove(ob,do_unlink=True)
def ev_event(result):return [e for e in result['events'] if e['backend']==1]
try:
    bpy.ops.wm.read_factory_settings(use_empty=True);bpy.utils.register_class(Capture)
    scene=bpy.context.scene;scene.render.engine=Capture.bl_idname
    scene.render.resolution_x=scene.render.resolution_y=16;scene.render.resolution_percentage=100
    scene.cycles.device='CPU';scene.cycles.samples=64;scene.cycles.use_adaptive_sampling=False;scene.cycles.use_denoising=False
    scene.cycles.max_bounces=12;scene.cycles.glossy_bounces=12;scene.cycles.transmission_bounces=12;scene.cycles.transparent_max_bounces=16
    scene.cycles.use_light_tree=False;scene.world=None
    scene.cycles.pixel_filter_type='BLACKMAN_HARRIS';scene.cycles.filter_width=1.5;scene.cycles.use_pixel_jitter=False
    cam=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));scene.collection.objects.link(cam);cam.location.z=5
    cam.data.lens=50;scene.camera=cam
    settings=(scene.render.engine,scene.cycles.samples,scene.cycles.max_bounces,scene.cycles.transparent_max_bounces,scene.render.resolution_percentage)
    ev,ev_graph=material('EV_original_emission','EEVEE');ob=plane('DirectEV',(0,0,0),(0,0,0),ev)
    primary=capture('actual_camera_ev_emission')[0]
    check('camera_native_complete',primary['status']=='CompleteNativePath')
    check('original_ev_radiance_in_native_film',near(primary['combined'],(.4,.8,1.4,1)))
    e=ev_event(primary)[0];check('camera_actual_depth',e['bounce']==0 and e['glossy_bounce']==0 and e['transmission_bounce']==0)
    check('camera_real_gpu_resume',e['native_state_untouched'] and e['resumed_once'] and e['status']=='EeveeGPURadianceResumedNativePath')
    check('camera_source_material_identity',e['material_id']==ev.session_uid)
    unused=bpy.data.materials.new('Unused_Invalid_EV_Graph');unused.hybrid_backend='EEVEE';unused.node_tree.nodes.clear()
    unused_result=capture('unused_invalid_material_not_reachable')[0]
    check('unused_bad_graph_cannot_poison_valid_native_scene',unused_result['status']=='CompleteNativePath' and near(unused_result['combined'],primary['combined']))
    bpy.data.materials.remove(unused)
    # Original Cycles includes its discrete Blackman-Harris CDF even at sample0.
    # Compare the frozen stock renderer's Position result, not an ideal .5 pixel
    # or the candidate's observed output. The same 3e-6 tolerance is unchanged.
    check('native_camera_raster_and_original_filter_reference',near(e['position'],reference['position'],3e-6))
    # Every output pixel is traced from the original native camera into the same
    # native Film layout. This is a generated analytical emission fixture, not
    # the required lighting/nonlocal/shadow acceptance matrix or two Beauties.
    image_samples=capture('native_camera_full_emission_image',[(x,y,0) for y in range(16) for x in range(16)])
    check('native_film_all_256_pixels_complete',len(image_samples)==256 and all(r['status']=='CompleteNativePath' for r in image_samples))
    check('native_film_full_image_analytic_rgba',all(near(r['combined'],(.4,.8,1.4,1)) for r in image_samples))
    image=bpy.data.images.new('NativeHybridEmissionFilm',width=16,height=16,alpha=True,float_buffer=True)
    image.pixels.foreach_set([c for r in image_samples for c in r['combined']])
    image.filepath_raw=str(root/'native-emission-film.exr');image.file_format='OPEN_EXR';image.save()
    report['native_film_image']={'path':str(root/'native-emission-film.exr'),'linear_analytic_fixture':True,'samples_per_pixel':1}
    check('native_film_exr_saved',(root/'native-emission-film.exr').is_file())
    for mode in (1,2):
        barrier=mode;cancelled=capture('waiting_barrier_'+str(mode))[0];e=ev_event(cancelled)[0]
        check('waiting_barrier_'+str(mode)+'_old_completion_rejected',cancelled['status']=='CancelledWaitingEeveeOldResultRejected' and e['stale_result_rejected'])
        check('waiting_barrier_'+str(mode)+'_no_native_film_write',near(cancelled['combined'][:3],(0,0,0)) and e['native_state_untouched'] and not e['resumed_once'])
        if mode==2:check('waiting_actual_common_scene_resync_epoch',e['invalidated_by_epoch']>cancelled['epoch'])
    barrier=0;restart=capture('restart_after_waiting_epoch_change')[0]
    check('restart_native_film_matches_fresh',restart['status']=='CompleteNativePath' and near(restart['combined'],primary['combined']))
    ev_graph['EEVEE'][0].inputs['Color'].default_value=(.6,.1,.3,1)
    changed=capture('actual_ev_graph_update')[0]
    check('updated_real_gpu_radiance',changed['epoch']>primary['epoch'] and near(changed['combined'],(1.2,.2,.6,1)))
    # A real native Cycles mirror sends the camera path to an EV target outside
    # the primary camera frustum. No user-specified ray or Glossy label exists.
    clear_surfaces();mirror,_=material('CY_native_mirror','CYCLES','MIRROR',(1,1,1))
    plane('Mirror',(0,0,0),(0,math.pi/4,0),mirror)
    ev_graph['EEVEE'][0].inputs['Color'].default_value=(.2,.4,.7,1)
    target=plane('EV_offscreen_target',(3,0,0),(0,-math.pi/2,0),ev)
    reflection=capture('native_mirror_to_offscreen_ev',[(8,8,0),(9,8,0),(8,9,1)])
    for i,r in enumerate(reflection):
        check('mirror_'+str(i)+'_complete',r['status']=='CompleteNativePath')
        events=r['events'];check('mirror_'+str(i)+'_actual_ev_hit_present',len(ev_event(r))==1);e=ev_event(r)[0]
        check('mirror_'+str(i)+'_actual_native_bounce',events[0]['backend']==2 and events[0]['status']=='ExecutedNativeCyclesSurface' and e['bounce']==1 and e['glossy_bounce']==1)
        check('mirror_'+str(i)+'_real_offscreen_hit',abs(e['position'][0]-3)<2e-5 and e['direction'][0]>.9)
        check('mirror_'+str(i)+'_state_and_film',e['native_state_untouched'] and e['resumed_once'] and near(r['combined'][:3],tuple(x*y for x,y in zip(e['throughput'],(.4,.8,1.4)))))
        check('mirror_'+str(i)+'_rng_pdf_preserved',e['rng_offset']>events[0]['rng_offset'] and e['mis_pdf']>0 and e['min_pdf']>0 and e['dP']>=0 and e['dD']>=0)
    check('target_really_outside_camera_frustum',abs(target.location.x/5)>math.tan(cam.data.angle_x/2))
    # UV must come from the real secondary triangle, not the cached primary pixel.
    tex=ev.node_tree.nodes.new('ShaderNodeTexCoord');ev.node_tree.links.new(tex.outputs['UV'],ev_graph['EEVEE'][0].inputs['Color'])
    uv=capture('native_secondary_uv',[(8,8,0),(9,8,0)])
    for i,r in enumerate(uv):
        e=ev_event(r)[0];local=target.matrix_world.inverted()@Vector(e['position'])
        expected=(2*(local.x/4+.5),2*(local.y/4+.5),0)
        check('secondary_uv_'+str(i)+'_analytic_original_graph',near(e['radiance'],expected,1e-5) and near(r['combined'][:3],tuple(x*y for x,y in zip(e['throughput'],expected)),1e-5))
    check('two_secondary_points_not_same_cached_color',not near(ev_event(uv[0])[0]['radiance'],ev_event(uv[1])[0]['radiance']))
    ev.node_tree.links.remove(ev_graph['EEVEE'][0].inputs['Color'].links[0])
    # Original CY Glass closures (not Transparent) generate two actual
    # transmission bounces. Some stochastic samples physically reflect.
    clear_surfaces();glass,_=material('CY_original_glass','CYCLES','GLASS',(1,1,1))
    plane('GlassLayer1',(0,0,2),(0,0,0),glass,size=20);plane('GlassLayer2',(0,0,1),(0,0,0),glass,size=20)
    plane('EV_through_two_glasses',(0,0,0),(0,0,0),ev,size=20)
    glasses=capture('native_two_glass_layers',[(8,8,s) for s in range(8)])
    passed=[r for r in glasses if ev_event(r)]
    check('native_glass_positive_path_exists',bool(passed))
    for i,r in enumerate(passed):
        e=ev_event(r)[0];check('glass_'+str(i)+'_two_actual_transmissions',e['bounce']>=2 and e['transmission_bounce']>=2 and e['transparent_bounce']==0)
        check('glass_'+str(i)+'_native_film_and_resume',r['status']=='CompleteNativePath' and e['resumed_once'] and e['native_state_untouched'] and near(r['combined'][:3],tuple(x*y for x,y in zip(e['throughput'],(.4,.8,1.4))),2e-5))
    # Required remaining NPR/nonlocal sequences are not claimed by this local
    # fixture. These 48 real mirror frames specifically regress native path,
    # evaluated target transform, original GPU uniforms and epoch freshness.
    clear_surfaces();plane('AnimatedNativeMirror',(0,0,0),(0,math.pi/4,0),mirror)
    animated_target=plane('AnimatedOffscreenEV',(3,0,0),(0,-math.pi/2,0),ev)
    previous_epoch=0
    for frame in range(1,49):
        scene.frame_set(frame);animated_target.location.x=3+.1*math.sin(frame*.2)
        color=(.1+.003*frame,.2+.001*frame,.3+.002*frame)
        ev_graph['EEVEE'][0].inputs['Color'].default_value=(*color,1)
        r=capture('native_mirror_frame_'+str(frame))[0];e=ev_event(r)[0]
        expected=tuple(2*x for x in color)
        check('native_mirror_frame_'+str(frame)+'_fresh_epoch',r['epoch']>previous_epoch);previous_epoch=r['epoch']
        check('native_mirror_frame_'+str(frame)+'_actual_transform_and_graph',abs(e['position'][0]-animated_target.location.x)<2e-5 and near(e['radiance'],expected,1e-5))
        check('native_mirror_frame_'+str(frame)+'_original_path_and_film',r['status']=='CompleteNativePath' and e['bounce']==1 and e['glossy_bounce']==1 and e['resumed_once'] and e['native_state_untouched'] and near(r['combined'][:3],tuple(x*y for x,y in zip(e['throughput'],expected)),2e-5))
    ev_graph['EEVEE'][0].inputs['Color'].default_value=(.2,.4,.7,1);scene.frame_set(1)
    # EV transparent continuation then CY original emission in the SAME Film.
    clear_surfaces();trans,_=material('EV_original_transparency','EEVEE','TRANSPARENT',(.2,.5,.8))
    cy,_=material('CY_original_emission','CYCLES','EMISSION',(.5,.25,1),1)
    plane('EV_transmission',(0,0,1),(0,0,0),trans);plane('CY_behind',(0,0,0),(0,0,0),cy)
    continued=capture('ev_transparent_resume_to_native_cy')[0]
    check('ev_cy_same_native_film',continued['status']=='CompleteNativePath' and near(continued['combined'],(.1,.125,.8,1)))
    check('ev_cy_transparent_native_rng_and_depth',len(continued['events'])==2 and continued['events'][1]['backend']==2 and continued['events'][1]['transparent_bounce']==1 and continued['events'][1]['rng_offset']>continued['events'][0]['rng_offset'])
    transparent_node=next(n for n in trans.node_tree.nodes if n.bl_idname=='ShaderNodeBsdfTransparent')
    transparent_node.inputs['Color'].default_value=(1.5,.5,.25,1)
    hdr=capture('ev_raw_hdr_transparency_to_native_cy')[0]
    check('original_hdr_rgb_not_unit_clamped',hdr['status']=='CompleteNativePath' and near(hdr['combined'],(.75,.125,.25,1)))
    check('hdr_raw_response_separate_from_coverage',near(ev_event(hdr)[0]['transmittance'],(1.5,.5,.25)))
    # The backend itself is evaluated at the exact render sample frame. Each
    # output is truly executed in the selected adapter; reverse-order requests
    # cannot reuse the previous backend's metadata, resources or Film.
    clear_surfaces();animated=plane('BackendAnimatedNativePath',(0,0,0),(0,0,0),ev)
    for frame,backend in ((1,'EEVEE'),(24,'CYCLES'),(48,'EEVEE')):
        scene.frame_set(frame);ev.hybrid_backend=backend;ev.keyframe_insert('hybrid_backend',frame=frame)
    for index,(frame,subframe,backend) in enumerate(((24,0,'CYCLES'),(23,.999,'EEVEE'),(48,0,'EEVEE'),(47,.999,'CYCLES'),(1,0,'EEVEE'),(24,.001,'CYCLES'))):
        scene.frame_set(frame,subframe=subframe)
        r=capture('native_backend_switch_'+str(index))[0];e=r['events'][0]
        expected=(.4,.8,1.4,1) if backend=='EEVEE' else (9,0,9,1)
        check('native_backend_switch_'+str(index)+'_actual_adapter_and_output',r['status']=='CompleteNativePath' and e['backend']==(1 if backend=='EEVEE' else 2) and near(r['combined'],expected,1e-5))
    ev.animation_data_clear();ev.hybrid_backend='EEVEE';scene.frame_set(1)
    # Missing lighting remains an explicit negative, never opaque default black.
    diff,_=material('EV_requires_real_lighting','EEVEE','DIFFUSE');animated.data.materials[0]=diff
    no_light=capture('ev_lighting_not_fake_supported')[0]
    check('unlit_ev_bsdf_not_default_black_success',no_light['status']=='EeveeSurfaceLightingServiceUnavailable' and not ev_event(no_light)[0]['resumed_once'])
    world=bpy.data.worlds.new('World_requires_explicit_owner');scene.world=world
    capture('world_owner_not_silently_assigned',error='WorldOwnershipUnavailable');scene.world=None
    lamp=bpy.data.objects.new('Light_requires_shadow_owner',bpy.data.lights.new('Light_requires_shadow_owner','POINT'))
    scene.collection.objects.link(lamp);lamp.location=(0,0,4);lamp.data.energy=1000
    capture('light_shadow_owner_not_silently_assigned',error='LightOwnershipAndShadowServiceUnavailable');bpy.data.objects.remove(lamp,do_unlink=True)
    scene.cycles.device='GPU';capture('gpu_fallback_forbidden',error='explicit CPU');scene.cycles.device='CPU'
    capture('invalid_native_pixel',[(99,8,0)],error='out of bounds')
    check('native_test_settings_not_silently_changed',settings==(scene.render.engine,scene.cycles.samples,scene.cycles.max_bounces,scene.cycles.transparent_max_bounces,scene.render.resolution_percentage))
    report['status']='PASS_REAL_NATIVE_PATH_EMISSION_TRANSPARENCY_SUBCHECKS_NOT_P1_COMPLETE'
except Exception:
    report['status']='FAILED';report['traceback']=traceback.format_exc();raise
finally:
    report['pass_count']=sum(c['passed'] for c in report['checks']);(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('BLENDERPP_NATIVE_PATH_RESULT',report['status'],report['pass_count'])
