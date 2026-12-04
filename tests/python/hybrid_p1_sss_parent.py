"""Real CPU CY camera/mirror/twoGlass -> original raster/SSS16 -> same parent Film.
All64 paths in6 component cases. Not all32x48/formal quality/complete nonlocal/P1.
No manually supplied Glossy/Transmission ray labels, reference buffers or Beauty.
"""
import argparse,datetime,hashlib,json,math,sys,traceback,uuid
from pathlib import Path
import bpy,_cycles
from mathutils import Vector
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root');a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
r=dict(status='RUNNING',scope='Actual native CY parent basic opaqueSSS original raster/deferred jointshadows/SSS16 only; NOT complete32x48/dual180/formalquality/P1',binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[],positive_samples={});received=[];barrier=0
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_REAL_SSS_PARENT';bl_label='Actual native parent SSS';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(dict(mode=dg.mode,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,7,i) for i in range(64)],barrier,2,1)))
        except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def check(n,v):
    r['checks'].append(dict(name=n,passed=bool(v)))
    if not v:raise AssertionError(n)
def material(name,backend,kind):
    m=bpy.data.materials.new(name);m.hybrid_backend=backend;n=m.node_tree.nodes;l=m.node_tree.links;n.clear()
    typ={'SSS':'ShaderNodeSubsurfaceScattering','MIRROR':'ShaderNodeBsdfAnisotropic','GLASS':'ShaderNodeBsdfGlass','TRANSPARENT':'ShaderNodeBsdfTransparent'}[kind];node=n.new(typ);out=n.new('ShaderNodeOutputMaterial');out.target=backend;l.new(node.outputs[0],out.inputs['Surface'])
    if kind=='SSS':node.inputs['Color'].default_value=(.5,.2,.1,1);node.inputs['Scale'].default_value=2.;node.inputs['Radius'].default_value=(1,.35,.12)
    elif kind in ('MIRROR','GLASS'):
        node.inputs['Color'].default_value=(1,1,1,1);node.inputs['Roughness'].default_value=0
        if kind=='GLASS':node.inputs['IOR'].default_value=1.45
    else:node.inputs['Color'].default_value=(.2,.5,.8,1)
    wrong=n.new('ShaderNodeOutputMaterial');wrong.target='CYCLES' if backend=='EEVEE' else 'EEVEE';em=n.new('ShaderNodeEmission');em.inputs['Color'].default_value=(8,0,8,1);l.new(em.outputs[0],wrong.inputs['Surface']);return m,node
try:
    bpy.utils.register_class(Capture)
    for profile in ('SOURCE_COMPATIBLE','ENHANCED'):
        for mode in ('camera','mirror','twoGlass'):
            tag=profile+'_'+mode;bpy.ops.wm.read_factory_settings(use_empty=True);s=bpy.context.scene;s.render.engine=Capture.bl_idname;s.world=None;s.render.resolution_x=s.render.resolution_y=16;s.render.resolution_percentage=100;s.cycles.device='CPU';s.cycles.samples=s.eevee.taa_render_samples=64;s.cycles.seed=11;s.cycles.use_adaptive_sampling=False;s.cycles.use_denoising=False;s.cycles.use_light_tree=False;s.cycles.use_pixel_jitter=False;s.cycles.pixel_filter_type='BLACKMAN_HARRIS';s.cycles.filter_width=1.5;s.cycles.max_bounces=s.cycles.diffuse_bounces=s.cycles.glossy_bounces=s.cycles.transmission_bounces=s.cycles.volume_bounces=12;s.cycles.transparent_max_bounces=16;s.cycles.sample_clamp_direct=s.cycles.sample_clamp_indirect=s.eevee.clamp_surface_direct=s.eevee.clamp_surface_indirect=0
            cam=bpy.data.objects.new('ActualSSSCamera',bpy.data.cameras.new('ActualSSSCamera'));s.collection.objects.link(cam);cam.location=(0,0,5);cam.data.lens=50;cam.data.sensor_width=36;s.camera=cam
            rootmat,ss=material('OriginalRootSSS','EEVEE','SSS');rootmat.hybrid_node_semantics=profile
            bpy.ops.mesh.primitive_plane_add(size=4,location=((3,0,0) if mode=='mirror' else (0,0,0)));target=bpy.context.object;target.name='ActualEVSSSTarget';target.data.materials.append(rootmat)
            if mode=='mirror':
                target.rotation_euler=(0,-math.pi/2,0);m,_=material('ActualCYMirror','CYCLES','MIRROR');bpy.ops.mesh.primitive_plane_add(size=4,rotation=(0,math.pi/4,0));bpy.context.object.data.materials.append(m)
            elif mode=='twoGlass':
                for z in (3,2):
                    m,_=material('ActualCYGlass'+str(z),'CYCLES','GLASS');bpy.ops.mesh.primitive_plane_add(size=4,location=(0,0,z));bpy.context.object.data.materials.append(m)
            lamp=bpy.data.objects.new('ActualSSSArea',bpy.data.lights.new('ActualSSSArea','AREA'));s.collection.objects.link(lamp);lamp.location=(1.3,-1.1,1.8) if mode=='mirror' else (1.6,-1.1,1.8);lamp.rotation_euler=(target.location-lamp.location).to_track_quat('-Z','Y').to_euler();lamp.data.energy=300;lamp.data.shape='SQUARE';lamp.data.size=.3
            cm,_=material('NativeCYColoredNeighbourCaster','CYCLES','TRANSPARENT');bpy.ops.mesh.primitive_cube_add(size=.45,location=((2.35,.15,.55) if mode=='mirror' else (.55,.15,.65)));bpy.context.object.data.materials.append(cm)
            n=len(received);bpy.ops.render.render();check(tag+'_one_actual_RENDER',len(received)==n+1);d=received[-1];out=root/(tag+'.json');out.write_text(json.dumps(d,indent=2),encoding='utf-8');r['captures'].append(dict(path=str(out),sha256=hashlib.sha256(out.read_bytes()).hexdigest()));check(tag+'_all64_original_samples_no_exception','error' not in d and d['mode']=='RENDER' and len(d['results'])==64)
            positive=[];changed=0;colored=0
            for i,q in enumerate(d['results']):
                check(tag+str(i)+'_actual_path_terminal_not_black_failure',q['status']=='CompleteNativePath')
                for e in (v for v in q['events'] if v['backend']==1 and not v['shadow_event']):
                    positive.append(i);changed+=e['subsurface_changed_direct_elements'];check(tag+str(i)+'_real_raster_originalSSS16_full32_FP32',e['native_subsurface_neighbourhood'] and e['raster_uuid_keys_validated']==2560 and e['subsurface_sample_len']==16 and e['subsurface_object_id_bits']==e['subsurface_transport_bits']==32 and e['subsurface_full_texels']==256 and e['subsurface_light_texels']>0)
                    check(tag+str(i)+'_original_parent_context_and_resume',e['native_state_untouched'] and e['resumed_once'] and e['material_id']==rootmat.session_uid and e['joint_visibility_replayed'] and all(math.isfinite(v) for v in e['radiance']) and any(v>0 for v in e['radiance']))
                    if mode=='mirror':check(tag+str(i)+'_actual_native_mirror_bounce_not_manual_label',e['bounce']>=1 and e['glossy_bounce']>=1)
                    if mode=='twoGlass':check(tag+str(i)+'_actual_native_twoGlass_transmission',e['bounce']>=2 and e['transmission_bounce']>=2)
                    check(tag+str(i)+'_same_Film_parent_throughput_only',all(abs(q['combined'][c]-e['radiance'][c]*e['throughput'][c])<=3e-5*max(1,abs(q['combined'][c])) for c in range(3)))
                    check(tag+str(i)+'_all_neighbour_shadows_exact_primitive_receivers',bool(e['joint_samples']) and len(e['subsurface_shadow_receivers'])==len(e['joint_samples'])==e['joint_shadow_segment_count'] and all(0<=x<16 and 0<=y<16 and any(b['instance_id']==ins and b['primitive_id']==prim and b['material_id']==mat and b['backend']==1 for b in e['source_view_primitive_bindings']) for x,y,ins,prim,mat in e['subsurface_shadow_receivers']))
                    colored+=sum(min(v['joint_visibility'])<1 and max(v['joint_visibility'])-min(v['joint_visibility'])>1e-5 for v in e['joint_samples'])
            r['positive_samples'][tag]=positive;check(tag+'_real_SSS_positive_paths_retained',bool(positive));check(tag+'_actual_nativeCY_colored_caster_nonvacuous_witness',colored>0);check(tag+'_original_convolution_changes_real_neighbourhood_not_point_forward',changed>0);check(tag+'_no_graph_sample_bounce_resolution_reduction',ss.bl_idname=='ShaderNodeSubsurfaceScattering' and s.cycles.samples==s.eevee.taa_render_samples==64 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and s.render.resolution_x==s.render.resolution_y==16)
    r['status']='PASS_ACTUAL_NATIVE_CY_PARENT_BASIC_SSS_COMPONENTS_NOT_FULL_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    r['script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();r['pass_count']=sum(q['passed'] for q in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
    if Capture.is_registered:bpy.utils.unregister_class(Capture)
print('BLENDERPP_ACTUAL_SSS_PARENT',r['status'],r['pass_count'])
