"""Independent shadow-domain fixture: unchanged original SSS geometry/settings.
Only the caster diffuse albedo is calibrated to analytic zero in BOTH backends.
The original Diffuse node remains active and its shadow graph stays original.
This removes an invalid all-EV-vs-CY *camera-lighting* oracle at four non-SSS
texels; no texel is masked/skipped and every fullRGBA32 component is compared.
The original fixture and its failed uncalibrated experiment remain untouched.
This is NOT a claim that CY diffuse radiance must equal EEVEE diffuse radiance.
"""
import hashlib,importlib.util
from pathlib import Path
BASE_FIXTURE_SHA256='ebb2f99189380751e48c5c9b70a8ad62a9abc8b5ab8e9940b52efce49e4a0a83'
BASE_FIXTURE=Path(__file__).with_name('hybrid_p1_sss_fixture.py')
if hashlib.sha256(BASE_FIXTURE.read_bytes()).hexdigest()!=BASE_FIXTURE_SHA256:
 raise RuntimeError('Original full SSS fixture changed; cannot silently reuse calibration')
spec=importlib.util.spec_from_file_location('complete_unmodified_original_SSS_fixture',BASE_FIXTURE)
original=importlib.util.module_from_spec(spec);spec.loader.exec_module(original)
def build(case,engine='BLENDER_EEVEE'):
 import bpy
 scene=original.build(case,engine)
 material=bpy.data.materials['OriginalOpaqueBlocker']
 diffuse=next(n for n in material.node_tree.nodes if n.bl_idname=='ShaderNodeBsdfDiffuse')
 diffuse.inputs['Color'].default_value=(0.,0.,0.,1.)
 scene['blenderpp_explicit_shadow_only_camera_albedo_calibration']=True
 return scene
