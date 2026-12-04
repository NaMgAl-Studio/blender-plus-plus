"""Strict native raster sync failure must drain extraction; same-process recovery.
Uses a real secondary Holdout graph (pending dependency domain), not a fake
shader-success override. Guarded allocator log is checked by the caller.
Does not accept Holdout rejection as a completed P1 positive requirement.
"""
import argparse,datetime,hashlib,json,sys,traceback
from pathlib import Path
import bpy,_cycles
from mathutils import Vector
p=argparse.ArgumentParser();p.add_argument('--out',required=True);a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out);root.mkdir(parents=True,exist_ok=False)
r=dict(status='RUNNING',scope='Exact strict callback failure and same-process recovery only, NOT Holdout positive or fullP1',binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[]);received=[]
def check(n,v):
 r['checks'].append(dict(name=n,passed=bool(v)))
 if not v:raise AssertionError(n)
class Capture(bpy.types.RenderEngine):
 bl_idname='BLENDERPP_SSS_SYNC_CLEANUP';bl_label='Actual SSS sync cleanup';bl_use_shading_nodes=True
 def render(self,dg):
  try:received.append(dict(mode=dg.mode,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,7,i) for i in range(64)],0,2,1)))
  except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def material(name,typ):
 m=bpy.data.materials.new(name);m.hybrid_backend='EEVEE';n=m.node_tree.nodes;l=m.node_tree.links;n.clear();v=n.new(typ);o=n.new('ShaderNodeOutputMaterial');o.target='EEVEE';l.new(v.outputs[0],o.inputs['Surface']);return m,v
def capture(tag):
 n=len(received);bpy.ops.render.render();check(tag+'_one_RENDER_callback',len(received)==n+1);d=received[-1];f=root/(tag+'.json');f.write_text(json.dumps(d,indent=2),encoding='utf-8');r['captures'].append(dict(path=str(f),sha256=hashlib.sha256(f.read_bytes()).hexdigest()));check(tag+'_all64_no_host_exception','error' not in d and d['mode']=='RENDER' and len(d['results'])==64);return d['results']
try:
 bpy.utils.register_class(Capture)
 for profile in ('SOURCE_COMPATIBLE','ENHANCED'):
  bpy.ops.wm.read_factory_settings(use_empty=True);s=bpy.context.scene;s.render.engine=Capture.bl_idname;s.world=None;s.render.resolution_x=s.render.resolution_y=16;s.render.resolution_percentage=100;s.cycles.samples=s.eevee.taa_render_samples=64;s.cycles.seed=11;s.cycles.device='CPU';s.cycles.use_adaptive_sampling=False;s.cycles.use_denoising=False;s.cycles.use_light_tree=False;s.cycles.use_pixel_jitter=False;s.cycles.max_bounces=s.cycles.diffuse_bounces=s.cycles.glossy_bounces=s.cycles.transmission_bounces=s.cycles.volume_bounces=12;s.cycles.transparent_max_bounces=16;s.cycles.sample_clamp_direct=s.cycles.sample_clamp_indirect=s.eevee.clamp_surface_direct=s.eevee.clamp_surface_indirect=0
  cam=bpy.data.objects.new('CleanupCamera',bpy.data.cameras.new('CleanupCamera'));s.collection.objects.link(cam);cam.location=(0,0,5);cam.data.lens=50;cam.data.sensor_width=36;s.camera=cam
  rootmat,node=material('CleanupOriginalSSS','ShaderNodeSubsurfaceScattering');rootmat.hybrid_node_semantics=profile;node.inputs['Color'].default_value=(.5,.2,.1,1);node.inputs['Scale'].default_value=2;node.inputs['Radius'].default_value=(1,.35,.12);bpy.ops.mesh.primitive_plane_add(size=4);bpy.context.object.data.materials.append(rootmat)
  bad,holdout=material('StrictSyncHoldout','ShaderNodeHoldout');bad.hybrid_node_semantics=profile;bpy.ops.mesh.primitive_cube_add(size=.45,location=(8,0,0));other=bpy.context.object;other.data.materials.append(bad)
  lamp=bpy.data.objects.new('CleanupArea',bpy.data.lights.new('CleanupArea','AREA'));s.collection.objects.link(lamp);lamp.location=(1.6,-1.1,1.8);lamp.rotation_euler=(-lamp.location).to_track_quat('-Z','Y').to_euler();lamp.data.energy=300;lamp.data.size=.3
  failed=capture(profile+'_strict_failure')
  for i,q in enumerate(failed):
   check(profile+str(i)+'_accurate_failure_not_generic_or_black_success',q['status']=='HybridRasterOrderedDependencyOrVolumeNotConnected:MAStrictSyncHoldout')
   ev=[e for e in q['events'] if e['backend']==1 and not e['shadow_event']];check(profile+str(i)+'_parent_unmodified_not_resumed_on_error',bool(ev) and all(e['native_state_untouched'] and not e['resumed_once'] for e in ev))
  good,e=material('RestoredOrdinaryEmission','ShaderNodeEmission');good.hybrid_node_semantics=profile;e.inputs['Color'].default_value=(.1,.2,.3,1);other.data.materials[0]=good
  previous=None
  for rep in range(2):
   qs=capture(profile+'_restored_'+str(rep))
   for i,q in enumerate(qs):
    check(profile+str(rep)+'_'+str(i)+'_same_process_success',q['status']=='CompleteNativePath');ev=[v for v in q['events'] if v['backend']==1 and not v['shadow_event']];check(profile+str(rep)+'_'+str(i)+'_realSSS_and_native_resume',bool(ev) and all(v['native_subsurface_neighbourhood'] and v['native_state_untouched'] and v['resumed_once'] and v['subsurface_sample_len']==16 and bool(v['joint_samples']) and len(v['joint_samples'])==v['joint_shadow_segment_count']==len(v['subsurface_shadow_receivers']) for v in ev))
   film=[q['combined'] for q in qs]
   if previous is not None:check(profile+'_restored_repeat_same_Film',film==previous)
   previous=film
  check(profile+'_bad_graph_preserved_not_deleted',holdout.bl_idname=='ShaderNodeHoldout' and bad.node_tree.nodes.get(holdout.name)==holdout)
 r['status']='PASS_STRICT_SYNC_FAILURE_RECOVERY_COMPONENT_NOT_FULL_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
 r['script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();r['pass_count']=sum(v['passed'] for v in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
 if Capture.is_registered:bpy.utils.unregister_class(Capture)
print('BLENDERPP_SSS_SYNC_CLEANUP',r['status'],r['pass_count'])
