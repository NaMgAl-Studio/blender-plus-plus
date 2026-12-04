"""Actual Source object identity/GPU16-bit-alias components; NOT full P1.
The natural run has 65,537 real logical mesh objects. No render quality setting
or primitive/sample from the retained previous suites is changed or deleted.
"""
import argparse, datetime, hashlib, importlib.util, json, math, sys, traceback, uuid
from pathlib import Path
import bpy, _cycles
from mathutils import Matrix

p=argparse.ArgumentParser()
outputs=p.add_mutually_exclusive_group(required=True);outputs.add_argument('--out');outputs.add_argument('--out-root')
p.add_argument('--mode',choices=('controlled','natural'),required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
spec=importlib.util.spec_from_file_location('identity_frozen_geometry',Path(__file__).with_name('hybrid_p1_raycast_fixture.py'))
f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
report=dict(status='RUNNING',scope='Source original screen/real GPU object indices/full instance keys only; NOT complete primitive/nonlocal/P1',mode=a.mode,binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[])
received=[];gap=65535
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_SOURCE_IDENTITY';bl_label='Actual Source full identity';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(dict(mode=dg.mode,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,8,0)],0,2,1,None,1,gap)))
        except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def check(name,value):
    report['checks'].append(dict(name=name,passed=bool(value)))
    if not value:raise AssertionError(name)
def near(x,y):return len(x)==len(y) and all(math.isfinite(v) and abs(v-w)<=3e-6 for v,w in zip(x,y))
def build(backend,output='Is Hit',only_local=False,negative=False):
    scene,caller,target,mat,em=f.build(False,'EEVEE',seed=11,samples=64,resolution=16)
    scene.render.engine=Capture.bl_idname;mat.hybrid_node_semantics='SOURCE_COMPATIBLE'
    target.matrix_world=Matrix.Translation((.4,0,1))@Matrix.Diagonal((-.2,.3,1,1) if negative else (.2,.2,1,1))@Matrix.Translation((-3,0,-1))
    if negative:caller.scale.x=-1
    node=f.attach_original_node(mat,em,output,direction=(.4,0,1),only_local=only_local)
    tm=target.data.materials[0];tm.hybrid_backend=backend;tn=tm.node_tree.nodes;tl=tm.node_tree.links;tn.clear()
    bsdf=tn.new('ShaderNodeBsdfDiffuse');out=tn.new('ShaderNodeOutputMaterial');out.target=backend;tl.new(bsdf.outputs[0],out.inputs['Surface'])
    if backend=='CYCLES':
        wrong=tn.new('ShaderNodeOutputMaterial');wrong.target='EEVEE';transparent=tn.new('ShaderNodeBsdfTransparent');tl.new(transparent.outputs[0],wrong.inputs['Surface'])
    return scene,caller,target,mat,node

def capture(tag,caller,target,expected,alias=True,expected_objects=None,expected_parent=None):
    before=len(received);bpy.ops.render.render();check(tag+'_one_actual_render_callback',len(received)==before+1)
    data=received[-1];file=root/(tag+'.json');file.write_text(json.dumps(data,indent=2),encoding='utf-8');report['captures'].append(dict(path=str(file),sha256=hashlib.sha256(file.read_bytes()).hexdigest()))
    check(tag+'_actual_render_no_exception',data.get('mode')=='RENDER' and 'error' not in data and len(data['results'])==1)
    r=data['results'][0];check(tag+'_actual_complete_native_path',r['status']=='CompleteNativePath')
    events=[e for e in r['events'] if e['backend']==1 and not e['shadow_event'] and e['source_view_ready']]
    check(tag+'_one_original_EV_Source_graph',len(events)==1);e=events[0]
    check(tag+'_native_state_and_single_Film',e['native_state_untouched'] and e['resumed_once'] and near(r['combined'][:3],tuple(t*c for t,c in zip(e['throughput'],e['radiance']))))
    check(tag+'_original_screen_no_world_node_substitution',e['node_semantics']==0 and not any(q['operation'] in (1,2) for q in e['node_queries']))
    check(tag+'_physical_UINT32_and_real_gap',e['source_view_object_id_bits']==32 and e['source_view_reserved_resources']==gap)
    bindings=e['source_view_object_bindings'];indices=[b['resource_index'] for b in bindings]
    check(tag+'_all_indices_unique_positive_and_all_expected_instances',len(indices)==len(set(indices))==e['source_view_instances'] and all(0<i<=0x7fffffff for i in indices))
    own=[b for b in bindings if b['object_uid']==caller.session_uid and not b['is_instance']]
    target_binding=[b for b in bindings if b['object_uid']==target.session_uid]
    check(tag+'_caller_complete_uid_not_handedness',len(own)==1 and own[0]['parent_uid']==0 and tuple(own[0]['persistent_id'])==(0,)*8 and own[0]['instance_id']==e['instance_id'] and own[0]['resource_index']==(e['source_view_resource_id']&0x7fffffff))
    check(tag+'_target_complete_uid_bound',bool(target_binding))
    observed=set(e['source_view_observed_ids']);check(tag+'_actual_GPU_readback_only_authorized_indices',observed and observed <= ({0}|set(indices)))
    actual=[b for b in target_binding if b['resource_index'] in observed]
    check(tag+'_real_target_triangle_wrote_actual_GPU_ID',bool(actual))
    if expected_parent is not None:
        requested=[b for b in target_binding if b['parent_uid']==expected_parent.session_uid]
        check(tag+'_actual_instance_complete_parent_PID',bool(requested) and all(b['is_instance'] and len(b['persistent_id'])==8 for b in requested))
    if alias:
        aliases=[b for b in actual if (b['resource_index']&0xffff)==(own[0]['resource_index']&0xffff) and b['resource_index']!=own[0]['resource_index']]
        check(tag+'_actual_GPU_low16_alias_not_CPU_only_or_forged_constant',bool(aliases) and e['source_view_max_resource_index']>65535)
        report.setdefault('verified_actual_aliases',[]).append(dict(case=tag,caller=own[0]['resource_index'],targets=[b['resource_index'] for b in aliases]))
    if expected_objects is not None:
        check(tag+'_all_natural_objects_synchronized_no_scene_omission',len(bindings)==len(expected_objects) and {b['object_uid'] for b in bindings}==expected_objects and gap==0)
    check(tag+'_fixed_original_node_expected',near(e['radiance'],expected))
    check(tag+'_original_samples_bounces_resolution_unchanged',bpy.context.scene.cycles.samples==64 and bpy.context.scene.eevee.taa_render_samples==64 and bpy.context.scene.render.resolution_x==bpy.context.scene.render.resolution_y==16 and bpy.context.scene.cycles.max_bounces==12 and bpy.context.scene.cycles.transparent_max_bounces==16)
    return e
try:
    bpy.utils.register_class(Capture)
    for bad in (-1,1,65534,65536):
        try:_cycles.debug_hybrid_native_paths(0,0,0,0,[],0,2,1,None,1,bad)
        except ValueError as exc:check('invalid_real_resource_gap_'+str(bad),'explicitly 0 or 65535' in str(exc))
        else:check('invalid_real_resource_gap_'+str(bad),False)
    if a.mode=='controlled':
        for backend in ('EEVEE','CYCLES'):
            for negative in (False,True):
                for output,local,expected in (('Is Hit',False,(1,1,1)),('Self Hit',False,(0,0,0)),('Is Hit',True,(0,0,0))):
                    scene,caller,target,mat,node=build(backend,output,local,negative)
                    capture(backend+('_negative' if negative else '_positive')+'_'+output.replace(' ','_')+('_local' if local else ''),caller,target,expected)
            # Actual collection instance plus a distinct same-transform instance.
            scene,caller,target,mat,node=build(backend,'Self Hit')
            collection=bpy.data.collections.new('ActualIdentityTargetCollection')
            for owner in list(target.users_collection):owner.objects.unlink(target)
            collection.objects.link(target)
            parent=bpy.data.objects.new('ActualIdentityParent',None);parent.instance_type='COLLECTION';parent.instance_collection=collection;scene.collection.objects.link(parent)
            duplicate=parent.copy();duplicate.name='SameTransformDistinctParent';scene.collection.objects.link(duplicate)
            event=capture(backend+'_same_transform_actual_collection_instances',caller,target,(0,0,0),alias=False,expected_parent=parent)
            targets=[b for b in event['source_view_object_bindings'] if b['object_uid']==target.session_uid]
            check(backend+'_same_transform_instances_not_merged',len(targets)==2 and len({b['instance_id'] for b in targets})==2 and {b['parent_uid'] for b in targets}=={parent.session_uid,duplicate.session_uid})
            # Keep BOTH logical instances; move only the second in this added
            # fixture so the first actual aliased instance is visibly covered.
            duplicate.location.x=2
            capture(backend+'_distinct_collection_visible_alias',caller,target,(0,0,0),expected_parent=parent)
        # Toggle the debug gap off and back on: same scene, genuinely fresh sessions.
        scene,caller,target,mat,node=build('CYCLES','Self Hit');gap=0;capture('no_gap_original_domain',caller,target,(0,0,0),alias=False);gap=65535;capture('real_gap_restored',caller,target,(0,0,0))
        report['status']='PASS_REAL_GPU_ALIAS_OBJECT_KEYS_CONTROLLED_COMPONENTS_NOT_NATURAL_PRIMITIVE_OR_P1'
    else:
        # Natural logical objects, not loose matrix reservation.
        gap=0;scene,caller,target,mat,node=build('CYCLES','Self Hit')
        data=target.data;matrix=target.matrix_world.copy();bpy.data.objects.remove(target,do_unlink=True)
        filler_mesh=bpy.data.meshes.new('NaturalFarMesh');filler_mesh.from_pydata([(0,0,0),(.001,0,0),(.001,.001,0),(0,.001,0)],[],[(0,1,2,3)]);filler_mesh.update()
        filler_mat=bpy.data.materials.new('OriginalNaturalFarEV');filler_mat.hybrid_backend='EEVEE';fn=filler_mat.node_tree.nodes;fl=filler_mat.node_tree.links;fn.clear();em=fn.new('ShaderNodeEmission');out=fn.new('ShaderNodeOutputMaterial');out.target='EEVEE';fl.new(em.outputs[0],out.inputs['Surface']);filler_mesh.materials.append(filler_mat)
        expected_objects={caller.session_uid}
        for i in range(65535):
            ob=bpy.data.objects.new('NaturalFar'+str(i),filler_mesh);ob.location=(1000+i*.002,1000,0);scene.collection.objects.link(ob);expected_objects.add(ob.session_uid)
        target=bpy.data.objects.new('ActualNaturalFinalTarget',data);target.matrix_world=matrix;scene.collection.objects.link(target);expected_objects.add(target.session_uid)
        check('natural_exact_65537_real_objects',len(expected_objects)==65537 and len([o for o in scene.objects if o.type=='MESH'])==65537)
        report['natural_objects']=65537
        capture('natural65537_full_view_real_alias',caller,target,(0,0,0),expected_objects=expected_objects)
        report['status']='PASS_NATURAL65537_OBJECTS_ACTUAL_GPU_ALIAS_NOT_PRIMITIVE_OR_FULL_P1'
except Exception:
    report.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    report.update(script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),pass_count=sum(c['passed'] for c in report['checks']))
    (root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('BLENDERPP_ACTUAL_SOURCE_IDENTITY',report['status'],report['pass_count'])
