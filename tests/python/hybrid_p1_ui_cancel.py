"""Actual windowed RenderEngine Esc -> native shader/pre-atlas cancellation.
Baseline64, one deterministic real-UI cancelled parent, restart64. No synthetic
scheduler trigger, direct G.is_break assignment, fake Beauty or result textures.
Not all UI phases/faults, formal quality, production rendering or whole P1.
External controller MUST press real Esc after the native atomic signal appears.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import time
import traceback
import bpy
import _cycles

SIGNAL_ENV = 'BLENDERPP_HYBRID_UI_CANCEL_PRECOMMIT_SIGNAL'
STATUS = 'PASS_REAL_UI_ENGINE_BREAK_SOURCE_PRECOMMIT_CANCEL_RESTART64_COMPONENT_NOT_ALLFAULTS_OR_P1'


def main():
    parser = argparse.ArgumentParser()
    for name in ('out', 'fixture', 'host-tools', 'prepared-scene-record'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    root = Path(args.out).resolve()
    root.mkdir(parents=True, exist_ok=False)
    sha = lambda path: hashlib.sha256(Path(path).read_bytes()).hexdigest()
    report = dict(status='INITIALIZING_WINDOWED_UI_COMPONENT_NOT_ACCEPTED', p1_complete=False,
        scope='Actual UI Esc at original CY shadow shader+GPU preflight/pre-atlas barrier; baseline64/cancel1/restart64 full state, Film and native stages only. NOT all faults/UI phases/formal quality/P1.',
        binary=bpy.app.binary_path, binary_sha256=sha(bpy.app.binary_path), script_sha256=sha(__file__),
        fixture_sha256=sha(args.fixture), process_id=os.getpid(), background=bpy.app.background,
        started_at=datetime.datetime.now().astimezone().isoformat(), checks=[], captures=[],
        reference_inputs_passed_to_renderer=False, synthetic_cancel_requested=False)
    state = dict(phase='BASELINE', done=False, failed=False, closed=False, ready=False, started=False,
                 phases={}, last_transition=time.monotonic())
    signal = root / 'actual-native-precommit-waiting-ui.json'
    def save():
        report['pass_count'] = sum(c['passed'] for c in report['checks'])
        (root / 'running.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    def check(name, passed):
        report['checks'].append(dict(name=name, passed=bool(passed)))
        if not passed:
            raise AssertionError(name)
    def settings(scene):
        return dict(width=scene.render.resolution_x, height=scene.render.resolution_y,
            percentage=scene.render.resolution_percentage, cycles_samples=scene.cycles.samples,
            eevee_samples=scene.eevee.taa_render_samples, max_bounces=scene.cycles.max_bounces,
            transparent_max_bounces=scene.cycles.transparent_max_bounces, filter_size=scene.render.filter_size)
    def expected(dg):
        geometry, lights = [], []
        for instance in dg.object_instances:
            ob = instance.object
            if not instance.show_self:
                continue
            source = ob.original
            parent = instance.parent.original if instance.is_instance and instance.parent else None
            if ob.type == 'LIGHT':
                lights.append(dict(object_uid=source.session_uid, light_uid=ob.data.original.session_uid,
                    parent_uid=parent.session_uid if parent else 0, is_instance=bool(instance.is_instance),
                    persistent_id=tuple(instance.persistent_id) if instance.is_instance else (0,) * 8,
                    object_name=source.name, light_name=ob.data.original.name, parent_name=parent.name if parent else None))
            if ob.type != 'MESH':
                continue
            ob.data.calc_loop_triangles()
            geometry.append(dict(key=(source.session_uid, parent.session_uid if parent else 0,
                bool(instance.is_instance), tuple(instance.persistent_id) if instance.is_instance else (0,) * 8),
                object_name=source.name, parent_name=parent.name if parent else None,
                negative=instance.matrix_world.to_3x3().determinant() < 0,
                world_vertices=[list(instance.matrix_world @ vertex.co) for vertex in ob.data.vertices],
                triangles=[dict(primitive_id=i, slot=t.material_index, corners=tuple(t.loops), vertices=tuple(t.vertices),
                    material_id=ob.material_slots[t.material_index].material.original.session_uid,
                    material_name=ob.material_slots[t.material_index].material.original.name,
                    backend={'EEVEE': 1, 'CYCLES': 2}[ob.material_slots[t.material_index].material.hybrid_backend])
                    for i, t in enumerate(ob.data.loop_triangles)]))
        return geometry, lights
    class ActualUI(bpy.types.RenderEngine):
        bl_idname = 'BLENDERPP_ACTUAL_UI_CANCEL'
        bl_label = 'Blender++ actual native UI cancellation validation'
        bl_use_shading_nodes = True
        bl_use_gpu_context = False  # The native adapter owns/releases its context.
        def render(self, dg):
            phase = state['phase']
            names = ('BLENDERPP_HYBRID_SSS_PARENT_STAGE_DUMP', SIGNAL_ENV)
            old = {name: os.environ.get(name) for name in names}
            try:
                check(phase + '_only_one_actual_RENDER_callback', not state['done'] and phase not in state['phases'] and dg.mode == 'RENDER')
                stages = root / (phase + '-stages')
                stages.mkdir(exist_ok=False)
                os.environ[names[0]] = str(stages)
                if phase == 'CANCEL':
                    os.environ[SIGNAL_ENV] = str(signal)
                else:
                    os.environ.pop(SIGNAL_ENV, None)
                self.update_stats('Actual native UI cancellation validation', phase)
                geometry, lights = expected(dg)
                requests = [(8, 7, 0)] if phase == 'CANCEL' else [(8, 7, i) for i in range(64)]
                data = dict(mode=dg.mode, expected=geometry, expected_lights=lights,
                    results=_cycles.debug_hybrid_native_paths(self.as_pointer(), bpy.context.preferences.as_pointer(),
                        bpy.data.as_pointer(), dg.as_pointer(), requests, 0, 2, 1, None, 1, 0, 0, 1))
                file = root / (phase + '.json')
                file.write_text(json.dumps(data, indent=2), encoding='utf-8')
                report['captures'].append(dict(phase=phase, path=str(file), sha256=sha(file), stages=str(stages)))
                check(phase + '_exact_actual_pixel_sample_requests', [tuple(q['pixel']) for q in data['results']] == requests)
                for i, query in enumerate(data['results']):
                    events = [e for e in query['events'] if e['backend'] == 1 and not e['shadow_event']]
                    check(phase + str(i) + '_one_actual_native_EV_parent', len(events) == 1)
                    event = events[0]
                    check(phase + str(i) + '_complete_original_state_and_Film_untouched_while_waiting', event['native_state_untouched'])
                    if phase == 'CANCEL':
                        ui = event.get('ui_cancel_diagnostic', {})
                        check('actual_windowed_render_engine_break_not_internal_barrier', not bpy.app.background and self.test_break() and
                            ui.get('version') == 1 and ui.get('barrier_reached') is True and ui.get('actual_render_engine_break') is True)
                        check('actual_UI_wait_released_draw_context_locks_then_reacquired_same_context_for_cancelled_cleanup',
                            ui.get('gpu_context_released_while_waiting') is True and ui.get('gpu_context_reacquired_for_cleanup') is True)
                        check('actual_UI_old_response_rejected_no_native_resume', query['status'] == 'CancelledWaitingEeveeByRenderEngineBreakOldResultRejected' and
                            event['stale_result_rejected'] and not event['resumed_once'] and all(value == 0 for value in query['combined'][:3]))
                        check('actual_CY_shader_GPU_preflight_completed_before_real_UI_cancel', event['source_shadow_precommit_barrier_reached'] and
                            event['source_shadow_precommit_status'] == 'SourceShadowPageCancelledBeforeAtlasCommit' and
                            event['source_shadow_page_shader_evaluations'] == event['source_shadow_page_fragments'] > 0 and
                            event['source_shadow_page_preflight_batches'] == 1)
                        check('UI_cancel_zero_atlas_commits_writes_discards_or_ready', not event['source_shadow_pages_ready'] and
                            all(event[name] == 0 for name in ('source_shadow_page_batches', 'source_shadow_page_submitted_fragments',
                                'source_shadow_page_depth_writes', 'source_shadow_page_depth_changed', 'source_shadow_page_transparent_discards')))
                        check('UI_cancel_entire_native_state_and_Film_hashes_unchanged', ui['state_bytes'] > 0 and ui['film_bytes'] > 0 and
                            ui['state_hash_before'] == ui['state_hash_after'] and ui['film_hash_before'] == ui['film_hash_after'])
                        marker = json.loads(signal.read_text(encoding='utf-8'))
                        check('actual_native_atomic_barrier_signal_matches_returned_full_identity_and_work',
                            marker['status'] == 'WAITING_REAL_RENDER_ENGINE_UI_CANCEL_BEFORE_ATLAS' and marker['epoch'] == query['epoch'] and
                            marker['path_id'] > 0 and marker['query_id'] > 0 and marker['generation'] > 0 and marker['batch_id'] > 0 and
                            marker['sample'] == 0 and marker['task_state'] == 'WaitingAdapter' and
                            marker['actual_shader_evaluations'] == event['source_shadow_page_shader_evaluations'] and
                            marker['actual_fragments'] == event['source_shadow_page_fragments'] and marker['gpu_preflight_batches'] == 1 and
                            marker['atlas_batches'] == marker['atlas_submitted_fragments'] == marker['atlas_depth_writes'] == 0 and
                            marker['state_hash'] == ui['state_hash_before'] and marker['film_hash'] == ui['film_hash_before'] and
                            marker['state_bytes'] == ui['state_bytes'] and marker['film_bytes'] == ui['film_bytes'] and
                            marker['gpu_context_released_while_waiting'] is True)
                    else:
                        check(phase + str(i) + '_complete_real_shader_SSS_and_single_Film_resume', query['status'] == 'CompleteNativePath' and
                            event['native_subsurface_neighbourhood'] and event['source_shadow_pages_ready'] and event['resumed_once'] and
                            not event['stale_result_rejected'] and not event['source_shadow_precommit_barrier_reached'] and
                            'ui_cancel_diagnostic' not in event and all(math.isfinite(value) for value in query['combined']))
                check(phase + '_unchanged_original_fixture_quality', settings(scene) == report['actual_settings'])
                state['phases'][phase] = str(file)
                state['done'] = True
                save()
            except Exception:
                report.update(status='FAILED_ACTUAL_UI_COMPONENT_NOT_ACCEPTED', traceback=traceback.format_exc())
                state['failed'] = state['done'] = True
                save()
            finally:
                for name, value in old.items():
                    if value is None:
                        os.environ.pop(name, None)
                    else:
                        os.environ[name] = value
    def finish():
        if state['closed']:
            return
        state['closed'] = True
        try:
            if not state['failed']:
                check('three_exact_actual_phases_no_missing_or_fake_Beauty', set(state['phases']) == {'BASELINE', 'CANCEL', 'RESTART'})
                a = json.loads(Path(state['phases']['BASELINE']).read_text(encoding='utf-8'))
                b = json.loads(Path(state['phases']['RESTART']).read_text(encoding='utf-8'))
                from verify_p1_source_shadow_parent_cold import Identity
                left, right = Identity(a), Identity(b)
                check('all64_restart_same_authoritative_geometry', left.expected(a) == right.expected(b))
                for i, (x, y) in enumerate(zip(a['results'], b['results'])):
                    check(str(i) + '_entire_Film_scalar_time_status_restart_exact', {k: z for k, z in x.items() if k not in ('epoch', 'events')} ==
                        {k: z for k, z in y.items() if k not in ('epoch', 'events')})
                    check(str(i) + '_every_native_event_bound_full_identity_payload_restart_exact',
                        [left.event(e) for e in x['events']] == [right.event(e) for e in y['events']])
                    for suffix in ('header.bin', 'closure.bin', 'normal.bin', 'depth.bin', 'samples.bin', 'direct_before.bin',
                                   'direct_after.bin', 'indirect_before.bin', 'indirect_after.bin', 'combine_rgba32.bin'):
                        aa = (root / 'BASELINE-stages' / ('sss_' + str(i) + '_' + suffix)).read_bytes()
                        bb = (root / 'RESTART-stages' / ('sss_' + str(i) + '_' + suffix)).read_bytes()
                        check(str(i) + '_complete_original_native_stage_restart_exact_' + suffix, bool(aa) and aa == bb)
                check('external_UI_ready_signal_published_while_real_native_barrier_waited', state['ready'])
                report.update(status=STATUS, native_parent_requests=129, actual_UI_cancelled_parents=1, restart_paths=64)
        except Exception:
            state['failed'] = True
            report.update(status='FAILED_ACTUAL_UI_COMPONENT_NOT_ACCEPTED', traceback=traceback.format_exc())
        report['finished_at'] = datetime.datetime.now().astimezone().isoformat()
        report['pass_count'] = sum(c['passed'] for c in report['checks'])
        (root / 'results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(report['status'], report['pass_count'], flush=True)
        bpy.app.timers.register(lambda: bpy.ops.wm.quit_blender() and None, first_interval=1.0)
    def tick():
        try:
            if state['closed']:
                return None
            if state['failed'] and not bpy.app.is_job_running('RENDER'):
                finish()
                return None
            if state['phase'] == 'CANCEL' and signal.exists() and not state['ready']:
                marker = json.loads(signal.read_text(encoding='utf-8'))
                check('native_atomic_signal_before_real_external_Esc', marker['status'] == 'WAITING_REAL_RENDER_ENGINE_UI_CANCEL_BEFORE_ATLAS')
                state['ready'] = True
                (root / 'ui-ready.json').write_text(json.dumps(dict(status='READY_FOR_EXTERNAL_REAL_UI_ESCAPE',
                    process_id=os.getpid(), scene_file=bpy.data.filepath, signal_path=str(signal), signal_sha256=sha(signal),
                    at=datetime.datetime.now().astimezone().isoformat()), indent=2), encoding='utf-8')
                report['status'] = 'WAITING_EXTERNAL_REAL_UI_ESCAPE_AT_NATIVE_PRECOMMIT'
                save()
            if not state['started']:
                state['started'] = True
                state['last_transition'] = time.monotonic()
                with bpy.context.temp_override(window=main_window):
                    result = bpy.ops.render.render('INVOKE_DEFAULT')
                check(state['phase'] + '_actual_async_render_operator_started', 'RUNNING_MODAL' in result)
            elif state['done'] and not bpy.app.is_job_running('RENDER'):
                if state['phase'] == 'RESTART':
                    finish()
                    return None
                state['phase'] = 'CANCEL' if state['phase'] == 'BASELINE' else 'RESTART'
                state['done'] = state['started'] = False
                state['last_transition'] = time.monotonic()
                report['status'] = 'RUNNING_ACTUAL_UI_' + state['phase']
                save()
            elif time.monotonic() - state['last_transition'] > 1200:
                raise RuntimeError('Actual UI phase exceeded explicit test deadline; not accepted')
            return 0.1
        except Exception:
            state['failed'] = True
            report.update(status='FAILED_ACTUAL_UI_COMPONENT_NOT_ACCEPTED', traceback=traceback.format_exc())
            save()
            if not bpy.app.is_job_running('RENDER'):
                finish()
                return None
            return 0.1
    try:
        check('requires_windowed_app_not_background_probe', bpy.app.background is False)
        check('no_preexisting_UI_cancel_test_environment', SIGNAL_ENV not in os.environ)
        sys.path.insert(0, str(Path(args.host_tools).resolve()))
        prepared_path = Path(args.prepared_scene_record).resolve()
        prepared = json.loads(prepared_path.read_text(encoding='utf-8'))
        check('independently_prepared_unmodified_fixture_inputs_not_candidate_outputs',
            prepared['status'] == 'PREPARED_ORIGINAL_NATIVE_UI_FIXTURE_ONLY_NOT_RENDER_OR_P1' and
            prepared['candidate_radiance_or_texture_inputs'] is False and
            prepared['fixture_sha256'] == report['fixture_sha256'] and
            prepared['binary_sha256'] == report['binary_sha256'] and
            prepared['pass_count'] == len(prepared['checks']) and all(c['passed'] is True for c in prepared['checks']) and
            Path(bpy.data.filepath).resolve() == Path(prepared['scene']).resolve() and sha(prepared['scene']) == prepared['scene_sha256'])
        report['prepared_scene_record'] = dict(path=str(prepared_path), sha256=sha(prepared_path))
        scene = bpy.context.scene
        mat = bpy.data.materials['OriginalOpaqueBlocker']
        check('loaded_actual_original_nodes_and_saved_CY_shadow_material',
            mat.hybrid_backend == 'CYCLES' and mat.hybrid_node_semantics == 'SOURCE_COMPATIBLE' and
            mat.use_transparent_shadow and scene.world is None and
            any(n.bl_idname == 'ShaderNodeSubsurfaceScattering' for n in bpy.data.materials['OriginalRootSSS'].node_tree.nodes))
        report['actual_settings'] = settings(scene)
        check('original16_64_12_16_fixture_not_formal_quality_replacement', report['actual_settings'] ==
            dict(width=16, height=16, percentage=100, cycles_samples=64, eevee_samples=64, max_bounces=12,
                 transparent_max_bounces=16, filter_size=0))
        bpy.utils.register_class(ActualUI)
        scene.render.engine = ActualUI.bl_idname
        bpy.context.preferences.view.render_display_type = 'WINDOW'
        bpy.ops.wm.save_as_mainfile(filepath=str(root / ('p1-actual-native-ui-cancel-' + root.name + '.blend')))
        main_window = bpy.context.window
        check('actual_main_window_exists', main_window is not None)
        report['status'] = 'RUNNING_ACTUAL_WINDOWED_BASELINE64'
        save()
        bpy.app.timers.register(tick, first_interval=1.0)
    except Exception:
        report.update(status='FAILED_UI_SETUP_NOT_ACCEPTED', traceback=traceback.format_exc())
        report['pass_count'] = sum(c['passed'] for c in report['checks'])
        (root / 'results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        bpy.app.timers.register(lambda: bpy.ops.wm.quit_blender() and None, first_interval=1.0)
        return None


if __name__ == '__main__':
    # CLI scripts run before the first window has an active screen context.
    # Defer only prepared-scene/UI setup to the actual UI event loop. The native cancel
    # barrier remains event-based and still requires a real external Esc.
    bpy.app.timers.register(main, first_interval=1.0)
