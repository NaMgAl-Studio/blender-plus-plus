"""Actual Source GPU same-covered per-node primitive identity components, not P1.
Retains the frozen16x16/64-sample diagnostic domain; full512/5seed/256+1024
quality and all32x48/SSS/dual180 gates remain separate mandatory work.
"""
import argparse,datetime,hashlib,importlib.util,json,math,sys,traceback,uuid
from pathlib import Path
import bpy,_cycles
from mathutils import Matrix
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
spec=importlib.util.spec_from_file_location('original_source_hit_fixture',Path(__file__).with_name('hybrid_p1_raycast_fixture.py'));f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
report=dict(status='RUNNING',scope='Actual Source screen token/same GPU covered texel/each node/real native paths only; NOT full P1',binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[])
received=[];requests=[(8,8,i) for i in range(64)]
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_SOURCE_HIT_IDENTITY';bl_label='Original Source each-node hit';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(dict(mode=dg.mode,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),requests,0,2,1,None,1)))
        except Exception as exc:received.append(dict(error=str(exc),traceback=traceback.format_exc()))
def check(name,value):
    report['checks'].append(dict(name=name,passed=bool(value)))
    if not value:raise AssertionError(name)
def near(a,b):return len(a)==len(b) and all(math.isfinite(x) and abs(x-y)<=3e-6 for x,y in zip(a,b))
def mat(name,backend,kind='OPAQUE'):
    m=bpy.data.materials.new(name);m.hybrid_backend=backend;n=m.node_tree.nodes;l=m.node_tree.links;n.clear();out=n.new('ShaderNodeOutputMaterial');out.target=backend
    if kind=='OPAQUE':node=n.new('ShaderNodeBsdfDiffuse')
    elif kind=='TRANSPARENT':node=n.new('ShaderNodeBsdfTransparent')
    elif kind=='MIRROR':node=n.new('ShaderNodeBsdfAnisotropic');node.inputs['Roughness'].default_value=0
    elif kind=='GLASS':node=n.new('ShaderNodeBsdfGlass');node.inputs['Color'].default_value=(1,1,1,1);node.inputs['Roughness'].default_value=0;node.inputs['IOR'].default_value=1.45
    else:raise AssertionError(kind)
    l.new(node.outputs[0],out.inputs['Surface'])
    if backend=='CYCLES' and kind=='OPAQUE':
        wrong=n.new('ShaderNodeOutputMaterial');wrong.target='EEVEE';tr=n.new('ShaderNodeBsdfTransparent');l.new(tr.outputs[0],wrong.inputs['Surface'])
    return m

def build(backends=('EEVEE','CYCLES'),single_object=False):
    s,caller,right,m,em=f.build(False,'EEVEE',seed=11,samples=64,resolution=16);s.render.engine=Capture.bl_idname;m.hybrid_node_semantics='SOURCE_COMPATIBLE'
    right.matrix_world=Matrix.Translation((.4,0,1))@Matrix.Diagonal((.2,.2,1,1))@Matrix.Translation((-3,0,-1))
    left=right.copy();left.data=right.data.copy();left.name='ActualLeftTarget';s.collection.objects.link(left);left.matrix_world=Matrix.Translation((-.4,0,1))@Matrix.Diagonal((.2,.2,1,1))@Matrix.Translation((-3,0,-1))
    for ob,b,name in ((right,backends[0],'ActualRightOriginal'),(left,backends[1],'ActualLeftOriginal')):ob.data.materials.clear();ob.data.materials.append(mat(name,b))
    n0=f.attach_original_node(m,em,'Is Hit',direction=(.4,0,1));n0.name='IndependentRightSourceNode'
    n1=f.attach_original_node(m,em,'Is Hit',direction=(-.4,0,1));n1.name='IndependentLeftSourceNode'
    nodes=m.node_tree.nodes;links=m.node_tree.links;add=nodes.new('ShaderNodeMath');add.operation='ADD';links.new(n0.outputs['Is Hit'],add.inputs[0]);links.new(n1.outputs['Is Hit'],add.inputs[1]);scale=nodes.new('ShaderNodeMath');scale.operation='MULTIPLY';scale.inputs[1].default_value=.5;links.new(add.outputs[0],scale.inputs[0]);links.new(scale.outputs[0],em.inputs['Color'])
    expected=[(right,right.data.materials[0]),(left,left.data.materials[0])]
    if single_object:
        vertices=[tuple(right.matrix_world@v.co) for v in right.data.vertices]+[tuple(left.matrix_world@v.co) for v in left.data.vertices];mesh=bpy.data.meshes.new('RealBothBackendSlots');mesh.from_pydata(vertices,[],[(0,1,2,3),(4,5,6,7)]);mesh.materials.append(expected[0][1]);mesh.materials.append(expected[1][1]);mesh.polygons[1].material_index=1;mesh.update();right.data=mesh;right.matrix_world=Matrix.Identity(4);bpy.data.objects.remove(left,do_unlink=True);left=right;expected=[(right,mesh.materials[0]),(right,mesh.materials[1])]
    return s,caller,right,left,m,(n0,n1),expected

def capture(tag):
    before=len(received);bpy.ops.render.render();check(tag+'_one_actual_RENDER_callback',len(received)==before+1);data=received[-1];file=root/(tag+'.json');file.write_text(json.dumps(data,indent=2),encoding='utf-8');report['captures'].append(dict(path=str(file),sha256=hashlib.sha256(file.read_bytes()).hexdigest()))
    check(tag+'_real_RENDER_all64_native_paths','error' not in data and data['mode']=='RENDER' and len(data['results'])==64 and all(r['status']=='CompleteNativePath' for r in data['results']))
    check(tag+'_samples_bounces_resolution_not_changed',scene.cycles.samples==scene.eevee.taa_render_samples==64 and scene.render.resolution_x==scene.render.resolution_y==16 and scene.cycles.max_bounces==12 and scene.cycles.transparent_max_bounces==16)
    return data['results']


def verify_primary_target(tag,r,expected):
    # Original64 camera samples include genuine target primaries (the old frozen
    # Source suite already preserves samples6/25/44/53). They are not Source
    # caller executions; retain and validate them rather than dropping samples.
    actual=[e for e in r['events'] if not e['shadow_event']]
    ids={m.session_uid for ob,m in expected}
    check(tag+'_actual_primary_target_not_deleted_or_fake_Source',actual and actual[0]['material_id'] in ids and not actual[0]['source_view_ready'])
    e=actual[0]
    check(tag+'_primary_original_native_executor_retained',e['status']=='ExecutedNativeCyclesSurface' if e['backend']==2 else e['status']=='EeveeGPURadianceResumedNativePath' and e['native_state_untouched'] and e['resumed_once'] and not e['node_queries'])
    check(tag+'_primary_target_physical_Film_finite',all(math.isfinite(c) for c in r['combined']))


def verify_event(tag,r,e,expected,multi=True,allow_self=False):
    check(tag+'_actual_Source_query_owned_GPU_full32_pair',e['source_view_ready'] and e['node_semantics']==0 and e['source_view_object_id_bits']==e['source_view_primitive_id_bits']==32 and e['source_view_primitive_readback_texels']==256 and e['source_uuid_keys_validated']==1280)
    check(tag+'_prefix_authorized_original_state_resume_once',e['node_query_prefix_replayed'] and e['native_state_untouched'] and e['resumed_once'] and near(r['combined'][:3],tuple(t*v for t,v in zip(e['throughput'],e['radiance']))))
    nodes=e['node_queries'];check(tag+'_no_world_or_false_executor',nodes and all(n['operation']==4 and n['status']=='CompleteOriginalSourceNodeObservation' and n['actual_executor']=='ORIGINAL_GPU_SOURCE_SCREEN_HIT_IDENTITY' for n in nodes))
    check(tag+'_every_original_node_separate_not_last_global_value',len(nodes)==(2 if multi else 1) and len({n['compiler_index'] for n in nodes})==len(nodes) and len({n['compiled_node_identifier'] for n in nodes})==len(nodes))
    objects={b['resource_index']:b for b in e['source_view_object_bindings']};mapping={(b['resource_index'],b['material_slot']+1,b['batch_primitive']+1):b for b in e['source_view_primitive_bindings']};observed={tuple(k) for k in e['source_view_observed_primitive_keys']}
    check(tag+'_all_actual_GPU_covers_bound_to_exact_original_IBO',bool(observed) and all(k==(0,0,0) or k in mapping for k in observed))
    hits=[]
    for i,n in enumerate(nodes):
        key=tuple(n['source_identity']);texel=tuple(n['source_texel']);check(tag+'_node'+str(i)+'_actual_query_view_extent',texel[2:]==(16,16))
        if not n['is_hit']:
            check(tag+'_node'+str(i)+'_original_miss_has_zero_identity',key==(0,0,0,0) and texel[:2]==(0,0) and not any(n[k] for k in ('target_instance','target_primitive','target_material','target_backend','self_hit')));continue
        b=mapping.get(key[:3]);check(tag+'_node'+str(i)+'_same_covered_token_and_full_target',b is not None and key[3]==1 and key[:3] in observed and 0<=texel[0]<16 and 0<=texel[1]<16 and n['target_instance']==b['instance_id']==objects[key[0]]['instance_id'] and n['target_primitive']==b['primitive_id'] and n['target_material']==b['material_id'] and n['target_backend']==b['backend'])
        if allow_self and n['self_hit']:
            wanted=expected[1]
            check(tag+'_node'+str(i)+'_original_screen_self_hit_identity',n['target_instance']==e['instance_id'] and key[0]==(e['source_view_resource_id']&0x7fffffff))
        else:wanted=expected[0] if len(expected)==1 or n['direction'][0]>0 else expected[1]
        check(tag+'_node'+str(i)+'_independent_logical_target_not_nearest_position',objects[key[0]]['object_uid']==wanted[0].session_uid and n['target_material']==wanted[1].session_uid)
        check(tag+'_node'+str(i)+'_native_backend_shader_variant_true',b['prepass_shader_uuid']==0 if n['target_backend']==2 else bool(b['prepass_shader_uuid']&(1<<11)))
        hits.append(n)
    expected_color=sum(n['is_hit'] for n in nodes)/len(nodes)
    check(tag+'_observation_never_replaces_original_node_outputs',near(e['radiance'],(expected_color,)*3))
    return hits
try:
    bpy.utils.register_class(Capture)
    for tag,backends,same,negative in (('mixed_independent',('EEVEE','CYCLES'),False,False),('backend_swapped_independent',('CYCLES','EEVEE'),False,False),('same_mesh_two_backend_slots',('EEVEE','CYCLES'),True,False),('negative_nonuniform_independent',('EEVEE','CYCLES'),False,True),('negative_centered_nonuniform_independent',('EEVEE','CYCLES'),False,'CENTERED')):
        scene,caller,right,left,m,nodes,expected=build(backends,same)
        if negative=='CENTERED':
            for x,ob in ((.4,right),(-.4,left)):
                ob.matrix_world=Matrix.Translation((x,0,1))@Matrix.Diagonal((-.2,.3,1,1))@Matrix.Translation((-3,0,-1))
        elif negative:
            # Retain the original origin-reflection control; it moves targets
            # away from both rays. Add the centered negative positive above.
            for ob in {right,left}:ob.scale.x=-abs(ob.scale.x)
        both=[];hit_total=0
        for i,r in enumerate(capture(tag)):
            events=[e for e in r['events'] if e['backend']==1 and e['source_view_ready'] and not e['shadow_event']]
            if not events:
                verify_primary_target(tag+str(i),r,expected);report.setdefault('primary_target_samples',{}).setdefault(tag,[]).append(i);continue
            check(tag+str(i)+'_one_actual_Source_caller',len(events)==1)
            hits=verify_event(tag+str(i),r,events[0],expected);hit_total+=len(hits)
            if len(hits)==2:both.append(i);check(tag+str(i)+'_two_distinct_GPU_keys_not_overwritten',hits[0]['source_identity'][:3]!=hits[1]['source_identity'][:3])
        if negative is True:
            check(tag+'_origin_reflected_targets_real_nohit_control',hit_total==0 and not both)
        else:check(tag+'_real_both_target_positive_samples',bool(both))
        report.setdefault('positive_samples',{})[tag]=both
    # Real native mirror -> small off-axis Source EV surface -> CY witness.
    scene,caller,target,m,em=f.build(False,'EEVEE',seed=11,samples=64,resolution=16);scene.render.engine=Capture.bl_idname;caller.data.materials[0]=mat('ActualNativeMirror','CYCLES','MIRROR');caller.rotation_euler=(0,math.pi/4,0)
    target.matrix_world=Matrix.Translation((3,0,0))@Matrix.Rotation(-math.pi/2,4,'Y')@Matrix.Diagonal((.2,.2,1,1))@Matrix.Translation((-3,0,-1));sm=target.data.materials[0];sm.hybrid_node_semantics='SOURCE_COMPATIBLE';se=next(n for n in sm.node_tree.nodes if n.bl_idname=='ShaderNodeEmission');f.attach_original_node(sm,se,'Is Hit',direction=(.5,.4,0))
    witness=target.copy();witness.data=target.data.copy();witness.name='RealMirrorSourceCYWitness';scene.collection.objects.link(witness);witness.matrix_world=Matrix.Translation((3.5,.4,0))@Matrix.Rotation(-math.pi/2,4,'Y')@Matrix.Diagonal((.2,.2,1,1))@Matrix.Translation((-3,0,-1));witness.data.materials.clear();witness.data.materials.append(mat('ActualMirrorWitnessCY','CYCLES'))
    positive=[]
    for i,r in enumerate(capture('actual_native_mirror_Source_hit')):
        events=[e for e in r['events'] if e['backend']==1 and e['source_view_ready'] and not e['shadow_event']]
        if not events:
            check('mirror'+str(i)+'_actual_nonSource_native_paths_retained',r['events'] and r['events'][0]['backend']==2 and r['events'][0]['status']=='ExecutedNativeCyclesSurface' and all(e['backend']==2 and e['status']=='ExecutedNativeCyclesSurface' for e in r['events'] if not e['shadow_event']))
            report.setdefault('mirror_nonSource_samples',[]).append(i);continue
        check('mirror'+str(i)+'_one_actual_secondary_Source',len(events)==1);e=events[0];check('mirror'+str(i)+'_genuine_original_native_BSDF_not_manual_kind',e['bounce']==e['glossy_bounce']==1 and e['transmission_bounce']==0 and r['events'][0]['backend']==2 and r['events'][0]['status']=='ExecutedNativeCyclesSurface');hits=verify_event('mirror'+str(i),r,e,[(witness,witness.data.materials[0]),(target,sm)],False,True)
        if any(not h['self_hit'] for h in hits):positive.append(i)
        if any(h['self_hit'] for h in hits):report.setdefault('mirror_original_self_hit_samples',[]).append(i)
    check('actual_mirror_source_target_hit_positive_not_only_misses',bool(positive));report['mirror_positive_samples']=positive
    report['status']='PASS_ACTUAL_SOURCE_EACH_NODE_GPU_HIT_IDENTITY_COMPONENTS_NOT_FULL_P1'
except Exception:report['status']='FAILED';report['traceback']=traceback.format_exc();raise
finally:
    report['script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();report['pass_count']=sum(c['passed'] for c in report['checks']);report['finished_at']=datetime.datetime.now().astimezone().isoformat();(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    if Capture.is_registered:bpy.utils.unregister_class(Capture)
print('BLENDERPP_SOURCE_EACH_HIT',report['status'],report['pass_count'])
