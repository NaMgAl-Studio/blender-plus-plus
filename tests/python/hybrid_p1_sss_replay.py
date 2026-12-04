"""Actual GPU replay of every independently captured original native SSS sample.
This checks original16 kernel/neighbourhood/full32 scratch, NOT CY parent paths
or the complete SSS32x48/formal quality/P1 acceptance.
"""
import argparse,datetime,hashlib,json,math,sys,traceback,uuid
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root');p.add_argument('--reference',required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
ref=json.loads(Path(a.reference).read_text(encoding='utf-8'))
r=dict(status='RUNNING',scope='Original native SSS GBuffer/irradiance/sample16 full32 GPU replay only; NOT actual CY parent/fullP1',binary_sha256=sha(bpy.app.binary_path),reference=str(Path(a.reference).resolve()),reference_sha256=sha(a.reference),checks=[],captures=[])
received=[];pending=[]
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_SSS_GPU_REPLAY';bl_label='Actual native SSS32 replay';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(dict(mode=dg.mode,results=[_cycles.debug_hybrid_subsurface_replay(dg.as_pointer(),str(q)) for q in pending]))
        except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def check(n,v):
    r['checks'].append(dict(name=n,passed=bool(v)))
    if not v:raise AssertionError(n)
def capture(tag,paths):
    pending[:]=paths;n=len(received);bpy.ops.render.render();check(tag+'_one_actual_render',len(received)==n+1);d=received[-1];file=root/(tag+'.json');file.write_text(json.dumps(d,indent=2),encoding='utf-8');r['captures'].append(dict(path=str(file),sha256=sha(file)));check(tag+'_all_original_requests_returned','error' not in d and d['mode']=='RENDER' and len(d['results'])==len(paths));return d['results']
try:
    check('reference_independent_and_all_original64_complete',ref['status']=='CAPTURED_ORIGINAL_SSS_NATIVE64_WITH_UNCHANGED_FILM_NOT_P1' and ref['candidate_used_for_reference'] is False and all(q['passed'] is True for q in ref['checks']))
    check('reference_binary_different_and_unchanged',ref['binary_sha256']!=r['binary_sha256'] and sha(ref['binary'])==ref['binary_sha256'])
    check('reference_isolated_original_build_frozen',sha(ref['build_record'])==ref['build_record_sha256'])
    bpy.utils.register_class(Capture)
    for case in ref['cases']:
        name=case['name'];check(name+'_original_blend_frozen',sha(case['blend'])==case['blend_sha256']);bpy.ops.wm.open_mainfile(filepath=case['blend']);s=bpy.context.scene;s.render.engine=Capture.bl_idname
        native=next(q for q in case['captures'] if q['mode']=='on')['native_samples'];check(name+'_all64_not_subset_or_duplicates',len(native)==64 and [q['sample'] for q in native]==list(range(64)))
        paths=[]
        for row in native:
            mf=Path(row['metadata']).resolve();check(name+'_sample'+str(row['sample'])+'_frozen_metadata',sha(mf)==row['metadata_sha256'])
            for f in row['files']:check(name+'_sample'+str(row['sample'])+'_'+Path(f['path']).name+'_frozen_input',sha(f['path'])==f['sha256'] and Path(f['path']).stat().st_size==f['bytes'])
            paths.append(mf)
        for i,v in enumerate(capture(name,paths)):
            check(name+'_sample'+str(i)+'_actual_original16_and_full32_neighbourhood',v['status']=='CompleteOriginalNativeSubsurfaceReplayNotP1' and v['width']==v['height']==16 and v['sample_len']==16 and v['object_id_bits']==32 and v['use_split_radiance']==(name=='split_radiance'))
            m=json.loads(paths[i].read_text());check(name+'_sample'+str(i)+'_every_original_element_bitwise_equal',v['direct_compared']==256 and v['direct_mismatches']==0 and v['indirect_compared']==m['indirect_extent'][0]*m['indirect_extent'][1]*3 and v['indirect_mismatches']==0)
        check(name+'_original_settings_retained',s.cycles.samples==s.eevee.taa_render_samples==64 and s.render.resolution_x==s.render.resolution_y==16 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16)
    # Exact negative inputs are separate from material support. No default0 success.
    invalid=root/'invalid_meta.json';invalid.write_text('{}',encoding='utf-8')
    v=capture('invalid_metadata',[invalid])[0];check('missing_metadata_fields_explicit_not_black',v['status']=='HybridSubsurfaceReplayInvalidOriginalMetadata' and v['direct_compared']==0)
    v=capture('missing_original_buffer',[root/'missing_meta.json'])[0];check('missing_file_explicit_not_black',v['status']=='HybridSubsurfaceReplayMetadataUnavailable' and v['direct_compared']==0)
    row=ref['cases'][-1]['captures'][-1]['native_samples'][0];v=capture('recovery_after_rejections',[Path(row['metadata'])])[0];check('native_GPU_resources_reusable_after_rejections',v['status']=='CompleteOriginalNativeSubsurfaceReplayNotP1' and v['direct_mismatches']==v['indirect_mismatches']==0)
    r['status']='PASS_ORIGINAL_NATIVE_SSS_ALL64_FULL32_KERNEL_REPLAY_NOT_CY_PARENT_OR_FULL_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    r['script_sha256']=sha(__file__);r['pass_count']=sum(c['passed'] for c in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
    if Capture.is_registered:bpy.utils.unregister_class(Capture)
print('BLENDERPP_SSS_NATIVE_REPLAY',r['status'],r['pass_count'])
