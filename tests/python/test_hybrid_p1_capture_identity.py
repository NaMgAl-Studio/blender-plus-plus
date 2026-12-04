import uuid
import datetime as dt
"""Exact native payload identity guards, synthetic mutations only."""
import argparse,copy,hashlib,importlib.util,json,unittest
from pathlib import Path
T=Path(__file__).parent
spec=importlib.util.spec_from_file_location('capture_identity',T/'modules/hybrid_p1_capture_identity.py');g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
LEFT=RIGHT=None
class Guards(unittest.TestCase):
 def setUp(self):self.a=copy.deepcopy(LEFT);self.b=copy.deepcopy(RIGHT)
 def reject(self):
  with self.assertRaises(AssertionError):g.exact_native_payload(self.a,self.b)
 def test_actual_native_results_identical_only_local_node_ids_differ(self):self.assertTrue(g.exact_native_payload(self.a,self.b)['native_payload_and_geometry_exact'])
 def test_float_node_ID_rejected(self):self.b['snapshot']['materials'][0]['output_identifier']=1.;self.reject()
 def test_bool_node_ID_rejected(self):self.b['snapshot']['materials'][0]['output_identifier']=True;self.reject()
 def test_zero_node_ID_rejected(self):self.b['snapshot']['materials'][0]['output_identifier']=0;self.reject()
 def test_overflow_node_ID_rejected(self):self.b['snapshot']['materials'][0]['output_identifier']=1<<31;self.reject()
 def test_changed_selected_target_rejected(self):self.b['snapshot']['materials'][0]['output_target']=2;self.reject()
 def test_changed_backend_rejected(self):self.b['snapshot']['materials'][0]['backend']=2;self.reject()
 def test_changed_node_profile_rejected(self):self.b['snapshot']['materials'][0]['node_semantics']=1;self.reject()
 def test_changed_material_identity_rejected(self):self.b['snapshot']['materials'][0]['id']='1';self.reject()
 def test_changed_material_name_rejected(self):self.b['snapshot']['materials'][0]['name']='other';self.reject()
 def test_changed_epoch_rejected(self):self.b['snapshot']['epoch']=str(int(self.b['snapshot']['epoch'])+1);self.reject()
 def test_changed_triangle_primitive_rejected(self):self.b['snapshot']['triangles'][0]['primitive_id']='1';self.reject()
 def test_any_Film_float_change_rejected(self):self.b['results'][0]['combined'][0]+=1e-12;self.reject()
 def test_any_native_RNG_change_rejected(self):self.b['results'][0]['events'][0]['rng_pixel']+=1;self.reject()
 def test_numeric_type_change_RNG_rejected(self):self.b['results'][0]['events'][0]['rng_pixel']=float(self.b['results'][0]['events'][0]['rng_pixel']);self.reject()
 def test_signed_zero_change_Film_rejected(self):self.b['results'][0]['contribution_ledger']['records'][0]['delta'][0]=-0.;self.reject()
 def test_bool_to_integer_change_rejected(self):self.b['results'][0]['events'][0]['native_state_untouched']=1;self.reject()
 def test_missing_parent_rejected(self):self.b['results'].pop();self.reject()
 def test_extra_capture_field_rejected(self):self.b['extra']='not_allowed';self.reject()
 def test_global_identifier_stripping_not_permitted(self):self.b['results'][0]['output_identifier']=123;self.reject()
def synthetic_capture():
 event=dict(rng_pixel=123,native_state_untouched=True)
 query=dict(combined=[1.,0.,0.,1.],events=[event],contribution_ledger=dict(records=[dict(delta=[0.,0.,0.,0.])]))
 value=dict(snapshot=dict(epoch='1',materials=[dict(id='9007199254740993',name='SyntheticMaterial',backend=1,output_target=1,node_semantics=0,output_identifier=19)],triangles=[dict(primitive_id='9007199254740995')]),results=[copy.deepcopy(query) for _ in range(192)])
 right=copy.deepcopy(value);right['snapshot']['materials'][0]['output_identifier']=23
 return value,right
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--left',type=Path);p.add_argument('--right',type=Path);group=p.add_mutually_exclusive_group(required=True);group.add_argument('--out',type=Path);group.add_argument('--out-root',type=Path);a=p.parse_args();
 if bool(a.left)!=bool(a.right):p.error('--left and --right must be supplied together')
 LEFT,RIGHT=(json.loads(a.left.read_text(encoding='utf8')),json.loads(a.right.read_text(encoding='utf8'))) if a.left and a.right else synthetic_capture();out=a.out.resolve() if a.out else a.out_root.resolve()/(dt.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False);result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Guards));r=dict(test_script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),guard_module_sha256=hashlib.sha256(Path(g.__file__).read_bytes()).hexdigest(),status='PASS_SYNTHETIC_EXACT_NATIVE_IDENTITY_GUARDS_NOT_RENDER_OR_P1' if result.wasSuccessful() else 'FAILED',p1_complete=False,tests=result.testsRun,failures=[str(x[0])+'\n'+x[1] for x in result.failures],errors=[str(x[0])+'\n'+x[1] for x in result.errors],left_sha256=hashlib.sha256(a.left.read_bytes()).hexdigest() if a.left else None,right_sha256=hashlib.sha256(a.right.read_bytes()).hexdigest() if a.right else None,guard_inputs='ACTUAL_RETAINED_CAPTURE_NOT_RENDER_ACCEPTANCE' if a.left and a.right else 'SYNTHETIC_ONLY');(out/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');raise SystemExit(0 if result.wasSuccessful() else 1)
