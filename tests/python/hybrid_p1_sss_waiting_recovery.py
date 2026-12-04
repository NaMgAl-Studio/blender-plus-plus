"""Real SSS GPU work while a native parent is cancelled/stale, then fresh restart.
All64 retained for generation barriers1/2, same-process restart and realcold.
Additional allow-listed real geometry barrier3 uses its required single path.
Not actual UI cancellation, full32x48/formalquality or full P1.
"""
import argparse,hashlib,json,math,sys,traceback
from pathlib import Path
import bpy,_cycles
from mathutils import Matrix
p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--profile',choices=('SOURCE_COMPATIBLE','ENHANCED'),required=True);p.add_argument('--path-kind',choices=('camera','mirror','twoGlass'),required=True);a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
report=dict(status='RUNNING',scope='Actualnativeparent SSS full64 gen1/2 waitcancel and allowlisted singlepath realgeometry3 restart only; NOT UIcancel/nonlocal32x48/fullP1',profile=a.profile,path_kind=a.path_kind,binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[])
received=[];gap=0;barrier=0;requests=[(8,7,i) for i in range(64)]
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_SSS_WAIT_RECOVERY';bl_label='Real SSS wait cancel recovery';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(dict(mode=dg.mode,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),requests,barrier,2,1,None,1,gap)))
        except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def check(n,v):
    report['checks'].append(dict(name=n,passed=bool(v)))
    if not v:raise AssertionError(n)
def mat(name, backend, kind, profile):
    m = bpy.data.materials.new(name)
    m.hybrid_backend = backend
    m.hybrid_node_semantics = profile
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.clear()
    shader = nodes.new({'SSS': 'ShaderNodeSubsurfaceScattering', 'MIRROR': 'ShaderNodeBsdfAnisotropic', 'GLASS': 'ShaderNodeBsdfGlass', 'TRANSPARENT': 'ShaderNodeBsdfTransparent'}[kind])
    output = nodes.new('ShaderNodeOutputMaterial')
    output.target = backend
    links.new(shader.outputs[0], output.inputs['Surface'])
    if kind == 'SSS':
        shader.inputs['Color'].default_value = (.5, .2, .1, 1)
        shader.inputs['Scale'].default_value = 2.
        shader.inputs['Radius'].default_value = (1., .35, .12)
    elif kind in ('MIRROR', 'GLASS'):
        shader.inputs['Color'].default_value = (1, 1, 1, 1)
        shader.inputs['Roughness'].default_value = 0
        if kind == 'GLASS':
            shader.inputs['IOR'].default_value = 1.45
    else:
        shader.inputs['Color'].default_value = (.2, .5, .8, 1)
    wrong = nodes.new('ShaderNodeOutputMaterial')
    wrong.target = 'CYCLES' if backend == 'EEVEE' else 'EEVEE'
    sentinel = nodes.new('ShaderNodeEmission')
    sentinel.inputs['Color'].default_value = (8, 0, 8, 1)
    links.new(sentinel.outputs[0], wrong.inputs['Surface'])
    return m, shader

def plane(name, vertices, material, mirror):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], [(0, 1, 2, 3)])
    mesh.update()
    ob = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(ob)
    mesh.materials.append(material)
    if mirror:
        ob.location = (3, 0, 0)
        ob.rotation_euler = (0, -math.pi/2, 0)
    return ob


def fixture(location_x=0):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s=bpy.context.scene;s.render.engine=Capture.bl_idname;s.world=None;s.render.resolution_x=s.render.resolution_y=16;s.render.resolution_percentage=100;s.cycles.device='CPU';s.cycles.samples=s.eevee.taa_render_samples=64;s.cycles.seed=11
    s.cycles.use_adaptive_sampling=s.cycles.use_denoising=s.cycles.use_light_tree=s.cycles.use_pixel_jitter=False;s.cycles.pixel_filter_type='BLACKMAN_HARRIS';s.cycles.filter_width=1.5
    s.cycles.max_bounces=s.cycles.diffuse_bounces=s.cycles.glossy_bounces=s.cycles.transmission_bounces=s.cycles.volume_bounces=12;s.cycles.transparent_max_bounces=16;s.cycles.sample_clamp_direct=s.cycles.sample_clamp_indirect=s.eevee.clamp_surface_direct=s.eevee.clamp_surface_indirect=0
    camera=bpy.data.objects.new('IdentityCamera',bpy.data.cameras.new('IdentityCamera'));s.collection.objects.link(camera);camera.location=(0,0,5);camera.data.lens=50;camera.data.sensor_width=36;s.camera=camera
    rm,rss=mat('OriginalMappingRootSSS','EEVEE','SSS',a.profile);nm,nss=mat('OriginalMappingNeighbourSSS','EEVEE','SSS',a.profile);nss.inputs['Color'].default_value=(.03,.9,.04,1)
    root_ob=plane('OriginalMappingRoot',[(-2,-2,0),(.65,-2,0),(.65,2,0),(-2,2,0)],rm,a.path_kind=='mirror')
    neighbour=plane('OriginalMappingNeighbour',[(.65,-2,0),(2,-2,0),(2,2,0),(.65,2,0)],nm,a.path_kind=='mirror')
    mixed=False;negative=False;root_instanced=False;neighbour_instanced=False
    if mixed:
        # Same mesh, actual adjacent EV SSS and native CY diffuse material slots.
        # Preserve real faces, not coincident faces or a converted EV alternate.
        strip=bpy.data.materials.new('NativeCYAdjacentSlot');strip.hybrid_backend='CYCLES';strip.hybrid_node_semantics=a.profile;nn,ll=strip.node_tree.nodes,strip.node_tree.links;nn.clear();diff=nn.new('ShaderNodeBsdfDiffuse');diff.inputs['Color'].default_value=(.02,.3,.8,1);out=nn.new('ShaderNodeOutputMaterial');out.target='CYCLES';ll.new(diff.outputs[0],out.inputs['Surface']);bad=nn.new('ShaderNodeOutputMaterial');bad.target='EEVEE';em=nn.new('ShaderNodeEmission');em.inputs['Color'].default_value=(8,0,8,1);ll.new(em.outputs[0],bad.inputs['Surface'])
        me=root_ob.data;me.clear_geometry();me.from_pydata([(-2,-2,0),(.65,-2,0),(.65,2,0),(-2,2,0),(1.2,-2,0),(1.2,2,0)],[],[(0,1,2,3),(1,4,5,2)]);me.materials.append(strip);me.polygons[0].material_index=0;me.polygons[1].material_index=1;me.update()
        ne=neighbour.data;ne.vertices[0].co.x=ne.vertices[3].co.x=1.2;ne.update()
    if negative:
        root_ob.scale=neighbour.scale=(-1.4,.7,1)
    root_ob.name='BLENDERPP_TEST_WAIT_GEOMETRY'
    root_ob.location.x+=location_x
    root_parents=None;neighbour_parents=None
    if neighbour_instanced:neighbour_parents=pair_collection([neighbour],'ActualCoincidentSSSNeighbour',False)
    if root_instanced:root_parents=pair_collection([root_ob,neighbour],'ActualSSSRootCollection',True)
    if a.path_kind=='mirror':
        mm,_=mat('ActualMappingCYMirror','CYCLES','MIRROR',a.profile);bpy.ops.mesh.primitive_plane_add(size=4,rotation=(0,math.pi/4,0));bpy.context.object.data.materials.append(mm)
    elif a.path_kind=='twoGlass':
        for z in (3,2):
            gm,_=mat('ActualMappingCYGlass'+str(z),'CYCLES','GLASS',a.profile);bpy.ops.mesh.primitive_plane_add(size=4,location=(0,0,z));bpy.context.object.data.materials.append(gm)
    lamp=bpy.data.objects.new('IdentityArea',bpy.data.lights.new('IdentityArea','AREA'));s.collection.objects.link(lamp);lamp.location=(1.3,-1.1,1.8) if a.path_kind=='mirror' else (1.6,-1.1,1.8);original_aim=root_ob.location.copy();original_aim.x-=location_x;lamp.rotation_euler=(original_aim-lamp.location).to_track_quat('-Z','Y').to_euler();lamp.data.energy=300;lamp.data.shape='SQUARE';lamp.data.size=.3
    cm,_=mat('ActualMappingCYColoredCaster','CYCLES','TRANSPARENT',a.profile);bpy.ops.mesh.primitive_cube_add(size=.45,location=((2.35,.15,.55) if a.path_kind=='mirror' else (.55,.15,.65)));bpy.context.object.data.materials.append(cm)

    return s,root_ob,neighbour,rss,nss

def capture(tag):
    before=len(received);bpy.ops.render.render();check(tag+'_one_actual_RENDER',len(received)==before+1);d=received[-1];f=root/(tag+'.json');f.write_text(json.dumps(d,indent=2),encoding='utf8');report['captures'].append(dict(path=str(f),sha256=hashlib.sha256(f.read_bytes()).hexdigest()));check(tag+'_all_requested_native_paths_no_exception',d.get('mode')=='RENDER' and 'error' not in d and len(d['results'])==len(requests));return d['results']
def ev(q):return [e for e in q['events'] if e['backend']==1 and not e['shadow_event']]
def validate_sss(tag,qs,cancelled=False,real_geometry=False):
    positives=[]
    for i,q in enumerate(qs):
        events=ev(q)
        if not events:
            check(tag+str(i)+'_nonEV_branch_native_terminal',q['status']=='CompleteNativePath');continue
        positives.append(i);check(tag+str(i)+'_correct_actual_parent_terminal',q['status']==('CancelledWaitingEeveeOldResultRejected' if cancelled else 'CompleteNativePath'))
        for e in events:
            check(tag+str(i)+'_actual_originalSSS16_UINT32_and_nonemptyjoint',e['native_subsurface_neighbourhood'] and e['subsurface_sample_len']==16 and e['subsurface_object_id_bits']==e['subsurface_transport_bits']==32 and len(e['subsurface_object_ids'])==256 and e['joint_visibility_replayed'] and bool(e['joint_samples']) and len(e['joint_samples'])==len(e['subsurface_shadow_receivers'])==e['joint_shadow_segment_count'])
            check(tag+str(i)+'_real_reserved_resources_scratch_current_parent',e['source_view_reserved_resources']==gap and e['subsurface_object_ids'][7*16+8]==(e['source_view_resource_id']&0x7fffffff) and (not gap or max(e['subsurface_object_ids'])>65535))
            if cancelled:
                check(tag+str(i)+'_stale_old_result_not_consumed_or_Film_written',e['stale_result_rejected'] and e['native_state_untouched'] and not e['resumed_once'] and all(v==0 for v in q['combined'][:3]))
                if barrier in (2,3):check(tag+str(i)+'_actual_new_epoch',e['invalidated_by_epoch']>q['epoch'])
                if real_geometry:check(tag+str(i)+'_actual_geometry_update_context_released',e['waiting_context_released'] and e['waiting_geometry_changed'] and tuple(e['waiting_geometry_delta'])==(.125,0,0))
            else:check(tag+str(i)+'_actual_native_resume_once',e['native_state_untouched'] and e['resumed_once'] and all(math.isfinite(v) for v in e['radiance']) and any(v>0 for v in e['radiance']))
            if a.path_kind=='mirror':check(tag+str(i)+'_true_native_glossy',e['bounce']>=1 and e['glossy_bounce']>=1)
            if a.path_kind=='twoGlass':check(tag+str(i)+'_true_native_twoGlass',e['bounce']>=2 and e['transmission_bounce']>=2)
    check(tag+'_actualSSS_positive_paths_retained',bool(positives));return positives
try:
    bpy.utils.register_class(Capture)
    for requested_gap in (0,65535):
        gap=requested_gap;s,target,neighbour,rss,nss=fixture();barrier=0;tag='low' if gap==0 else 'high';baseline=capture(tag+'_baseline');validate_sss(tag+'_baseline',baseline)
        for action in (1,2):
            barrier=action;old=capture(tag+'_waiting_'+str(action));validate_sss(tag+'_waiting_'+str(action),old,True)
            barrier=0;fresh=capture(tag+'_restart_'+str(action));validate_sss(tag+'_restart_'+str(action),fresh)
            check(tag+'_all64_restart'+str(action)+'_exact_clean_Film',len(fresh)==len(baseline)==64 and all(x['combined']==y['combined'] for x,y in zip(fresh,baseline)))
        requests[:]=[(8,7,0)];barrier=3;old=capture(tag+'_actual_geometry_wait');validate_sss(tag+'_actual_geometry_wait',old,True,True);check(tag+'_whitelisted_original_target_really_moved',abs(target.location.x-(3.125 if a.path_kind=='mirror' else .125))<1e-6)
        barrier=0;requests[:]=[(8,7,i) for i in range(64)];moved=capture(tag+'_changed_geometry_restart');validate_sss(tag+'_changed_geometry_restart',moved)
        s,target,neighbour,rss,nss=fixture(.125);clean=capture(tag+'_clean_changed_geometry_reference');validate_sss(tag+'_clean_changed_geometry_reference',clean)
        check(tag+'_all64_changed_geometry_restart_exact_clean_Film',all(x['combined']==y['combined'] for x,y in zip(clean,moved)))
        check(tag+'_original_SSS_graph_samples_bounces_resolution_kept',rss.bl_idname==nss.bl_idname=='ShaderNodeSubsurfaceScattering' and s.cycles.samples==s.eevee.taa_render_samples==64 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and s.render.resolution_x==s.render.resolution_y==16)
    report['status']='PASS_ACTUAL_SSS_WAIT_CANCEL_EPOCH_GEOMETRY_RECOVERY_COMPONENT_CASE_NOT_UI_OR_P1'
except Exception:report.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    report.update(script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),pass_count=sum(c['passed'] for c in report['checks']));(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    if Capture.is_registered:bpy.utils.unregister_class(Capture)
print('BLENDERPP_SSS_WAITING_RECOVERY',report['status'],report['pass_count'])
