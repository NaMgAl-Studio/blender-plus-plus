"""Prepare the unchanged native shadow fixture as .blend before entering GUI.
read_factory_settings invalidates a running UI's context; it must run here in a
separate genuine background process, never inside the GUI render test. No native
radiance, expected Film, texture data or reference output is supplied to GUI.
"""
import argparse,datetime,hashlib,importlib.util,json,sys,traceback
from pathlib import Path
import bpy

def main():
 p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--fixture',required=True)
 a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
 sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
 r=dict(status='RUNNING',scope='Only original shader/geometry/settings fixture input preparation, no renderer outputs or acceptance.',p1_complete=False,checks=[],binary_sha256=sha(bpy.app.binary_path),fixture_sha256=sha(a.fixture),script_sha256=sha(__file__),at=datetime.datetime.now().astimezone().isoformat(),candidate_radiance_or_texture_inputs=False)
 def check(n,v):
  r['checks'].append(dict(name=n,passed=bool(v)))
  if not v:raise AssertionError(n)
 try:
  check('requires_background_fixture_preparation',bpy.app.background is True)
  spec=importlib.util.spec_from_file_location('unchanged_UI_shadow_fixture',a.fixture);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f);scene=f.build('root_uniform')
  mat=bpy.data.materials['OriginalOpaqueBlocker'];mat.hybrid_backend='CYCLES';mat.hybrid_node_semantics='SOURCE_COMPATIBLE';mat.use_transparent_shadow=True
  nodes,links=mat.node_tree.nodes,mat.node_tree.links;output=next(n for n in nodes if n.bl_idname=='ShaderNodeOutputMaterial');output.target='CYCLES';diffuse=next(n for n in nodes if n.bl_idname=='ShaderNodeBsdfDiffuse')
  transparent=nodes.new('ShaderNodeBsdfTransparent');transparent.inputs['Color'].default_value=(.2,.5,.8,1);mix=nodes.new('ShaderNodeMixShader');path=nodes.new('ShaderNodeLightPath');links.new(path.outputs['Is Shadow Ray'],mix.inputs[0]);links.new(diffuse.outputs[0],mix.inputs[1]);links.new(transparent.outputs[0],mix.inputs[2]);links.new(mix.outputs[0],output.inputs['Surface'])
  check('original_16_64_12_16_unchanged',scene.render.resolution_x==scene.render.resolution_y==16 and scene.render.resolution_percentage==100 and scene.cycles.samples==scene.eevee.taa_render_samples==64 and scene.cycles.max_bounces==12 and scene.cycles.transparent_max_bounces==16 and scene.render.filter_size==0)
  check('original_real_SSS_scene_and_shadow_materials',len(scene.objects)==4 and scene.world is None and bpy.data.materials['OriginalRootSSS'].hybrid_backend=='EEVEE' and any(n.bl_idname=='ShaderNodeSubsurfaceScattering' for n in bpy.data.materials['OriginalRootSSS'].node_tree.nodes))
  file=root/'actual-ui-input.blend';bpy.ops.wm.save_as_mainfile(filepath=str(file));check('saved_only_actual_input_scene',file.is_file() and file.stat().st_size>0)
  r.update(status='PREPARED_ORIGINAL_NATIVE_UI_FIXTURE_ONLY_NOT_RENDER_OR_P1',scene=str(file),scene_sha256=sha(file))
 except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
 finally:r['pass_count']=sum(c['passed'] for c in r['checks']);(root/'inputs.json').write_text(json.dumps(r,indent=2),encoding='utf8');print(r['status'],r['pass_count'],flush=True)
if __name__=='__main__':main()
