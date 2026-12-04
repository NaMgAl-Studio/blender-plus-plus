"""Explicit background refusal for the real-UI native diagnostic, not UI support.
No GPU shader, fake cancel, modified break flag or successful UI claim here.
"""
import argparse,hashlib,importlib.util,json,os,sys,traceback
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--fixture',required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
ENV='BLENDERPP_HYBRID_UI_CANCEL_PRECOMMIT_SIGNAL';signal=root/'must-never-be-published.json'
r=dict(status='RUNNING',scope='Real C++ UI-gate rejects background render context and preserves strict0..5 request validation ONLY; NOT actual UI or P1.',p1_complete=False,binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[])
def check(name,value):
 r['checks'].append(dict(name=name,passed=bool(value)))
 if not value:raise AssertionError(name)
class Capture(bpy.types.RenderEngine):
 bl_idname='BLENDERPP_UI_BACKGROUND_REFUSAL';bl_label='UI barrier background refusal';bl_use_shading_nodes=True
 def render(self,dg):
  check('actual_RENDER_background_context',dg.mode=='RENDER' and bpy.app.background)
  old=os.environ.get(ENV);os.environ[ENV]=str(signal)
  try:
   cases=[('window_required',[(8,7,0)],0,RuntimeError,'UICancelBarrierRequiresActualWindowedRenderJob'),
          ('old_invalid6_still_rejected',[(8,7,0)],6,ValueError,'Native path waiting barrier'),
          ('empty_requests_still_rejected',[],0,ValueError,'Native path batch accepts')]
   for name,requests,barrier,kind,text in cases:
    try:
     _cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),requests,barrier,2,1,None,1,0,0,1)
    except Exception as error:
     r['captures'].append(dict(name=name,error_type=type(error).__name__,error=str(error)))
     check(name+'_typed_explicit_refusal',isinstance(error,kind) and text.lower() in str(error).lower())
    else:raise AssertionError(name+' incorrectly succeeded')
    check(name+'_no_UI_marker_or_temporary_file',not signal.exists() and not Path(str(signal)+'.tmp').exists())
  finally:
   if old is None:os.environ.pop(ENV,None)
   else:os.environ[ENV]=old
try:
 spec=importlib.util.spec_from_file_location('unchanged_UI_background_fixture',a.fixture);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f);scene=f.build('root_uniform');bpy.utils.register_class(Capture);scene.render.engine=Capture.bl_idname;bpy.ops.render.render();check('nonempty_three_real_C++_API_refusals',len(r['captures'])==3);r['status']='PASS_EXPLICIT_BACKGROUND_UI_GATE_REFUSAL_ONLY_NOT_UI_OR_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
 if Capture.is_registered:bpy.utils.unregister_class(Capture)
 r['pass_count']=sum(c['passed'] for c in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print(r['status'],r['pass_count'],flush=True)
