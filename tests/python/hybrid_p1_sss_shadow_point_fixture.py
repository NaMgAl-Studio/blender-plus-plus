"""Original Source SSS shadow component with a real POINT lamp.
Retains original16/64/12/16, every mesh/material, world=None and camera/SSS.
This additional scoped lamp fixture is NOT canonical T03/dual180 acceptance.
"""
import hashlib,importlib.util
from pathlib import Path
BASE=Path(__file__).with_name('hybrid_p1_sss_shadow_domain_fixture.py')
BASE_SHA256='ee1d6877b51ce6dfa6d126dceaeb1e0288bb80ae95a11325f3f51174958a1d4d'
if hashlib.sha256(BASE.read_bytes()).hexdigest()!=BASE_SHA256:raise RuntimeError('Original shadow-domain fixture changed')
spec=importlib.util.spec_from_file_location('unchanged_source_shadow_domain',BASE);domain=importlib.util.module_from_spec(spec);spec.loader.exec_module(domain)
original=domain.original
CASES=original.CASES
def build(case,engine='BLENDER_EEVEE'):
 import bpy
 scene=domain.build(case,engine)
 lamp=bpy.data.objects['OriginalAreaLight']
 lamp.data.type='POINT'
 lamp.data.energy=1000.0
 lamp.data.shadow_soft_size=0.1
 scene['blenderpp_source_shadow_component_lamp']='POINT'
 assert scene.world is None and scene.cycles.samples==scene.eevee.taa_render_samples==64
 assert scene.cycles.max_bounces==12 and scene.cycles.transparent_max_bounces==16
 assert scene.render.resolution_x==scene.render.resolution_y==16
 return scene
