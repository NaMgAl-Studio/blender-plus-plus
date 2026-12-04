"""Actual native world/sphere GPU publication barriers and same-process restart.
No reference/expected image is read by this render process. Every positive uses
all three pixels and all64 original native camera samples,12/16 bounces.
"""
import argparse,datetime,hashlib,importlib.util,json,sys,traceback
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser()
for n in ('out','fixture','case'):p.add_argument('--'+n,required=True)
p.add_argument('--legacy',action='store_true');a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
r=dict(status='RUNNING',p1_complete=False,may_close_C03=False,formal_quality_accepted=False,case=a.case,legacy=a.legacy,
       scope='Actual private world/sphere GPU completion and prepublication delay/cancel/epoch/restart component only. Not production asynchronous viewport,allGI,NPR,finalBeauty or P1.',
       binary=bpy.app.binary_path,binary_sha256=sha(bpy.app.binary_path),fixture_sha256=sha(a.fixture),script_sha256=sha(__file__),
       reference_inputs_used_by_renderer=False,checks=[],captures=[],started_at=datetime.datetime.now().astimezone().isoformat())
received=[];requests=[];mode=0

def check(n,v):
 r['checks'].append(dict(name=n,passed=bool(v)))
 if not v:raise AssertionError(n)
class Capture(bpy.types.RenderEngine):
 bl_idname='BLENDERPP_PROBE_PUBLICATION';bl_label='Real native probe publication component';bl_use_shading_nodes=True
 def render(self,dg):
  try:
   before=json.loads(dg.debug_hybrid_snapshot())
   args=[self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),requests,0,2,1,None,1,0,1,1,2]
   if not a.legacy:args.append(mode)
   received.append(dict(mode=dg.mode,world_uid=dg.scene_eval.world.original.session_uid,
       world_name=dg.scene_eval.world.name,snapshot=before,results=_cycles.debug_hybrid_native_paths(*args)))
  except Exception as e:received.append(dict(error=str(e),error_type=type(e).__name__,traceback=traceback.format_exc()))

def capture(label,diagnostic,full=True,expected_error=None):
 global mode
 mode=diagnostic;requests[:]=[(x,y,s) for x,y in f.PIXELS for s in range(64)] if full else [(*f.PIXELS[0],0)]
 n=len(received);op=bpy.ops.render.render();check(label+'_actual_RENDER_callback',op=={'FINISHED'} and len(received)==n+1)
 data=received.pop();path=root/(label+'.json');path.write_text(json.dumps(data,indent=2),encoding='utf8')
 r['captures'].append(dict(label=label,path=str(path),sha256=sha(path),diagnostic=diagnostic,native_parents=0 if 'error' in data else len(data['results'])))
 if expected_error:
  check(label+'_typed_explicit_refusal',expected_error in data.get('error',''));return data
 check(label+'_complete_real_RENDER_no_error','error' not in data and data['mode']=='RENDER')
 check(label+'_common_scene_mesh_only_probe_is_NOT_a_fake_surface',data['snapshot']['ok'] and len(data['snapshot']['instances'])==1 and len(data['snapshot']['triangles'])==2)
 check(label+'_all_original_requests_in_order_no_subset',[tuple(q['pixel']) for q in data['results']]==requests)
 if diagnostic in (0,1):
  check(label+'_every_actual_native_path_complete',all(q['status']=='CompleteNativePath' for q in data['results']))
 else:
  check(label+'_old_completion_rejected_before_any_query_draw',len(data['results'])==1 and data['results'][0]['status']=='NativeProbeDelayedOldResultRejectedBeforePublication')
 check(label+'_original_inputs_and_quality_unchanged',f.settings(scene)==r['settings'])
 return data
try:
 check('actual_hybrid_candidate_RNA','hybrid_backend' in bpy.types.Material.bl_rna.properties)
 spec=importlib.util.spec_from_file_location('frozen_real_probe_inputs',a.fixture);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f);scene=f.build(a.case,True);r['settings']=f.settings(scene)
 bpy.utils.register_class(Capture);scene.render.engine=Capture.bl_idname
 check('engine_fits_DNA_and_roundtrips',len(Capture.bl_idname.encode())<32 and scene.render.engine==Capture.bl_idname)
 capture('baseline-full64',0)
 if not a.legacy:
  capture('delayed-full64',1)
  capture('cancel-before-publish',2,False)
  capture('restart-after-cancel-full64',0)
  capture('epoch-before-publish',3,False)
  capture('restart-after-epoch-full64',0)
  capture('unknown-probe-mode-rejected',4,False,'Native probe diagnostic must be')
  capture('multi-parent-fault-mode-rejected',2,True,'ProbeDiagnosticRequiresActualWorldLightingAndOneFaultParent')
 r['status']='CAPTURED_LEGACY_NATIVE_WORLD_FULL64_NOT_COMPARISON_OR_P1' if a.legacy else 'CAPTURED_REAL_PROBE_DELAY_CANCEL_EPOCH_RESTART_FULL64_NOT_VERIFICATION_OR_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
 if Capture.is_registered:bpy.utils.unregister_class(Capture)
 r.update(pass_count=sum(c['passed'] for c in r['checks']),native_parent_requests=sum(c['native_parents'] for c in r['captures']),finished_at=datetime.datetime.now().astimezone().isoformat())
 (root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print(r['status'],r['pass_count'],flush=True)
