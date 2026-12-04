"""Source screen view with actual native CY SVM/OSL coverage, not full P1.
No EV alternate graph or world-node substitution. Frozen samples/bounces retained.
"""
import argparse,datetime,hashlib,importlib.util,json,math,sys,traceback,uuid
from pathlib import Path
import bpy,_cycles
from mathutils import Matrix
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root');p.add_argument('--camera-reference',required=True);p.add_argument('--geometry-reference',required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
spec=importlib.util.spec_from_file_location('native_source_inputs',Path(__file__).with_name('hybrid_p1_raycast_fixture.py'));f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
reference=json.loads(Path(a.camera_reference).read_text(encoding='utf-8'));geometry=json.loads(Path(a.geometry_reference).read_text(encoding='utf-8'))
assert reference['status']=='PASS_ORIGINAL_CYCLES_CAMERA_REFERENCE' and reference['candidate_used_for_reference'] is False
assert geometry['status']=='PASS_ORIGINAL_OBSERVATIONAL_GPU_BINARY32_GEOMETRY_NOT_P1' and geometry['candidate_used_for_reference'] is False
report=dict(status='RUNNING',scope='Actual native CY source-view SVM/OSL coverage and realcamera/glass path + originalGPU raster/hash/screen output. NOT fullprimitiveID16bit/SSS/all32x48/dual180/quality/P1',binary=bpy.app.binary_path,binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[])
received=[];requests=[(8,8,0)];enabled=1;uv_control=None
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_SOURCE_CY_VIEW';bl_label='Source native CY view coverage';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(dict(mode=dg.mode,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),requests,0,2,1,None,enabled)))
        except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def check(n,v):
    report['checks'].append(dict(name=n,passed=bool(v)))
    if not v:raise AssertionError(n)
def near(x,y):return len(x)==len(y) and all(math.isfinite(v) and abs(v-w)<=3e-6 for v,w in zip(x,y))
def capture(tag,complete=True):
    before=len(received);bpy.ops.render.render();check(tag+'_one_actualcallback',len(received)==before+1);data=received[-1];file=root/(tag+'.json');file.write_text(json.dumps(data,indent=2),encoding='utf-8');report['captures'].append(dict(path=str(file),sha256=hashlib.sha256(file.read_bytes()).hexdigest()))
    check(tag+'_no_exception','error' not in data);check(tag+'_actual_render_and_allpaths',data['mode']=='RENDER' and len(data['results'])==len(requests))
    if complete:check(tag+'_native_complete',all(r['status']=='CompleteNativePath' for r in data['results']))
    return data['results']
def build(output='Is Hit',visible=True):
    scene,caller,target,mat,em=f.build(False,'EEVEE',seed=11,samples=64,resolution=16);scene.render.engine=Capture.bl_idname;mat.hybrid_node_semantics='SOURCE_COMPATIBLE'
    if visible:target.matrix_world=Matrix.Translation((.4,0,1))@Matrix.Diagonal((.2,.2,1,1))@Matrix.Translation((-3,0,-1))
    node=f.attach_original_node(mat,em,output,direction=(.4,0,1) if visible else (3,0,1))
    return scene,caller,target,mat,node
def coverage_graph(target,backend,kind,opposite=False):
    mat=target.data.materials[0];mat.hybrid_backend=backend;nodes=mat.node_tree.nodes;links=mat.node_tree.links;nodes.clear()
    output=nodes.new('ShaderNodeOutputMaterial');output.target=backend
    diffuse=nodes.new('ShaderNodeBsdfDiffuse');transparent=nodes.new('ShaderNodeBsdfTransparent');transparent.inputs['Color'].default_value=(1,1,1,1)
    if kind=='OPAQUE':links.new(diffuse.outputs[0],output.inputs['Surface'])
    elif kind=='TRANSPARENT':links.new(transparent.outputs[0],output.inputs['Surface'])
    elif kind=='COLORED':transparent.inputs['Color'].default_value=(.2,.5,.8,1);links.new(transparent.outputs[0],output.inputs['Surface'])
    else:
        mix=nodes.new('ShaderNodeMixShader');links.new(transparent.outputs[0],mix.inputs[1]);links.new(diffuse.outputs[0],mix.inputs[2]);links.new(mix.outputs[0],output.inputs['Surface'])
        if kind=='CAMERA':lp=nodes.new('ShaderNodeLightPath');links.new(lp.outputs['Is Camera Ray'],mix.inputs[0])
        elif kind=='TRANSMISSION':lp=nodes.new('ShaderNodeLightPath');links.new(lp.outputs['Is Transmission Ray'],mix.inputs[0])
        elif kind=='UV_MASK':coord=nodes.new('ShaderNodeTexCoord');sep=nodes.new('ShaderNodeSeparateXYZ');greater=nodes.new('ShaderNodeMath');greater.operation='GREATER_THAN';greater.inputs[1].default_value=.65;links.new(coord.outputs['UV'],sep.inputs[0]);links.new(sep.outputs['X'],greater.inputs[0]);links.new(greater.outputs[0],mix.inputs[0])
        elif kind=='HALF':mix.inputs[0].default_value=.5
        elif kind in ('OSL','OSL_CAMERA'):
            file=root/('source_view_context_'+kind+'.osl');condition=' && uv[0]>0.65' if kind=='OSL' else '';file.write_text('shader source_view_context(output float coverage=0) { point uv=point(0); int found=getattribute("geom:uv",uv); coverage=(raytype("camera") && !raytype("shadow") && found'+condition+') ? 1 : 0; }\n',encoding='utf-8');script=nodes.new('ShaderNodeScript');script.mode='EXTERNAL';script.filepath=str(file);from cycles import osl;logs=[];osl.update_script_node(script,lambda level,text:logs.append(dict(level=list(level),text=text)));report['osl_compiler']=logs;check('original_OSL_compiled','coverage' in script.outputs);links.new(script.outputs['coverage'],mix.inputs[0]);bpy.context.scene.cycles.shading_system=True
        else:raise AssertionError(kind)
    if opposite:
        wrong=nodes.new('ShaderNodeOutputMaterial');wrong.target='EEVEE';fake=nodes.new('ShaderNodeBsdfTransparent');fake.inputs['Color'].default_value=(1,1,1,1);links.new(fake.outputs[0],wrong.inputs['Surface'])
    return mat

def source_hit_checks(tag,event,check):
    if not event['source_view_ready']:return
    check(tag+'_actual_R32G32_primitive_attachment_and1280_uuid_keys',event['source_view_primitive_id_bits']==32 and event['source_uuid_keys_validated']==1280 and event['source_view_primitive_readback_texels']==event['source_view_extent'][0]*event['source_view_extent'][1])
    objects={b['resource_index']:b for b in event['source_view_object_bindings']}
    mapping={(b['resource_index'],b['material_slot']+1,b['batch_primitive']+1):b for b in event['source_view_primitive_bindings']}
    observed={tuple(k) for k in event['source_view_observed_primitive_keys']}
    check(tag+'_every_GPU_covered_primitive_exactly_authorized',bool(observed) and all(k==(0,0,0) or k in mapping for k in observed))
    nodes=[n for n in event['node_queries'] if n['operation']==4]
    check(tag+'_each_original_Source_node_readonly_actual_executor',nodes and all(n['status']=='CompleteOriginalSourceNodeObservation' and n['actual_executor']=='ORIGINAL_GPU_SOURCE_SCREEN_HIT_IDENTITY' and not n['found'] for n in nodes))
    for i,n in enumerate(nodes):
        key=tuple(n['source_identity']);texel=tuple(n['source_texel'])
        valid=texel[2:]==tuple(event['source_view_extent'])
        if n['is_hit']:
            b=mapping.get(key[:3]);valid=valid and b is not None and key[3]==1 and key[:3] in observed and 0<=texel[0]<texel[2] and 0<=texel[1]<texel[3]
            valid=valid and n['target_instance']==b['instance_id'] and n['target_primitive']==b['primitive_id'] and n['target_material']==b['material_id'] and n['target_backend']==b['backend']
        else:valid=valid and key==(0,0,0,0) and texel[:2]==(0,0) and not any(n[k] for k in ('target_instance','target_primitive','target_material','target_backend','self_hit'))
        check(tag+'_Source_node'+str(i)+'_GPU_texel_full_primitive_identity',valid)

def event(tag,result,min_instances=2):
    ev=[e for e in result['events'] if e['backend']==1 and not e['shadow_event']];check(tag+'_one_actualEV_Source_graph',len(ev)==1);e=ev[0]
    check(tag+'_nativeCY_fullview_proof',e['source_view_ready'] and e['source_view_object_id_bits']==32 and e['source_view_max_resource_index']>=min_instances and tuple(e['source_view_extent'])==(16,16) and e['source_view_instances']>=min_instances and e['source_cycles_primitives']>=2 and e['source_cycles_shader_evaluations']>0)
    bindings=e['source_view_object_bindings'];indices={b['resource_index'] for b in bindings}
    check(tag+'_complete_real_object_bindings_and_GPU_readback',len(bindings)==e['source_view_instances']==len(indices)==len({b['instance_id'] for b in bindings}) and set(e['source_view_observed_ids'])<=({0}|indices) and any(b['instance_id']==e['instance_id'] and b['object_uid']==caller.session_uid and b['resource_index']==(e['source_view_resource_id']&0x7fffffff) for b in bindings))
    check(tag+'_originalScreen_not_worldNodeService',e['node_semantics']==0 and not any(q['operation'] in (1,2) for q in e['node_queries']))
    source_hit_checks(tag,e,check)
    check(tag+'_caller_context_and_singleFilm_unchanged',e['native_state_untouched'] and e['resumed_once'] and near(result['combined'][:3],tuple(t*c for t,c in zip(e['throughput'],e['radiance']))))
    return e
try:
    bpy.utils.register_class(Capture)
    for bad in (-1,2,255):
        try:_cycles.debug_hybrid_native_paths(0,0,0,0,[],0,2,0,None,bad)
        except ValueError as exc:check("invalid_Source_coverage_control_"+str(bad),"must be explicitly 0 or 1" in str(exc))
        else:check("invalid_Source_coverage_control_"+str(bad),False)
    # Independently frozen original geometry outputs, original Source ZERO attributes.
    for output in ('Is Hit','Self Hit','Hit Distance','Hit Position','Hit Normal','Missing Alpha'):
        scene,caller,target,mat,node=build(output);cy=coverage_graph(target,'CYCLES','OPAQUE',opposite=True);r=capture('CY_opaque_'+output.replace(' ','_'))[0];e=event(output,r)
        expected=(1,1,1) if output=='Is Hit' else (0,0,0) if output in ('Self Hit','Missing Alpha') else None
        if expected is not None:check(output+'_independent_original_boolean_orZERO',near(e['radiance'],expected))
        else:
            original=next(g for g in geometry['geometry_values'] if g['output']==output)['value'];actual=e['radiance'] if output=='Hit Distance' else tuple((v-.5)*10 for v in e['radiance']);check(output+'_independent_original_GPU_binary32_geometry',near(actual,original))
        check(output+'_no_material_graph_substitution',cy.hybrid_backend=='CYCLES' and any(n.type=='OUTPUT_MATERIAL' and n.target=='EEVEE' for n in cy.node_tree.nodes) and node in list(mat.node_tree.nodes))
    # Native Light Path/UV/colored/fractional samples must be sampled by original
    # GPU hashed coverage. Paired EV is a metamorphic service check, NOT gold.
    for kind in ('TRANSPARENT','UV_MASK','HALF','COLORED','CAMERA'):
        scene,caller,target,mat,node=build();coverage_graph(target,'EEVEE',kind);requests[:]=[(8,8,i) for i in range(16)];ev_control=capture('originalEV_control_'+kind)
        if kind=='UV_MASK':uv_control=ev_control
        cy=coverage_graph(target,'CYCLES',kind,opposite=True);cy_results=capture('nativeCY_'+kind)
        for i,(control,result) in enumerate(zip(ev_control,cy_results)):
            actual_ev=[x for x in result['events'] if x['backend']==1 and not x['shadow_event']]
            if len(actual_ev)!=1 or actual_ev[0]['material_id']!=mat.session_uid:
                check(kind+str(i)+'_real_CY_primary_target_path_not_deleted',result['events'] and result['events'][0]['backend']==2 and result['events'][0]['material_id']==cy.session_uid and result['events'][0]['status']=='ExecutedNativeCyclesSurface')
                continue
            e=event(kind+str(i),result);old=[x for x in control['events'] if x['backend']==1 and not x['shadow_event']]
            if len(old)==1 and old[0]['material_id']==mat.session_uid and e['material_id']==mat.session_uid:check(kind+str(i)+'_same_original_gpu_coverage_not_two_Beauties',near(e['radiance'],old[0]['radiance']))
        check(kind+'_samples_and_nodes_unchanged',scene.cycles.samples==64 and scene.eevee.taa_render_samples==64 and scene.render.resolution_x==scene.render.resolution_y==16 and scene.cycles.max_bounces==12 and scene.cycles.transparent_max_bounces==16 and node in list(mat.node_tree.nodes))
    requests[:]=[(8,8,0)]
    # One actual mesh owns both backend slots. It must keep one draw identity:
    # the Source caller and CY witness are the SAME object, not two engines.
    for output in ('Is Hit','Self Hit'):
        scene,caller,target,mat,em=f.build(True,'EEVEE',seed=11,samples=64,resolution=16);scene.render.engine=Capture.bl_idname;mat.hybrid_node_semantics='SOURCE_COMPATIBLE'
        for vertex in caller.data.vertices:
            if vertex.index>=4:vertex.co=Matrix.Translation((.4,0,1))@Matrix.Diagonal((.2,.2,1,1))@Matrix.Translation((-3,0,-1))@vertex.co
        caller.data.update();node=f.attach_original_node(mat,em,output,direction=(.4,0,1))
        slot1=caller.data.materials[1];temp=target.copy();temp.data=target.data.copy();temp.data.materials.clear();temp.data.materials.append(slot1)
        coverage_graph(temp,'CYCLES','OPAQUE',opposite=True);bpy.data.objects.remove(temp)
        e=event('sameMesh'+output,capture('sameMesh_actual_EV_CY_slots_'+output.replace(' ','_'))[0],min_instances=1)
        check('sameMesh'+output+'_native_shared_self_identity',e['source_view_instances']==1 and near(e['radiance'],(1,1,1)) and caller.data.materials[0].hybrid_backend=='EEVEE' and caller.data.materials[1].hybrid_backend=='CYCLES')
    # The UV graph is not globally opaque. Preserve it and ALL16 requests,
    # independently retain the earlier native EV UV control as a metamorphic
    # relation, and add a separate camera/non-shadow+found positive witness.
    requests[:]=[(8,8,i) for i in range(16)];scene,caller,target,mat,node=build();coverage_graph(target,'CYCLES','OSL',opposite=True)
    osl_results=capture('originalOSL_real_camera_UV');osl_hits=[];osl_misses=[]
    for i,(r,control) in enumerate(zip(osl_results,uv_control)):
        ev=[e for e in r['events'] if e['backend']==1 and not e['shadow_event'] and e['material_id']==mat.session_uid]
        if not ev:
            check('OSL'+str(i)+'_real_CY_primary_preserved',r['events'][0]['backend']==2 and r['events'][0]['status']=='ExecutedNativeCyclesSurface');continue
        e=event('originalOSL'+str(i),r)
        old=[o for o in control['events'] if o['source_view_ready'] and o['backend']==1 and not o['shadow_event']]
        if len(old)==1 and near(e['position'],old[0]['position']):check('originalOSL'+str(i)+'_originalUV_coverage_relation_not_independent_gold',near(e['radiance'],old[0]['radiance']))
        if e['radiance'][0]==1:osl_hits.append(i)
        if e['radiance'][0]==0:osl_misses.append(i)
    check('originalOSL_realUV_both_opaque_and_transparent_positive',bool(osl_hits) and bool(osl_misses));report['osl_uv_hits']=osl_hits;report['osl_uv_misses']=osl_misses
    requests[:]=[(8,8,0)];scene,caller,target,mat,node=build();coverage_graph(target,'CYCLES','OSL_CAMERA',opposite=True);e=event('originalOSLcamera',capture('originalOSL_real_camera_nonshadow_found')[0]);check('originalOSL_camera_positive_not_shadow_default_orEV_graph',near(e['radiance'],(1,1,1)))
    scene.cycles.shading_system=False
    # Genuine native two-Glass primary path -> Source EV graph. The native view
    # service sees the actual transmission context, not a Python ray-kind label.
    scene,caller,target,mat,node=build();target.matrix_world=Matrix.Translation((.2,0,.5))@Matrix.Diagonal((.2,.2,1,1))@Matrix.Translation((-3,0,-1));direction=node.inputs['Direction'].links[0].from_node
    for axis,value in zip('XYZ',(.4,0,1)):direction.inputs[axis].default_value=value
    coverage_graph(target,'CYCLES','TRANSMISSION',opposite=True)
    for z in (1,2):
        bpy.ops.mesh.primitive_plane_add(size=4,location=(0,0,z));ob=bpy.context.object;glass=bpy.data.materials.new('ActualGlass'+str(z));glass.hybrid_backend='CYCLES';gn=glass.node_tree.nodes;gl=glass.node_tree.links;gn.clear();bsdf=gn.new('ShaderNodeBsdfGlass');bsdf.inputs['Color'].default_value=(1,1,1,1);bsdf.inputs['Roughness'].default_value=0;bsdf.inputs['IOR'].default_value=1.45;out=gn.new('ShaderNodeOutputMaterial');out.target='CYCLES';gl.new(bsdf.outputs[0],out.inputs['Surface']);ob.data.materials.append(glass)
    requests[:]=[(8,8,i) for i in range(16)];transmission=capture('actual_twoGlass_Source_mixed_view');positive=[]
    for i,r in enumerate(transmission):
        ev=[e for e in r['events'] if e['backend']==1 and not e['shadow_event']]
        if len(ev)!=1 or not(ev[0]['bounce']==2 and ev[0]['transmission_bounce']==2 and ev[0]['glossy_bounce']==0):continue
        e=event('twoGlass'+str(i),r);check('twoGlass'+str(i)+'_actual_native_CY_BSDFs',len([c for c in r['events'] if c['backend']==2 and not c['shadow_event']])==2 and e['node_visibility']==10 and e['node_bounces'][4]==2);positive.append(i)
    check('real_twoGlass_positive_not_synthetic',bool(positive));report['twoGlass_paths']=positive
    # Missing native service and recovery remain real failure/positive pairs.
    requests[:]=[(8,8,0)];scene,caller,target,mat,node=build();coverage_graph(target,'CYCLES','OPAQUE',opposite=True);enabled=0;failed=capture('nativeSource_service_missing',False)[0];check('missing_service_no_black_success',failed['status']=='EeveeSourceViewNativeCyclesCoverageUnavailable' and near(failed['combined'][:3],(0,0,0)) and not any(e['resumed_once'] for e in failed['events'] if e['backend']==1));enabled=1;event('service_recovery',capture('nativeSource_service_restored')[0])
    report['status']='PASS_ACTUAL_NATIVE_CY_SOURCE_VIEW_COMPONENTS_NOT_FULL_P1'
except Exception:
    report['status']='FAILED';report['traceback']=traceback.format_exc();raise
finally:
    report['script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();report['pass_count']=sum(c['passed'] for c in report['checks']);(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print('BLENDERPP_NATIVE_CY_SOURCE_VIEW',report['status'],report['pass_count'])
