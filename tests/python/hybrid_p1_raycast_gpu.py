"""Real original EV Raycast GPU graph -> original CPU query -> same native Film.
Component subchecks only: not Source query-view/SSS/all32x48/full P1 quality.
"""
import argparse,datetime,hashlib,importlib.util,json,math,sys,traceback,uuid
from pathlib import Path
import bpy,_cycles
from mathutils import Matrix,Vector
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root')
p.add_argument('--camera-reference',required=True);p.add_argument('--byte-color-reference',required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
spec=importlib.util.spec_from_file_location('raycast_frozen_inputs',Path(__file__).with_name('hybrid_p1_raycast_fixture.py'));f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
reference=json.loads(Path(a.camera_reference).read_text(encoding='utf-8'));byte=json.loads(Path(a.byte_color_reference).read_text(encoding='utf-8'))
assert reference['status']=='PASS_ORIGINAL_CYCLES_CAMERA_REFERENCE' and reference['candidate_used_for_reference'] is False
assert byte['status']=='CAPTURED_UPSTREAM_CPU_BYTE_COLOR_AND_FILM_REFERENCE'
assert hashlib.sha256(Path(reference['binary']).read_bytes()).hexdigest()==reference['binary_sha256']
assert hashlib.sha256(Path(byte['binary']).read_bytes()).hexdigest()==byte['binary_sha256']
report={'status':'RUNNING','scope':'Enhanced original EV GPU graph Raycast geometry/attributes and actual native camera/mirror/twoGlass/ordered dependencies/Film subchecks. NOT full P1, Source auxiliary view, SSS, all32x48 or formal quality acceptance','binary':bpy.app.binary_path,'binary_sha256':hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),'checks':[],'captures':[]}
pixels=[(8,8,0)];received=[]
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_RAYCAST_GPU';bl_label='Actual EV Raycast GPU graph subcheck';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append({'mode':dg.mode,'results':_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),pixels,0)})
        except Exception as e:received.append({'error':str(e),'traceback':traceback.format_exc()})
def check(name,v):
    report['checks'].append({'name':name,'passed':bool(v)})
    if not v:raise AssertionError(name)
def near(v,e,tol=3e-6):return len(v)==len(e) and all(math.isfinite(x) and abs(x-y)<=tol for x,y in zip(v,e))
def capture(name,requests=None):
    pixels[:]=requests or [(8,8,0)];before=len(received);bpy.ops.render.render();check(name+'_callback',len(received)==before+1);r=received[-1]
    path=root/(name+'.json');path.write_text(json.dumps(r,indent=2),encoding='utf-8');report['captures'].append({'path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    check(name+'_no_exception','error' not in r);check(name+'_actual_RENDER',r['mode']=='RENDER');check(name+'_all_actual_paths_returned',len(r['results'])==len(pixels));return r['results']
def scene():
    s,c,t,m,e=f.build(False,'EEVEE',seed=11,samples=64,resolution=16);s.render.engine=Capture.bl_idname;m.hybrid_node_semantics='ENHANCED';return s,c,t,m,e
def byte_expected(target,point):
    point=target.matrix_world.inverted()@Vector(point);mesh=target.data;mesh.calc_loop_triangles()
    for tri in mesh.loop_triangles:
        v=[mesh.vertices[i].co for i in tri.vertices];ab=v[1]-v[0];ac=v[2]-v[0];delta=point-v[0]
        d00=ab.dot(ab);d01=ab.dot(ac);d11=ac.dot(ac);d20=delta.dot(ab);d21=delta.dot(ac);den=d00*d11-d01*d01
        u=(d11*d20-d01*d21)/den;vv=(d00*d21-d01*d20)/den;w=[1-u-vv,u,vv]
        if all(x>=-1e-6 for x in w) and abs(point.z-v[0].z)<=3e-6:
            colors=[]
            for i in tri.loops:
                c=mesh.color_attributes['R6_byte'].data[i].color_srgb;lin=[byte['linear'][round(x*255)] for x in c[:3]]
                colors.append([*[sum(row[j]*lin[j] for j in range(3)) for row in byte['rec709_to_scene_linear']],c[3]])
            return [sum(ww*c[j] for ww,c in zip(w,colors)) for j in range(4)]
    raise AssertionError('Independent target triangle absent')
def attrs(target,point):
    x,y,z=target.matrix_world.inverted()@Vector(point);b=byte_expected(target,point)
    return {'Scalar':(.2+.05*x+.07*y,)*3,'Vector':(.1+.02*x,.3+.03*y,.8),'Color':(.2+.025*x,.4+.04*y,.6),'Color Alpha':(.7+.03*x,)*3,'Byte':tuple(b[:3]),'Byte Alpha':(b[3],)*3,'UV':(.5+.05*x,.5+.05*y,0),'Missing':(0,0,0),'Missing Alpha':(1,1,1)}
def ev(result):return [e for e in result['events'] if e['backend']==1 and not e['shadow_event']]
def node_path_checks(tag,r,target,expected,selected=None):
    check(tag+'_native_complete',r['status']=='CompleteNativePath');events=ev(r);check(tag+'_one_real_ev_graph_surface',len(events)==1);e=events[0]
    check(tag+'_real_query_prefix_and_native_resume',e['node_query_prefix_replayed'] and e['node_query_submissions']>=2 and e['native_state_untouched'] and e['resumed_once'])
    q=[n for n in e['node_queries'] if n['operation']==1];check(tag+'_actual_geometry_node',bool(q));n=q[-1]
    check(tag+'_original_input_and_target_not_primary_cache',n['status']=='CompleteOriginalNativeNodeQuery' and n['actual_executor']=='ORIGINAL_GPU_NODE_INPUT_AND_CYCLES_SVM_RAYCAST_ATTRIBUTE' and n['is_hit'] and near(n['hit_position'],expected) and n['target_material']==target.data.materials[0].session_uid and n['target_instance']!=e['instance_id'])
    if selected is not None:check(tag+'_independent_original_graph_radiance',near(e['radiance'],selected))
    check(tag+'_single_native_Film_only_after_final_auth',near(r['combined'][:3],tuple(t*c for t,c in zip(e['throughput'],e['radiance']))))
    return e

def bsdf(name,node_type):
    m=bpy.data.materials.new(name);m.hybrid_backend='CYCLES';m.node_tree.nodes.clear();n=m.node_tree.nodes.new(node_type);n.inputs['Color'].default_value=(1,1,1,1);n.inputs['Roughness'].default_value=0
    if node_type=='ShaderNodeBsdfGlass':n.inputs['IOR'].default_value=1.45
    o=m.node_tree.nodes.new('ShaderNodeOutputMaterial');o.target='CYCLES';m.node_tree.links.new(n.outputs[0],o.inputs['Surface']);return m
try:
    bpy.utils.register_class(Capture)
    outputs=['Is Hit','Self Hit','Hit Distance','Hit Position','Hit Normal','Scalar','Vector','Color','Color Alpha','Byte','Byte Alpha','UV','Missing','Missing Alpha']
    for index,output in enumerate(outputs):
        s,caller,target,m,em=scene();rc=f.attach_original_node(m,em,output)
        r=capture('actual_GPU_output_'+str(index))[0];o=reference['position'];point=(o[0]+3,o[1],1)
        expected={'Is Hit':(1,1,1),'Self Hit':(0,0,0),'Hit Distance':(1,1,1),'Hit Position':tuple((x+5)*.1 for x in point),'Hit Normal':(.5,.5,.4),**attrs(target,point)}[output]
        event=node_path_checks('output_'+str(index),r,target,point,expected)
        check('output_'+str(index)+'_real_original_native_camera',near(event['position'],o))
        if output in attrs(target,point):
            queried=[n for n in event['node_queries'] if n['operation']==2];check('output_'+str(index)+'_actual_attribute_not_ZERO_link',len(queried)>=1 and any(near(n['value'],expected) for n in queried))
        check('output_'+str(index)+'_user_nodes_not_deleted',rc in list(m.node_tree.nodes) and len(rc.sample_attribute_items)==6)
    # Source uses its actual complete EV prepass, never Enhanced/world results.
    # The last output is Missing Alpha: original EV Source alpha is ZERO, while
    # Enhanced/native missing alpha is ONE. This preserves the no-world-fallback
    # counterexample instead of deleting it now that a Source view exists.
    m.hybrid_node_semantics='SOURCE_COMPATIBLE';source=capture('source_auxiliary_view_still_required')[0]
    source_events=ev(source)
    check('source_world_fallback_forbidden',source['status']=='CompleteNativePath' and len(source_events)==1 and source_events[0]['source_view_ready'] and tuple(source_events[0]['source_view_extent'])==(16,16) and tuple(source_events[0]['source_view_pixel'])==(8,8) and source_events[0]['source_view_instances']==2 and all(n['operation']==4 and n['status']=='CompleteOriginalSourceNodeObservation' and n['actual_executor']=='ORIGINAL_GPU_SOURCE_SCREEN_HIT_IDENTITY' for n in source_events[0]['node_queries']) and near(source_events[0]['radiance'],(0,0,0)))
    check('source_observation_is_readonly_not_world_fallback',bool(source_events[0]['node_queries']) and source_events[0]['source_view_primitive_id_bits']==32 and source_events[0]['source_uuid_keys_validated']==1280)
    # Two dependent original Raycast nodes. The second input changes after the
    # first authorized return; resolving a provisional suffix in one shot fails.
    for direction_from_attribute in (False,True):
        s,caller,target,m,em=scene();first=f.attach_original_node(m,em,'Hit Position');nodes=m.node_tree.nodes;links=m.node_tree.links
        second=nodes.new('ShaderNodeRaycast');second.inputs['Length'].default_value=5
        add=nodes.new('ShaderNodeVectorMath');add.operation='ADD';add.inputs[1].default_value=(0,0,.2);links.new(first.outputs['Hit Position'],add.inputs[0]);links.new(add.outputs[0],second.inputs['Position'])
        combine=nodes.new('ShaderNodeCombineXYZ');combine.inputs['Z'].default_value=1;links.new(first.outputs['Vector'] if direction_from_attribute else combine.outputs[0],second.inputs['Direction'])
        encoded_add=nodes.new('ShaderNodeVectorMath');encoded_add.operation='ADD';encoded_add.inputs[1].default_value=(5,5,5);scale=nodes.new('ShaderNodeVectorMath');scale.operation='SCALE';scale.inputs['Scale'].default_value=.1;links.new(second.outputs['Hit Position'],encoded_add.inputs[0]);links.new(encoded_add.outputs[0],scale.inputs[0]);links.new(scale.outputs[0],em.inputs['Color'])
        witness=target.copy();witness.data=target.data.copy();witness.name='ActualDependentRaycastWitness';s.collection.objects.link(witness);witness.location.z=1
        o=reference['position'];p1=(o[0]+3,o[1],1);d=attrs(target,p1)['Vector'] if direction_from_attribute else (0,0,1);origin=(p1[0],p1[1],1.2);t=.8/d[2];p2=tuple(x+t*y for x,y in zip(origin,d))
        r=capture('ordered_dependent_attributes_'+str(direction_from_attribute))[0];event=node_path_checks('dependency_'+str(direction_from_attribute),r,witness,p2,tuple((x+5)*.1 for x in p2))
        geometry=[n for n in event['node_queries'] if n['operation']==1];check('dependent_'+str(direction_from_attribute)+'_two_distinct_original_nodes',len(geometry)==2 and geometry[0]['compiled_node_identifier']!=geometry[1]['compiled_node_identifier'])
        check('dependent_'+str(direction_from_attribute)+'_second_input_from_authorized_first_not_placeholder',near(geometry[1]['origin'],origin) and near(geometry[1]['direction'],d))
    # A real mirror -> original EV Raycast graph -> third offscreen witness.
    s,caller,target,m,em=scene();caller.data.materials[0]=bsdf('NativeOriginalMirror','ShaderNodeBsdfAnisotropic');caller.rotation_euler=(0,math.pi/4,0)
    target.matrix_world=Matrix.Translation((3,0,0))@Matrix.Rotation(-math.pi/2,4,'Y')@Matrix.Translation((-3,0,-1))
    targetmat=target.data.materials[0];targetmat.hybrid_node_semantics='ENHANCED';targetem=next(n for n in targetmat.node_tree.nodes if n.bl_idname=='ShaderNodeEmission');f.attach_original_node(targetmat,targetem,'Hit Position',direction=(1,0,0))
    witness=target.copy();witness.data=target.data.copy();witness.name='ActualMirrorNodeWitness';s.collection.objects.link(witness);witness.matrix_world=Matrix.Translation((5,0,0))@Matrix.Rotation(-math.pi/2,4,'Y')@Matrix.Translation((-3,0,-1))
    ox,oy,oz=reference['position'];camera_t=5/(5-ox);out_t=(3-ox*camera_t)/5;p2=(5,oy*(camera_t+out_t),-ox*(camera_t+out_t))
    r=capture('real_original_mirror_GPU_graph')[0];event=node_path_checks('mirror',r,witness,p2,tuple((x+5)*.1 for x in p2));check('actual_mirror_BSDF_not_labelled_probe',event['bounce']==event['glossy_bounce']==1 and event['transmission_bounce']==0 and r['events'][0]['status']=='ExecutedNativeCyclesSurface')
    # Two genuine Glass transmissions -> EV GPU Raycast -> native Film.
    s,caller,target,m,em=scene();f.attach_original_node(m,em,'Hit Position');glass=bsdf('OriginalTwoGlass','ShaderNodeBsdfGlass')
    for z in (2,1):bpy.ops.mesh.primitive_plane_add(size=4,location=(0,0,z));bpy.context.object.data.materials.append(glass)
    data=capture('actual_two_glass_GPU_graph',[(8,8,k) for k in range(16)]);positive=0
    for i,r in enumerate(data):
        events=ev(r)
        if not events or events[0]['transmission_bounce']!=2:continue
        positive+=1;e=events[0];point=(e['position'][0]+3,e['position'][1],1);node_path_checks('twoGlass_'+str(i),r,target,point,tuple((x+5)*.1 for x in point));check('twoGlass_'+str(i)+'_real_BSDF_depth',e['bounce']==2 and e['transparent_bounce']==0)
    check('actual_two_glass_positive_paths',positive>0);report['two_glass_positive_count']=positive
    report['status']='PASS_ACTUAL_ENHANCED_RAYCAST_GPU_COMPONENTS_NOT_FULL_P1'
except Exception:
    report['status']='FAILED';report['traceback']=traceback.format_exc();raise
finally:
    report['script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();report['pass_count']=sum(x['passed'] for x in report['checks']);(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print('BLENDERPP_RAYCAST_GPU_COMPONENT_RESULT',report['status'],report['pass_count'])
