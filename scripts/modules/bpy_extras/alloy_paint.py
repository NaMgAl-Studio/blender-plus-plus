# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Opt-in PBR texture sets on Blender materials and tiled Image datablocks."""

from math import isfinite

import bpy

_KEY = "alloy_pbr_layers"
CHANNELS = ("base_color", "metallic", "roughness", "normal", "height", "emission", "opacity")
BLENDS = ("over", "multiply", "screen", "add")


def new_image(name, size, tiles, *, data=False):
    """Allocate transparent float UDIMs. Use data=True for scalar, normal, and mask images."""
    import _alloy

    width, height = size
    tiles = sorted(set(tiles))
    if not tiles or any(type(number) is not int or not 1001 <= number <= 2000 for number in tiles):
        raise ValueError("Expected Blender UDIM numbers between 1001 and 2000")
    if (type(width) is not int or type(height) is not int or not 1 <= width <= 8192 or
            not 1 <= height <= 8192 or width * height * len(tiles) > 8 * 1024 * 1024):
        raise ValueError("Requested generated UDIMs exceed the allocation limit")
    image = bpy.data.images.new(name, width, height, alpha=True, float_buffer=True,
                                tiled=True, is_data=data)
    try:
        image.tiles[0].generated_color = (0.0, 0.0, 0.0, 0.0)
        image.tiles[0].number = tiles[0]
        for number in tiles[1:]:
            _alloy.paint_add_tile(image, number, width, height)
    except (RuntimeError, ValueError):
        bpy.data.images.remove(image)
        raise
    return image


def set_layers(material, mesh, uv_map, outputs, layers):
    """Save bottom-to-top layers on a material using native ID references.

    Each layer has a `channels` mapping of names to fill RGBA tuples or tiled images,
    optional Non-Color `mask` image, `opacity` and `blend`. Invoke from an undoable
    host operator when replacing an existing texture set.
    """
    import _alloy

    if not isinstance(material, bpy.types.Material) or not isinstance(mesh, bpy.types.Mesh):
        raise TypeError("Expected a Blender Material and Mesh")
    _alloy.validate_snapshot(_alloy.snapshot(material), True)
    if uv_map not in mesh.uv_layers:
        raise ValueError("The source mesh does not contain the requested UV map")
    if (not outputs or any(channel not in CHANNELS for channel in outputs) or
            not all(isinstance(image, bpy.types.Image) and image.source == 'TILED'
                    for image in outputs.values())):
        raise ValueError("Expected tiled Blender images for supported PBR output channels")
    if not 1 <= len(layers) <= 32:
        raise ValueError("A texture set requires 1 to 32 layers")
    normalized = {}
    for index, layer in enumerate(layers):
        opacity = float(layer.get("opacity", 1.0))
        blend = layer.get("blend", "over")
        if not 0.0 <= opacity <= 1.0 or blend not in BLENDS:
            raise ValueError("Invalid layer opacity or blend mode")
        channels = {}
        for channel, source in layer["channels"].items():
            if channel not in outputs:
                raise ValueError(f"No output configured for {channel!r}")
            if isinstance(source, bpy.types.Image):
                if source.source != 'TILED':
                    raise ValueError("A paint layer image must be tiled")
                channels[channel] = source
            else:
                fill = [float(value) for value in source]
                if (len(fill) != 4 or not 0.0 <= fill[3] <= 1.0 or
                        any(not isfinite(c) or abs(c) > 65504 for c in fill)):
                    raise ValueError("Expected a finite RGBA fill with unit alpha")
                channels[channel] = fill
        if not channels:
            raise ValueError("A layer must have at least one PBR channel")
        entry = {"channels": channels, "opacity": opacity, "blend": blend}
        mask = layer.get("mask")
        if mask is not None:
            if not isinstance(mask, bpy.types.Image) or mask.source != 'TILED':
                raise ValueError("A mask must be a tiled Non-Color Blender image")
            entry["mask"] = mask
        normalized[str(index)] = entry
    material[_KEY] = {"mesh": mesh, "uv_map": uv_map, "outputs": dict(outputs), "layers": normalized}


def compose_region(material, tile, rect):
    """Rebuild one dirty rectangle on every authored channel in one image undo step."""
    import _alloy

    _alloy.validate_snapshot(_alloy.snapshot(material), True)
    texture_set = material[_KEY]
    mesh = texture_set["mesh"]
    if not mesh or texture_set["uv_map"] not in mesh.uv_layers:
        raise ValueError("The texture set's source mesh or UV map is missing")
    targets = []
    for channel, image in texture_set["outputs"].items():
        stack = []
        layers = texture_set["layers"]
        for i in range(len(layers)):
            layer = layers[str(i)]
            if channel not in layer["channels"]:
                continue
            source = layer["channels"][channel]
            if not isinstance(source, bpy.types.Image):
                source = tuple(source)
            stack.append((source, layer.get("mask"), layer["opacity"], BLENDS.index(layer["blend"])))
        if stack:
            targets.append((image, tile, CHANNELS.index(channel), rect, stack))
    return _alloy.paint_compose(targets)


def bind_outputs(material, *, node_name=""):
    """Bind the saved paint outputs using the same undoable shader edit as a cooked material."""
    from .alloy_material import bind

    texture_set = material.get(_KEY)
    if not texture_set or texture_set.get("mesh") is None:
        raise ValueError("The active material has no Alloy paint texture set")
    return bind(
        material, texture_set["mesh"], texture_set["uv_map"],
        texture_set["outputs"], node_name=node_name,
    )
