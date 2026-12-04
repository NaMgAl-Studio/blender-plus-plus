"""Actual P1-T07 native volume inputs, never a mixed-render acceptance shim.
Perspective50mm/512/five-seed/256+1024/12+16; original CPU renders only.
Both intended EV/CY materials retain their original target node graphs. Stock
Cycles executes all of them as the independent all-CY analytic counterpart.
"""
import importlib.util
from pathlib import Path
import bpy
T=Path(__file__).parent

def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    result=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result

specification=module('p1_absorption_spec',T/'modules/hybrid_p1_volume_spec.py')
base=module('p1_canonical_volume_settings',T/'modules/hybrid_p1_canonical_fixtures.py')
CASES=specification.CASES

def build(name,*,seed,samples,hybrid=False):
    if seed not in specification.SEEDS or samples not in specification.SAMPLES:
        raise ValueError('No quality/seed reduction allowed')
    spec=specification.recipe(name)
    scene=base._base(seed,samples)
    scene.render.engine='CYCLES'
    scene.render.threads_mode='FIXED'
    scene.render.threads=4
    scene.render.use_persistent_data=False
    scene.render.image_settings.exr_codec='ZIP'
    scene.camera.location=(0,0,spec['camera_z'])
    scene.camera.rotation_euler=(0,0,0)
    scene.camera.data.type='PERSP'
    scene.camera.data.lens=spec['camera_lens']
    scene.camera.data.sensor_width=spec['camera_sensor_width']
    scene.camera.data.clip_start=spec['camera_clip_start']
    scene.render.film_transparent=False
    scene.world=bpy.data.worlds.new('P1AnalyticWhiteWorld')
    world=scene.world.node_tree
    world.nodes.clear()
    background=world.nodes.new('ShaderNodeBackground')
    background.inputs['Color'].default_value=(1,1,1,1)
    background.inputs['Strength'].default_value=1.
    output=world.nodes.new('ShaderNodeOutputWorld')
    world.links.new(background.outputs[0],output.inputs[0])
    for box in spec['boxes']:
        material=bpy.data.materials.new('P1Absorption'+str(box['id']))
        material.node_tree.nodes.clear()
        if hybrid:
            material.hybrid_backend={'EV':'EEVEE','CY':'CYCLES'}[box['backend_intent']]
        for target in ('EEVEE','CYCLES'):
            out=material.node_tree.nodes.new('ShaderNodeOutputMaterial')
            out.target=target
            absorption=material.node_tree.nodes.new('ShaderNodeVolumeAbsorption')
            absorption.inputs['Color'].default_value=(*box['absorption_color'],1.)
            absorption.inputs['Density'].default_value=1.
            material.node_tree.links.new(absorption.outputs[0],out.inputs['Volume'])
        center=(box['zmin']+box['zmax'])/2
        half=(box['zmax']-box['zmin'])/2
        bpy.ops.mesh.primitive_cube_add(size=2,location=(0,0,center))
        ob=bpy.context.object
        ob.name='P1ActualMedium'+str(box['id'])
        ob.scale=(box['xy_half_extent'],box['xy_half_extent'],half)
        ob.data.materials.append(material)
    scene['p1_volume_case']=name
    scene['p1_volume_original_reference_only']=not hybrid
    scene['p1_volume_camera_clips_before_integration']=True
    bpy.context.view_layer.update()
    return scene

def witness(scene,name):
    result=base.witness(scene,dict(coordinates=dict(visible=True)))
    result.update(recipe=specification.recipe(name),native_original_volume_graph=True,
                  actual_renderer='ORIGINAL_CYCLES_CPU',
                  intended_backend_labels_are_not_mixed_execution=True,
                  native_mixed_volume_adapter_executed=False)
    return result
