"""Capture actual animated GPU EV queries on original Cycles camera paths.
No reference files, expected radiance, output images or fitted shader inputs are
read by this process. Verification is independent and post-render only.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import sys
import traceback
from pathlib import Path
import bpy
import _cycles

p = argparse.ArgumentParser()
for name in ('out', 'fixture', 'order'):
    p.add_argument('--' + name, required=True)
p.add_argument('--frame', type=int)
a = p.parse_args(sys.argv[sys.argv.index('--') + 1:])
root = Path(a.out).resolve()
root.mkdir(parents=True, exist_ok=False)
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path, value): Path(path).write_text(json.dumps(value, indent=2), encoding='utf8')
r = dict(status='RUNNING', scope='48-frame animated world/probe invalidation component only; NOT GI tiers, final HALF Beauty, formal quality, common shutter or P1.',
         p1_complete=False, may_close_R05=False, formal_quality_accepted=False,
         binary=bpy.app.binary_path, binary_sha256=sha(bpy.app.binary_path),
         fixture_sha256=sha(a.fixture), script_sha256=sha(__file__),
         reference_inputs_passed_to_renderer=False, order=a.order,
         checks=[], frames=[], started_at=datetime.datetime.now().astimezone().isoformat())
received = []
requests = []
def check(name, value):
    r['checks'].append(dict(name=name, passed=bool(value)))
    if not value: raise AssertionError(name)
class Capture(bpy.types.RenderEngine):
    bl_idname = 'BLENDERPP_WORLD_ANIMATION'
    bl_label = 'Actual animated native world component'
    bl_use_shading_nodes = True
    def render(self, dg):
        try:
            received.append(dict(mode=dg.mode, frame_time=dg.scene_eval.frame_current_final,
                expected_world_uid=dg.scene_eval.world.original.session_uid,
                evaluated_signal=f.observed(dg.scene_eval),
                results=_cycles.debug_hybrid_native_paths(
                    self.as_pointer(), bpy.context.preferences.as_pointer(), bpy.data.as_pointer(),
                    dg.as_pointer(), requests, 0, 2, 1, None, 1, 0, 1, 1, 2)))
        except Exception:
            received.append(dict(error=traceback.format_exc()))
try:
    check('actual_candidate_RNA_not_original', 'hybrid_backend' in bpy.types.Material.bl_rna.properties)
    spec = importlib.util.spec_from_file_location('frozen_animated_world_inputs', a.fixture)
    f = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(f)
    frames = f.FRAMES if a.order == 'ordered' else f.SHUFFLED
    if a.order == 'cold': frames = (a.frame,)
    check('frozen_order_not_shortened', a.order in ('ordered', 'shuffled', 'purged', 'cold') and
          (a.order != 'cold' or a.frame in f.SHUFFLED))
    requests[:] = [(x, y, sample) for x, y in f.PIXELS for sample in range(f.SAMPLES)]
    bpy.utils.register_class(Capture)
    scene = f.build(True)
    r['settings'] = f.settings(scene)
    for index, frame in enumerate(frames):
        if a.order == 'purged':
            scene = f.build(True)  # actual factory reset, no retained IDs or world/probe resources
        scene.frame_set(frame)
        observed = f.observed(scene)
        check(str(index) + '_real_RNA_animation_not_handwritten_time',
              observed == dict(frame=frame, subframe=0., **f.signal(frame)))
        scene.render.engine = Capture.bl_idname
        check(str(index) + '_engine_DNA_RNA_roundtrip', len(Capture.bl_idname.encode()) < 32 and
              scene.render.engine == Capture.bl_idname)
        before = len(received)
        operation = bpy.ops.render.render()
        check(str(index) + '_actual_render_callback', operation == {'FINISHED'} and len(received) == before + 1)
        data = received.pop()
        path = root / ('frame-%02d.json' % frame)
        save(path, data)
        check(str(index) + '_actual_render_depsgraph_complete_no_error',
              'error' not in data and data['mode'] == 'RENDER' and data['frame_time'] == frame)
        check(str(index) + '_evaluated_world_animation_not_stale', data['evaluated_signal'] == observed)
        check(str(index) + '_all_three_pixels_all64_original_camera_samples',
              [tuple(q['pixel']) for q in data['results']] == requests and
              all(q['status'] == 'CompleteNativePath' and q['time'] == frame for q in data['results']))
        check(str(index) + '_original_quality_inputs_never_reduced', f.settings(scene) == r['settings'])
        r['frames'].append(dict(frame=frame, evaluated_signal=observed,
            capture=dict(path=str(path), sha256=sha(path)),
            actual_native_parent_requests=len(requests),
            history_reset='FULL_FACTORY_SCENE_REBUILD' if a.order == 'purged' else
                          'FRESH_PROCESS_SINGLE_FRAME' if a.order == 'cold' else 'RETAIN_SCENE_IDS_AND_ANIMATION'))
        save(root / 'running.json', r)
        print('ACTUAL_WORLD_FRAME', a.order, frame, len(requests), flush=True)
    r['status'] = 'CAPTURED_REAL_ANIMATED_WORLD_NATIVE_PATHS_NOT_INDEPENDENT_VERIFICATION_OR_P1'
except Exception:
    r.update(status='FAILED', traceback=traceback.format_exc())
    raise
finally:
    if Capture.is_registered: bpy.utils.unregister_class(Capture)
    r.update(pass_count=sum(c['passed'] for c in r['checks']),
             actual_native_parent_requests=sum(x['actual_native_parent_requests'] for x in r['frames']),
             finished_at=datetime.datetime.now().astimezone().isoformat())
    save(root / 'results.json', r)
    print(r['status'], r['pass_count'], flush=True)
