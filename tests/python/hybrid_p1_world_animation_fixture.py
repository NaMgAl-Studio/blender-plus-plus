"""Real RNA world animation, scoped mechanism evidence, NOT formal P1 quality.
Extend (never edit) the frozen world fixture. All 48 frames retain 16x16,
64 samples and 12/16 bounces. Six black frames test actual probe invalidation.
The formal 512x512/five-seed/256+1024 matrix remains required separately.
"""
import hashlib
import importlib.util
from pathlib import Path
import bpy
from bpy_extras.anim_utils import action_get_channelbag_for_slot

BASE = Path(__file__).with_name('hybrid_p1_world_fixture_v2.py')
if hashlib.sha256(BASE.read_bytes()).hexdigest() != '0917d132d22e7064854e9dff75e782cb27b0bda2c35fe15cc1858db3145b23c9':
    raise RuntimeError('Frozen v2 world inputs changed')
spec = importlib.util.spec_from_file_location('unchanged_world_animation_base', BASE)
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
FRAMES = tuple(range(1, 49))
SHUFFLED = (48, 1, 24, 2, 47, 23)
BLACK = (8, 9, 24, 25, 40, 41)
PIXELS, SAMPLES = base.PIXELS, base.SAMPLES

def signal(frame):
    if frame not in FRAMES:
        raise ValueError('Outside frozen 48 frame domain')
    color = tuple((1 + (frame * k) % 8) / 8 for k in (3, 5, 7)) + (1.,)
    strength = 0. if frame in BLACK else (1 + (frame * 5) % 15) / 4
    return dict(color=list(color), strength=strength)

def observed(scene):
    bg = next(n for n in scene.world.node_tree.nodes if n.bl_idname == 'ShaderNodeBackground')
    return dict(frame=scene.frame_current, subframe=scene.frame_subframe,
                color=list(bg.inputs['Color'].default_value),
                strength=bg.inputs['Strength'].default_value)

def build(hybrid=False):
    scene = base.build('ev_world_diffuse', hybrid)
    scene.frame_start, scene.frame_end = 1, 48
    tree = scene.world.node_tree
    bg = next(n for n in tree.nodes if n.bl_idname == 'ShaderNodeBackground')
    for frame in FRAMES:
        value = signal(frame)
        for socket, key in (('Color', 'color'), ('Strength', 'strength')):
            bg.inputs[socket].default_value = value[key]
            if not bg.inputs[socket].keyframe_insert(data_path='default_value', frame=frame):
                raise RuntimeError('Real world RNA keyframe insertion failed')
    bag = action_get_channelbag_for_slot(tree.animation_data.action, tree.animation_data.action_slot)
    if bag is None or len(bag.fcurves) != 5 or any(len(c.keyframe_points) != 48 for c in bag.fcurves):
        raise RuntimeError('Missing real five-channel world RNA animation')
    for curve in bag.fcurves:
        for point in curve.keyframe_points:
            point.interpolation = 'LINEAR'
    scene.frame_set(1)
    return scene

def settings(scene):
    result = base.settings(scene)
    # Animated strength/color are recorded separately for each evaluated frame.
    del result['world_strength']
    return dict(result, frame_range=[scene.frame_start, scene.frame_end],
                animation_channels=5, animation_keys_per_channel=48)
