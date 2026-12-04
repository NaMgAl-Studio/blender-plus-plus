"""Real scene -> native GBuffer/deferred/SSS16; no reference buffers uploaded.
Independent stock64 inputs/outputs are only read by Python AFTER generation.
Diagnostic16x16/64, not realCYparent/32x48/formalquality/fullP1.
"""
import argparse,datetime,hashlib,json,sys,traceback,uuid
from pathlib import Path
import bpy,_cycles,numpy as np
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root');p.add_argument('--reference',required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest();ref=json.loads(Path(a.reference).read_text(encoding='utf-8'));received=[];current={}
r=dict(status='RUNNING',scope='Real native scene/raster/deferred/SSS16 generation allEV only; NOT actualCYparent/fullP1',binary_sha256=sha(bpy.app.binary_path),reference=str(Path(a.reference).resolve()),reference_sha256=sha(a.reference),checks=[],captures=[],comparisons=[])
class Capture(bpy.types.RenderEngine):
    bl_idname='BLENDERPP_SSS_NATIVE_GENERATE';bl_label='Real native SSS neighbourhood';bl_use_shading_nodes=True
    def render(self,dg):
        try:received.append(dict(mode=dg.mode,result=_cycles.debug_hybrid_subsurface_generate(dg.as_pointer(),*current['extent'],current['view_matrix'],current['projection_matrix'],current['sample_count'],current['destination'])))
        except Exception as e:received.append(dict(error=str(e),traceback=traceback.format_exc()))
def check(name,value):
    r['checks'].append(dict(name=name,passed=bool(value)))
    if not value:raise AssertionError(name)
def capture(tag):
    n=len(received);bpy.ops.render.render();check(tag+'_one_actual_RENDER',len(received)==n+1);d=received[-1];f=root/(tag+'.json');f.write_text(json.dumps(d,indent=2),encoding='utf-8');r['captures'].append(dict(path=str(f),sha256=sha(f)));check(tag+'_no_exception_render_context','error' not in d and d['mode']=='RENDER');return d['result']
try:
    check('independent_original_reference_frozen_and_not_candidate',ref['status']=='CAPTURED_ORIGINAL_SSS_NATIVE64_WITH_UNCHANGED_FILM_NOT_P1' and not ref['candidate_used_for_reference'] and ref['binary_sha256']!=r['binary_sha256'] and sha(ref['binary'])==ref['binary_sha256'])
    bpy.utils.register_class(Capture)
    for case in ref['cases']:
        name=case['name'];check(name+'_original_scene_input_frozen',sha(case['blend'])==case['blend_sha256']);bpy.ops.wm.open_mainfile(filepath=case['blend']);s=bpy.context.scene
        # The source .blend has no fork DNA. Migration intentionally keeps its
        # backend UNASSIGNED; never infer shared-material intent from engine.
        # This independent fixture's frozen provenance explicitly declares all
        # graphs original EV. Bind that declared input in memory, not on disk.
        def graph_signature(m):
            def socket_value(socket):
                v=getattr(socket,'default_value',None)
                try:return tuple(v) if not isinstance(v,(str,int,float,bool,type(None))) else v
                except TypeError:return repr(v)
            return ([ (n.bl_idname,n.name,[(q.identifier,socket_value(q)) for q in n.inputs]) for n in m.node_tree.nodes ],[(l.from_node.name,l.from_socket.identifier,l.to_node.name,l.to_socket.identifier) for l in m.node_tree.links])
        for ob in (o for o in s.objects if o.type=='MESH'):
            for m in ob.data.materials:
                before=graph_signature(m);check(name+'_'+m.name+'_legacy_import_no_guessed_backend',m.hybrid_backend=='UNASSIGNED' and m.hybrid_node_semantics=='SOURCE_COMPATIBLE' and any(n.bl_idname=='ShaderNodeOutputMaterial' and n.target=='EEVEE' for n in m.node_tree.nodes));m.hybrid_backend='EEVEE';check(name+'_'+m.name+'_bind_explicit_frozen_EV_provenance_graph_untouched',graph_signature(m)==before)
        s.render.engine=Capture.bl_idname
        rows=next(q for q in case['captures'] if q['mode']=='on')['native_samples'];check(name+'_all64_original_samples_retained',len(rows)==64 and [q['sample'] for q in rows]==list(range(64)));m0=json.loads(Path(rows[0]['metadata']).read_text());destination=root/(name+'-generated')
        current.update(extent=m0['extent'],view_matrix=m0['view_matrix'],projection_matrix=m0['projection_matrix'],sample_count=64,destination=str(destination))
        for row in rows:
            meta=Path(row['metadata']);check(name+str(row['sample'])+'_frozen_declared_view_and_native_sequence',sha(meta)==row['metadata_sha256'] and all(json.loads(meta.read_text())[k]==m0[k] for k in ('extent','view_matrix','projection_matrix')))
        v=capture(name);check(name+'_real_native_generation_all64_not_replay',v['status']=='CompleteNativeSubsurfaceNeighbourhoodGenerationAllEVNotCYParentOrP1' and v['sample_count']==v['observed_samples']==64 and v['width']==v['height']==16 and v['sample_len']==16 and v['object_id_bits']==32 and v['native_ev_slot_syncs']>=2 and v['reference_buffers_loaded'] is False)
        for row in rows:
            index=row['sample'];prefix=destination/('sss_'+str(index)+'_');actual_meta=json.loads(Path(str(prefix)+'meta.json').read_text());expected_meta=json.loads(Path(row['metadata']).read_text());check(name+str(index)+'_original_dimensions_native_layout_samples',all(actual_meta[k]==expected_meta[k] for k in ('sample','extent','header_layers','closure_layers','normal_layers','indirect_extent','sample_len','min_radius','view_matrix','projection_matrix','use_split_radiance')) and actual_meta['reference_buffers_loaded'] is False and actual_meta['object_id_bits']==32)
            comparisons=[]
            for suffix in ('header.bin','closure.bin','normal.bin','depth.bin','direct_before.bin','indirect_before.bin','samples.bin','direct_after.bin','indirect_after.bin'):
                reference=next(f for f in row['files'] if Path(f['path']).name.endswith('_'+suffix));ep=Path(reference['path']);ap=Path(str(prefix)+suffix);check(name+str(index)+'_'+suffix+'_independent_original_and_real_generated_storage',sha(ep)==reference['sha256'] and ep.stat().st_size==ap.stat().st_size==reference['bytes']);x=np.fromfile(ep,dtype=np.uint32);y=np.fromfile(ap,dtype=np.uint32);bad=np.flatnonzero(x!=y);comparison=dict(sample=index,part=suffix,elements=int(len(x)),mismatches=int(len(bad)),first_mismatches=[dict(index=int(i),expected=int(x[i]),actual=int(y[i])) for i in bad[:16]],generated_path=str(ap),generated_sha256=sha(ap),original_path=str(ep),original_sha256=sha(ep));comparisons.append(comparison)
            r['comparisons'].append(dict(case=name,sample=index,parts=comparisons))
        check(name+'_all_original_buffers_generated_bitwise_equal_no_fitting',all(part['mismatches']==0 for q in r['comparisons'] if q['case']==name for part in q['parts']))
        check(name+'_all_original_settings_preserved',s.cycles.samples==s.eevee.taa_render_samples==64 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and s.render.resolution_x==s.render.resolution_y==16)
    # Requested sample count is not a quality knob; incomplete sequences reject.
    current['sample_count']=63;current['destination']=str(root/'invalid-incomplete-sequence');v=capture('incomplete_sequence_reject');check('cannot_silently_reduce_native_samples',v['status']=='HybridSubsurfaceGenerateMustRetainCompleteDeclaredSampleExtent' and v['observed_samples']==0)
    current['sample_count']=64;current['destination']=str(root/'root_uniform-generated');v=capture('existing_destination_reject');check('cannot_overwrite_frozen_generation',v['status']=='HybridSubsurfaceGenerateRequiresNewAbsoluteDirectory' and v['observed_samples']==0)
    r['status']='PASS_REAL_NATIVE_SSS_NEIGHBOURHOOD_GENERATION_ALL64_ALL_EV_NOT_PARENT_OR_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    r['script_sha256']=sha(__file__);r['pass_count']=sum(q['passed'] for q in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
    if Capture.is_registered:bpy.utils.unregister_class(Capture)
print('BLENDERPP_SSS_NATIVE_GENERATOR',r['status'],r['pass_count'])
