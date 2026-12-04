"""Actual no-world on/off neutrality of optional native Film observation.
Original normal dictionaries/events/Film must be unchanged, except epoch; do not
silently add optional fields to legacy callers. Not complete regression/P1.
"""
import argparse,hashlib,importlib.util,json,sys,traceback
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser()
for key in ('out','fixture'):p.add_argument('--'+key,required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
r=dict(status='RUNNING',p1_complete=False,scope='Actual192 native emission paths owner0/2 and complete legacy payload neutrality ONLY; not full43/24,world lighting,GI/P1.',binary_sha256=sha(bpy.app.binary_path),fixture_sha256=sha(a.fixture),script_sha256=sha(__file__),checks=[],captures=[])
received=[];owner=0
requests=[(x,y,i) for x,y in ((6,7),(8,7),(9,9)) for i in range(64)]
def check(n,v):
 r['checks'].append(dict(name=n,passed=bool(v)))
 if not v:raise AssertionError(n)
class Capture(bpy.types.RenderEngine):
 bl_idname='BLENDERPP_WORLD_LEDGER_NEUTRAL';bl_label='Native Film ledger neutrality';bl_use_shading_nodes=True
 def render(self,dg):
  try:received.append(dict(mode=dg.mode,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),requests,0,2,0,None,1,0,1,1,owner)))
  except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
try:
 spec=importlib.util.spec_from_file_location('unchanged_neutral_world_inputs',a.fixture);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f);scene=f.build('ev_emission',True);scene.world=None;bpy.utils.register_class(Capture);scene.render.engine=Capture.bl_idname
 for owner in (0,2):
  n=len(received);bpy.ops.render.render();check(str(owner)+'_one_real_RENDER_callback',len(received)==n+1 and received[-1].get('mode')=='RENDER');file=root/('owner'+str(owner)+'.json');file.write_text(json.dumps(received[-1],indent=2),encoding='utf8');r['captures'].append(dict(path=str(file),sha256=sha(file)))
 left,right=[x['results'] for x in received];check('two_complete192_actual_native_request_sets',len(left)==len(right)==192)
 for i,(x,y) in enumerate(zip(left,right)):
  check(str(i)+'_legacy_fieldset_kept_exact_and_new_ledger_only_optin','contribution_ledger' not in x and set(y)==set(x)|{'contribution_ledger'})
  check(str(i)+'_whole_original_payload_events_and_Film_bitwise_equal_except_epoch',{k:z for k,z in x.items() if k!='epoch'}=={k:z for k,z in y.items() if k not in ('epoch','contribution_ledger')})
  check(str(i)+'_original_EV_shader_actually_executed_once',x['status']=='CompleteNativePath' and len([e for e in x['events'] if e['backend']==1 and not e['shadow_event'] and e['resumed_once']])==1)
  check(str(i)+'_no_fake_world_in_optional_ledger',y['contribution_ledger']['world_uid']==0)
 r.update(status='PASS_ACTUAL_NATIVE_192_PATHS_LEGACY_FIELDSET_FULL_PAYLOAD_FILM_NEUTRAL_OWNER0_2_NOT_FULLREGRESSION_OR_P1',actual_native_parent_requests=384)
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
 if Capture.is_registered:bpy.utils.unregister_class(Capture)
 r['pass_count']=sum(x['passed'] for x in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print(r['status'],r['pass_count'],flush=True)
