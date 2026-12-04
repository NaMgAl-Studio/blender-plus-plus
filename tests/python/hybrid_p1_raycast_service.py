"""Actual native camera/BSDF caller -> original Cycles raycast/attribute helper.
Not EV node execution/replay, source-screen service, all32x48 or P1 acceptance.
"""
import argparse,datetime,hashlib,importlib.util,json,math,subprocess,sys,traceback,uuid
from pathlib import Path
import bpy,_cycles
from mathutils import Matrix,Vector
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root');p.add_argument('--camera-reference',required=True);p.add_argument('--byte-color-reference',required=True);p.add_argument('--cold-child',action='store_true')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
spec=importlib.util.spec_from_file_location('raycast_inputs',Path(__file__).with_name('hybrid_p1_raycast_fixture.py'));f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
reference_path=Path(a.camera_reference).resolve();reference=json.loads(reference_path.read_text(encoding='utf-8'));assert reference['status']=='PASS_ORIGINAL_CYCLES_CAMERA_REFERENCE'
assert reference['candidate_used_for_reference'] is False
assert hashlib.sha256(Path(reference['binary']).read_bytes()).hexdigest()==reference['binary_sha256']
for filename,key in (('camera-position.exr','exr_sha256'),('camera-position.blend','fixture_sha256')):assert hashlib.sha256((reference_path.parent/filename).read_bytes()).hexdigest()==reference[key]
byte_reference=json.loads(Path(a.byte_color_reference).read_text(encoding='utf-8'));assert byte_reference['status']=='CAPTURED_UPSTREAM_CPU_BYTE_COLOR_AND_FILM_REFERENCE' and len(byte_reference['linear'])==256
assert hashlib.sha256(Path(byte_reference['binary']).read_bytes()).hexdigest()==byte_reference['binary_sha256']
for header in byte_reference['original_sources']['headers']:assert hashlib.sha256(Path(header['path']).read_bytes()).hexdigest()==header['sha256']
assert hashlib.sha256(Path(byte_reference['original_binary']).read_bytes()).hexdigest()==byte_reference['original_binary_sha256']
config_root=Path(bpy.app.binary_path).parent/'5.2/datafiles/colormanagement'
for config_file in byte_reference['ocio']['files']:assert hashlib.sha256((config_root/config_file['relative']).read_bytes()).hexdigest()==config_file['sha256']
for key in ('dll','imath_dll'):assert hashlib.sha256(Path(byte_reference['ocio'][key]).read_bytes()).hexdigest()==byte_reference['ocio'][key+'_sha256']
report={'status':'RUNNING','scope':'Original CPU node helper from actual native camera/BSDF caller and conservative mesh attributes; NOT EV graph/replay/source-screen/SSS/full P1','binary':bpy.app.binary_path,'binary_sha256':hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),'independent_camera_reference_sha256':hashlib.sha256(reference_path.read_bytes()).hexdigest(),'independent_color_reference_sha256':hashlib.sha256(Path(a.byte_color_reference).read_bytes()).hexdigest(),'independent_color_matrix':byte_reference['rec709_to_scene_linear'],'checks':[],'captures':[]}
queries=[];pixels=[];received=[]
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_RAYCAST';bl_label='Native Raycast service subcheck';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append({'mode':dg.mode,'results':_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),pixels,0,0,0,queries)})
        except Exception as e:received.append({'error':str(e),'traceback':traceback.format_exc()})
def check(name,v):
    report['checks'].append({'name':name,'passed':bool(v)})
    if not v:raise AssertionError(name)
def near(v,e,tol=3e-6):return len(v)==len(e) and all(math.isfinite(x) and abs(x-y)<=tol for x,y in zip(v,e))
def query(**kw):return dict(direction=[3,0,1],length=5,attributes=f.ATTRS,**kw)
def run(name,q=None,requests=None,error=None):
    queries[:]=q or [query()];pixels[:]=requests or [(8,8,0)]*len(queries);n=len(received);bpy.ops.render.render();check(name+'_actual_engine_callback',len(received)==n+1);r=received[-1]
    path=root/(name+'.json');path.write_text(json.dumps(r,indent=2),encoding='utf-8');report['captures'].append(str(path));report.setdefault('capture_sha256',{})[str(path)]=hashlib.sha256(path.read_bytes()).hexdigest()
    if error:check(name+'_explicit_error',error in r.get('error',''));return r
    check(name+'_no_exception','error' not in r);check(name+'_actual_RENDER',r['mode']=='RENDER');check(name+'_nonempty_all_returned',len(r['results'])==len(queries)>0);return r['results']
def byte_expected(mesh,pos):
    # Independent interpolation of original stored bytes using the unmodified
    # upstream CPU conversion reference, not RNA's different precise pow.
    mesh.calc_loop_triangles()
    for t in mesh.loop_triangles:
        v=[mesh.vertices[i].co.copy() for i in t.vertices];ab=v[1]-v[0];ac=v[2]-v[0];p=Vector(pos)-v[0];d00=ab.dot(ab);d01=ab.dot(ac);d11=ac.dot(ac);d20=p.dot(ab);d21=p.dot(ac);den=d00*d11-d01*d01
        u=(d11*d20-d01*d21)/den;vv=(d00*d21-d01*d20)/den;weights=[1-u-vv,u,vv]
        if all(x>=-1e-6 for x in weights) and abs(Vector(pos).z-v[0].z)<3e-6:
            raw=[mesh.color_attributes['R6_byte'].data[i].color_srgb[:] for i in t.loops]
            linear=[[byte_reference['linear'][round(v*255)] for v in c[:3]] for c in raw]
            matrix=byte_reference['rec709_to_scene_linear']
            colors=[[*[sum(row[j]*rgb[j] for j in range(3)) for row in matrix],c[3]] for rgb,c in zip(linear,raw)]
            return [sum(w*c[j] for w,c in zip(weights,colors)) for j in range(4)]
    raise AssertionError('independent target triangle not found')
def expected_attributes(target,position):
    x,y,z=target.matrix_world.inverted()@Vector(position)
    byte=byte_expected(target.data,(x,y,z))
    return [(.2+.05*x+.07*y,)*3,(.1+.02*x,.3+.03*y,.8),(.2+.025*x,.4+.04*y,.6),(.7+.03*x,)*3,tuple(byte[:3]),(byte[3],)*3,(.5+.05*x,.5+.05*y,0),(0,0,0),(0,0,0),(1,1,1)]
def attribute_checks(tag,hit,target,position):
    values=expected_attributes(target,position)
    check(tag+'_all_requested_attributes_returned',len(hit['attributes'])==len(f.ATTRS))
    report.setdefault('independent_attribute_expectations',[]).append({'case':tag,'expected':values,'actual':[v['value'] for v in hit['attributes']]})
    for i,(got,expected) in enumerate(zip(hit['attributes'],values)):
        check(tag+'_original_attribute_'+str(i),got['name']==f.ATTRS[i][0] and near(got['value'],expected) and got['found']==(i<7))
def original_bsdf(name,node_type):
    mat=bpy.data.materials.new(name);mat.hybrid_backend='CYCLES';mat.node_tree.nodes.clear()
    node=mat.node_tree.nodes.new(node_type);node.inputs['Color'].default_value=(1,1,1,1);node.inputs['Roughness'].default_value=0
    if node_type=='ShaderNodeBsdfGlass':node.inputs['IOR'].default_value=1.45
    out=mat.node_tree.nodes.new('ShaderNodeOutputMaterial');out.target='CYCLES';mat.node_tree.links.new(node.outputs[0],out.inputs['Surface']);return mat
try:
    bpy.utils.register_class(Capture)
    check('independent_camera_reference_not_candidate',reference['binary_sha256']!=report['binary_sha256'] and reference['candidate_used_for_reference'] is False)
    for merged in (False,True):
      for backend in ('EEVEE','CYCLES'):
        scene,caller,target,mat,em=f.build(merged,backend,seed=11,samples=64,resolution=16);scene.render.engine=Capture.bl_idname
        settings=(scene.cycles.samples,scene.cycles.max_bounces,scene.cycles.transparent_max_bounces,scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage)
        name=('merged' if merged else 'separate')+'_'+backend
        for unit in (False,True):
          direction=tuple(Vector((3,0,1)).normalized()) if unit else (3,0,1)
          values=[dict(query(),direction=direction,only_local=False),dict(query(),direction=direction,only_local=True)]
          data=run(name+('_unit' if unit else '_nonunit'),values)
          for local,r in zip((False,True),data):
            tag=name+'_'+str(unit)+'_'+str(local);check(tag+'_complete_node_service_not_film',r['status']=='CompleteNativeRaycastNodeProbeNotEveeGraphOrFilm')
            event=r['events'][-1];check(tag+'_buffer_untouched_RGBzero_alpha1_from_native_layout',event['native_state_untouched'] and near(r['combined'],(0,0,0,1)))
            check(tag+'_real_native_camera_position',near(event['position'],reference['position']))
            hit=r['raycast'];check(tag+'_original_native_executor',hit['actual_executor']=='ORIGINAL_CYCLES_SVM_RAYCAST_AND_ATTRIBUTE_HELPER')
            expect_hit=not local or merged;check(tag+'_world_local_hit_semantics',hit['is_hit']==expect_hit)
            if not expect_hit:
                check(tag+'_true_native_miss_preserves_length',hit['hit_distance']==5 and near(hit['position'],(0,0,0)) and all(near(x['value'],(0,0,0)) and not x['found'] for x in hit['attributes']));continue
            origin=reference['position'];t=(1-origin[2])/direction[2];expected=[o+d*t for o,d in zip(origin,direction)]
            check(tag+'_independent_defined_plane_hit',near(hit['position'],expected) and abs(hit['hit_distance']-t)<=3e-6)
            check(tag+'_actual_full_identity',hit['instance_id'] and hit['material_id']==target.data.materials[1 if merged else 0].session_uid and hit['backend']==(1 if backend=='EEVEE' else 2))
            check(tag+'_self_is_original_object_not_material',hit['self_hit']==merged)
            check(tag+'_normal_native_face_forward',near(hit['normal'],(0,0,-1)))
            attribute_checks(tag,hit,target,expected)
        miss=run(name+'_length_boundaries',[dict(query(),length=0),dict(query(),length=-1),dict(query(),length=.5)])
        check(name+'_no_sampling_nonpositive_and_short_original_miss',all(r['raycast']['status']=='MissOriginalCyclesRaycast' and not r['raycast']['is_hit'] for r in miss))
        malformed=[dict(query(),direction=[0,0,0]),dict(query(),only_local=2),dict(query(),min_bounce=.5),dict(query(),unknown=True),dict(query(),caller_position=False)]
        run(name+'_zero_direction_explicit_input_failure',[malformed[0]])
        check(name+'_zero_direction_not_successful_miss',received[-1]['results'][0]['status']=='InvalidNativeRaycastInput')
        for i,q in enumerate(malformed[1:]):run(name+'_malformed_'+str(i),[q],error=('flags must be bool','min_bounce must be integer','Unknown Raycast probe field','Explicit raycast position required')[i])
        check(name+'_settings_unchanged',settings==(scene.cycles.samples,scene.cycles.max_bounces,scene.cycles.transparent_max_bounces,scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage))
    # Preserve the originally failing shared-edge case. Native SVM excludes
    # only sd.prim, not every adjacent triangle in the caller object. The
    # camera sample lies exactly on the POSITIVE triangulation diagonal.
    scene,caller,target,mat,em=f.build(False,'EEVEE',seed=11,samples=64,resolution=16,floor_diagonal='POSITIVE');scene.render.engine=Capture.bl_idname
    adjacent=run('native_original_shared_diagonal_adjacent_self',[query(),dict(query(),only_local=True)])
    for i,r in enumerate(adjacent):
        q=r['raycast'];check('adjacent_self_'+str(i)+'_actual_native_behavior_retained',r['status']=='CompleteNativeRaycastNodeProbeNotEveeGraphOrFilm' and q['is_hit'] and q['self_hit'] and q['hit_distance']==0 and q['primitive_id']!=r['events'][-1]['primitive_id'] and near(q['position'],reference['position']))
    # Malformed native enums/numbers must not enter the kernel as bools or NaNs.
    invalid=[('bool_enum',dict(query(),attributes=[('R6_scalar',True)]),'native integer type'),
             ('float_enum',dict(query(),attributes=[('R6_scalar',1.0)]),'native integer type'),
             ('range_enum',dict(query(),attributes=[('R6_scalar',3)]),'Invalid Raycast attribute native type'),
             ('bool_length',dict(query(),length=True),'finite explicit values'),
             ('nan_length',dict(query(),length=float('nan')),'finite explicit values'),
             ('inf_direction',dict(query(),direction=[float('inf'),0,1]),'finite explicit values'),
             ('bool_bump',dict(query(),bump_filter_width=True),'Invalid Raycast bump_filter_width'),
             ('negative_bump',dict(query(),bump_filter_width=-.1),'Invalid Raycast bump_filter_width'),
             ('bool_bounce',dict(query(),min_bounce=True),'min_bounce must be integer'),
             ('bad_omission',dict(query(),test_omit_attribute_sync=True),'test omission requires')]
    for tag,q,message in invalid:run('strict_parser_'+tag,[q],error=message)
    # Explicit non-caller origins preserve the original native node rule.
    scene,caller,target,mat,em=f.build(False,'EEVEE',seed=11,samples=64,resolution=16);scene.render.engine=Capture.bl_idname
    explicit=run('explicit_noncaller_position',[dict(query(),caller_position=False,position=(0,0,.2))])[0]
    check('explicit_position_not_overwritten_by_camera',explicit['raycast']['is_hit'] and near(explicit['raycast']['position'],(2.4,0,1)) and abs(explicit['raycast']['hit_distance']-.8)<=3e-6)
    attribute_checks('explicit_position_attributes',explicit['raycast'],target,(2.4,0,1))
    # Negative/non-uniform scale with the same world-space target plane. The
    # attribute oracle evaluates the original mesh in its independent local frame.
    target.location=(6,0,.5);target.scale=(-1,2,.5)
    transformed=run('actual_negative_nonuniform_target')[0];o=reference['position'];point=(o[0]+3,o[1],1)
    check('transformed_target_world_hit',transformed['raycast']['is_hit'] and near(transformed['raycast']['position'],point) and transformed['raycast']['material_id']==target.data.materials[0].session_uid)
    attribute_checks('transformed_target_attributes',transformed['raycast'],target,point)
    # A real native descriptor is omitted before scene update. Its source mesh
    # attribute still exists: it must not be reported as a legitimate missing name.
    omitted=run('injected_existing_attribute_sync_omission',[dict(query(),test_omit_attribute_sync='R6_vector')])[0]
    check('real_descriptor_omission_explicit_failure',omitted['status']=='NativeRaycastExistingAttributeNotSynchronized: R6_vector' and not omitted['raycast']['attributes'][1]['found'] and 'R6_vector' in target.data.attributes)
    repaired=run('fresh_session_after_sync_omission')[0]
    check('fresh_session_no_omission_resource_leak',repaired['status']=='CompleteNativeRaycastNodeProbeNotEveeGraphOrFilm' and repaired['raycast']['attributes'][1]['found'])
    attribute_checks('fresh_session_repaired_attributes',repaired['raycast'],target,point)
    # Non-finite original attribute data must fail explicitly before JSON/Film,
    # not be passed as a successful NaN or replaced by a default black value.
    source_vector=target.data.attributes['R6_vector']
    old_vectors=[tuple(item.vector) for item in source_vector.data]
    for item in source_vector.data:item.vector=(float('nan'),.3,.8)
    check('invalid_original_attribute_data_is_actually_nonfinite',all(math.isnan(item.vector.x) for item in source_vector.data))
    run('actual_nonfinite_original_attribute',[query()],error='NativeRaycastNonFiniteAttribute: R6_vector')
    for item,old in zip(source_vector.data,old_vectors):item.vector=old
    finite_restart=run('fresh_after_invalid_original_attribute')[0]
    attribute_checks('original_attribute_restored_not_sanitized',finite_restart['raycast'],target,point)
    bpy.ops.wm.save_as_mainfile(filepath=str(root/'transformed-native-service.blend'))
    # Original bump tmin is proportional to the actual camera derivative, not a
    # replacement epsilon. A large declared width skips the entire target interval.
    bump=run('original_bump_tmin_no_synthetic_offset',[dict(query(),bump_filter_width=1000)])[0]
    check('original_native_bump_min_distance',bump['status']=='CompleteNativeRaycastNodeProbeNotEveeGraphOrFilm' and not bump['raycast']['is_hit'] and bump['raycast']['hit_distance']==5)
    # A real Cycles mirror hits an EV caller outside the primary frustum, then
    # that caller's original Raycast helper queries a third, also offscreen object.
    scene,caller,target,mat,em=f.build(False,'EEVEE',seed=11,samples=64,resolution=16);scene.render.engine=Capture.bl_idname
    caller.data.materials[0]=original_bsdf('ActualNativeMirror','ShaderNodeBsdfAnisotropic');caller.rotation_euler=(0,math.pi/4,0)
    target.matrix_world=Matrix.Translation((3,0,0))@Matrix.Rotation(-math.pi/2,4,'Y')@Matrix.Translation((-3,0,-1))
    witness=target.copy();witness.data=target.data.copy();witness.name='RaycastWitnessAfterMirror';scene.collection.objects.link(witness)
    witness.matrix_world=Matrix.Translation((5,0,0))@Matrix.Rotation(-math.pi/2,4,'Y')@Matrix.Translation((-3,0,-1))
    mirror=run('actual_native_mirror_caller',[dict(query(),min_bounce=1,direction=(1,0,0))])[0];event=mirror['events'][-1]
    ox,oy,oz=reference['position'];camera_t=5/(5-ox);out_t=(3-ox*camera_t)/5
    caller_position=(3,oy*(camera_t+out_t),-ox*(camera_t+out_t));witness_position=(5,caller_position[1],caller_position[2])
    check('mirror_caller_independent_original_camera_geometry',near(event['position'],caller_position) and event['bounce']==event['glossy_bounce']==1 and event['transmission_bounce']==0 and event['backend']==1 and mirror['events'][0]['status']=='ExecutedNativeCyclesSurface')
    check('mirror_ray_query_remote_identity_not_primary_cache',mirror['raycast']['is_hit'] and near(mirror['raycast']['position'],witness_position) and abs(mirror['raycast']['hit_distance']-2)<=3e-6 and mirror['raycast']['instance_id']!=event['instance_id'])
    check('mirror_query_native_state_and_Film_untouched',event['native_state_untouched'] and near(mirror['combined'],(0,0,0,1)))
    attribute_checks('actual_mirror_witness_attributes',mirror['raycast'],witness,witness_position)
    # Original Glass closures produce two stochastic transmission bounces. Do
    # not fabricate a Transmission ray kind or assert reflected samples transmit.
    scene,caller,target,mat,em=f.build(False,'EEVEE',seed=11,samples=64,resolution=16);scene.render.engine=Capture.bl_idname
    glass=original_bsdf('ActualOriginalTwoGlass','ShaderNodeBsdfGlass')
    for z in (2,1):
        bpy.ops.mesh.primitive_plane_add(size=4,location=(0,0,z));bpy.context.object.data.materials.append(glass)
    paths=run('actual_two_glass_native_callers',[dict(query(),min_bounce=2)]*16,[(8,8,s) for s in range(16)])
    positive=0
    for i,r in enumerate(paths):
        if not r['events']:continue
        event=r['events'][-1]
        if event['material_id']!=mat.session_uid or event['transmission_bounce']!=2:continue
        positive+=1;tag='two_original_glass_'+str(i)
        check(tag+'_actual_native_BSDF_chain',event['bounce']==2 and event['transparent_bounce']==0 and len([v for v in r['events'][:-1] if v['backend']==2 and v['status']=='ExecutedNativeCyclesSurface'])==2)
        # Original camera filter offsets depend on sample. For every valid
        # caller, independently compare the query plane/attributes; the service
        # cannot alter that real caller state. Mirror absolute position is above.
        pos=event['position'];point=(pos[0]+3,pos[1],1)
        check(tag+'_original_service_and_single_remote_hit',r['status']=='CompleteNativeRaycastNodeProbeNotEveeGraphOrFilm' and r['raycast']['is_hit'] and abs(r['raycast']['hit_distance']-1)<=3e-6 and near(r['raycast']['position'],point))
        check(tag+'_no_native_Film_write_or_state_mutation',event['native_state_untouched'] and near(r['combined'],(0,0,0,1)))
        attribute_checks(tag+'_remote_attributes',r['raycast'],target,point)
    check('two_actual_glass_transmission_positive_paths_exist',positive>0);report['actual_two_glass_positive_count']=positive
    # Same service inputs are replayed in a fresh process. This is a native
    # node-service cold-start regression, not a 48-frame image quality claim.
    if not a.cold_child:
        coldroot=root/'cold-process';cmd=[bpy.app.binary_path,'--background','--factory-startup','--debug-memory','--disable-autoexec','--python-exit-code','17','--python',str(Path(__file__).resolve()),'--','--out',str(coldroot),'--camera-reference',a.camera_reference,'--byte-color-reference',a.byte_color_reference,'--cold-child']
        with (root/'cold-process.log').open('w',encoding='utf-8') as stream:done=subprocess.run(cmd,stdout=stream,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        check('fresh_process_finished_successfully',done.returncode==0)
        cold=json.loads((coldroot/'results.json').read_text(encoding='utf-8'));check('cold_process_all_subchecks_real_PASS',cold['status']=='PASS_ORIGINAL_NATIVE_RAYCAST_SERVICE_SUBCHECKS_NOT_FULL_P1' and cold['binary_sha256']==report['binary_sha256'] and all(c['passed'] for c in cold['checks']))
        for name in ('actual_negative_nonuniform_target','fresh_session_after_sync_omission','actual_native_mirror_caller','actual_two_glass_native_callers'):
            warm=json.loads((root/(name+'.json')).read_text(encoding='utf-8'))['results'];fresh=json.loads((coldroot/(name+'.json')).read_text(encoding='utf-8'))['results']
            check(name+'_cold_all_paths_returned',len(warm)==len(fresh))
            for i,(w,c) in enumerate(zip(warm,fresh)):
                check(name+'_cold_'+str(i)+'_same_original_values',w['status']==c['status'] and near(w['combined'],c['combined']) and w.get('raycast',{}).get('is_hit')==c.get('raycast',{}).get('is_hit') and near(w.get('raycast',{}).get('position',()),c.get('raycast',{}).get('position',())))
                if 'raycast' in w:check(name+'_cold_'+str(i)+'_all_attribute_values',len(w['raycast']['attributes'])==len(c['raycast']['attributes']) and all(x['found']==y['found'] and near(x['value'],y['value']) for x,y in zip(w['raycast']['attributes'],c['raycast']['attributes'])))
        report['cold_process_results_sha256']=hashlib.sha256((coldroot/'results.json').read_bytes()).hexdigest()
    report['status']='PASS_ORIGINAL_NATIVE_RAYCAST_SERVICE_SUBCHECKS_NOT_FULL_P1'
except Exception:
    report['status']='FAILED';report['traceback']=traceback.format_exc();raise
finally:
    report['script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();report['fixture_sha256']=hashlib.sha256(Path(f.__file__).read_bytes()).hexdigest();report['pass_count']=sum(c['passed'] for c in report['checks']);(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print('BLENDERPP_RAYCAST_SERVICE_RESULT',report['status'],report['pass_count'])
