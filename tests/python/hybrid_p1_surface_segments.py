"""Native EV GPU/CY CPU transparent surface segments, not receiver lighting or P1 completion."""
import argparse, datetime, hashlib, json, sys, traceback, uuid
from pathlib import Path
import bpy, _cycles

p=argparse.ArgumentParser(); g=p.add_mutually_exclusive_group(required=True)
g.add_argument('--out'); g.add_argument('--out-root')
a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8])
root.mkdir(parents=True,exist_ok=False)
report={'status':'RUNNING','scope':'Native enhanced-RGB transparent surface segments only; NOT four-way receiver images, media, secondary Beauty or P1 completion',
        'binary':bpy.app.binary_path,'binary_sha256':hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),
        'checks':[],'captures':[]}
rays=[]; received=[]; requester=2; use_ev=True; full=True
def check(name,value):
    report['checks'].append({'name':name,'passed':bool(value)})
    if not value: raise AssertionError(name)
def near(v,e): return v is not None and len(v)==len(e) and all(abs(a-b)<=2e-6 for a,b in zip(v,e))
def ray(x=.17,y=.23):
    return (float(x),float(y),3.,0.,0.,-1.,0.,10.,.5,0.,0.,11,3,0,0,0,0,0)
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_SURFACE_SEGMENTS'; bl_label='Blender++ real surface segment, no image'; bl_use_shading_nodes=True
    def render(self,depsgraph):
        try:
            received.append({'mode':depsgraph.mode,'results':_cycles.debug_hybrid_surface_probe(
                self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),depsgraph.as_pointer(),rays,requester,use_ev,full)})
        except Exception as e: received.append({'error':str(e),'traceback':traceback.format_exc()})
def capture(name,requests=None,error=None):
    rays[:]=requests or [ray()]; n=len(received); bpy.ops.render.render()
    check(name+'_callback',len(received)==n+1); data=received[-1]
    (root/(name+'.json')).write_text(json.dumps(data,indent=2),encoding='utf-8')
    report['captures'].append({'name':name,'path':str(root/(name+'.json'))})
    if error: check(name+'_expected_error',error in data.get('error','')); return data
    check(name+'_no_error','error' not in data); check(name+'_render_graph',data['mode']=='RENDER')
    check(name+'_count',len(data['results'])==len(rays)); return data['results']
def material(name,color):
    m=bpy.data.materials.new(name); m.hybrid_backend='EEVEE'; m.use_transparent_shadow=True
    m.node_tree.nodes.clear(); shaders={}
    for backend in ('EEVEE','CYCLES'):
        out=m.node_tree.nodes.new('ShaderNodeOutputMaterial'); out.target=backend
        t=m.node_tree.nodes.new('ShaderNodeBsdfTransparent'); t.inputs['Color'].default_value=(*color,1)
        m.node_tree.links.new(t.outputs[0],out.inputs['Surface']); shaders[backend]=(t,out)
    return m,shaders
try:
    bpy.ops.wm.read_factory_settings(use_empty=True); bpy.utils.register_class(Capture)
    scene=bpy.context.scene; scene.render.engine=Capture.bl_idname; scene.render.resolution_x=scene.render.resolution_y=16
    scene.render.resolution_percentage=100; scene.cycles.device='CPU'; scene.cycles.samples=64
    scene.cycles.use_denoising=False; scene.cycles.use_adaptive_sampling=False; scene.cycles.transparent_max_bounces=16
    cam=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera')); scene.collection.objects.link(cam); cam.location.z=5; scene.camera=cam
    planes=[]; mats=[]; graphs=[]
    for i,color in enumerate(((.2,.5,.8),(.5,.25,1.))):
        bpy.ops.mesh.primitive_plane_add(size=4); plane=bpy.context.object; plane.location.z=1-i
        m,graph=material('Layer'+str(i),color); plane.data.materials.append(m); planes.append(plane); mats.append(m); graphs.append(graph)
    settings=(scene.render.engine,scene.cycles.samples,scene.cycles.transparent_max_bounces)
    for left,right in (('EEVEE','EEVEE'),('EEVEE','CYCLES'),('CYCLES','EEVEE'),('CYCLES','CYCLES')):
        mats[0].hybrid_backend=left; mats[1].hybrid_backend=right
        for receiver in (1,2):
            requester=receiver; name=left+'_'+right+'_requester'+str(receiver)
            data=capture(name,[ray(),ray(x=20)])
            result=data[0]; check(name+'_segment_complete',result['status']=='CompleteSurfaceShadowSegment')
            check(name+'_analytic_rgb',near(result['transmittance'],(.1,.125,.8)))
            steps=result['segment_steps']; check(name+'_exactly_two_events',len(steps)==2)
            check(name+'_real_order_and_distances',all(abs(s['distance']-d)<=1e-6 for s,d in zip(steps,(2,3))))
            check(name+'_actual_shader_executors',[s['actual_executor'] for s in steps]==['EvaluatedEeveeGPU' if b=='EEVEE' else 'EvaluatedCycles' for b in (left,right)])
            check(name+'_material_ids',[s['material_id'] for s in steps]==[m.session_uid for m in mats])
            check(name+'_no_legacy_filter_claim',result['segment_policy']=='ENHANCED_RGB_LOCAL_SURFACE_SEGMENT_NOT_LEGACY_EV_FILTER')
            check(name+'_clear_segment',data[1]['status']=='CompleteSurfaceShadowSegment' and near(data[1]['transmittance'],(1,1,1)) and not data[1]['segment_steps'])
    mats[0].hybrid_backend='EEVEE'; mats[1].hybrid_backend='CYCLES'; requester=2
    first_graph=graphs[0]['EEVEE']; coord=mats[0].node_tree.nodes.new('ShaderNodeTexCoord')
    mats[0].node_tree.links.new(coord.outputs['UV'],first_graph[0].inputs['Color'])
    textured=capture('uv_driven_mixed_segment',[ray(x=-1,y=-.5),ray(x=1,y=.5)])
    check('uv_segment_left',near(textured[0]['transmittance'],(.125,.09375,0)))
    check('uv_segment_right',near(textured[1]['transmittance'],(.375,.15625,0)))
    mats[0].node_tree.links.remove(first_graph[0].inputs['Color'].links[0])
    mats[0].use_transparent_shadow=False; opaque=capture('native_shadow_flag_opaque')[0]
    check('native_shadow_flag_preserved',opaque['status']=='CompleteSurfaceShadowSegment' and near(opaque['transmittance'],(0,0,0)))
    check('opaque_stops_segment',len(opaque['segment_steps'])==1)
    mats[0].use_transparent_shadow=True
    # Explicit missing EV route cannot substitute a CY graph from the same material.
    use_ev=False; missing=capture('ev_route_unavailable')[0]
    check('no_implicit_ev_substitution',missing['status']=='EeveeAdapterUnavailable' and missing['transmittance'] is None)
    use_ev=True
    # The ordinary local probe remains independently usable in the same process.
    full=False; local=capture('local_ev_route')[0]
    check('actual_local_ev',local['status']=='EvaluatedEeveeGPU' and near(local['transmittance'],(.2,.5,.8)))
    full=True; recovered=capture('segment_recovery')[0]
    check('segment_resources_reusable',recovered['status']=='CompleteSurfaceShadowSegment' and near(recovered['transmittance'],(.1,.125,.8)))
    # Full native/common instance mapping must also survive a mirrored dupli.
    collection=bpy.data.collections.new('SegmentInstances'); scene.collection.children.link(collection)
    for plane in planes:
        for old_collection in list(plane.users_collection): old_collection.objects.unlink(plane)
        collection.objects.link(plane)
    instance=bpy.data.objects.new('MirroredSegmentInstance',None);scene.collection.objects.link(instance)
    instance.instance_type='COLLECTION';instance.instance_collection=collection
    instance.location.x=8;instance.scale=(-1,1.5,1)
    duplicate=capture('mirrored_instance_segment',[ray(x=8.17)])[0]
    check('mirrored_native_common_mapping',duplicate['status']=='CompleteSurfaceShadowSegment' and near(duplicate['transmittance'],(.1,.125,.8)))
    check('mirrored_not_source_identity',duplicate['segment_steps'][0]['instance_id']!=recovered['segment_steps'][0]['instance_id'])
    check('mirrored_material_identity',[step['material_id'] for step in duplicate['segment_steps']]==[m.session_uid for m in mats])
    bpy.data.objects.remove(instance,do_unlink=True)
    planes[1].location.z=1.0
    coincident=capture('coincident_not_silently_omitted')[0]
    check('coincident_explicit_unavailable',coincident['status'] in ('CoincidentSurfaceEventsUnavailable','CommonPrimitiveIdentityMismatch') and coincident['transmittance'] is None)
    planes[1].location.z=.9999
    close=capture('nearby_surface_events')[0]
    check('nearby_both_native_events',close['status']=='CompleteSurfaceShadowSegment' and len(close['segment_steps'])==2 and near(close['transmittance'],(.1,.125,.8)))
    planes[1].location.z=0
    check('engine_and_quality_settings_unchanged',(scene.render.engine,scene.cycles.samples,scene.cycles.transparent_max_bounces)==settings)
    report['status']='PASS_NATIVE_MIXED_SURFACE_SEGMENT_SUBCHECKS_NOT_P1_COMPLETE'
except Exception:
    report['status']='FAILED'; report['traceback']=traceback.format_exc(); raise
finally:
    report['pass_count']=sum(c['passed'] for c in report['checks']); (root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('BLENDERPP_SURFACE_SEGMENTS_RESULT',report['status'],report['pass_count'])
