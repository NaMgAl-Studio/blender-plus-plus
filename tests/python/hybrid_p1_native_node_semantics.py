"""Actual native Cycles BSDF paths execute the two persistent EV node profiles.
These are defined Light Path socket/Film subchecks, not all P1 NPR/nonlocal acceptance.
"""
import argparse, datetime, hashlib, json, math, sys, traceback, uuid
from pathlib import Path
import bpy, _cycles
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
report={'status':'RUNNING','scope':'Actual mirror/offscreen and two-Glass original CY BSDF -> both EV node profiles -> same native Film. NOT all32x48/nonlocal or full P1','binary':bpy.app.binary_path,'binary_sha256':hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),'checks':[],'captures':[]}
pixels=[];received=[]
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_NATIVE_PROFILE';bl_label='Native node profile path subchecks';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append({'mode':dg.mode,'results':_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),pixels,0)})
        except Exception as e:received.append({'error':str(e),'traceback':traceback.format_exc()})
def check(name,value):
    report['checks'].append({'name':name,'passed':bool(value)})
    if not value:raise AssertionError(name)
def near(v,e,tol=3e-6):return len(v)==len(e) and all(abs(x-y)<=tol for x,y in zip(v,e))
def capture(name,requests):
    pixels[:]=requests;n=len(received);bpy.ops.render.render();check(name+'_callback',len(received)==n+1);data=received[-1]
    path=root/(name+'.json');path.write_text(json.dumps(data,indent=2),encoding='utf-8');report['captures'].append(str(path))
    check(name+'_no_error','error' not in data);check(name+'_RENDER',data['mode']=='RENDER');check(name+'_all_paths_returned',len(data['results'])==len(requests));return data['results']
def plane(name,location,rotation,mat,size=20):
    bpy.ops.mesh.primitive_plane_add(size=size,location=location,rotation=rotation);ob=bpy.context.object;ob.name=name;ob.data.materials.append(mat);return ob
def cy_material(name,node_type):
    m=bpy.data.materials.new(name);m.hybrid_backend='CYCLES';m.node_tree.nodes.clear();n=m.node_tree.nodes.new(node_type);n.inputs['Color'].default_value=(1,1,1,1);n.inputs['Roughness'].default_value=0
    if node_type=='ShaderNodeBsdfGlass':n.inputs['IOR'].default_value=1.45
    out=m.node_tree.nodes.new('ShaderNodeOutputMaterial');out.target='CYCLES';m.node_tree.links.new(n.outputs[0],out.inputs['Surface']);return m
# Ray Length is compared between profiles for the exact same native path. Its
# absolute value is covered by independent labelled GPU probes, not calibrated
# here from the candidate. All other sockets have fixed analytical expectations.
outputs=['Is Camera Ray','Is Shadow Ray','Is Diffuse Ray','Is Glossy Ray','Is Singular Ray','Is Reflection Ray','Is Transmission Ray','Is Volume Scatter Ray','Ray Length','Ray Depth','Diffuse Depth','Glossy Depth','Transparent Depth','Transmission Depth','Portal Depth']
def expected(profile,mode,index):
    if index==8:return None
    bounce=1 if mode=='mirror' else 2
    if profile=='SOURCE_COMPATIBLE':values=[0,0,0,1,1,1,1,0,None,bounce,0,bounce,0,bounce,0]
    else:values=[0,0,0,1,1,int(mode=='mirror'),int(mode=='glass'),0,None,bounce,0,int(mode=='mirror'),0,0 if mode=='mirror' else 2,0]
    return values[index]
try:
    bpy.ops.wm.read_factory_settings(use_empty=True);bpy.utils.register_class(Capture);scene=bpy.context.scene;scene.render.engine=Capture.bl_idname
    check('native_test_engine_id_fits_scene_DNA_and_is_selected',len(Capture.bl_idname)<32 and scene.render.engine==Capture.bl_idname)
    scene.render.resolution_x=scene.render.resolution_y=16;scene.render.resolution_percentage=100;scene.world=None
    scene.cycles.device='CPU';scene.cycles.samples=64;scene.cycles.use_adaptive_sampling=False;scene.cycles.use_denoising=False
    scene.cycles.max_bounces=scene.cycles.glossy_bounces=scene.cycles.transmission_bounces=12;scene.cycles.transparent_max_bounces=16
    scene.cycles.use_light_tree=False;scene.cycles.use_pixel_jitter=False;scene.cycles.pixel_filter_type='BLACKMAN_HARRIS';scene.cycles.filter_width=1.5
    cam=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));scene.collection.objects.link(cam);cam.location.z=5;cam.data.lens=50;scene.camera=cam
    ev=bpy.data.materials.new('ActualEVLightPathBothProfiles');ev.hybrid_backend='EEVEE';nodes=ev.node_tree.nodes;links=ev.node_tree.links;nodes.clear()
    lp=nodes.new('ShaderNodeLightPath');emission=nodes.new('ShaderNodeEmission');emission.inputs['Strength'].default_value=1
    output=nodes.new('ShaderNodeOutputMaterial');output.target='EEVEE';links.new(emission.outputs[0],output.inputs['Surface'])
    # Poisoned opposite output is retained. No graph translation is permitted.
    poison=nodes.new('ShaderNodeEmission');poison.inputs['Color'].default_value=(9,0,9,1);opposite=nodes.new('ShaderNodeOutputMaterial');opposite.target='CYCLES';links.new(poison.outputs[0],opposite.inputs['Surface'])
    mirror=cy_material('ActualCYMirror','ShaderNodeBsdfAnisotropic');glass=cy_material('ActualCYTwoGlass','ShaderNodeBsdfGlass')
    settings=(scene.render.engine,scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage,scene.cycles.samples,scene.cycles.max_bounces,scene.cycles.transparent_max_bounces,len(nodes))
    paired={};differences=0;paths_by_mode={}
    for mode in ('mirror','glass'):
        for ob in list(scene.objects):
            if ob.type=='MESH':bpy.data.objects.remove(ob,do_unlink=True)
        if mode=='mirror':
            plane('NativeCYMirror',(0,0,0),(0,math.pi/4,0),mirror,size=4)
            target=plane('EVOutsidePrimaryFrustum',(3,0,0),(0,-math.pi/2,0),ev,size=4)
            requests=[(8,8,0),(9,8,0),(8,9,1)]
            check('native_target_outside_primary_frustum',abs(target.location.x/5)>math.tan(cam.data.angle_x/2))
        else:
            plane('ActualGlass1',(0,0,2),(0,0,0),glass);plane('ActualGlass2',(0,0,1),(0,0,0),glass);plane('EVAfterTwoGlasses',(0,0,0),(0,0,0),ev)
            requests=[(8,8,s) for s in range(16)]
        for profile in ('SOURCE_COMPATIBLE','ENHANCED'):
            ev.hybrid_node_semantics=profile
            for index,socket in enumerate(outputs):
                for link in list(emission.inputs['Color'].links):links.remove(link)
                links.new(lp.outputs[socket],emission.inputs['Color']);name=mode+'_'+profile+'_'+str(index);results=capture(name,requests)
                selected=[]
                for path_index,r in enumerate(results):
                    check(name+'_'+str(path_index)+'_native_complete',r['status']=='CompleteNativePath')
                    events=[e for e in r['events'] if e['backend']==1 and not e['shadow_event']]
                    if not events:continue
                    check(name+'_'+str(path_index)+'_one_actual_ev_surface',len(events)==1);e=events[0]
                    # Fixed positive class is exactly one mirror reflection or
                    # two actual Glass transmissions, not a labelled input ray.
                    if mode=='glass' and not (e['bounce']==2 and e['transmission_bounce']==2 and e['glossy_bounce']==0):continue
                    selected.append(path_index);prefix=name+'_'+str(path_index)
                    expected_counts=[1,0,0,1,0,0,0] if mode=='mirror' else [2,0,0,0,2,0,0]
                    check(prefix+'_original_cycles_BSDF_chain',len([c for c in r['events'] if c['backend']==2 and not c['shadow_event']])==expected_counts[0] and r['events'][0]['status']=='ExecutedNativeCyclesSurface')
                    check(prefix+'_true_path_flags_and_depths',e['node_visibility']==(8 if mode=='mirror' else 10) and e['node_flags']==(3 if mode=='mirror' else 2) and list(e['node_bounces'])==expected_counts)
                    check(prefix+'_profile_stable_and_native_resume',e['node_semantics']==(0 if profile=='SOURCE_COMPATIBLE' else 1) and e['material_id']==ev.session_uid and e['native_state_untouched'] and e['resumed_once'])
                    check(prefix+'_native_derivatives_rng_pdf',e['rng_offset']>r['events'][0]['rng_offset'] and e['mis_pdf']>0 and e['min_pdf']>0 and e['dP']>=0 and e['dD']>=0)
                    scalar=expected(profile,mode,index)
                    if scalar is not None:check(prefix+'_independent_socket_value',near(e['radiance'],(scalar,scalar,scalar)))
                    else:check(prefix+'_ray_length_finite_nonzero',all(math.isfinite(c) and c>0 for c in e['radiance']))
                    check(prefix+'_single_native_Film_value',near(r['combined'][:3],tuple(t*c for t,c in zip(e['throughput'],e['radiance']))))
                    key=(mode,index,path_index)
                    if profile=='SOURCE_COMPATIBLE':paired[key]=e
                    else:
                        old=paired[key];check(prefix+'_profile_does_not_change_internal_transport',old['node_visibility']==e['node_visibility'] and old['node_flags']==e['node_flags'] and old['node_bounces']==e['node_bounces'] and near(old['position'],e['position']) and near(old['direction'],e['direction']) and near(old['throughput'],e['throughput']) and old['rng_offset']==e['rng_offset'] and old['mis_pdf']==e['mis_pdf'])
                        if scalar is None:check(prefix+'_same_actual_ray_length_between_profiles',near(old['radiance'],e['radiance']))
                        if not near(old['radiance'],e['radiance']):differences+=1
                check(name+'_canonical_actual_path_positive',bool(selected))
                if mode not in paths_by_mode:paths_by_mode[mode]=selected
                check(name+'_same_native_paths_for_all_profiles_sockets',selected==paths_by_mode[mode])
                check(name+'_settings_and_graph_not_replaced',settings==(scene.render.engine,scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage,scene.cycles.samples,scene.cycles.max_bounces,scene.cycles.transparent_max_bounces,len(nodes)))
    check('both_profiles_intentionally_differ_but_transport_unchanged',differences>0);report['canonical_paths']=paths_by_mode;report['profile_socket_differences']=differences
    report['status']='PASS_ACTUAL_NATIVE_NODE_PROFILES_NOT_FULL_P1'
except Exception:
    report['status']='FAILED';report['traceback']=traceback.format_exc();raise
finally:
    report['pass_count']=sum(c['passed'] for c in report['checks']);(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print('BLENDERPP_NATIVE_NODE_PROFILE_RESULT',report['status'],report['pass_count'])
