"""Watch completed Rhino GLB transfers and import them into RHINO_SYNC."""

bl_info = {
    "name": "Rhino Blender Sync",
    "author": "Local workflow",
    "version": (1, 0, 0),
    "blender": (5, 2, 0),
    "location": "Background timer",
    "description": "Import completed Rhino GLB exports into an isolated collection",
    "category": "Import-Export",
}

import bpy
import json
import os
import tempfile

from . import importer, transport

_busy = False
_viewport_mode = "normal"
_viewport_area = None
_last_ui_error = None


def _write_area_ready(mode, generation):
    path = os.path.join(tempfile.gettempdir(),
                        "rhino_blender_area_ready_{}.json".format(os.getpid()))
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as output:
        json.dump({"mode": mode, "generation": generation}, output)
    os.replace(temporary, path)


def _apply_viewport_area():
    """Follow the BlenderStart controller without changing the saved .blend layout."""
    global _viewport_mode, _viewport_area
    path = os.path.join(tempfile.gettempdir(),
                        "rhino_blender_area_{}.json".format(os.getpid()))
    try:
        with open(path, encoding="utf-8") as source:
            state = json.load(source)
            requested = state["mode"]
            generation = state["generation"]
    except (OSError, KeyError, ValueError):
        requested = "normal"
        generation = 0
    if requested not in ("normal", "maximized", "fullscreen"):
        return 0.2
    window = bpy.context.window_manager.windows[0] if bpy.context.window_manager.windows else None
    if window is None:
        return 0.2
    # A user shortcut (or a saved layout) can change the Blender screen
    # independently of the controller. Never acknowledge a state we cannot see.
    if not window.screen.show_fullscreen and _viewport_mode != "normal":
        _viewport_mode = "normal"
        _viewport_area = None
    if window.screen.show_fullscreen and _viewport_mode == "normal":
        # A manually maximized area still needs one toggle to return to the
        # normal layout before switching to a requested mode.
        _viewport_mode = "maximized"
    if requested == _viewport_mode and window.screen.show_fullscreen == (requested != "normal"):
        _write_area_ready(requested, generation)
        return 0.2
    area = _viewport_area if _viewport_mode != "normal" else None
    areas = list(window.screen.areas)
    if area is None or not any(item == area for item in areas):
        area = next((item for item in areas if item.type == "VIEW_3D"), None)
    if area is None:
        area = next((item for item in areas if item.type != "TOPBAR"), None)
    if area is None:
        return 0.2
    with bpy.context.temp_override(window=window, area=area):
        if window.screen.show_fullscreen:
            result = bpy.ops.screen.screen_full_area(
                use_hide_panels=_viewport_mode == "fullscreen")
            if "FINISHED" not in result:
                return 0.2
            _viewport_mode = "normal"
            _viewport_area = None
            # Blender recreates areas when leaving fullscreen. Wait for the
            # next tick before choosing the VIEW_3D area again.
            return 0.2
        if requested != "normal":
            result = bpy.ops.screen.screen_full_area(
                use_hide_panels=requested == "fullscreen")
            if "FINISHED" not in result:
                return 0.2
            _viewport_mode = requested
            _viewport_area = area
            return 0.2
    return 0.2


def _sync_viewport_area():
    global _last_ui_error
    try:
        result = _apply_viewport_area()
        _last_ui_error = None
        return result
    except Exception as error:
        message = "{}: {}".format(type(error).__name__, error)
        if message != _last_ui_error:
            print("RhinoBlenderSync: Blender UI mode: " + message)
            _last_ui_error = message
    return 0.2


def _poll():
    global _busy
    if _busy:
        return 2.0
    _busy = True
    try:
        for directory, manifest in transport.ready_transfers():
            with transport.claim(directory) as acquired:
                if not acquired:
                    continue
                try:
                    # Long-lived Blender sessions retain Python modules across
                    # addon edits; refresh the shared importer and its routing.
                    import importlib
                    from . import hierarchy, materials
                    importlib.reload(transport)
                    importlib.reload(hierarchy)
                    importlib.reload(materials)
                    importlib.reload(importer)
                    path = transport.validate(directory, manifest)
                    transport.status(directory, manifest, "importing")
                    if manifest.get("mode") == "materials":
                        materials.update_only(path)
                    else:
                        importer.import_transfer(path, manifest["transfer_id"],
                                                 mode=manifest.get("mode", "sync"))
                    transport.status(directory, manifest, "done")
                    transport.cleanup(directory)
                    print("RhinoBlenderSync: imported " + manifest["transfer_id"])
                except Exception as error:
                    print("RhinoBlenderSync: " + str(error))
                    transport.status(directory, manifest, "error", error)
            break
    finally:
        _busy = False
    return 2.0


def register():
    if not bpy.app.timers.is_registered(_poll):
        bpy.app.timers.register(_poll, first_interval=2.0, persistent=True)
    if not bpy.app.timers.is_registered(_sync_viewport_area):
        bpy.app.timers.register(_sync_viewport_area, first_interval=0.2, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_poll):
        bpy.app.timers.unregister(_poll)
    if bpy.app.timers.is_registered(_sync_viewport_area):
        bpy.app.timers.unregister(_sync_viewport_area)