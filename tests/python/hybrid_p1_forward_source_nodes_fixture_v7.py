"""Additional two-hit surface domain respecting ORIGINAL screen hit positions.
Screen Raycast reports a projected screen-depth position, not an analytic
triangle intersection. V5/V6 failures and original first-hit diagnostics stay.
Only auxiliary input bounds change; no colors/thresholds/shaders are fitted.
"""
import hashlib,importlib.util
from pathlib import Path
import bpy
BASE=Path(__file__).with_name('hybrid_p1_forward_source_nodes_fixture_v6.py')
if hashlib.sha256(BASE.read_bytes()).hexdigest()!='8bd979772d19ede43d9cb07470a993d1ff06921c5d4b3f22f4b7a824585929a6':raise RuntimeError('V6 changed')
spec=importlib.util.spec_from_file_location('retained_v6_screen_input',BASE);base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
PIXELS,TARGET,CASES,MARKER,MARKERS=base.PIXELS,base.TARGET,base.CASES,base.MARKER,base.MARKERS
POSITIVE_PANEL,SECOND_PANEL=base.POSITIVE_PANEL,base.SECOND_PANEL

def build(mode,case,hybrid=False,profile='SOURCE_COMPATIBLE',marker=True):
 s=base.build(mode,case,hybrid,profile,marker=marker)
 if case=='nested' and marker:
  ob=bpy.data.objects[SECOND_PANEL];lo,hi=(.55,1.1) if mode=='mirror' else (.4,.95)
  before=[v.co.y for v in ob.data.vertices];oldlo=min(before)
  for v in ob.data.vertices:v.co.y=lo if v.co.y==oldlo else hi
  ob.data.update()
 s['original_screen_hit_domain_auxiliary']=case=='nested' and marker
 bpy.context.view_layer.update();return s

def settings(s):return dict(base.settings(s),original_screen_hit_domain_auxiliary=bool(s['original_screen_hit_domain_auxiliary']))
def witness(s):return base.witness(s)
