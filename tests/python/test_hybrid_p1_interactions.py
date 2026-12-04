"""Host-only canonical inventory/quality/acceptance guards, never render proof."""
import argparse,datetime,hashlib,importlib.util,json,sys,unittest,uuid
from pathlib import Path
ROOT=None
T=Path(__file__).parent
spec=importlib.util.spec_from_file_location('p1_catalog',T/'hybrid_p1_interactions.py');c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)
spec=importlib.util.spec_from_file_location('strict_manifest',T/'hybrid_render_tests.py');strict=importlib.util.module_from_spec(spec);spec.loader.exec_module(strict)
class Guards(unittest.TestCase):
 def setUp(self):self.root=ROOT/self._testMethodName;self.root.mkdir()
 def test_exact180_no_EV_OSL(self):
  rows=c.shadow_coordinates();self.assertEqual({strict.shadow_key(x) for x in rows},strict.expected_shadow_matrix());self.assertEqual(len(rows),180);self.assertTrue(all(x['occluder']=='CY' for x in rows if x['material']=='osl'))
 def test_exact32_secondary(self):
  self.assertEqual({tuple(x[k] for k in ('node_policy','path','visible','effect')) for x in c.secondary_coordinates()},strict.expected_secondary_matrix())
 def test_all8_parents_C_children_preserved(self):
  x=c.catalog();self.assertEqual(tuple(x['required_cases']),strict.P1_TESTS);self.assertEqual(set(x['required_subcases']),set(strict.P1_SUBCASE_IDS))
 def test_all_required_domains_are_inventory_not_fake_execution(self):
  x=c.catalog();self.assertFalse(x['p1_complete']);self.assertFalse(x['acceptance_manifest']);self.assertEqual(len(x['cases']),226);self.assertTrue(all(not r['formal_renderer_implemented'] and r['formal_positive_required'] for r in x['cases']))
 def test_secondary_actual_two_observers_and_all48(self):
  rows=[r for r in c.catalog()['cases'] if r['fixture_builder']=='secondary'];self.assertEqual(len(rows),32);self.assertTrue(all(r['observers']==2 and r['animated'] and r['frames']==list(range(1,49)) for r in rows))
 def test_8_prescribed48_shadow_dynamics(self):
  rows=[r for r in c.catalog()['cases'] if r['coordinates']['domain']=='shadow_dynamic'];self.assertEqual({(r['coordinates']['material'],r['coordinates']['shadow_policy']) for r in rows},{(m,p) for m in ('hair','true_displacement','colored_transparent','osl') for p in c.POLICIES});self.assertTrue(all(r['frames']==list(range(1,49)) for r in rows))
 def test_no_silent_missing_family_dummy(self):
  rows=[r for r in c.catalog()['cases'] if not r['fixture_implemented']];self.assertEqual(len(rows),6);self.assertEqual({r['fixture_builder'] for r in rows},{'legacy','nodes','ownership','geometry','media_time','faults'})
 def test_catalog_never_execution_manifest_ALL(self):
  with self.assertRaises(strict.SpecError):strict.validate_manifest(c.catalog(),{},'ALL',False)
 def test_unknown_case_not_success(self):
  with self.assertRaises(ValueError):c.fixture_case('unknown')
 def test_all_case_ids_unique(self):
  rows=c.catalog()['cases'];self.assertEqual(len(rows),len({r['id'] for r in rows}));self.assertTrue(all(len(r['id'])<=128 for r in rows))
 def test_catalog_cli_nonacceptance_exit(self):
  out=self.root/'catalog';self.assertEqual(c.main(['--action','catalog','--out',str(out)]),2);x=json.loads((out/'catalog.json').read_text(encoding='utf8'));self.assertFalse(x['acceptance_manifest']);self.assertFalse(x['p1_complete'])
 def test_missing_whole_renderer_fails_NOT_IMPLEMENTED(self):
  manifest=self.root/'manifest.json';manifest.write_text(json.dumps(dict(cases=[dict(id='actual_case')])),encoding='utf8');out=self.root/'phase';code=c.main(['--out',str(out),'--hybrid-stage-phase','candidate','--hybrid-stage-case','actual_case','--hybrid-stage-manifest',str(manifest),'--hybrid-stage-thresholds','not-used']);self.assertEqual(code,17);x=json.loads((out/'results.json').read_text(encoding='utf8'));self.assertEqual(x['status'],'NOT_IMPLEMENTED');self.assertFalse(x['renderer_called']);self.assertFalse(x['formal_quality_accepted'])
 def test_no64_probe_downgrade(self):
  out=self.root/'probe';code=c.main(['--out',str(out),'--case',c.catalog()['cases'][0]['id'],'--samples','64']);self.assertEqual(code,17);self.assertEqual(json.loads((out/'results.json').read_text(encoding='utf8'))['status'],'FAILED')
 def test_nonformal_seed11_not_labelled_formal(self):
  out=self.root/'seed';self.assertEqual(c.main(['--out',str(out),'--case',c.catalog()['cases'][0]['id'],'--seed','11']),17)
 def test_missing_builder_rejects_not_fakes(self):
  row=next(r for r in c.catalog()['cases'] if not r['fixture_implemented']);out=self.root/'family';self.assertEqual(c.main(['--out',str(out),'--case',row['id']]),17);self.assertFalse(json.loads((out/'results.json').read_text(encoding='utf8'))['renderer_called'])
 def test_static_frame_not_declared_fails_before_Blender(self):
  out=self.root/'bad_frame';self.assertEqual(c.main(['--out',str(out),'--case',c.catalog()['cases'][0]['id'],'--frame','2']),17);x=json.loads((out/'results.json').read_text(encoding='utf8'));self.assertEqual(x['status'],'FAILED');self.assertIn('Frame not declared',x['error']);self.assertFalse(x['renderer_called'])
 def test_second_observer_not_declared_for_shadow(self):
  out=self.root/'bad_observer';self.assertEqual(c.main(['--out',str(out),'--case',c.catalog()['cases'][0]['id'],'--observer','1']),17);self.assertIn('Observer not declared',json.loads((out/'results.json').read_text(encoding='utf8'))['error'])
 def test_source_ctest_registration_is_only_fixture_protocol(self):
  source=(T/'CMakeLists.txt').read_text(encoding='utf8');self.assertIn('hybrid_p1_interaction_catalog_guards',source);self.assertIn('hybrid_p1_canonical_fixture_inputs',source);self.assertIn('HybridP1FixtureInput',source)
 def test_existing_out_no_overwrite(self):
  out=self.root/'existing';out.mkdir();(out/'keep.txt').write_text('KEEP',encoding='utf8')
  with self.assertRaises(FileExistsError):c.main(['--action','catalog','--out',str(out)])
  self.assertEqual((out/'keep.txt').read_text(encoding='utf8'),'KEEP')
def main():
 global ROOT
 p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out',type=Path);g.add_argument('--out-root',type=Path);a=p.parse_args()
 ROOT=a.out.resolve() if a.out else a.out_root.resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);ROOT.mkdir(parents=True,exist_ok=False)
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Guards))
 sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
 report=dict(status='PASS_SYNTHETIC_CATALOG_GUARDS_NOT_RENDER_OR_P1' if result.wasSuccessful() else 'FAILED',p1_complete=False,formal_quality_accepted=False,renderer_called=False,scope='Host-only canonical inventory/registration/quality/fail-closed guards. No Blender/render/BSDF execution or ALL acceptance.',tests=result.testsRun,failures=[str(x[0])+'\n'+x[1] for x in result.failures],errors=[str(x[0])+'\n'+x[1] for x in result.errors],generator_sha256=sha(T/'hybrid_p1_interactions.py'),test_script_sha256=sha(__file__),cmake_sha256=sha(T/'CMakeLists.txt'))
 (ROOT/'results.json').write_text(json.dumps(report,indent=2),encoding='utf8');return 0 if result.wasSuccessful() else 1
if __name__=='__main__':raise SystemExit(main())
