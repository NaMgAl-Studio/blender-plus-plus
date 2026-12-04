"""Synthetic identity/streaming guards only; not a renderer/P1 test."""
import argparse,copy,datetime,hashlib,importlib.util,json,math
from pathlib import Path
import unittest,uuid
p=Path(__file__).with_name('modules')/'hybrid_shadow_sample_identity.py';spec=importlib.util.spec_from_file_location('full_shadow_identity',p);h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
ROOT=None
class Guards(unittest.TestCase):
 def setUp(self):self.root=ROOT/self._testMethodName;self.root.mkdir()
 def row(self,name='LightA',index=0,count=1):
  sample=dict(shadow_policy_id=0,shadow_policy_version=1,shadow_owner=1,light_source_id=(name,name+'Data','',False,(0,)*8),native_light_type=20,domain_flags=0,native_ray_index=index,native_ray_count=count,original_map_hit=False,native_light_color_magnitude=300.,length=2.,origin=[1.,2.,3.],direction=[0.,0.,1.],joint_visibility=[1.,1.,1.])
  return [1,2,('Plane','',False,(0,)*8),0,'OriginalSSS',sample]
 def capture(self,n=64):
  return dict(mode='RENDER',expected=[dict(full_uint64=(1<<64)-1,name='\u4e2d\u6587')],expected_lights=[dict(full_uint64=(1<<64)-2)],results=[dict(pixel=[8,7,i],epoch=(1<<64)-3,events=[dict(token=(1<<64)-4)]) for i in range(n)])
 def stream(self,value,chunk=7):
  f=self.root/'capture.json';f.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
  with h.CaptureResultStream(f,chunk) as s:return s.header,list(s)
 def malformed(self,text):
  f=self.root/'malformed.json';f.write_text(text,encoding='utf8')
  with self.assertRaises((ValueError,json.JSONDecodeError)):
   with h.CaptureResultStream(f,7) as s:list(s)
 def test_distinct_full_light_order_irrelevant_not_payload_sorted(self):
  a=self.row();b=self.row('LightB');self.assertEqual(h.full_request_map([a,b]),h.full_request_map([b,a]))
 def test_full_request_payload_preserved(self):
  a=self.row();b=copy.deepcopy(a);b[-1]['direction'][0]=.01;self.assertNotEqual(h.full_request_map([a]),h.full_request_map([b]));self.assertEqual(h.full_request_identity(a),h.full_request_identity(b))
 def test_original_map_hit_difference_not_ignored(self):
  a=self.row();b=copy.deepcopy(a);b[-1]['original_map_hit']=True;self.assertNotEqual(h.full_request_map([a]),h.full_request_map([b]))
 def test_joint_visibility_difference_not_ignored(self):
  a=self.row();b=copy.deepcopy(a);b[-1]['joint_visibility'][0]=.2;self.assertNotEqual(h.full_request_map([a]),h.full_request_map([b]))
 def test_duplicate_identical_requests_rejected_not_deduplicated(self):
  a=self.row()
  with self.assertRaises(ValueError):h.full_request_map([a,copy.deepcopy(a)])
 def test_duplicate_key_different_payload_rejected(self):
  a=self.row();b=copy.deepcopy(a);b[-1]['origin'][1]=9.
  with self.assertRaises(ValueError):h.full_request_map([a,b])
 def test_same_source_native_ray_indices_distinct(self):
  a=self.row(index=0,count=2);b=self.row(index=1,count=2);self.assertEqual(len(h.full_request_map([b,a])),2)
 def test_source_full_instance_pid_not_collapsed(self):
  a=self.row();b=copy.deepcopy(a);b[-1]['light_source_id']=('LightA','LightAData','ActualParent',True,(123,0,0,0,0,0,0,0));self.assertNotEqual(h.full_request_identity(a),h.full_request_identity(b))
 def test_receiver_full_instance_pid_not_collapsed(self):
  a=self.row();b=copy.deepcopy(a);b[2]=('Plane','Parent',True,(42,0,0,0,0,0,0,0));self.assertNotEqual(h.full_request_identity(a),h.full_request_identity(b))
 def test_numeric_source_not_first_seen_name(self):
  a=self.row();a[-1]['light_source_id']=(1<<64)-1
  with self.assertRaises(ValueError):h.full_request_map([a])
 def test_unknown_world_source_rejected(self):
  a=self.row();a[-1]['light_source_id']=('WORLD_GUESS',2)
  with self.assertRaises(ValueError):h.full_request_map([a])
 def test_native_sample_integer_not_float_or_bool(self):
  for value in (1.,True):
   a=self.row();a[-1]['native_ray_count']=value
   with self.subTest(value=value),self.assertRaises(ValueError):h.full_request_map([a])
 def test_nonfinite_native_payload_rejected(self):
  for value in (float('nan'),float('inf')):
   a=self.row();a[-1]['joint_visibility'][0]=value
   with self.subTest(value=value),self.assertRaises(ValueError):h.full_request_map([a])
 def test_additional_payload_field_not_removed(self):
  a=self.row();b=copy.deepcopy(a);b[-1]['future_native_state']=19;self.assertNotEqual(h.full_request_map([a]),h.full_request_map([b]))
 def test_map_is_value_owned_not_late_mutable_reference(self):
  a=self.row();mapped=h.full_request_map([a]);a[-1]['direction'][0]=.2;self.assertEqual(next(iter(mapped.values()))[-1]['direction'][0],0.)
 def test_normalized_event_keeps_all_other_state(self):
  a=self.row();event=dict(joint_samples_and_receivers=[a],native_state=(1<<64)-1,other=[1,2]);mapped=h.normalize_event_samples(event);self.assertEqual(mapped['native_state'],(1<<64)-1);self.assertEqual(mapped['other'],[1,2])
 def test_stream_all64_uint64_unicode_chunk_boundaries(self):
  d=self.capture();header,rows=self.stream(d);self.assertEqual(header,{k:v for k,v in d.items() if k!='results'});self.assertEqual(rows,d['results']);self.assertEqual(rows[0]['epoch'],(1<<64)-3)
 def test_stream_more_than64_never_truncates(self):
  d=self.capture(65);header,rows=self.stream(d);self.assertEqual(len(rows),65)
 def test_empty_results_not_invented(self):
  self.assertEqual(self.stream(self.capture(0))[1],[])
 def test_missing_results_rejected(self):self.malformed('{"mode":"RENDER","expected":[],"expected_lights":[]}')
 def test_truncated_result_rejected(self):self.malformed('{"mode":"RENDER","expected":[],"expected_lights":[],"results":[{"uid":18446744073709551615')
 def test_duplicate_json_result_key_rejected(self):self.malformed('{"mode":"RENDER","expected":[],"expected_lights":[],"results":[{"uid":1,"uid":2}]}')
 def test_missing_comma_rejected(self):self.malformed('{"mode":"RENDER","expected":[],"expected_lights":[],"results":[{} {}]}')
 def test_trailing_comma_rejected(self):self.malformed('{"mode":"RENDER","expected":[],"expected_lights":[],"results":[{},]}')
 def test_extra_trailing_data_rejected(self):self.malformed('{"mode":"RENDER","expected":[],"expected_lights":[],"results":[{}]}garbage')
 def test_nonfinite_json_and_overflow_rejected(self):
  for value in ('NaN','Infinity','1e309'):
   with self.subTest(value=value):self.malformed('{"mode":"RENDER","expected":[],"expected_lights":[],"results":[{"v":'+value+'}]}')
 def test_unknown_header_not_silently_ignored(self):self.malformed('{"mode":"RENDER","expected":[],"expected_lights":[],"extra":1,"results":[]}')
 def test_stream_hash_covers_whole_file(self):
  d=self.capture();f=self.root/'hash.json';f.write_text(json.dumps(d),encoding='utf8');self.assertEqual(h.sha_file(f),hashlib.sha256(f.read_bytes()).hexdigest())

def main():
 global ROOT
 parser=argparse.ArgumentParser();g=parser.add_mutually_exclusive_group(required=True);g.add_argument('--out');g.add_argument('--out-root');a=parser.parse_args();ROOT=Path(a.out).resolve() if a.out else Path(a.out_root).resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);ROOT.mkdir(parents=True,exist_ok=False)
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Guards));report=dict(status='PASS_SYNTHETIC_FULL_SHADOW_IDENTITY_AND_LOSSLESS_STREAM_GUARDS_NOT_RENDER_OR_P1' if result.wasSuccessful() else 'FAILED',scope='Pure synthetic evidence helper guards only; not renderer/native shadow/actual65view acceptance/P1.',p1_complete=False,tests=result.testsRun,failures=[str(t)+'\n'+e for t,e in result.failures],errors=[str(t)+'\n'+e for t,e in result.errors],helper_sha256=h.sha_file(p),test_sha256=h.sha_file(__file__));(ROOT/'results.json').write_text(json.dumps(report,indent=2),encoding='utf8');return 0 if result.wasSuccessful() else 1
if __name__=='__main__':raise SystemExit(main())
