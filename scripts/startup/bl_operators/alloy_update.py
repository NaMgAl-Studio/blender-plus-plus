# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import time

import bpy
from bpy.app.translations import pgettext_iface as iface_
from bpy.props import BoolProperty, StringProperty
from bpy.types import Operator


_STATE = ".alloy-update"
_CHECK_INTERVAL = 6 * 60 * 60
_active = None
_release = None
_automatic = False
_last_check = 0
_health_path = None
_rolled_back = False


def _app_path():
    return Path(bpy.app.binary_path).resolve() if bpy.app.binary_path else None


def _helper():
    app = _app_path()
    if app is None or sys.platform not in {'linux', 'win32'}:
        return None
    helper = app.with_name("alloy-updater.exe" if sys.platform == 'win32' else "alloy-updater")
    return helper if helper.is_file() and not helper.is_symlink() else None


def available():
    return _helper() is not None


def automatic_enabled():
    return _automatic


def available_version():
    return None if _release is None else _release["version"]


def _settings_path(create=False):
    directory = bpy.utils.user_resource('CONFIG', create=create)
    if not directory:
        raise OSError("No user configuration directory for Alloy updates")
    return Path(directory) / "alloy_updates.json"


def _load_settings():
    try:
        with _settings_path().open("r", encoding="utf-8") as settings:
            data = json.loads(settings.read(1024))
    except FileNotFoundError:
        return False, 0
    if (
            not isinstance(data, dict) or
            type(data.get("automatic")) is not bool or
            type(data.get("last_check")) is not int
    ):
        raise ValueError("Invalid automatic update settings")
    return data["automatic"], data["last_check"]


def _save_settings(automatic, last_check):
    global _automatic, _last_check
    path = _settings_path(create=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
        try:
            json.dump({"automatic": automatic, "last_check": last_check}, tmp)
            tmp.close()
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)
    _automatic, _last_check = automatic, last_check


def _automatic_check():
    global _automatic, _last_check
    if not _automatic:
        return None
    wm = bpy.context.window_manager
    if not bpy.app.online_access or _active is not None or wm is None or not wm.windows:
        return 60.0
    try:
        _automatic, _last_check = _load_settings()
        if not _automatic:
            return None
        now = int(time.time())
        if 0 <= now - _last_check < _CHECK_INTERVAL:
            return float(_CHECK_INTERVAL - (now - _last_check))
        _save_settings(True, now)
        with bpy.context.temp_override(window=wm.windows[0]):
            bpy.ops.wm.alloy_check_for_updates('EXEC_DEFAULT', automatic=True)
    except (OSError, RuntimeError, ValueError) as ex:
        print("Automatic Alloy update check:", ex)
    return float(_CHECK_INTERVAL)


def has_staged():
    app = _app_path()
    if app is None:
        return False
    state = app.parent / _STATE
    return (state / "staged" / "manifest.json").is_file() and not (state / "transaction.json").exists()


def _handoff_file(app, path, name):
    state = app.parent / _STATE
    expected_parent = state / path.parent.name
    if (
            not path.is_absolute() or path.name != name or
            not path.parent.name.startswith("handoff-") or
            expected_parent.resolve(strict=True) != expected_parent or
            not path.parent.samefile(expected_parent)
    ):
        raise ValueError("Invalid Alloy update handoff")
    return expected_parent / name


def _restart_problem():
    if bpy.app.has_unsaved_session_changes():
        return iface_("Save modified files, images and asset catalogs before restarting to apply the update")
    if any(bpy.app.is_job_running(job) for job in ('RENDER', 'OBJECT_BAKE', 'COMPOSITE')):
        return iface_("Wait for the current job to finish before applying the update")
    return None


class _UpdateWorker:
    def _report_error(self, message):
        if self._quiet:
            print("Automatic Alloy update check:", message)
        else:
            self.report({'ERROR'}, message)

    def _start(self, context, command, *args):
        global _active

        self._quiet = command == "check" and self.automatic
        self._network = command in {'check', 'stage'}
        if self._network and not bpy.app.online_access:
            self._report_error(iface_("Online access is disabled"))
            return {'CANCELLED'}
        helper = _helper()
        if helper is None:
            self._report_error(iface_("The Alloy update helper is not installed"))
            return {'CANCELLED'}
        if context.window is None or _active is not None:
            self._report_error(iface_("Update operations require an idle Alloy window"))
            return {'CANCELLED'}

        try:
            self._temp = tempfile.TemporaryDirectory(prefix="alloy-updater-")
            report = Path(self._temp.name) / "progress.jsonl"
            report.touch(exist_ok=False)
            self._reader = report.open("rb")
            settings = (
                {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == 'win32'
                else {"start_new_session": True}
            )
            env = os.environ.copy()
            env["ALLOY_UPDATE_OFFLINE"] = "0" if bpy.app.online_access else "1"
            with report.open("wb") as out:
                self._child = subprocess.Popen(
                    [helper, command, _app_path(), *args], stdin=subprocess.DEVNULL,
                    stdout=out, stderr=subprocess.STDOUT, env=env, **settings,
                )
        except OSError as ex:
            if hasattr(self, "_reader"):
                self._reader.close()
            if hasattr(self, "_temp"):
                self._temp.cleanup()
            self._report_error(str(ex))
            return {'CANCELLED'}

        self._pending = b""
        self._message = None
        self._stopping = False
        self._owns_progress = command == 'stage'
        self._workspace = context.workspace
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.2, window=context.window)
        if self._owns_progress:
            wm.progress_begin(0, 100)
        if not self._quiet:
            self._workspace.status_text_set({
                "check": iface_("Checking for Alloy updates..."),
                "stage": iface_("Downloading Alloy update..."),
                "arm": iface_("Preparing Alloy restart..."),
            }[command])
        _active = self
        wm.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _progress(self, context):
        self._pending += self._reader.read(128 * 1024)
        while b"\n" in self._pending:
            line, self._pending = self._pending.split(b"\n", 1)
            message = json.loads(line)
            kind = message["event"]
            if kind == "download":
                percent = min(100, message["bytes"] * 100 // max(1, message["total"]))
                self._workspace.status_text_set(iface_("Downloading Alloy update: %d%%") % percent)
                context.window_manager.progress_update(percent)
            elif kind == "extract":
                self._workspace.status_text_set(iface_("Checksum verified. Staging Alloy update..."))
            else:
                self._message = message
        if len(self._pending) > 32 * 1024:
            raise ValueError("Invalid update helper response")

    def _finish(self, context):
        global _active

        wm = context.window_manager
        wm.event_timer_remove(self._timer)
        if self._owns_progress:
            wm.progress_end()
        if not self._quiet:
            self._workspace.status_text_set(None)
        self._reader.close()
        self._temp.cleanup()
        _active = None

    def _stop(self):
        if self._child.poll() is None:
            self._child.kill()
        self._stopping = True

    def modal(self, context, event):
        if ((not self._quiet and event.type == 'ESC' and event.value == 'PRESS') or
                (self._network and not bpy.app.online_access)) and not self._stopping:
            self._stop()
            return {'RUNNING_MODAL'}
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        try:
            self._progress(context)
        except (OSError, ValueError, KeyError, TypeError) as ex:
            self._report_error(iface_("Invalid update helper response: %s") % ex)
            self._stop()
        status = self._child.poll()
        if status is None:
            return {'PASS_THROUGH'}
        if not self._stopping:
            try:
                self._progress(context)
            except (OSError, ValueError, KeyError, TypeError) as ex:
                self._report_error(iface_("Invalid update helper response: %s") % ex)
                self._stopping = True
        self._finish(context)
        if self._stopping:
            return {'CANCELLED'}
        message = self._message
        if status or not message:
            self._report_error((message or {}).get(
                "message", iface_("Alloy update helper exited without a result (status %d)") % status))
            return {'CANCELLED'}
        return self._done(message)

    def cancel(self, context):
        if _active is self:
            self._stop()
            self._child.wait()
            self._finish(context)


class WM_OT_alloy_check_for_updates(_UpdateWorker, Operator):
    """Check GitHub for a newer Alloy release"""
    bl_idname = "wm.alloy_check_for_updates"
    bl_label = "Check for Updates..."
    bl_options = {'INTERNAL'}

    automatic: BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        return self._start(context, "check")

    def _done(self, message):
        global _release

        if message["event"] == "current":
            _release = None
            if not self.automatic:
                self.report({'INFO'}, iface_("No newer Alloy release was found (installed: %s)") % message["installed"])
        elif message["event"] == "release":
            _release = message
            if not self.automatic:
                bpy.ops.wm.alloy_update_details('INVOKE_DEFAULT')
        else:
            self.report({'ERROR'}, "Unexpected response from the Alloy update helper")
            return {'CANCELLED'}
        return {'FINISHED'}


class WM_OT_alloy_automatic_update_check(Operator):
    """Check for new Alloy releases in the background at most once every six hours"""
    bl_idname = "wm.alloy_automatic_update_check"
    bl_label = "Automatic Update Checks"
    bl_options = {'INTERNAL'}

    def execute(self, _context):
        try:
            _save_settings(not _automatic, _last_check)
        except OSError as ex:
            self.report({'ERROR'}, str(ex))
            return {'CANCELLED'}
        if bpy.app.timers.is_registered(_automatic_check):
            bpy.app.timers.unregister(_automatic_check)
        if _automatic:
            bpy.app.timers.register(_automatic_check, first_interval=1.0, persistent=True)
        return {'FINISHED'}


class WM_OT_alloy_update_details(Operator):
    """Show release details and the available update options"""
    bl_idname = "wm.alloy_update_details"
    bl_label = "Alloy Update"
    bl_options = {'INTERNAL'}

    def invoke(self, context, _event):
        return context.window_manager.invoke_popup(self, width=480)

    def execute(self, _context):
        return {'FINISHED'}

    def draw(self, _context):
        layout = self.layout
        if _release is None:
            layout.label(text="Check for updates first")
            return
        layout.label(text=iface_("Installed: %s") % _release["installed"], translate=False)
        layout.label(text=iface_("Available: %s") % _release["version"], translate=False)
        if _release.get("asset"):
            layout.label(text=_release["asset"], translate=False)
        notes = [line for source in _release["notes"].splitlines() for line in textwrap.wrap(source, 65)]
        if notes:
            col = layout.box().column(align=True)
            for line in notes[:8]:
                col.label(text=line, translate=False)
        if _release["can_stage"]:
            layout.operator("wm.alloy_stage_update", icon='IMPORT').tag = _release["tag"]
        elif _release["notice"]:
            col = layout.column(align=True)
            for line in textwrap.wrap(_release["notice"], 65):
                col.label(text=line, translate=False)
        layout.operator("wm.url_open", text="Open Release Page", icon='URL').url = _release["url"]


class WM_OT_alloy_stage_update(_UpdateWorker, Operator):
    """Download, verify, and stage the selected Alloy release"""
    bl_idname = "wm.alloy_stage_update"
    bl_label = "Download and Verify Update"
    bl_options = {'INTERNAL'}

    tag: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        return self._start(context, "stage", self.tag)

    def _done(self, message):
        if message["event"] != "staged":
            self.report({'ERROR'}, "Unexpected response from the Alloy update helper")
            return {'CANCELLED'}
        self.report({'INFO'}, iface_("Alloy %s is staged. Restart from the Help menu when ready") % message["version"])
        return {'FINISHED'}


class WM_OT_alloy_restart_for_update(_UpdateWorker, Operator):
    """Close Alloy, install the verified update, and reopen your saved project"""
    bl_idname = "wm.alloy_restart_for_update"
    bl_label = "Restart to Apply Update..."
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        problem = _restart_problem()
        if problem is not None:
            self.report({'ERROR'}, problem)
            return {'CANCELLED'}
        return context.window_manager.invoke_confirm(
            self, event, title="Restart Alloy and Apply Update?", confirm_text="Restart and Update")

    def execute(self, context):
        problem = _restart_problem()
        if problem is not None or not has_staged():
            self.report({'ERROR'}, problem or iface_("There is no staged Alloy update"))
            return {'CANCELLED'}
        self._filepath = bpy.data.filepath
        args = [str(os.getpid())]
        if self._filepath:
            args.append(Path(self._filepath).absolute())
        return self._start(context, "arm", *args)

    def _done(self, message):
        if message["event"] != "armed":
            self.report({'ERROR'}, "Unexpected response from the Alloy update helper")
            return {'CANCELLED'}
        problem = _restart_problem()
        if problem is not None or bpy.data.filepath != self._filepath:
            self.report({'ERROR'}, problem or iface_("The project changed before restart; no update was applied"))
            return {'CANCELLED'}
        try:
            approval = _handoff_file(_app_path(), Path(message["approval"]), "approved")
            with approval.open("xb"):
                pass
            try:
                if bpy.ops.wm.quit_blender('EXEC_DEFAULT') != {'FINISHED'}:
                    raise RuntimeError("Could not close Alloy for the update")
            except RuntimeError:
                approval.unlink()
                raise
        except (OSError, ValueError, RuntimeError) as ex:
            self.report({'ERROR'}, str(ex))
            return {'CANCELLED'}
        return {'FINISHED'}


def _startup_ready():
    wm = bpy.context.window_manager
    if wm is None or not wm.windows:
        return 0.25
    if _health_path is not None:
        try:
            with _handoff_file(_app_path(), Path(_health_path), "healthy").open("xb"):
                pass
        except (OSError, ValueError) as ex:
            print("Alloy could not acknowledge updated startup:", ex)
    if _rolled_back:
        try:
            with (_app_path().parent / _STATE / "result.json").open("rb") as state:
                result = json.loads(state.read(32 * 1024))
            message = result.get("error", "")
        except (OSError, ValueError) as ex:
            message = str(ex)

        def draw(self, _context):
            self.layout.label(text="The previous Alloy release is still installed.")
            for line in textwrap.wrap(message, 60)[:5]:
                self.layout.label(text=line, translate=False)

        wm.popup_menu(draw, title="Alloy Update Failed", icon='ERROR')
    return None


def register():
    global _health_path, _rolled_back, _automatic, _last_check
    _health_path = os.environ.pop("ALLOY_UPDATE_HEALTH", None)
    _rolled_back = os.environ.pop("ALLOY_UPDATE_ROLLBACK", None) == "1"
    if bpy.app.background:
        return
    if _health_path is not None or _rolled_back:
        bpy.app.timers.register(_startup_ready, first_interval=0.25, persistent=True)
    if available():
        try:
            _automatic, _last_check = _load_settings()
        except (OSError, ValueError) as ex:
            print("Could not read Alloy update preferences:", ex)
        if _automatic:
            bpy.app.timers.register(_automatic_check, first_interval=2.0, persistent=True)


def unregister():
    if _active is not None:
        _active.cancel(bpy.context)
    for callback in (_startup_ready, _automatic_check):
        if bpy.app.timers.is_registered(callback):
            bpy.app.timers.unregister(callback)


classes = (
    WM_OT_alloy_check_for_updates,
    WM_OT_alloy_automatic_update_check,
    WM_OT_alloy_update_details,
    WM_OT_alloy_stage_update,
    WM_OT_alloy_restart_for_update,
)
