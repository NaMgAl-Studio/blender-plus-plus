"""Original EV root SSS raw shadow domain, not SSS radiance or full P1.
16x16/64 declared component domain; all old quality/nonlocal requirements remain.
"""
import argparse,datetime,hashlib,json,math,sys,traceback,uuid
from pathlib import Path
import bpy
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
r=dict(status='RUNNING',scope='Actual original SSS graph raw transmittance only; radiance/neighbourhood/fullP1 NOT supported by this test',binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[])
received=[];requests=[]
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_SSS_RAW_SHADOW';bl_label='Original SSS raw shadow';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(json.loads(dg.debug_hybrid_eevee_queries(json.dumps(dict(rays=requests)))))
        except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def check(n,v):
    r['checks'].append(dict(name=n,passed=bool(v)))
    if not v:raise AssertionError(n)
def near(a,b):return len(a)==len(b) and all(math.isfinite(x) and abs(x-y)<=2e-6 for x,y in zip(a,b))
def ray(x=.17,y=.23,z=2,direction=(0,0,-1),domain=2):return dict(origin=[x,y,z],direction=direction,domain=domain,kind=1,receiver=2,depth=0)
def capture(tag,rays):
    requests[:]=rays;count=len(received);bpy.ops.render.render();check(tag+'_one_render_callback',len(received)==count+1);d=received[-1];f=root/(tag+'.json');f.write_text(json.dumps(d,indent=2),encoding='utf-8');r['captures'].append(dict(path=str(f),sha256=hashlib.sha256(f.read_bytes()).hexdigest()));check(tag+'_native_RENDER_valid_batch','error' not in d and d['mode']=='RENDER' and d['ok'] and len(d['results'])==len(rays));return d['results']
def response(tag,v,expected):
    check(tag+'_actual_original_EV_GPU_executor',v['status']=='EvaluatedEeveeGPU' and v['actual_executor']=='EEVEE_GPU_NODE_GRAPH' and v['backend']==1 and int(v['material_id'])==m.session_uid)
    check(tag+'_actual_transmittance_not_default_zero',near(v['transmittance'],expected))
    check(tag+'_coverage_kept_separate',abs(v['coverage']-(1-sum(expected)/3))<=2e-6)
try:
    bpy.utils.register_class(Capture)
    for profile in ('SOURCE_COMPATIBLE','ENHANCED'):
        bpy.ops.wm.read_factory_settings(use_empty=True);s=bpy.context.scene;s.render.engine=Capture.bl_idname;s.render.resolution_x=s.render.resolution_y=16;s.render.resolution_percentage=100;s.cycles.samples=s.eevee.taa_render_samples=64;s.cycles.max_bounces=12;s.cycles.transparent_max_bounces=16
        cam=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));s.collection.objects.link(cam);cam.location=(100,100,5);s.camera=cam
        bpy.ops.mesh.primitive_plane_add(size=4);ob=bpy.context.object;m=bpy.data.materials.new('ActualRootSSS');m.hybrid_backend='EEVEE';m.hybrid_node_semantics=profile;n=m.node_tree.nodes;l=m.node_tree.links;n.clear();ss=n.new('ShaderNodeSubsurfaceScattering');out=n.new('ShaderNodeOutputMaterial');out.target='EEVEE';l.new(ss.outputs[0],out.inputs['Surface']);ob.data.materials.append(m)
        wrong=n.new('ShaderNodeOutputMaterial');wrong.target='CYCLES';bad=n.new('ShaderNodeBsdfTransparent');bad.inputs['Color'].default_value=(.91,.07,.64,1);l.new(bad.outputs[0],wrong.inputs['Surface'])
        for i,(color,radius,scale) in enumerate((((.5,.2,.1),(1,.35,.12),2),((.03,.9,.6),(.01,2,7),.3))):
            ss.inputs['Color'].default_value=(*color,1);ss.inputs['Radius'].default_value=radius;ss.inputs['Scale'].default_value=scale
            rows=capture(profile+'_pure_original_SSS_'+str(i),[ray(),ray(z=-2,direction=(0,0,1))])
            for j,v in enumerate(rows):response(profile+'_pure_'+str(i)+'_'+str(j),v,(0,0,0))
        tr=n.new('ShaderNodeBsdfTransparent');tr.inputs['Color'].default_value=(.2,.3,.4,1);mix=n.new('ShaderNodeMixShader');mix.inputs[0].default_value=.25;l.new(tr.outputs[0],mix.inputs[1]);l.new(ss.outputs[0],mix.inputs[2]);l.new(mix.outputs[0],out.inputs['Surface'])
        response(profile+'_weighted_original_SSS',capture(profile+'_weighted_original_SSS',[ray()])[0],(.15,.225,.3))
        uv=n.new('ShaderNodeTexCoord');sep=n.new('ShaderNodeSeparateXYZ');l.new(uv.outputs['UV'],sep.inputs[0]);l.new(sep.outputs['X'],mix.inputs[0])
        for state in ('ordinary','negative_nonuniform'):
            if state=='negative_nonuniform':ob.scale=(-1.25,.8,1)
            rows=capture(profile+'_UV_'+state,[ray(x=-.8),ray(x=.8)])
            for j,(v,x) in enumerate(zip(rows,(-.8,.8))):u=.5+(x/ob.scale.x)/4;response(profile+'_UV_'+state+'_'+str(j),v,tuple((1-u)*c for c in (.2,.3,.4)))
        failed=capture(profile+'_radiance_still_requires_real_neighbourhood',[ray(domain=1)])[0]
        check(profile+'_radiance_not_fake_forward_SSS',failed['status'] in ('EeveeSurfaceLightingServiceUnavailable','EeveeLightingOrNonlocalServiceUnavailable') and 'transmittance' not in failed and 'radiance' not in failed)
        rgb=n.new('ShaderNodeShaderToRGB');l.new(ss.outputs[0],rgb.inputs['Shader']);l.new(rgb.outputs['Color'],tr.inputs['Color'])
        failed=capture(profile+'_NPR_SSS_dependency_still_explicit',[ray()])[0];check(profile+'_NPR_SSS_not_default_black',failed['status'] in ('EeveeLightingOrNonlocalServiceUnavailable','EeveeShaderCompilationFailed') and 'transmittance' not in failed)
        l.remove(tr.inputs['Color'].links[0]);ob.scale=(1,1,1)
        response(profile+'_recovery',capture(profile+'_recovery',[ray()])[0],tuple((1-(.5+.17/4))*c for c in (.2,.3,.4)))
        check(profile+'_settings_no_quality_or_output_reduction',s.cycles.samples==s.eevee.taa_render_samples==64 and s.render.resolution_x==s.render.resolution_y==16 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and out.target=='EEVEE' and wrong.target=='CYCLES' and ss.bl_idname=='ShaderNodeSubsurfaceScattering')
    r['status']='PASS_ORIGINAL_SSS_RAW_SHADOW_DOMAIN_NOT_RADIANCE_OR_FULL_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    r['script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();r['pass_count']=sum(c['passed'] for c in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
    if Capture.is_registered:bpy.utils.unregister_class(Capture)
print('BLENDERPP_SSS_RAW_SHADOW',r['status'],r['pass_count'])
