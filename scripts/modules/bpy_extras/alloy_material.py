# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Cook texture packages into native Blender images and bind paint or cooked PBR sets."""

import json
from os.path import splitext

import bpy

from . import alloy_paint

_MANAGED = "alloy_texture_binding"
_FORMATS = {".json": 0, ".sbs": 1, ".mcmat": 2}
_COLOR = {'base_color', 'emission'}
_CHANNELS = dict(zip(
    ("basecolor", "metallic", "roughness", "normal", "height", "emission", "opacity", "orm", "ambientocclusion"),
    (*alloy_paint.CHANNELS, "orm", "ambient_occlusion"),
))
_CHANNELS.update({"diffuse": "base_color", "emissive": "emission", "alpha": "opacity", "ao": "ambient_occlusion",
                  "displacement": "displacement"})


def _socket(sockets, identifier):
    for socket in sockets:
        if socket.identifier == identifier:
            return socket
    raise ValueError(f"The shader has no socket with identifier '{identifier}'")


def _target(material, mesh, uv_map, node_name):
    import _alloy

    _alloy.validate_snapshot(_alloy.snapshot(material), True)
    if uv_map not in mesh.uv_layers:
        raise ValueError("The mesh does not have the requested UV map")
    tree = material.node_tree
    if tree is None:
        raise ValueError("Enable the material's shader nodes before binding textures")
    nodes = tree.nodes
    node = nodes.get(node_name) if node_name else nodes.active
    if node and node.type == 'BSDF_PRINCIPLED':
        return tree, node
    principled = [node for node in nodes if node.type == 'BSDF_PRINCIPLED']
    if not node_name and len(principled) == 1:
        return tree, principled[0]
    raise ValueError("Select a Principled BSDF to bind the textures")


def _managed(node):
    return node.type == 'GROUP' and node.get(_MANAGED) == 1 and node.node_tree and node.node_tree.get(_MANAGED) == 1


def _remove_node(tree, node):
    group = node.node_tree
    tree.nodes.remove(node)
    if group.users == 0 and group.library is None:
        bpy.data.node_groups.remove(group)


def _populate(group, uv_map, images, use_ao, use_displacement):
    uv = group.nodes.new('ShaderNodeUVMap')
    uv.uv_map = uv_map
    uv.location = (-650, 0)
    end = group.nodes.new('NodeGroupOutput')
    end.location = (350, 0)
    sources = {}
    for index, (channel, image) in enumerate(images.items()):
        tex = group.nodes.new('ShaderNodeTexImage')
        tex.label = channel.replace('_', ' ').title()
        tex.image = image
        tex.location = (-425, -220 * index)
        group.links.new(_socket(uv.outputs, 'UV'), _socket(tex.inputs, 'Vector'))
        sources[channel] = _socket(tex.outputs, 'Color')

    if "orm" in sources:
        split = group.nodes.new('ShaderNodeSeparateColor')
        split.mode = 'RGB'
        group.links.new(sources.pop("orm"), _socket(split.inputs, 'Color'))
        sources.update({
            "ambient_occlusion": _socket(split.outputs, 'Red'),
            "roughness": _socket(split.outputs, 'Green'),
            "metallic": _socket(split.outputs, 'Blue'),
        })
    if use_ao and "ambient_occlusion" in sources:
        if "base_color" not in sources:
            raise ValueError("Applying ambient occlusion requires base color")
        multiply = group.nodes.new('ShaderNodeMixRGB')
        multiply.blend_type = 'MULTIPLY'
        _socket(multiply.inputs, 'Fac').default_value = 1.0
        group.links.new(sources["base_color"], _socket(multiply.inputs, 'Color1'))
        group.links.new(sources["ambient_occlusion"], _socket(multiply.inputs, 'Color2'))
        sources["base_color"] = _socket(multiply.outputs, 'Color')

    normal = None
    if "normal" in sources:
        decode = group.nodes.new('ShaderNodeNormalMap')
        decode.uv_map = uv_map
        group.links.new(sources["normal"], _socket(decode.inputs, 'Color'))
        normal = _socket(decode.outputs, 'Normal')
    if "height" in sources:
        bump = group.nodes.new('ShaderNodeBump')
        group.links.new(sources["height"], _socket(bump.inputs, 'Height'))
        if normal is not None:
            group.links.new(normal, _socket(bump.inputs, 'Normal'))
        normal = _socket(bump.outputs, 'Normal')

    identifiers = {}

    def add(name, type_, source, default=None):
        item = group.interface.new_socket(name=name, in_out='OUTPUT', socket_type=type_)
        socket = _socket(end.inputs, item.identifier)
        if source is not None:
            group.links.new(source, socket)
        else:
            socket.default_value = default
        identifiers[name] = item.identifier

    for channel, name, type_ in (
        ("base_color", 'Base Color', 'NodeSocketColor'),
        ("metallic", 'Metallic', 'NodeSocketFloat'),
        ("roughness", 'Roughness', 'NodeSocketFloat'),
        ("emission", 'Emission Color', 'NodeSocketColor'),
        ("opacity", 'Alpha', 'NodeSocketFloat'),
    ):
        if channel in sources:
            add(name, type_, sources[channel])
    if normal is not None:
        add('Normal', 'NodeSocketVector', normal)
    if "emission" in sources:
        add('Emission Strength', 'NodeSocketFloat', None, default=1.0)
    if use_displacement and "displacement" in sources:
        displacement = group.nodes.new('ShaderNodeDisplacement')
        group.links.new(sources["displacement"], _socket(displacement.inputs, 'Height'))
        add('Displacement', 'NodeSocketVector', _socket(displacement.outputs, 'Displacement'))
    return identifiers


def bind(material, mesh, uv_map, images, *, node_name="", use_ao=False, use_displacement=False):
    """Install a managed PBR group, preserving links from other nodes.

    Call from an UNDO operator. Returns the new node and the identifiers of protected inputs.
    """
    tree, shader = _target(material, mesh, uv_map, node_name)
    if (not images or set(images) - set(_CHANNELS.values()) or
            ("orm" in images and {"roughness", "metallic", "ambient_occlusion"} & images.keys())):
        raise ValueError("Invalid or overlapping PBR texture roles")
    for name, image in images.items():
        if not isinstance(image, bpy.types.Image) or image.colorspace_settings.is_data == (name in _COLOR):
            raise ValueError(f"Incorrect image color role for '{name}'")
    group = bpy.data.node_groups.new("Alloy PBR Textures", 'ShaderNodeTree')
    group[_MANAGED] = 1
    node = None
    old_links = []
    try:
        sockets = _populate(group, uv_map, images, use_ao, use_displacement)
        skipped = []
        edits = []
        for name, source in sockets.items():
            if name == "Displacement":
                output = tree.get_output_node('ALL')
                if output is None:
                    raise ValueError("An active Material Output is required for displacement")
                target = _socket(output.inputs, name)
            else:
                target = _socket(shader.inputs, name)
            previous = next(iter(target.links), None)
            if name == "Emission Strength" and previous is None and target.default_value != 0.0:
                continue
            if previous is None or _managed(previous.from_node):
                edits.append((target, source, previous))
            else:
                skipped.append(name)
        if "Emission Color" in skipped:
            edits = [edit for edit in edits if edit[0].identifier != "Emission Strength"]
        if not edits:
            raise ValueError("No available Principled inputs for these textures")
        node = tree.nodes.new('ShaderNodeGroup')
        node.node_tree = group
        node[_MANAGED] = 1
        node.location = (shader.location.x - 240, shader.location.y)
        for target, source, previous in edits:
            if previous is not None:
                old_links.append((previous.from_socket, target))
            tree.links.new(_socket(node.outputs, source), target)
    except (KeyboardInterrupt, ValueError, RuntimeError):
        if node is not None:
            tree.nodes.remove(node)
            for source, target in old_links:
                if not target.is_linked:
                    tree.links.new(source, target)
        bpy.data.node_groups.remove(group)
        raise

    for old in {source.node for source, _ in old_links}:
        if not any(socket.is_linked for socket in old.outputs):
            _remove_node(tree, old)
    return node, tuple(skipped)


def remove(material, node):
    """Remove one selected Alloy binding from the material, without deleting user images."""
    import _alloy

    _alloy.validate_snapshot(_alloy.snapshot(material), True)
    if node.id_data != material.node_tree or not _managed(node):
        raise ValueError("Select an Alloy PBR binding to remove")
    _remove_node(material.node_tree, node)


def cook_and_bind(material, mesh, uv_map, path, size, tiles, *,
                  frame=1, parameters=None, inputs=None, node_name="", use_ao=False):
    """Stage a portable material. No material links change until every selected tile is packed."""
    import _alloy

    _target(material, mesh, uv_map, node_name)
    format_ = _FORMATS.get(splitext(path)[1].lower())
    if format_ is None:
        raise ValueError("Expected an Alloy JSON, SBS or MCMAT package")
    with open(path, "rb") as source:
        cooker = _alloy.material_open(format_, source.read(1024 * 1024 + 1))
    outputs = {}
    unmapped = []
    for identifier in json.loads(_alloy.material_outputs(cooker)):
        name = _CHANNELS.get(identifier.replace("_", "").casefold())
        if name is None:
            unmapped.append(identifier)
        elif name in outputs:
            raise ValueError(f"Multiple material outputs map to '{name}'")
        else:
            outputs[name] = identifier
    if not outputs:
        raise ValueError("The material has no recognized PBR outputs")
    width, height = size
    tiles = sorted(set(tiles))
    if (not tiles or len(tiles) > 16 or not 1 <= width <= 8192 or not 1 <= height <= 8192 or
            any(type(tile) is not int or not 1001 <= tile <= 2000 for tile in tiles) or
            width * height > 1024 * 1024 or width * height * len(tiles) * len(outputs) > 4 * 1024 * 1024):
        raise ValueError("The requested material outputs exceed the UDIM pixel limit")
    inputs = inputs or {}
    if len(inputs) > 16:
        raise ValueError("Too many material image inputs")
    values = json.dumps(parameters or {}, allow_nan=False).encode("utf-8")
    images = {}
    try:
        for tile in tiles:
            provided = []
            budget = 3 * 1024 * 1024
            for name, image in inputs.items():
                w, h, data = _alloy.paint_tile_info(image, tile)
                budget -= w * h
                if w * h > 1024 * 1024 or budget < 0:
                    raise ValueError("Material inputs exceed the source pixel limit")
                provided.append((name, _alloy.paint_pixels(image, tile, (0, 0, w, h)), w, h, data))
            for channel, output in outputs.items():
                data = channel not in _COLOR
                pixels = _alloy.material_cook(cooker, output, values, (width, height, tile, frame, data), provided)
                if channel not in images:
                    image = alloy_paint.new_image(f"{material.name} {channel}", size, tiles, data=data)
                    images[channel] = image
                    image.filepath_raw = f"//alloy-{channel}.<UDIM>.exr"
                _alloy.paint_stage_tile(images[channel], tile, pixels)
        for image in images.values():
            image.pack()
            if len(image.packed_files) != len(tiles):
                raise RuntimeError("Could not pack every cooked material tile")
        return bind(material, mesh, uv_map, images, node_name=node_name, use_ao=use_ao), tuple(unmapped)
    except (KeyboardInterrupt, OSError, RuntimeError, ValueError, TypeError):
        for image in images.values():
            if image.users == 0:
                bpy.data.images.remove(image)
        raise
