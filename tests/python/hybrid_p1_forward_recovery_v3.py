"""Real native forward resource refusal and publication cancellation recovery.
Every successful render uses all three pixels and all64 original samples.
One-parent requests are faults only, never quality positives or reduced gold.
No reference data enters this process. Source fixture and quality stay frozen.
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

parser = argparse.ArgumentParser()
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--fixture", type=Path, required=True)
args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
root = args.out.resolve()
root.mkdir(parents=True, exist_ok=False)
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
report = dict(status="RUNNING", p1_complete=False, may_close_C03=False,
              formal_quality_accepted=False, reference_inputs_used_by_renderer=False,
              scope="Original-batch Source/Enhanced full192 delay/cancel/epoch/restart and typed refusals; former Enhanced AND DITHERED refusals is now a required full positive. Not fullGI/finalBeauty/P1.",
              binary=bpy.app.binary_path, binary_sha256=sha(bpy.app.binary_path),
              script_sha256=sha(__file__), fixture_sha256=sha(args.fixture),
              checks=[], captures=[], started_at=datetime.datetime.now().astimezone().isoformat())
received = []
request_config = dict(probe=0, forward=1, lighting=1, coverage=1, raycast=None, full=True)


def check(name, value):
    report["checks"].append(dict(name=name, passed=bool(value)))
    if not value:
        raise AssertionError(name)


class Capture(bpy.types.RenderEngine):
    bl_idname = "BLENDERPP_FORWARD_RECOVERY"
    bl_label = "Native forward resource recovery component"
    bl_use_shading_nodes = True

    def render(self, depsgraph):
        cfg = request_config
        requests = [(x, y, s) for x, y in fixture.PIXELS for s in range(64)]
        if not cfg["full"]:
            requests = requests[:1]
        try:
            received.append(dict(mode=depsgraph.mode,
                                 world_uid=depsgraph.scene_eval.world.original.session_uid,
                                 world_name=depsgraph.scene_eval.world.name,
                                 snapshot=json.loads(depsgraph.debug_hybrid_snapshot()),
                                 results=_cycles.debug_hybrid_native_paths(
                                     self.as_pointer(), bpy.context.preferences.as_pointer(),
                                     bpy.data.as_pointer(), depsgraph.as_pointer(), requests,
                                     0, 2, cfg["lighting"], cfg["raycast"], cfg["coverage"],
                                     0, 1, 1, 2, cfg["probe"], cfg["forward"])))
        except Exception as error:
            received.append(dict(error=str(error), error_type=type(error).__name__,
                                 traceback=traceback.format_exc()))


def capture(label, *, full=True, probe=0, forward=1, lighting=1, coverage=1,
            raycast=None, expected_error=None, expected_status=None):
    request_config.update(full=full, probe=probe, forward=forward,
                          lighting=lighting, coverage=coverage, raycast=raycast)
    before = len(received)
    check(label + "_actual_RENDER_callback", bpy.ops.render.render() == {"FINISHED"}
          and len(received) == before + 1)
    data = received.pop()
    path = root / (label + ".json")
    path.write_text(json.dumps(data, indent=2), encoding="utf8")
    report["captures"].append(dict(label=label, path=str(path), sha256=sha(path),
                                   full=full, diagnostic=probe,
                                   native_parents=len(data.get("results", []))))
    if expected_error:
        kind, message = expected_error
        check(label + "_exact_typed_refusal", data.get("error_type") == kind
              and data.get("error") == message)
    else:
        wanted = [(x, y, s) for x, y in fixture.PIXELS for s in range(64)]
        if not full:
            wanted = wanted[:1]
        check(label + "_real_RENDER_original_identity", "error" not in data
              and data["mode"] == "RENDER" and data["snapshot"]["ok"]
              and len(data["snapshot"]["instances"]) == 2
              and len(data["snapshot"]["triangles"]) == 4)
        check(label + "_complete_exact_request_order", [tuple(q["pixel"]) for q in data["results"]] == wanted)
        check(label + "_exact_terminal_status", all(q["status"] == (expected_status or "CompleteNativePath")
                                                  for q in data["results"]))
    check(label + "_frozen_inputs_and_quality_unchanged", fixture.settings(scene) == report["settings"]
          and sha(args.fixture) == report["fixture_sha256"]
          and scene.cycles.samples == scene.eevee.taa_render_samples == 64
          and scene.cycles.max_bounces == 12 and scene.cycles.transparent_max_bounces == 16)
    (root / "running.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print("FORWARD_RESOURCE_RECOVERY", label, flush=True)
    return data


try:
    spec = importlib.util.spec_from_file_location("frozen_forward_recovery_fixture", args.fixture)
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    scene = fixture.build("on", True)
    report["settings"] = fixture.settings(scene)
    bpy.utils.register_class(Capture)
    scene.render.engine = Capture.bl_idname
    check("actual_registered_engine_DNA_roundtrip", scene.render.engine == Capture.bl_idname
          and len(Capture.bl_idname.encode()) < 32)
    for mode in (-1, 2):
        capture("invalid-forward-" + str(mode), forward=mode,
                expected_error=("ValueError", "Native forward view must be explicit0 or1"))
    for label, kwargs in (("missing-lighting", dict(lighting=0)),
                          ("missing-source-coverage", dict(coverage=0)),
                          ("incompatible-raycast-service", dict(raycast=[dict(direction=[0., 0., 1.], length=1., caller_position=True) for _ in range(192)]))):
        capture(label, expected_error=("RuntimeError", "InvalidNativeForwardViewDomainOrResources"), **kwargs)
    capture("raycast-count-mismatch", raycast=[],
            expected_error=("ValueError", "Raycast probe count must equal native pixel count"))
    capture("baseline-full192")
    capture("delayed-full192", probe=1)
    for label, mode in (("cancel", 2), ("epoch", 3)):
        capture(label + "-before-publication", full=False, probe=mode,
                expected_status="NativeProbeDelayedOldResultRejectedBeforePublication")
        capture("restart-after-" + label + "-full192")
    material = bpy.data.objects[fixture.RECEIVER].data.materials[0]
    original_semantics = material.hybrid_node_semantics
    original_method = material.surface_render_method
    for label, attr, value in (("supported-enhanced-full192", "hybrid_node_semantics", "ENHANCED"),
                               ("supported-original-deferred-full192", "surface_render_method", "DITHERED")):
        try:
            setattr(material, attr, value)
            bpy.context.view_layer.update()
            if attr == "hybrid_node_semantics":
                capture(label, full=True)
            else:
                deferred = capture(label, full=True)
                for q in deferred["results"]:
                    events = [e for e in q["events"] if e["backend"] == 1 and not e["shadow_event"]]
                    check(label + str(q["pixel"]) + "_real_deferred_not_forward_or_SSS",
                          len(events) == 1 and events[0]["deferred_query"]["evaluated"] is True
                          and events[0]["forward_query"]["evaluated"] is False
                          and events[0]["native_subsurface_neighbourhood"] is False)

        finally:
            material.hybrid_node_semantics = original_semantics
            material.surface_render_method = original_method
            bpy.context.view_layer.update()
    capture("restart-after-domain-refusals-full192")
    report["status"] = "CAPTURED_FORWARD_V3_ENHANCED_AND_DEFERRED_FULL192_CANCEL_EPOCH_RECOVERY_NOT_VERIFIED_OR_P1"
except Exception:
    report.update(status="FAILED", traceback=traceback.format_exc())
    raise
finally:
    if Capture.is_registered:
        bpy.utils.unregister_class(Capture)
    report.update(pass_count=sum(c["passed"] for c in report["checks"]),
                  native_parent_requests=sum(c["native_parents"] for c in report["captures"]),
                  finished_at=datetime.datetime.now().astimezone().isoformat())
    (root / "results.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print(report["status"], report["pass_count"], flush=True)
