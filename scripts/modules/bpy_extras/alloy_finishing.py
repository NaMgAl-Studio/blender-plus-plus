# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Native F-Curve, caption and role-bus adapters for the hosted finishing panels."""

from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
from time import monotonic
from uuid import uuid4

import bpy
import _alloy

from .alloy_vse import _MAX_CHANNEL, _MAX_FRAME, _channel_locks, _parts, _period, _write_file

ERRORS = (KeyError, TypeError, ValueError, RuntimeError, ReferenceError, OSError, OverflowError)
ROLES = ("Dialogue", "Foley", "SFX", "Score", "Ambience")
_CAPTION_LIMIT = 4096
_CAPTION_TEXT_BYTES = 4096
_PAGE_SIZE = 24


def revision(value):
    return sha256(repr(value).encode("utf-8")).hexdigest()


def editor_scene(context):
    if context.area and context.area.type == 'SEQUENCE_EDITOR':
        return context.sequencer_scene or context.scene
    return context.scene


def validate_handle(value, owner, *, edit=False):
    handle = tuple(value)
    _alloy.validate_snapshot(handle, edit)
    if handle != _alloy.snapshot(owner):
        raise ReferenceError("The active datablock changed; retry the studio command.")


def curve_model(context, message=""):
    scene = context.scene
    result = dict(scene=_alloy.snapshot(scene), owner=(0, 0, 0), identity="", revision="",
                  label="", message=message, fps=float(1 / _period(scene)), keys=[])
    curve = _alloy.studio_active_curve()
    if curve is None:
        return result
    owner = curve.id_data
    if not isinstance(owner, bpy.types.Action) or owner.library or owner.override_library:
        result["message"] = message or "Select a local action F-Curve."
        return result
    result["owner"] = _alloy.snapshot(owner)
    result["identity"] = revision((owner.session_uid, curve.as_pointer()))
    result["label"] = f"{curve.data_path}[{curve.array_index}]"
    points = curve.keyframe_points
    if not 2 <= len(points) <= 256:
        result["message"] = message or "Choose a curve with 2 to 256 editable keyframes."
        return result
    if any(a.co.x >= b.co.x for a, b in zip(points, list(points)[1:])):
        result["message"] = message or "Curve keys must have unique, ascending frame times."
        return result
    states = [(tuple(k.co), tuple(k.handle_left), tuple(k.handle_right),
               k.interpolation, k.handle_left_type, k.handle_right_type) for k in points]
    if any(not math.isfinite(x) or abs(x) > 1e12 for state in states for point in state[:3] for x in point):
        result["message"] = message or "Curve contains coordinates outside the studio range."
        return result
    warning = ""
    if len(curve.modifiers):
        warning = "Showing the underlying keyframes before F-Curve modifiers."
    if any(state[3] not in {'BEZIER', 'LINEAR', 'CONSTANT'} for state in states[:-1]):
        warning = "Other easing modes are omitted from the spline preview."
    result["message"] = message or warning
    result["revision"] = revision((result["identity"], states))
    for co, left, right, mode, *_ in states:
        result["keys"].append(dict(point=co, left=left, right=right,
                                   kind=mode.lower() if mode in {'BEZIER', 'LINEAR', 'CONSTANT'} else "other"))
    return result


def edit_curve(context, envelope):
    validate_handle(envelope["scene"], context.scene)
    curve = _alloy.studio_active_curve()
    if curve is None:
        raise ReferenceError("The active F-Curve is no longer editable.")
    validate_handle(envelope["owner"], curve.id_data, edit=True)
    model = curve_model(context)
    action = envelope["action"]
    if not model["keys"] or model["revision"] != envelope["revision"]:
        raise ReferenceError("The F-Curve changed; retry the handle edit.")
    index, side = action["index"], action["side"]
    points = curve.keyframe_points
    if (action["type"] != "handle" or type(index) is not int or
            not 0 <= index < len(points) or side not in {"left", "right"}):
        raise ValueError("Invalid curve handle selection.")
    neighbor = index - 1 if side == "left" else index + 1
    if not 0 <= neighbor < len(points) or points[min(index, neighbor)].interpolation != 'BEZIER':
        raise ValueError("Only handles on Bezier segments are editable.")
    key = points[index]
    x, y = action["point"]
    dx = points[neighbor].co.x - key.co.x
    if not (math.isfinite(x) and math.isfinite(y) and abs(y) <= 1e12 and
            0 < (x - key.co.x) / dx <= 1.000001):
        raise ValueError("Keep the handle between its keyframe and the adjacent keyframe.")
    x = min(max(x, min(key.co.x, points[neighbor].co.x)), max(key.co.x, points[neighbor].co.x))
    setattr(key, f"handle_{side}_type", 'FREE')
    setattr(key, f"handle_{side}", (x, y))
    curve.update()
    curve.id_data.update_tag()


def _cues(scene):
    if scene.sequence_editor is None:
        return []
    return [strip for strip in scene.sequence_editor.strips if strip.type == 'TEXT']


def _caption_revision(scene):
    editor = scene.sequence_editor
    if not editor:
        return revision(None)
    return revision((bool(editor.meta_stack), sorted(_channel_locks(editor)), [
        (strip.name, strip.channel, strip.frame_final_start, strip.frame_final_end, strip.lock,
         strip.mute, strip.text if strip.type == 'TEXT' else None) for strip in editor.strips
    ]))


def _bounded_cue_text(text):
    return (isinstance(text, str) and len(text.encode("utf-8")) <= _CAPTION_TEXT_BYTES and
            all(ord(c) >= 32 or c in "\t\n" for c in text))


def _write_cue(scene, name, text, start, end):
    editor = scene.sequence_editor
    if editor and editor.meta_stack:
        raise ValueError("Leave the meta strip to edit top-level captions.")
    if type(start) is not int or type(end) is not int or not -_MAX_FRAME <= start < end <= _MAX_FRAME:
        raise ValueError("Choose a valid start and exclusive end frame.")
    if not _bounded_cue_text(text) or not text.strip():
        raise ValueError("Enter nonempty caption text up to 4096 UTF-8 bytes.")
    locked = _channel_locks(editor) if editor else set()
    strips = editor.strips if editor else ()
    if name is not None:
        strip = editor.strips.get(name) if editor and isinstance(name, str) else None
        if strip is None or strip.type != 'TEXT':
            raise ReferenceError("The selected caption no longer exists.")
        if strip.lock or strip.channel in locked:
            raise PermissionError("The caption or its channel is locked.")
        _alloy.vse_resize_caption(strip, start, end)
        strip.text = text
        return strip

    occupied = {strip.channel for strip in strips if strip.frame_final_start < end and strip.frame_final_end > start}
    preferred = sorted({strip.channel for strip in strips if strip.type == 'TEXT'})
    channel = next((ch for ch in [*preferred, *range(1, _MAX_CHANNEL + 1)] if ch not in locked | occupied), None)
    if channel is None:
        raise ValueError("No available Sequencer channel for this cue range.")
    editor = editor or scene.sequence_editor_create()
    strip = editor.strips.new_effect("Caption", 'TEXT', channel=channel, frame_start=start, length=end - start)
    strip.text = text
    return strip


def edit_caption(context, envelope):
    scene = editor_scene(context)
    validate_handle(envelope["scene"], scene, edit=True)
    if envelope["revision"] != _caption_revision(scene):
        raise ReferenceError("The timeline changed; reopen the caption before applying it.")
    action = envelope["action"]
    if action["type"] != "save":
        raise ValueError("Unknown caption edit.")
    _write_cue(scene, action["name"], action["text"], action["start"], action["end"])


def export_captions(scene, filepath, format_index):
    period = _period(scene)
    editor = scene.sequence_editor
    if not editor:
        raise ValueError("The scene has no Sequencer timeline.")
    muted = {channel.number for channel in editor.channels if channel.mute}
    cues = []
    for strip in _cues(scene):
        start, end = strip.frame_final_start - scene.frame_start, strip.frame_final_end - scene.frame_start
        if strip.mute or strip.channel in muted or end <= 0 or not strip.text.strip():
            continue
        cues.append(dict(start=_parts(max(0, start) * period), end=_parts(end * period), text=strip.text))
        if len(cues) > _CAPTION_LIMIT:
            raise ValueError("Export up to 4096 unmuted top-level text strips.")
    payload = _alloy.vse_captions(format_index, json.dumps(cues, ensure_ascii=False).encode("utf-8"))
    _write_file(Path(filepath), payload, ".alloy-captions-")
    return len(cues)


@dataclass
class MeterState:
    job: object = None
    snapshot: tuple = ()
    revision: tuple = ()
    status: str = "Measure the audible Sequencer role buses in stereo."
    progress: float = None
    values: tuple = ()

    def start(self, scene):
        if self.job is not None:
            raise RuntimeError("A role measurement is already running.")
        self.job = _alloy.vse_meter_start(scene)
        self.snapshot = _alloy.snapshot(scene)
        self.revision = _meter_revision(scene)
        self.progress, self.values = 0.0, ()
        self.status = "Measuring Sequencer role buses..."

    def cancel(self):
        if self.job is not None:
            _alloy.vse_meter_cancel(self.job)
            self.job = None
        self.progress = None
        self.values = ()
        self.status = "Measurement canceled."

    def update(self, scene):
        if self.job is None and not self.values:
            return
        try:
            if self.revision != _meter_revision(scene):
                raise ReferenceError("Audio timeline changed; measure again.")
            validate_handle(self.snapshot, scene)
            if self.job is not None:
                status, self.progress, values = _alloy.vse_meter_poll(self.job)
                if status == "ready":
                    self.values = values
                    self.job = self.progress = None
                    self.status = "48 kHz stereo, post-strip. -- indicates no reading."
                elif status == "canceled":
                    self.cancel()
        except ERRORS as error:
            self.cancel()
            self.values = ()
            self.status = str(error)


def _meter_revision(scene):
    editor = scene.sequence_editor
    audio = () if editor is None else tuple(
        (strip.name, strip.frame_final_start, strip.frame_final_end, strip.channel,
         strip.alloy_audio_role, strip.mute, strip.volume, strip.pan,
         len(strip.retiming_keys), strip.sound.session_uid if strip.sound else 0)
        for strip in editor.strips_all if strip.type == 'SOUND'
    )
    muted = () if editor is None else tuple(channel.number for channel in editor.channels if channel.mute)
    return (scene.session_uid, scene.frame_start, scene.frame_end, _period(scene), muted, audio)


def inspector_model(context, meter, page, message):
    scene = editor_scene(context)
    meter.update(scene)
    editor = scene.sequence_editor
    locked = _channel_locks(editor) if editor else set()
    cues = sorted(_cues(scene), key=lambda strip: (strip.frame_final_start, strip.channel, strip.name))
    pages = max(1, (len(cues) + _PAGE_SIZE - 1) // _PAGE_SIZE)
    page = min(pages - 1, max(0, page))
    selection = cues[page * _PAGE_SIZE:(page + 1) * _PAGE_SIZE]
    rows = []
    for strip in selection:
        text = strip.text
        bounded = _bounded_cue_text(text)
        locked_cue = strip.lock or strip.channel in locked
        reason = ("Edit longer or control-character text in the native Strip properties." if not bounded else
                  "The caption or its channel is locked." if locked_cue else "")
        rows.append(dict(name=strip.name, text=text if bounded else "", start=strip.frame_final_start,
                         end=strip.frame_final_end, reason=reason))
    return dict(
        scene=_alloy.snapshot(scene), revision=_caption_revision(scene), message=message,
        bridge=bridge_status(scene), cue_page=page, cue_pages=pages,
        cues=rows,
        caption_editable=not scene.library and not scene.override_library and not (editor and editor.meta_stack),
        frame=scene.frame_current, new_duration=max(1, round(2 / _period(scene))),
        meters=[dict(role=role, lufs=values[0], dbtp=values[1])
                for role, values in zip(ROLES, meter.values or ((None, None),) * len(ROLES))],
        meter_status=meter.status, progress=meter.progress,
    )


@dataclass
class Bridge:
    client: object = None
    status: str = "Dori: Disconnected"
    writer: bool = False
    pending: tuple = None
    deadline: float = 0.0


_bridges = {}


def bridge_status(scene):
    bridge = _bridges.get(scene.session_uid)
    return bridge.status if bridge else "Dori: Disconnected"


def _notify_bridge():
    if not bpy.context.window_manager:
        return
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type in {'PROPERTIES', 'VIEW_3D', 'SEQUENCE_EDITOR'}:
                area.tag_redraw()


def _poll_bridges():
    scenes = {scene.session_uid: scene for scene in bpy.data.scenes}
    changed = False
    for uid, bridge in tuple(_bridges.items()):
        if not bridge.client:
            continue
        before = (bridge.status, bridge.pending)
        try:
            if uid not in scenes:
                raise ReferenceError("The connected scene was removed.")
            # Drain a bounded number of pending events per tick.
            for _ in range(16):
                event = _alloy.sync_poll(bridge.client)
                if event is None:
                    break
                kind, payload = event
                if kind == "disconnected":
                    raise ConnectionError("Dori peer disconnected.")
                if kind in {"writer", "reader"}:
                    bridge.writer = kind == "writer"
                    bridge.status = f"Dori: Connected ({kind})"
                    bridge.deadline = 0.0
                if kind == "message":
                    message = json.loads(payload)["message"]
                    if message["type"] == "playhead":
                        frame = message["payload"]["frame"]
                        subframe = message["payload"]["subframe"]
                        if type(frame) is int and abs(frame) <= _MAX_FRAME and 0 <= subframe < 1:
                            bridge.pending = (frame, subframe)
            if bridge.deadline and monotonic() > bridge.deadline:
                raise ConnectionError("Dori handshake timed out. Check the project ID and local peer.")
        except ERRORS as error:
            _alloy.sync_close(bridge.client)
            bridge.client = None
            bridge.pending = None
            bridge.status = str(error)
        changed |= before != (bridge.status, bridge.pending)
    if changed:
        _notify_bridge()
    return 0.15 if any(bridge.client for bridge in _bridges.values()) else None


def bridge_command(scene, action, *, project="", writer=False):
    bridge = _bridges.setdefault(scene.session_uid, Bridge())
    if action == 'CONNECT':
        if bridge.client:
            raise ValueError("Disconnect the current peer first.")
        project = project.strip()
        if not project:
            raise ValueError("Enter the matching Dori project ID.")
        rate = 1 / _period(scene)
        bridge.client = _alloy.sync_open(project, f"blender.{uuid4().hex}", rate.numerator, rate.denominator,
                                         48000, 256, (0, 0, 0, 0), False, writer)
        bridge.writer = False
        bridge.deadline = monotonic() + 5.0
        bridge.status = "Dori: Waiting for the local peer..."
        if not bpy.app.timers.is_registered(_poll_bridges):
            bpy.app.timers.register(_poll_bridges, first_interval=0.05)
    elif action == 'DISCONNECT':
        if bridge.client:
            _alloy.sync_close(bridge.client)
        _bridges.pop(scene.session_uid, None)
    elif action == 'SEND':
        if not bridge.client or not bridge.writer:
            raise PermissionError("Blender must hold the negotiated transport writer role.")
        message = dict(type="playhead", payload=dict(frame=scene.frame_current, subframe=scene.frame_subframe))
        _alloy.sync_send(bridge.client, json.dumps(message).encode("utf-8"))
    elif action == 'APPLY':
        if not bridge.client or bridge.pending is None:
            raise ValueError("No playhead received from Dori.")
        _alloy.validate_snapshot(_alloy.snapshot(scene), True)
        scene.frame_set(bridge.pending[0], subframe=bridge.pending[1])
    else:
        raise ValueError("Unknown Dori bridge action.")
    _notify_bridge()


def clear_bridges():
    for bridge in _bridges.values():
        if bridge.client:
            _alloy.sync_close(bridge.client)
    _bridges.clear()
