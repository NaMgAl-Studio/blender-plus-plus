# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Material-owned procedural graphs and main-thread publication of cooked Blender images."""

from collections import OrderedDict
from base64 import b64decode, b64encode
from math import isfinite
from os.path import splitext
import json

import bpy

from . import alloy_material, alloy_paint
from .alloy_paint_studio import _tiles, active_material

TREE_TYPE = 'AlloyTextureGraphTree'
KEY = "alloy_texture_graph"
ERRORS = (RuntimeError, ReferenceError, PermissionError, ValueError, TypeError, KeyError, OSError)
OUTPUTS = ("base_color", "metallic", "roughness", "normal", "height", "opacity",
           "ambient_occlusion", "displacement", "emission", "orm")
PALETTE = {
    "solid": ("Solid Color", {"value": [0.18, 0.18, 0.18, 1.0]}),
    "parameter": ("Color Parameter", {"name": "Color", "default": [0.5, 0.5, 0.5, 1.0]}),
    "checker": ("Checker", {"a": [0.1, 0.1, 0.1, 1.0], "b": [0.9, 0.9, 0.9, 1.0], "cells": [8, 8]}),
    "noise": ("White Noise", {"seed": 3, "cells": [16, 16]}),
    "perlin": ("Perlin", {"seed": 3, "cells": [8, 8]}),
    "voronoi": ("Voronoi / Worley", {"seed": 3, "cells": [8, 8]}),
    "cellular": ("Cellular Edges", {"seed": 3, "cells": [8, 8]}),
    "ridged": ("Ridged Multifractal", {"seed": 3, "cells": [4, 4], "octaves": 4}),
    "frame": ("Frame Time", {"scale": 0.01, "offset": 0.0}),
    "invert": ("Invert", {"source": None}),
    "blur": ("Blur", {"source": None}),
    "warp": ("Warp", {"source": None, "field": None, "amount": 0.12}),
    "slope_blur": ("Slope Blur", {"source": None, "field": None, "amount": 0.12}),
    "directional_blur": ("Directional Blur", {"source": None, "angle": 0.0, "amount": 0.08}),
    "normal": ("Height to Normal", {"source": None, "strength": 2.0}),
    "curvature": ("Curvature", {"source": None, "strength": 4.0}),
    "levels": ("Levels", {"source": None, "low": 0.1, "high": 0.9, "gamma": 1.0}),
    "gradient_map": ("Gradient Map", {"source": None, "low": [0.03, 0.03, 0.04, 1.0],
                                     "high": [0.76, 0.6, 0.42, 1.0]}),
    "mix": ("PBR Channel Blend", {"a": None, "b": None, "factor": 0.5}),
    "multiply": ("Multiply", {"a": None, "b": None}),
    "weathering": ("Weathering", {"a": None, "b": None, "mask": None, "amount": 1.0}),
    "reroute": ("Reroute", {"source": None}),
}
_RANGES = {
    "factor": (0.0, 1.0, False), "strength": (0.0, 100.0, False),
    "seed": (0, 65535, True), "octaves": (1, 5, True), "angle": (0.0, 1.0, False),
    "gamma": (0.05, 10.0, False), "scale": (-1.0, 1.0, False), "offset": (-1.0, 1.0, False),
}
_SOURCES = {"source", "field", "mask"}
_GRAPH_FLAGS = ("size", "use_ao", "use_displacement")
_jobs = {}
_status = OrderedDict()
_previews = OrderedDict()


def _dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _bounded(cache, key, value, maximum):
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > maximum:
        cache.popitem(last=False)
    return value


def _state(material):
    state = material.get(KEY)
    return state.to_dict() if state is not None else {
        "revision": 0, "graph": "", "layout": "{}", "frames": "{}", "inputs": {},
        "size": 256, "use_ao": False, "use_displacement": False,
    }


def _target(context):
    obj, material = active_material(context)
    if (material is None or material.node_tree is None or material.library is not None or
            material.override_library is not None or obj.data.uv_layers.active is None):
        raise ValueError("Select a mesh with a UV map and an editable local node material")
    return obj, material


def command(context, **action):
    import _alloy

    obj, material = _target(context)
    return {"object": _alloy.snapshot(obj), "material": _alloy.snapshot(material),
            "revision": _state(material)["revision"], "action": action}


def _validate(context, request):
    import _alloy

    obj, material = _target(context)
    for key, owner in (("object", obj), ("material", material)):
        handle = tuple(request[key])
        _alloy.validate_snapshot(handle, True)
        if handle != _alloy.snapshot(owner):
            raise ReferenceError("The Texture Graph target changed")
    state = _state(material)
    if state["revision"] != request["revision"]:
        raise ReferenceError("The Texture Graph changed; retry the command")
    return obj, material, state, request["action"]


def _inputs(state, graph, tile):
    import _alloy

    result = []
    remaining = 3 * 1024 * 1024
    names = {node["op"]["name"] for node in graph["nodes"] if node["op"]["kind"] == "image"}
    for name in sorted(names):
        image = state["inputs"].get(name)
        if image is None:
            raise ValueError(f"Bind a Blender UDIM image to Texture Graph input '{name}'")
        w, h, data = _alloy.paint_tile_info(image, tile)
        remaining -= w * h
        if w * h > 1024 * 1024 or remaining < 0:
            raise ValueError("Graph inputs exceed the UDIM pixel limit")
        result.append((name, _alloy.paint_pixels(image, tile, (0, 0, w, h)), w, h, data))
    return result


def _ports(op):
    return [key for key in op if key in _SOURCES or (key in {"a", "b"} and type(op[key]) is int)]


def _card(node, at):
    op = node["op"]
    kind = op["kind"]
    inputs, sliders, colors = [], [], []

    def slider(key, label, value, limits):
        minimum, maximum, integer = limits
        sliders.append(dict(key=key, label=label, value=value, min=minimum, max=maximum, integer=integer))

    for name in _ports(op):
        inputs.append((name, op[name]))
    for key, value in op.items():
        if key in _RANGES:
            slider(key, key.title(), value, _RANGES[key])
        elif key == "cells":
            for i, axis in enumerate("XY"):
                slider(f"cells_{i}", f"Cells {axis}", value[i], (1, 256, True))
        elif key == "amount":
            slider(key, "Amount", value, (0.0, 1.0 if kind == "weathering" else 0.5, False))
        elif key in {"low", "high"} and kind == "levels":
            slider(key, key.title(), value, (0.0, 1.0, False))
        elif isinstance(value, list) and len(value) == 4:
            colors.append((key, value))
    label = PALETTE[kind][0] if kind in PALETTE else f"Image: {op['name']}"
    if kind == "parameter":
        label = op["name"]
    return dict(id=node["id"], label=label, at=at, inputs=inputs, sliders=sliders,
                colors=colors, reroute=kind == "reroute")


def model(context, message=""):
    import _alloy

    out = dict(object=None, material=None, revision=0, nodes=[], frames=[], palette=[], channels=[],
               outputs={}, previews={}, message=message, progress=None, size=256,
               use_ao=False, use_displacement=False)
    try:
        obj, material = _target(context)
    except ValueError as error:
        out["message"] = message or str(error)
        return out
    state = _state(material)
    handle = _alloy.snapshot(material)
    out.update(object=_alloy.snapshot(obj), material=handle, revision=state["revision"])
    if not state["graph"]:
        out["message"] = message or "Create a procedural texture graph or import a supported package."
        return out
    graph = json.loads(state["graph"])
    layout = json.loads(state["layout"])
    key = (handle[0], state["revision"], state["graph"], context.scene.frame_current,
           handle[2] if state["inputs"] else 0)
    if key not in _previews:
        try:
            tile = _tiles(obj.data, obj.data.uv_layers.active.name)[0]
            cooker = _alloy.material_open(0, state["graph"].encode("utf-8"))
            previews = json.loads(_alloy.material_previews(
                cooker, "preview", b"{}", (16, 16, tile, context.scene.frame_current, True),
                _inputs(state, graph, tile),
            ))
            _bounded(_previews, key, (previews, ""), 8)
        except ERRORS as error:
            _bounded(_previews, key, ({}, str(error)), 8)
    previews, diagnostic = _previews[key]
    job = _jobs.get(handle[0])
    out.update(
        nodes=[_card(node, layout[str(node["id"])]) for node in graph["nodes"]],
        frames=list(json.loads(state["frames"]).values()),
        palette=[(kind, spec[0]) for kind, spec in PALETTE.items()],
        channels=list(dict.fromkeys((*OUTPUTS, *graph["outputs"]))),
        outputs=graph["outputs"], previews=previews, progress=job.progress if job else None,
        message=message or (_status.get(handle[0]) or diagnostic or "Middle drag to pan; scroll to zoom."),
        **{key: state[key] for key in _GRAPH_FLAGS},
    )
    return out


def _new_graph():
    return {
        "tileable": True,
        "nodes": [
            {"id": 1, "op": {"kind": "perlin", **PALETTE["perlin"][1]}},
            {"id": 2, "op": {"kind": "gradient_map", **PALETTE["gradient_map"][1], "source": 1}},
            {"id": 3, "op": {"kind": "normal", **PALETTE["normal"][1], "source": 1}},
        ],
        "outputs": {"base_color": 2, "normal": 3},
    }


def _grid(graph):
    return {str(node["id"]): [(i % 3) * 224.0, (i // 3) * 278.0]
            for i, node in enumerate(graph["nodes"])}


def _point(value):
    if len(value) != 2 or any(not isfinite(c) or abs(c) > 100_000 for c in value):
        raise ValueError("Invalid Texture Graph canvas position")
    return list(value)


def _edit(graph, layout, frames, action):
    nodes = {node["id"]: node for node in graph["nodes"]}
    op = action["op"]
    if op == "add":
        kind = action["kind"]
        _, template = PALETTE[kind]
        if len(nodes) >= 64:
            raise ValueError("Texture Graph supports up to 64 editable nodes")
        key = max(nodes) + 1
        source = action.get("source") or next(iter(nodes))
        graph["nodes"].append({
            "id": key,
            "op": {"kind": kind, **{name: source if value is None else value for name, value in template.items()}},
        })
        at = _point(action["at"])
        while any(abs(x - at[0]) < 32.0 and abs(y - at[1]) < 32.0 for x, y in layout.values()):
            at = _point([at[0] + 32.0, at[1] + 32.0])
        layout[str(key)] = at
    elif op == "frame":
        if len(frames) >= 32:
            raise ValueError("Texture Graph supports up to 32 frames")
        key = max(map(int, frames), default=0) + 1
        at = layout[str(action["node"])] if action["node"] is not None else _point(action["at"])
        frames[str(key)] = dict(id=key, name=f"Frame {key}", at=[at[0] - 20, at[1] - 36], size=[224, 280])
    elif op == "move":
        key = str(action["id"])
        at = _point(action["at"])
        if action["frame"]:
            frame = frames[key]
            x, y = frame["at"]
            w, h = frame["size"]
            for node, (nx, ny) in layout.items():
                if x <= nx < x + w and y <= ny < y + h:
                    layout[node] = _point([nx + at[0] - x, ny + at[1] - y])
            frame["at"] = at
        else:
            if key not in layout:
                raise ReferenceError("The selected node no longer exists")
            layout[key] = at
    elif op == "remove":
        key = action["id"]
        if action["frame"]:
            del frames[str(key)]
        else:
            if key in graph["outputs"].values() or any(
                    node["op"][port] == key and node["id"] != key
                    for node in nodes.values() for port in _ports(node["op"])):
                raise ValueError("Reconnect the dependent nodes and outputs before removing this node")
            graph["nodes"].remove(nodes[key])
            del layout[str(key)]
    elif op == "connect":
        target = nodes[action["target"]]["op"]
        if action["source"] not in nodes or action["input"] not in _ports(target):
            raise ValueError("Select an existing texture socket")
        target[action["input"]] = action["source"]
    elif op in {"parameter", "color"}:
        node = nodes[action["id"]]
        target, key, value = node["op"], action["key"], action["value"]
        card = _card(node, (0, 0))
        if op == "color":
            if key not in dict(card["colors"]):
                raise ValueError("Not a color parameter")
            target[key] = value
        else:
            slider = next((s for s in card["sliders"] if s["key"] == key), None)
            if slider is None or not slider["min"] <= value <= slider["max"]:
                raise ValueError("Texture Graph parameter is out of range")
            if slider["integer"]:
                value = round(value)
            if key.startswith("cells_"):
                target["cells"][int(key[-1])] = value
            else:
                target[key] = value
    elif op == "output":
        name, node = action["name"], action["node"]
        if name not in OUTPUTS and name not in graph["outputs"]:
            raise ValueError("Choose a supported PBR output role")
        if node is None:
            if len(graph["outputs"]) == 1:
                raise ValueError("Assign another output before clearing the last one")
            del graph["outputs"][name]
        else:
            graph["outputs"][name] = node
    else:
        raise ValueError(f"Unsupported Texture Graph command '{op}'")


def edit(context, request):
    import _alloy

    _, material, state, action = _validate(context, request)
    op = action["op"]
    if op == "initialize":
        if state["graph"]:
            raise ValueError("The material already has a Texture Graph")
        graph = _new_graph()
        layout, frames = _grid(graph), {}
    elif op == "import":
        path = action["path"]
        format_ = alloy_material._FORMATS.get(splitext(path)[1].lower())
        if format_ is None:
            raise ValueError("Choose an Alloy JSON, SBS or MCMAT graph")
        with open(path, "rb") as source:
            importer = _alloy.material_open(format_, source.read(1024 * 1024 + 1))
        graph = json.loads(_alloy.material_graph(importer))
        if len(graph["nodes"]) > 64:
            raise ValueError("The file exceeds the interactive 64-node limit")
        layout, frames = _grid(graph), {}
        state["inputs"] = {}
        if format_ != 0:
            state["imported_package"] = b64encode(_alloy.material_package(importer)).decode("ascii")
        else:
            state.pop("imported_package", None)
    else:
        if not state["graph"]:
            raise ValueError("Create a Texture Graph first")
        graph = json.loads(state["graph"])
        layout, frames = json.loads(state["layout"]), json.loads(state["frames"])
        if op == "image":
            name = action["name"]
            if not any(n["op"] == {"kind": "image", "name": name} for n in graph["nodes"]):
                raise ValueError("The graph has no image input with that name")
            image = bpy.data.images.get(action["image"])
            if image is None or image.source != 'TILED':
                raise ValueError("Choose a Blender tiled image with the graph's UDIMs")
            state["inputs"][name] = image
        else:
            _edit(graph, layout, frames, action)
    serialized = _dumps(graph)
    _alloy.material_open(0, serialized.encode("utf-8"))
    if op != "import" and serialized != state["graph"]:
        state.pop("imported_package", None)
    state.update(graph=serialized, layout=_dumps(layout), frames=_dumps(frames), revision=state["revision"] + 1)
    material[KEY] = state
    material.update_tag()
    _status.pop(material.session_uid, None)


def export(context, path):
    import _alloy

    _, material = _target(context)
    state = _state(material)
    if not state["graph"]:
        raise ValueError("The active material has no Texture Graph")
    original = state.get("imported_package")
    if original is not None:
        package = b64decode(original, validate=True)
        _alloy.material_open(2, package)
    else:
        cooker = _alloy.material_open(0, state["graph"].encode("utf-8"))
        package = _alloy.material_package(cooker)
    with open(path, "wb") as destination:
        destination.write(package)


class _Cook:
    def __init__(self, context, request):
        import _alloy

        obj, material, state, action = _validate(context, request)
        self.request = request
        self.window = context.window.as_pointer() if context.window else 0
        self.scene = _alloy.snapshot(context.scene)
        self.frame = context.scene.frame_current
        self.uv = obj.data.uv_layers.active.name
        self.tiles = _tiles(obj.data, self.uv)
        self.options = {key: action[key] for key in _GRAPH_FLAGS}
        self.size = action["size"]
        if self.size not in {64, 128, 256, 512, 1024}:
            raise ValueError("Unsupported graph resolution")
        if not state["graph"]:
            raise ValueError("Create a Texture Graph first")
        self.graph = json.loads(state["graph"])
        self.cooker = _alloy.material_open(0, state["graph"].encode("utf-8"))
        outputs = {}
        for authored in self.graph["outputs"]:
            role = alloy_material._CHANNELS.get(authored.replace("_", "").casefold())
            if role is None:
                raise ValueError(f"Assign a recognized PBR role to output '{authored}'")
            if role in outputs:
                raise ValueError(f"Multiple graph outputs assign '{role}'")
            if (role != "displacement" or self.options["use_displacement"]):
                outputs[role] = authored
        if "orm" in outputs and {"roughness", "metallic", "ambient_occlusion"} & outputs.keys():
            raise ValueError("Use either packed ORM or separate metallic, roughness and AO outputs")
        if not outputs or self.size ** 2 * len(self.tiles) * len(outputs) > 4 * 1024 * 1024:
            raise ValueError("The selected PBR outputs exceed the UDIM cook limit")
        alloy_material._target(material, obj.data, self.uv, "")
        self.tasks = [(tile, channel, name) for tile in self.tiles for channel, name in outputs.items()]
        self.steps = 0
        self.progress = 0.0
        self.payload = {}
        self.worker = None
        self.input_tile = None
        self.inputs = []

    def check(self, context):
        import _alloy

        obj, material, state, _ = _validate(context, self.request)
        _alloy.validate_snapshot(self.scene)
        if (_alloy.snapshot(context.scene) != self.scene or context.scene.frame_current != self.frame or
                obj.data.uv_layers.active.name != self.uv):
            raise ReferenceError("The Texture Graph cook target changed")
        return obj, material, state

    def advance(self, context):
        import _alloy

        _, _, state = self.check(context)
        tile, channel, authored = self.tasks[self.steps]
        if self.worker is None:
            if tile != self.input_tile:
                self.inputs = _inputs(state, self.graph, tile)
                self.input_tile = tile
            self.worker = _alloy.material_job_start(self.cooker, authored, b"{}", (
                self.size, self.size, tile, self.frame, channel not in alloy_material._COLOR,
            ), self.inputs)
            return False
        status, complete, total, pixels = _alloy.material_job_poll(self.worker)
        if status == 2:
            raise RuntimeError("Texture Graph cook canceled")
        if not status:
            self.progress = (self.steps + (complete / total if total else 0)) / len(self.tasks)
            return False
        self.payload[(channel, tile)] = pixels
        self.steps += 1
        self.progress = self.steps / len(self.tasks)
        self.worker = None
        return self.steps == len(self.tasks)

    def cancel(self):
        if self.worker is not None:
            import _alloy
            _alloy.material_job_cancel(self.worker)
            self.worker = None


def start(context, request):
    _, material, _, _ = _validate(context, request)
    uid = material.session_uid
    if uid in _jobs:
        raise ValueError("A graph cook is already running for this material")
    if len(_jobs) >= 4:
        raise ValueError("Finish another Texture Graph cook before starting one")
    _jobs[uid] = _Cook(context, request)
    _bounded(_status, uid, "Cooking UDIM outputs", 32)
    if not bpy.app.background and not bpy.app.timers.is_registered(_timer):
        bpy.app.timers.register(_timer, first_interval=0.025)
    return uid


def cancel(context, request):
    _, material, _, _ = _validate(context, request)
    uid = material.session_uid
    job = _jobs.pop(uid, None)
    if job is None:
        raise ValueError("This material has no running graph cook")
    job.cancel()
    _bounded(_status, uid, "Cook canceled; previous material is unchanged.", 32)


def commit(context, uid):
    import _alloy

    job = _jobs[uid]
    if job.steps != len(job.tasks):
        raise ValueError("The graph cook is not complete")
    obj, material, state = job.check(context)
    images = {}
    try:
        for (channel, tile), pixels in job.payload.items():
            if channel not in images:
                image = alloy_paint.new_image(
                    f"{material.name} - {channel}", (job.size, job.size), job.tiles,
                    data=channel not in alloy_material._COLOR,
                )
                images[channel] = image
                image.filepath_raw = f"//alloy-graph-{image.session_uid}.<UDIM>.exr"
            _alloy.paint_stage_tile(images[channel], tile, pixels)
        for image in images.values():
            image.pack()
            if len(image.packed_files) != len(job.tiles):
                raise RuntimeError(f"Could not pack every UDIM for {image.name}")
        _, skipped = alloy_material.bind(material, obj.data, job.uv, images,
                                         use_ao=job.options["use_ao"],
                                         use_displacement=job.options["use_displacement"])
        state.update(**job.options, revision=state["revision"] + 1)
        material[KEY] = state
        material.update_tag()
    finally:
        for image in images.values():
            if not image.users:
                bpy.data.images.remove(image)
    return skipped


def pump(context, uid):
    job = _jobs[uid]
    try:
        if not job.advance(context):
            return True
        if bpy.ops.node.alloy_graph_commit('EXEC_DEFAULT', True, target=str(uid)) != {'FINISHED'}:
            raise RuntimeError("Cooked textures could not be installed")
        _bounded(_status, uid, "Cooked textures installed", 32)
    except ERRORS as error:
        _bounded(_status, uid, str(error), 32)
    job.cancel()
    del _jobs[uid]
    return False


def _timer():
    windows = {window.as_pointer(): window for window in bpy.context.window_manager.windows}
    for uid, job in tuple(_jobs.items()):
        window = windows.get(job.window)
        if window is None:
            job.cancel()
            del _jobs[uid]
            _bounded(_status, uid, "Cook canceled because its editor was closed.", 32)
        else:
            with bpy.context.temp_override(window=window):
                pump(bpy.context, uid)
    return 0.04 if _jobs else None


@bpy.app.handlers.persistent
def clear_runtime(_filepath=None):
    for job in _jobs.values():
        job.cancel()
    _jobs.clear()
    _status.clear()
    _previews.clear()
