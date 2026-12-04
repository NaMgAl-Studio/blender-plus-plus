"""Real world and real native sphere-probe publication inputs. NOT formal P1.
Retains the frozen full64/16x16/12+16 world fixture, with no approximation or
probe-resolution reduction. Native sphere probes are non-surface scene entities.
"""
import hashlib
import importlib.util
from pathlib import Path
import bpy
BASE=Path(__file__).with_name('hybrid_p1_world_fixture_v2.py')
if hashlib.sha256(BASE.read_bytes()).hexdigest()!='0917d132d22e7064854e9dff75e782cb27b0bda2c35fe15cc1858db3145b23c9':
    raise RuntimeError('Frozen world fixture changed')
spec=importlib.util.spec_from_file_location('unchanged_real_probe_world_inputs',BASE)
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
CASES=('world','sphere')
PIXELS,SAMPLES=base.PIXELS,base.SAMPLES

def build(case,hybrid=False):
    if case not in CASES: raise ValueError(case)
    scene=base.build('ev_world_diffuse',hybrid)
    if case=='sphere':
        data=bpy.data.lightprobes.new('ActualNativeSphereProbe',type='SPHERE')
        data.influence_distance=4.;data.clip_start=.1;data.clip_end=100.
        ob=bpy.data.objects.new('ActualNativeSphereProbe',data)
        ob.location=(0.,0.,1.);scene.collection.objects.link(ob)
    return scene

def settings(scene):
    return dict(base.settings(scene),native_probe_resolution=scene.eevee.gi_cubemap_resolution,
                native_probes=[dict(name=ob.name,type=ob.data.type,position=list(ob.location),
                    clip_start=ob.data.clip_start,clip_end=ob.data.clip_end,
                    influence=ob.data.influence_distance) for ob in scene.objects if ob.type=='LIGHT_PROBE'])
