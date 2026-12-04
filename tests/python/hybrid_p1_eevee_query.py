"""Real Eevee GPU node-graph surface queries. Not P1/image/secondary-path acceptance."""
import argparse
import hashlib
import json
import sys
import traceback
import datetime
import uuid
from pathlib import Path
import bpy

p=argparse.ArgumentParser()
g=p.add_mutually_exclusive_group(required=True)
g.add_argument('--out'); g.add_argument('--out-root')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8])
root.mkdir(parents=True,exist_ok=False)
report={'status':'RUNNING','scope':'Real EV GPU local surface queries only, not P1 complete',
        'binary':bpy.app.binary_path,'binary_sha256':hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),
        'checks':[],'captures':[]}
rays=[]; received=[]
def check(name,condition):
    report['checks'].append({'name':name,'passed':bool(condition)})
    if not condition: raise AssertionError(name)
def near(actual,expected):
    return actual is not None and len(actual)==len(expected) and all(abs(x-y)<=2e-6 for x,y in zip(actual,expected))
def ray(x=.17,y=.23,z=2,direction=(0,0,-1),kind=1,depth=0,**extra):
    return dict(origin=[x,y,z],direction=list(direction),kind=kind,receiver=2,depth=depth,**extra)
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_EEVEE_QUERY'
    bl_label='Blender++ native EV query, no image'
    bl_use_shading_nodes=True
    def render(self,depsgraph):
        try: received.append(json.loads(depsgraph.debug_hybrid_eevee_queries(json.dumps({'rays':rays}))))
        except Exception as error: received.append({'error':str(error),'traceback':traceback.format_exc()})
def capture(name,requests=None):
    rays[:]=requests or [ray()]
    count=len(received); bpy.ops.render.render()
    check(name+'_callback',len(received)==count+1)
    data=received[-1]; (root/(name+'.json')).write_text(json.dumps(data,indent=2),encoding='utf-8')
    report['captures'].append({'name':name,'path':str(root/(name+'.json'))})
    check(name+'_no_python_error','error' not in data)
    check(name+'_valid_render_context',data.get('mode')=='RENDER')
    check(name+'_batch_ok',data.get('ok'))
    check(name+'_count',len(data['results'])==len(rays))
    return data
try:
    check('native_api','debug_hybrid_eevee_queries' in bpy.types.Depsgraph.bl_rna.functions)
    bpy.ops.wm.read_factory_settings(use_empty=True); bpy.utils.register_class(Capture)
    scene=bpy.context.scene; scene.render.engine=Capture.bl_idname
    scene.render.resolution_x=scene.render.resolution_y=16; scene.render.resolution_percentage=100
    camera=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera')); scene.collection.objects.link(camera)
    camera.location=(100,100,5); scene.camera=camera
    bpy.ops.mesh.primitive_plane_add(size=4); plane=bpy.context.object
    mat=bpy.data.materials.new('RealEeveeTransparency'); mat.hybrid_backend='EEVEE'
    nodes=mat.node_tree.nodes; links=mat.node_tree.links; nodes.clear()
    ev_out=nodes.new('ShaderNodeOutputMaterial'); ev_out.target='EEVEE'
    trans=nodes.new('ShaderNodeBsdfTransparent'); trans.inputs['Color'].default_value=(.08,.8,.15,1)
    links.new(trans.outputs[0],ev_out.inputs['Surface'])
    cy_out=nodes.new('ShaderNodeOutputMaterial'); cy_out.target='CYCLES'
    cy_trans=nodes.new('ShaderNodeBsdfTransparent'); cy_trans.inputs['Color'].default_value=(.91,.07,.64,1)
    links.new(cy_trans.outputs[0],cy_out.inputs['Surface']); plane.data.materials.append(mat)
    baseline_settings={'engine':scene.render.engine,'resolution':(scene.render.resolution_x,scene.render.resolution_y),
                       'outputs':tuple(n.target for n in nodes if n.type=='OUTPUT_MATERIAL')}
    first=capture('constant_and_miss',[ray(),ray(x=20)])
    check('real_gpu_execution',first['results'][0]['status']=='EvaluatedEeveeGPU')
    check('versioned_batch_abi',first.get('batch_abi_version')==6)
    check('actual_scheduler_session',int(first.get('scheduler_session',0))>0)
    check('actual_scheduler_generation',int(first.get('scheduler_generation',0))>0)
    check('actual_query_batch',int(first['results'][0].get('scheduler_batch',0))>0)
    check('actual_executor',first['results'][0].get('actual_executor')=='EEVEE_GPU_NODE_GRAPH')
    check('rgb_not_grey',near(first['results'][0].get('transmittance'),(.08,.8,.15)))
    check('coverage_separate',abs(first['results'][0]['coverage']-(1-(.08+.8+.15)/3))<=2e-6)
    check('correct_output_not_cycles',first['results'][0]['backend']==1 and int(first['results'][0]['material_id'])==mat.session_uid)
    check('miss_not_fake_shader',first['results'][1]['status']=='Miss' and 'transmittance' not in first['results'][1])
    # Camera is deliberately far away: query does not consume a main-camera pixel.
    check('real_graphics_backend_recorded',first['graphics_backend']>0 and bool(first['gpu_renderer']))
    texcoord=nodes.new('ShaderNodeTexCoord'); links.new(texcoord.outputs['UV'],trans.inputs['Color'])
    uv=capture('uv',[ray(x=-1,y=-.5),ray(x=1,y=.5)])
    check('left_real_uv',near(uv['results'][0].get('transmittance'),(.25,.375,0)))
    check('right_real_uv',near(uv['results'][1].get('transmittance'),(.75,.625,0)))
    links.remove(trans.inputs['Color'].links[0])
    separate_generated=nodes.new('ShaderNodeSeparateXYZ');combine_generated=nodes.new('ShaderNodeCombineXYZ')
    links.new(texcoord.outputs['Generated'],separate_generated.inputs[0]);links.new(separate_generated.outputs['X'],combine_generated.inputs['X'])
    links.new(separate_generated.outputs['Y'],combine_generated.inputs['Y']);links.new(combine_generated.outputs[0],trans.inputs['Color'])
    generated=capture('native_undeformed_generated_coordinates')
    check('generated_native_texspace_not_zero',near(generated['results'][0].get('transmittance'),(.5425,.5575,0)))
    links.remove(trans.inputs['Color'].links[0])
    geo=nodes.new('ShaderNodeNewGeometry'); links.new(geo.outputs['Backfacing'],trans.inputs['Color'])
    sides=capture('front_back',[ray(),ray(z=-2,direction=(0,0,1))])
    check('real_front_face',near(sides['results'][0].get('transmittance'),(0,0,0)))
    check('real_back_face',near(sides['results'][1].get('transmittance'),(1,1,1)))
    links.remove(trans.inputs['Color'].links[0])
    view_length=nodes.new('ShaderNodeVectorMath'); view_length.operation='LENGTH'
    length_scale=nodes.new('ShaderNodeMath'); length_scale.operation='MULTIPLY'; length_scale.inputs[1].default_value=.1
    links.new(texcoord.outputs['Camera'],view_length.inputs[0])
    links.new(view_length.outputs['Value'],length_scale.inputs[0]); links.new(length_scale.outputs[0],trans.inputs['Color'])
    view_coordinates=capture('unit_and_nonunit_query_view',[ray(),ray(direction=(0,0,-7))])
    check('query_camera_is_ray_origin_not_scene_camera',near(view_coordinates['results'][0].get('transmittance'),(.2,.2,.2)))
    check('nonunit_ray_view_not_scaled',near(view_coordinates['results'][1].get('transmittance'),(.2,.2,.2)))
    links.remove(trans.inputs['Color'].links[0])
    diffuse=nodes.new('ShaderNodeBsdfDiffuse'); mix=nodes.new('ShaderNodeMixShader'); mix.inputs[0].default_value=.25
    links.new(trans.outputs[0],mix.inputs[1]); links.new(diffuse.outputs[0],mix.inputs[2]); links.new(mix.outputs[0],ev_out.inputs['Surface'])
    mixed=capture('mixed_closures')
    check('native_mixed_closures',near(mixed['results'][0].get('transmittance'),(.06,.6,.1125)))
    links.new(diffuse.outputs[0],ev_out.inputs['Surface']); opaque=capture('opaque')
    check('native_opaque_shader',opaque['results'][0]['status']=='EvaluatedEeveeGPU' and near(opaque['results'][0].get('transmittance'),(0,0,0)))
    links.new(trans.outputs[0],ev_out.inputs['Surface']); trans.inputs['Color'].default_value=(.2,.3,.4,1)
    updated=capture('material_update'); check('not_stale_material',near(updated['results'][0].get('transmittance'),(.2,.3,.4)))
    check('new_epoch',int(updated['epoch'])>int(first['epoch']))
    plane.location.z=.5; moved=capture('geometry_update'); check('real_moved_hit',abs(moved['results'][0]['distance']-1.5)<=1e-8)
    mat.hybrid_backend='CYCLES'; refused=capture('no_ev_substitution_for_cy')
    check('cycles_not_run_as_ev',refused['results'][0]['status']=='NotEeveeMaterial' and 'transmittance' not in refused['results'][0])
    mat.hybrid_backend='EEVEE'
    invalid=capture('invalid_ray_and_time',[ray(direction=(0,0,0)),ray(time=scene.frame_current+1)])
    check('invalid_direction_diagnosed',invalid['results'][0]['status']=='InvalidRay')
    check('invalid_time_diagnosed',invalid['results'][1]['status']=='TimeMismatch')
    malformed=capture('invalid_context_types',[ray(kind='Glossy'),ray(depth=.5),ray(t_min='bad')])
    check('malformed_fields_not_defaulted',all(r['status']=='InvalidQueryInput' for r in malformed['results']))
    links.new(texcoord.outputs['Window'],trans.inputs['Color'])
    no_screen_uniform=capture('window_requires_query_camera_uniform')
    check('window_not_unbound_zero_success',no_screen_uniform['results'][0]['status']=='EeveeQueryCameraUniformUnavailable' and 'transmittance' not in no_screen_uniform['results'][0])
    links.remove(trans.inputs['Color'].links[0])
    bump=nodes.new('ShaderNodeBump'); links.new(bump.outputs['Normal'],trans.inputs['Color'])
    no_derivatives=capture('bump_requires_real_differentials')
    check('bump_not_fake_supported',no_derivatives['results'][0]['status']=='EeveeBumpDifferentialsUnavailable' and 'transmittance' not in no_derivatives['results'][0])
    links.remove(trans.inputs['Color'].links[0])
    # Unsupported NPR is explicit. It remains a required subsequent P1 implementation.
    srgb=nodes.new('ShaderNodeShaderToRGB'); emission=nodes.new('ShaderNodeEmission')
    links.new(diffuse.outputs[0],srgb.inputs['Shader']); links.new(srgb.outputs['Color'],emission.inputs['Color'])
    links.new(emission.outputs[0],ev_out.inputs['Surface']); npr=capture('npr_not_fake_supported')
    check('npr_explicit_incomplete',npr['results'][0]['status'] in ('EeveeLightingOrNonlocalServiceUnavailable','EeveeShaderCompilationFailed'))
    check('npr_no_fake_rgb','transmittance' not in npr['results'][0])
    links.new(trans.outputs[0],ev_out.inputs['Surface']); recovery=capture('recovery_after_unavailable')
    check('gpu_resources_reusable',near(recovery['results'][0].get('transmittance'),(.2,.3,.4)))
    check('no_engine_switch',scene.render.engine==baseline_settings['engine'])
    check('no_resolution_reduction',(scene.render.resolution_x,scene.render.resolution_y)==baseline_settings['resolution'])
    check('both_source_outputs_preserved',tuple(n.target for n in nodes if n.type=='OUTPUT_MATERIAL')==baseline_settings['outputs'])
    report['status']='PASS_NATIVE_EEVEE_GPU_LOCAL_SUBCHECKS_NOT_P1_COMPLETE'
except Exception:
    report['status']='FAILED'; report['traceback']=traceback.format_exc(); raise
finally:
    report['pass_count']=sum(c['passed'] for c in report['checks'])
    (root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('BLENDERPP_NATIVE_EEVEE_QUERY_RESULT',report['status'],report['pass_count'])
