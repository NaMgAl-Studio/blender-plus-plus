"""Frozen nonzero native sphere-reflection / true EV-emission ablation inputs.
Not formal P1 quality. Original64/16x16/12+16, original probe resolution,
no denoising/clamp/adaptation. Specular receiver and OFF-CAMERA REAL emissive
mesh; no lamp approximation, fitted texture, fake mesh light or reference input.
"""
import hashlib,importlib.util
from pathlib import Path
import bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view
BASE=Path(__file__).with_name('hybrid_p1_world_fixture_v2.py')
if hashlib.sha256(BASE.read_bytes()).hexdigest()!='0917d132d22e7064854e9dff75e782cb27b0bda2c35fe15cc1858db3145b23c9':raise RuntimeError('Frozen original world fixture changed')
spec=importlib.util.spec_from_file_location('unchanged_probe_emission_world_base',BASE)
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
CASES=('on','probe_off','emitter_off','both_off')
PIXELS,SAMPLES=base.PIXELS,base.SAMPLES
MAX_ABS_SHADER_COMPONENT=base.MAX_ABS_COMPONENT
WORLD_NAME='ActualOriginalWorld'
RECEIVER='ActualEVWorldLighting'
EMITTER='ActualOffscreenTrueEVEmitter'
PROBE='ActualEmissionSphereProbe'


def set_case(scene,case):
    if case not in CASES:raise ValueError(case)
    probe=bpy.data.objects[PROBE]
    probe.hide_render=case in ('probe_off','both_off')
    material=bpy.data.objects[EMITTER].data.materials[0]
    strength=0. if case in ('emitter_off','both_off') else 4.
    for n in material.node_tree.nodes:
        if n.bl_idname=='ShaderNodeEmission':n.inputs['Strength'].default_value=strength
    scene['probe_emission_case']=case
    bpy.context.view_layer.update()


def build(case,hybrid=False):
    scene=base.build('ev_world_diffuse',hybrid)
    scene.eevee.use_raytracing=False  # controlled PROBE-only estimator isolation, not deleting the screen tests
    bg=next(n for n in scene.world.node_tree.nodes if n.bl_idname=='ShaderNodeBackground')
    bg.inputs['Strength'].default_value=0.
    cam=scene.camera;cam.location=(0.,-6.,5.)
    cam.rotation_euler=(Vector((0.,0.,0.))-cam.location).to_track_quat('-Z','Y').to_euler()
    material=bpy.data.objects[RECEIVER].data.materials[0]
    for n in tuple(material.node_tree.nodes):
        if n.bl_idname=='ShaderNodeBsdfDiffuse':
            targets=[link.to_socket for link in n.outputs[0].links]
            material.node_tree.nodes.remove(n)
            glossy=material.node_tree.nodes.new('ShaderNodeBsdfAnisotropic')
            glossy.inputs['Color'].default_value=(.8,.6,.4,1.)
            glossy.inputs['Roughness'].default_value=0.
            for socket in targets:material.node_tree.links.new(glossy.outputs[0],socket)
    emissive=bpy.data.materials.new('ActualTrueEVEmitterMaterial')
    emissive.surface_render_method='BLENDED';emissive.use_backface_culling=False
    if hybrid:
        emissive.hybrid_backend='EEVEE';emissive.hybrid_node_semantics='SOURCE_COMPATIBLE';emissive.use_transparent_shadow=True
    nodes,links=emissive.node_tree.nodes,emissive.node_tree.links;nodes.clear()
    for target in ('EEVEE','CYCLES'):
        out=nodes.new('ShaderNodeOutputMaterial');out.target=target
        emission=nodes.new('ShaderNodeEmission');emission.inputs['Color'].default_value=(.75,.125,.5,1.);emission.inputs['Strength'].default_value=4.
        links.new(emission.outputs[0],out.inputs['Surface'])
    bpy.ops.mesh.primitive_plane_add(size=4.,location=(0.,4.,3.))
    emitter=bpy.context.object;emitter.name=EMITTER;emitter.data.materials.append(emissive)
    data=bpy.data.lightprobes.new(PROBE,type='SPHERE');data.influence_distance=8.;data.clip_start=.1;data.clip_end=100.
    probe=bpy.data.objects.new(PROBE,data);probe.location=(0.,0.,1.5);scene.collection.objects.link(probe)
    set_case(scene,case)
    return scene


def settings(scene):
    return dict(base.settings(scene),probe_resolution=scene.eevee.gi_cubemap_resolution,
        raytracing=scene.eevee.use_raytracing,camera_location=list(scene.camera.location),camera_rotation=list(scene.camera.rotation_euler),
        probe_hidden=bpy.data.objects[PROBE].hide_render,probe_position=list(bpy.data.objects[PROBE].location),
        emitter_strength=[n.inputs['Strength'].default_value for n in bpy.data.objects[EMITTER].data.materials[0].node_tree.nodes if n.bl_idname=='ShaderNodeEmission'],
        emission_case=scene['probe_emission_case'])


def input_witness(scene):
    emitter=bpy.data.objects[EMITTER]
    corners=[emitter.matrix_world@Vector(corner) for corner in emitter.bound_box]
    ndcs=[list(world_to_camera_view(scene,scene.camera,corner)) for corner in corners]
    offscreen=all(p[2]>0 and (p[0]<0 or p[0]>1 or p[1]<0 or p[1]>1) for p in ndcs)
    # An axis-separating clip test is stronger than all-corners individually out.
    separated=any(all(p[axis]<0 for p in ndcs) or all(p[axis]>1 for p in ndcs) for axis in (0,1))
    return dict(emitter_world_corners=[list(c) for c in corners],emitter_camera_ndc=ndcs,
                emitter_wholly_outside_primary_frustum=offscreen and separated,
                lights=sum(o.type=='LIGHT' for o in scene.objects),objects=len(scene.objects),
                receiver=RECEIVER,emitter=EMITTER,probe=PROBE)
