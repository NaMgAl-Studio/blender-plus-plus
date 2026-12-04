"""P1 canonical interaction inventory and REAL Blender fixture entry point.
A catalog or saved .blend is NOT a render, manifest acceptance, or P1 PASS.
The formal whole-image adapter is still a hard missing implementation; this
entry never converts fixture construction/refusal into a positive ALL result.
"""
from __future__ import annotations
import argparse,dataclasses,hashlib,importlib.util,json,math,sys,traceback
from pathlib import Path
SCHEMA='BLENDERPP_P1_INTERACTION_CATALOG_V1'
REVISION='USER-2026-10-06-ALL-RECOMMENDATIONS'
SEEDS=(0,1,17,42,65535);SAMPLES=(256,1024);FRAMES=tuple(range(1,49))
POLICIES=('SOURCE_COMPATIBLE','ENHANCED_RGB')
PARENTS=tuple('P1-T%02d'%i for i in range(1,9))
SUBCASES={'P1-T01':('P1-T01-C07',),'P1-T02':('P1-T02-C02',),'P1-T03':('P1-T03-C01','P1-T03-C05'),'P1-T04':('P1-T04-C02',),'P1-T05':('P1-T05-C03','P1-T05-C04'),'P1-T06':('P1-T06-C05',),'P1-T07':('P1-T07-C05','P1-T07-C06','P1-T07-C07'),'P1-T08':('P1-T08-C04',)}
def require(v,message):
    if not v:raise ValueError(message)
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def shadow_coordinates():
    rows=[dict(domain='shadow',material=m,occluder=o,receiver=r,light=l,shadow_policy=p) for m in ('opaque','alpha_hole','two_transparent','colored_transparent','hair','true_displacement') for o in ('EV','CY') for r in ('EV','CY') for l in ('POINT','AREA','SUN') for p in POLICIES]
    rows += [dict(domain='shadow',material='osl',occluder='CY',receiver=r,light=l,shadow_policy=p) for r in ('EV','CY') for l in ('POINT','AREA','SUN') for p in POLICIES]
    rows += [dict(domain='shadow',material='medium',occluder=o,receiver=r,light=l,shadow_policy=p) for o in ('EV','CY') for r in ('EV','CY') for l in ('POINT','AREA','SUN') for p in POLICIES]
    require(len(rows)==180,'Normative shadow180 corrupt');return rows

def secondary_coordinates():
    return [dict(domain='secondary',node_policy=n,path=p,visible=v,effect=e) for n in ('SOURCE_COMPATIBLE','ENHANCED') for p in ('MIRROR','TWO_GLASS') for v in (False,True) for e in ('LOCAL_NPR','NESTED_NPR','SCREEN_RAYCAST','SSS')]

def catalog():
    rows=[]
    def add(name,parent,coords,builder,animated=False,observers=1):
        rows.append(dict(id=name,test_ids=[parent,*SUBCASES[parent]],coordinates=coords,fixture_builder=builder,fixture_implemented=builder in ('shadow','secondary'),formal_renderer_implemented=False,animated=animated,observers=observers,frames=list(FRAMES) if animated else [1],formal_positive_required=True))
    for c in shadow_coordinates():add('shadow_'+('_'.join(str(c[k]) for k in ('material','occluder','receiver','light','shadow_policy'))).lower(),'P1-T03',c,'shadow')
    for m in ('hair','true_displacement','colored_transparent','osl'):
        for p in POLICIES:
            add('shadow_dynamic_'+m+'_'+p.lower(),'P1-T03',dict(domain='shadow_dynamic',material=m,occluder='CY' if m=='osl' else 'EV',receiver='CY',light='POINT',shadow_policy=p),'shadow',True)
    for c in secondary_coordinates():add('secondary_'+c['node_policy'].lower()+'_'+c['path'].lower()+'_'+('visible' if c['visible'] else 'offscreen')+'_'+c['effect'].lower(),'P1-T04',c,'secondary',True,2)
    # Explicit inventory of the other mandatory families. No unsupported entry
    # is a dummy scene or can be accepted by a structural/negative substitute.
    for parent,name,builder in [('P1-T01','retained_original43_and_native_contracts','legacy'),('P1-T02','local_nodes_directions_attributes_lightpath_profiles','nodes'),('P1-T05','ownership_GI_NPR_probes_and_advanced_lights','ownership'),('P1-T06','final_geometry_scales_instances_and_backend_time','geometry'),('P1-T07','mixed_absorption_phase_intervals_and_common_shutter_lens','media_time'),('P1-T08','deterministic_waiting_cancel_fault_recovery','faults')]:add(name,parent,dict(domain=builder),builder,parent in ('P1-T05','P1-T06','P1-T07'))
    require(len({r['id'] for r in rows})==len(rows),'Duplicate catalog case')
    return dict(schema=SCHEMA,decision_revision=REVISION,p1_complete=False,acceptance_manifest=False,status='FIXTURE_INVENTORY_NOT_EXECUTED_OR_ACCEPTED',required_cases=list(PARENTS),required_subcases=[s for p in PARENTS for s in SUBCASES[p]],quality_protocol=dict(width=512,height=512,seeds=list(SEEDS),samples=list(SAMPLES),frames=list(FRAMES),sequence_modes=['CONTINUOUS','COLD_FRAME','SHUFFLED','HISTORY_PURGED'],shuffled=[48,1,24,2,47,23],max_bounces=12,transparent_max_bounces=16,denoising=False,adaptive_sampling=False),counts=dict(shadow_static=180,shadow_dynamic_bases=8,secondary_bases=32,other_required_families=6),cases=rows,remaining_mandatory='Every formal positive/negative,ROI/edge/temporal/reference/approval and original R01-R08/C01-C07/T01-T08 gate remains. Catalog is not the v1 execution manifest; full-image adapter/other family fixtures and runtime CTest verification are still incomplete; source registration alone is not execution.')

def fixture_case(name):
    rows=[c for c in catalog()['cases'] if c['id']==name];require(len(rows)==1,'Unknown or duplicate P1 interaction case: '+name);return rows[0]
def builder_module():
    path=Path(__file__).with_name('modules')/'hybrid_p1_canonical_fixtures.py';spec=importlib.util.spec_from_file_location('p1_actual_canonical_fixtures',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def main(argv=None):
    args=sys.argv[sys.argv.index('--')+1:] if argv is None and '--' in sys.argv else sys.argv[1:] if argv is None else argv
    p=argparse.ArgumentParser();p.add_argument('--action',choices=('catalog','build-fixture'),default='build-fixture');p.add_argument('--case');p.add_argument('--out',required=True,type=Path);p.add_argument('--seed',type=int,default=0);p.add_argument('--samples',type=int,default=256);p.add_argument('--frame',type=int,default=1);p.add_argument('--observer',type=int,choices=(0,1),default=0);p.add_argument('--original-data-only',action='store_true')
    for name in ('phase','case','manifest','thresholds'):p.add_argument('--hybrid-stage-'+name)
    a=p.parse_args(args);out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    if a.action=='catalog' and not a.hybrid_stage_phase:
        require(a.case is None,'Catalog cannot imply a single executed case');data=catalog();data['generator_sha256']=sha(__file__);(out/'catalog.json').write_text(json.dumps(data,indent=2),encoding='utf8');print(data['status']);return 2
    record=dict(status='BUILDING_FIXTURE_ONLY_NOT_RENDER_ACCEPTANCE',p1_complete=False,formal_quality_accepted=False,renderer_called=False,checks=[],generator_sha256=sha(__file__))
    try:
        if a.hybrid_stage_phase:
            # The strict runner owns selection/spec files. Do not claim a
            # positive execution until the actual full-image adapter exists.
            manifest=json.loads(Path(a.hybrid_stage_manifest).read_text(encoding='utf8'));cases=[c for c in manifest['cases'] if c['id']==a.hybrid_stage_case];require(len(cases)==1,'Runner case missing');raise NotImplementedError('P1FormalWholeImageAdapterNotConnected: fixture construction is not actual render execution')
        require(a.case is not None,'Actual fixture case required');require(a.seed in SEEDS and a.samples in SAMPLES and a.frame in FRAMES,'Formal fixed seed/sample/frame required; no small-probe downgrade');case=fixture_case(a.case);require(a.frame in case['frames'],'Frame not declared by this case');require(a.observer<case['observers'],'Observer not declared by this case');require(case['fixture_implemented'],'P1 fixture family not implemented: '+case['fixture_builder'])
        f=builder_module();scene=f.build(case,out,seed=a.seed,samples=a.samples,frame=a.frame,observer=a.observer,hybrid=not a.original_data_only);witness=f.witness(scene,case);record.update(case_id=case['id'],reported_coordinates=case['coordinates'],fixture_sha256=sha(f.__file__),settings=witness['settings'],witness=witness)
        require(witness['settings']['resolution']==[512,512,100] and witness['settings']['cycles_samples']==witness['settings']['eevee_samples']==a.samples,'Actual RNA quality mismatch');require(witness['settings']['max_bounces']==12 and witness['settings']['transparent_max_bounces']==16,'Actual RNA bounce mismatch');record['checks'].append(dict(name='actual_fixed_RNA_quality',passed=True))
        import bpy
        bpy.ops.wm.save_as_mainfile(filepath=str(out/'fixture.blend'));record.update(status='BUILT_ACTUAL_FIXTURE_ONLY_NOT_RENDER_ACCEPTANCE',blend=dict(path=str(out/'fixture.blend'),sha256=sha(out/'fixture.blend')));print(record['status']);return 2
    except Exception as e:
        record.update(status='NOT_IMPLEMENTED' if isinstance(e,NotImplementedError) else 'FAILED',error=traceback.format_exc());print(record['status']);return 17
    finally:(out/'results.json').write_text(json.dumps(record,indent=2),encoding='utf8')
if __name__=='__main__':raise SystemExit(main())
