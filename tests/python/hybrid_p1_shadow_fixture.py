"""Input specification shared by independent stock/native shadow experiments.
No reference values are calculated from the candidate renderer."""
import bpy
from mathutils import Vector
COLORS=((.2,.5,.8),(.5,.25,1.))
PIXELS=((7,7),(8,8),(9,8))
def build(case,light_type='POINT',backends=('EEVEE','CYCLES'),hybrid=True,seed=11,samples=64):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s=bpy.context.scene;s.world=None;s.cycles.device='CPU';s.cycles.samples=samples;s.cycles.seed=seed
    s.cycles.use_adaptive_sampling=False;s.cycles.use_denoising=False;s.cycles.use_light_tree=False
    s.cycles.max_bounces=12;s.cycles.diffuse_bounces=12;s.cycles.glossy_bounces=12;s.cycles.transmission_bounces=12
    s.cycles.transparent_max_bounces=128;s.cycles.sample_clamp_direct=0;s.cycles.sample_clamp_indirect=0
    s.cycles.pixel_filter_type='BLACKMAN_HARRIS';s.cycles.filter_width=1.5;s.cycles.use_pixel_jitter=False
    s.render.resolution_x=s.render.resolution_y=16;s.render.resolution_percentage=100
    cam=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));s.collection.objects.link(cam)
    cam.location=(6,-8,6);cam.rotation_euler=(Vector((0,0,0))-cam.location).to_track_quat('-Z','Y').to_euler()
    cam.data.lens=50;cam.data.sensor_width=36;s.camera=cam
    def mat(name,backend,kind,color=(1,1,1),strength=1):
        m=bpy.data.materials.new(name);m.node_tree.nodes.clear();m.use_transparent_shadow=True
        if hybrid:m.hybrid_backend=backend
        for target in ('CYCLES','EEVEE'):
            out=m.node_tree.nodes.new('ShaderNodeOutputMaterial');out.target=target
            actual=not hybrid or target==backend
            if kind=='DIFFUSE':n=m.node_tree.nodes.new('ShaderNodeBsdfDiffuse')
            elif kind=='OPAQUE':n=m.node_tree.nodes.new('ShaderNodeEmission');n.inputs['Strength'].default_value=0
            else:n=m.node_tree.nodes.new('ShaderNodeBsdfTransparent')
            n.inputs['Color'].default_value=(*(color if actual else (0,1,0)),1)
            m.node_tree.links.new(n.outputs[0],out.inputs['Surface'])
            if kind=='UV' and actual:
                coord=m.node_tree.nodes.new('ShaderNodeTexCoord');m.node_tree.links.new(coord.outputs['UV'],n.inputs['Color'])
        return m
    def plane(name,z,material,size=8):
        bpy.ops.mesh.primitive_plane_add(size=size,location=(0,0,z));ob=bpy.context.object;ob.name=name;ob.data.materials.append(material);return ob
    receiver=mat('CY_receiver','CYCLES','DIFFUSE',(.8,.8,.8));plane('Receiver',0,receiver)
    lamp=bpy.data.objects.new('CanonicalLight',bpy.data.lights.new('CanonicalLight',light_type));s.collection.objects.link(lamp);lamp.location=(0,0,5)
    if light_type=='SUN':lamp.data.energy=1;lamp.data.angle=0
    else:lamp.data.energy=1000
    if light_type=='POINT':lamp.data.shadow_soft_size=0
    if light_type=='AREA':lamp.data.shape='SQUARE';lamp.data.size=.5
    layers=[]
    if case=='OPAQUE':layers=[(2,'OPAQUE',(0,0,0))]
    elif case=='TWO_RGB':layers=[(1.5,'TRANS',COLORS[0]),(2.5,'TRANS',COLORS[1])]
    elif case=='COINCIDENT':layers=[(2,'TRANS',COLORS[0]),(2,'TRANS',COLORS[1])]
    elif case=='UV':layers=[(2,'UV',(1,1,1))]
    elif case=='OVERFLOW_COLOCATED':layers=[(2,'TRANS',(.99,.98,.97)) for _ in range(70)]
    elif case!='CLEAR':raise ValueError(case)
    mats=[]
    for i,(z,kind,color) in enumerate(layers):
        m=mat('BlockerMat'+str(i),backends[i%len(backends)],kind,color);mats.append(m)
        plane('Blocker'+str(i),z,m,1)
    return s,mats
