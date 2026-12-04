"""Actual Blender/RNA canonical fixture checks, CPU DATA ONLY, NO RENDER.
Does not count as T03/T04 rendering or formal ALL; no native path labels forged.
"""
import argparse,datetime,hashlib,importlib.util,json,math,sys,traceback,uuid
from pathlib import Path
import bpy
from mathutils import Vector
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out',type=Path);g.add_argument('--out-root',type=Path);a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=a.out.resolve() if a.out else a.out_root.resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
T=Path(__file__).parent
spec=importlib.util.spec_from_file_location('actual_catalog',T/'hybrid_p1_interactions.py');catalog=importlib.util.module_from_spec(spec);spec.loader.exec_module(catalog);f=catalog.builder_module()
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
r=dict(status='RUNNING',p1_complete=False,formal_quality_accepted=False,renderer_called=False,scope='Actual512/five-seed-domain/double-sample RNA and geometry fixture audit ONLY,not any render/BSDF execution/180 images/32x48/P1 acceptance.',binary=bpy.app.binary_path,binary_sha256=sha(bpy.app.binary_path),fixture_sha256=sha(f.__file__),catalog_sha256=sha(catalog.__file__),audit_script_sha256=sha(__file__),checks=[],fixtures=[],started_at=datetime.datetime.now().astimezone().isoformat())
def check(n,v):
 r['checks'].append(dict(name=n,passed=bool(v)))
 if not v:raise AssertionError(n)
def intersect(origin,direction,point,normal):
 denominator=direction.dot(normal)
 if abs(denominator)<1e-9:raise ValueError('Declared geometric path parallel')
 t=(point-origin).dot(normal)/denominator
 if t<=0:raise ValueError('Declared geometric path behind ray')
 return origin+t*direction
def plane_geometry(ob):
 # Inspect the actual transformed mesh, never assume object origin is a face.
 verts=[ob.matrix_world@v.co for v in ob.data.vertices]
 return verts[0],(verts[1]-verts[0]).cross(verts[2]-verts[0]).normalized()
def geometric_route(scene,c):
 # Geometric input possibility only, NOT real integrator/BSDF evidence.
 origin=Vector(scene.camera.location);direction=Vector((0,0,-1))
 if c['path']=='MIRROR':
  ob=scene.objects['P1ActualMirror'];point,normal=plane_geometry(ob);origin=intersect(origin,direction,point,normal);direction=(direction-2*direction.dot(normal)*normal).normalized()
 else:
  for z in (2.,1.):
   ob=scene.objects['P1ActualGlass'+str(z)];point,normal=plane_geometry(ob);origin=intersect(origin,direction,point,normal);cosine=-normal.dot(direction);eta=1./1.45;k=1-eta*eta*(1-cosine*cosine)
   if k<0:raise ValueError('Declared geometric route TIR')
   direction=(eta*direction+(eta*cosine-math.sqrt(k))*normal).normalized()
 target=scene.objects['P1SecondaryTarget'];verts=[target.matrix_world@v.co for v in target.data.vertices];normal=(verts[1]-verts[0]).cross(verts[2]-verts[0]).normalized();hit=intersect(origin,direction,verts[0],normal);local=target.matrix_world.inverted()@hit
 low=[min(v.co[i] for v in target.data.vertices) for i in range(3)];high=[max(v.co[i] for v in target.data.vertices) for i in range(3)];inside=all(low[i]-1e-4<=local[i]<=high[i]+1e-4 for i in range(3))
 return dict(input_geometric_route_possible=inside,intersection=list(hit),actual_native_BSDF_path_verified=False)
try:
 check('actual_candidate_native_RNA_for_input_audit','hybrid_backend' in bpy.types.Material.bl_rna.properties)
 kinds=('opaque','alpha_hole','two_transparent','colored_transparent','hair','true_displacement','osl','medium')
 for kind in kinds:
  case=next(c for c in catalog.catalog()['cases'] if c['coordinates'].get('domain')=='shadow' and c['coordinates']['material']==kind and c['coordinates']['occluder']==('CY' if kind=='osl' else 'EV') and c['coordinates']['receiver']=='CY' and c['coordinates']['light']=='POINT' and c['coordinates']['shadow_policy']=='SOURCE_COMPATIBLE')
  out=root/('shadow_'+kind);out.mkdir();scene=f.build(case,out,seed=0,samples=256,frame=1,hybrid=True);w=f.witness(scene,case);check(kind+'_actual512_256_no_render',w['settings']['resolution']==[512,512,100] and w['settings']['cycles_samples']==w['settings']['eevee_samples']==256 and w['renderer_called'] is False);check(kind+'_actual12_16_and_full_sub_limits',w['settings']['max_bounces']==12 and w['settings']['transparent_max_bounces']==16 and set(w['settings']['bounces'].values())=={12});check(kind+'_canonical_camera_and_floor',tuple(scene.camera.location)==(6.,-8.,6.) and scene.camera.data.lens==50 and scene.camera.data.sensor_width==36 and {tuple(v.co) for v in scene.objects['P1Receiver'].data.vertices}=={(-4.,-4.,0.),(4.,-4.,0.),(4.,4.,0.),(-4.,4.,0.)});check(kind+'_policy_record_not_fake_renderer_selection',scene['p1_shadow_policy_applied_to_renderer'] is False)
  if kind=='hair':
   hair=scene.objects['P1Occluder0'];check('real_HAIR_not_mesh_proxy_or_opaque_plate',len(hair.particle_systems)==1 and hair.particle_systems[0].settings.type=='HAIR' and hair.particle_systems[0].settings.count==128 and hair.particle_systems[0].settings.material==2 and hair.show_instancer_for_render is False and all(n.bl_idname=='ShaderNodeBsdfTransparent' for n in hair.data.materials[0].node_tree.nodes if n.bl_idname.startswith('ShaderNodeBsdf')))
  if kind=='true_displacement':check('real_shader_displacement_both_outputs_no_BUMP_substitute',bpy.data.materials['P1OccluderMaterial0'].displacement_method=='DISPLACEMENT' and all(n.inputs['Displacement'].is_linked for n in bpy.data.materials['P1OccluderMaterial0'].node_tree.nodes if n.bl_idname=='ShaderNodeOutputMaterial') and any(m.type=='SUBSURF' and m.render_levels==5 for m in scene.objects['P1Occluder0'].modifiers))
  if kind=='medium':
   import struct
   expected=tuple(struct.unpack('<f',struct.pack('<f',1-x))[0] for x in f.SIGMA);nodes=[n for n in bpy.data.materials['P1OccluderMaterial0'].node_tree.nodes if n.bl_idname=='ShaderNodeVolumeAbsorption'];check('actual_volume_sigma_one_minus_Color_not_wrong_absorption_color',len(nodes)==2 and all(tuple(n.inputs['Color'].default_value[:3])==expected and n.inputs['Density'].default_value==1 for n in nodes))
  if kind=='osl':check('actual_compiled_OSL_shadow_and_attribute_not_constant',len([n for n in bpy.data.materials['P1OccluderMaterial0'].node_tree.nodes if n.bl_idname=='ShaderNodeScript' and 'value' in n.outputs and 'gate' in n.outputs])==1 and 'raytype("shadow")' in (out/'p1_canonical_shadow.osl').read_text(encoding='utf8') and 'getattribute("geom:uv"' in (out/'p1_canonical_shadow.osl').read_text(encoding='utf8'))
  (out/'input-witness.json').write_text(json.dumps(w,indent=2),encoding='utf8');r['fixtures'].append(dict(id=case['id'],witness=str(out/'input-witness.json'),sha256=sha(out/'input-witness.json')))
 for index,case in enumerate(c for c in catalog.catalog()['cases'] if c['fixture_builder']=='secondary'):
  out=root/('secondary_%02d'%index);out.mkdir();scene=f.build(case,out,seed=17,samples=1024,frame=1,observer=0,hybrid=True);w=f.witness(scene,case);route=geometric_route(scene,case['coordinates']);check(case['id']+'_geometric_specular_route_NOT_execution_label',route['input_geometric_route_possible'] and route['actual_native_BSDF_path_verified'] is False);check(case['id']+'_actual_primary_frustum_visibility',w['secondary_target_wholly_offscreen']==(not case['coordinates']['visible']));check(case['id']+'_actual512_1024_fixed_RNA',w['settings']['resolution']==[512,512,100] and w['settings']['cycles_samples']==w['settings']['eevee_samples']==1024)
  if case['coordinates']['effect']=='SCREEN_RAYCAST':check(case['id']+'_explicit_effective_Direction_link',all(n.inputs['Direction'].is_linked for n in bpy.data.materials['P1SecondaryTarget'].node_tree.nodes if n.bl_idname=='ShaderNodeRaycast'))
  w['geometric_input_route_only']=route;(out/'input-witness.json').write_text(json.dumps(w,indent=2),encoding='utf8');r['fixtures'].append(dict(id=case['id'],witness=str(out/'input-witness.json'),sha256=sha(out/'input-witness.json')))
 check('all8_kinds_and32_secondary_actual_inputs',len(r['fixtures'])==40);check('input_generator_and_modules_unchanged',sha(f.__file__)==r['fixture_sha256'] and sha(catalog.__file__)==r['catalog_sha256']);r['status']='VERIFIED_ACTUAL40_CANONICAL_INPUTS_512_256_1024_GEOMETRY_RNA_ONLY_NOT_RENDER_ALL_OR_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:r.update(pass_count=sum(c['passed'] for c in r['checks']),finished_at=datetime.datetime.now().astimezone().isoformat());(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print(r['status'],r['pass_count'],flush=True)
