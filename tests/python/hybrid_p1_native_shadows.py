"""Native CY receiver/light samples + real EV/CY shadow graph subchecks.
This is not the full dual-policy/EV receiver/hair/media/180-image acceptance."""
import argparse,datetime,hashlib,importlib.util,json,sys,traceback,uuid
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root');p.add_argument('--references',required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
fixture=Path(__file__).with_name('hybrid_p1_shadow_fixture.py');spec=importlib.util.spec_from_file_location('shadow_inputs',fixture)
f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
report={'status':'RUNNING','scope':'Native CY receiver + canonical CY point/area/sun light samples, original EV/CY shadow graphs, native same Film only; not full P1',
'binary':bpy.app.binary_path,'binary_sha256':hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),'checks':[],'captures':[]}
requests=[];received=[];owner=2
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_TEST_NATIVE_SHADOW';bl_label='Real native light samples';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append({'mode':dg.mode,'results':_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),requests,0,owner)})
        except Exception as e:received.append({'error':str(e),'traceback':traceback.format_exc()})
def check(name,v):
    report['checks'].append({'name':name,'passed':bool(v)})
    if not v:raise AssertionError(name)
def near(v,e,tol=3e-5):return len(v)==len(e) and all(abs(x-y)<=tol*max(1,abs(y)) for x,y in zip(v,e))
def run(name):
    n=len(received);bpy.ops.render.render();check(name+'_callback',len(received)==n+1);data=received[-1]
    (root/(name+'.json')).write_text(json.dumps(data,indent=2),encoding='utf-8');report['captures'].append(str(root/(name+'.json')))
    check(name+'_no_error','error' not in data);check(name+'_all_native_paths_complete',all(r['status']=='CompleteNativePath' for r in data['results']))
    return data['results']
try:
    bpy.utils.register_class(Capture)
    for light in ('POINT','AREA','SUN'):
      for case in ('CLEAR','OPAQUE','TWO_RGB','COINCIDENT','UV','OVERFLOW_COLOCATED'):
        ref_path=Path(a.references)/(light+'_'+case)/'reference.json';ref=json.loads(ref_path.read_text(encoding='utf-8'))
        check(light+'_'+case+'_original_reference',ref['status']=='PASS_ORIGINAL_CYCLES_SHADOW_REFERENCE' and ref['candidate_used_for_reference'] is False and ref['binary_sha256']!=report['binary_sha256'])
        check(light+'_'+case+'_frozen_inputs',hashlib.sha256(fixture.read_bytes()).hexdigest()==ref['fixture_generator_sha256'])
        for backends in (('EEVEE','CYCLES'),('CYCLES','EEVEE')):
          scene,mats=f.build(case,light,backends,True,ref['seed'],ref['samples']);scene.render.engine=Capture.bl_idname
          settings=(scene.cycles.samples,scene.cycles.max_bounces,scene.cycles.transparent_max_bounces,scene.render.resolution_percentage)
          requests[:]=[(x,y,s) for x,y in f.PIXELS for s in range(ref['samples'])]
          name=light+'_'+case+'_'+'_'.join(backends);data=run(name)
          all_events=[e for r in data for e in r['events'] if e.get('shadow_event')]
          for i,pixel in enumerate(ref['pixels']):
            samples=data[i*ref['samples']:(i+1)*ref['samples']]
            mean=tuple(sum(r['combined'][c] for r in samples)/ref['samples'] for c in range(4))
            check(name+'_original_reference_pixel'+str(i),near(mean,pixel['rgba']))
          if case in ('TWO_RGB','COINCIDENT','UV','OVERFLOW_COLOCATED'):
            ev=[e for e in all_events if e['backend']==1];cy=[e for e in all_events if e['backend']==2]
            if any(m.hybrid_backend=='EEVEE' for m in mats):
              check(name+'_true_ev_shadow_shader',bool(ev) and all(e['status']=='EeveeGPUShadowResponseToNativeLightSample' and e['resumed_once'] and e['native_state_untouched'] and e['light_sample_id'] for e in ev))
            else:check(name+'_no_ev_material_no_fabricated_ev_event',not ev)
            if any(m.hybrid_backend=='CYCLES' for m in mats):
              check(name+'_true_cy_shadow_shader',bool(cy) and all(e['status']=='ExecutedNativeCyclesShadowShader' for e in cy))
            else:check(name+'_no_cy_material_no_fabricated_cy_event',not cy)
          if case=='OVERFLOW_COLOCATED':
            grouped={}
            for e in all_events:grouped.setdefault(e['light_sample_id'],[]).append(e)
            counts=[len(v) for v in grouped.values()]
            check(name+'_all_70_coplanar_events_not_buffer_limit',70 in counts)
            check(name+'_no_duplicate_identity',all(len(v)==len({(e['instance_id'],e['primitive_id']) for e in v}) for v in grouped.values()))
          check(name+'_settings_unchanged',settings==(scene.cycles.samples,scene.cycles.max_bounces,scene.cycles.transparent_max_bounces,scene.render.resolution_percentage))
    report['status']='PASS_NATIVE_LIGHT_SHADOW_SUBCHECKS_NOT_FULL_P1'
except Exception:
    report['status']='FAILED';report['traceback']=traceback.format_exc();raise
finally:
    report['pass_count']=sum(c['passed'] for c in report['checks']);(root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('BLENDERPP_NATIVE_SHADOW_RESULT',report['status'],report['pass_count'])
