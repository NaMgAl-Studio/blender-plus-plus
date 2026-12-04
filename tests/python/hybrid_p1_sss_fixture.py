"""Independent original SSS diagnostic inputs, not full P1 quality acceptance.
Uses existing query-view16x16/64 domain; formal512/5seeds/256+1024/32x48 remain.
"""
import bpy
CASES=('root_uniform','root_varying_radius_color','adjacent_objects','negative_nonuniform','nested_NPR_remaining_SSS','split_radiance')
def build(case,engine='BLENDER_EEVEE'):
    if case not in CASES:raise ValueError(case)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s=bpy.context.scene;s.render.engine=engine;s.world=None
    s.render.resolution_x=s.render.resolution_y=16;s.render.resolution_percentage=100;s.render.filter_size=0
    s['override_pixel_jitter_sample']=[0.,0.]
    s.cycles.samples=s.eevee.taa_render_samples=64;s.cycles.seed=11
    s.cycles.use_adaptive_sampling=False;s.cycles.use_denoising=False
    s.cycles.max_bounces=s.cycles.diffuse_bounces=s.cycles.glossy_bounces=s.cycles.transmission_bounces=s.cycles.volume_bounces=12
    s.cycles.transparent_max_bounces=16;s.cycles.sample_clamp_direct=s.cycles.sample_clamp_indirect=0
    s.eevee.clamp_surface_direct=32 if case=='split_radiance' else 0;s.eevee.clamp_surface_indirect=0;s.eevee.use_taa_reprojection=False
    s.view_settings.view_transform='Standard';s.view_settings.look='None';s.view_settings.exposure=0;s.view_settings.gamma=1
    s.render.image_settings.file_format='OPEN_EXR';s.render.image_settings.color_mode='RGBA';s.render.image_settings.color_depth='32'
    cam=bpy.data.objects.new('OriginalSSSCamera',bpy.data.cameras.new('OriginalSSSCamera'));s.collection.objects.link(cam);cam.location=(0,0,5);cam.data.lens=50;cam.data.sensor_width=36;s.camera=cam
    def material(name,color):
        m=bpy.data.materials.new(name)
        if hasattr(m,'hybrid_backend'):m.hybrid_backend='EEVEE'
        n=m.node_tree.nodes;l=m.node_tree.links;n.clear();ss=n.new('ShaderNodeSubsurfaceScattering');ss.inputs['Color'].default_value=(*color,1);ss.inputs['Scale'].default_value=2.;ss.inputs['Radius'].default_value=(1,.35,.12)
        out=n.new('ShaderNodeOutputMaterial');out.target='EEVEE';l.new(ss.outputs[0],out.inputs['Surface'])
        if case in ('root_varying_radius_color','negative_nonuniform'):
            uv=n.new('ShaderNodeTexCoord');sep=n.new('ShaderNodeSeparateXYZ');l.new(uv.outputs['UV'],sep.inputs[0]);co=n.new('ShaderNodeCombineXYZ');l.new(sep.outputs['X'],co.inputs['X']);l.new(sep.outputs['Y'],co.inputs['Y']);co.inputs['Z'].default_value=.3;l.new(co.outputs[0],ss.inputs['Color'])
            rad=n.new('ShaderNodeVectorMath');rad.operation='ADD';rad.inputs[1].default_value=(.2,.1,.05);l.new(uv.outputs['UV'],rad.inputs[0]);l.new(rad.outputs[0],ss.inputs['Radius'])
        if case=='nested_NPR_remaining_SSS':
            diff=n.new('ShaderNodeBsdfDiffuse');rgb=n.new('ShaderNodeShaderToRGB');l.new(diff.outputs[0],rgb.inputs['Shader']);ramp=n.new('ShaderNodeValToRGB');ramp.color_ramp.interpolation='CONSTANT';ramp.color_ramp.elements[0].color=(.03,.01,.02,1);ramp.color_ramp.elements[1].position=.5;ramp.color_ramp.elements[1].color=(.2,.15,.07,1);l.new(rgb.outputs['Color'],ramp.inputs['Fac']);em=n.new('ShaderNodeEmission');l.new(ramp.outputs['Color'],em.inputs['Color']);add=n.new('ShaderNodeAddShader');l.new(em.outputs[0],add.inputs[0]);l.new(ss.outputs[0],add.inputs[1]);l.new(add.outputs[0],out.inputs['Surface'])
        return m
    if case=='adjacent_objects':
        for x,c in ((-1,(.6,.05,.03)),(1,(.03,.5,.1))):
            bpy.ops.mesh.primitive_plane_add(size=2,location=(x,0,0));bpy.context.object.data.materials.append(material('ActualAdjacentSSS'+str(x),c))
    else:
        bpy.ops.mesh.primitive_plane_add(size=4);ob=bpy.context.object;ob.data.materials.append(material('OriginalRootSSS',(.5,.2,.1)))
        if case=='negative_nonuniform':ob.scale=(-1.25,.8,1)
    lamp=bpy.data.objects.new('OriginalAreaLight',bpy.data.lights.new('OriginalAreaLight','AREA'));s.collection.objects.link(lamp);lamp.location=(1.6,-1.1,1.8);lamp.rotation_euler=(-lamp.location).to_track_quat('-Z','Y').to_euler();lamp.data.energy=300;lamp.data.shape='SQUARE';lamp.data.size=.3
    # Actual irradiance gradient/shadow, never fabricated neighbourhood values.
    bpy.ops.mesh.primitive_cube_add(size=.45,location=(.55,.15,.65));blocker=bpy.context.object;bm=bpy.data.materials.new('OriginalOpaqueBlocker')
    if hasattr(bm,'hybrid_backend'):bm.hybrid_backend='EEVEE'
    n=bm.node_tree.nodes;l=bm.node_tree.links;n.clear();diff=n.new('ShaderNodeBsdfDiffuse');out=n.new('ShaderNodeOutputMaterial');out.target='EEVEE';l.new(diff.outputs[0],out.inputs['Surface']);blocker.data.materials.append(bm)
    return s
