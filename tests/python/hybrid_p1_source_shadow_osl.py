"""Actual CY shadow shader -> original EV VSM -> original SSS -> same CY Film.
Native OSL UV/raytype component at unchanged16/64/12/16 settings. Not dual180,
geometry/media/shutter/nonlocal32x48/formal quality or whole P1 acceptance.
"""
import argparse,hashlib,importlib.util,json,math,os,struct,sys,traceback
from pathlib import Path
import bpy,_cycles
p=argparse.ArgumentParser()
for name in ('out','fixture'):p.add_argument('--'+name,required=True)
p.add_argument('--case',choices=('uv_osl',),required=True)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.out).resolve();root.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
r=dict(status='RUNNING',scope='Actual original CY OSL raytype+geom:uv shadow pages vs independent EV analytic graph; all64/fullRGBA32; NOT dual180/nonlocal32x48/media/shutter/P1',case=a.case,binary_sha256=sha(bpy.app.binary_path),script_sha256=sha(__file__),fixture_sha256=sha(a.fixture),process_id=os.getpid(),checks=[],captures=[],reference_inputs_passed_to_renderer=False)
received=[]
class Capture(bpy.types.RenderEngine):
 bl_idname='BLENDERPP_REAL_CY_VSM';bl_label='Actual original CY VSM pages';bl_use_shading_nodes=True
 def render(self,dg):
  try:
   expected=[];expected_lights=[]
   for inst in dg.object_instances:
    ob=inst.object
    if not inst.show_self:continue
    source=ob.original;parent=inst.parent.original if inst.is_instance and inst.parent else None
    if ob.type=='LIGHT':
     expected_lights.append(dict(object_uid=source.session_uid,light_uid=ob.data.original.session_uid,parent_uid=parent.session_uid if parent else 0,is_instance=bool(inst.is_instance),persistent_id=tuple(inst.persistent_id) if inst.is_instance else (0,)*8,object_name=source.name,light_name=ob.data.original.name,parent_name=parent.name if parent else None));continue
    if ob.type!='MESH':continue
    ob.data.calc_loop_triangles()
    expected.append(dict(key=(source.session_uid,parent.session_uid if parent else 0,bool(inst.is_instance),tuple(inst.persistent_id) if inst.is_instance else (0,)*8),object_name=source.name,parent_name=parent.name if parent else None,negative=inst.matrix_world.to_3x3().determinant()<0,world_vertices=[list(inst.matrix_world@v.co) for v in ob.data.vertices],triangles=[dict(primitive_id=i,slot=t.material_index,corners=tuple(t.loops),vertices=tuple(t.vertices),material_id=ob.material_slots[t.material_index].material.original.session_uid,material_name=ob.material_slots[t.material_index].material.original.name,backend={'EEVEE':1,'CYCLES':2}[ob.material_slots[t.material_index].material.hybrid_backend]) for i,t in enumerate(ob.data.loop_triangles)]))
   received.append(dict(mode=dg.mode,expected=expected,expected_lights=expected_lights,results=_cycles.debug_hybrid_native_paths(self.as_pointer(),bpy.context.preferences.as_pointer(),bpy.data.as_pointer(),dg.as_pointer(),[(8,7,i) for i in range(64)],0,2,1,None,1,0,0,1)))
  except Exception:received.append(dict(error=traceback.format_exc()))
def check(name,value):
 r['checks'].append(dict(name=name,passed=bool(value)))
 if not value:raise AssertionError(name)
def parent_map_answers(data,event):
 # Compare actual SAME-OWNER EV parent requests, not flat list ordinals:
 # the all-EV control additionally shades the caster in eight non-SSS entries.
 # None of those CY-owned receiver entries may enter the native EV callback.
 # Every removed control entry is explicitly authorized as foreign/non-SSS;
 # fullRGBA32 below still compares ALL texels including those caster pixels.
 named={}
 for row in data['expected']:
  raw=tuple(row['key'][:3])+(tuple(row['key'][3]),);key=(row['object_name'],row['parent_name'] or '',raw[2],raw[3])
  if raw in named:raise ValueError('Duplicate actual RENDER key')
  named[raw]=key
 instances={}
 for row in event['source_view_object_bindings']:
  raw=(row['object_uid'],row['parent_uid'],row['is_instance'],tuple(row['persistent_id']))
  if raw not in named or row['instance_id'] in instances:raise ValueError('Unbound/duplicate actual native instance')
  instances[row['instance_id']]=named[raw]
 materials={}
 for row in data['expected']:
  for tri in row['triangles']:
   uid,name=tri['material_id'],tri['material_name']
   if uid in materials and materials[uid]!=name:raise ValueError('Cross-bound material')
   materials[uid]=name
 def hash_words(words):
  result=14695981039346656037
  for word in words:
   for byte in struct.pack('<I',word&0xffffffff):result=((result^byte)*1099511628211)&0xffffffffffffffff
  return result
 sources={}
 for row in data['expected_lights']:
  uid=hash_words((1,row['object_uid'],row['light_uid'],row['parent_uid'],0,int(row['is_instance']),*row['persistent_id']))
  if uid in sources:raise ValueError('Full light key collision')
  sources[uid]=(row['object_name'],row['light_name'],row['parent_name'] or '',row['is_instance'],tuple(row['persistent_id']))
 for kind in (2,3,4):sources[hash_words((kind,0,0,0,0,0,*([0]*8)))]=('NATIVE_WORLD_NONE_COMPONENT',kind)
 if len(event['joint_samples'])!=len(event['subsurface_shadow_receivers']):raise ValueError('Receiver/sample extent mismatch')
 answer=[];foreign=[];caller=event['source_view_resource_id']&0x7fffffff
 for sample,receiver in zip(event['joint_samples'],event['subsurface_shadow_receivers']):
  x,y,instance,primitive,material=receiver
  if instance not in instances or material not in materials or sample['light_source_id'] not in sources:raise ValueError('Unbound request identity')
  if instance==event['instance_id'] and material==event['material_id']:
   if event['subsurface_object_ids'][y*16+x]!=caller:raise ValueError('Parent receiver is not the actual SSS owner')
   value=dict(sample);value['light_source_id']=sources[sample['light_source_id']]
   answer.append((x,y,instances[instance],primitive,materials[material],value))
  else:
   if event['subsurface_object_ids'][y*16+x]!=0 or materials[material]!='OriginalOpaqueBlocker':raise ValueError('Cannot omit a valid parent/unknown-owner sample')
   foreign.append((x,y,instances[instance],primitive,materials[material]))
 return answer,foreign
def build(backend):
 s=fixture.build('root_uniform');m=bpy.data.materials['OriginalOpaqueBlocker'];m.hybrid_backend=backend;m.hybrid_node_semantics='SOURCE_COMPATIBLE';m.use_transparent_shadow=True
 n=m.node_tree.nodes;l=m.node_tree.links;out=next(v for v in n if v.bl_idname=='ShaderNodeOutputMaterial');out.target=backend
 if a.case!='opaque':
  diffuse=next(v for v in n if v.bl_idname=='ShaderNodeBsdfDiffuse');trans=n.new('ShaderNodeBsdfTransparent');mix=n.new('ShaderNodeMixShader');path=n.new('ShaderNodeLightPath');l.new(path.outputs['Is Shadow Ray'],mix.inputs[0]);l.new(diffuse.outputs[0],mix.inputs[1]);l.new(trans.outputs[0],mix.inputs[2]);l.new(mix.outputs[0],out.inputs['Surface'])
  if a.case=='color':trans.inputs['Color'].default_value=(.2,.5,.8,1)
  elif a.case=='uv_osl':
   s.cycles.shading_system=True
   if backend=='EEVEE':
    # Independent original EV analytic graph; no OSL node or fitted colour.
    uv=n.new('ShaderNodeTexCoord');separate=n.new('ShaderNodeSeparateXYZ');combine=n.new('ShaderNodeCombineXYZ');l.new(uv.outputs['UV'],separate.inputs[0]);l.new(separate.outputs['X'],combine.inputs['X']);l.new(separate.outputs['Y'],combine.inputs['Y']);combine.inputs['Z'].default_value=.375;l.new(combine.outputs[0],trans.inputs['Color'])
   else:
    file=root/'original_native_page_shadow.osl'
    file.write_text('shader original_native_page_shadow(output color value=color(0), output float shadow_gate=0) { point st=point(0); int found=getattribute("geom:uv",st); shadow_gate=(raytype("shadow") && found) ? 1 : 0; value=shadow_gate ? color(st[0],st[1],0.375) : color(0.9,0.1,0.2); }\n',encoding='utf8')
    script=n.new('ShaderNodeScript');script.mode='EXTERNAL';script.filepath=str(file)
    from cycles import osl
    logs=[];osl.update_script_node(script,lambda level,text:logs.append(dict(level=list(level),text=text)))
    r['original_OSL_compiler']=logs;r['original_OSL_source']=dict(path=str(file),sha256=sha(file))
    check('original_native_OSL_compiled_outputs_no_constant_substitute','value' in script.outputs and 'shadow_gate' in script.outputs and not any('ERROR' in entry['level'] for entry in logs))
    l.new(script.outputs['value'],trans.inputs['Color']);l.new(script.outputs['shadow_gate'],mix.inputs[0])

 check(backend+'_one_original_graph_no_alternate_EV_output_for_CY',len([v for v in n if v.bl_idname=='ShaderNodeOutputMaterial'])==1 and out.target==backend and m.hybrid_backend==backend)
 s.render.engine=Capture.bl_idname;return s
def capture(label):
 d=root/(label+'-views');d.mkdir();stages=root/(label+'-stages');stages.mkdir();names=('BLENDERPP_HYBRID_SSS_PARENT_VIEW_DUMP','BLENDERPP_HYBRID_SSS_PARENT_STAGE_DUMP');old={n:os.environ.get(n) for n in names};os.environ[names[0]]=d.as_posix();os.environ[names[1]]=stages.as_posix();start=len(received)
 try:bpy.ops.render.render()
 finally:
  for n,v in old.items():
   if v is None:os.environ.pop(n,None)
   else:os.environ[n]=v
 check(label+'_one_actual_RENDER_callback',len(received)==start+1 and received[-1].get('mode')=='RENDER' and 'error' not in received[-1]);data=received[-1];file=root/(label+'.json');file.write_text(json.dumps(data,indent=2),encoding='utf8');r['captures'].append(dict(path=str(file),sha256=sha(file),stages=str(stages)))
 check(label+'_all64_native_requests_not_subset',len(data['results'])==64 and [tuple(v['pixel']) for v in data['results']]==[(8,7,i) for i in range(64)])
 for i,q in enumerate(data['results']):
  check(label+str(i)+'_complete_actual_parent_not_refusal',q['status']=='CompleteNativePath')
  events=[v for v in q['events'] if v['backend']==1 and not v['shadow_event']];check(label+str(i)+'_one_original_SSS_parent',len(events)==1 and events[0]['native_subsurface_neighbourhood']);e=events[0]
  check(label+str(i)+'_original_Source_estimator_no_RGB_segment_multiplication',e['shadow_policy_id']==0 and e['shadow_policy_version']==1 and e['shadow_owner']==1 and e['joint_shadow_segment_count']==0 and e['shadow_sample_count']==len(e['joint_samples'])>0 and e['joint_visibility_replayed'] and all(tuple(v['joint_visibility'])==((0.,0.,0.) if v['original_map_hit'] else (1.,1.,1.)) for v in e['joint_samples']))
  check(label+str(i)+'_same_native_state_one_Film_resume_FP32_full_neighbourhood',e['native_state_untouched'] and e['resumed_once'] and not e['stale_result_rejected'] and e['subsurface_sample_len']==16 and e['subsurface_transport_bits']==e['subsurface_object_id_bits']==32 and e['subsurface_full_texels']==256 and all(math.isfinite(v) for v in q['combined']))
  if label=='NATIVE_CY':
   check(label+str(i)+'_real_original_CY_graph_excluded_from_EV_compilation',e['native_slot_filter_active'] and e['native_cy_slot_exclusions']>0 and e['native_cy_bound_syncs']>0 and any(v['backend']==2 for v in e['source_view_primitive_bindings']))
   check(label+str(i)+'_actual_native_CY_shadow_shader_batches_fully_authorized',e['source_shadow_pages_ready'] and e['source_shadow_page_batches']>0 and e['source_shadow_page_fragments']==e['source_shadow_page_submitted_fragments']==e['source_shadow_page_shader_evaluations']>0 and e['source_shadow_page_declared_opaque']==e['source_shadow_page_declared_excluded']==0)
   check(label+str(i)+'_real_GPU_atlas_write_or_transparency_witness',e['source_shadow_page_depth_writes']+e['source_shadow_page_transparent_discards']==e['source_shadow_page_fragments'] and (e['source_shadow_page_depth_changed']>0 if a.case!='transparent' else e['source_shadow_page_transparent_discards']==e['source_shadow_page_fragments']))
 check(label+'_no_quality_or_original_fixture_reduction',s.render.resolution_x==s.render.resolution_y==16 and s.render.resolution_percentage==100 and s.cycles.samples==s.eevee.taa_render_samples==64 and s.cycles.max_bounces==12 and s.cycles.transparent_max_bounces==16 and s.render.filter_size==0)
 return data,stages
try:
 spec=importlib.util.spec_from_file_location('unaltered_original_SSS_inputs',a.fixture);fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture);bpy.utils.register_class(Capture)
 s=build('EEVEE');original,original_stages=capture('ALL_EV')
 s=build('CYCLES');mixed,mixed_stages=capture('NATIVE_CY')
 # Controls are observed only AFTER both renders. Neither reference values nor
 # reference textures are ever supplied to either renderer/service/kernel.
 check('all64_Film_equal_original_Source_control',all(x['combined']==y['combined'] for x,y in zip(original['results'],mixed['results'])))
 r['full_RGBA32_mismatches']=[]
 for i in range(64):
  e0=next(v for v in original['results'][i]['events'] if v['backend']==1 and not v['shadow_event']);e1=next(v for v in mixed['results'][i]['events'] if v['backend']==1 and not v['shadow_event'])
  mask=lambda e:[v==(e['source_view_resource_id']&0x7fffffff) for v in e['subsurface_object_ids']]
  check(str(i)+'_identical_actual_camera_SSS_coverage_all256_texels',mask(e0)==mask(e1))
  original_parent,original_foreign=parent_map_answers(original,e0);actual_parent,actual_foreign=parent_map_answers(mixed,e1)
  check(str(i)+'_EVERY_same_owner_parent_map_sample_full_instance_material_light_keys_equal',bool(original_parent) and original_parent==actual_parent)
  check(str(i)+'_nativeCY_receiver_slots_never_reenter_EV_deferred_callback',not actual_foreign)
  r.setdefault('explicit_nonSSS_foreign_control_requests',[]).append(dict(sample=i,all_EV_caster_receiver_entries=len(original_foreign),native_CY_caster_receiver_entries=len(actual_foreign)))
  raw0=(original_stages/f'sss_{i}_combine_rgba32.bin').read_bytes();raw1=(mixed_stages/f'sss_{i}_combine_rgba32.bin').read_bytes();check(str(i)+'_complete_RGBA32_not_half_or_selected_pixel',len(raw0)==len(raw1)==16*16*4*4)
  if raw0!=raw1:r['full_RGBA32_mismatches'].append(dict(sample=i,components=sum(x!=y for x,y in zip(struct.iter_unpack('<f',raw0),struct.iter_unpack('<f',raw1)))))
 check('all64_full256_RGBA32_exact_original_Source_control',not r['full_RGBA32_mismatches'])
 r['status']='PASS_ACTUAL_NATIVE_CY_SHADOW_PAGE_COMPONENT_ALL64_ORIGINAL_CONTROL_FULL_RGBA32_NOT_WHOLE_P1'
except Exception:r.update(status='FAILED',traceback=traceback.format_exc());raise
finally:
 if Capture.is_registered:bpy.utils.unregister_class(Capture)
 r['pass_count']=sum(v['passed'] for v in r['checks']);(root/'results.json').write_text(json.dumps(r,indent=2),encoding='utf8');print('BLENDERPP_NATIVE_CY_VSM_PAGES',r['status'],r['pass_count'])
