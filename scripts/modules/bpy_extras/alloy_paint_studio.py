# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Native texture sets and an undoable command adapter for the hosted paint inspector."""

from array import array
from math import ceil, floor, isfinite
from struct import Struct

import bpy

from . import alloy_paint, alloy_material

KEY = "alloy_paint_studio"
LIVE = "alloy_paint_source"
OUTPUT = "alloy_paint_output"
SELECTION = "alloy_paint_selection"
CHANNELS = alloy_paint.CHANNELS[:5]
MAPS = ("Normal", "World Space Normal", "ID", "Ambient Occlusion", "Curvature", "Position", "Thickness")
MATERIALS = ("Cast Iron", "Copper", "Brushed Steel", "Rust", "Wood")
EFFECTS = ("Curvature", "Ambient Occlusion", "Edge Wear", "Dirt", "Invert", "Fill")
FILLS = ((0.18, 0.18, 0.18, 1.0), (0.0, 0.0, 0.0, 1.0), (0.5, 0.5, 0.5, 1.0),
         (0.5, 0.5, 1.0, 1.0), (0.0, 0.0, 0.0, 1.0))
_ZERO = (0.0, 0.0, 0.0, 0.0)
_TRIANGLE = Struct("=24fI")


def active_material(context):
    obj = context.active_object
    if obj is None or obj.type != 'MESH':
        return None, None
    return obj, obj.active_material


def _state(material):
    state = material.get(KEY)
    return state.to_dict() if state is not None else {
        "revision": 0, "next": 1, "active": 0, "sets": {},
    }


def _children(layers, parent, *, reverse=False):
    return sorted(
        (int(key) for key, layer in layers.items() if layer["parent"] == parent),
        key=lambda key: layers[str(key)]["position"], reverse=reverse,
    )


def model(context, message=""):
    import _alloy

    obj, material = active_material(context)
    out = {
        "object": None, "material": None, "revision": 0, "sets": [], "active": None,
        "channel": 0, "layer": None, "layers": [], "message": message, "selection": False,
    }
    if material is None or obj.data.uv_layers.active is None:
        out["message"] = message or "Select a mesh with a UV map and an active material."
        return out
    if material.library is not None or material.override_library is not None or not material.node_tree:
        out["message"] = message or "Choose an editable local material with shader nodes."
        return out
    state = _state(material)
    sets = {key: entry for key, entry in state["sets"].items() if entry.get("mesh") == obj.data}
    out.update(
        material=_alloy.snapshot(material), object=_alloy.snapshot(obj), revision=state["revision"],
        sets=[(int(key), entry["name"]) for key, entry in sets.items()],
    )
    entry = sets.get(str(state["active"]))
    if not entry:
        return out
    out.update(active=state["active"], channel=entry["channel"], layer=entry["layer"],
               selection=entry.get("selection") is not None)
    layers = entry["layers"]
    for parent in [0, *(int(key) for key, item in layers.items() if item["kind"] == "folder")]:
        for key in _children(layers, parent, reverse=True):
            item = layers[str(key)]
            out["layers"].append({
                "id": key, "parent": parent or None, "name": item["name"], "kind": item["kind"],
                "opacity": item["opacity"], "blend": item["blend"],
                "effects": [(effect["generator"], effect["amount"]) for effect in _effects(item)],
            })
    return out


def command(context, **action):
    info = model(context)
    if info["material"] is None:
        raise ValueError(info["message"])
    return {**{name: info[name] for name in ("material", "object", "revision")}, "action": action}


def _check_command(context, request):
    import _alloy

    obj, material = active_material(context)
    if obj is None or material is None:
        raise ValueError("No active mesh material for the texture set")
    for value, datablock in ((request["object"], obj), (request["material"], material)):
        value = tuple(value)
        _alloy.validate_snapshot(value, True)
        if value != _alloy.snapshot(datablock):
            raise ReferenceError("The texture paint target changed")
    state = _state(material)
    if request["revision"] != state["revision"]:
        raise ReferenceError("The texture set changed; retry the command")
    return obj, material, state, request["action"]


def _tiles(mesh, uv_map):
    mesh.calc_loop_triangles()
    uv = mesh.uv_layers[uv_map].uv
    tiles = set()
    for triangle in mesh.loop_triangles:
        coords = [uv[i].vector for i in triangle.loops]
        umin, vmin = (floor(min(co[k] for co in coords)) for k in range(2))
        umax, vmax = (ceil(max(co[k] for co in coords)) - 1 for k in range(2))
        if umax < umin or vmax < vmin:
            continue
        if umin < 0 or umax >= 10 or vmin < 0 or vmax >= 100:
            raise ValueError("The UV map extends outside Blender's UDIM range")
        tiles.update(1001 + u + 10 * v for u in range(umin, umax + 1) for v in range(vmin, vmax + 1))
        if len(tiles) > 16:
            raise ValueError("Texture sets are limited to 16 UDIM tiles")
    if not tiles:
        raise ValueError("The UV map does not cover any UDIM tiles")
    return sorted(tiles)


def _new_image(entry, label, data, created):
    size = entry["size"]
    image = alloy_paint.new_image(f"{entry['name']} - {label}", (size, size), entry["tiles"], data=data)
    created.append(image)
    image.filepath_raw = f"//alloy-paint-{image.session_uid}.<UDIM>.exr"
    return image


def _pack(image):
    image.pack()
    if len(image.packed_files) != len(image.tiles):
        raise RuntimeError(f"Could not pack all UDIMs for {image.name}")


def _create_layer(state, entry, kind, parent=0, name=None):
    layers = entry["layers"]
    if len(layers) >= 32:
        raise ValueError("A texture set supports up to 32 layers and folders")
    key = state["next"]
    state["next"] += 1
    layer = {
        "name": name or f"{kind.title()} {key}", "kind": kind, "parent": parent,
        "position": len(_children(layers, parent)), "blend": 4 if kind == "folder" else 0,
        "opacity": 1.0, "channels": {}, "effects": {},
    }
    if kind == "fill":
        layer["channels"] = dict(zip(CHANNELS, FILLS, strict=True))
    layers[str(key)] = layer
    entry["layer"] = key
    return layer


def _effects(layer):
    effects = layer["effects"]
    return [effects[str(i)] for i in range(len(effects))]


def _layer(entry, key):
    layer = entry["layers"].get(str(key))
    if layer is None:
        raise ReferenceError("The selected layer no longer exists")
    return layer


def _reorder(entry, source, parent, target=None):
    layers = entry["layers"]
    item = _layer(entry, source)
    if source == target or source == parent:
        raise ValueError("A layer cannot be dropped onto itself")
    cursor = parent
    depth = 0
    while cursor:
        folder = _layer(entry, cursor)
        if cursor == source or folder["kind"] != "folder" or depth >= 8:
            raise ValueError("Invalid paint layer nesting")
        cursor = folder["parent"]
        depth += 1
    old_parent = item["parent"]
    peers = [key for key in _children(layers, parent) if key != source]
    position = peers.index(target) + 1 if target is not None else len(peers)
    peers.insert(position, source)
    item["parent"] = parent
    for i, key in enumerate(peers):
        _layer(entry, key)["position"] = i
    if old_parent != parent:
        for i, key in enumerate(_children(layers, old_parent)):
            _layer(entry, key)["position"] = i


def _stack(entry, channel, source_uid=None):
    layers = entry["layers"]
    stack = []
    affected = source_uid is None

    def walk(parent, depth):
        nonlocal affected
        if depth > 8:
            raise ValueError("Layers can be nested at most eight folders deep")
        for key in _children(layers, parent):
            layer = layers[str(key)]
            payload = (layer.get("mask"), layer["opacity"], layer["blend"])
            if layer["kind"] == "folder":
                stack.append((None, *payload))
                walk(key, depth + 1)
                stack.append(None)
            else:
                value = layer["channels"].get(channel, _ZERO)
                if isinstance(value, bpy.types.Image):
                    affected |= value.session_uid == source_uid
                else:
                    value = tuple(value)
                stack.append((value, *payload))

    walk(0, 0)
    return stack if affected else []


def _rectangles(rect, stacks):
    x, y, w, h = rect
    input_images = max(
        (sum(int(isinstance(item[0], bpy.types.Image)) + int(item[1] is not None)
             for item in stack if item is not None) for stack in stacks),
        default=0,
    )
    max_pixels = min((16 * 1024 * 1024) // max(map(len, stacks), default=1),
                     (4 * 1024 * 1024) // (1 + input_images), 1024 * 1024)
    rows = max(1, max_pixels // w)
    return ((x, start, w, min(rows, y + h - start)) for start in range(y, y + h, rows))


def _compose(entry, outputs, compose, *, tile=None, rect=None, source_uid=None):
    size = entry["size"]
    rect = rect or (0, 0, size, size)
    for index, channel in enumerate(CHANNELS):
        stack = _stack(entry, channel, source_uid)
        if not stack:
            continue
        for number in (tile,) if tile is not None else entry["tiles"]:
            for damage in _rectangles(rect, (stack,)):
                compose([(outputs[channel], number, index, damage, stack)])


def _decal_layer(entry, layer, created):
    import _alloy

    effects = _effects(layer)
    if not effects:
        layer.pop("mask", None)
        return
    maps = entry["maps"]
    cooked = []
    for effect in effects:
        index = effect["generator"]
        name = {0: MAPS[4], 1: MAPS[3], 2: MAPS[4], 3: MAPS[3]}.get(index)
        image = maps.get(name) if name is not None else None
        if image is None and index in {0, 1, 2}:
            raise ValueError(f"Bake {name} in Mesh Maps before using {EFFECTS[index]}")
        cooked.append((index, effect["amount"], image))
    image = _new_image(entry, f"{layer['name']} Mask", True, created)
    for tile in entry["tiles"]:
        size = entry["size"]
        pixels = _alloy.paint_mask(917, (tile, size, size), cooked)
        _alloy.paint_stage_tile(image, tile, pixels)
    _pack(image)
    image[OUTPUT] = True
    layer["mask"] = image


def _bake(context, obj, entry, index, created):
    import _alloy

    if not 0 <= index < len(MAPS):
        raise ValueError("Unknown mesh-map pass")
    evaluated = obj.evaluated_get(context.evaluated_depsgraph_get())
    mesh = evaluated.data
    if entry["uv"] not in mesh.uv_layers:
        raise ValueError("The evaluated mesh does not have the texture set's UV map")
    mesh.calc_loop_triangles()
    if not 1 <= len(mesh.loop_triangles) <= 262144:
        raise ValueError("The mesh-map baker requires 1 to 262144 triangles")
    uv = mesh.uv_layers[entry["uv"]].uv
    transform = evaluated.matrix_world
    normals = transform.to_3x3().inverted_safe().transposed()
    corners = mesh.corner_normals
    buffer = bytearray(len(mesh.loop_triangles) * _TRIANGLE.size)
    flip = transform.to_3x3().determinant() < 0
    for i, triangle in enumerate(mesh.loop_triangles):
        values = []
        order = (0, 2, 1) if flip else (0, 1, 2)
        for k in order:
            loop = triangle.loops[k]
            values.extend((* (transform @ mesh.vertices[triangle.vertices[k]].co),
                           * (normals @ corners[loop].vector).normalized(), *uv[loop].vector))
        _TRIANGLE.pack_into(buffer, i * _TRIANGLE.size, *values, triangle.material_index)
    job = _alloy.paint_bake_open(bytes(buffer))
    name = MAPS[index]
    image = _new_image(entry, name, True, created)
    size = entry["size"]
    for tile in entry["tiles"]:
        _alloy.paint_stage_tile(image, tile, _alloy.paint_bake(job, index, (tile, size, size)))
    _pack(image)
    image[OUTPUT] = True
    entry["maps"][name] = image


def _fill_recipe(state, entry, index, seed, created):
    import _alloy

    if not 0 <= index < len(MATERIALS) or not 0 <= seed <= 2 ** 32 - 1:
        raise ValueError("Unknown procedural material or invalid seed")
    selected = entry["layers"].get(str(entry["layer"]))
    parent = entry["layer"] if selected and selected["kind"] == "folder" else 0
    layer = _create_layer(state, entry, "fill", parent, name=MATERIALS[index])
    for channel, key in enumerate(CHANNELS):
        image = _new_image(entry, f"{MATERIALS[index]} {key}", channel != 0, created)
        size = entry["size"]
        for tile in entry["tiles"]:
            pixels = _alloy.paint_recipe(index, channel, seed, (tile, size, size))
            _alloy.paint_stage_tile(image, tile, pixels)
        _pack(image)
        image[OUTPUT] = True
        layer["channels"][key] = image


def _color_channel(entry, channel, created):
    import _alloy

    layer = entry["layers"].get(str(entry["layer"]))
    name = CHANNELS[channel]
    if layer is None or layer["kind"] != "paint":
        return None
    image = layer["channels"].get(name)
    if image is None:
        image = _new_image(entry, f"{layer['name']} {name}", channel != 0, created)
        # Initialize the canvas from memory, not the synthetic EXR path used for packing.
        pixels = bytes(entry["size"] ** 2 * 4 * 4)
        for tile in entry["tiles"]:
            _alloy.paint_stage_tile(image, tile, pixels)
        _pack(image)
        image[LIVE] = True
        layer["channels"][name] = image
    return image


def _activate_canvas(context, entry, image):
    # Projection paint reads the canvas; shading reads the independently composed outputs.
    paint = context.scene.tool_settings.image_paint
    paint.mode = 'IMAGE'
    paint.canvas = image
    if entry.get("stencil"):
        paint.stencil_image = entry["stencil"]
    if image is not None and entry["uv"] in entry["mesh"].uv_layers:
        entry["mesh"].uv_layers.active = entry["mesh"].uv_layers[entry["uv"]]
        if entry.get("selection") is not None:
            image[SELECTION] = entry["selection"]
        elif SELECTION in image:
            del image[SELECTION]
    screen = context.screen
    if screen:
        for area in screen.areas:
            if area.type == 'IMAGE_EDITOR' and area.spaces.active.mode == 'PAINT':
                area.spaces.active.image = image


def _images(item):
    if isinstance(item, bpy.types.Image):
        yield item
    elif isinstance(item, dict):
        for child in item.values():
            yield from _images(child)


def apply(context, request):
    """Run from the undoable paint operator. Only publish after all recipes and binding pass."""
    import _alloy

    obj, material, state, action = _check_command(context, request)
    previous = set(_images(state))
    created = []
    try:
        entry, recompose, rebind = _edit(context, obj, state, action, created)
        image = _color_channel(entry, entry["channel"], created)
        if recompose:
            outputs = {
                name: _new_image(entry, name, i != 0, created) for i, name in enumerate(CHANNELS)
            }
            _compose(entry, outputs, _alloy.paint_compose_stage)
            for output in outputs.values():
                _pack(output)
                output[OUTPUT] = True
            entry["outputs"] = outputs
        if rebind or recompose:
            _, skipped = alloy_material.bind(material, obj.data, entry["uv"], entry["outputs"])
        else:
            skipped = ()
        state["revision"] += 1
        material[KEY] = state
        _activate_canvas(context, entry, image)
        material.update_tag()
    finally:
        for image in previous.union(created):
            if image.users == 0 and (image.get(LIVE) or image.get(OUTPUT) or image in created):
                bpy.data.images.remove(image)
    return ", ".join(skipped)


def _edit(context, obj, state, action, created):
    op = action["op"]
    sets = state["sets"]
    if op == "create":
        name = action["name"].strip()
        size = action["size"]
        if not name or len(name) > 64 or size not in {64, 128, 256, 512, 1024}:
            raise ValueError("Give the texture set a name and choose a supported tile size")
        if len(sets) >= 16:
            raise ValueError("A material supports up to 16 texture sets")
        uv = obj.data.uv_layers.active
        if uv is None:
            raise ValueError("The active mesh has no UV map")
        tiles = _tiles(obj.data, uv.name)
        if size * size * len(tiles) * len(CHANNELS) > 8 * 1024 * 1024:
            raise ValueError("The texture set exceeds its allocation limit; choose a smaller tile size")
        key = state["next"]
        state["next"] += 1
        entry = {
            "name": name, "size": size, "tiles": tiles, "mesh": obj.data, "uv": uv.name,
            "channel": 0, "layers": {}, "maps": {},
        }
        _create_layer(state, entry, "fill", name="Base")
        _create_layer(state, entry, "paint", name="Paint")
        sets[str(key)] = entry
        state["active"] = key
        return entry, True, True

    key = action["id"] if op == "select_set" else state["active"]
    entry = sets.get(str(key))
    if entry is None or entry.get("mesh") != obj.data or entry["uv"] not in obj.data.uv_layers:
        raise ValueError("Create or select a texture set for the active mesh and UV map")
    layers = entry["layers"]
    rebuild = False
    if op == "select_set":
        state["active"] = key
    elif op == "select_channel":
        channel = action["channel"]
        if not 0 <= channel < len(CHANNELS):
            raise ValueError("Unknown PBR channel")
        entry["channel"] = channel
    elif op == "select_layer":
        _layer(entry, action["id"])
        entry["layer"] = action["id"]
    elif op == "add_layer":
        kind = action["kind"]
        if kind not in {"paint", "fill", "folder"}:
            raise ValueError("Unknown paint layer kind")
        selected = layers.get(str(entry["layer"]))
        parent = entry["layer"] if selected and selected["kind"] == "folder" else 0
        _create_layer(state, entry, kind, parent)
        rebuild = True
    elif op == "set_opacity":
        opacity = action["opacity"]
        if not isfinite(opacity) or not 0 <= opacity <= 1:
            raise ValueError("Opacity must be between zero and one")
        _layer(entry, action["id"])["opacity"] = opacity
        rebuild = True
    elif op == "set_blend":
        layer = _layer(entry, action["id"])
        blend = action["blend"]
        if not 0 <= blend <= (4 if layer["kind"] == "folder" else 3):
            raise ValueError("Unknown blend mode")
        layer["blend"] = blend
        rebuild = True
    elif op == "reorder":
        target = action["target"]
        layer = _layer(entry, target)
        into = action["into"]
        _reorder(entry, action["source"], target if into else layer["parent"], None if into else target)
        rebuild = True
    elif op == "move_out":
        key = action["id"]
        parent = _layer(entry, key)["parent"]
        if parent:
            _reorder(entry, key, _layer(entry, parent)["parent"], parent)
        rebuild = True
    elif op == "remove_layer":
        key = action["id"]
        layer = _layer(entry, key)
        if _children(layers, key):
            raise ValueError("Move the contents out before removing a folder")
        if len(layers) == 1:
            raise ValueError("A texture set must retain at least one layer")
        del layers[str(key)]
        for i, sibling in enumerate(_children(layers, layer["parent"])):
            _layer(entry, sibling)["position"] = i
        if entry["layer"] == key:
            entry["layer"] = int(next(reversed(layers)))
        rebuild = True
    elif op in {"add_effect", "set_effect", "remove_effect"}:
        layer = _layer(entry, action["id"])
        effects = _effects(layer)
        if op == "add_effect":
            generator = action["generator"]
            if not 0 <= generator < len(EFFECTS) or len(effects) == 16:
                raise ValueError("Unknown mask effect or effect limit reached")
            effects.append({"generator": generator, "amount": 1.0})
        else:
            index = action["index"]
            if not 0 <= index < len(effects):
                raise ReferenceError("The mask effect no longer exists")
            if op == "set_effect":
                amount = action["amount"]
                if not isfinite(amount) or not 0 <= amount <= 1:
                    raise ValueError("A mask effect amount must be between zero and one")
                effects[index]["amount"] = amount
            else:
                effects.pop(index)
        layer["effects"] = {str(i): effect for i, effect in enumerate(effects)}
        _decal_layer(entry, layer, created)
        rebuild = True
    elif op == "bake":
        _bake(context, obj, entry, action["map"], created)
        for layer in layers.values():
            if layer["effects"]:
                _decal_layer(entry, layer, created)
        rebuild = True
    elif op == "recipe":
        _fill_recipe(state, entry, action["recipe"], action.get("seed", 17), created)
        rebuild = True
    elif op == "selection":
        _select(entry, action["contours"], created)
    elif op == "clear_selection":
        entry.pop("selection", None)
    elif op == "brush_map":
        rebuild = _apply_brush_map(state, entry, action["kind"], action["image"], created)
    else:
        raise ValueError(f"Unsupported paint studio command: {op}")
    return entry, rebuild, op == "select_set"


def _select(entry, contours, created):
    import _alloy

    if not contours or sum(map(len, contours)) > 65536:
        raise ValueError("The selection is empty or exceeds the UV point limit")
    parsed = [[tuple(point) for point in contour] for contour in contours]
    image = _new_image(entry, "Selection", True, created)
    size = entry["size"]
    for tile in entry["tiles"]:
        _alloy.paint_stage_tile(image, tile, _alloy.paint_select((tile, size, size), parsed))
    _pack(image)
    image[OUTPUT] = True
    entry["selection"] = image


def _apply_brush_map(state, entry, kind, name, created):
    import _alloy

    data = bpy.data.images.get(name)
    if (data is None or not data.get("alloy_paint_asset") or kind not in {"alpha", "gradient"} or
            data.size[0] != 64 or data.size[1] != 64):
        raise ValueError("Choose a local Alloy alpha or gradient from the Asset Shelf")
    stencil = kind == "alpha"
    image = _new_image(entry, data.name, stencil, created)
    size = entry["size"]
    swatch = array("f", [0.0]) * (64 * 64 * 4)
    data.pixels.foreach_get(swatch)
    coords = [min(63, (64 * i) // size) for i in range(size)]
    row = ((swatch[(64 * y + x) * 4],) * 3 + (1.0,) for y in coords for x in coords)
    pixels = array("f", (v for color in row for v in color)).tobytes()
    for tile in entry["tiles"]:
        _alloy.paint_stage_tile(image, tile, pixels)
    _pack(image)
    image[OUTPUT] = True
    if stencil:
        entry["stencil"] = image
        return False
    layer = _create_layer(state, entry, "fill", name=data.name)
    layer["channels"] = {"base_color": image}
    return True


def gesture_target(context, request):
    obj, material, state, _ = _check_command(context, request)
    entry = state["sets"].get(str(state["active"]))
    if not entry or entry.get("mesh") != obj.data or entry["uv"] not in obj.data.uv_layers:
        raise ValueError("Select a texture set for the active mesh")
    return obj, material, entry


def paint_path(context, request, points, *, stencil=False):
    import _alloy

    _, _, entry = gesture_target(context, request)
    channel = entry["channel"]
    key = CHANNELS[channel]
    layer = _layer(entry, entry["layer"])
    image = layer["channels"].get(key)
    if layer["kind"] != "paint" or not isinstance(image, bpy.types.Image):
        raise ValueError("Select a Paint layer and channel")
    stencil_image = entry.get("stencil") if stencil else None
    if stencil and stencil_image is None:
        raise ValueError("Choose an alpha from the Texture Paint Asset Shelf to use as the stencil")
    paint = context.tool_settings.image_paint
    brush = paint.brush
    if brush is None:
        raise ValueError("Select a texture paint brush")
    unified = paint.unified_paint_settings
    color = (unified if unified.use_unified_color else brush).color
    color = tuple((v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for v in color) \
        if channel == 0 else tuple(color)
    radius = (unified if unified.use_unified_size else brush).size
    strength = (unified if unified.use_unified_strength else brush).strength
    settings = (min(1024.0, max(0.5, radius)), float(brush.hardness), min(1.0, strength * brush.flow),
                min(1.0, max(0.01, brush.spacing / 100.0)))
    targets = [(image, tile, channel, (*color, 1.0)) for tile in entry["tiles"]]
    if stencil_image is not None:
        targets = [(*target, stencil_image) for target in targets]
    return _alloy.paint_stroke(targets, points, settings)


def live_update(context, source_uid, tile, rect):
    import _alloy

    obj, material = active_material(context)
    if material is None:
        return
    _alloy.validate_snapshot(_alloy.snapshot(material), True)
    state = _state(material)
    entry = state["sets"].get(str(state["active"]))
    if entry and entry.get("mesh") == obj.data and tile in entry["tiles"]:
        _compose(entry, entry["outputs"], _alloy.paint_compose_live,
                 tile=tile, rect=rect, source_uid=source_uid)


@bpy.app.handlers.persistent
def pack_edited_tiles(_filepath):
    for image in bpy.data.images:
        if (image.is_dirty and image.library is None and image.users and
                (image.get(LIVE) or image.get(OUTPUT))):
            _pack(image)


def import_spp(_filepath):
    raise ValueError("Substance Painter .spp projects are not readable here; export individual PBR and mask maps")
