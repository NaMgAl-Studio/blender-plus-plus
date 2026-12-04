import uuid
import datetime as dt
"""Synthetic mutation guards on an actual retained native refusal, not rendering."""
import argparse,copy,hashlib,importlib.util,json,sys,unittest
from pathlib import Path
T=Path(__file__).parent
spec=importlib.util.spec_from_file_location('negative_guard',T/'modules/hybrid_p1_source_negative_dependency.py');g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
DATA=None
class Guards(unittest.TestCase):
 def setUp(self):
  self.data=copy.deepcopy(DATA);self.q=self.data['results'][128];self.e=next(e for e in self.q['events'] if e['backend']==1 and not e['shadow_event'])
 def check_guard(self,profile='ENHANCED',refusal='NativeForwardViewOrderedScreenOrHoldoutServiceUnavailable'):
  return g.validate_dependency_refusal(self.q,self.e,self.data['snapshot'],profile,refusal,'ActualForwardNodeTarget',('NativeSourceScreenMarker','AdditionalSourceScreenIntersectionPanel'))
 def reject(self):
  with self.assertRaises(AssertionError):self.check_guard()
 def test_actual_named_fail_closed_refusal(self):self.assertTrue(self.check_guard())
 def test_Source_positive_never_accepted_as_dependency_negative(self):
  with self.assertRaises(AssertionError):self.check_guard(profile='SOURCE_COMPATIBLE')
 def test_wrong_requested_negative_never_accepted(self):
  with self.assertRaises(AssertionError):self.check_guard(refusal='OtherFailure')
 def test_arbitrary_exception_not_accepted(self):self.q['status']=self.e['status']='DeviceLost';self.reject()
 def test_foreign_named_dependency_not_accepted(self):self.q['status']=self.e['status']='HybridRasterOrderedDependencyOrVolumeNotConnected:MAOther';self.reject()
 def test_missing_actual_Enhanced_target_not_accepted(self):
  next(m for m in self.data['snapshot']['materials'] if m['name']=='ActualForwardNodeTarget')['node_semantics']=0;self.reject()
 def test_marker_material_not_relabelled(self):self.e['material_id']=int(self.data['snapshot']['materials'][0]['id']);self.reject()
 def test_rounded_identity_not_accepted(self):self.e['instance_id']=float(self.e['instance_id']);self.reject()
 def test_successful_combined_not_hidden(self):self.q['combined']=[1,0,0,1];self.reject()
 def test_resumed_state_not_hidden(self):self.e['resumed_once']=True;self.reject()
 def test_mutated_state_not_hidden(self):self.e['native_state_untouched']=False;self.reject()
 def test_fake_forward_execution_not_accepted(self):self.e['forward_query']['evaluated']=True;self.reject()
 def test_fake_deferred_execution_not_accepted(self):self.e['deferred_query']['evaluated']=True;self.reject()
 def test_wrong_forward_key_not_accepted(self):self.e['forward_query']['actual_gpu_key']=[1,0,0,0];self.reject()
 def test_fake_ready_resources_not_accepted(self):self.e['source_view_ready']=True;self.reject()
 def test_fake_SSS_not_accepted(self):self.e['native_subsurface_neighbourhood']=True;self.reject()
 def test_fake_node_replay_not_accepted(self):self.e['node_query_prefix_replayed']=True;self.reject()
 def test_duplicate_EV_commit_not_accepted(self):self.q['contribution_ledger']['records'][0]['estimator']=7;self.reject()
 def test_nonzero_Film_not_accepted(self):self.q['contribution_ledger']['records'][0]['delta']=[1e-20,0,0,0];self.reject()
 def test_empty_ledger_not_accepted(self):self.q['contribution_ledger']['records']=[];self.reject()
def synthetic_capture():
 target='ActualForwardNodeTarget';marker='AdditionalSourceScreenIntersectionPanel';reason='HybridRasterOrderedDependencyOrVolumeNotConnected:MA'+target
 event=dict(status=reason,backend=1,shadow_event=False,bounce=1,node_semantics=-1,instance_id=9007199254740993,primitive_id=1,material_id=2,native_state_untouched=True,resumed_once=False,forward_query=dict(version=1,requested=False,evaluated=False,shader_uuid=0,actual_gpu_key=[0,0,0,0]),deferred_query=dict(version=1,evaluated=False,shader_uuid=0,actual_gpu_key=[0,0,0,0]),source_view_ready=False,raster_uuid_keys_validated=0,source_view_primitive_bindings=[],native_subsurface_neighbourhood=False,subsurface_sample_len=0,node_query_submissions=0,node_query_prefix_replayed=False)
 query=dict(status=reason,combined=[0.,0.,0.,1.],events=[event],contribution_ledger=dict(records=[dict(estimator=1,delta=[0.,0.,0.,0.])]))
 return dict(snapshot=dict(materials=[dict(id='1',name=target,backend=1,node_semantics=1),dict(id='2',name=marker,backend=1,node_semantics=0)],instances=[dict(id='9007199254740993',name=marker)]),results=[copy.deepcopy(query) for _ in range(192)])
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--actual-capture',type=Path);group=p.add_mutually_exclusive_group(required=True);group.add_argument('--out',type=Path);group.add_argument('--out-root',type=Path);a=p.parse_args();DATA=json.loads(a.actual_capture.read_text(encoding='utf8')) if a.actual_capture else synthetic_capture();out=a.out.resolve() if a.out else a.out_root.resolve()/(dt.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False);result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Guards));r=dict(test_script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),guard_module_sha256=hashlib.sha256(Path(g.__file__).read_bytes()).hexdigest(),status='PASS_SYNTHETIC_EXACT_NEGATIVE_DEPENDENCY_GUARDS_NOT_RENDER_SUPPORT_OR_P1' if result.wasSuccessful() else 'FAILED',p1_complete=False,formal_quality_accepted=False,tests=result.testsRun,failures=[str(x[0])+'\n'+x[1] for x in result.failures],errors=[str(x[0])+'\n'+x[1] for x in result.errors],actual_capture_sha256=hashlib.sha256(a.actual_capture.read_bytes()).hexdigest() if a.actual_capture else None,guard_inputs='ACTUAL_RETAINED_FAILURE_NOT_RENDER_ACCEPTANCE' if a.actual_capture else 'SYNTHETIC_ONLY');(out/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');raise SystemExit(0 if result.wasSuccessful() else 1)
