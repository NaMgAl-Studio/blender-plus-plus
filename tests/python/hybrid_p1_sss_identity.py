"""Actual CY-parent SSS scratch UINT32 and native low16-alias invariance.
All64 native paths in two profiles and camera/mirror/twoGlass. No hand-written
ray labels, object-index replacement, dropped samples or reference buffers.
Controlled real Draw Manager reservations are separate from natural objects.
This test does not replace full32x48/formal quality or natural65537 coverage.
"""
import argparse
import datetime
import hashlib
import json
import math
import sys
import traceback
from pathlib import Path
import bpy
import _cycles

p = argparse.ArgumentParser()
p.add_argument('--out', required=True)
a = p.parse_args(sys.argv[sys.argv.index('--') + 1:])
root = Path(a.out).resolve()
root.mkdir(parents=True, exist_ok=False)
report = dict(status='RUNNING', scope='Real parent SSS UINT32 scratch and controlled native alias only; NOT natural65537, full nonlocal or P1', checks=[], captures=[], aliases=[])
report['binary_sha256'] = hashlib.sha256(Path(bpy.app.binary_path).read_bytes()).hexdigest()
received = []
gap = 0

class Capture(bpy.types.RenderEngine):
    bl_idname = 'BLENDERPP_SSS_IDENTITY'
    bl_label = 'Actual parent SSS full identity'
    bl_use_shading_nodes = True
    def render(self, dg):
        try:
            values = _cycles.debug_hybrid_native_paths(self.as_pointer(), bpy.context.preferences.as_pointer(), bpy.data.as_pointer(), dg.as_pointer(), [(8, 7, i) for i in range(64)], 0, 2, 1, None, 1, gap)
            received.append(dict(mode=dg.mode, results=values))
        except Exception as exc:
            received.append(dict(error=str(exc), traceback=traceback.format_exc()))

def check(name, value):
    report['checks'].append(dict(name=name, passed=bool(value)))
    if not value:
        raise AssertionError(name)

def mat(name, backend, kind, profile):
    m = bpy.data.materials.new(name)
    m.hybrid_backend = backend
    m.hybrid_node_semantics = profile
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.clear()
    shader = nodes.new({'SSS': 'ShaderNodeSubsurfaceScattering', 'MIRROR': 'ShaderNodeBsdfAnisotropic', 'GLASS': 'ShaderNodeBsdfGlass', 'TRANSPARENT': 'ShaderNodeBsdfTransparent'}[kind])
    output = nodes.new('ShaderNodeOutputMaterial')
    output.target = backend
    links.new(shader.outputs[0], output.inputs['Surface'])
    if kind == 'SSS':
        shader.inputs['Color'].default_value = (.5, .2, .1, 1)
        shader.inputs['Scale'].default_value = 2.
        shader.inputs['Radius'].default_value = (1., .35, .12)
    elif kind in ('MIRROR', 'GLASS'):
        shader.inputs['Color'].default_value = (1, 1, 1, 1)
        shader.inputs['Roughness'].default_value = 0
        if kind == 'GLASS':
            shader.inputs['IOR'].default_value = 1.45
    else:
        shader.inputs['Color'].default_value = (.2, .5, .8, 1)
    wrong = nodes.new('ShaderNodeOutputMaterial')
    wrong.target = 'CYCLES' if backend == 'EEVEE' else 'EEVEE'
    sentinel = nodes.new('ShaderNodeEmission')
    sentinel.inputs['Color'].default_value = (8, 0, 8, 1)
    links.new(sentinel.outputs[0], wrong.inputs['Surface'])
    return m, shader

def plane(name, vertices, material, mirror):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], [(0, 1, 2, 3)])
    mesh.update()
    ob = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(ob)
    mesh.materials.append(material)
    if mirror:
        ob.location = (3, 0, 0)
        ob.rotation_euler = (0, -math.pi/2, 0)
    return ob

def capture(tag):
    n = len(received)
    bpy.ops.render.render()
    check(tag + '_one_actual_RENDER_callback', len(received) == n + 1)
    data = received[-1]
    f = root / (tag + '.json')
    f.write_text(json.dumps(data, indent=2), encoding='utf-8')
    report['captures'].append(dict(path=str(f), sha256=hashlib.sha256(f.read_bytes()).hexdigest()))
    check(tag + '_all64_original_samples_no_host_exception', data.get('mode') == 'RENDER' and 'error' not in data and len(data['results']) == 64)
    return data['results']

try:
    bpy.utils.register_class(Capture)
    for profile in ('SOURCE_COMPATIBLE', 'ENHANCED'):
        for mode in ('camera', 'mirror', 'twoGlass'):
            tag = profile + '_' + mode
            bpy.ops.wm.read_factory_settings(use_empty=True)
            s = bpy.context.scene
            s.render.engine = Capture.bl_idname
            s.world = None
            s.render.resolution_x = s.render.resolution_y = 16
            s.render.resolution_percentage = 100
            s.cycles.device = 'CPU'
            s.cycles.samples = s.eevee.taa_render_samples = 64
            s.cycles.seed = 11
            s.cycles.use_adaptive_sampling = s.cycles.use_denoising = s.cycles.use_light_tree = s.cycles.use_pixel_jitter = False
            s.cycles.pixel_filter_type = 'BLACKMAN_HARRIS'
            s.cycles.filter_width = 1.5
            s.cycles.max_bounces = s.cycles.diffuse_bounces = s.cycles.glossy_bounces = s.cycles.transmission_bounces = s.cycles.volume_bounces = 12
            s.cycles.transparent_max_bounces = 16
            s.cycles.sample_clamp_direct = s.cycles.sample_clamp_indirect = s.eevee.clamp_surface_direct = s.eevee.clamp_surface_indirect = 0
            camera = bpy.data.objects.new('IdentityCamera', bpy.data.cameras.new('IdentityCamera'))
            s.collection.objects.link(camera)
            camera.location = (0, 0, 5)
            camera.data.lens = 50
            camera.data.sensor_width = 36
            s.camera = camera
            rm, rss = mat('OriginalIdentityRootSSS', 'EEVEE', 'SSS', profile)
            nm, nss = mat('OriginalForeignNeighbourSSS', 'EEVEE', 'SSS', profile)
            nss.inputs['Color'].default_value = (.03, .9, .04, 1)
            root_ob = plane('NativeLowIdentityRoot', [(-2,-2,0),(.65,-2,0),(.65,2,0),(-2,2,0)], rm, mode == 'mirror')
            neighbour = plane('ActualAliasedNeighbour', [(.65,-2,0),(2,-2,0),(2,2,0),(.65,2,0)], nm, mode == 'mirror')
            if mode == 'mirror':
                mm, _ = mat('ActualIdentityCYMirror', 'CYCLES', 'MIRROR', profile)
                bpy.ops.mesh.primitive_plane_add(size=4, rotation=(0, math.pi/4, 0))
                bpy.context.object.data.materials.append(mm)
            elif mode == 'twoGlass':
                for z in (3,2):
                    gm, _ = mat('ActualIdentityCYGlass' + str(z), 'CYCLES', 'GLASS', profile)
                    bpy.ops.mesh.primitive_plane_add(size=4, location=(0,0,z))
                    bpy.context.object.data.materials.append(gm)
            lamp = bpy.data.objects.new('IdentityArea', bpy.data.lights.new('IdentityArea', 'AREA'))
            s.collection.objects.link(lamp)
            lamp.location = (1.3,-1.1,1.8) if mode == 'mirror' else (1.6,-1.1,1.8)
            lamp.rotation_euler = (root_ob.location-lamp.location).to_track_quat('-Z','Y').to_euler()
            lamp.data.energy = 300
            lamp.data.shape = 'SQUARE'
            lamp.data.size = .3
            cm, _ = mat('ActualIdentityCYColoredCaster', 'CYCLES', 'TRANSPARENT', profile)
            bpy.ops.mesh.primitive_cube_add(size=.45, location=((2.35,.15,.55) if mode == 'mirror' else (.55,.15,.65)))
            bpy.context.object.data.materials.append(cm)
            results = {}
            for requested_gap in (0,65535):
                gap = requested_gap
                suffix = tag + ('_low' if gap == 0 else '_real_alias')
                qs = capture(suffix)
                results[gap] = qs
                positives = []
                for i, q in enumerate(qs):
                    check(suffix+str(i)+'_native_terminal_not_black_failure', q['status'] == 'CompleteNativePath')
                    ev = [e for e in q['events'] if e['backend'] == 1 and not e['shadow_event']]
                    for e in ev:
                        check(suffix+str(i)+'_same_original_root_not_neighbour_hit', e['material_id'] == rm.session_uid)
                        positives.append(i)
                        own = [b for b in e['source_view_object_bindings'] if b['object_uid'] == root_ob.session_uid and not b['is_instance']]
                        foreign = [b for b in e['source_view_object_bindings'] if b['object_uid'] == neighbour.session_uid and not b['is_instance']]
                        check(suffix+str(i)+'_two_real_full_object_keys', len(own) == len(foreign) == 1 and own[0]['instance_id'] != foreign[0]['instance_id'])
                        low, other = own[0]['resource_index'], foreign[0]['resource_index']
                        check(suffix+str(i)+'_actual_reserved_gap_not_index_forgery', e['source_view_reserved_resources'] == gap)
                        if gap:
                            check(suffix+str(i)+'_real_GPU_low16_alias', other > 65535 and low != other and (low & 65535) == (other & 65535))
                        else:
                            check(suffix+str(i)+'_low_domain_control', max(low,other) < 65536 and (low & 65535) != (other & 65535))
                        ids = e['subsurface_object_ids']
                        check(suffix+str(i)+'_actual_original_setup_UINT32_complete_scratch', e['subsurface_object_id_bits'] == 32 and len(ids) == e['subsurface_full_texels'] == 256 and all(isinstance(v,int) and 0 <= v < 2**32 for v in ids))
                        check(suffix+str(i)+'_both_objects_really_present_in_SSS_not_only_prepass', low in ids and other in ids and ids[7*16+8] == low)
                        check(suffix+str(i)+'_scratch_only_same_covered_full_keys', set(ids) <= ({0} | {b['resource_index'] for b in e['source_view_object_bindings']}))
                        check(suffix+str(i)+'_real_SSS16_joint_FP32_and_native_resume', e['native_subsurface_neighbourhood'] and e['subsurface_sample_len'] == 16 and e['subsurface_transport_bits'] == 32 and e['native_state_untouched'] and e['resumed_once'] and e['joint_visibility_replayed'] and bool(e['joint_samples']))
                        if mode == 'mirror':
                            check(suffix+str(i)+'_actual_mirror_bounce', e['glossy_bounce'] >= 1 and e['bounce'] >= 1)
                        if mode == 'twoGlass':
                            check(suffix+str(i)+'_actual_twoGlass_bounces', e['transmission_bounce'] >= 2 and e['bounce'] >= 2)
                        if gap:
                            report['aliases'].append(dict(case=tag, sample=i, root=low, neighbour=other, scratch_root_pixels=ids.count(low), scratch_foreign_pixels=ids.count(other)))
                check(suffix+'_actual_positive_samples_retained', bool(positives))
            for i, (low, high) in enumerate(zip(results[0],results[65535])):
                check(tag+str(i)+'_all_same_native_path_and_Film_under_ID_change', low['status'] == high['status'] and low['combined'] == high['combined'])
                le = [e for e in low['events'] if e['backend'] == 1 and not e['shadow_event']]
                he = [e for e in high['events'] if e['backend'] == 1 and not e['shadow_event']]
                check(tag+str(i)+'_same_root_event_count_no_omission', len(le) == len(he))
                for x,y in zip(le,he):
                    check(tag+str(i)+'_SSS_FP32_radiance_invariant_no_ID_alias_contamination', x['radiance'] == y['radiance'] and x['subsurface_changed_direct_elements'] == y['subsurface_changed_direct_elements'])
            check(tag+'_all_original_graphs_and_settings_kept', rss.bl_idname == nss.bl_idname == 'ShaderNodeSubsurfaceScattering' and s.cycles.samples == s.eevee.taa_render_samples == 64 and s.cycles.max_bounces == 12 and s.cycles.transparent_max_bounces == 16 and s.render.resolution_x == s.render.resolution_y == 16)
    report['status'] = 'PASS_ACTUAL_CY_PARENT_SSS_UINT32_NATIVE_ALIAS_COMPONENT_NOT_NATURAL_OR_P1'
except Exception:
    report.update(status='FAILED', traceback=traceback.format_exc())
    raise
finally:
    report.update(script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), pass_count=sum(c['passed'] for c in report['checks']))
    (root/'results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    if Capture.is_registered:
        bpy.utils.unregister_class(Capture)
print('BLENDERPP_SSS_PARENT_IDENTITY', report['status'], report['pass_count'])
