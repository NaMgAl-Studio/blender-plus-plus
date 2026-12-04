"""Full native EV render and a finite original-froxel sidecar. NOT point query,
common mixed transport, independent five-seed EV noise or P1 acceptance.
Capture selection changes NO render/volume quality settings. OFF/ON and external
original comparisons are performed by an independent post-process verifier.
"""
import argparse,datetime,hashlib,importlib.util,json,os,sys,traceback,uuid
from pathlib import Path
import bpy
p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--out',type=Path);g.add_argument('--out-root',type=Path)
p.add_argument('--mode',choices=('off','on'),required=True)
p.add_argument('--case',choices=('single_outside','overlap_outside','single_inside','overlap_inside'),required=True)
p.add_argument('--variant',choices=('absorption','two_phase','position','emission'),default='absorption')
p.add_argument('--samples',type=int,choices=(256,1024),required=True)
p.add_argument('--capacity',type=int,default=1)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=a.out.resolve() if a.out else a.out_root.resolve()/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);root.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
r=dict(status='RUNNING',p1_complete=False,mixed_volume_executed=False,point_query_executed=False,
       five_independent_EV_seeds=False,scope='Full original EV images and FINITE original native-froxel/phase observer sidecar ONLY; not common-medium authorization,point evaluator,mixed integration or P1.',
       binary=bpy.app.binary_path,binary_sha256=sha(bpy.app.binary_path),mode=a.mode,case=a.case,
       variant=a.variant,samples=a.samples,checks=[],started_at=datetime.datetime.now().astimezone().isoformat())
def check(n,v):
 r['checks'].append(dict(name=n,passed=bool(v)))
 if not v:raise AssertionError(n)
try:
 check('no_external_observer_override',not any(k.startswith('BLENDERPP_') for k in os.environ))
 fixture=Path(__file__).parent/'hybrid_p1_volume_fixture.py';spec=importlib.util.spec_from_file_location('p1_EV_volume_original_inputs',fixture);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
 s=f.build(a.case,seed=0,samples=a.samples,hybrid=False);s.render.engine='BLENDER_EEVEE'
 # Predeclared binary-exact input constants; NEVER fitted from rendered colors.
 for m in bpy.data.materials:
  for output in [n for n in m.node_tree.nodes if n.bl_idname=='ShaderNodeOutputMaterial' and n.target=='EEVEE']:
   if a.variant=='absorption':continue
   nodes,links=m.node_tree.nodes,m.node_tree.links
   for link in list(output.inputs['Volume'].links):links.remove(link)
   if a.variant=='two_phase':
    scatter=[]
    for g,color,density in ((-.25,(.5,.25,1.,1.),.125),(.75,(.25,.5,.75,1.),.25)):
     node=nodes.new('ShaderNodeVolumeScatter');node.phase='HENYEY_GREENSTEIN';node.inputs['Color'].default_value=color;node.inputs['Density'].default_value=density;node.inputs['Anisotropy'].default_value=g;scatter.append(node)
    mix=nodes.new('ShaderNodeMixShader');mix.inputs[0].default_value=.25
    links.new(scatter[0].outputs[0],mix.inputs[1]);links.new(scatter[1].outputs[0],mix.inputs[2]);links.new(mix.outputs[0],output.inputs['Volume'])
   elif a.variant=='position':
    node=nodes.new('ShaderNodeVolumeAbsorption');node.inputs['Color'].default_value=(.5,.75,0.,1.)
    position=nodes.new('ShaderNodeNewGeometry');separate=nodes.new('ShaderNodeSeparateXYZ');add=nodes.new('ShaderNodeMath');add.operation='ADD';add.inputs[1].default_value=4.
    links.new(position.outputs['Position'],separate.inputs[0]);links.new(separate.outputs['Z'],add.inputs[0]);links.new(add.outputs[0],node.inputs['Density']);links.new(node.outputs[0],output.inputs['Volume'])
   elif a.variant=='emission':
    node=nodes.new('ShaderNodeEmission');node.inputs['Color'].default_value=(.25,.5,.75,1.);node.inputs['Strength'].default_value=.5;links.new(node.outputs[0],output.inputs['Volume'])
 layer=s.view_layers[0]
 for name in ('use_pass_z','use_pass_normal','use_pass_diffuse_direct','use_pass_diffuse_color','use_pass_glossy_direct','use_pass_glossy_color','use_pass_emit','use_pass_environment'):
  check('declared_native_pass_'+name,hasattr(layer,name));setattr(layer,name,True)
 for name in ('use_pass_volume_direct','use_pass_transparent'):
  check('declared_native_eevee_pass_'+name,hasattr(layer.eevee,name));setattr(layer.eevee,name,True)
 s.render.image_settings.media_type='MULTI_LAYER_IMAGE';s.render.image_settings.file_format='OPEN_EXR_MULTILAYER';s.render.image_settings.color_depth='32';s.render.filepath=str(root/'native-all-passes.exr')
 before=f.witness(s,a.case);before['actual_renderer']='NATIVE_EEVEE_GPU';before['settings']['engine']=s.render.engine
 check('original_full512_256or1024_12plus16_retained',before['settings']['resolution']==[512,512,100] and s.eevee.taa_render_samples==s.cycles.samples==a.samples and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and not s.cycles.use_denoising and not s.cycles.use_adaptive_sampling)
 native_grid_xy=[(s.render.resolution_x+int(s.eevee.volumetric_tile_size)-1)//int(s.eevee.volumetric_tile_size),(s.render.resolution_y+int(s.eevee.volumetric_tile_size)-1)//int(s.eevee.volumetric_tile_size)]
 # This is only a sidecar subset: ALL shader invocations still execute and the
 # entire original render/sample sequence is retained in the multilayer EXR.
 config=dict(abi=1,output_directory=str(root/'native-observer'),cell=[native_grid_xy[0]//2,native_grid_xy[1]//2,-1],samples=[0,a.samples-1],initial_capacity=a.capacity)
 if a.mode=='on':
  configfile=root/'observer-config.json';configfile.write_text(json.dumps(config,indent=2),encoding='utf8');os.environ['BLENDERPP_P1_EV_VOLUME_OBSERVER']=str(configfile);r['config']=dict(path=str(configfile),sha256=sha(configfile),values=config)
 bpy.ops.wm.save_as_mainfile(filepath=str(root/'native-input.blend'))
 check('actual_native_render_finished',bpy.ops.render.render(write_still=True)=={'FINISHED'})
 after=f.witness(s,a.case);after['actual_renderer']='NATIVE_EEVEE_GPU';after['settings']['engine']=s.render.engine
 check('all_original_scene_settings_graphs_unchanged',before==after)
 if a.mode=='on':
  statusfile=root/'native-observer/observer-status.json';status=json.loads(statusfile.read_text(encoding='utf8'))
  check('actual_GPU_native_observer_complete_requested_samples',status['status']=='CAPTURED_NATIVE_FROXELS_ONLY_NOT_QUERY_MIXED_OR_P1' and status['captured_samples']==status['requested_samples']==config['samples'] and status['abi']==1)
  check('not_forged_common_medium_or_transport',status['common_medium_identity_authorized'] is False and status['p1_complete'] is False)
  r['observer_status']=dict(path=str(statusfile),sha256=sha(statusfile),values=status)
 else:check('default_off_no_observer_side_effects',not (root/'native-observer').exists())
 (root/'witness.json').write_text(json.dumps(after,indent=2),encoding='utf8')
 r.update(status='CAPTURED_NATIVE_EV_VOLUME_IMAGE_AND_FINITE_STAGE_ONLY_NOT_POINT_MIXED_OR_P1',settings=after['settings'],witness=dict(path=str(root/'witness.json'),sha256=sha(root/'witness.json')),image=dict(path=str(root/'native-all-passes.exr'),sha256=sha(root/'native-all-passes.exr')))
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
 os.environ.pop('BLENDERPP_P1_EV_VOLUME_OBSERVER',None)
 r.update(script_sha256=sha(__file__),pass_count=sum(x['passed'] for x in r['checks']),finished_at=datetime.datetime.now().astimezone().isoformat());(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print(r['status'],r['pass_count'],flush=True)
