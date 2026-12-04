"""Native persistent EV node profiles and original GPU Light Path conformance.
Synthetic contexts are labelled node probes, never actual secondary-path acceptance.
"""
import argparse, datetime, hashlib, json, sys, traceback, uuid
from pathlib import Path
import bpy
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root')
p.add_argument('--legacy',default='F:/blenderpp/validation/2026-10-05-stock-5.2.2/scenes/output_targets_ev.blend')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
report={'status':'RUNNING','scope':'Persistent D03 profiles + labelled original GPU node probes. NOT all32x48/native nonlocal or P1 acceptance','binary':bpy.app.binary_path,'binary_sha256':hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),'checks':[],'captures':[]}
requests=[];received=[]
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_NODE_PROFILE';bl_label='EV node semantics conformance';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(json.loads(dg.debug_hybrid_eevee_queries(json.dumps({'rays':requests}))))
        except Exception as e:received.append({'error':str(e),'traceback':traceback.format_exc()})
def check(name,value):
    report['checks'].append({'name':name,'passed':bool(value)})
    if not value:raise AssertionError(name)
def near(v,e,tol=3e-6):return len(v)==len(e) and all(abs(x-y)<=tol for x,y in zip(v,e))
def query(kind,visibility,flags):
    return dict(origin=[.1,.2,2],direction=[0,0,-1],kind=kind,receiver=2,domain=1,depth=11,
                node_context=True,node_visibility=visibility,node_flags=flags,node_bounces=[11,7,2,3,4,1,5])
def run(name,values):
    requests[:]=values;n=len(received);bpy.ops.render.render();check(name+'_callback',len(received)==n+1);data=received[-1]
    path=root/(name+'.json');path.write_text(json.dumps(data,indent=2),encoding='utf-8');report['captures'].append(str(path))
    check(name+'_no_exception','error' not in data);check(name+'_RENDER',data.get('mode')=='RENDER');check(name+'_scene_valid',data.get('ok'))
    check(name+'_ABI6',data.get('batch_abi_version')==6);check(name+'_all_requests_returned',len(data['results'])==len(values));return data['results']
outputs=['Is Camera Ray','Is Shadow Ray','Is Diffuse Ray','Is Glossy Ray','Is Singular Ray','Is Reflection Ray','Is Transmission Ray','Is Volume Scatter Ray','Ray Length','Ray Depth','Diffuse Depth','Glossy Depth','Transparent Depth','Transmission Depth','Portal Depth']
contexts=[('camera',0,1,0),('shadow',1,32,0),('diffuse_reflection',2,4,1),('glossy_reflection',3,8,3),('glossy_transmission',4,10,2),('volume',5,16,0),('camera_after_transparent',0,1,4),('diffuse_emission_evaluation',2,4,8)]
def expected(profile,kind,visibility,flags):
    if profile=='SOURCE_COMPATIBLE':
        mapped=3 if kind==4 else kind;camera=float(mapped==0);shadow=float(mapped==1);diff=float(mapped==2);gloss=float(mapped==3)
        return [camera,shadow,diff,gloss,gloss,gloss,gloss,0.,2.,11.,11.*diff,11.*gloss,0.,11.*gloss,0.]
    return [float(bool(visibility&1)),float(bool(visibility&32)),float(bool(visibility&4)),float(bool(visibility&8)),
            float(bool(flags&2)),float(bool(flags&1)),float(bool(visibility&2)),float(bool(visibility&16)),2.,
            11.+float(bool(visibility&32) or bool(flags&8)),2.,3.,7.,4.,5.]
try:
    check('native_node_profile_RNA','hybrid_node_semantics' in bpy.types.Material.bl_rna.properties)
    fresh=bpy.data.materials.new('NewProfileBeforeMigration');check('new_material_default_ENHANCED',fresh.hybrid_node_semantics=='ENHANCED')
    check('profile_not_animated_by_view_or_Fcurve',not bpy.types.Material.bl_rna.properties['hybrid_node_semantics'].is_animatable)
    legacy=Path(a.legacy);check('original_legacy_fixture_exists',legacy.is_file());report['legacy_sha256']=hashlib.sha256(legacy.read_bytes()).hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(legacy),load_ui=False)
    check('all_original_materials_migrate_SOURCE_COMPATIBLE',len(bpy.data.materials)>0 and all(m.hybrid_node_semantics=='SOURCE_COMPATIBLE' for m in bpy.data.materials))
    bpy.ops.wm.read_factory_settings(use_empty=True);bpy.utils.register_class(Capture)
    scene=bpy.context.scene;scene.world=None;scene.render.engine=Capture.bl_idname;scene.render.resolution_x=scene.render.resolution_y=16;scene.render.resolution_percentage=100
    camera=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));scene.collection.objects.link(camera);camera.location=(100,100,5);scene.camera=camera
    bpy.ops.mesh.primitive_plane_add(size=4);target=bpy.context.object;material=bpy.data.materials.new('RealEVLightPath');material.hybrid_backend='EEVEE';target.data.materials.append(material)
    nodes=material.node_tree.nodes;links=material.node_tree.links;nodes.clear();out=nodes.new('ShaderNodeOutputMaterial');out.target='EEVEE';emission=nodes.new('ShaderNodeEmission');path=nodes.new('ShaderNodeLightPath');links.new(emission.outputs[0],out.inputs['Surface'])
    for profile in ('SOURCE_COMPATIBLE','ENHANCED'):
        material.hybrid_node_semantics=profile;baseline=(profile,scene.render.resolution_percentage,len(nodes))
        for index,socket in enumerate(outputs):
            for link in list(emission.inputs['Color'].links):links.remove(link)
            links.new(path.outputs[socket],emission.inputs['Color'])
            values=[query(kind,vis,flags) for name,kind,vis,flags in contexts];data=run(profile+'_'+str(index),values)
            for result,(name,kind,vis,flags) in zip(data,contexts):
                prefix=profile+'_'+str(index)+'_'+name;value=expected(profile,kind,vis,flags)[index]
                check(prefix+'_original_GPU_evaluator',result['status']=='EvaluatedEeveeGPU' and result.get('actual_executor')=='EEVEE_GPU_NODE_GRAPH')
                check(prefix+'_independent_defined_node_semantics',near(result['radiance'],(value,value,value)))
                check(prefix+'_profile_is_material_owned',result['node_semantics']==(0 if profile=='SOURCE_COMPATIBLE' else 1) and material.hybrid_node_semantics==profile)
                check(prefix+'_internal_path_not_masked',result['node_visibility']==vis and result['node_flags']==flags and result['node_bounces']==[11,7,2,3,4,1,5])
            check(profile+'_'+str(index)+'_settings_graph_not_replaced',baseline==(material.hybrid_node_semantics,scene.render.resolution_percentage,len(nodes)))
    material.hybrid_node_semantics='ENHANCED';good=query(4,10,2)
    missing=dict(good);missing.pop('node_context');partial=dict(good);partial.pop('node_bounces');bad=dict(good,node_visibility=64);depth=dict(good,node_bounces=[10,7,2,3,4,1,5]);fraction=dict(good,node_bounces=[11,7,2.5,3,4,1,5]);portal=dict(good,node_bounces=[11,7,2,3,4,1,16777217]);invalid_flags=dict(good,node_flags=16);zero_visibility=dict(good,node_visibility=0);shadow_boundary=dict(good,kind=1,depth=16777216,node_visibility=32,node_flags=0,node_bounces=[16777216,0,0,0,0,0,0]);emission_boundary=dict(good,depth=16777216,node_flags=8,node_bounces=[16777216,0,0,0,0,0,0])
    invalid=run('missing_invalid_real_context',[missing,partial,bad,depth,fraction,portal,invalid_flags,zero_visibility,shadow_boundary,emission_boundary])
    check('enhanced_missing_context_explicit_not_black',invalid[0]['status']=='EeveeNodePathContextUnavailableOrInvalid' and 'radiance' not in invalid[0])
    check('all_malformed_contexts_explicit_input_errors',all(r['status']=='InvalidQueryNodePathContext' and 'radiance' not in r for r in invalid[1:]))
    copied=material.copy();check('copy_keeps_stable_profile',copied.hybrid_node_semantics=='ENHANCED');copied.hybrid_node_semantics='SOURCE_COMPATIBLE'
    library=root/'node-profiles-library.blend';bpy.data.libraries.write(str(library),{material,copied})
    with bpy.data.libraries.load(str(library),link=True) as (source,dest):dest.materials=list(source.materials)
    check('linked_profiles_persist_without_guess',sorted(m.hybrid_node_semantics for m in dest.materials)==['ENHANCED','SOURCE_COMPATIBLE'])
    # Native Blender intentionally does not save zero-user orphan materials.
    # Exercise real persistent data ownership instead of assuming orphans live.
    target.data.materials.append(copied)
    for linked in dest.materials:target.data.materials.append(linked)
    check('all_four_local_linked_profiles_have_actual_mesh_users',all(m.users>0 for m in (material,copied,*dest.materials)))
    def inventory():
        return {(m.name,str(Path(bpy.path.abspath(m.library.filepath)).resolve()) if m.library else None):m.hybrid_node_semantics for m in bpy.data.materials}
    before_save=inventory();check('all_four_profiles_owned_before_save',len(before_save)==4)
    report['persistent_profiles_before_save']=[{'name':name,'library':lib,'profile':profile} for (name,lib),profile in before_save.items()]
    saved=root/'node-profiles.blend';bpy.ops.wm.save_as_mainfile(filepath=str(saved));bpy.ops.wm.open_mainfile(filepath=str(saved),load_ui=False)
    after_save=inventory();report['persistent_profiles_after_reopen']=[{'name':name,'library':lib,'profile':profile} for (name,lib),profile in after_save.items()]
    check('save_reopen_profiles_no_unwanted_migration',before_save==after_save and bpy.data.materials['RealEVLightPath'].hybrid_node_semantics=='ENHANCED' and any(m.hybrid_node_semantics=='SOURCE_COMPATIBLE' for m in bpy.data.materials))
    report['status']='PASS_NATIVE_NODE_PROFILES_GPU_PROBES_NOT_FULL_P1'
except Exception:
    report['status']='FAILED';report['traceback']=traceback.format_exc();raise
finally:
    report['pass_count']=sum(c['passed'] for c in report['checks']);(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('BLENDERPP_NODE_PROFILE_RESULT',report['status'],report['pass_count'])
