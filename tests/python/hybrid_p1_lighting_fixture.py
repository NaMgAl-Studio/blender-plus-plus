"""Controlled original EV forward-lighting point references; not full P1 imaging."""
import bpy
from mathutils import Vector

SAMPLES = 64
RELATIVE_TOLERANCE = 3e-5  # Frozen before stock reference/candidate execution.
CASES = [dict(name=f'{lamp}_{shader}_CLEAR', lamp=lamp, shader=shader, blocked=False)
         for lamp in ('POINT', 'AREA', 'SUN')
         for shader in ('DIFFUSE', 'NPR', 'NESTED_NPR', 'GLOSSY_NPR')]
CASES += [dict(name=f'{lamp}_NPR_OPAQUE', lamp=lamp, shader='NPR', blocked=True)
          for lamp in ('POINT', 'AREA', 'SUN')]

def material(name, shader):
    m = bpy.data.materials.new(name)
    if hasattr(m, 'hybrid_backend'): m.hybrid_backend = 'EEVEE'
    n=m.node_tree.nodes; l=m.node_tree.links; n.clear()
    out=n.new('ShaderNodeOutputMaterial'); out.target='EEVEE'
    m.surface_render_method='BLENDED'  # Explicit native forward reference, not deferred quantization.
    if shader=='OPAQUE':
        emission=n.new('ShaderNodeEmission'); emission.inputs['Strength'].default_value=0
        l.new(emission.outputs[0],out.inputs['Surface']); return m
    bsdf=n.new('ShaderNodeBsdfGlossy' if shader=='GLOSSY_NPR' else 'ShaderNodeBsdfDiffuse')
    bsdf.inputs['Color'].default_value=(.3,.6,.9,1)
    bsdf.inputs['Roughness'].default_value=.3 if shader=='GLOSSY_NPR' else 0
    if shader=='DIFFUSE': l.new(bsdf.outputs[0],out.inputs['Surface']); return m
    rgb=n.new('ShaderNodeShaderToRGB'); l.new(bsdf.outputs[0],rgb.inputs['Shader'])
    emission=n.new('ShaderNodeEmission'); l.new(rgb.outputs['Color'],emission.inputs['Color'])
    if shader=='NESTED_NPR':
        emission.inputs['Strength'].default_value=.4
        nested=n.new('ShaderNodeShaderToRGB'); l.new(emission.outputs[0],nested.inputs['Shader'])
        result=n.new('ShaderNodeEmission'); result.inputs['Strength'].default_value=2.5
        l.new(nested.outputs['Color'],result.inputs['Color']); emission=result
    l.new(emission.outputs[0],out.inputs['Surface']); return m

def build(case, engine='BLENDER_EEVEE'):
    for obj in list(bpy.data.objects): bpy.data.objects.remove(obj,do_unlink=True)
    scene=bpy.context.scene; scene.render.engine=engine; scene.world=None
    # Explicit 16x16 controlled native view. Match its actual selected pixel ray.
    scene.render.resolution_x=scene.render.resolution_y=16; scene.render.resolution_percentage=100
    scene.render.image_settings.file_format='OPEN_EXR'; scene.render.image_settings.color_mode='RGBA'
    scene.render.image_settings.color_depth='32'; scene.render.image_settings.exr_codec='ZIP'
    scene.render.filter_size=0; scene.render.use_compositing=False; scene.render.use_sequencer=False
    scene.render.use_motion_blur=False; scene.eevee.taa_render_samples=SAMPLES
    scene.eevee.taa_samples=32
    scene.eevee.clamp_surface_direct=scene.eevee.clamp_surface_indirect=0
    scene.eevee.direct_light_intensity=scene.eevee.indirect_light_intensity=1
    scene['override_pixel_jitter_sample']=(0.0,0.0)
    scene.view_settings.view_transform='Standard'; scene.view_settings.look='None'
    camera=bpy.data.objects.new('ReferenceCamera',bpy.data.cameras.new('ReferenceCamera'))
    scene.collection.objects.link(camera); scene.camera=camera
    camera.location=(3,0,4) if case['shader']=='GLOSSY_NPR' else (6,-8,6)
    camera.rotation_euler=(-camera.location).to_track_quat('-Z','Y').to_euler()
    camera.data.lens=50; camera.data.sensor_width=36
    bpy.ops.mesh.primitive_plane_add(size=8); receiver=bpy.context.object; receiver.name='NativeEVReceiver'
    receiver.data.materials.append(material('OriginalEV_'+case['shader'],case['shader']))
    if case['blocked']:
        bpy.ops.mesh.primitive_plane_add(size=1,location=(0,0,2)); blocker=bpy.context.object
        blocker.name='OriginalEVOpaqueBlocker'; blocker.data.materials.append(material('Opaque','OPAQUE'))
    lamp=bpy.data.lights.new('NativeSource',case['lamp']); obj=bpy.data.objects.new('NativeSource',lamp)
    scene.collection.objects.link(obj); obj.location=(0,0,5)
    lamp.energy=1.5 if case['lamp']=='SUN' else 1000
    lamp.color=(1,.8,.6)
    if case['lamp']=='AREA': lamp.shape='SQUARE'; lamp.size=.5
    elif case['lamp']=='SUN': lamp.angle=0
    else: lamp.shadow_soft_size=0
    return scene, receiver, obj

def settings(scene):
    return dict(resolution=[scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage],
                samples=scene.eevee.taa_render_samples,viewport_samples=scene.eevee.taa_samples,
                filter_size=scene.render.filter_size,motion_blur=scene.render.use_motion_blur,
                clamp=[scene.eevee.clamp_surface_direct,scene.eevee.clamp_surface_indirect],
                main_camera=list(scene.camera.location),world=None if scene.world is None else scene.world.name)

def pixel_ray(scene, x=8, y=8):
    frame=scene.camera.data.view_frame(scene=scene)
    width=scene.render.resolution_x; height=scene.render.resolution_y
    min_x=min(p.x for p in frame);max_x=max(p.x for p in frame)
    min_y=min(p.y for p in frame);max_y=max(p.y for p in frame)
    camera_point=Vector((min_x+(max_x-min_x)*(x+.5)/width,
                         min_y+(max_y-min_y)*(y+.5)/height,frame[0].z))
    direction=scene.camera.matrix_world.to_3x3()@camera_point
    return dict(origin=list(scene.camera.matrix_world.translation),direction=list(direction),
                lighting_pixel_spread=(max_x-min_x)/width/abs(frame[0].z),
                lighting_width=width,lighting_height=height,lighting_pixel_x=x,lighting_pixel_y=y)


def reference_gpu_position(scene, receiver, directory, pixel=(8,8)):
    """Decode the stock GPU's actual shading point, never its radiance.

    Raster subpixel interpolation is not identical to a mathematical camera-ray
    intersection. Four exact integer channels plus a residual preserve binary32
    geometry for this controlled surface; no colour fitting or candidate data.
    This is reference collection only, never invoked by the candidate evaluator.
    """
    import hashlib, math, struct
    from pathlib import Path
    directory=Path(directory); directory.mkdir(parents=True,exist_ok=False)
    original_materials=list(receiver.data.materials)
    previous_path=scene.render.filepath
    original_settings=settings(scene)
    original_engine=scene.render.engine
    probe=bpy.data.materials.new('IndependentGPUPositionProbe')
    probe.surface_render_method='BLENDED'
    if hasattr(probe,'hybrid_backend'):probe.hybrid_backend='EEVEE'
    receiver.data.materials.clear();receiver.data.materials.append(probe)
    captures={}
    try:
        for field in ('BASE_HI','BASE_LO','MID','LOW_HI','LOW_LO'):
            nodes=probe.node_tree.nodes;links=probe.node_tree.links;nodes.clear()
            output=nodes.new('ShaderNodeOutputMaterial');output.target='EEVEE'
            emission=nodes.new('ShaderNodeEmission');geometry=nodes.new('ShaderNodeNewGeometry')
            def vector_math(operation,value,scale=None,offset=None):
                node=nodes.new('ShaderNodeVectorMath');node.operation=operation
                links.new(value,node.inputs[0])
                if scale is not None:node.inputs['Scale'].default_value=scale
                if offset is not None:node.inputs[1].default_value=(offset,offset,offset)
                return node.outputs[0]
            value=vector_math('SCALE',geometry.outputs['Position'],scale=65536 if field.startswith('LOW') else 1024)
            if field.startswith('BASE'):
                value=vector_math('FLOOR',value);value=vector_math('SCALE',value,scale=1/32)
                if field=='BASE_HI':
                    value=vector_math('FLOOR',value);value=vector_math('ADD',value,offset=256)
                    value=vector_math('SCALE',value,scale=1/512)
                else:value=vector_math('FRACTION',value)
            elif field=='MID':
                value=vector_math('FRACTION',value);value=vector_math('SCALE',value,scale=64)
                value=vector_math('FLOOR',value);value=vector_math('SCALE',value,scale=1/64)
            else:
                value=vector_math('FRACTION',value);value=vector_math('SCALE',value,scale=1024)
                if field=='LOW_HI':
                    value=vector_math('FLOOR',value);value=vector_math('SCALE',value,scale=1/1024)
                else:value=vector_math('FRACTION',value)
            links.new(value,emission.inputs['Color']);links.new(emission.outputs[0],output.inputs['Surface'])
            exr=directory/(field+'.exr');scene.render.filepath=str(exr)
            bpy.ops.render.render(write_still=True)
            image=bpy.data.images.load(str(exr),check_existing=False)
            if list(image.size)!=[scene.render.resolution_x,scene.render.resolution_y]:
                raise AssertionError('Unexpected position-reference image extent')
            at=(pixel[1]*scene.render.resolution_x+pixel[0])*4
            rgb=list(image.pixels[at:at+3]);bpy.data.images.remove(image)
            if not all(math.isfinite(v) and 0<=v<1 for v in rgb):
                raise AssertionError('Position encoding out of qualified domain')
            captures[field]=dict(rgb=rgb,exr=str(exr),sha256=hashlib.sha256(exr.read_bytes()).hexdigest())
        for field,factor in (('BASE_HI',512),('BASE_LO',32),('MID',64),('LOW_HI',1024)):
            if not all(v*factor==round(v*factor) for v in captures[field]['rgb']):
                raise AssertionError('Lossy integer position-reference encoding')
        position=[]
        for i in range(3):
            base=(captures['BASE_HI']['rgb'][i]*512-256)*32+captures['BASE_LO']['rgb'][i]*32
            integer=base*64+captures['MID']['rgb'][i]*64
            residual=captures['LOW_HI']['rgb'][i]+captures['LOW_LO']['rgb'][i]/1024
            value=(integer+residual)/65536
            if struct.unpack('f',struct.pack('f',value))[0]!=value:
                raise AssertionError('Decoded position is not exact binary32')
            position.append(value)
        if position[2]!=0 or not all(-4<=v<=4 for v in position[:2]):
            raise AssertionError('Position reference did not hit the controlled receiver')
        return dict(semantic='ORIGINAL_GPU_SHADING_POSITION_BINARY32_NOT_RADIANCE',
                    position=position,pixel=list(pixel),captures=captures)
    finally:
        receiver.data.materials.clear()
        for material in original_materials:receiver.data.materials.append(material)
        scene.render.filepath=previous_path
        bpy.data.materials.remove(probe)
        if settings(scene)!=original_settings or scene.render.engine!=original_engine:
            raise AssertionError('Position-reference collection changed scene settings')
