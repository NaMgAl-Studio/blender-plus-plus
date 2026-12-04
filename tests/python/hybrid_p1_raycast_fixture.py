"""Frozen geometry/node inputs shared by unmodified reference and native service tests.
Reference captures are not mixed/nonlocal/quality acceptance.
"""
import math
import bpy
from mathutils import Vector
ATTRS=[('R6_scalar',1),('R6_vector',0),('R6_color',0),('R6_color',2),('R6_byte',0),('R6_byte',2),('UVMap',0),('R6_missing',1),('R6_missing',0),('R6_missing',2)]
def build(merged=False,backend='CYCLES',seed=11,samples=256,resolution=512,floor_diagonal='NEGATIVE'):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene;scene.world=None;scene.render.engine='CYCLES';scene.cycles.device='CPU'
    scene.render.resolution_x=scene.render.resolution_y=resolution;scene.render.resolution_percentage=100
    scene.render.pixel_aspect_x=scene.render.pixel_aspect_y=1
    scene.cycles.samples=samples;scene.cycles.seed=seed;scene.cycles.use_adaptive_sampling=False;scene.cycles.use_denoising=False
    scene.cycles.max_bounces=scene.cycles.diffuse_bounces=scene.cycles.glossy_bounces=scene.cycles.transmission_bounces=scene.cycles.volume_bounces=12
    scene.cycles.transparent_max_bounces=16;scene.cycles.use_light_tree=False;scene.cycles.sample_clamp_direct=scene.cycles.sample_clamp_indirect=0
    scene.cycles.use_pixel_jitter=False;scene.cycles.pixel_filter_type='BLACKMAN_HARRIS';scene.cycles.filter_width=1.5
    scene.eevee.taa_render_samples=samples;scene.eevee.use_taa_reprojection=False
    scene.eevee.clamp_surface_direct=scene.eevee.clamp_surface_indirect=0
    scene.view_settings.view_transform='Standard';scene.view_settings.look='None';scene.view_settings.exposure=0;scene.view_settings.gamma=1
    cam=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));scene.collection.objects.link(cam);cam.location=(0,0,5);cam.data.lens=50;cam.data.sensor_width=36;scene.camera=cam
    def mat(name):
        m=bpy.data.materials.new(name);m.node_tree.nodes.clear();e=m.node_tree.nodes.new('ShaderNodeEmission');e.inputs['Color'].default_value=(.1,.2,.3,1)
        o=m.node_tree.nodes.new('ShaderNodeOutputMaterial');m.node_tree.links.new(e.outputs[0],o.inputs['Surface'])
        if hasattr(m,'hybrid_backend'):m.hybrid_backend=backend
        return m,e
    caller,emission=mat('CallerOriginalGraph');targetmat,_=mat('TargetOriginalGraph')
    floor=[(-2,-2,0),(2,-2,0),(2,2,0),(-2,2,0)]
    if floor_diagonal=='NEGATIVE':floor=floor[1:]+floor[:1]
    elif floor_diagonal!='POSITIVE':raise ValueError('Unknown frozen floor triangulation')
    remote=[(2,-1,1),(4,-1,1),(4,1,1),(2,1,1)]
    def mesh(name,vertices,faces,mats):
        me=bpy.data.meshes.new(name);me.from_pydata(vertices,[],faces);me.update();ob=bpy.data.objects.new(name,me);scene.collection.objects.link(ob)
        for m in mats:me.materials.append(m)
        for poly in me.polygons:poly.use_smooth=False
        scalar=me.attributes.new('R6_scalar','FLOAT','POINT');vector=me.attributes.new('R6_vector','FLOAT_VECTOR','POINT');color=me.color_attributes.new('R6_color','FLOAT_COLOR','POINT');byte=me.color_attributes.new('R6_byte','BYTE_COLOR','CORNER')
        uv=me.uv_layers.new(name='UVMap')
        for i,v in enumerate(me.vertices):
            x,y,z=v.co;scalar.data[i].value=.2+.05*x+.07*y;vector.data[i].vector=(.1+.02*x,.3+.03*y,.8);color.data[i].color=(.2+.025*x,.4+.04*y,.6,.7+.03*x)
        for i,loop in enumerate(me.loops):
            x,y,z=me.vertices[loop.vertex_index].co;byte.data[i].color=(.2+.02*x,.35+.03*y,.55,.65+.01*x);uv.data[i].uv=(.5+.05*x,.5+.05*y)
        return ob
    if merged:
        callerobj=mesh('CallerAndRemote',floor+remote,[(0,1,2,3),(4,5,6,7)],[caller,targetmat]);callerobj.data.polygons[1].material_index=1;target=callerobj
    else:
        callerobj=mesh('CallerPlane',floor,[(0,1,2,3)],[caller]);target=mesh('RemoteTarget',remote,[(0,1,2,3)],[targetmat])
    return scene,callerobj,target,caller,emission

def attach_original_node(material,emission,output,direction=(3,0,1),only_local=False,length=5):
    nodes=material.node_tree.nodes;links=material.node_tree.links;rc=nodes.new('ShaderNodeRaycast');rc.only_local=only_local;rc.inputs['Length'].default_value=length
    d=nodes.new('ShaderNodeCombineXYZ')
    for axis,value in zip('XYZ',direction):d.inputs[axis].default_value=value
    links.new(d.outputs[0],rc.inputs['Direction'])
    items=[('FLOAT','Scalar','R6_scalar'),('VECTOR','Vector','R6_vector'),('RGBA','Color','R6_color'),('RGBA','Byte','R6_byte'),('VECTOR','UV','UVMap'),('RGBA','Missing','R6_missing')]
    for typ,name,attr in items:
        rc.sample_attribute_items.new(typ,name);rc.inputs[name].default_value=attr
    socket=rc.outputs[output]
    # Preserve negative vector channels in physical emission through fixed encoding.
    if output in ('Hit Normal','Hit Position'):
        add=nodes.new('ShaderNodeVectorMath');add.operation='ADD';add.inputs[1].default_value=(5,5,5);links.new(socket,add.inputs[0]);scale=nodes.new('ShaderNodeVectorMath');scale.operation='SCALE';scale.inputs['Scale'].default_value=.1;links.new(add.outputs[0],scale.inputs[0]);socket=scale.outputs[0]
    links.new(socket,emission.inputs['Color']);return rc
