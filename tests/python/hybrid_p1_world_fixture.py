"""Frozen native world/ownership component inputs, NOT formal P1 quality matrix.
16x16, full64 samples, native12/16 bounces, no denoise/adaptation/clamp.
Original renderers and candidate execute their own graphs from these same inputs;
no reference pixels/textures/Film values enter the candidate renderer.
"""
import bpy
CASES=('constant','procedural','off','transparent_world','two_transparent_world',
       'ev_emission','cy_diffuse','cy_mirror','cy_two_glass','glass_to_EV','ev_world_diffuse')
PIXELS=((6,7),(8,7),(9,9))
SAMPLES=64
# Scoped original-repeatability envelope, frozen BEFORE any original/candidate
# executions; NOT approved formal D25/FUP11 image quality thresholds.
MAX_ABS_COMPONENT=3e-5

def build(case,hybrid=False):
    if case not in CASES:raise ValueError(case)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene
    scene.render.resolution_x=scene.render.resolution_y=16
    scene.render.resolution_percentage=100;scene.render.filter_size=0
    scene.render.use_motion_blur=False;scene.render.use_compositing=False;scene.render.use_sequencer=False
    scene.cycles.device='CPU';scene.cycles.samples=64;scene.cycles.seed=11
    scene.cycles.use_adaptive_sampling=False;scene.cycles.use_denoising=False;scene.cycles.use_light_tree=False
    scene.cycles.use_pixel_jitter=False
    for key in ('max_bounces','diffuse_bounces','glossy_bounces','transmission_bounces','volume_bounces'):
        setattr(scene.cycles,key,12)
    scene.cycles.transparent_max_bounces=16
    scene.cycles.sample_clamp_direct=scene.cycles.sample_clamp_indirect=0
    scene.eevee.taa_render_samples=64;scene.eevee.use_taa_reprojection=False
    scene.eevee.clamp_surface_direct=scene.eevee.clamp_surface_indirect=0
    scene['override_pixel_jitter_sample']=[0.,0.]
    scene.view_settings.view_transform='Standard';scene.view_settings.look='None'
    scene.view_settings.exposure=0;scene.view_settings.gamma=1
    scene.render.image_settings.file_format='OPEN_EXR';scene.render.image_settings.color_depth='32'
    scene.render.image_settings.color_mode='RGBA';scene.render.image_settings.exr_codec='ZIP'
    world=bpy.data.worlds.new('ActualOriginalWorld');scene.world=world
    nodes,links=world.node_tree.nodes,world.node_tree.links
    nodes.clear();out=nodes.new('ShaderNodeOutputWorld');bg=nodes.new('ShaderNodeBackground')
    bg.inputs['Color'].default_value=(.25,.5,1.,1);bg.inputs['Strength'].default_value=0 if case=='off' else 2
    links.new(bg.outputs[0],out.inputs['Surface'])
    if case=='procedural':
        coord=nodes.new('ShaderNodeTexCoord');mul=nodes.new('ShaderNodeVectorMath');mul.operation='MULTIPLY_ADD'
        mul.inputs[1].default_value=(.4,.2,.1);mul.inputs[2].default_value=(.5,.4,.3)
        links.new(coord.outputs['Normal'],mul.inputs[0]);links.new(mul.outputs['Vector'],bg.inputs['Color'])
    cam=bpy.data.objects.new('ActualWorldCamera',bpy.data.cameras.new('ActualWorldCamera'))
    scene.collection.objects.link(cam);cam.location=(0,0,5);cam.data.lens=50;cam.data.sensor_width=36;scene.camera=cam
    def material(name,backend,kind,color):
        mat=bpy.data.materials.new(name);nodes,links=mat.node_tree.nodes,mat.node_tree.links;nodes.clear()
        if hybrid:
            mat.hybrid_backend=backend;mat.hybrid_node_semantics='SOURCE_COMPATIBLE';mat.use_transparent_shadow=True
        if backend=='EEVEE':mat.surface_render_method='BLENDED'
        # Both original-target graphs are explicit. Only a source original
        # graph is evaluated; this is not a graph translation in the adapter.
        for target in ('CYCLES','EEVEE'):
            out=nodes.new('ShaderNodeOutputMaterial');out.target=target
            n=nodes.new(dict(TRANSPARENT='ShaderNodeBsdfTransparent',EMISSION='ShaderNodeEmission',
                DIFFUSE='ShaderNodeBsdfDiffuse',MIRROR='ShaderNodeBsdfAnisotropic',GLASS='ShaderNodeBsdfGlass')[kind])
            n.inputs['Color'].default_value=(*color,1)
            if kind=='EMISSION':n.inputs['Strength'].default_value=1
            if kind in ('GLASS','MIRROR'):n.inputs['Roughness'].default_value=0
            if kind=='GLASS':n.inputs['IOR'].default_value=1.25
            links.new(n.outputs[0],out.inputs['Surface'])
        return mat
    def plane(name,z,mat):
        bpy.ops.mesh.primitive_plane_add(size=8,location=(0,0,z));ob=bpy.context.object;ob.name=name;ob.data.materials.append(mat)
    if case in ('transparent_world','two_transparent_world'):
        plane('ActualEVTransmissionA',0,material('ActualEVTransparencyA','EEVEE','TRANSPARENT',(.2,.5,.8)))
        if case=='two_transparent_world':plane('ActualEVTransmissionB',1,material('ActualEVTransparencyB','EEVEE','TRANSPARENT',(.5,.25,1)))
    if case=='ev_emission':plane('ActualEVOriginalEmission',0,material('ActualEVOriginalEmission','EEVEE','EMISSION',(.3,.1,.6)))
    if case in ('cy_diffuse','cy_mirror'):
        plane('ActualNativeCYReceiver',0,material('ActualNativeCYReceiver','CYCLES','DIFFUSE' if case=='cy_diffuse' else 'MIRROR',(.7,.4,.2)))
    if case in ('cy_two_glass','glass_to_EV'):
        for i,z in enumerate((1.,2.)):
            plane('ActualNativeGlass'+str(i),z,material('ActualNativeGlass'+str(i),'CYCLES','GLASS',(1.,1.,1.)))
        if case=='glass_to_EV':plane('ActualOfferedEVEmission',0,material('ActualOfferedEVEmission','EEVEE','EMISSION',(.3,.1,.6)))
    if case=='ev_world_diffuse':plane('ActualEVWorldLighting',0,material('ActualEVWorldLighting','EEVEE','DIFFUSE',(.7,.4,.2)))
    scene.render.engine='BLENDER_EEVEE' if case=='ev_world_diffuse' else 'CYCLES'
    return scene

def settings(scene):
    return dict(resolution=[scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage],
        samples=scene.cycles.samples,eevee_samples=scene.eevee.taa_render_samples,seed=scene.cycles.seed,
        max_bounces=scene.cycles.max_bounces,transparent_bounces=scene.cycles.transparent_max_bounces,
        adaptive=scene.cycles.use_adaptive_sampling,denoise=scene.cycles.use_denoising,
        motion_blur=scene.render.use_motion_blur,filter_size=scene.render.filter_size,
        world_strength=next(n for n in scene.world.node_tree.nodes if n.bl_idname=='ShaderNodeBackground').inputs['Strength'].default_value)
