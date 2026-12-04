"""Actual ordered EV lighting -> Raycast -> attributes -> nested lighting.
Subchecks only. The lighting relation is metamorphic against the original-node
no-Raycast control, not an independent image-quality reference or P1 acceptance.
Plane geometry and scalar attributes are independent analytic input definitions.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import math
import sys
import traceback
import uuid
from pathlib import Path

import bpy
import _cycles

parser = argparse.ArgumentParser()
outputs = parser.add_mutually_exclusive_group(required=True)
outputs.add_argument('--out')
outputs.add_argument('--out-root')
args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
root = Path(args.out).resolve() if args.out else Path(args.out_root).resolve() / (
    datetime.datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8])
root.mkdir(parents=True, exist_ok=False)

def module(name, file):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(file))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value

shadow = module('ordered_lit_shadow_inputs', 'hybrid_p1_shadow_fixture.py')
fixture = module('ordered_lit_material_inputs', 'hybrid_p1_lighting_fixture.py')
report = dict(status='RUNNING', binary=bpy.app.binary_path,
              binary_sha256=hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest(),
              scope='Actual GPU ordered NPR/shadow->Raycast->attribute->nested NPR and native Film; analytic geometry and metamorphic light relations, NOT Source/SSS/all32x48/180/formal quality/full P1',
              checks=[], captures=[])
received = []
requests = [(8, 7, i) for i in range(4)]
lighting = 1
barrier = 0

class Capture(bpy.types.RenderEngine):
    bl_idname = 'BLENDERPP_TEST_RAYCAST_LIT'
    bl_label = 'Actual ordered original light and Raycast'
    bl_use_shading_nodes = True

    def render(self, dg):
        try:
            received.append(dict(mode=dg.mode, results=_cycles.debug_hybrid_native_paths(
                self.as_pointer(), bpy.context.preferences.as_pointer(), bpy.data.as_pointer(),
                dg.as_pointer(), requests, barrier, 2, lighting)))
        except Exception as exc:
            received.append(dict(error=str(exc), traceback=traceback.format_exc()))

def check(name, value):
    report['checks'].append(dict(name=name, passed=bool(value)))
    if not value:
        raise AssertionError(name)

def near(actual, expected, tolerance=3e-6):
    return len(actual) == len(expected) and all(
        math.isfinite(a) and math.isfinite(e) and abs(a-e) <= tolerance
        for a, e in zip(actual, expected))

def light_near(actual, expected):
    # Existing native lighting component threshold, not D25/D26 formal quality.
    return len(actual) == len(expected) and all(
        math.isfinite(a) and math.isfinite(e) and abs(a-e) <= 3e-5*max(1, abs(e))
        for a, e in zip(actual, expected))

def capture(name, complete=True):
    before = len(received)
    bpy.ops.render.render()
    check(name+'_one_real_callback', len(received) == before+1)
    data = received[-1]
    output = root/(name+'.json')
    output.write_text(json.dumps(data, indent=2), encoding='utf-8')
    report['captures'].append(dict(path=str(output), sha256=hashlib.sha256(output.read_bytes()).hexdigest()))
    check(name+'_no_exception', 'error' not in data)
    check(name+'_actual_RENDER', data['mode'] == 'RENDER')
    check(name+'_all_native_paths_returned', len(data['results']) == len(requests))
    if complete:
        check(name+'_native_complete', all(r['status'] == 'CompleteNativePath' for r in data['results']))
    return data['results']

def event(result):
    values = [e for e in result['events'] if e['backend'] == 1 and not e['shadow_event']]
    check('one_real_EV_surface_'+str(len(report['checks'])), len(values) == 1)
    return values[0]

def settings(scene):
    return (scene.cycles.samples, scene.cycles.max_bounces, scene.cycles.transparent_max_bounces,
            scene.eevee.taa_render_samples, scene.eevee.shadow_ray_count, scene.eevee.shadow_step_count,
            scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage)

def build(case, lamp):
    scene, _ = shadow.build(case, lamp, ('EEVEE', 'CYCLES'), True, 11, 64)
    scene.eevee.taa_render_samples = 64
    scene.eevee.shadow_ray_count = 4
    scene.eevee.shadow_step_count = 16
    scene.eevee.clamp_surface_direct = scene.eevee.clamp_surface_indirect = 0
    scene.eevee.direct_light_intensity = scene.eevee.indirect_light_intensity = 1
    material = fixture.material('OrderedOriginalNPRReceiver', 'NPR')
    material.hybrid_node_semantics = 'ENHANCED'
    receiver = bpy.data.objects['Receiver']
    receiver.data.materials.clear()
    receiver.data.materials.append(material)
    # Frozen independent plane z=1, x in [2,4], y in [-1,1]. Outside the lamp
    # interval from the receiver and the oblique primary camera intersection.
    mesh = bpy.data.meshes.new('IndependentOrderedRaycastPlane')
    mesh.from_pydata([(2,-1,1), (4,-1,1), (4,1,1), (2,1,1)], [], [(0,1,2,3)])
    mesh.update()
    scalar = mesh.attributes.new('OrderedScalar', 'FLOAT', 'POINT')
    for i, vertex in enumerate(mesh.vertices):
        x, y, _ = vertex.co
        scalar.data[i].value = .2+.05*x+.07*y
    witness = bpy.data.objects.new('IndependentOrderedRaycastWitness', mesh)
    scene.collection.objects.link(witness)
    witness.data.materials.append(fixture.material('OrderedWitnessOpaque', 'OPAQUE'))
    scene.render.engine = Capture.bl_idname
    return scene, material, witness

def independent_shadow_oracle(case, sample):
    # Fixed canonical plane inputs, not candidate intersections/hit lists.
    layers = ((1.5, shadow.COLORS[0], 1), (2.5, shadow.COLORS[1], 2)) if case == 'TWO_RGB' else ()
    visibility = [1., 1., 1.]
    executors = set()
    if sample['native_light_color_magnitude'] == 0:
        return visibility, executors
    origin, direction = sample['origin'], sample['direction']
    for z, color, backend in layers:
        if direction[2] == 0:
            continue
        t = (z-origin[2])/direction[2]
        if 0 <= t <= 1 and all(abs(origin[c]+t*direction[c]) <= .5 for c in (0,1)):
            visibility = [v*c for v, c in zip(visibility, color)]
            executors.add(backend)
    return visibility, executors

def add_dependency_graph(material):
    nodes, links = material.node_tree.nodes, material.node_tree.links
    first = next(n for n in nodes if n.bl_idname == 'ShaderNodeShaderToRGB')
    emission = next(n for n in nodes if n.bl_idname == 'ShaderNodeEmission')
    ray = nodes.new('ShaderNodeRaycast')
    ray.inputs['Length'].default_value = 5
    scale = nodes.new('ShaderNodeVectorMath')
    scale.operation = 'SCALE'
    scale.inputs['Scale'].default_value = .1
    links.new(first.outputs['Color'], scale.inputs[0])
    add = nodes.new('ShaderNodeVectorMath')
    add.operation = 'ADD'
    add.inputs[1].default_value = (3,0,1)
    links.new(scale.outputs[0], add.inputs[0])
    links.new(add.outputs[0], ray.inputs['Direction'])
    ray.sample_attribute_items.new('FLOAT', 'Scalar')
    ray.inputs['Scalar'].default_value = 'OrderedScalar'
    diffuse = nodes.new('ShaderNodeBsdfDiffuse')
    links.new(ray.outputs['Scalar'], diffuse.inputs['Color'])
    rgb = nodes.new('ShaderNodeShaderToRGB')
    links.new(diffuse.outputs[0], rgb.inputs['Shader'])
    inner = nodes.new('ShaderNodeEmission')
    inner.inputs['Strength'].default_value = .4
    links.new(rgb.outputs['Color'], inner.inputs['Color'])
    nested = nodes.new('ShaderNodeShaderToRGB')
    links.new(inner.outputs[0], nested.inputs['Shader'])
    links.new(nested.outputs['Color'], emission.inputs['Color'])
    emission.inputs['Strength'].default_value = 2.5
    return ray

try:
    bpy.utils.register_class(Capture)
    input_directions = {}
    for lamp in ('POINT', 'AREA', 'SUN'):
        for case in ('CLEAR', 'TWO_RGB'):
            tag = lamp+'_'+case
            scene, material, witness = build(case, lamp)
            frozen_settings = settings(scene)
            baseline = capture(tag+'_original_NPR_control')
            ray = add_dependency_graph(material)
            data = capture(tag+'_original_GPU_ordered_dependencies')
            case_executors = set()
            for index, (result, control) in enumerate(zip(data, baseline)):
                label = tag+'_'+str(index)
                output, original = event(result), event(control)
                check(label+'_original_NPR_control_nonzero', all(v > 0 for v in original['radiance']))
                check(label+'_actual_GPU_prefix_and_visibility', output['node_query_prefix_replayed'] and
                      output['joint_visibility_replayed'] and output['resumed_once'] and output['native_state_untouched'])
                nodes = output['node_queries']
                geometry_indices = [i for i, n in enumerate(nodes) if n['operation'] == 1]
                attribute_indices = [i for i, n in enumerate(nodes) if n['operation'] == 2]
                check(label+'_one_geometry_one_attribute', len(geometry_indices) == len(attribute_indices) == 1)
                gi, ai = geometry_indices[0], attribute_indices[0]
                check(label+'_real_shadows_before_and_after_original_Raycast', any(n['operation'] == 3 for n in nodes[:gi]) and
                      gi < ai and any(n['operation'] == 3 for n in nodes[ai+1:]))
                query, attribute = nodes[gi], nodes[ai]
                direction = tuple(base+.1*v for base, v in zip((3,0,1), original['radiance']))
                origin = original['position']
                t = (1-origin[2])/direction[2]
                point = tuple(o+t*d for o, d in zip(origin, direction))
                scalar = .2+.05*point[0]+.07*point[1]
                check(label+'_independent_target_plane_domain', 2 < point[0] < 4 and -1 < point[1] < 1 and 0 < t < 5)
                check(label+'_input_from_authorized_original_NPR_not_map_placeholder', near(query['origin'], origin) and near(query['direction'], direction))
                check(label+'_independent_original_geometry', query['is_hit'] and near(query['hit_position'], point) and near([query['distance']], [t]) and
                      query['target_material'] == witness.data.materials[0].session_uid)
                check(label+'_attribute_real_parent_and_complete_identity', attribute['parent'] == gi and attribute['found'] and
                      attribute['target_instance'] == query['target_instance'] and attribute['target_primitive'] == query['target_primitive'] and
                      attribute['target_material'] == query['target_material'])
                check(label+'_independent_scalar_not_ZERO', near(attribute['value'], (scalar,)*3))
                expected = tuple(v*scalar/c for v, c in zip(original['radiance'], (.3,.6,.9)))
                check(label+'_nested_original_lighting_linear_relation', light_near(output['radiance'], expected))
                check(label+'_same_native_Film_only_after_full_auth', light_near(result['combined'][:3], tuple(v*t for v, t in zip(output['radiance'], output['throughput']))))
                check(label+'_capacity_backpressure_not_loss', len(nodes) > 16 and output['node_query_submissions'] > len(nodes)+1 and
                      all(n['status'] == 'CompleteOriginalNativeNodeQuery' for n in nodes))
                predicted_executors = set()
                for si, sample in enumerate(output['joint_samples']):
                    visibility, executors = independent_shadow_oracle(case, sample)
                    predicted_executors.update(executors)
                    check(label+'_independent_original_interval_'+str(si), near(sample['joint_visibility'], visibility))
                executions = [e for e in result['events'] if e['joint_shadow_event']]
                actual_executors = {e['backend'] for e in executions}
                check(label+'_exact_original_occluder_set_from_independent_intervals', actual_executors == predicted_executors)
                case_executors.update(actual_executors)
                input_directions[(lamp, case, index)] = query['direction']
            if case == 'TWO_RGB':
                check(tag+'_actual_mixed_original_EV_and_CY_occlusion_required', case_executors == {1,2})
            check(tag+'_original_user_graph_preserved', ray in list(material.node_tree.nodes) and len(ray.sample_attribute_items) == 1)
            check(tag+'_no_sampling_resolution_or_bounce_change', settings(scene) == frozen_settings)
        check(lamp+'_mixed_occlusion_changes_downstream_original_Raycast_input', any(
            not near(input_directions[(lamp,'CLEAR',i)], input_directions[(lamp,'TWO_RGB',i)]) for i in range(4)))
    # Actual waiting generation cancellation; not a replacement for UI cancellation.
    requests[:] = [(8,7,0)]
    barrier = 1
    cancelled = capture('actual_ordered_GPU_generation_cancel', False)
    check('cancel_no_Film_commit_or_native_resume', all(not any(e['resumed_once'] for e in r['events'] if not e['shadow_event']) and near(r['combined'][:3], (0,0,0)) for r in cancelled))
    barrier = 0
    restored = capture('fresh_ordered_GPU_generation_after_cancel')
    check('cancel_does_not_poison_fresh_context', all(event(r)['node_query_prefix_replayed'] for r in restored))
    # Real NaN in the target attribute must reject, not become black success.
    for value in witness.data.attributes['OrderedScalar'].data:
        value.value = float('nan')
    invalid = capture('real_nonfinite_ordered_GPU_attribute', False)
    check('nonfinite_response_explicit_and_uncommitted', all(r['status'] == 'NativeNodeQueryNonFiniteOriginalResponse' and
          not any(e['resumed_once'] for e in r['events'] if e['backend'] == 1 and not e['shadow_event']) and near(r['combined'][:3], (0,0,0)) for r in invalid))
    for i, vertex in enumerate(witness.data.vertices):
        x, y, _ = vertex.co
        witness.data.attributes['OrderedScalar'].data[i].value = .2+.05*x+.07*y
    capture('original_values_restored_after_nonfinite')
    report['status'] = 'PASS_ACTUAL_ORDERED_LIGHT_RAYCAST_COMPONENTS_NOT_FULL_P1'
except Exception:
    report['status'] = 'FAILED'
    report['traceback'] = traceback.format_exc()
    raise
finally:
    report['script_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report['pass_count'] = sum(c['passed'] for c in report['checks'])
    (root/'results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('BLENDERPP_ORDERED_LIGHT_RAYCAST_RESULT', report['status'], report['pass_count'])
