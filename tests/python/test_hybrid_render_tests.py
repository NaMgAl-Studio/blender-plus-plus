"""Synthetic host-runner guards ONLY. No render/P1 acceptance or fake approvals.
All fixtures remain in the requested new output directory for inspection.
"""
import argparse
import copy
import datetime as dt
import uuid
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import unittest
from unittest import mock

spec=importlib.util.spec_from_file_location('strict_p1_runner',Path(__file__).with_name('hybrid_render_tests.py'))
r=importlib.util.module_from_spec(spec); spec.loader.exec_module(r)
ROOT=None
class Guards(unittest.TestCase):
    def setUp(self):
        self.root=ROOT/self._testMethodName; self.root.mkdir()
    def write(self,name,value):
        p=self.root/name; p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(value if isinstance(value,bytes) else json.dumps(value,allow_nan=False).encode('utf8'))
        return dict(path=str(p),sha256=r.digest(p))
    def base(self,test='P1-T01'):
        refs={name:self.write(name+'.txt',('SYNTHETIC_NON_RENDER_'+name).encode()) for name in ('generator','original_input','candidate','reference','policy','diff','cache','plan','dependency','ocio')}
        reg_path=Path('F:/blenderpp/planning/decisions/decision-register.json')
        refs['register']=dict(path=str(reg_path),sha256=r.digest(reg_path))
        s=dict(width=512,height=512,seeds=list(r.SEEDS),samples=list(r.SAMPLES),frames=list(r.FRAMES),sequence_modes=['CONTINUOUS','COLD_FRAME','SHUFFLED','HISTORY_PURGED'],max_bounces=12,transparent_max_bounces=16,denoising=False,adaptive_sampling=False,view_transform='Standard',look='None',exposure=0,gamma=1,raw_color_space='SCENE_LINEAR',ocio=refs['ocio'])
        outputs=[dict(id='settings',role='settings',path='settings.json'),dict(id='ledger',role='ledger',path='ledger.json')]
        if test=='P1-T01': outputs.append(dict(id='old43',role='legacy_suite',path='old43.json',phases=['candidate']))
        positive=dict(id='synthetic_positive',test_ids=[test,*r.P1_SUBCASES[test]],E_ids=['E01'],kind='STRUCTURAL',outcome='POSITIVE',fixture_generator=refs['generator'],args=[],inputs=[refs['original_input']],reference_mode='INDEPENDENT',expected_executor=['STRUCTURAL'],required_outputs=outputs,timeout_seconds=1,min_checks=1,coordinates={'domain':'synthetic_host_guard_not_renderer'},animated=False,observers=1)
        negative=copy.deepcopy(positive); negative.update(id='synthetic_negative',outcome='NEGATIVE',expected_failure={'error_code':'SYNTHETIC_EXACT_REFUSAL'}); negative['required_outputs']=[dict(id='ledger',role='ledger',path='ledger.json')]
        m=dict(schema_version=1,stage='P1',decision_revision=r.DECISION_REVISION,decision_register=refs['register'],policy_profile=refs['policy'],source=dict(commit='d13f752e3b9c4f8c261cda552b1021f8bcc0382c',dirty_diff=refs['diff'],cmake_cache=refs['cache'],stage_document=refs['plan'],dependencies=[refs['dependency']]),binaries=dict(candidate=refs['candidate'],reference=refs['reference']),settings=s,required_cases=[test],required_subcases=list(r.P1_SUBCASES[test]),cases=[positive,negative])
        thresholds=dict(schema_version=1,decision_revision=r.DECISION_REVISION,status='UNFROZEN_REFERENCE_COLLECTION',profiles={})
        return m,thresholds
    def normal_thresholds(self):
        mask=self.write('mask.bin',b'\x01'*4); cal=self.write('calibration.bin',struct.pack('<4f',1,2,3,4))
        profile=dict(quantity='RGBA',epsilon=.01,rois=[dict(id=name,mask=mask,MAX_ABS=0.,RMSE=0.,RELATIVE_RMSE=0.) for name in ('FULL','CRITICAL')])
        return dict(schema_version=1,decision_revision=r.DECISION_REVISION,frozen_at='2026-10-01T00:00:00+00:00',calibration_references=[cal],profiles={'exact_synthetic':profile})
    def render_case(self):
        m,t=self.base('P1-T02'); c=m['cases'][0]; c.update(kind='RENDER',expected_executor=['ORIGINAL_EEVEE_GPU'])
        outputs=[dict(id=role,role=role,path=role+'.json') for role in ('settings','trace','preview','ledger')]
        formats={'raw':('F32_LE',['R','G','B','A'],'rgba'),'depth':('F32_LE',['Z'],'depth'),'coverage':('F32_LE',['COVERAGE'],'coverage'),'ids':('U64_LE',['INSTANCE','PRIMITIVE','MATERIAL'],None)}
        for role,(dtype,channels,profile) in formats.items():
            for seed in r.SEEDS:
                for samples in r.SAMPLES:
                    for mode in m['settings']['sequence_modes']:
                        identity='%s_%s_%s_%s'%(role,seed,samples,mode)
                        o=dict(id=identity,role=role,path=identity+'.bin',dtype=dtype,width=512,height=512,channels=channels,seed=seed,samples=samples,frame=1,sequence_mode=mode,observer=0,group='SYNTHETIC_NOT_RENDERED')
                        if profile: o['profile']=profile
                        outputs.append(o)
        c['required_outputs']=outputs
        return c,m['settings'],t
    def phase_fixture(self):
        directory=self.root/'phase'; directory.mkdir()
        (directory/'ledger.json').write_text('{"scope":"SYNTHETIC_HOST_GUARD_ONLY"}',encoding='utf8')
        case=dict(id='synthetic',outcome='POSITIVE',kind='STRUCTURAL',min_checks=1,coordinates={'domain':'synthetic'},expected_executor=['STRUCTURAL'],reference_mode='INDEPENDENT',required_outputs=[dict(id='ledger',role='ledger',path='ledger.json')])
        result=dict(schema_version=1,status='COMPLETE_ACTUAL_EXECUTION',case_id='synthetic',phase='candidate',binary_sha256='a'*64,manifest_sha256='b'*64,thresholds_sha256='c'*64,settings={'scope':'SYNTHETIC'},checks=[dict(name='one_synthetic_check',passed=True)],executors=[dict(name='STRUCTURAL',calls=1)],artifacts=[dict(id='ledger',path='ledger.json',sha256=r.digest(directory/'ledger.json'),bytes=(directory/'ledger.json').stat().st_size)],reported_coordinates=case['coordinates'],candidate_results_used=False,environment=dict(os='SYNTHETIC',cpu='SYNTHETIC',gpu='SYNTHETIC',driver='SYNTHETIC',eevee_graphics_backend=None,cycles_device=None,reference_has_hybrid_rna=False))
        return case,result,directory
    def verify(self,c,result,d):
        (d/'results.json').write_text(json.dumps(result),encoding='utf8')
        return r.verify_phase(c,'candidate',d,'a'*64,{'settings':{'scope':'SYNTHETIC'}},'b'*64,'c'*64)
    def test_uint64_json_not_javascript_float(self):
        f=self.write('uint64.json',dict(instance=(1<<64)-1)); self.assertEqual(r.load_json(f['path'])['instance'],18446744073709551615)
    def test_duplicate_json_key_rejected(self):
        f=self.write('duplicate.json',b'{"id":1,"id":2}')
        with self.assertRaises(r.SpecError): r.load_json(f['path'])
    def test_nonfinite_json_rejected(self):
        for word in ('NaN','Infinity','-Infinity'):
            f=self.write('nonfinite.json',('{"v":'+word+'}').encode())
            with self.assertRaises(r.SpecError): r.load_json(f['path'])
    def test_unknown_object_key_rejected(self):
        with self.assertRaises(r.SpecError): r.object_keys({'a':1,'unknown':2},('a',))
    def test_bool_not_integer(self):
        with self.assertRaises(r.SpecError): r.integer(True,0)
    def test_frozen_file_changed_rejected(self):
        f=self.write('frozen.bin',b'one'); refs=r.frozen_refs({'input':f}); Path(f['path']).write_bytes(b'two')
        with self.assertRaises(r.EvidenceError): r.assert_frozen(refs)
    def test_file_hash_missing_or_wrong(self):
        f=self.write('hash.bin',b'one'); f['sha256']='0'*64
        with self.assertRaises(r.SpecError): r.file_ref(f)
    def test_relative_input_rejected(self):
        with self.assertRaises(r.SpecError): r.file_ref(dict(path='relative.bin',sha256='0'*64))
    def test_output_path_escape_rejected(self):
        for path in ('../escape','a/../../escape','F:/absolute.bin','bad:stream','a\\b'):
            with self.subTest(path=path),self.assertRaises(r.SpecError): r.owned_file(self.root,path)
    def test_raw_half_not_promoted_to_float32(self):
        f=self.write('half.bin',struct.pack('<2e',1,2))
        with self.assertRaises(r.EvidenceError): r.read_f32(f['path'],2)
    def test_raw_float32_nonfinite_rejected(self):
        for value in (float('nan'),float('inf'),-float('inf')):
            f=self.write('nonfinite.bin',struct.pack('<f',value))
            with self.assertRaises(r.EvidenceError): r.read_f32(f['path'],1)
    def test_float32_full_values(self):
        f=self.write('float32.bin',struct.pack('<4f',.5,-1,3,4)); self.assertEqual(list(r.read_f32(f['path'],4)),[.5,-1,3,4])
    def test_empty_nonbinary_and_wrong_mask_rejected(self):
        for data in (b'\x00\x00',b'\x01\x02',b'\x01'):
            f=self.write('mask.bin',data)
            with self.assertRaises(r.EvidenceError): r.roi_mask(f['path'],2)
    def test_metrics_per_channel_and_alpha(self):
        x=[1.]*8; y=x.copy(); y[7]=3.; m=r.image_metrics(x,y,4,b'\x01\x01',.01)
        self.assertEqual(m['all']['MAX_ABS'],2.); self.assertAlmostEqual(m['all']['RMSE'],math.sqrt(.5)); self.assertEqual(m['channels'][0]['MAX_ABS'],0.); self.assertAlmostEqual(m['channels'][3]['RMSE'],math.sqrt(2))
    def test_relative_epsilon_not_invented(self):
        m=r.image_metrics([0.],[1.],1,b'\x01',.25); self.assertEqual(m['all']['RELATIVE_RMSE'],4.)
        with self.assertRaises(r.SpecError): r.image_metrics([0.],[1.],1,b'\x01',0.)
    def test_critical_roi_not_full_average(self):
        m=r.image_metrics([0.,0.,0.],[0.,0.,9.],1,b'\x00\x00\x01',.1); self.assertEqual(m['all']['RMSE'],9.); self.assertEqual(m['roi_pixels'],1)
    def test_temporal_motion_not_candidate_smoothness(self):
        m=r.temporal_metrics([0.],[1.],[0.],[0.],1,b'\x01',.1); self.assertEqual(m['all']['MAX_ABS'],1.)
    def test_temporal_static_bias_still_needs_spatial_gate(self):
        m=r.temporal_metrics([0.],[1.],[5.],[6.],1,b'\x01',.1); self.assertEqual(m['all']['MAX_ABS'],0.)
        self.assertEqual(r.image_metrics([1.],[6.],1,b'\x01',.1)['all']['MAX_ABS'],5.)
    def test_exact_symmetric_edge_drift(self):
        a=bytearray(25); b=bytearray(25); a[0]=1; b[4*5+3]=1; self.assertEqual(r.edge_drift(a,b,5,5)['MAX_EDGE_DRIFT'],5.)
        b[0]=1; self.assertEqual(r.edge_drift(a,b,5,5)['MAX_EDGE_DRIFT'],5.)
    def test_empty_edges_not_npr_positive(self):
        with self.assertRaises(r.EvidenceError): r.edge_drift(b'\x00',b'\x00',1,1)
    def test_normative_180_osl_no_fake_ev_osl(self):
        cells=r.expected_shadow_matrix(); self.assertEqual(len(cells),180); self.assertTrue(all(c[1]=='CY' for c in cells if c[0]=='osl')); self.assertEqual(sum(c[0]=='medium' for c in cells),24)
    def test_normative_secondary32(self):
        self.assertEqual(len(r.expected_secondary_matrix()),32)
    def test_reference_preflight_no_approval_does_not_accept(self):
        m,t=self.base(); self.assertEqual(len(r.validate_manifest(m,t,'P1-T01',False)),2)
        with self.assertRaises(r.SpecError): r.validate_manifest(m,t,'P1-T01',True)
    def test_formal_samples64_and_small_resolution_rejected(self):
        m,t=self.base()
        for key,value in [('width',16),('samples',[64]),('seeds',[11]),('transparent_max_bounces',1),('denoising',True)]:
            bad=copy.deepcopy(m); bad['settings'][key]=value
            with self.subTest(key=key),self.assertRaises(r.SpecError): r.validate_manifest(bad,t,'P1-T01',False)
    def test_all_cannot_be_one_parent(self):
        m,t=self.base()
        with self.assertRaises(r.SpecError): r.validate_manifest(m,t,'ALL',False)
    def test_required_subcase_omitted(self):
        m,t=self.base(); m['required_subcases']=[]
        with self.assertRaises(r.SpecError): r.validate_manifest(m,t,'P1-T01',False)
    def test_required_positive_not_replaced_by_negative(self):
        m,t=self.base(); m['cases']=[m['cases'][1]]
        with self.assertRaises(r.SpecError): r.validate_manifest(m,t,'P1-T01',False)
    def test_original43_inventory_not_omitted(self):
        m,t=self.base(); m['cases'][0]['required_outputs']=[o for o in m['cases'][0]['required_outputs'] if o['role']!='legacy_suite']
        with self.assertRaises(r.SpecError): r.validate_manifest(m,t,'P1-T01',False)
    def test_candidate_cannot_be_reference(self):
        m,t=self.base(); m['binaries']['reference']=m['binaries']['candidate']
        with self.assertRaises(r.SpecError): r.validate_manifest(m,t,'P1-T01',False)
    def test_shadow180_not_structural_label(self):
        m,t=self.base('P1-T03')
        with self.assertRaises(r.SpecError): r.validate_manifest(m,t,'P1-T03',False)
    def test_secondary32_not_fake_ray_kind_label(self):
        m,t=self.base('P1-T04')
        with self.assertRaises(r.SpecError): r.validate_manifest(m,t,'P1-T04',False)
    def test_reference_stub_cannot_formal_accept(self):
        m,t=self.base()
        with self.assertRaises(r.SpecError): r.validate_thresholds(t,r.load_json(m['decision_register']['path']),True)
    def test_threshold_missing_real_approval_rejected(self):
        m,_=self.base(); t=self.normal_thresholds(); r.validate_thresholds(t,r.load_json(m['decision_register']['path']),False)
        with self.assertRaises(r.SpecError): r.validate_thresholds(t,r.load_json(m['decision_register']['path']),True)
    def test_fake_selftest_authority_not_user_approval(self):
        m,_=self.base(); t=self.normal_thresholds(); t['approval']=self.write('not-user-approval.json',dict(id='SYNTHETIC_NEGATIVE_NOT_USER_APPROVAL',authority='SYNTHETIC_SELF_TEST',status='APPROVED',approved_at='2026-10-02T00:00:00+00:00',threshold_payload_sha256=r.canonical_hash(r.threshold_payload(t)),decision_revision=r.DECISION_REVISION,record='Synthetic refusal guard only. NOT an approval by this user.'))
        with self.assertRaises(r.SpecError): r.validate_thresholds(t,r.load_json(m['decision_register']['path']),True)
    def test_threshold_whole_image_only_rejected(self):
        t=self.normal_thresholds(); t['profiles']['exact_synthetic']['rois']=t['profiles']['exact_synthetic']['rois'][:1]
        with self.assertRaises(r.SpecError): r.validate_thresholds(t,{},False)
    def test_output_complete_formal_matrix(self):
        c,s,t=self.render_case(); r.validate_outputs(c,s,t,False)
    def test_missing_formal_seed_sample_output_rejected(self):
        c,s,t=self.render_case(); c['required_outputs'].pop()
        with self.assertRaises(r.SpecError): r.validate_outputs(c,s,t,False)
    def test_preview_half_32bit_identity_not_raw_proof(self):
        c,s,t=self.render_case()
        for role,key,value in [('raw','dtype','F16_LE'),('raw','channels',['R','G','B']),('ids','dtype','U32_LE')]:
            bad=copy.deepcopy(c); next(o for o in bad['required_outputs'] if o['role']==role)[key]=value
            with self.subTest(role=role,key=key),self.assertRaises(r.SpecError): r.validate_outputs(bad,s,t,False)
    def test_measured_candidate_only_artifact_rejected(self):
        c,s,t=self.render_case(); next(o for o in c['required_outputs'] if o['role']=='raw')['phases']=['candidate']
        with self.assertRaises(r.SpecError): r.validate_outputs(c,s,t,False)
    def test_empty_positive_checks_rejected(self):
        c,x,d=self.phase_fixture(); x['checks']=[]
        with self.assertRaises(r.EvidenceError): self.verify(c,x,d)
    def test_skip_or_refusal_not_render_positive(self):
        c,x,d=self.phase_fixture()
        for status in ('SKIP','CAPTURED_NOT_ACCEPTED','UNSUPPORTED','VERIFIED_EXPECTED_FAILURE'):
            x['status']=status
            with self.subTest(status=status),self.assertRaises(r.EvidenceError): self.verify(c,x,d)
    def test_zero_executor_not_actual_work(self):
        c,x,d=self.phase_fixture(); x['executors'][0]['calls']=0
        with self.assertRaises(r.EvidenceError): self.verify(c,x,d)
    def test_wrong_generation_settings_metadata_rejected(self):
        c,x,d=self.phase_fixture(); x['settings']={'scope':'WRONG'}
        with self.assertRaises(r.EvidenceError): self.verify(c,x,d)
    def test_duplicate_result_artifact_rejected(self):
        c,x,d=self.phase_fixture(); x['artifacts']*=2
        with self.assertRaises(r.EvidenceError): self.verify(c,x,d)
    def test_negative_requires_exact_semantic_error(self):
        c,x,d=self.phase_fixture(); c.update(outcome='NEGATIVE',expected_failure={'error_code':'EXACT'}); x.update(status='VERIFIED_EXPECTED_FAILURE',error_code='OTHER')
        with self.assertRaises(r.EvidenceError): self.verify(c,x,d)
    def test_old43_same_hash_and_all_stages_required(self):
        c,x,d=self.phase_fixture(); c['required_outputs'][0]['role']='legacy_suite'; (d/'ledger.json').write_text(json.dumps({'blender_sha256':'WRONG','stages':[{'status':'SUCCESS'}]*43}),encoding='utf8'); x['artifacts'][0].update(sha256=r.digest(d/'ledger.json'),bytes=(d/'ledger.json').stat().st_size)
        with self.assertRaises(r.EvidenceError): self.verify(c,x,d)
    def test_metrics_reference_rewrite_rejected(self):
        t=self.normal_thresholds(); a=self.write('r.bin',struct.pack('<4f',0,0,0,0)); b=self.write('c.bin',struct.pack('<4f',0,0,0,0)); spec=dict(role='raw',width=1,height=1,channels=['R','G','B','A'],profile='exact_synthetic',group='g',seed=0,samples=256,frame=1,sequence_mode='CONTINUOUS',observer=0)
        ref={'artifacts':{'image':dict(spec=spec,path=Path(a['path']),sha256=a['sha256'])}}; cand={'artifacts':{'image':dict(spec=spec,path=Path(b['path']),sha256=b['sha256'])}}; Path(a['path']).write_bytes(struct.pack('<4f',1,1,1,1))
        with self.assertRaises(r.EvidenceError): r.compare_case(dict(kind='RENDER',outcome='POSITIVE',animated=False),ref,cand,t)
    def test_cli_reference_validate_only_never_passes_render(self):
        m,t=self.base(); mf=self.write('manifest.json',m); tf=self.write('thresholds.json',t); out=self.root/'cli'
        args=['--stage','P1','--case','P1-T01','--blender',m['binaries']['candidate']['path'],'--reference-blender',m['binaries']['reference']['path'],'--manifest',mf['path'],'--thresholds',tf['path'],'--outdir',str(out),'--mode','reference','--validate-only']
        self.assertEqual(r.main(args),2); result=r.load_json(out/'results.json'); self.assertEqual(result['status'],'VALIDATED_MANIFEST_NOT_EXECUTED_OR_ACCEPTED'); self.assertFalse(result['p1_complete']); self.assertEqual(result['commands'],[])
    def test_cli_missing_approval_never_launches_candidate(self):
        m,t=self.base(); mf=self.write('manifest.json',m); tf=self.write('thresholds.json',t); out=self.root/'cli'
        with mock.patch.object(r,'execute_phase') as execute:
            code=r.main(['--stage','P1','--case','P1-T01','--blender',m['binaries']['candidate']['path'],'--reference-blender',m['binaries']['reference']['path'],'--manifest',mf['path'],'--thresholds',tf['path'],'--outdir',str(out)])
        self.assertEqual(code,3); execute.assert_not_called(); self.assertFalse(r.load_json(out/'results.json')['p1_complete'])
    def test_existing_outdir_not_overwritten(self):
        out=self.root/'existing'; out.mkdir(); sentinel=out/'sentinel.txt'; sentinel.write_text('KEEP',encoding='utf8')
        with self.assertRaises(FileExistsError): r.main(['--stage','P1','--case','ALL','--blender','not-used','--reference-blender','not-used','--manifest','not-used','--thresholds','not-used','--outdir',str(out)])
        self.assertEqual(sentinel.read_text(encoding='utf8'),'KEEP')
    def test_windows_terminal_peak_counter_actual_owned_process(self):
        if sys.platform!='win32': self.skipTest('Windows reference memory API only; not a render PASS')
        process=subprocess.Popen([sys.executable,'-c','import time;data=bytearray(32*1024*1024);time.sleep(.02)'],creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(process.wait(),0); self.assertGreaterEqual(r.windows_peak_working_set(process),32*1024*1024)
    def test_boolean_manifest_version_rejected(self):
        m,t=self.base(); m['schema_version']=True
        with self.assertRaises(r.SpecError): r.validate_manifest(m,t,'P1-T01',False)
    def test_boolean_formal_seed_rejected(self):
        m,t=self.base(); m['settings']['seeds'][0]=False; m['settings']['seeds'][1]=True
        with self.assertRaises(r.SpecError): r.validate_manifest(m,t,'P1-T01',False)
    def test_reserved_fixture_arguments_not_overridden(self):
        m,t=self.base(); m['cases'][0]['args']=['--out','outside-runner-output']
        with self.assertRaises(r.SpecError): r.validate_manifest(m,t,'P1-T01',False)
    def test_empty_trace_object_not_native_execution(self):
        c,x,d=self.phase_fixture(); c.update(kind='RENDER',expected_executor=['ORIGINAL_EEVEE_GPU']); x['executors']=[dict(name='ORIGINAL_EEVEE_GPU',calls=1)]; x['environment']['eevee_graphics_backend']='OPENGL'; c['required_outputs'][0]['role']='trace'; (d/'ledger.json').write_text('{}\n',encoding='utf8'); x['artifacts'][0].update(sha256=r.digest(d/'ledger.json'),bytes=(d/'ledger.json').stat().st_size)
        with self.assertRaises(r.EvidenceError): self.verify(c,x,d)
    def test_native_trace_full_uint64_and_actual_image_context(self):
        image=dict(role='raw',frame=1,seed=0,samples=256,sequence_mode='CONTINUOUS',observer=0)
        row=dict(epoch=1,generation=1,query_id=1,path_id=1,frame=1,seed=0,samples=256,sample=7,time=1.,bounce=1,instance_id=(1<<64)-1,primitive_id=0,material_id=17,source_id=19,light_sample_id=3,backend='EV',evaluator='ORIGINAL_EEVEE_GPU',image_id='image',event='SURFACE',sequence_mode='CONTINUOUS',observer=0,actual_ray_origin='INTEGRATOR_BSDF')
        self.assertEqual(r.verify_native_trace([row],{'coordinates':{'domain':'secondary'}},{'image':image}),{'image'})
        for key,value in [('instance_id',float((1<<64)-1)),('epoch',True),('actual_ray_origin','PYTHON_GLOSSY_LABEL'),('frame',2)]:
            bad=dict(row); bad[key]=value
            with self.subTest(key=key),self.assertRaises(r.EvidenceError): r.verify_native_trace([bad],{'coordinates':{'domain':'secondary'}},{'image':image})
    def test_camera_label_cannot_be_secondary_path(self):
        image=dict(role='raw',frame=1,seed=0,samples=256,sequence_mode='CONTINUOUS',observer=0)
        row=dict(epoch=1,generation=1,query_id=1,path_id=1,frame=1,seed=0,samples=256,sample=7,time=1.,bounce=0,instance_id=15,primitive_id=0,material_id=17,source_id=0,light_sample_id=0,backend='EV',evaluator='ORIGINAL_EEVEE_GPU',image_id='image',event='SURFACE',sequence_mode='CONTINUOUS',observer=0,actual_ray_origin='INTEGRATOR_CAMERA')
        with self.assertRaises(r.EvidenceError): r.verify_native_trace([row],{'coordinates':{'domain':'secondary'}},{'image':image})
    def test_launch_failure_command_preserved(self):
        output=self.root/'reference';
        with mock.patch.object(r.subprocess,'Popen',side_effect=FileNotFoundError('synthetic missing binary')):
            with self.assertRaises(FileNotFoundError): r.execute_phase('missing.exe','input.py',[],'reference','synthetic',self.root/'manifest.json',self.root/'thresholds.json',output,1)
        record=r.load_json(self.root/'reference-command.json'); self.assertEqual(record['status'],'FAILED_TO_START'); self.assertIsNone(record['exit_code']); self.assertTrue((self.root/'reference.log').exists())
    def test_command_array_no_shell_and_preserved_unicode(self):
        child=mock.Mock(); child.pid=987654321; child.wait.return_value=0
        argument='value with spaces and \u4e2d\u6587; & not a shell'
        with mock.patch.object(r.subprocess,'Popen',return_value=child) as launch,mock.patch.object(r,'windows_peak_working_set',return_value=123456):
            record=r.execute_phase('binary with spaces.exe','scene with spaces.py',['--argument',argument],'reference','synthetic',self.root/'manifest.json',self.root/'thresholds.json',self.root/'reference',1)
        command=launch.call_args.args[0]; self.assertIsInstance(command,list); self.assertEqual(command[-1],argument); self.assertNotIn('shell',launch.call_args.kwargs); self.assertEqual(record['peak_memory_bytes'],123456)
    def test_crash_not_typed_negative_success(self):
        child=mock.Mock(); child.pid=987654321; child.wait.return_value=17
        with mock.patch.object(r.subprocess,'Popen',return_value=child),mock.patch.object(r,'windows_peak_working_set',return_value=123456):
            with self.assertRaises(r.EvidenceError): r.execute_phase('synthetic.exe','input.py',[],'candidate','negative_case',self.root/'manifest.json',self.root/'thresholds.json',self.root/'candidate',1)
        self.assertEqual(r.load_json(self.root/'candidate-command.json')['status'],'FAILED')
    def test_timeout_kills_only_owned_tree_and_not_accepted(self):
        child=mock.Mock(); child.pid=987654321; child.wait.side_effect=[subprocess.TimeoutExpired('synthetic',1),9]; child.poll.return_value=None
        with mock.patch.object(r.subprocess,'Popen',return_value=child),mock.patch.object(r.subprocess,'run') as terminate,mock.patch.object(r,'windows_peak_working_set',return_value=123456):
            with self.assertRaises(r.EvidenceError): r.execute_phase('synthetic.exe','input.py',[],'candidate','negative_case',self.root/'manifest.json',self.root/'thresholds.json',self.root/'candidate',1)
        self.assertEqual(terminate.call_args.args[0],['taskkill.exe','/PID','987654321','/T','/F']); self.assertEqual(r.load_json(self.root/'candidate-command.json')['status'],'TIMEOUT')
    def test_memory_observation_failure_not_invented_zero(self):
        child=mock.Mock(); child.pid=987654321; child.wait.return_value=0
        with mock.patch.object(r.subprocess,'Popen',return_value=child),mock.patch.object(r,'windows_peak_working_set',side_effect=r.EvidenceError('synthetic memory query failed')):
            with self.assertRaises(r.EvidenceError): r.execute_phase('synthetic.exe','input.py',[],'candidate','case',self.root/'manifest.json',self.root/'thresholds.json',self.root/'candidate',1)
        record=r.load_json(self.root/'candidate-command.json'); self.assertEqual(record['status'],'FAILED_MEMORY_OBSERVATION'); self.assertNotIn('peak_memory_bytes',record)
    def test_all_references_finish_before_first_candidate_attempt(self):
        m,t=self.base(); mf=self.write('manifest.json',m); tf=self.write('thresholds.json',t); out=self.root/'orchestration'; order=[]
        def execute(binary,generator,args,phase,case,mp,tp,directory,timeout):
            order.append((phase,case))
            if phase=='candidate': raise r.EvidenceError('Synthetic stop BEFORE any candidate or acceptance PASS')
            directory.mkdir(); (directory/'results.json').write_text('{"scope":"SYNTHETIC_ORCHESTRATION_ONLY"}',encoding='utf8'); return dict(status='SUCCESS',scope='SYNTHETIC_HOST_ORCHESTRATION_ONLY')
        def verify(case,phase,directory,*args):
            return dict(result=str(directory/'results.json'),result_sha256=r.digest(directory/'results.json'),artifacts={})
        # Approval validation is explicitly mocked ONLY to test ordering; no approval
        # file is generated, no renderer starts and the final status MUST be FAILED.
        with mock.patch.object(r,'validate_manifest',return_value=m['cases']),mock.patch.object(r,'execute_phase',side_effect=execute),mock.patch.object(r,'verify_phase',side_effect=verify):
            code=r.main(['--stage','P1','--case','P1-T01','--blender',m['binaries']['candidate']['path'],'--reference-blender',m['binaries']['reference']['path'],'--manifest',mf['path'],'--thresholds',tf['path'],'--outdir',str(out)])
        self.assertEqual(code,1); self.assertEqual([p for p,c in order],['reference','reference','candidate']); self.assertFalse(r.load_json(out/'results.json')['p1_complete']); self.assertEqual(r.load_json(out/'results.json')['status'],'FAILED_NOT_ACCEPTED')
    def test_reference_input_mutation_stops_before_candidate(self):
        m,t=self.base(); mf=self.write('manifest.json',m); tf=self.write('thresholds.json',t); out=self.root/'orchestration'; order=[]
        def execute(binary,generator,args,phase,case,mp,tp,directory,timeout):
            order.append(phase); directory.mkdir(); (directory/'results.json').write_text('{"scope":"SYNTHETIC_MUTATION_GUARD_ONLY"}',encoding='utf8'); Path(m['policy_profile']['path']).write_bytes(b'MUTATED'); return dict(status='SUCCESS',scope='SYNTHETIC_ONLY')
        def verify(case,phase,directory,*args): return dict(result=str(directory/'results.json'),result_sha256=r.digest(directory/'results.json'),artifacts={})
        with mock.patch.object(r,'execute_phase',side_effect=execute),mock.patch.object(r,'verify_phase',side_effect=verify):
            code=r.main(['--stage','P1','--case','P1-T01','--blender',m['binaries']['candidate']['path'],'--reference-blender',m['binaries']['reference']['path'],'--manifest',mf['path'],'--thresholds',tf['path'],'--outdir',str(out),'--mode','reference'])
        self.assertEqual(code,1); self.assertEqual(order,['reference']); self.assertFalse(r.load_json(out/'results.json')['p1_complete'])
    def test_schema_required_fields_and_no_additional_properties(self):
        schema=r.load_json(Path(__file__).with_name('hybrid_stage_manifest.schema.json'))
        self.assertFalse(schema['additionalProperties']); self.assertEqual(set(schema['required']),set(schema['properties'])); self.assertEqual(schema['properties']['stage']['const'],'P1'); self.assertFalse(schema['$defs']['case']['additionalProperties'])

def main():
    global ROOT
    p=argparse.ArgumentParser(); group=p.add_mutually_exclusive_group(required=True); group.add_argument('--out'); group.add_argument('--out-root'); a=p.parse_args(); ROOT=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(dt.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]); ROOT.mkdir(parents=True,exist_ok=False)
    reg=Path('F:/blenderpp/planning/decisions/decision-register.json'); before=r.digest(reg)
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Guards))
    report=dict(status='PASS_SYNTHETIC_RUNNER_GUARDS_NOT_RENDER_OR_P1' if result.wasSuccessful() else 'FAILED',scope='Synthetic host/preflight/metrics/process-memory selfchecks only. NO Blender execution, NO user approval, NO material/quality/P1 acceptance.',p1_complete=False,tests=result.testsRun,failures=[str(x[0])+'\n'+x[1] for x in result.failures],errors=[str(x[0])+'\n'+x[1] for x in result.errors],skipped=[(str(x),why) for x,why in result.skipped],runner_sha256=r.digest(Path(__file__).with_name('hybrid_render_tests.py')),schema_sha256=r.digest(Path(__file__).with_name('hybrid_stage_manifest.schema.json')),decision_register_unchanged=(before==r.digest(reg)))
    (ROOT/'results.json').write_text(json.dumps(report,indent=2),encoding='utf8'); return 0 if result.wasSuccessful() and report['decision_register_unchanged'] else 1
if __name__=='__main__': raise SystemExit(main())
