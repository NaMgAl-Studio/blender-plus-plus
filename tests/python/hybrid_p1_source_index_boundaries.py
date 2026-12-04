"""Production GPU IBO decoder boundaries, not shading or full P1 acceptance.

Both large cases exceed the real production decoder's bounded row policy;
physical GPU limits are reported unchanged and are NOT claimed exceeded. Every
element is checked natively, not only a checksum/sample. No diagnostic-only cap.
Original render tests and formal quality settings remain untouched.
"""
import argparse
import datetime
import hashlib
import json
import math
from pathlib import Path
import sys
import traceback
import uuid

import bpy
import _cycles

parser = argparse.ArgumentParser()
group = parser.add_mutually_exclusive_group(required=True)
group.add_argument('--out')
group.add_argument('--out-root')
args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
root = Path(args.out).resolve() if args.out else Path(args.out_root).resolve() / (
    datetime.datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8])
root.mkdir(parents=True, exist_ok=False)
report = dict(status='RUNNING', scope='Actual GPU decoder base/subrange/production 2D only; NOT surface/SSS/P1',
              binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(), checks=[], captures=[])
received = []


class Capture(bpy.types.RenderEngine):
    bl_idname = 'BLENDERPP_SOURCE_IBO_BOUNDS'
    bl_label = 'Production Source IBO decoder boundaries'

    def render(self, depsgraph):
        try:
            received.append(dict(mode=depsgraph.mode,
                                 result=_cycles.debug_hybrid_source_index_boundaries(depsgraph.as_pointer())))
        except Exception as exc:
            received.append(dict(error=str(exc), traceback=traceback.format_exc()))


def check(name, value):
    report['checks'].append(dict(name=name, passed=bool(value)))
    if not value:
        raise AssertionError(name)


def verify(tag, capture):
    check(tag + '_real_render_depsgraph', capture.get('mode') == 'RENDER' and 'error' not in capture)
    result = capture['result']
    check(tag + '_actual_native_gpu_endpoint_complete', result['status'] == 'CompleteActualSourceIndexBoundariesNotP1')
    max_x, max_y = result['max_groups_x'], result['max_groups_y']
    check(tag + '_actual_hardware_limits', isinstance(max_x, int) and max_x > 0 and max_y >= 2)
    row = result['production_row_groups']
    check(tag + '_real_production_row_not_claimed_hardware_limit', row == min(max_x, 65535))
    large = (row * 64 // 3 + 1) * 3
    check(tag + '_full_production_row_crossed', large > row * 64)
    settings = [
        ('native16_high_base_parent', 30, 0, 100003, 16, 65519),
        ('native16_high_base_odd_subrange', 21, 3, 100003, 16, 65519),
        ('native16_high_base_empty_subrange', 0, 3, 100003, 16, 65519),
        ('native16_last_compressible_range', 93, 3, 100003, 16, 65535),
        ('native32_first_uncompressible_range', 93, 3, 0, 32, 65536),
        ('native32_wide_odd_subrange', 93, 3, 0, 32, 262139),
        ('native16_production_2D_row_boundary', large, 3, 100003, 16, 65519),
        ('native32_production_2D_row_boundary', large, 3, 0, 32, 262139),
    ]
    check(tag + '_all9_distinct_cases_not_subset', len(result['cases']) == 9 and
          len({c['name'] for c in result['cases']}) == 9 and
          [c['name'] for c in result['cases']] == [s[0] for s in settings] + ['native_uninitialized_rejected'])
    for native, (name, count, start, base, bits, width) in zip(result['cases'], settings):
        prefix = tag + '_' + name
        check(prefix + '_real_native_compression_start_base_count',
              (native['index_count'], native['index_start'], native['index_base'], native['index_bits']) ==
              (count, start, base, bits))
        check(prefix + '_every_original_element_compared_no_mismatch',
              native['status'] == 'CompleteActualGPUIndexDecode' and
              native['compared_count'] == count and native['mismatch_count'] == 0)
        groups = math.ceil(count / 64)
        gx = min(groups, row)
        gy = math.ceil(groups / gx) if gx else 0
        check(prefix + '_actual_dispatch_dimensions', (native['groups_x'], native['groups_y']) == (gx, gy))
        if count:
            expected_first = 100003 if start == 0 else 100003 + (start * 7919 + 17) % width
            expected_last = 100003 + ((start + count - 1) * 7919 + 17) % width
            check(prefix + '_independent_endpoint_oracle', native['expected_first'] == native['actual_first'] == expected_first and
                  native['expected_last'] == native['actual_last'] == expected_last)
        else:
            check(prefix + '_empty_not_read_as_parent', all(native[k] == 0 for k in
                  ('expected_first', 'actual_first', 'expected_last', 'actual_last', 'groups_x', 'groups_y')))
        if 'production_2D' in name:
            check(prefix + '_actual_production_row_crossed_and_second_row_written',
                  count > row * 64 and gx == row and gy >= 2 and native['compared_count'] == count)
    rejection = result['cases'][-1]
    check(tag + '_uninitialized_not_default_zero_success',
          rejection['status'] == 'ExpectedNativeUninitializedRejection' and rejection['compared_count'] == 0)


try:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    camera = bpy.data.objects.new('Camera', bpy.data.cameras.new('Camera'))
    scene.collection.objects.link(camera)
    scene.camera = camera
    scene.render.resolution_x = scene.render.resolution_y = 16
    scene.render.resolution_percentage = 100
    bpy.utils.register_class(Capture)
    scene.render.engine = Capture.bl_idname
    check('engine_id_stored_exact_not_truncated_fallback', scene.render.engine == Capture.bl_idname and len(Capture.bl_idname) < 32)
    viewport = _cycles.debug_hybrid_source_index_boundaries(bpy.context.evaluated_depsgraph_get().as_pointer())
    check('viewport_explicitly_rejected_not_native_render',
          viewport['status'] == 'SourceIndexBoundaryRequiresRenderDepsgraph' and viewport['cases'] == [])
    for tag in ('actual_native_gpu_boundaries', 'clean_rerender_after_rejections'):
        previous = len(received)
        check(tag + '_actual_requested_engine_not_fallback', scene.render.engine == Capture.bl_idname)
        bpy.ops.render.render()
        check(tag + '_one_real_callback', len(received) == previous + 1)
        capture = received[-1]
        dest = root / (tag + '.json')
        dest.write_text(json.dumps(capture, indent=2), encoding='utf-8')
        report['captures'].append(dict(path=str(dest), sha256=hashlib.sha256(dest.read_bytes()).hexdigest()))
        verify(tag, capture)
    check('complete_rerender_same_native_GPU_results', received[0] == received[1])
    report['status'] = 'PASS_ACTUAL_GPU_SOURCE_INDEX_BOUNDARIES_NOT_FULL_P1'
except Exception:
    report['status'] = 'FAILED'
    report['traceback'] = traceback.format_exc()
    raise
finally:
    report['script_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report['pass_count'] = sum(c['passed'] for c in report['checks'])
    report['finished_at'] = datetime.datetime.now().astimezone().isoformat()
    (root / 'results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    if Capture.is_registered:
        bpy.utils.unregister_class(Capture)
print('BLENDERPP_SOURCE_INDEX_BOUNDARIES', report['status'], report['pass_count'])
