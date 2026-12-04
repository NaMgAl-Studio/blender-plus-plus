"""Discrete native backend/time dispatch checks, not motion-blurred mixed image acceptance."""
import argparse,datetime,hashlib,json,math,sys,traceback,uuid
from pathlib import Path
import bpy
from bpy_extras.anim_utils import action_get_channelbag_for_slot
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True)
g.add_argument('--out');g.add_argument('--out-root');a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
report={'status':'RUNNING','scope':'Native discrete material backend at actual evaluated subframes; NOT common shutter image acceptance',
'binary':bpy.app.binary_path,'binary_sha256':hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),'checks':[],'captures':[]}
received=[]
def check(name,v):
    report['checks'].append({'name':name,'passed':bool(v)})
    if not v:raise AssertionError(name)
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_BACKEND_TIME';bl_label='Blender++ native keyframe sample, no image'
    def render(self,depsgraph):received.append(json.loads(depsgraph.debug_hybrid_snapshot()))
def capture(label,t,expected):
    frame=math.floor(t);bpy.context.scene.frame_set(frame,subframe=t-frame);n=len(received)
    check(label+'_registered_engine_before_render',bpy.context.scene.render.engine==Capture.bl_idname)
    operation=bpy.ops.render.render()
    print("BACKEND_CAPTURE_DIAGNOSTIC", label, t, bpy.context.scene.render.engine, operation, len(received)-n)
    check(label+'_callback',len(received)==n+1);d=received[-1]
    check(label+'_render_snapshot',d['ok'] and d['mode']=='RENDER')
    check(label+'_real_time',abs(d['time']-t)<=1e-5)
    check(label+'_discrete_backend',len(d['materials'])==1 and d['materials'][0]['backend']==expected)
    (root/(label+'.json')).write_text(json.dumps(d,indent=2),encoding='utf-8');report['captures'].append({'name':label,'path':str(root/(label+'.json'))})
try:
    bpy.ops.wm.read_factory_settings(use_empty=True);bpy.utils.register_class(Capture)
    scene=bpy.context.scene;scene.render.engine=Capture.bl_idname;scene.render.resolution_x=scene.render.resolution_y=16
    camera=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));scene.collection.objects.link(camera);camera.location.z=5;scene.camera=camera
    bpy.ops.mesh.primitive_plane_add();mat=bpy.data.materials.new('AnimatedBackend');bpy.context.object.data.materials.append(mat)
    mat.node_tree.nodes.clear()
    for target in ('EEVEE','CYCLES'):
        o=mat.node_tree.nodes.new('ShaderNodeOutputMaterial');o.target=target;e=mat.node_tree.nodes.new('ShaderNodeEmission');mat.node_tree.links.new(e.outputs[0],o.inputs['Surface'])
    check('rna_animatable',mat.bl_rna.properties['hybrid_backend'].is_animatable)
    for t,v in ((1,'EEVEE'),(24,'CYCLES'),(48,'EEVEE')):
        mat.hybrid_backend=v;check('insert_'+str(t),mat.keyframe_insert(data_path='hybrid_backend',frame=t))
    bag=action_get_channelbag_for_slot(mat.animation_data.action,mat.animation_data.action_slot)
    curve=bag.fcurves.find('hybrid_backend');check('backend_curve_exists',curve is not None)
    cases=((0,1),(1,1),(23.999,1),(24,2),(24.001,2),(47.999,2),(48,1),(49,1))
    for interpolation in ('CONSTANT','LINEAR','BEZIER'):
        for key in curve.keyframe_points:key.interpolation=interpolation
        for i,(t,v) in enumerate(cases):capture(interpolation+'_'+str(i),t,v)
    bpy.ops.wm.save_as_mainfile(filepath=str(root/'backend-animation.blend'))
    bpy.ops.wm.open_mainfile(filepath=str(root/'backend-animation.blend'))
    for i,(t,v) in enumerate(reversed(cases)):capture('reopened_reverse_'+str(i),t,v)
    check('engine_not_switched',bpy.context.scene.render.engine==Capture.bl_idname)
    report['status']='PASS_NATIVE_BACKEND_KEYFRAME_SUBCHECKS_NOT_SHUTTER_ACCEPTANCE'
except Exception:
    report['status']='FAILED';report['traceback']=traceback.format_exc();raise
finally:
    report['pass_count']=sum(c['passed'] for c in report['checks']);(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('BLENDERPP_BACKEND_KEYFRAME_RESULT',report['status'],report['pass_count'])
