"""65 real area lights, to force original native VSM overflow update rounds.
Preserves the complete original scene and quality; adds64 actual lamp objects
with independent data/identity. Not a 64-layer/quality test or full P1.
"""
import hashlib,importlib.util
from pathlib import Path
BASE=Path(__file__).with_name('hybrid_p1_sss_shadow_domain_fixture.py')
BASE_SHA256='ee1d6877b51ce6dfa6d126dceaeb1e0288bb80ae95a11325f3f51174958a1d4d'
if hashlib.sha256(BASE.read_bytes()).hexdigest()!=BASE_SHA256:raise RuntimeError('Original shadow-domain fixture changed')
spec=importlib.util.spec_from_file_location('unaltered_65_real_lamp_scene',BASE);domain=importlib.util.module_from_spec(spec);spec.loader.exec_module(domain)
original=domain.original
CASES=original.CASES
def build(case,engine='BLENDER_EEVEE'):
 import bpy
 scene=domain.build(case,engine);lamp=bpy.data.objects['OriginalAreaLight']
 for i in range(64):
  ob=lamp.copy();ob.data=lamp.data.copy();ob.name='AdditionalNativeArea'+str(i);ob.data.name='AdditionalNativeAreaData'+str(i);scene.collection.objects.link(ob)
  ob.location.x+=(i%8-3.5)*.002;ob.location.y+=(i//8-3.5)*.002
  ob.rotation_euler=(-ob.location).to_track_quat('-Z','Y').to_euler()
 lamps=[ob for ob in scene.objects if ob.type=='LIGHT'];assert len(lamps)==65 and all(ob.data.type=='AREA' and ob.data.energy==300 and ob.data.shape=='SQUARE' and abs(ob.data.size-.3)<1e-6 for ob in lamps)
 assert scene.world is None and scene.cycles.samples==scene.eevee.taa_render_samples==64 and scene.cycles.max_bounces==12 and scene.cycles.transparent_max_bounces==16 and scene.render.resolution_x==scene.render.resolution_y==16
 scene['blenderpp_source_shadow_component_native_area_light_count']=65
 return scene
