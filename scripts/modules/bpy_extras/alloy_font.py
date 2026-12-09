# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Verified local font assignments to native text datablocks and Sequencer titles."""

import json
import os

import bpy

_FONT_SLOTS = {'font', 'font_bold', 'font_italic', 'font_bold_italic'}


def assign(target, manifest_path, root, family, style, *, slot='font'):
    """Pack the verified face and assign it through RNA. Call from an undoable operator."""
    import _alloy

    if isinstance(target, bpy.types.TextCurve) and slot in _FONT_SLOTS:
        owner, text = target, target.body
    elif isinstance(target, bpy.types.TextStrip) and slot == 'font':
        owner, text = target.id_data, target.text
    else:
        raise TypeError("Expected a Blender text curve or Text strip and valid font slot")
    if owner.library or owner.override_library:
        raise ValueError("Alloy font assignments require local text datablocks")
    with open(manifest_path, "rb") as source:
        payload = source.read(256 * 1024 + 1)
    font, metadata = _alloy.font_resolve(payload, os.path.abspath(root), family, style, text)
    try:
        font["alloy_font_catalog"] = json.loads(metadata)
        setattr(target, slot, font)
    except (TypeError, ValueError, RuntimeError, ReferenceError):
        if font.users == 0:
            bpy.data.fonts.remove(font)
        raise
    return font
