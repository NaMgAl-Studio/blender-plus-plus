"""Additional natural65537 SSS identity structural witnesses; NOT quality/P1.
Six profile/path cases must be run. Each compares one actual sample0 before and
after adding real far objects, with scene64/sample16 unchanged. This ADDS to,
and never replaces, the retained controlled12x64/native-parent6x64 suites.
"""
import argparse, datetime, hashlib, json, math, sys, traceback
from collections import Counter
from pathlib import Path
import bpy, _cycles
from mathutils import Matrix
p=argparse.ArgumentParser();p.add_argument('--out',required=True)
p.add_argument('--profile',choices=('SOURCE_COMPATIBLE','ENHANCED'),required=True)
p.add_argument('--path-kind',choices=('camera','mirror','twoGlass'),required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
r=dict(status='RUNNING',scope='Additional natural65537 actual parent SSS identity/one structural sample, NOT original64 suite or formal quality/fullP1',profile=a.profile,path_kind=a.path_kind,checks=[],captures=[],binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest())
received=[]
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_SSS_NATURAL_IDENTITY';bl_label='Natural SSS full identity';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(dict(mode=dg.mode,render_source_mesh_uids=[ob.original.session_uid for ob in dg.objects if ob.type=='MESH'],results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,7,0)],0,2,1,None,1,0)))
        except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def check(n,v):
    r['checks'].append(dict(name=n,passed=bool(v)))
    if not v:raise AssertionError(n)
def mat(name,backend,kind):
    m=bpy.data.materials.new(name);m.hybrid_backend=backend;m.hybrid_node_semantics=a.profile
    nodes,links=m.node_tree.nodes,m.node_tree.links;nodes.clear()
    sh=nodes.new({'SSS':'ShaderNodeSubsurfaceScattering','MIRROR':'ShaderNodeBsdfAnisotropic','GLASS':'ShaderNodeBsdfGlass','TRANSPARENT':'ShaderNodeBsdfTransparent','EMISSION':'ShaderNodeEmission'}[kind]);out=nodes.new('ShaderNodeOutputMaterial');out.target=backend;links.new(sh.outputs[0],out.inputs['Surface'])
    if kind=='SSS':sh.inputs['Color'].default_value=(.5,.2,.1,1);sh.inputs['Scale'].default_value=2;sh.inputs['Radius'].default_value=(1,.35,.12)
    elif kind in ('MIRROR','GLASS'):
        sh.inputs['Color'].default_value=(1,1,1,1);sh.inputs['Roughness'].default_value=0
        if kind=='GLASS':sh.inputs['IOR'].default_value=1.45
    elif kind=='TRANSPARENT':sh.inputs['Color'].default_value=(.2,.5,.8,1)
    else:sh.inputs['Color'].default_value=(0,0,0,1)
    wrong=nodes.new('ShaderNodeOutputMaterial');wrong.target='CYCLES' if backend=='EEVEE' else 'EEVEE';sentinel=nodes.new('ShaderNodeEmission');sentinel.inputs['Color'].default_value=(8,0,8,1);links.new(sentinel.outputs[0],wrong.inputs['Surface'])
    return m,sh
def plane(name,verts,material):
    me=bpy.data.meshes.new(name);me.from_pydata(verts,[],[(0,1,2,3)]);me.update();me.materials.append(material);ob=bpy.data.objects.new(name,me);bpy.context.scene.collection.objects.link(ob)
    if a.path_kind=='mirror':ob.location=(3,0,0);ob.rotation_euler=(0,-math.pi/2,0)
    return ob
def capture(tag):
    before=len(received);bpy.ops.render.render();check(tag+'_one_actual_render_callback',len(received)==before+1);d=received[-1]
    path=root/(tag+'.json');path.write_text(json.dumps(d,indent=2),encoding='utf8');r['captures'].append(dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    check(tag+'_one_actual_native_sample_no_host_exception',d.get('mode')=='RENDER' and 'error' not in d and len(d['results'])==1)
    q=d['results'][0];check(tag+'_native_complete',q['status']=='CompleteNativePath');ev=[e for e in q['events'] if e['backend']==1 and not e['shadow_event']];check(tag+'_actual_root_positive',len(ev)==1 and ev[0]['material_id']==rm.session_uid);e=ev[0]
    check(tag+'_actual_original_SSS16_UINT32_FP32_joint',e['native_subsurface_neighbourhood'] and e['subsurface_sample_len']==16 and e['subsurface_object_id_bits']==e['subsurface_transport_bits']==32 and e['subsurface_full_texels']==256 and len(e['subsurface_object_ids'])==256 and bool(e['joint_samples']) and e['joint_visibility_replayed'] and e['native_state_untouched'] and e['resumed_once'])
    check(tag+'_zero_reserved_resources',e['source_view_reserved_resources']==0)
    check(tag+'_actual_true_path',a.path_kind=='camera' or (a.path_kind=='mirror' and e['glossy_bounce']>=1) or (a.path_kind=='twoGlass' and e['transmission_bounce']>=2))
    return q,e
try:
    bpy.utils.register_class(Capture);bpy.ops.wm.read_factory_settings(use_empty=True);s=bpy.context.scene;s.render.engine=Capture.bl_idname;s.world=None
    s.render.resolution_x=s.render.resolution_y=16;s.render.resolution_percentage=100;s.cycles.device='CPU';s.cycles.samples=s.eevee.taa_render_samples=64;s.cycles.seed=11
    s.cycles.use_adaptive_sampling=s.cycles.use_denoising=s.cycles.use_light_tree=s.cycles.use_pixel_jitter=False;s.cycles.pixel_filter_type='BLACKMAN_HARRIS';s.cycles.filter_width=1.5
    s.cycles.max_bounces=s.cycles.diffuse_bounces=s.cycles.glossy_bounces=s.cycles.transmission_bounces=s.cycles.volume_bounces=12;s.cycles.transparent_max_bounces=16
    s.cycles.sample_clamp_direct=s.cycles.sample_clamp_indirect=s.eevee.clamp_surface_direct=s.eevee.clamp_surface_indirect=0
    camera=bpy.data.objects.new('IdentityCamera',bpy.data.cameras.new('IdentityCamera'));s.collection.objects.link(camera);camera.location=(0,0,5);camera.data.lens=50;camera.data.sensor_width=36;s.camera=camera
    rm,rss=mat('OriginalIdentityRootSSS','EEVEE','SSS');nm,nss=mat('OriginalForeignNeighbourSSS','EEVEE','SSS');nss.inputs['Color'].default_value=(.03,.9,.04,1)
    root_ob=plane('NativeLowIdentityRoot',[(-2,-2,0),(.65,-2,0),(.65,2,0),(-2,2,0)],rm)
    neighbour=plane('ActualNaturalNeighbour',[(.65,-2,0),(2,-2,0),(2,2,0),(.65,2,0)],nm)
    if a.path_kind=='mirror':
        mm,_=mat('ActualIdentityCYMirror','CYCLES','MIRROR');bpy.ops.mesh.primitive_plane_add(size=4,rotation=(0,math.pi/4,0));bpy.context.object.data.materials.append(mm)
    elif a.path_kind=='twoGlass':
        for z in (3,2):
            gm,_=mat('ActualIdentityCYGlass'+str(z),'CYCLES','GLASS');bpy.ops.mesh.primitive_plane_add(size=4,location=(0,0,z));bpy.context.object.data.materials.append(gm)
    lamp=bpy.data.objects.new('IdentityArea',bpy.data.lights.new('IdentityArea','AREA'));s.collection.objects.link(lamp);lamp.location=(1.3,-1.1,1.8) if a.path_kind=='mirror' else (1.6,-1.1,1.8);lamp.rotation_euler=(root_ob.location-lamp.location).to_track_quat('-Z','Y').to_euler();lamp.data.energy=300;lamp.data.shape='SQUARE';lamp.data.size=.3
    cm,_=mat('ActualIdentityCYColoredCaster','CYCLES','TRANSPARENT');bpy.ops.mesh.primitive_cube_add(size=.45,location=((2.35,.15,.55) if a.path_kind=='mirror' else (.55,.15,.65)));bpy.context.object.data.materials.append(cm)
    baseline,be=capture('baseline');data=neighbour.data;matrix=neighbour.matrix_world.copy();bpy.data.objects.remove(neighbour,do_unlink=True)
    meshes=[o for o in s.objects if o.type=='MESH'];filler_count=65536-len(meshes)
    fm,_=mat('NaturalFarOriginalEV','EEVEE','EMISSION');fme=bpy.data.meshes.new('NaturalFarMesh');fme.from_pydata([(0,0,0),(.001,0,0),(.001,.001,0),(0,.001,0)],[],[(0,1,2,3)]);fme.update();fme.materials.append(fm)
    for i in range(filler_count):
        # Keep original world bounds/shadow clipping unchanged: these are real
        # distinct logical meshes, outside the owned query footprint but inside
        # the already existing plane bounds. No hidden-render/culling shortcut.
        ob=bpy.data.objects.new('NaturalFar'+str(i),fme);ob.matrix_world=root_ob.matrix_world @ Matrix.Translation((1.998,1.998,0));s.collection.objects.link(ob)
    neighbour=bpy.data.objects.new('ActualNaturalFinalNeighbour',data);neighbour.matrix_world=matrix;s.collection.objects.link(neighbour)
    meshes=[o for o in s.objects if o.type=='MESH'];expected={o.session_uid for o in meshes};check('exact65537_real_logical_meshes',len(expected)==len(meshes)==65537);r.update(natural_objects=65537,filler_objects=filler_count)
    actual,e=capture('natural65537');bindings=e['source_view_object_bindings'];indices=[b['resource_index'] for b in bindings];keys={b['instance_id']:b for b in bindings}
    actual_uids={b['object_uid'] for b in bindings};dg_uids=set(received[-1]['render_source_mesh_uids']);live_uids={o.session_uid for o in s.objects if o.type=='MESH'}
    r['uid_diagnostics']=dict(expected_count=len(expected),actual_count=len(actual_uids),render_dg_count=len(dg_uids),live_count=len(live_uids),expected_missing=sorted(expected-actual_uids)[:32],unexpected_actual=sorted(actual_uids-expected)[:32],render_dg_missing=sorted(dg_uids-actual_uids)[:32],live_missing=sorted(live_uids-actual_uids)[:32],bindings=len(bindings),unique_instances=len(keys),instances=e['source_view_instances'],all_no_instance=all(not b['is_instance'] for b in bindings),all_zero_parent=all(b['parent_uid']==0 for b in bindings),all_zero_pid=all(tuple(b['persistent_id'])==(0,)*8 for b in bindings))
    check('all65537_actual_native_GPU_object_bindings_no_omission',len(bindings)==len(keys)==e['source_view_instances']==65537 and {b['object_uid'] for b in bindings}==expected and all(not b['is_instance'] and b['parent_uid']==0 and tuple(b['persistent_id'])==(0,)*8 for b in bindings))
    check('all65537_distinct_complete_positive_GPU_indices',len(set(indices))==65537 and min(indices)>0 and e['source_view_max_resource_index']==max(indices)>65535)
    own=[b for b in bindings if b['object_uid']==root_ob.session_uid];foreign=[b for b in bindings if b['object_uid']==neighbour.session_uid];check('root_and_foreign_exact_UIDs',len(own)==len(foreign)==1 and own[0]['instance_id']==e['instance_id'])
    low,high=own[0]['resource_index'],foreign[0]['resource_index'];check('actual_natural_GPU_low16_alias_not_reserved_gap',high>65535 and low!=high and low&65535==high&65535 and e['source_view_reserved_resources']==0)
    ids=e['subsurface_object_ids'];check('actual_original_UINT32_scratch_contains_both_distinct_aliases',low in ids and high in ids and ids[7*16+8]==low and set(ids)<={0,low,high});r['alias']=dict(root=low,neighbour=high,root_pixels=ids.count(low),neighbour_pixels=ids.count(high))
    primitive_counts=Counter(b['instance_id'] for b in e['source_view_primitive_bindings']);mesh_by_uid={o.session_uid:o for o in meshes};expected_counts={}
    for ob in meshes:ob.data.calc_loop_triangles();expected_counts[ob.session_uid]=len(ob.data.loop_triangles)
    check('every_real_mesh_all_primitive_bindings_retained',set(primitive_counts)==set(keys) and all(primitive_counts[k]==expected_counts[b['object_uid']] for k,b in keys.items()))
    check('zero_duplicate_or_omitted_full_primitive_identity',len({(b['instance_id'],b['primitive_id']) for b in e['source_view_primitive_bindings']})==len(e['source_view_primitive_bindings']))
    for b in e['source_view_primitive_bindings']:
        ob=mesh_by_uid[keys[b['instance_id']]['object_uid']];tri=ob.data.loop_triangles[b['primitive_id']]
        if tuple(b['corners'])!=tuple(tri.loops) or b['material_slot']!=tri.material_index or b['material_id']!=ob.data.materials[tri.material_index].session_uid or b['resource_index']!=keys[b['instance_id']]['resource_index']:raise AssertionError('natural exact primitive/slot/corner mismatch')
    check('every_actual_GPU_primitive_slot_corners_complete_exact',True);r['natural_primitive_bindings']=len(e['source_view_primitive_bindings'])
    fields=('status','shadow_event','joint_shadow_event','node_semantics','node_visibility','node_flags','node_bounces','backend','bounce','transparent_bounce','glossy_bounce','transmission_bounce','rng_pixel','rng_offset','mis_pdf','min_pdf','ray_time','dP','dD','position','direction','throughput','radiance','transmittance','native_state_untouched','resumed_once')
    check('same_original_native_path_and_single_Film_exact',actual['combined']==baseline['combined'] and actual['time']==baseline['time'] and actual['pixel']==baseline['pixel'] and len(actual['events'])==len(baseline['events']) and all(all(x[k]==y[k] for k in fields) for x,y in zip(actual['events'],baseline['events'])))
    base_low=next(b['resource_index'] for b in be['source_view_object_bindings'] if b['object_uid']==root_ob.session_uid);base_high=next(b['resource_index'] for b in be['source_view_object_bindings'] if b['resource_index']!=base_low and b['resource_index'] in be['subsurface_object_ids'])
    check('scratch_coverage_unchanged_only_full_ID_remapping',[{base_low:1,base_high:2}.get(x,0) for x in be['subsurface_object_ids']]==[{low:1,high:2}.get(x,0) for x in ids])
    check('original_graphs_samples_bounces_resolution_preserved',rss.bl_idname==nss.bl_idname=='ShaderNodeSubsurfaceScattering' and s.cycles.samples==s.eevee.taa_render_samples==64 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and s.render.resolution_x==s.render.resolution_y==16)
    r['status']='PASS_NATURAL65537_ACTUAL_PARENT_SSS_IDENTITY_STRUCTURAL_CASE_NOT_FULL_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    r.update(script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),pass_count=sum(c['passed'] for c in r['checks']));(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8')
    if Capture.is_registered:bpy.utils.unregister_class(Capture)
    print('BLENDERPP_NATURAL_SSS_IDENTITY',r['status'],r['pass_count'])
