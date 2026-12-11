# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

import bpy
from bpy.props import StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper

from .space_alloy_studio import _alloy, start_studio_sync

if _alloy is not None:
    from bpy_extras import alloy_finishing, alloy_font


@dataclass(frozen=True)
class Catalog:
    label: str
    serial: str
    root: str
    manifest: str

    @classmethod
    def open(cls, path, root):
        path = Path(path).resolve(strict=True)
        if not path.is_file():
            raise ValueError("Select a regular font catalog manifest.")
        root = Path(root).resolve(strict=True) if root else path.parent
        if not root.is_dir():
            raise ValueError("Select a valid catalog root directory.")
        with path.open("rb") as source:
            data = source.read(256 * 1024 + 1)
        if not data or len(data) > 256 * 1024:
            raise ValueError("Font catalog manifest must be between 1 byte and 256 KiB.")
        serial = sha256(str(root).encode("utf-8") + b"\0" + data).hexdigest()
        return cls(path.name, serial, str(root), data.decode("utf-8"))

    def contains(self, family, style, digest):
        for line in self.manifest.splitlines():
            fields = [value.strip() for value in line.strip().split(" | ")]
            if len(fields) == 8 and not fields[0].startswith("#") and tuple(fields[:2]) == (family, style):
                return fields[6] == digest
        return False


_catalog = None


def target(context):
    if context.area is None:
        return None
    if context.area.type == 'PROPERTIES' and context.space_data.context == 'DATA':
        curve = getattr(context, "curve", None)
        return curve if isinstance(curve, bpy.types.TextCurve) else None
    if (context.area.type == 'SEQUENCE_EDITOR' or
            (context.area.type == 'PROPERTIES' and context.space_data.context == 'STRIP')):
        strip = getattr(context, "active_strip", None)
        return strip if isinstance(strip, bpy.types.TextStrip) else None
    return None


def _owner_state(item):
    if isinstance(item, bpy.types.TextCurve):
        return item, item.body
    return item.id_data, item.text


def _item_revision(item):
    owner, text = _owner_state(item)
    return alloy_finishing.revision((owner.session_uid, item.as_pointer(), text,
                                   item.font.session_uid if item.font else None,
                                   _catalog.serial if _catalog else None))


def model(context, message):
    item = target(context)
    handle, revision, label = (0, 0, 0), "", "Select native text to assign a face."
    if item is not None:
        owner, _text = _owner_state(item)
        label = item.name
        if owner.library or owner.override_library:
            message = message or "Assignment requires local text."
        elif isinstance(item, bpy.types.TextStrip) and _strip_locked(item):
            message = message or "The Text strip or its channel is locked."
        else:
            handle, revision = _alloy.snapshot(owner), _item_revision(item)
    return dict(target=handle, revision=revision, label=label, message=message,
                catalog=None if _catalog is None else vars(_catalog))


def _strip_locked(item):
    from bpy_extras.alloy_vse import _channel_locks
    editor = item.id_data.sequence_editor
    stack = editor.meta_stack
    return item.lock or item.channel in _channel_locks(stack[-1] if stack else editor)


def draw_font_picker(layout, context):
    if _alloy is None or target(context) is None:
        return
    state = _alloy.studio_region_state(True)
    if state is None:
        layout.operator("font.alloy_assign_catalog_face", text="Assign Verified Font", icon='FONT_DATA')
    else:
        layout.operator("font.alloy_specimen_toggle", text="Font Specimens", icon='FONT_DATA', depress=state)


class FONT_OT_alloy_specimen_toggle(Operator):
    bl_idname = "font.alloy_specimen_toggle"
    bl_label = "Toggle Font Specimens"
    bl_description = "Browse verified font faces without replacing the native font properties"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return _alloy is not None and target(context) is not None and _alloy.studio_region_state(True) is not None

    def execute(self, _context):
        show = not _alloy.studio_region_state(True)
        try:
            _alloy.studio_region_set(show, True)
            if show:
                start_studio_sync()
        except RuntimeError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class FONT_OT_alloy_catalog_open(Operator, ImportHelper):
    bl_idname = "font.alloy_catalog_open"
    bl_label = "Open Local Font Catalog"
    bl_description = "Choose a manifest with file hashes and individual font licenses"
    bl_options = {'INTERNAL'}

    filter_glob: StringProperty(default="*.txt", options={'HIDDEN'})
    font_root: StringProperty(
        name="Catalog Root", subtype='DIR_PATH',
        description="Defaults to the manifest directory; set this to the checkout root for Craft Fonts",
    )

    @classmethod
    def poll(cls, _context):
        return _alloy is not None and _alloy.studio_region_state(True) is True

    def draw(self, _context):
        self.layout.prop(self, "font_root")

    def execute(self, context):
        global _catalog
        try:
            path = bpy.path.abspath(self.filepath)
            root = bpy.path.abspath(self.font_root) if self.font_root else ""
            _catalog = Catalog.open(path, root)
            if context.area:
                context.area.tag_redraw()
        except (OSError, ValueError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class FONT_OT_alloy_specimen_assign(Operator):
    bl_idname = "font.alloy_specimen_assign"
    bl_label = "Assign Font Specimen"
    bl_options = {'INTERNAL', 'UNDO'}

    command: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _alloy is not None and target(context) is not None

    def execute(self, context):
        try:
            envelope = json.loads(self.command)
            item = target(context)
            owner, _text = _owner_state(item)
            alloy_finishing.validate_handle(envelope["target"], owner, edit=True)
            if envelope["revision"] != _item_revision(item):
                raise ReferenceError("The font target or catalog changed; select the face again.")
            action = envelope["action"]
            family, style, digest = action["family"], action["style"], action["sha256"]
            if action["type"] != "assign" or _catalog is None or not _catalog.contains(family, style, digest):
                raise ValueError("The selected verified face is not in the open catalog.")
            if isinstance(item, bpy.types.TextStrip) and _strip_locked(item):
                raise PermissionError("The Text strip or its channel is locked.")
            alloy_font.assign_payload(item, _catalog.manifest.encode("utf-8"), _catalog.root, family, style)
        except alloy_finishing.ERRORS as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


def sync_command(command):
    kind = json.loads(command)["action"]["type"]
    if kind == "open_catalog":
        bpy.ops.font.alloy_catalog_open('INVOKE_DEFAULT')
    elif kind == "close":
        _alloy.studio_region_set(False, True)
    elif kind == "assign":
        if bpy.ops.font.alloy_specimen_assign('EXEC_DEFAULT', True, command=command) != {'FINISHED'}:
            raise RuntimeError("The font assignment was not applied.")
    else:
        raise ValueError("Unknown Font Specimens command.")


classes = (FONT_OT_alloy_specimen_toggle, FONT_OT_alloy_catalog_open,
           FONT_OT_alloy_specimen_assign) if _alloy is not None else ()
