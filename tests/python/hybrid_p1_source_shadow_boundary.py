"""One exact historical source-view raster boundary; diagnostic only.
Keeps original scene16/64/12/16 and both real material graphs. This targeted
sample36 is NEVER all64 acceptance or a replacement for the full union test.
"""
import argparse,hashlib,importlib.util,json,os,sys,traceback
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--fixture',required=True);a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False);sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest();r=dict(status='RUNNING',scope='Targeted historical Source view B sample36 pixel11,9 GPU boundary only; NOT all64/independent-original/cold/formalquality/P1',binary_sha256=sha(bpy.app.binary_path),script_sha256=sha(__file__),fixture_sha256=sha(a.fixture),checks=[],captures=[]);received=[]
class Capture(bpy.types.RenderEngine):
 bl_idname='BLENDERPP_SOURCE_EDGE_DIAG';bl_label='Targeted source raster boundary';bl_use_shading_nodes=True
 def render(self,dg):
  try:received.append(dict(mode=dg.mode,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,7,36)],0,2,1,None,1,0,0,1)))
  except Exception:received.append(dict(error=traceback.format_exc()))
def check(n,v):
 r['checks'].append(dict(name=n,passed=bool(v)))
 if not v:raise AssertionError(n)
def capture(label):
 s=fixture.build('root_uniform')
 for name in ('OriginalOpaqueBlocker','OriginalSecondOpaqueBlocker'):
  m=bpy.data.materials[name];owner='CYCLES' if label=='MIXED_B' and name=='OriginalSecondOpaqueBlocker' else 'EEVEE';m.hybrid_backend=owner;m.hybrid_node_semantics='SOURCE_COMPATIBLE';m.use_transparent_shadow=True;out=[n for n in m.node_tree.nodes if n.bl_idname=='ShaderNodeOutputMaterial'];check(label+'_'+name+'_original_graph_only',len(out)==1);out[0].target=owner
 s.render.engine=Capture.bl_idname;stages=root/(label+'-stages');stages.mkdir();old=os.environ.get('BLENDERPP_HYBRID_SSS_PARENT_STAGE_DUMP');os.environ['BLENDERPP_HYBRID_SSS_PARENT_STAGE_DUMP']=stages.as_posix();start=len(received)
 try:bpy.ops.render.render()
 finally:
  if old is None:os.environ.pop('BLENDERPP_HYBRID_SSS_PARENT_STAGE_DUMP',None)
  else:os.environ['BLENDERPP_HYBRID_SSS_PARENT_STAGE_DUMP']=old
 check(label+'_actual_RENDER',len(received)==start+1 and received[-1].get('mode')=='RENDER' and 'error' not in received[-1]);d=received[-1];file=root/(label+'.json');file.write_text(json.dumps(d,indent=2),encoding='utf8');r['captures'].append(dict(path=str(file),sha256=sha(file)));check(label+'_actual_targeted_sample36',len(d['results'])==1 and tuple(d['results'][0]['pixel'])==(8,7,36));q=d['results'][0];check(label+'_complete_not_refusal',q['status']=='CompleteNativePath');e=[x for x in q['events'] if x['backend']==1 and not x['shadow_event']];check(label+'_one_originalSSS_parent_same_native_state',len(e)==1 and e[0]['native_subsurface_neighbourhood'] and e[0]['native_state_untouched'] and e[0]['resumed_once']);check(label+'_original_quality_untouched',s.render.resolution_x==s.render.resolution_y==16 and s.cycles.samples==s.eevee.taa_render_samples==64 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and s.render.filter_size==0)
 if label=='MIXED_B':check('actual_CY_native_view_shader_and_shadow_pages',e[0]['source_cycles_shader_evaluations']>0 and e[0]['source_shadow_pages_ready'] and e[0]['source_shadow_page_shader_evaluations']>0 and e[0]['source_shadow_native_update_rounds']>=2)
 return q,stages
try:
 spec=importlib.util.spec_from_file_location('unaltered_partial_overlap_fixture',a.fixture);fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture);bpy.utils.register_class(Capture);control,c=capture('ALL_EV');mixed,m=capture('MIXED_B');check('same_targeted_Film',control['combined']==mixed['combined'])
 for suffix,n in [('depth.bin',16*16*4),('combine_rgba32.bin',16*16*4*4)]:
  x=(c/('sss_36_'+suffix)).read_bytes();y=(m/('sss_36_'+suffix)).read_bytes();check('full256_exact_original_'+suffix,len(x)==len(y)==n and x==y)
 r['status']='PASS_TARGETED_SOURCE_BOUNDARY36_DEPTH256_RGBA32_NOT_ALL64_OR_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
 if Capture.is_registered:bpy.utils.unregister_class(Capture)
 r['pass_count']=sum(c['passed'] for c in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print('SOURCE_BOUNDARY_DIAG',r['status'],r['pass_count'])
