"""New candidate ordinary EEVEE SSS compatibility against frozen stock6 images.
Not mixed/actualCYparent/formalquality/fullP1. No pixels/samples/settings omitted.
"""
import argparse,hashlib,importlib.util,json,math,sys,traceback
from pathlib import Path
import bpy
p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--reference',required=True);p.add_argument('--fixture',required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def values(p):
    im=bpy.data.images.load(str(p),check_existing=False);v=list(im.pixels);assert tuple(im.size)==(16,16) and all(math.isfinite(x) for x in v);bpy.data.images.remove(im);return v
ref=json.loads(Path(a.reference).read_text(encoding='utf-8'));r=dict(status='RUNNING',scope='Ordinary default EV SSS all6 original images only; not mixed/formalquality/fullP1',binary_sha256=sha(bpy.app.binary_path),checks=[],captures=[])
def check(n,v):
    r['checks'].append(dict(name=n,passed=bool(v)))
    if not v:raise AssertionError(n)
try:
    check('stock_original_baseline_frozen',ref['status']=='CAPTURED_UNMODIFIED_STOCK_SSS_COMPONENT_REFERENCES_NOT_P1' and sha(ref['binary'])==ref['binary_sha256'] and ref['binary_sha256']!=r['binary_sha256'])
    check('exact_independent_inputs',sha(a.fixture)==ref['fixture_sha256']);spec=importlib.util.spec_from_file_location('frozen_sss_baseline_inputs',a.fixture);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
    check('all_six_cases',[q['name'] for q in ref['cases']]==list(f.CASES))
    for q in ref['cases']:
        name=q['name'];check(name+'_original_EXR_frozen',sha(q['exr'])==q['exr_sha256']);s=f.build(name);exr=root/(name+'.exr');s.render.filepath=str(exr);bpy.ops.render.render(write_still=True);v=values(exr);expected=values(q['exr']);r['captures'].append(dict(name=name,path=str(exr),sha256=sha(exr)))
        check(name+'_all_original_Film_pixels_bitwise_float_equal',v==expected)
        check(name+'_original_engine_graph_samples_bounces_extent',s.render.engine=='BLENDER_EEVEE' and s.cycles.samples==s.eevee.taa_render_samples==64 and s.render.resolution_x==s.render.resolution_y==16 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16)
    r['status']='PASS_ORDINARY_EEVEE_SSS_STOCK6_EXACT_FILM_NOT_FULL_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
    r.update(pass_count=sum(q['passed'] for q in r['checks']),script_sha256=sha(__file__),reference_sha256=sha(a.reference));(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf-8');print('BLENDERPP_SSS_BASELINE',r['status'],r['pass_count'])
