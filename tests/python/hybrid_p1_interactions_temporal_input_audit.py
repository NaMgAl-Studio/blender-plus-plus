"""All prescribed canonical frame/observer INPUTS, never render evidence.
8 shadow dynamics x48 plus32 secondary x48 x2 observers. Native BSDF, masks,
image quality/history/reset/shutter acceptance all remain unverified here.
"""
import argparse,datetime,hashlib,importlib.util,json,math,sys,traceback
from pathlib import Path
import bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view
p=argparse.ArgumentParser();p.add_argument('--out',required=True,type=Path);a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=a.out.resolve();root.mkdir(parents=True,exist_ok=False)
T=Path(__file__).parent
spec=importlib.util.spec_from_file_location('temporal_catalog',T/'hybrid_p1_interactions.py');catalog=importlib.util.module_from_spec(spec);spec.loader.exec_module(catalog);f=catalog.builder_module()
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
r=dict(status='RUNNING',p1_complete=False,formal_quality_accepted=False,renderer_called=False,actual_native_BSDF_path_verified=False,scope='INPUTS ONLY: actual8x48 shadow dynamics and32x48x2 secondary camera/scene/graph RNA. NOT render/path/GI/temporal-image/common-shutter/ALL/P1 acceptance.',binary=bpy.app.binary_path,binary_sha256=sha(bpy.app.binary_path),fixture_sha256=sha(f.__file__),catalog_sha256=sha(catalog.__file__),audit_script_sha256=sha(__file__),checks=[],cases=[],started_at=datetime.datetime.now().astimezone().isoformat())
def check(n,v):
 r['checks'].append(dict(name=n,passed=bool(v)))
 if not v:raise AssertionError(n)
def save():
 r['pass_count']=sum(c['passed'] for c in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8')
def intersect(origin,direction,point,normal):
 d=direction.dot(normal)
 if abs(d)<1e-9:raise ValueError('Input plane parallel')
 t=(point-origin).dot(normal)/d
 if t<=0:raise ValueError('Input plane behind')
 return origin+t*direction

def plane(ob):
 v=[ob.matrix_world@x.co for x in ob.data.vertices];return v[0],(v[1]-v[0]).cross(v[2]-v[0]).normalized()
def route(scene,c):
 origin=scene.camera.matrix_world.translation.copy();direction=(scene.camera.matrix_world.to_3x3()@Vector((0,0,-1))).normalized()
 if c['path']=='MIRROR':
  ob=scene.objects['P1ActualMirror'];point,normal=plane(ob);origin=intersect(origin,direction,point,normal);direction=(direction-2*direction.dot(normal)*normal).normalized()
 else:
  for z in (2.,1.):
   ob=scene.objects['P1ActualGlass'+str(z)];point,normal=plane(ob);origin=intersect(origin,direction,point,normal);cosine=-normal.dot(direction);eta=1./1.45;k=1-eta*eta*(1-cosine*cosine)
   if k<0:raise ValueError('Input route TIR')
   direction=(eta*direction+(eta*cosine-math.sqrt(k))*normal).normalized()
 target=scene.objects['P1SecondaryTarget'];point,normal=plane(target);hit=intersect(origin,direction,point,normal);local=target.matrix_world.inverted()@hit;low=[min(v.co[i] for v in target.data.vertices) for i in range(3)];high=[max(v.co[i] for v in target.data.vertices) for i in range(3)]
 return dict(possible=all(low[i]-1e-4<=local[i]<=high[i]+1e-4 for i in range(3)),hit=list(hit),actual_native_BSDF_path_verified=False)
def mesh_digest(scene):
 return sha_bytes(json.dumps([(o.name,[list(row) for row in o.matrix_world]) for o in scene.objects if o.type=='MESH'],sort_keys=True).encode())
def sha_bytes(b):return hashlib.sha256(b).hexdigest()
try:
 check('actual_native_candidate_RNA','hybrid_backend' in bpy.types.Material.bl_rna.properties)
 cases=[c for c in catalog.catalog()['cases'] if c['animated'] and c['fixture_implemented']]
 check('all8_dynamic_plus32_secondary_catalog',len(cases)==40)
 states=0
 for index,case in enumerate(cases):
  out=root/('case_%02d'%index);out.mkdir();rows=[];r['active']=case['id'];save()
  for observer in range(case['observers']):
   for frame in case['frames']:
    # Cover both RNA sample values and all5 permitted seeds, not claim any
    # corresponding samples were rendered or that EV has a public seed API.
    seed=catalog.SEEDS[(frame-1)%5];samples=catalog.SAMPLES[(frame-1)%2]
    scene=f.build(case,out,seed=seed,samples=samples,frame=frame,observer=observer,hybrid=True)
    check(case['id']+'_%d_%d_quality'%(observer,frame),scene.render.resolution_x==scene.render.resolution_y==512 and scene.render.resolution_percentage==100 and scene.cycles.samples==scene.eevee.taa_render_samples==samples and scene.cycles.seed==seed and scene.cycles.max_bounces==12 and scene.cycles.transparent_max_bounces==16)
    row=dict(frame=frame,observer=observer,seed=seed,samples=samples,actual_mesh_transform_sha256=mesh_digest(scene),actual_native_BSDF_path_verified=False)
    if case['fixture_builder']=='secondary':
     target=scene.objects['P1SecondaryTarget'];corners=[list(world_to_camera_view(scene,scene.camera,target.matrix_world@Vector(c))) for c in target.bound_box];off=any(all(p[a]<0 for p in corners) or all(p[a]>1 for p in corners) for a in (0,1));geometric=route(scene,case['coordinates']);check(case['id']+'_%d_%d_declared_visibility_and_possible_geometry_NOT_BSDF'%(observer,frame),off==(not case['coordinates']['visible']) and geometric['possible']);row.update(geometric_route_only=geometric,camera=list(scene.camera.location),lamp=list(scene.objects['P1CanonicalLight'].location),target_matrix=[list(x) for x in target.matrix_world],emission_strengths=[n.inputs['Strength'].default_value for n in target.data.materials[0].node_tree.nodes if n.bl_idname=='ShaderNodeEmission'])
    else:
     kind=case['coordinates']['material'];mat=bpy.data.materials['P1OccluderMaterial0'];ob=scene.objects['P1Occluder0']
     if kind=='hair':v=ob.particle_systems[0].settings.hair_length
     elif kind=='true_displacement':v=ob.location.z;check(case['id']+'_%d_true_displacement_not_BUMP'%frame,mat.displacement_method=='DISPLACEMENT' and all(n.inputs['Displacement'].is_linked for n in mat.node_tree.nodes if n.bl_idname=='ShaderNodeOutputMaterial'))
     elif kind=='colored_transparent':v=[list(n.inputs['Color'].default_value) for n in mat.node_tree.nodes if n.bl_idname=='ShaderNodeBsdfTransparent']
     else:v=[n.inputs['animation_phase'].default_value for n in mat.node_tree.nodes if n.bl_idname=='ShaderNodeScript'];check(case['id']+'_%d_actual_compiled_OSL_phase'%frame,bool(v))
     row['actual_dynamic_value']=v
    rows.append(row);states+=1
  if case['fixture_builder']=='shadow':check(case['id']+'_actual_nonconstant_dynamic_input',len({json.dumps(x['actual_dynamic_value']) for x in rows})>1)
  else:
   check(case['id']+'_actual_two_observers_and_all48',len(rows)==96 and {x['observer'] for x in rows}=={0,1} and all({x['frame'] for x in rows if x['observer']==o}==set(range(1,49)) for o in (0,1)))
   check(case['id']+'_lamp_camera_target_phases_real_changes',len({json.dumps(x['lamp']) for x in rows if x['frame']<=16})>1 and len({json.dumps(x['camera']) for x in rows if 17<=x['frame']<=32})>2 and len({json.dumps(x['target_matrix']) for x in rows if x['frame']>=33})>1)
  path=out/'actual-input-states.json';path.write_text(json.dumps(rows,indent=2),encoding='utf8');r['cases'].append(dict(id=case['id'],states=len(rows),path=str(path),sha256=sha(path)));print(index+1,case['id'],len(rows),flush=True);save()
 check('all3456_actual_inputs_no_missing_frame_observer',states==8*48+32*48*2==3456)
 check('frozen_fixture_and_catalog_unchanged',sha(f.__file__)==r['fixture_sha256'] and sha(catalog.__file__)==r['catalog_sha256'])
 r.update(status='VERIFIED_ACTUAL3456_FRAME_OBSERVER_INPUTS_ONLY_NOT_RENDER_TEMPORAL_BSDF_ALL_OR_P1',input_state_count=states)
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:r['finished_at']=datetime.datetime.now().astimezone().isoformat();save();print(r['status'],r['pass_count'],flush=True)
