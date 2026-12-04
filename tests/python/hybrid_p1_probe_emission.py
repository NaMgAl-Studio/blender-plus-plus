"""Actual native specular reflection from real offscreen EV emission via sphere.
No reference images/radiance/expected colors are read by the renderer process.
All positives use original three pixels x full64,12/16,probe resolution unchanged.
"""
import argparse,datetime,hashlib,importlib.util,json,sys,traceback
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser()
for n in ('out','fixture','case','order'):p.add_argument('--'+n,required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
r=dict(status='RUNNING',p1_complete=False,may_close_R05=False,may_close_C03=False,formal_quality_accepted=False,
 scope='Actual native sphere specular / true EV offscreen emissive geometry source ablation only; NOT full bothGI/CY probe/NPR/asyncviewport/180/32x48/media/time/formalquality/P1.',
 binary=bpy.app.binary_path,binary_sha256=sha(bpy.app.binary_path),fixture_sha256=sha(a.fixture),script_sha256=sha(__file__),
 case=a.case,order=a.order,reference_inputs_used_by_renderer=False,checks=[],captures=[],started_at=datetime.datetime.now().astimezone().isoformat())
received=[];requests=[]
def check(n,v):
 r['checks'].append(dict(name=n,passed=bool(v)))
 if not v:raise AssertionError(n)
class Capture(bpy.types.RenderEngine):
 bl_idname='BLENDERPP_PROBE_EMISSION';bl_label='Actual probe specular emission component';bl_use_shading_nodes=True
 def render(self,dg):
  try:
   received.append(dict(mode=dg.mode,world_uid=dg.scene_eval.world.original.session_uid,world_name=dg.scene_eval.world.name,
    input_witness=f.input_witness(bpy.context.scene),snapshot=json.loads(dg.debug_hybrid_snapshot()),
    results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),requests,0,2,1,None,1,0,1,1,2,1)))
  except Exception as e:received.append(dict(error=str(e),error_type=type(e).__name__,traceback=traceback.format_exc()))
try:
 check('actual_hybrid_RNA_not_original','hybrid_backend' in bpy.types.Material.bl_rna.properties)
 spec=importlib.util.spec_from_file_location('frozen_probe_true_emission_inputs',a.fixture);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
 check('exact_frozen_order',a.order in ('static','switch','cold') and a.case in f.CASES)
 scene=f.build(a.case if a.order!='switch' else 'on',True);quality=f.settings(scene);r['initial_settings']=quality
 bpy.utils.register_class(Capture);scene.render.engine=Capture.bl_idname
 check('engine_DNA_fits_and_RNA_roundtrips',len(Capture.bl_idname.encode())<32 and scene.render.engine==Capture.bl_idname)
 requests[:]=[(x,y,s) for x,y in f.PIXELS for s in range(64)]
 sequence=('on','emitter_off','on','probe_off','on','both_off','on') if a.order=='switch' else (a.case,)
 for index,case in enumerate(sequence):
  f.set_case(scene,case);settings=f.settings(scene);witness=f.input_witness(scene)
  check(str(index)+'_real_off_camera_emitter_world_black_no_other_lights',witness['emitter_wholly_outside_primary_frustum'] and witness['lights']==0 and settings['world_strength']==0 and settings['raytracing'] is False)
  n=len(received);op=bpy.ops.render.render();check(str(index)+'_actual_RENDER_callback',op=={'FINISHED'} and len(received)==n+1)
  data=received.pop();path=root/('%02d-'%index+case+'.json');path.write_text(json.dumps(data,indent=2),encoding='utf8')
  r['captures'].append(dict(index=index,case=case,path=str(path),sha256=sha(path),settings=settings,native_parents=0 if 'error' in data else len(data['results'])))
  check(str(index)+'_real_no_error_RENDER','error' not in data and data['mode']=='RENDER')
  check(str(index)+'_complete_surface_identity_domain',data['snapshot']['ok'] and len(data['snapshot']['instances'])==2 and len(data['snapshot']['triangles'])==4 and len(data['snapshot']['materials'])==2)
  check(str(index)+'_all_three_pixels_full64_in_native_camera_order',[tuple(q['pixel']) for q in data['results']]==requests)
  check(str(index)+'_every_actual_native_path_complete',all(q['status']=='CompleteNativePath' for q in data['results']))
  check(str(index)+'_no_quality_reduction_or_input_mutation',f.settings(scene)==settings and scene.cycles.samples==scene.eevee.taa_render_samples==64 and scene.cycles.max_bounces==12 and scene.cycles.transparent_max_bounces==16)
  (root/'running.json').write_text(json.dumps(r,indent=2),encoding='utf8');print('REAL_PROBE_EMISSION',a.order,index,case,len(requests),flush=True)
 r['status']='CAPTURED_REAL_SPHERE_SPECULAR_TRUE_EMISSION_FULL64_NOT_REFERENCE_COMPARISON_OR_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
 if Capture.is_registered:bpy.utils.unregister_class(Capture)
 r.update(pass_count=sum(c['passed'] for c in r['checks']),native_parent_requests=sum(c['native_parents'] for c in r['captures']),finished_at=datetime.datetime.now().astimezone().isoformat());(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print(r['status'],r['pass_count'],flush=True)
