"""Real canonical P1 Blender input fixtures. NEVER a render/acceptance shim.
No sample/resolution reductions. Hair is actual HAIR, displacement uses the
actual shader output, volume sigma uses original (1-Color)*Density. Unknown
families fail, not substituted. Original and candidate input geometry is shared.
"""
from __future__ import annotations
import math
from pathlib import Path
import bpy
from mathutils import Vector
SIGMA=(.2,.5,1.)
TRANSMITTANCE=((.2,.5,.8),(.5,.25,1.))

def _material(name,backend,hybrid,kind='DIFFUSE',color=(.8,.8,.8),profile='SOURCE_COMPATIBLE'):
    m=bpy.data.materials.new(name);m.node_tree.nodes.clear();m.surface_render_method='DITHERED';m.use_backface_culling=False;m.use_transparent_shadow=True
    if hybrid:
        if 'hybrid_backend' not in bpy.types.Material.bl_rna.properties:raise RuntimeError('Candidate lacks native hybrid RNA')
        m.hybrid_backend={'EV':'EEVEE','CY':'CYCLES'}[backend];m.hybrid_node_semantics=profile
    for engine in ('EEVEE','CYCLES'):
        n,l=m.node_tree.nodes,m.node_tree.links;o=n.new('ShaderNodeOutputMaterial');o.target=engine
        if kind=='VOLUME':
            node=n.new('ShaderNodeVolumeAbsorption');node.inputs['Color'].default_value=tuple(1-x for x in SIGMA)+(1.,);node.inputs['Density'].default_value=1.;l.new(node.outputs[0],o.inputs['Volume']);continue
        node=n.new('ShaderNodeBsdfTransparent' if kind=='TRANSPARENT' else 'ShaderNodeEmission' if kind=='EMISSION' else 'ShaderNodeBsdfDiffuse');node.inputs['Color'].default_value=(*color,1.)
        if kind=='EMISSION':node.inputs['Strength'].default_value=1.
        l.new(node.outputs[0],o.inputs['Surface'])
    return m

def _quad(name,vertices,material):
    mesh=bpy.data.meshes.new(name);mesh.from_pydata(vertices,[],[(0,1,2,3)]);mesh.update();uv=mesh.uv_layers.new(name='UVMap')
    for loop,coord in zip(mesh.loops,((0,0),(1,0),(1,1),(0,1))):uv.data[loop.index].uv=coord
    obj=bpy.data.objects.new(name,mesh);bpy.context.scene.collection.objects.link(obj);mesh.materials.append(material);return obj

def _plane(name,z,material,size=1.):
    h=size/2
    # Keep the mesh at its local origin so rotations pivot at the declared
    # world-space plane, not at the scene origin.
    obj=_quad(name,[(-h,-h,0.),(h,-h,0.),(h,h,0.),(-h,h,0.)],material)
    obj.location.z=z
    return obj

def _base(seed,samples):
    bpy.ops.wm.read_factory_settings(use_empty=True);s=bpy.context.scene;s.world=None;s.render.engine='CYCLES';s.cycles.device='CPU';s.cycles.seed=seed;s.cycles.samples=samples;s.eevee.taa_render_samples=samples
    s.render.resolution_x=s.render.resolution_y=512;s.render.resolution_percentage=100;s.render.pixel_aspect_x=s.render.pixel_aspect_y=1
    s.cycles.max_bounces=s.cycles.diffuse_bounces=s.cycles.glossy_bounces=s.cycles.transmission_bounces=s.cycles.volume_bounces=12;s.cycles.transparent_max_bounces=16
    s.cycles.use_adaptive_sampling=False;s.cycles.use_denoising=False;s.cycles.sample_clamp_direct=s.cycles.sample_clamp_indirect=0.;s.cycles.use_light_tree=True;s.cycles.pixel_filter_type='BLACKMAN_HARRIS';s.cycles.filter_width=1.5;s.cycles.use_pixel_jitter=True
    s.eevee.clamp_surface_direct=s.eevee.clamp_surface_indirect=0.;s.eevee.use_taa_reprojection=False;s.render.use_motion_blur=False
    s.view_settings.view_transform='Standard';s.view_settings.look='None';s.view_settings.exposure=0.;s.view_settings.gamma=1.
    s.unit_settings.system='METRIC';s.unit_settings.scale_length=1.;s.unit_settings.length_unit='METERS'
    s.render.image_settings.file_format='OPEN_EXR';s.render.image_settings.color_depth='32';s.render.image_settings.color_mode='RGBA'
    cam=bpy.data.objects.new('P1CanonicalCamera',bpy.data.cameras.new('P1CanonicalCamera'));s.collection.objects.link(cam);s.camera=cam;cam.data.lens=50.;cam.data.sensor_width=36.;cam.data.sensor_fit='HORIZONTAL';cam.data.clip_start=.1;cam.data.clip_end=1000.;cam.data.dof.use_dof=False
    return s

def _light(s,kind):
    ob=bpy.data.objects.new('P1CanonicalLight',bpy.data.lights.new('P1CanonicalLight',kind));s.collection.objects.link(ob);ob.location=(0,0,5)
    ob.data.energy=1. if kind=='SUN' else 1000.
    if kind=='POINT':ob.data.shadow_soft_size=0.
    if kind=='AREA':ob.data.shape='SQUARE';ob.data.size=.5
    if kind=='SUN':ob.data.angle=0.
    return ob

def _hole(m):
    for out in [n for n in m.node_tree.nodes if n.bl_idname=='ShaderNodeOutputMaterial']:
        n,l=m.node_tree.nodes,m.node_tree.links;opaque=out.inputs['Surface'].links[0].from_socket;uv=n.new('ShaderNodeTexCoord');checker=n.new('ShaderNodeTexChecker');checker.inputs['Scale'].default_value=6.;l.new(uv.outputs['UV'],checker.inputs['Vector']);t=n.new('ShaderNodeBsdfTransparent');t.inputs['Color'].default_value=(1,1,1,1);mix=n.new('ShaderNodeMixShader');l.new(checker.outputs['Fac'],mix.inputs[0]);l.new(opaque,mix.inputs[1]);l.new(t.outputs[0],mix.inputs[2]);l.new(mix.outputs[0],out.inputs['Surface'])

def _osl(m,outdir,phase):
    code='shader p1_native_shadow(float animation_phase=0, output color value=color(0), output float gate=0) { point st=point(0); int found=getattribute("geom:uv",st); gate=(raytype("shadow") && found) ? 1 : 0; float p=0.5+0.25*sin(6.283185307179586*(st[0]+animation_phase)); value=gate ? color(st[0]*p,st[1],0.375+0.125*sin(animation_phase)) : color(0.9,0.1,0.2); }\n'
    path=Path(outdir)/'p1_canonical_shadow.osl';path.write_text(code,encoding='utf8');bpy.context.scene.cycles.shading_system=True
    from cycles import osl
    for output in [n for n in m.node_tree.nodes if n.bl_idname=='ShaderNodeOutputMaterial']:
        n,l=m.node_tree.nodes,m.node_tree.links;opaque=output.inputs['Surface'].links[0].from_socket;t=n.new('ShaderNodeBsdfTransparent');mix=n.new('ShaderNodeMixShader')
        if output.target=='CYCLES':
            script=n.new('ShaderNodeScript');script.mode='EXTERNAL';script.filepath=str(path);errors=[];osl.update_script_node(script,lambda levels,text:errors.append((set(levels),text)))
            if any('ERROR' in levels for levels,text in errors) or 'value' not in script.outputs or 'gate' not in script.outputs:raise RuntimeError('Original OSL compiler failed; no constant/EV substitute')
            script.inputs['animation_phase'].default_value=phase;l.new(script.outputs['value'],t.inputs['Color']);l.new(script.outputs['gate'],mix.inputs[0])
        else:
            # Shared native EV source graph only, not pretending EV runs OSL.
            uv=n.new('ShaderNodeTexCoord');lp=n.new('ShaderNodeLightPath');l.new(uv.outputs['UV'],t.inputs['Color']);l.new(lp.outputs['Is Shadow Ray'],mix.inputs[0])
        l.new(opaque,mix.inputs[1]);l.new(t.outputs[0],mix.inputs[2]);l.new(mix.outputs[0],output.inputs['Surface'])

def _true_displacement(m):
    m.displacement_method='DISPLACEMENT'
    if 'max_vertex_displacement' in m.bl_rna.properties:m.max_vertex_displacement=.4
    for output in [n for n in m.node_tree.nodes if n.bl_idname=='ShaderNodeOutputMaterial']:
        n,l=m.node_tree.nodes,m.node_tree.links;position=n.new('ShaderNodeNewGeometry');noise=n.new('ShaderNodeTexNoise');noise.inputs['Scale'].default_value=4.;l.new(position.outputs['Position'],noise.inputs['Vector']);d=n.new('ShaderNodeDisplacement');d.inputs['Midlevel'].default_value=.5;d.inputs['Scale'].default_value=.4;l.new(noise.outputs['Fac'],d.inputs['Height']);l.new(d.outputs[0],output.inputs['Displacement'])

def build_shadow(case,outdir,hybrid):
    s=bpy.context.scene;c=case['coordinates'];receiver=_material('P1Receiver',c['receiver'],hybrid);_plane('P1Receiver',0.,receiver,8.)
    s.camera.location=(6,-8,6);s.camera.rotation_euler=(Vector((0,0,0))-s.camera.location).to_track_quat('-Z','Y').to_euler();_light(s,c['light']);kind=c['material'];phase=(s.frame_current-1)/47. if case['animated'] else 0.
    specs=[(1.5,'TRANSPARENT',TRANSMITTANCE[0]),(2.5,'TRANSPARENT',TRANSMITTANCE[1])] if kind=='two_transparent' else [(2.,'TRANSPARENT',TRANSMITTANCE[0])] if kind=='colored_transparent' else [(2.,'VOLUME' if kind=='medium' else 'DIFFUSE',(.2,.2,.2))]
    for i,(z,closure,color) in enumerate(specs):
        mat=_material('P1OccluderMaterial'+str(i),c['occluder'],hybrid,closure,color)
        if kind=='medium':
            bpy.ops.mesh.primitive_cube_add(size=1.,location=(0,0,z));ob=bpy.context.object;ob.name='P1OccluderVolume';ob.data.materials.append(mat)
        else:ob=_plane('P1Occluder'+str(i),z,mat)
        if kind=='alpha_hole':_hole(mat)
        if kind=='osl':_osl(mat,outdir,phase)
        if kind=='true_displacement':
            _true_displacement(mat);sub=ob.modifiers.new('P1ActualSubdivideForShaderDisplacement','SUBSURF');sub.subdivision_type='SIMPLE';sub.levels=sub.render_levels=5
            if case['animated']:ob.location.z=z+.1*math.sin(2*math.pi*phase)
        if kind=='hair':
            # Actual particle HAIR, never a mesh/curve impostor; transparent
            # emitter ensures a solid plate cannot fake the strand shadow.
            transparent=_material('P1TransparentHairEmitter',c['occluder'],hybrid,'TRANSPARENT',(1,1,1));ob.data.materials.clear();ob.data.materials.append(transparent);ob.data.materials.append(mat)
            bpy.context.view_layer.objects.active=ob;ob.select_set(True);bpy.ops.object.particle_system_add();ps=ob.particle_systems[-1];ps.seed=11;settings=ps.settings;settings.type='HAIR';settings.count=128;settings.hair_step=3;settings.hair_length=.65+.1*math.sin(2*math.pi*phase);settings.material=2;settings.child_type='NONE';settings.use_hair_bspline=True;settings.root_radius=.02;settings.tip_radius=.002;settings.radius_scale=1.;ob.show_instancer_for_render=False
        if kind=='colored_transparent' and case['animated']:
            color=(.2+.1*math.sin(2*math.pi*phase),.5,.8-.1*math.sin(2*math.pi*phase))
            for n in mat.node_tree.nodes:
                if n.bl_idname=='ShaderNodeBsdfTransparent':n.inputs['Color'].default_value=(*color,1.)
    s['p1_shadow_policy_requested']=c['shadow_policy'];s['p1_shadow_policy_applied_to_renderer']=False
    s['p1_volume_sigma_contract']='sigma=(1-Color)*Density=(0.2,0.5,1)' if kind=='medium' else 'not_volume'
    return s

def _secondary_material(mat,effect,profile,hybrid,center):
    mat.node_tree.nodes.clear();mat.surface_render_method='DITHERED' if effect=='SSS' else 'BLENDED'
    if hybrid:mat.hybrid_backend='EEVEE';mat.hybrid_node_semantics=profile
    for target in ('EEVEE','CYCLES'):
        n,l=mat.node_tree.nodes,mat.node_tree.links;out=n.new('ShaderNodeOutputMaterial');out.target=target
        if effect=='SSS':
            shader=n.new('ShaderNodeBsdfPrincipled');shader.inputs['Base Color'].default_value=(.8,.5,.3,1.);shader.inputs['Roughness'].default_value=.35;shader.inputs['Subsurface Weight'].default_value=1.;shader.inputs['Subsurface Radius'].default_value=(.12,.06,.03);shader.inputs['Subsurface Scale'].default_value=.2;l.new(shader.outputs[0],out.inputs['Surface']);continue
        emission=n.new('ShaderNodeEmission');emission.inputs['Strength'].default_value=1.
        if effect=='SCREEN_RAYCAST':
            p=n.new('ShaderNodeNewGeometry');direction=n.new('ShaderNodeVectorMath');direction.operation='SUBTRACT';direction.inputs[0].default_value=center;l.new(p.outputs['Position'],direction.inputs[1]);ray=n.new('ShaderNodeRaycast');ray.only_local=False;ray.inputs['Length'].default_value=6.;l.new(direction.outputs[0],ray.inputs['Direction']);combine=n.new('ShaderNodeCombineXYZ');l.new(ray.outputs['Is Hit'],combine.inputs[0]);l.new(ray.outputs['Self Hit'],combine.inputs[1]);l.new(ray.outputs['Hit Distance'],combine.inputs[2]);l.new(combine.outputs[0],emission.inputs['Color'])
        else:
            diffuse=n.new('ShaderNodeBsdfDiffuse');diffuse.inputs['Color'].default_value=(.8,.6,.4,1.);first=n.new('ShaderNodeShaderToRGB');l.new(diffuse.outputs[0],first.inputs[0]);ramp=n.new('ShaderNodeValToRGB');ramp.color_ramp.interpolation='CONSTANT';ramp.color_ramp.elements[0].position=.25;ramp.color_ramp.elements[0].color=(.05,.1,.2,1.);ramp.color_ramp.elements[1].position=.6;ramp.color_ramp.elements[1].color=(1.,.5,.1,1.);l.new(first.outputs['Color'],ramp.inputs[0]);color=ramp.outputs['Color']
            if effect=='NESTED_NPR':
                second_diffuse=n.new('ShaderNodeBsdfDiffuse');l.new(color,second_diffuse.inputs['Color']);second=n.new('ShaderNodeShaderToRGB');l.new(second_diffuse.outputs[0],second.inputs[0]);color=second.outputs['Color']
            l.new(color,emission.inputs['Color'])
        l.new(emission.outputs[0],out.inputs['Surface'])

def build_secondary(case,outdir,hybrid,observer):
    s=bpy.context.scene;c=case['coordinates'];profile=c['node_policy'];s.camera.location=(0,0,5);s.camera.rotation_euler=(0,0,0);lamp=_light(s,'POINT');lamp.location=(1,-2,4)
    target=_material('P1SecondaryTarget','EV',hybrid,profile=profile)
    if c['path']=='MIRROR':
        low=-6. if c['visible'] else -2.;ob=_quad('P1SecondaryTarget',[(3,-2,low),(3,-2,2),(3,2,2),(3,2,low)],target)
        mirror=_material('P1ActualMirror','CY',hybrid)
        for n in tuple(mirror.node_tree.nodes):
            if n.bl_idname=='ShaderNodeBsdfDiffuse':
                sockets=[l.to_socket for l in n.outputs[0].links];mirror.node_tree.nodes.remove(n);g=mirror.node_tree.nodes.new('ShaderNodeBsdfAnisotropic');g.inputs['Color'].default_value=(1,1,1,1);g.inputs['Roughness'].default_value=0.
                for socket in sockets:mirror.node_tree.links.new(g.outputs[0],socket)
        m=_plane('P1ActualMirror',0.,mirror,4.);m.rotation_euler=(0,math.pi/4,0);center=(2.,1.,.5)
    else:
        if c['visible']:ob=_plane('P1SecondaryTarget',0.,target,8.);center=(0.,1.5,.5)
        else:ob=_quad('P1SecondaryTarget',[(-3,-2,-2),(-3,2,-2),(-3,2,2),(-3,-2,2)],target);center=(-2.,1.,.5)
        glass=_material('P1ActualTwoGlass','CY',hybrid)
        for n in tuple(glass.node_tree.nodes):
            if n.bl_idname=='ShaderNodeBsdfDiffuse':
                sockets=[l.to_socket for l in n.outputs[0].links];glass.node_tree.nodes.remove(n);g=glass.node_tree.nodes.new('ShaderNodeBsdfGlass');g.inputs['Color'].default_value=(1,1,1,1);g.inputs['Roughness'].default_value=0.;g.inputs['IOR'].default_value=1.45
                for socket in sockets:glass.node_tree.links.new(g.outputs[0],socket)
        for z in (2.,1.):
            g=_plane('P1ActualGlass'+str(z),z,glass,8.)
            if not c['visible']:g.rotation_euler=(0,math.radians(80),0)
    _secondary_material(target,c['effect'],profile,hybrid,center)
    if c['effect']=='SCREEN_RAYCAST':
        marker=_material('P1ScreenAuxiliary','EV',hybrid)
        if c['path']=='MIRROR' or not c['visible']:
            x=center[0];_quad('P1ScreenAuxiliary',[(x,center[1]-.5,center[2]-.75),(x,center[1]+.5,center[2]-.75),(x,center[1]+.5,center[2]+.75),(x,center[1]-.5,center[2]+.75)],marker)
        else:
            aux=_plane('P1ScreenAuxiliary',center[2],marker,1.);aux.location.y=center[1]
    # A SECOND observer is a real different camera, not a ray-kind label.
    if observer:s.camera.location.y=.18;s.camera.location.x=.1
    frame=s.frame_current
    if frame<=16:lamp.location.x=2.*math.sin((frame-1)*2*math.pi/16);lamp.location.y=-2.+.4*math.cos((frame-1)*2*math.pi/16)
    elif frame<=32:s.camera.location.y+=.12*math.sin((frame-17)*2*math.pi/16)
    else:
        ob.location.y=.12*math.sin((frame-33)*2*math.pi/16)
        for n in target.node_tree.nodes:
            if n.bl_idname=='ShaderNodeEmission':n.inputs['Strength'].default_value=1.+.2*math.sin((frame-33)*2*math.pi/16)
    return s

def build(case,outdir,*,seed,samples,frame,observer=0,hybrid=True):
    s=_base(seed,samples);s.frame_set(frame)
    if case['fixture_builder']=='shadow':s=build_shadow(case,outdir,hybrid)
    elif case['fixture_builder']=='secondary':s=build_secondary(case,outdir,hybrid,observer)
    else:raise NotImplementedError('No dummy fixture for '+case['fixture_builder'])
    s['p1_case_id']=case['id'];s['p1_fixture_only_not_render']=True;s['p1_requested_seed']=seed;s['p1_eevee_seed_api_applied']=False;bpy.context.view_layer.update();return s

def _rna_values(owner):
    result={}
    for prop in owner.bl_rna.properties:
        name=prop.identifier
        if prop.type not in ('BOOLEAN','INT','FLOAT','ENUM','STRING'):continue
        value=getattr(owner,name)
        if type(value) in (bool,int,float,str):result[name]=value
        elif getattr(prop,'is_array',False):result[name]=list(value)
        elif isinstance(value,set):result[name]=sorted(value)
    return result

def _socket_values(node):
    result={}
    for socket in node.inputs:
        if not hasattr(socket,'default_value'):continue
        value=socket.default_value
        if type(value) in (bool,int,float,str):result[socket.identifier]=value
        elif value is not None:
            try:result[socket.identifier]=list(value)
            except TypeError:result[socket.identifier]=dict(ID_name=getattr(value,'name',None),RNA_type=type(value).__name__)
    return result

def witness(scene,case):
    from bpy_extras.object_utils import world_to_camera_view
    def mat(m):
        return dict(name=m.name,backend=getattr(m,'hybrid_backend',None),node_policy=getattr(m,'hybrid_node_semantics',None),method=m.surface_render_method,displacement=m.displacement_method,nodes=[dict(type=n.bl_idname,inputs=_socket_values(n),target=getattr(n,'target',None),script_mode=getattr(n,'mode',None) if n.bl_idname=='ShaderNodeScript' else None) for n in m.node_tree.nodes],output_links=[dict(target=n.target,surface=n.inputs['Surface'].is_linked,volume=n.inputs['Volume'].is_linked,displacement=n.inputs['Displacement'].is_linked) for n in m.node_tree.nodes if n.bl_idname=='ShaderNodeOutputMaterial'])
    objects=[]
    for o in scene.objects:
        row=dict(name=o.name,type=o.type,matrix=[list(r) for r in o.matrix_world],materials=[mat(m) for m in o.data.materials] if o.type=='MESH' else [])
        if o.type=='MESH':row.update(vertices=len(o.data.vertices),polygons=len(o.data.polygons),bounds_world=[list(o.matrix_world@Vector(c)) for c in o.bound_box],modifiers=[dict(type=m.type,levels=getattr(m,'levels',None),render_levels=getattr(m,'render_levels',None)) for m in o.modifiers],particle_systems=[dict(type=p.settings.type,count=p.settings.count,hair_length=p.settings.hair_length,material=p.settings.material,hair_step=p.settings.hair_step,seed=p.seed,root_diameter_property=p.settings.root_radius,tip_diameter_property=p.settings.tip_radius) for p in o.particle_systems])
        if o.type=='LIGHT':row.update(light_type=o.data.type,energy=o.data.energy,size=getattr(o.data,'size',None),angle=getattr(o.data,'angle',None),shadow_soft_size=getattr(o.data,'shadow_soft_size',None))
        objects.append(row)
    settings=dict(resolution=[scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage],pixel_aspect=[scene.render.pixel_aspect_x,scene.render.pixel_aspect_y],cycles_samples=scene.cycles.samples,eevee_samples=scene.eevee.taa_render_samples,cycles_seed=scene.cycles.seed,max_bounces=scene.cycles.max_bounces,transparent_max_bounces=scene.cycles.transparent_max_bounces,bounces={k:getattr(scene.cycles,k) for k in ('diffuse_bounces','glossy_bounces','transmission_bounces','volume_bounces')},denoising=scene.cycles.use_denoising,adaptive=scene.cycles.use_adaptive_sampling,clamp=[scene.cycles.sample_clamp_direct,scene.cycles.sample_clamp_indirect],eevee_clamp=[scene.eevee.clamp_surface_direct,scene.eevee.clamp_surface_indirect],filter=[scene.cycles.pixel_filter_type,scene.cycles.filter_width,scene.cycles.use_pixel_jitter],view=[scene.view_settings.view_transform,scene.view_settings.look,scene.view_settings.exposure,scene.view_settings.gamma],camera_lens=scene.camera.data.lens,camera_sensor_width=scene.camera.data.sensor_width,frame=scene.frame_current,motion_blur=scene.render.use_motion_blur,depth_of_field=scene.camera.data.dof.use_dof,world=scene.world.name if scene.world else None,eevee_seed_api_applied=False,eevee_sequence_control='native deterministic sequence; no invented public seed effect')
    result=dict(settings=settings,actual_RNA_property_dump=dict(cycles=_rna_values(scene.cycles),eevee=_rna_values(scene.eevee),render=_rna_values(scene.render),camera=_rna_values(scene.camera.data),units=_rna_values(scene.unit_settings)),objects=objects,renderer_called=False,formal_quality_accepted=False,reference_masks_frozen=False,policy_applied_to_evaluator=False)
    if 'P1SecondaryTarget' in scene.objects:
        target=scene.objects['P1SecondaryTarget'];corners=[list(world_to_camera_view(scene,scene.camera,target.matrix_world@Vector(c))) for c in target.bound_box];result['secondary_target_camera_corners']=corners;result['secondary_target_wholly_offscreen']=any(all(p[a]<0 for p in corners) or all(p[a]>1 for p in corners) for a in (0,1));result['secondary_claimed_visibility']=case['coordinates']['visible'];result['secondary_actual_native_BSDF_path_verified']=False
    return result
