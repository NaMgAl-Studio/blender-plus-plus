"""ADDITIONAL non-overlapping two-hit screen input domain.
Preserve failed V5 geometry. Its second panel intercepted the FIRST ray; bound
this distinct second surface between the two analytic ray crossing locations.
This changes geometry only, not original shaders/algorithms/thresholds.
"""
import hashlib, importlib.util
from pathlib import Path
import bpy
BASE = Path(__file__).with_name('hybrid_p1_forward_source_nodes_fixture_v5.py')
if hashlib.sha256(BASE.read_bytes()).hexdigest() != '64795f23e9e9cdcfb3fc34b51634b6dc0861f61729bf62f1a2ae158bee3c8f59':
    raise RuntimeError('Retained derivative/nested V5 fixture changed')
spec=importlib.util.spec_from_file_location('retained_v5_positive_input',BASE)
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
PIXELS,TARGET,CASES,MARKER,MARKERS=base.PIXELS,base.TARGET,base.CASES,base.MARKER,base.MARKERS
POSITIVE_PANEL,SECOND_PANEL=base.POSITIVE_PANEL,base.SECOND_PANEL

def build(mode,case,hybrid=False,profile='SOURCE_COMPATIBLE',marker=True):
    scene=base.build(mode,case,hybrid,profile,marker=marker)
    if case=='nested' and marker:
        panel=bpy.data.objects[SECOND_PANEL]
        for vertex in panel.data.vertices:
            if vertex.co.y > 1.4:vertex.co.y=1.4
        panel.data.update()
    scene['second_surface_bounded_against_first_ray']=case=='nested' and marker
    bpy.context.view_layer.update()
    return scene

def settings(scene):
    return dict(base.settings(scene),second_surface_nonoverlap=bool(scene['second_surface_bounded_against_first_ray']))

def witness(scene):
    return base.witness(scene)
