"""Real Source CY-page waiting cancellation/epoch invalidation and restart.
Full64 per barrier. This is NOT UI cancellation, post-shader/pre-commit fault
injection, all failure recovery, formal quality or whole P1 acceptance.
"""
import argparse,hashlib,importlib.util,json,math,sys,traceback
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--fixture',required=True);a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest();r=dict(status='RUNNING',scope='Source nativeCY page actual waiting64/gen-cancel/epoch/restart only; NOT UI/all faults/fullP1',binary_sha256=sha(bpy.app.binary_path),script_sha256=sha(__file__),fixture_sha256=sha(a.fixture),checks=[],captures=[]);barrier=0;received=[]
class Capture(bpy.types.RenderEngine):
 bl_idname='BLENDERPP_SOURCE_PAGE_WAIT';bl_label='Actual Source CY page wait recovery';bl_use_shading_nodes=True
 def render(self,dg):
  try:received.append(dict(mode=dg.mode,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,7,i) for i in range(64)],barrier,2,1,None,1,0,0,1)))
  except Exception:received.append(dict(error=traceback.format_exc()))
def check(n,v):
 r['checks'].append(dict(name=n,passed=bool(v)))
 if not v:raise AssertionError(n)
def capture(label):
 s=fixture.build('root_uniform');m=bpy.data.materials['OriginalOpaqueBlocker'];m.hybrid_backend='CYCLES';m.hybrid_node_semantics='SOURCE_COMPATIBLE';m.use_transparent_shadow=True;n=m.node_tree.nodes;l=m.node_tree.links;out=next(x for x in n if x.bl_idname=='ShaderNodeOutputMaterial');out.target='CYCLES';diffuse=next(x for x in n if x.bl_idname=='ShaderNodeBsdfDiffuse');transparent=n.new('ShaderNodeBsdfTransparent');transparent.inputs['Color'].default_value=(.2,.5,.8,1);mix=n.new('ShaderNodeMixShader');path=n.new('ShaderNodeLightPath');l.new(path.outputs['Is Shadow Ray'],mix.inputs[0]);l.new(diffuse.outputs[0],mix.inputs[1]);l.new(transparent.outputs[0],mix.inputs[2]);l.new(mix.outputs[0],out.inputs['Surface']);s.render.engine=Capture.bl_idname;start=len(received);bpy.ops.render.render();check(label+'_one_actual_RENDER',len(received)==start+1 and received[-1].get('mode')=='RENDER' and 'error' not in received[-1]);d=received[-1];file=root/(label+'.json');file.write_text(json.dumps(d,indent=2),encoding='utf8');r['captures'].append(dict(path=str(file),sha256=sha(file)));check(label+'_all64_no_subset',len(d['results'])==64 and [tuple(q['pixel']) for q in d['results']]==[(8,7,i) for i in range(64)])
 for i,q in enumerate(d['results']):
  e=[e for e in q['events'] if e['backend']==1 and not e['shadow_event']];check(label+str(i)+'_real_parent_present',len(e)==1);e=e[0]
  check(label+str(i)+'_same_original_native_state',e['native_state_untouched'])
  if barrier:
   check(label+str(i)+'_cancelled_waiting_old_result_rejected',q['status']=='CancelledWaitingEeveeOldResultRejected' and e['stale_result_rejected'] and not e['resumed_once'] and all(v==0 for v in q['combined'][:3]))
   check(label+str(i)+'_no_CY_shadow_atlas_commit_or_ready_after_invalidation',not e['source_shadow_pages_ready'] and e['source_shadow_page_depth_writes']==e['source_shadow_page_depth_changed']==e['source_shadow_page_submitted_fragments']==e['source_shadow_page_shader_evaluations']==0)
   if barrier==2:check(label+str(i)+'_actual_new_epoch_before_old_response',e['invalidated_by_epoch']>q['epoch'])
  else:
   check(label+str(i)+'_fresh_real_pages_originalSSS_same_Film_once',q['status']=='CompleteNativePath' and e['native_subsurface_neighbourhood'] and e['source_shadow_pages_ready'] and e['source_shadow_native_update_rounds']>=2 and e['source_shadow_page_shader_evaluations']==e['source_shadow_page_fragments']>0 and e['resumed_once'] and not e['stale_result_rejected'] and all(math.isfinite(v) for v in q['combined']))
 check(label+'_all_quality_settings_original',s.render.resolution_x==s.render.resolution_y==16 and s.cycles.samples==s.eevee.taa_render_samples==64 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and s.render.filter_size==0)
 return d
try:
 spec=importlib.util.spec_from_file_location('complete_source_shadow_inputs',a.fixture);fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture);bpy.utils.register_class(Capture)
 baseline=capture('BASELINE')
 for value in (1,2):
  barrier=value;capture('INVALIDATED_'+str(value));barrier=0;restart=capture('RESTART_'+str(value));check(str(value)+'_all64_restart_Film_exact_clean_baseline',[q['combined'] for q in restart['results']]==[q['combined'] for q in baseline['results']])
 r['status']='PASS_SOURCE_NATIVE_CY_PAGES_WAIT_CANCEL_EPOCH_ALL64_RESTART_NOT_UI_ALL_FAULTS_OR_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
 if Capture.is_registered:bpy.utils.unregister_class(Capture)
 r['pass_count']=sum(c['passed'] for c in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print('SOURCE_NATIVE_PAGE_WAIT',r['status'],r['pass_count'])
