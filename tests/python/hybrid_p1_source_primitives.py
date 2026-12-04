"""Original GPU IBO/material batch mapping only; NOT per-node hit identity or P1.
Actual 21,846-triangle large mesh forces 65,538 original corners/32-bit indices.
All original component and final quality matrices remain required separately.
"""
import argparse, datetime, hashlib, importlib.util, json, math, sys, traceback, uuid
from pathlib import Path
import bpy, _cycles
from mathutils import Matrix
p=argparse.ArgumentParser()
g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8])
root.mkdir(parents=True,exist_ok=False)
spec=importlib.util.spec_from_file_location('original_source_primitives',Path(__file__).with_name('hybrid_p1_raycast_fixture.py'))
f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
report=dict(status='RUNNING',scope='Exact original GPU IndexBuf -> full instance/slot/common corners map; NOT Source hit sidecar/nonlocal/full P1',binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[])
received=[]
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_SOURCE_PRIMITIVES';bl_label='Original GPU primitive mapping';bl_use_shading_nodes=True
    def render(self,dg):
        try:
            expected={}
            for instance in dg.object_instances:
                obj=instance.object
                if obj.type!='MESH':continue
                uid=obj.original.session_uid;mesh=obj.data;mesh.calc_loop_triangles()
                values=[dict(primitive_id=t.index,corners=tuple(t.loops),material_slot=t.material_index,material_id=obj.material_slots[t.material_index].material.original.session_uid if t.material_index<len(obj.material_slots) else 0) for t in mesh.loop_triangles]
                if uid in expected and expected[uid]!=values:raise AssertionError('Same original UID has inconsistent evaluated primitives')
                expected[uid]=values
            received.append(dict(mode=dg.mode,expected=expected,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,8,0)],0,2,1,None,1)))
        except Exception as exc:received.append(dict(error=str(exc),traceback=traceback.format_exc()))
def check(name,value):
    report['checks'].append(dict(name=name,passed=bool(value)))
    if not value:raise AssertionError(name)
def material(name,backend):
    mat=bpy.data.materials.new(name);mat.hybrid_backend=backend;nodes=mat.node_tree.nodes;links=mat.node_tree.links;nodes.clear()
    bsdf=nodes.new('ShaderNodeBsdfDiffuse');out=nodes.new('ShaderNodeOutputMaterial');out.target=backend;links.new(bsdf.outputs[0],out.inputs['Surface'])
    if backend=='CYCLES':
        wrong=nodes.new('ShaderNodeOutputMaterial');wrong.target='EEVEE';transparent=nodes.new('ShaderNodeBsdfTransparent');links.new(transparent.outputs[0],wrong.inputs['Surface'])
    return mat
def build(large=False):
    scene,caller,target,mat,em=f.build(False,'EEVEE',seed=11,samples=64,resolution=16)
    scene.render.engine=Capture.bl_idname;mat.hybrid_node_semantics='SOURCE_COMPATIBLE';f.attach_original_node(mat,em,'Is Hit',direction=(.4,0,1))
    # The first two real triangles are the original near target quad; all added
    # triangles are distinct real surfaces outside the primary ray, not ID gaps.
    vertices=[(2,-1,1),(4,-1,1),(4,1,1),(2,1,1)];faces=[(0,1,2),(0,2,3)]
    count=21846 if large else 8
    for i in range(count-2):
        x=20+(i%256)*.02;y=(i//256)*.02;k=len(vertices)
        vertices.extend([(x,y,1),(x+.01,y,1),(x,y+.01,1)]);faces.append((k,k+1,k+2))
    mesh=bpy.data.meshes.new('Actual32BitMesh' if large else 'Actual16BitMesh');mesh.from_pydata(vertices,[],faces);mesh.update();target.data=mesh
    ev=material('OriginalEVSlot0','EEVEE');second=material('OriginalEVSlot1' if large else 'OriginalCYSlot1','EEVEE' if large else 'CYCLES')
    # Slot 2 deliberately reuses slot 0's material. Material UID cannot replace
    # the material slot when decoding a sorted batch.
    for m in (ev,second,ev,material('UnusedOriginalSlot','EEVEE')):mesh.materials.append(m)
    pattern=(0,2,1,0,2,1,0,2)
    for poly in mesh.polygons:poly.material_index=pattern[poly.index%len(pattern)]
    if large:mesh.polygons[-1].material_index=0  # Actual odd ushort subrange starts.
    target.matrix_world=Matrix.Translation((.4,0,1))@Matrix.Diagonal((.2,.2,1,1))@Matrix.Translation((-3,0,-1))
    return scene,caller,target,mat

def capture(tag,bits,positive=True):
    before=len(received);bpy.ops.render.render();check(tag+'_one_native_render',len(received)==before+1)
    data=received[-1];file=root/(tag+'.json');file.write_text(json.dumps(data,indent=2),encoding='utf-8')
    report['captures'].append(dict(path=str(file),sha256=hashlib.sha256(file.read_bytes()).hexdigest()))
    if not positive:
        check(tag+'_explicit_invalid_slot_not_default_black','InvalidMaterialSlot' in data.get('error','') or any('InvalidMaterialSlot' in r['status'] for r in data.get('results',[])))
        return
    check(tag+'_actual_render_complete','error' not in data and data['mode']=='RENDER' and len(data['results'])==1 and data['results'][0]['status']=='CompleteNativePath')
    result=data['results'][0];events=[e for e in result['events'] if e['backend']==1 and e['source_view_ready'] and not e['shadow_event']]
    check(tag+'_original_Source_single_query',len(events)==1);e=events[0]
    check(tag+'_original_screen_path_not_world_replacement',e['node_semantics']==0 and not any(n['operation'] in (1,2) for n in e['node_queries']))
    check(tag+'_single_unchanged_native_state_and_Film',e['native_state_untouched'] and e['resumed_once'] and all(math.isfinite(v) and abs(v-t*c)<=3e-6 for v,t,c in zip(result['combined'][:3],e['throughput'],e['radiance'])))
    objects={b['resource_index']:b for b in e['source_view_object_bindings']};bindings=e['source_view_primitive_bindings']
    expected={(resource,t['primitive_id']):t for resource,b in objects.items() for t in data['expected'][b['object_uid']]}
    actual={(b['resource_index'],b['primitive_id']):b for b in bindings}
    check(tag+'_all_original_primitives_mapped_no_duplicate_or_omission',len(actual)==len(bindings)==len(expected) and set(actual)==set(expected))
    problems=[]
    for key,t in expected.items():
        b=actual[key];ob=objects[b['resource_index']]
        if not (tuple(b['corners'])==tuple(t['corners']) and b['material_slot']==t['material_slot'] and b['material_id']==t['material_id'] and b['instance_id']==ob['instance_id']):problems.append(key)
    check(tag+'_every_actual_GPU_corner_slot_material_full_instance_exact',not problems)
    groups={}
    for b in bindings:groups.setdefault((b['resource_index'],b['material_slot']),[]).append(b)
    starts=[];odd=False;reordered=False
    for (resource,slot),values in groups.items():
        values.sort(key=lambda b:b['batch_primitive'])
        ordered=[t for t in data['expected'][objects[resource]['object_uid']] if t['material_slot']==slot]
        check(tag+'_resource_'+str(resource)+'_slot_'+str(slot)+'_original_sorted_triangle_order',[b['primitive_id'] for b in values]==[t['primitive_id'] for t in ordered] and [b['batch_primitive'] for b in values]==list(range(len(values))))
        start=3*sum(t['material_slot']<slot for t in data['expected'][objects[resource]['object_uid']])
        check(tag+'_resource_'+str(resource)+'_slot_'+str(slot)+'_real_parent_subrange',all(b['index_start']==start and b['index_base']==0 for b in values))
        starts.append(start);odd|=start%2==1;reordered|=any(b['primitive_id']!=b['batch_primitive'] for b in values)
    check(tag+'_real_nonzero_and_odd16bit_subrange_retained',any(s>0 for s in starts) and odd)
    check(tag+'_local_PrimitiveID_not_assumed_common_PrimitiveID',reordered)
    target_objects=[b for b in objects.values() if b['object_uid']==target.session_uid]
    target_resources={b['resource_index'] for b in target_objects};target_bindings=[b for b in bindings if b['resource_index'] in target_resources]
    check(tag+'_actual_target_original_GPU_index_width',target_bindings and all(b['index_bits']==bits for b in target_bindings))
    check(tag+'_source_caller_keeps_original16bit_indices',all(b['index_bits']==16 for b in bindings if b['resource_index'] not in target_resources))
    check(tag+'_duplicate_material_different_slots_not_merged',{b['material_slot'] for b in target_bindings}=={0,1,2} and len({b['material_id'] for b in target_bindings if b['material_slot'] in (0,2)})==1)
    check(tag+'_real_GPU_readbacks_nonzero_and_cached',0<e['source_index_readbacks']<=len(groups)+len(objects))
    check(tag+'_original_samples_resolution_bounces_unchanged',scene.cycles.samples==scene.eevee.taa_render_samples==64 and scene.render.resolution_x==scene.render.resolution_y==16 and scene.cycles.max_bounces==12 and scene.cycles.transparent_max_bounces==16)
    report.setdefault('observations',[]).append(dict(case=tag,mapped_primitives=len(bindings),decoded_original_buffers=e['source_index_readbacks'],target_bits=bits,target_objects=len(target_objects)))
    return e
try:
    bpy.utils.register_class(Capture)
    scene,caller,target,mat=build();capture('small16_mixed_original_slots',16)
    target.scale.x=-.2;capture('small16_negative_nonuniform',16)
    # Real linked mesh objects keep the same original batch but distinct IDs.
    duplicate=target.copy();duplicate.name='SameMeshDistinctObject';scene.collection.objects.link(duplicate);duplicate.location.x+=2
    capture('small16_shared_mesh_distinct_objects',16)
    bpy.data.objects.remove(duplicate,do_unlink=True)
    old=target.data.polygons[0].material_index;target.data.polygons[0].material_index=99;target.data.update();capture('invalid_material_slot',16,False)
    target.data.polygons[0].material_index=old;target.data.update();capture('restored_exact_native_map',16)
    scene,caller,target,mat=build(True);check('large32_exact65538_real_corners',len(target.data.loops)==65538 and len(target.data.polygons)==21846)
    capture('large32_real_original_mesh',32)
    target.scale.x=-.2;capture('large32_negative_nonuniform',32)
    report['status']='PASS_ACTUAL_GPU_INDEX16_32_MATERIAL_SUBRANGE_PRIMITIVE_MAPPING_NOT_HIT_SIDECAR_OR_P1'
except Exception:
    report['status']='FAIL_ORIGINAL_GPU_INDEX_PRIMITIVE_COMPONENT';report['traceback']=traceback.format_exc();raise
finally:
    report['script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();report['finished_at']=datetime.datetime.now().astimezone().isoformat();report['passed_checks']=sum(c['passed'] for c in report['checks']);(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    if Capture.is_registered:bpy.utils.unregister_class(Capture)
print('BLENDERPP_SOURCE_PRIMITIVE_COMPONENT',report['status'],report['passed_checks'])
