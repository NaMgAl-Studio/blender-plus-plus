"""Actual64 CY parent SSS: full instance keys, negative scales and EV/CY slots.
Additional positive mapping components. Retains all old tests and settings;
NOT full32x48, independent originalparentFP32 reference, formal quality or P1.
"""
import argparse, datetime, hashlib, json, math, os, sys, traceback
from pathlib import Path
from collections import Counter
from mathutils import Matrix
import bpy, _cycles
sys.path.insert(0,str(Path(__file__).parent))
from hybrid_p1_sss_visibility import foreign_pixel_centres
from hybrid_p1_sss_gpu_reference import OriginalGpuRasterReference, named_native_foreign_pixels
p=argparse.ArgumentParser();p.add_argument('--out',required=True)
p.add_argument('--profile',choices=('SOURCE_COMPATIBLE','ENHANCED'),required=True)
p.add_argument('--path-kind',choices=('camera','mirror','twoGlass'),required=True)
p.add_argument('--variant',choices=('negative_nonuniform','neighbour_instances_coincident','root_instances_separated','mixed_slots','instance_negative_mixed'),required=True)
p.add_argument('--raster-reference')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
report=dict(status='RUNNING',scope='Actual64 nativeparent SSS instance/negative/mixedslot additional components; NOT allnonlocal/formalquality/P1',profile=a.profile,path_kind=a.path_kind,variant=a.variant,binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[],positive_samples={},mapping_witnesses=[])
received=[];gap=0
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_SSS_INSTANCE_MAPPING';bl_label='Actual SSS instance mapping';bl_use_shading_nodes=True
    def render(self,dg):
        try:
            expected=[]
            for inst in dg.object_instances:
                ob=inst.object
                if ob.type!='MESH' or not inst.show_self:continue
                original=ob.original;parent=inst.parent.original if inst.is_instance and inst.parent else None
                key=(original.session_uid,parent.session_uid if parent else 0,bool(inst.is_instance),tuple(inst.persistent_id) if inst.is_instance else (0,)*8)
                me=ob.data;me.calc_loop_triangles();triangles=[]
                for i,tri in enumerate(me.loop_triangles):
                    m=ob.material_slots[tri.material_index].material
                    triangles.append(dict(primitive_id=i,slot=tri.material_index,material_id=m.original.session_uid,material_name=m.original.name,backend={'EEVEE':1,'CYCLES':2}[m.hybrid_backend],corners=tuple(tri.loops),vertices=tuple(tri.vertices)))
                expected.append(dict(key=key,object_name=original.name,parent_name=parent.name if parent else None,negative=inst.matrix_world.to_3x3().determinant()<0,world_vertices=[list(inst.matrix_world@v.co) for v in me.vertices],triangles=triangles))
            values=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,7,i) for i in range(64)],0,2,1,None,1,gap)
            received.append(dict(mode=dg.mode,expected=expected,results=values))
        except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def check(n,v):
    report['checks'].append(dict(name=n,passed=bool(v)))
    if not v:raise AssertionError(n)
def full_key(b):return (b['object_uid'],b['parent_uid'],b['is_instance'],tuple(b['persistent_id']))
def mat(name, backend, kind, profile):
    m = bpy.data.materials.new(name)
    m.hybrid_backend = backend
    m.hybrid_node_semantics = profile
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.clear()
    shader = nodes.new({'SSS': 'ShaderNodeSubsurfaceScattering', 'MIRROR': 'ShaderNodeBsdfAnisotropic', 'GLASS': 'ShaderNodeBsdfGlass', 'TRANSPARENT': 'ShaderNodeBsdfTransparent'}[kind])
    output = nodes.new('ShaderNodeOutputMaterial')
    output.target = backend
    links.new(shader.outputs[0], output.inputs['Surface'])
    if kind == 'SSS':
        shader.inputs['Color'].default_value = (.5, .2, .1, 1)
        shader.inputs['Scale'].default_value = 2.
        shader.inputs['Radius'].default_value = (1., .35, .12)
    elif kind in ('MIRROR', 'GLASS'):
        shader.inputs['Color'].default_value = (1, 1, 1, 1)
        shader.inputs['Roughness'].default_value = 0
        if kind == 'GLASS':
            shader.inputs['IOR'].default_value = 1.45
    else:
        shader.inputs['Color'].default_value = (.2, .5, .8, 1)
    wrong = nodes.new('ShaderNodeOutputMaterial')
    wrong.target = 'CYCLES' if backend == 'EEVEE' else 'EEVEE'
    sentinel = nodes.new('ShaderNodeEmission')
    sentinel.inputs['Color'].default_value = (8, 0, 8, 1)
    links.new(sentinel.outputs[0], wrong.inputs['Surface'])
    return m, shader

def plane(name, vertices, material, mirror):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], [(0, 1, 2, 3)])
    mesh.update()
    ob = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(ob)
    mesh.materials.append(material)
    if mirror:
        ob.location = (3, 0, 0)
        ob.rotation_euler = (0, -math.pi/2, 0)
    return ob


def capture(tag):
    # Preserve real rays/64 samples and derive visibility from their actual
    # matrices, not from GPU scratch. A legitimate off-view sample must not
    # manufacture a foreign object, but the complete group must remain nonempty.
    dump=root/(tag+'-actual-parent-views');dump.mkdir(exist_ok=False)
    previous=os.environ.get('BLENDERPP_HYBRID_SSS_PARENT_VIEW_DUMP')
    os.environ['BLENDERPP_HYBRID_SSS_PARENT_VIEW_DUMP']=dump.as_posix()
    before=len(received)
    try:bpy.ops.render.render()
    finally:
        if previous is None:os.environ.pop('BLENDERPP_HYBRID_SSS_PARENT_VIEW_DUMP',None)
        else:os.environ['BLENDERPP_HYBRID_SSS_PARENT_VIEW_DUMP']=previous
    check(tag+'_one_actual_RENDER',len(received)==before+1);d=received[-1]
    metas=sorted(dump.glob('parent_*_meta.json'),key=lambda p:int(p.name.split('_')[1]))
    d['actual_parent_views']=[dict(path=str(p),sha256=hashlib.sha256(p.read_bytes()).hexdigest(),value=json.loads(p.read_text(encoding='utf8'))) for p in metas]
    f=root/(tag+'.json');f.write_text(json.dumps(d,indent=2),encoding='utf8');report['captures'].append(dict(path=str(f),sha256=hashlib.sha256(f.read_bytes()).hexdigest()));check(tag+'_all_original64_native_paths_no_exception',d.get('mode')=='RENDER' and 'error' not in d and len(d['results'])==64);return d

def pair_collection(objects,name,separated):
    c=bpy.data.collections.new(name)
    for ob in objects:
        for owner in list(ob.users_collection):owner.objects.unlink(ob)
        c.objects.link(ob)
    first=bpy.data.objects.new(name+'ParentA',None);first.instance_type='COLLECTION';first.instance_collection=c;bpy.context.scene.collection.objects.link(first)
    second=first.copy();second.name=name+'ParentB';bpy.context.scene.collection.objects.link(second)
    if separated:second.location=(0,5,0)
    return first,second
try:
    raster_reference=None
    if a.raster_reference:
        check('GPU_raster_reference_only_explicit_compound_geometry_domain',a.variant=='instance_negative_mixed')
        raster_reference=OriginalGpuRasterReference(a.raster_reference,a.path_kind)
        report['independent_GPU_raster_reference']=dict(path=str(raster_reference.path),sha256=raster_reference.sha256,helper_sha256=hashlib.sha256((Path(__file__).parent/'hybrid_p1_sss_gpu_reference.py').read_bytes()).hexdigest(),renderer_received_reference_inputs=False)
    bpy.utils.register_class(Capture);bpy.ops.wm.read_factory_settings(use_empty=True)
    s=bpy.context.scene;s.render.engine=Capture.bl_idname;s.world=None;s.render.resolution_x=s.render.resolution_y=16;s.render.resolution_percentage=100;s.cycles.device='CPU';s.cycles.samples=s.eevee.taa_render_samples=64;s.cycles.seed=11
    s.cycles.use_adaptive_sampling=s.cycles.use_denoising=s.cycles.use_light_tree=s.cycles.use_pixel_jitter=False;s.cycles.pixel_filter_type='BLACKMAN_HARRIS';s.cycles.filter_width=1.5
    s.cycles.max_bounces=s.cycles.diffuse_bounces=s.cycles.glossy_bounces=s.cycles.transmission_bounces=s.cycles.volume_bounces=12;s.cycles.transparent_max_bounces=16;s.cycles.sample_clamp_direct=s.cycles.sample_clamp_indirect=s.eevee.clamp_surface_direct=s.eevee.clamp_surface_indirect=0
    camera=bpy.data.objects.new('IdentityCamera',bpy.data.cameras.new('IdentityCamera'));s.collection.objects.link(camera);camera.location=(0,0,5);camera.data.lens=50;camera.data.sensor_width=36;s.camera=camera
    rm,rss=mat('OriginalMappingRootSSS','EEVEE','SSS',a.profile);nm,nss=mat('OriginalMappingNeighbourSSS','EEVEE','SSS',a.profile);nss.inputs['Color'].default_value=(.03,.9,.04,1)
    root_ob=plane('OriginalMappingRoot',[(-2,-2,0),(.65,-2,0),(.65,2,0),(-2,2,0)],rm,a.path_kind=='mirror')
    neighbour=plane('OriginalMappingNeighbour',[(.65,-2,0),(2,-2,0),(2,2,0),(.65,2,0)],nm,a.path_kind=='mirror')
    mixed=a.variant in ('mixed_slots','instance_negative_mixed');negative=a.variant in ('negative_nonuniform','instance_negative_mixed');root_instanced=a.variant in ('root_instances_separated','instance_negative_mixed');neighbour_instanced=a.variant=='neighbour_instances_coincident'
    if mixed:
        # Same mesh, actual adjacent EV SSS and native CY diffuse material slots.
        # Preserve real faces, not coincident faces or a converted EV alternate.
        strip=bpy.data.materials.new('NativeCYAdjacentSlot');strip.hybrid_backend='CYCLES';strip.hybrid_node_semantics=a.profile;nn,ll=strip.node_tree.nodes,strip.node_tree.links;nn.clear();diff=nn.new('ShaderNodeBsdfDiffuse');diff.inputs['Color'].default_value=(.02,.3,.8,1);out=nn.new('ShaderNodeOutputMaterial');out.target='CYCLES';ll.new(diff.outputs[0],out.inputs['Surface']);bad=nn.new('ShaderNodeOutputMaterial');bad.target='EEVEE';em=nn.new('ShaderNodeEmission');em.inputs['Color'].default_value=(8,0,8,1);ll.new(em.outputs[0],bad.inputs['Surface'])
        me=root_ob.data;me.clear_geometry();me.from_pydata([(-2,-2,0),(.65,-2,0),(.65,2,0),(-2,2,0),(1.2,-2,0),(1.2,2,0)],[],[(0,1,2,3),(1,4,5,2)]);me.materials.append(strip);me.polygons[0].material_index=0;me.polygons[1].material_index=1;me.update()
        ne=neighbour.data;ne.vertices[0].co.x=ne.vertices[3].co.x=1.2;ne.update()
    if negative:
        root_ob.scale=neighbour.scale=(-1.4,.7,1)
    root_parents=None;neighbour_parents=None
    if neighbour_instanced:neighbour_parents=pair_collection([neighbour],'ActualCoincidentSSSNeighbour',False)
    if root_instanced:root_parents=pair_collection([root_ob,neighbour],'ActualSSSRootCollection',True)
    if a.path_kind=='mirror':
        mm,_=mat('ActualMappingCYMirror','CYCLES','MIRROR',a.profile);bpy.ops.mesh.primitive_plane_add(size=4,rotation=(0,math.pi/4,0));bpy.context.object.data.materials.append(mm)
    elif a.path_kind=='twoGlass':
        for z in (3,2):
            gm,_=mat('ActualMappingCYGlass'+str(z),'CYCLES','GLASS',a.profile);bpy.ops.mesh.primitive_plane_add(size=4,location=(0,0,z));bpy.context.object.data.materials.append(gm)
    lamp=bpy.data.objects.new('IdentityArea',bpy.data.lights.new('IdentityArea','AREA'));s.collection.objects.link(lamp);lamp.location=(1.3,-1.1,1.8) if a.path_kind=='mirror' else (1.6,-1.1,1.8);lamp.rotation_euler=(root_ob.location-lamp.location).to_track_quat('-Z','Y').to_euler();lamp.data.energy=300;lamp.data.shape='SQUARE';lamp.data.size=.3
    cm,_=mat('ActualMappingCYColoredCaster','CYCLES','TRANSPARENT',a.profile);bpy.ops.mesh.primitive_cube_add(size=.45,location=((2.35,.15,.55) if a.path_kind=='mirror' else (.55,.15,.65)));bpy.context.object.data.materials.append(cm)
    captures={}
    for requested in (0,65535):
        gap=requested;tag='low' if gap==0 else 'high';d=capture(tag);captures[gap]=d['results'];expected={tuple(row['key'][:3])+(tuple(row['key'][3]),):row for row in d['expected']}
        check(tag+'_complete_renderDG_full_keys_unique',len(expected)==len(d['expected']) and expected)
        positives=[];colors=0;foreign_positive_samples=[];views={row['value']['sample']:row for row in d['actual_parent_views']};check(tag+'_all_actual_parent_view_records_owned_no_duplicate',len(views)==len(d['actual_parent_views']) and all(hashlib.sha256(Path(row['path']).read_bytes()).hexdigest()==row['sha256'] for row in views.values()))
        for i,q in enumerate(d['results']):
            t=tag+str(i);check(t+'_complete_actual_native_path_not_black_failure',q['status']=='CompleteNativePath')
            for e in (e for e in q['events'] if e['backend']==1 and not e['shadow_event']):
                positives.append(i);check(t+'_actual_root_SSS_original_graph',e['material_id']==rm.session_uid and e['native_subsurface_neighbourhood'] and e['subsurface_sample_len']==16 and e['subsurface_object_id_bits']==e['subsurface_transport_bits']==32 and e['raster_uuid_keys_validated']==2560 and e['subsurface_full_texels']==256)
                bindings=e['source_view_object_bindings'];by_id={b['instance_id']:b for b in bindings};by_key={full_key(b):b for b in bindings};indices={b['resource_index'] for b in bindings}
                check(t+'_every_full_instance_key_exact_RENDER_depsgraph',set(by_key)==set(expected) and len(by_key)==len(by_id)==len(indices)==len(bindings)==e['source_view_instances'])
                own=by_id[e['instance_id']];check(t+'_root_originalUID_and_actual_GPU_index',own['object_uid']==root_ob.session_uid and own['resource_index']==e['source_view_resource_id']&0x7fffffff and e['source_view_reserved_resources']==gap)
                if negative:check(t+'_actual_negative_nonuniform_handedness',expected[full_key(own)]['negative'] and bool(e['source_view_resource_id']&0x80000000) and tuple(root_ob.scale)==tuple(neighbour.scale) and root_ob.scale.x<0 and root_ob.scale.y!=abs(root_ob.scale.x))
                if root_instanced:check(t+'_true_root_collection_instance_parent_and_PID',own['is_instance'] and own['parent_uid']==root_parents[0].session_uid and tuple(own['persistent_id'])!=((0,)*8))
                if neighbour_instanced:
                    ns=[b for b in bindings if b['object_uid']==neighbour.session_uid];check(t+'_same_transform_neighbours_not_merged',len(ns)==2 and {b['parent_uid'] for b in ns}=={o.session_uid for o in neighbour_parents} and all(b['is_instance'] for b in ns) and len({b['instance_id'] for b in ns})==2)
                rows=e['source_view_primitive_bindings'];seen=set();authorized=set()
                for b in rows:
                    ins=by_id[b['instance_id']];desc=expected[full_key(ins)];tri=desc['triangles'][b['primitive_id']];key=(b['instance_id'],b['primitive_id'])
                    if key in seen or b['material_slot']!=tri['slot'] or b['material_id']!=tri['material_id'] or b['backend']!=tri['backend'] or tuple(b['corners'])!=tuple(tri['corners']) or b['resource_index']!=ins['resource_index']:raise AssertionError(t+'_exact_GPU_primitive_slot_corner_mapping')
                    seen.add(key)
                    if b['backend']==1:authorized.add((b['instance_id'],b['primitive_id'],b['material_id']))
                check(t+'_all_original_GPU_primitives_no_duplicate_omission_or_wrong_slot',len(rows)==sum(len(desc['triangles']) for desc in expected.values()) and all(sum(b['instance_id']==ins for b in rows)==len(expected[full_key(ob)]['triangles']) for ins,ob in by_id.items()))
                if mixed:
                    own_rows=[b for b in rows if b['instance_id']==e['instance_id']];check(t+'_same_mesh_real_EV_and_CY_batches',len(own_rows)==4 and {b['material_slot'] for b in own_rows}=={0,1} and {b['backend'] for b in own_rows}=={1,2} and e['native_cy_slot_exclusions']>0 and e['source_cycles_shader_evaluations']>0 and any(row[0]==own['resource_index'] and row[1]==2 for row in e['source_view_observed_primitive_keys']))
                ids=e['subsurface_object_ids'];foreign={b['resource_index'] for b in bindings if b['object_uid']==neighbour.session_uid}
                check(t+'_native_UINT32_scratch_exact_centre_and_all_authorized_IDs',len(ids)==256 and ids[7*16+8]==own['resource_index'] and own['resource_index'] in ids and set(ids)<={0}|indices)
                check(t+'_same_actual_parent_matrix_identity_extent_sample',i in views and views[i]['value']['instance_id']==e['instance_id'] and views[i]['value']['material_id']==e['material_id'] and views[i]['value']['epoch']==q['epoch'] and views[i]['value']['resource_gap']==gap and views[i]['value']['extent']==[16,16] and views[i]['value']['pixel']==[8,7] and views[i]['value']['reference_texture_inputs'] is False)
                if a.variant=='instance_negative_mixed':
                    # Only this compounded fixture has the disproved every-sample
                    # foreign-positive premise. Its independent original geometry
                    # oracle excludes any unsupported foreground-coverage ambiguity.
                    expected_foreign=raster_reference.expected(d['expected'],views[i]['value']) if raster_reference else foreign_pixel_centres(d['expected'],views[i]['value'],neighbour.session_uid)
                    actual_foreign=named_native_foreign_pixels(d['expected'],bindings,ids,neighbour.name) if raster_reference else {pixel:full_key(by_id[next(b['instance_id'] for b in bindings if b['resource_index']==oid)]) for pixel,oid in enumerate(ids) if oid in foreign}
                    check(t+'_every_foreign_pixel_exact_independent_RENDER_geometry_visibility',set(actual_foreign)==set(expected_foreign) and all(actual_foreign[pixel] in expected_foreign[pixel] for pixel in actual_foreign))
                    if expected_foreign:foreign_positive_samples.append(i)
                else:
                    # Retain the original strict per-sample non-vacuity check for
                    # all four already valid fixtures. A geometry-only oracle is
                    # not used to pretend it knows native CY foreground alpha.
                    check(t+'_real_foreign_SSS_per_sample_retained',bool(set(ids)&foreign))
                    foreign_positive_samples.append(i)
                if gap:check(t+'_real_high_GPU_domain_not_metadata_only',max(set(ids))>65535 and e['source_view_max_resource_index']>65535)
                check(t+'_same_native_parent_untouched_resume_once_Film',e['native_state_untouched'] and e['resumed_once'] and all(math.isfinite(v) for v in e['radiance']) and any(v>0 for v in e['radiance']) and all(abs(q['combined'][c]-e['radiance'][c]*e['throughput'][c])<=3e-5*max(1,abs(q['combined'][c])) for c in range(3)))
                check(t+'_nonempty_original_joint_all_exact_mapped_receivers',e['joint_visibility_replayed'] and bool(e['joint_samples']) and len(e['joint_samples'])==len(e['subsurface_shadow_receivers'])==e['joint_shadow_segment_count'] and all(0<=x<16 and 0<=y<16 and (ins,prim,mat) in authorized for x,y,ins,prim,mat in e['subsurface_shadow_receivers']))
                colors+=sum(min(s['joint_visibility'])<1 and max(s['joint_visibility'])-min(s['joint_visibility'])>1e-5 for s in e['joint_samples'])
                if a.path_kind=='mirror':check(t+'_actual_native_glossy_bounce',e['glossy_bounce']>=1 and e['bounce']>=1)
                if a.path_kind=='twoGlass':check(t+'_actual_native_twoGlass_transmission',e['transmission_bounce']>=2 and e['bounce']>=2)
                report['mapping_witnesses'].append(dict(domain=tag,sample=i,root_key=full_key(own),root_resource=own['resource_index'],foreign_resources=sorted(set(ids)&foreign),complete_instances=len(bindings),complete_primitives=len(rows),colored_joint=colors))
        report['positive_samples'][tag]=positives;check(tag+'_real_positive_paths_and_colored_CY_caster_retained',bool(positives) and colors>0);check(tag+'_independently_visible_foreign_SSS_nonempty_complete_group',bool(foreign_positive_samples));report.setdefault('foreign_positive_samples',{})[tag]=foreign_positive_samples;check(tag+'_all_actual_parent_view_records_consumed',set(views)==set(positives))
    for i,(low,high) in enumerate(zip(captures[0],captures[65535])):
        check(str(i)+'_same_actual_native_path_and_single_Film_in_both_ID_domains',low['status']==high['status'] and low['combined']==high['combined'] and len(low['events'])==len(high['events']))
        le=[e for e in low['events'] if e['backend']==1 and not e['shadow_event']];he=[e for e in high['events'] if e['backend']==1 and not e['shadow_event']];check(str(i)+'_SSS_FP32_radiance_and_convolution_invariant',len(le)==len(he) and all(x['radiance']==y['radiance'] and x['subsurface_changed_direct_elements']==y['subsurface_changed_direct_elements'] for x,y in zip(le,he)))
    check('all_original_SSS_graphs_and_settings_retained',rss.bl_idname==nss.bl_idname=='ShaderNodeSubsurfaceScattering' and s.cycles.samples==s.eevee.taa_render_samples==64 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and s.render.resolution_x==s.render.resolution_y==16)
    report['status']='PASS_ACTUAL64_SSS_INSTANCE_NEGATIVE_MIXED_SLOT_COMPONENT_CASE_NOT_FULL_P1'
except Exception:report.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    report.update(visibility_helper_sha256=hashlib.sha256((Path(__file__).parent/'hybrid_p1_sss_visibility.py').read_bytes()).hexdigest(),script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),pass_count=sum(c['passed'] for c in report['checks']));(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    if Capture.is_registered:bpy.utils.unregister_class(Capture)
print('BLENDERPP_SSS_INSTANCE_MAPPING',report['status'],report['pass_count'])
