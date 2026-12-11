# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Local FCPXML interchange and scene-linear finishing on Blender-owned strips."""

import json
import os
import tempfile
from fractions import Fraction
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

import bpy

_MAX_FRAME = 1_048_574
_MAX_CHANNEL = 128
_MAX_XML_BYTES = 2 * 1024 * 1024


def _ratio(value):
    return Fraction(value["num"], value["den"])


def _parts(time):
    return {"num": time.numerator, "den": time.denominator}


def _period(scene):
    return Fraction(scene.render.fps_base).limit_denominator(1001) / scene.render.fps


def _round_frame(seconds, period):
    frames = seconds / period
    return (frames.numerator * 2 + frames.denominator) // (2 * frames.denominator)


def _media_path(url, root):
    parts = urlsplit(url)
    if parts.scheme != "file" or parts.netloc not in ("", "localhost") or parts.query or parts.fragment:
        raise ValueError("FCPXML media references must be local file URLs")
    path = Path(url2pathname(parts.path))
    if not path.is_absolute():
        raise ValueError("FCPXML media references must be absolute paths")
    path = path.resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"Media is not a regular file below the selected root: {path}")
    return str(path)


def _channel_locks(ancestor):
    return {channel.number for channel in ancestor.channels if channel.lock}


def _check_audio(path):
    try:
        import aud
    except ImportError as error:
        raise RuntimeError("Importing audio requires Audaspace support") from error
    try:
        length = aud.Sound.file(path).length
    except aud.error as error:
        raise ValueError(f"Could not decode FCPXML audio: {path}") from error
    if length <= 0:
        raise ValueError(f"FCPXML audio has no known sample length: {path}")


def import_timeline(scene, source, *, media_root, frame_origin=None):
    """Import onto unused channels. Validate all paths and frame ranges before editing."""
    import _alloy

    _alloy.validate_snapshot(_alloy.snapshot(scene), True)
    with open(source, "rb") as xml:
        plan = json.loads(_alloy.vse_fcpxml(0, xml.read(_MAX_XML_BYTES + 1)))
    period = _period(scene)
    if _ratio(plan["rate"]) != period:
        raise ValueError(f"Set the scene frame rate to {1 / _ratio(plan['rate'])} fps before importing")
    root = Path(media_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Select the directory that contains the FCPXML media")
    first = scene.frame_start if frame_origin is None else frame_origin
    notes = plan["notes"]
    if not plan["clips"]:
        reason = f": {notes[0]}" if notes else ""
        raise ValueError("The project contains no supported media clips" + reason)

    editor = scene.sequence_editor
    ordered_lanes = sorted({clip["lane"] for clip in plan["clips"]})
    highest = max((strip.channel for strip in editor.strips), default=0) if editor else 0
    locked = _channel_locks(editor) if editor else set()
    available = [index for index in range(highest + 1, _MAX_CHANNEL + 1) if index not in locked]
    if len(available) < len(ordered_lanes):
        raise ValueError("Not enough unused Sequencer channels for the FCPXML lanes")
    channels = dict(zip(ordered_lanes, available))
    ranges, planned, checked_audio = {}, [], set()
    rounded = 0
    for clip in plan["clips"]:
        name = clip["name"]
        media = clip["media"]
        path = _media_path(clip["url"], root)
        if media == "audio" and path not in checked_audio:
            _check_audio(path)
            checked_audio.add(path)
        source_time = _ratio(clip["source"])
        offset = _ratio(clip["offset"])
        duration = _ratio(clip["duration"])
        start = first + _round_frame(offset, period)
        end = first + _round_frame(offset + duration, period)
        trim = _round_frame(source_time, period) if media != "image" else 0
        base = start - trim
        if not -_MAX_FRAME <= base <= start < end <= _MAX_FRAME:
            raise ValueError(f"Clip '{name}' is outside the supported frame range")
        channel = channels[clip["lane"]]
        if ranges.get(channel, -_MAX_FRAME) > start:
            raise ValueError(f"Clips overlap on FCPXML lane {clip['lane']}")
        ranges[channel] = end
        rounded += any((value / period).denominator != 1 for value in (offset, source_time, offset + duration))
        if media == "image" and source_time:
            notes.append(f"Still image source offset ignored for '{name}'")
        planned.append((media, name, path, channel, base, start, end, clip.get("role")))
    markers = [(marker["name"], first + _round_frame(_ratio(marker["time"]), period))
               for marker in plan["markers"]]
    if any(not -_MAX_FRAME <= frame <= _MAX_FRAME for _, frame in markers):
        raise ValueError("An FCPXML marker is outside the frame range")
    if rounded:
        notes.append(f"Aligned subframe timing on {rounded} clips to scene frames")
    size = plan["size"]
    if all(size) and size != [scene.render.resolution_x, scene.render.resolution_y]:
        notes.append("Kept the scene resolution instead of replacing it with the FCPXML format")

    new_editor = editor is None
    editor = scene.sequence_editor_create() if new_editor else editor
    created, created_markers, new_sounds = [], [], []
    sound_ids = {sound.session_uid for sound in bpy.data.sounds} if any(p[0] == "audio" for p in planned) else set()
    constructors = {"image": editor.strips.new_image, "video": editor.strips.new_movie,
                    "audio": editor.strips.new_sound}
    try:
        for media, name, path, channel, base, start, end, role in planned:
            strip = constructors[media](name, path, channel, base)
            created.append(strip)
            if media == "audio":
                if strip.sound is None:
                    raise ValueError(f"Blender could not load audio on '{name}'")
                if strip.sound.session_uid not in sound_ids:
                    sound_ids.add(strip.sound.session_uid)
                    new_sounds.append(strip.sound)
                if role:
                    category, _, subrole = role.partition(".")
                    strip.alloy_audio_role = category.upper()
                    strip.alloy_audio_subrole = subrole
            if media != "image" and end > strip.frame_final_end:
                raise ValueError(f"The decoded media is too short for the trim on '{name}'")
            strip.frame_final_start = start
            strip.frame_final_end = end
            if strip.frame_final_start != start or strip.frame_final_end != end or strip.channel != channel:
                raise RuntimeError(f"Blender could not apply the exact range on '{name}'")
        for name, frame in markers:
            created_markers.append(scene.timeline_markers.new(name, frame=frame))
    except (KeyboardInterrupt, TypeError, ValueError, RuntimeError):
        for marker in reversed(created_markers):
            scene.timeline_markers.remove(marker)
        for strip in reversed(created):
            editor.strips.remove(strip)
        if new_editor:
            scene.sequence_editor_clear()
        for sound in new_sounds:
            if sound.users == 0:
                bpy.data.sounds.remove(sound)
        raise
    return created, notes


def _export_media(strip):
    if isinstance(strip, bpy.types.MovieStrip):
        return "video", strip.filepath
    if isinstance(strip, bpy.types.ImageStrip) and len(strip.elements) == 1:
        return "image", os.path.join(strip.directory, strip.elements[0].filename)
    if isinstance(strip, bpy.types.SoundStrip) and strip.sound:
        return "audio", strip.sound.filepath
    return None


def export_timeline(scene, target, *, timecode=Fraction(0), drop_frame=False, frame_origin=None):
    """Write the supported native tracks. Effects and retiming are reported as losses."""
    import _alloy

    if scene.sequence_editor is None:
        raise ValueError("The scene has no Sequencer timeline")
    period = _period(scene)
    first = scene.frame_start if frame_origin is None else frame_origin
    entries, notes = [], []
    for strip in scene.sequence_editor.strips:
        entry = _export_media(strip)
        if entry is None or len(strip.retiming_keys) > 2:
            notes.append(f"Unsupported strip or retiming: '{strip.name}'")
            continue
        if strip.mute:
            notes.append(f"Skipped muted strip '{strip.name}'")
            continue
        if strip.modifiers:
            notes.append(f"Modifiers on '{strip.name}' were not exported")
        kind, filepath = entry
        library = strip.sound.library if kind == "audio" else scene.library
        media = Path(bpy.path.abspath(filepath, library=library)).resolve(strict=True)
        if not media.is_file():
            raise ValueError(f"'{strip.name}' has no local media file")
        entries.append((strip, kind, media.as_uri()))
    if not entries:
        raise ValueError("The timeline contains no supported clips to export")

    video = {channel: index for index, channel in enumerate(sorted({
        strip.channel for strip, kind, _ in entries if kind != "audio"
    }))}
    audio = {channel: -index for index, channel in enumerate(sorted({
        strip.channel for strip, kind, _ in entries if kind == "audio"
    }, reverse=True), start=1)}
    clips = []
    for strip, kind, url in entries:
        offset = strip.frame_final_start - first
        duration = strip.frame_final_end - strip.frame_final_start
        source = 0 if kind == "image" else strip.frame_final_start - Fraction(strip.content_start).limit_denominator(1001)
        clip = {
            "name": strip.name, "url": url, "media": kind,
            "lane": (audio if kind == "audio" else video)[strip.channel],
            "offset": _parts(offset * period), "source": _parts(source * period), "duration": _parts(duration * period),
        }
        if kind == "audio" and strip.alloy_audio_role != 'UNASSIGNED':
            role = strip.alloy_audio_role.lower()
            if strip.alloy_audio_subrole:
                role += "." + strip.alloy_audio_subrole
            clip["role"] = role
        clips.append(clip)
    end = max(strip.frame_final_end for strip, _, _ in entries)
    plan = {
        "name": scene.name, "rate": _parts(period), "origin": _parts(timecode), "drop_frame": drop_frame,
        "size": [scene.render.resolution_x, scene.render.resolution_y], "clips": clips, "notes": [],
        "markers": [{"name": m.name, "time": _parts((m.frame - first) * period)}
                    for m in scene.timeline_markers if first <= m.frame < end],
    }
    if len(plan["markers"]) != len(scene.timeline_markers):
        notes.append("Omitted timeline markers outside the export range")
    xml = _alloy.vse_fcpxml(1, json.dumps(plan).encode("utf-8"))
    _write_file(Path(target), xml, ".alloy-fcpxml-")
    return notes


def _write_file(path, payload, prefix):
    with tempfile.NamedTemporaryFile(mode="wb", prefix=prefix, dir=path.parent, delete=False) as staged:
        try:
            staged.write(payload)
            staged.close()
            os.replace(staged.name, path)
        finally:
            Path(staged.name).unlink(missing_ok=True)


def add_exposure(scene, strip, stops, blend):
    """Add an animatable exposure using the native compositor's scene-linear input."""
    import _alloy

    _alloy.validate_snapshot(_alloy.snapshot(scene), True)
    if not isinstance(strip, bpy.types.Strip) or strip.id_data != scene or strip.type == 'SOUND':
        raise ValueError("Select a picture strip in the current scene")
    editor = scene.sequence_editor
    ancestors = editor.meta_stack
    if strip.lock or strip.channel in _channel_locks(ancestors[-1] if ancestors else editor):
        raise ValueError("The selected strip or channel is locked")
    value = _alloy.vse_exposure(stops, blend)
    group = bpy.data.node_groups.new("Alloy Linear Exposure", 'CompositorNodeTree')
    modifier = None
    try:
        input_image = group.interface.new_socket(name="Image", in_out='INPUT', socket_type='NodeSocketColor')
        output_image = group.interface.new_socket(name="Image", in_out='OUTPUT', socket_type='NodeSocketColor')
        exposure = group.interface.new_socket(name="Exposure", in_out='INPUT', socket_type='NodeSocketFloat')
        exposure.min_value = -10.0
        exposure.max_value = 10.0
        exposure.default_value = value
        start = group.nodes.new('NodeGroupInput')
        end = group.nodes.new('NodeGroupOutput')
        node = group.nodes.new('CompositorNodeExposure')
        start.location = (-220, 0)
        end.location = (220, 0)
        group.links.new(next(s for s in start.outputs if s.identifier == input_image.identifier), node.inputs["Image"])
        group.links.new(next(s for s in start.outputs if s.identifier == exposure.identifier), node.inputs["Exposure"])
        group.links.new(node.outputs["Image"], next(s for s in end.inputs if s.identifier == output_image.identifier))
        modifier = strip.modifiers.new("Alloy Linear Exposure", 'COMPOSITOR')
        modifier.node_group = group
    except (ValueError, RuntimeError, StopIteration):
        if modifier is not None:
            strip.modifiers.remove(modifier)
        bpy.data.node_groups.remove(group)
        raise
    return modifier
