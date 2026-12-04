"""All64 real SUN paths require CY-only bounds without compiling CY as EV.
Both separate and same-mesh slots, both backend orders. Analytic RGB planes.
Not dual180/formalquality/fullP1. Original4-raycast regression is also retained.
"""
import argparse,datetime,hashlib,importlib.util,json,math,sys,traceback,uuid
from pathlib import Path
import bpy,_cycles
from mathutils import Matrix
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root');a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
def module(name,file):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).with_name(file));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
shadow=module('native_sun_bound_inputs','hybrid_p1_shadow_fixture.py');fixture=module('native_sun_receiver_inputs','hybrid_p1_lighting_fixture.py');received=[]
r=dict(status='RUNNING',scope='Original native SUN all64 complete EV/CY clip interval real bounds only; NOT dual180/fullP1',binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),checks=[],captures=[])
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_NATIVE_CY_BOUNDS';bl_label='Real CY bounds native SUN';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(dict(mode=dg.mode,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,7,i) for i in range(64)],0,2,1)))
        except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def check(n,v):
    r['checks'].append(dict(name=n,passed=bool(v)))
    if not v:raise AssertionError(n)
def near(x,y):return len(x)==len(y) and all(math.isfinite(v) and abs(v-w)<=3e-6 for v,w in zip(x,y))
try:
    bpy.utils.register_class(Capture)
    for same in (False,True):
        for order in (('EEVEE','CYCLES'),('CYCLES','EEVEE')):
            tag=('same_mesh' if same else 'separate')+'_upper_'+order[1];s,mats=shadow.build('TWO_RGB','SUN',order,True,11,64);s.eevee.taa_render_samples=64;s.eevee.shadow_ray_count=4;s.eevee.shadow_step_count=16;s.eevee.clamp_surface_direct=s.eevee.clamp_surface_indirect=0;s.eevee.direct_light_intensity=s.eevee.indirect_light_intensity=1
            rec=bpy.data.objects['Receiver'];rec.data.materials.clear();rm=fixture.material('OriginalNativeBoundsNPR','NPR');rm.hybrid_node_semantics='ENHANCED';rec.data.materials.append(rm)
            if same:
                lower=bpy.data.objects['Blocker0'];upper=bpy.data.objects['Blocker1'];verts=[tuple(ob.matrix_world@v.co) for ob in (lower,upper) for v in ob.data.vertices]
                # Preserve original evaluated mesh face-corner order. Blender's
                # primitive plane vertex storage is NOT a cyclic polygon order.
                # Assuming0123 makes a self-crossing bow-tie with two layers of
                # real triangles, which is not the independent one-plane input.
                faces=[tuple(poly.vertices) for poly in lower.data.polygons]+[tuple(4+v for v in poly.vertices) for poly in upper.data.polygons]
                check(tag+'_original_face_corner_topology_copied_not_reinvented',len(faces)==2 and all(len(face)==4 and len(set(face))==4 for face in faces))
                mesh=bpy.data.meshes.new('RealTwoDepthNativeSlots');mesh.from_pydata(verts,[],faces);mesh.materials.append(mats[0]);mesh.materials.append(mats[1]);mesh.polygons[1].material_index=1;mesh.update();check(tag+'_same_original_polygon_order_after_merge',[tuple(poly.vertices) for poly in mesh.polygons]==faces);lower.data=mesh;lower.matrix_world=Matrix.Identity(4);bpy.data.objects.remove(upper,do_unlink=True)
            s.render.engine=Capture.bl_idname;n=len(received);bpy.ops.render.render();check(tag+'_one_actual_RENDER',len(received)==n+1);d=received[-1];out=root/(tag+'.json');out.write_text(json.dumps(d,indent=2),encoding='utf-8');r['captures'].append(dict(path=str(out),sha256=hashlib.sha256(out.read_bytes()).hexdigest()));check(tag+'_all64_native_paths_not_subset','error' not in d and d['mode']=='RENDER' and len(d['results'])==64 and all(q['status']=='CompleteNativePath' for q in d['results']))
            positive=0;executors=set()
            for i,q in enumerate(d['results']):
                events=[e for e in q['events'] if e['backend']==1 and not e['shadow_event']];check(tag+str(i)+'_original_receiver_and_same_parent',len(events)==1 and events[0]['native_state_untouched'] and events[0]['resumed_once']);e=events[0];check(tag+str(i)+'_CY_excluded_but_original_bounds_synced',e['native_slot_filter_active'] and e['native_ev_slot_syncs']>=2 and e['native_cy_slot_exclusions']>=1 and e['native_cy_bound_syncs']==(0 if same else 1))
                for j,ray in enumerate(e['joint_samples']):
                    visibility=[1.,1.,1.];predicted=set();o,di=ray['origin'],ray['direction']
                    if ray['native_light_color_magnitude']!=0 and di[2]!=0:
                        for z,color,backend in ((1.5,shadow.COLORS[0],order[0]),(2.5,shadow.COLORS[1],order[1])):
                            t=(z-o[2])/di[2]
                            if 0<=t<=1 and all(abs(o[c]+t*di[c])<=.5 for c in (0,1)):
                                visibility=[v*c for v,c in zip(visibility,color)];predicted.add(1 if backend=='EEVEE' else 2)
                        if predicted=={1,2}:positive+=1
                    check(tag+str(i)+'_sample'+str(j)+'_independent_full_RGB_interval',near(ray['joint_visibility'],visibility));executors.update(predicted)
            check(tag+'_farther_native_CY_or_EV_not_clipped_away',positive>0 and executors=={1,2})
            check(tag+'_settings_and_both_original_backend_graphs_unchanged',s.cycles.samples==s.eevee.taa_render_samples==64 and s.eevee.shadow_ray_count==4 and s.eevee.shadow_step_count==16 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==128 and s.render.resolution_x==s.render.resolution_y==16 and [m.hybrid_backend for m in mats]==list(order))
    r['status']='PASS_NATIVE_CY_BOUNDS_FULL64_SUN_MIXED_SLOTS_NOT_FULL_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    r['script_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();r['pass_count']=sum(q['passed'] for q in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
    if Capture.is_registered:bpy.utils.unregister_class(Capture)
print('BLENDERPP_NATIVE_CY_BOUNDS',r['status'],r['pass_count'])
