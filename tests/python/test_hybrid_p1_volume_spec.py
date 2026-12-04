import uuid
import datetime as dt
"""Host-only independent analytic volume spec guards, NOT render acceptance."""
import argparse,datetime,hashlib,importlib.util,json,math,sys,unittest
from pathlib import Path
T=Path(__file__).parent
spec=importlib.util.spec_from_file_location('volume_spec',T/'modules/hybrid_p1_volume_spec.py')
v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v)
class Guards(unittest.TestCase):
 def test_exact_quality_domain(self):
  self.assertEqual((v.WIDTH,v.HEIGHT),(512,512));self.assertEqual(v.SEEDS,(0,1,17,42,65535));self.assertEqual(v.SAMPLES,(256,1024))
 def test_all_five_cases(self):self.assertEqual(len(v.CASES),5);self.assertEqual(len(set(v.CASES)),5)
 def test_unknown_case_fails(self):
  with self.assertRaises(ValueError):v.recipe('absorption_fake')
 def test_native_float_color_not_wrong_extinction_color(self):
  x=v.recipe('single_outside')['boxes'][0];self.assertEqual(x['absorption_color'],(v.f32(.8),.5,0.));self.assertEqual(x['sigma_from_original_float_inputs'],(v.f32(1-v.f32(.8)),.5,1.))
 def test_true_two_metre_outside(self):
  for b in v.recipe('overlap_outside')['boxes']:self.assertEqual(b['axial_length_from_actual_near_clip'],2.)
 def test_inside_starts_on_native_near_clip_not_camera_origin(self):
  x=v.recipe('overlap_inside');self.assertEqual([b['axial_length_from_actual_near_clip'] for b in x['boxes']],[1-v.f32(.1),.75-v.f32(.1)])
 def test_center_Beer_single(self):
  x=v.recipe('single_outside');self.assertEqual(v.ray_rgba(x,256.,256.),tuple(math.exp(-s*2) for s in x['boxes'][0]['sigma_from_original_float_inputs'])+(1.,))
 def test_overlapping_distinct_boundaries_and_sum(self):
  x=v.recipe('overlap_outside');a,b=x['boxes'];self.assertNotEqual(a['zmin'],b['zmin']);self.assertNotEqual(a['zmax'],b['zmax']);self.assertEqual(v.optical_depth_axial(x),tuple(2*(a['sigma_from_original_float_inputs'][c]+b['sigma_from_original_float_inputs'][c]) for c in range(3)))
 def test_vacuum_all_white_no_proxy_geometry(self):
  x=v.recipe('vacuum_outside');self.assertEqual(x['boxes'],[])
  for y in (0,255,511):
   for z in (0,255,511):self.assertEqual(v.ray_rgba(x,z+.5,y+.5),(1,1,1,1));self.assertEqual(v.filter_bounds(x,z,y),((1,1,1,1),(1,1,1,1)))
 def test_filter_full_support_contains_pixel_center(self):
  for case in v.CASES:
   x=v.recipe(case)
   for y in (0,127,255,511):
    for z in (0,127,255,511):
     lo,hi=v.filter_bounds(x,z,y);center=v.ray_rgba(x,z+.5,y+.5);self.assertTrue(all(a<=b<=c for a,b,c in zip(lo,center,hi)))
 def test_perspective_path_lengths_not_constant_L_at_edges(self):
  x=v.recipe('single_outside');self.assertLess(v.ray_rgba(x,.5,.5)[0],v.ray_rgba(x,256.,256.)[0])
 def test_full_xy_geometric_support_inside_boxes(self):
  for case in v.CASES:
   x=v.recipe(case)
   for b in x['boxes']:
    worst=(v.WIDTH*.5+v.FILTER_WIDTH)*v.SENSOR/(v.LENS*v.WIDTH)*(x['camera_z']-b['zmin']);self.assertLess(worst,b['xy_half_extent'])
 def test_reference_never_claims_mixed_execution(self):
  self.assertTrue(all(v.recipe(c)['hybrid_backend_intent_is_not_original_execution'] for c in v.CASES))
if __name__=='__main__':
 p=argparse.ArgumentParser();group=p.add_mutually_exclusive_group(required=True);group.add_argument('--out',type=Path);group.add_argument('--out-root',type=Path);a=p.parse_args();out=a.out.resolve() if a.out else a.out_root.resolve()/(dt.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False);r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Guards));d=dict(test_script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),status='PASS_SYNTHETIC_VOLUME_SPEC_GUARDS_NOT_RENDER_OR_P1' if r.wasSuccessful() else 'FAILED',tests=r.testsRun,p1_complete=False,formal_quality_accepted=False,renderer_called=False,scope='Host-only independently defined camera/Beer/nearclip/filter support input guards. Not actual images,threshold approval,volume adapter or phase acceptance.',failures=[str(x[0])+'\n'+x[1] for x in r.failures],errors=[str(x[0])+'\n'+x[1] for x in r.errors],spec_sha256=hashlib.sha256(Path(v.__file__).read_bytes()).hexdigest());(out/'results.json').write_text(json.dumps(d,indent=2),encoding='utf8');raise SystemExit(0 if r.wasSuccessful() else 1)
