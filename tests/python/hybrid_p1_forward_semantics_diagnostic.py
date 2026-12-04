"""DIAGNOSTIC: collect every failed and successful full192 parent, all15 sockets.
No original radiance/geometry/reference is read by this renderer process.
"""
import argparse, datetime, hashlib, importlib.util, json, math, sys, traceback
from pathlib import Path
import bpy, _cycles
parser = argparse.ArgumentParser()
for name in ("out", "fixture", "profile"):
    parser.add_argument("--" + name, required=True)
parser.add_argument("--legacy-receipt", action="store_true")
args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
root = Path(args.out).resolve()
root.mkdir(parents=True, exist_ok=False)
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
r = dict(status="RUNNING", p1_complete=False, may_close_C02=False, formal_quality_accepted=False,
         scope="All15 Light Path sockets through actual original mesh-forward mirror/twoGlass full192/profile/group. Not allnonlocal32x48/finalBeauty/P1.",
         binary=bpy.app.binary_path, binary_sha256=sha(bpy.app.binary_path),
         fixture_sha256=sha(args.fixture), script_sha256=sha(__file__), profile=args.profile,
         legacy_receipt=args.legacy_receipt, reference_inputs_used_by_renderer=False,
         checks=[], captures=[], failed_parents=[], missing_canonical_classes=[], diagnostic_only=True, started_at=datetime.datetime.now().astimezone().isoformat())
received = []
requests = []

def check(name, value):
    r["checks"].append(dict(name=name, passed=bool(value)))
    if not value:
        raise AssertionError(name)

class Capture(bpy.types.RenderEngine):
    bl_idname = "BLENDERPP_FORWARD_SEMANTICS"
    bl_label = "Actual original forward native semantics"
    bl_use_shading_nodes = True
    def render(self, dg):
        try:
            received.append(dict(mode=dg.mode, world_uid=dg.scene_eval.world.original.session_uid,
                                 world_name=dg.scene_eval.world.name, snapshot=json.loads(dg.debug_hybrid_snapshot()),
                                 results=_cycles.debug_hybrid_native_paths(self.as_pointer(), bpy.context.preferences.as_pointer(),
                                 bpy.data.as_pointer(), dg.as_pointer(), requests, 0, 2, 1, None, 1, 0, 1, 1, 2, 0, 1)))
        except Exception as error:
            received.append(dict(error=str(error), error_type=type(error).__name__, traceback=traceback.format_exc()))
try:
    check("known_persistent_profile", args.profile in ("SOURCE_COMPATIBLE", "ENHANCED"))
    spec = importlib.util.spec_from_file_location("unaltered_full64_semantics_fixture", args.fixture)
    f = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(f)
    bpy.utils.register_class(Capture)
    requests[:] = [(x, y, sample) for x, y in f.PIXELS for sample in range(64)]
    for mode in ("mirror", "glass"):
        for group in range(5):
            label = mode + "-group" + str(group)
            scene = f.build(mode, group, True, args.profile)
            scene.render.engine = Capture.bl_idname
            before = f.settings(scene)
            check(label + "_actual_DNA_engine_selected", len(Capture.bl_idname.encode()) < 32 and scene.render.engine == Capture.bl_idname)
            witness = f.witness(scene)
            check(label + "_real_offscreen_or_two_glass_inputs", witness["lights"] == 0 and (mode != "mirror" or witness["target_wholly_offscreen"]))
            count = len(received)
            check(label + "_actual_RENDER_callback", bpy.ops.render.render() == {"FINISHED"} and len(received) == count + 1)
            data = received.pop()
            path = root / (label + ".json")
            path.write_text(json.dumps(data, indent=2), encoding="utf8")
            r["captures"].append(dict(mode=mode, group=group, path=str(path), sha256=sha(path), settings=before, input_witness=witness))
            check(label + "_actual_complete_RENDER", "error" not in data and data["mode"] == "RENDER" and data["snapshot"]["ok"])
            check(label + "_all_original192_in_native_camera_order", [tuple(q["pixel"]) for q in data["results"]] == requests)
            failed = [(i, q) for i, q in enumerate(data["results"]) if q["status"] != "CompleteNativePath"]
            r["failed_parents"].extend(dict(mode=mode, group=group, index=i, pixel=list(q["pixel"]), status=q["status"]) for i, q in failed)
            canonical = set()
            for index, q in enumerate(data["results"]):
                if q["status"] != "CompleteNativePath":
                    continue  # Explicitly FAILED above, never included in a passing claim.
                events = [e for e in q["events"] if e["backend"] == 1 and not e["shadow_event"]]
                check(label + str(index) + "_at_most_one_real_EV_event", len(events) <= 1)
                if not events:
                    continue
                e = events[0]
                receipt = e["forward_query"]
                bindings = [b for b in e["source_view_primitive_bindings"] if all(b[k] == e[k] for k in ("instance_id", "primitive_id", "material_id"))]
                check(label + str(index) + "_actual_original_forward_full_GPU_binding", receipt["requested"] is True and receipt["evaluated"] is True
                      and type(receipt["actual_gpu_key"]) is tuple and len(bindings) == 1
                      and receipt["actual_gpu_key"] == (bindings[0]["resource_index"], bindings[0]["material_slot"] + 1, bindings[0]["batch_primitive"] + 1, 1))
                check(label + str(index) + "_real_profile_state_and_single_resume", e["node_semantics"] == (1 if args.profile == "ENHANCED" else 0)
                      and e["native_state_untouched"] is True and e["resumed_once"] is True and e["bounce"] > 0)
                if args.legacy_receipt:
                    check(label + str(index) + "_old_optin_receipt_fields_not_forged", "native_ray_length" not in receipt and "native_ray_origin" not in receipt)
                else:
                    check(label + str(index) + "_exact_native_length_and_origin_witness", type(receipt["native_ray_length"]) is float
                          and math.isfinite(receipt["native_ray_length"]) and receipt["native_ray_length"] > 0
                          and type(receipt["native_ray_origin"]) is tuple and len(receipt["native_ray_origin"]) == 3
                          and all(math.isfinite(x) for x in receipt["native_ray_origin"]))
                if ((mode == "mirror" and e["bounce"] == 1 and e["glossy_bounce"] == 1)
                    or (mode == "glass" and e["bounce"] == 2 and e["transmission_bounce"] == 2 and e["glossy_bounce"] == 0)):
                    canonical.add(tuple(q["pixel"][:2]))
            if canonical != set(f.PIXELS):
                r["missing_canonical_classes"].append(dict(mode=mode,group=group,observed_pixels=[list(p) for p in canonical]))
            check(label + "_quality_and_graph_unchanged", f.settings(scene) == before and before["samples"] == before["eevee_samples"] == 64
                  and before["max_bounces"] == 12 and before["transparent_bounces"] == 16 and all(v == 12 for v in before["bounces"].values()))
            print("ACTUAL_FORWARD_SEMANTICS", args.profile, label, len(requests), flush=True)
    check("ALL_required_parents_complete_no_subset_acceptance", not r["failed_parents"] and not r["missing_canonical_classes"])
    r["status"] = "DIAGNOSED_ALL15_FORWARD_PARENTS_NOT_REFERENCE_ACCEPTANCE_OR_P1"
except Exception:
    r.update(status="FAILED", traceback=traceback.format_exc())
    raise
finally:
    if Capture.is_registered:
        bpy.utils.unregister_class(Capture)
    r.update(pass_count=sum(c["passed"] for c in r["checks"]), native_parent_requests=192 * len(r["captures"]), finished_at=datetime.datetime.now().astimezone().isoformat())
    (root / "results.json").write_text(json.dumps(r, indent=2), encoding="utf8")
    print(r["status"], r["pass_count"], flush=True)
