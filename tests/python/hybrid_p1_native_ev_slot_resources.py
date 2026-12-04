"""Actual Source path native EV-slot resources on mixed backend mesh.
All64 diagnostic camera paths retained; not fullSSS/32x48/formalquality/P1.
"""
import argparse,datetime,hashlib,importlib.util,json,math,sys,traceback,uuid
from pathlib import Path
import bpy,_cycles
from mathutils import Matrix
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
spec=importlib.util.spec_from_file_location('original_native_slot_inputs',Path(__file__).with_name('hybrid_p1_raycast_fixture.py'));f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
r=dict(status='RUNNING',scope='Actual native EV slots/resources and originalCY coverage only; NOT parentSSS/fullP1',binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[])
received=[]
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_NATIVE_SLOT_SYNC';bl_label='Native EV/CY slot sync';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(dict(mode=dg.mode,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,8,i) for i in range(64)],0,2,1,None,1)))
        except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def check(n,v):
    r['checks'].append(dict(name=n,passed=bool(v)))
    if not v:raise AssertionError(n)
def material(name,backend):
    m=bpy.data.materials.new(name);m.hybrid_backend=backend;n=m.node_tree.nodes;l=m.node_tree.links;n.clear();bs=n.new('ShaderNodeBsdfDiffuse');out=n.new('ShaderNodeOutputMaterial');out.target=backend;l.new(bs.outputs[0],out.inputs['Surface'])
    if backend=='CYCLES':
        wrong=n.new('ShaderNodeOutputMaterial');wrong.target='EEVEE';tr=n.new('ShaderNodeBsdfTransparent');l.new(tr.outputs[0],wrong.inputs['Surface'])
    return m
try:
    bpy.utils.register_class(Capture)
    for tag,same in (('separate_objects',False),('one_mesh_EV_CY_slots',True)):
        s,caller,right,m,em=f.build(False,'EEVEE',seed=11,samples=64,resolution=16);s.render.engine=Capture.bl_idname;m.hybrid_node_semantics='SOURCE_COMPATIBLE';f.attach_original_node(m,em,'Is Hit',direction=(.4,0,1))
        right.matrix_world=Matrix.Translation((.4,0,1))@Matrix.Diagonal((.2,.2,1,1))@Matrix.Translation((-3,0,-1));right.data.materials.clear();ev=material('ActualNativeEVTarget','EEVEE');right.data.materials.append(ev)
        left=right.copy();left.data=right.data.copy();left.name='ActualNativeCYTarget';s.collection.objects.link(left);left.matrix_world=Matrix.Translation((-.4,0,1))@Matrix.Diagonal((.2,.2,1,1))@Matrix.Translation((-3,0,-1));left.data.materials.clear();cy=material('ActualNativeCYOnly','CYCLES');left.data.materials.append(cy)
        if same:
            vertices=[tuple(right.matrix_world@v.co) for v in right.data.vertices]+[tuple(left.matrix_world@v.co) for v in left.data.vertices];mesh=bpy.data.meshes.new('ActualMixedNativeSlots');mesh.from_pydata(vertices,[],[(0,1,2,3),(4,5,6,7)]);mesh.materials.append(ev);mesh.materials.append(cy);mesh.polygons[1].material_index=1;mesh.update();right.data=mesh;right.matrix_world=Matrix.Identity(4);bpy.data.objects.remove(left,do_unlink=True)
        before=len(received);bpy.ops.render.render();check(tag+'_one_actual_RENDER',len(received)==before+1);d=received[-1];file=root/(tag+'.json');file.write_text(json.dumps(d,indent=2),encoding='utf-8');r['captures'].append(dict(path=str(file),sha256=hashlib.sha256(file.read_bytes()).hexdigest()));check(tag+'_all64_real_paths_not_subset','error' not in d and d['mode']=='RENDER' and len(d['results'])==64 and all(q['status']=='CompleteNativePath' for q in d['results']))
        # Actual renderer status spelling is checked below without accepting arbitrary success.
        events=[e for q in d['results'] for e in q['events'] if e['source_view_ready'] and not e['shadow_event']]
        check(tag+'_real_Source_native_queries',bool(events))
        for i,e in enumerate(events):
            check(tag+str(i)+'_native_EV_slots_bound_and_CY_not_compiled',e['native_slot_filter_active'] and e['native_ev_slot_syncs']>=2 and e['native_cy_slot_exclusions']>=1)
            check(tag+str(i)+'_all_original_source_primitive_targets',e['source_uuid_keys_validated']==1280 and e['source_view_primitive_id_bits']==32 and e['node_query_prefix_replayed'] and e['native_state_untouched'] and e['resumed_once'])
            bindings=e['source_view_primitive_bindings'];check(tag+str(i)+'_originalBackend_coverage_ownership',any(b['material_id']==ev.session_uid and b['backend']==1 and b['prepass_shader_uuid']&(1<<11) for b in bindings) and any(b['material_id']==cy.session_uid and b['backend']==2 and b['prepass_shader_uuid']==0 for b in bindings))
        check(tag+'_all_original_graphs_and_settings_retained',s.cycles.samples==s.eevee.taa_render_samples==64 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and s.render.resolution_x==s.render.resolution_y==16 and cy.hybrid_backend=='CYCLES' and any(n.target=='EEVEE' for n in cy.node_tree.nodes if n.type=='OUTPUT_MATERIAL'))
    r['status']='PASS_NATIVE_EV_SLOT_RESOURCES_AND_CY_EXCLUSION_COMPONENT_NOT_FULL_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    r['script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();r['pass_count']=sum(q['passed'] for q in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
    if Capture.is_registered:bpy.utils.unregister_class(Capture)
print('BLENDERPP_NATIVE_SLOT_SYNC',r['status'],r['pass_count'])
