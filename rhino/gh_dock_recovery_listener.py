"""Keep the existing Smart GH Dock embedding intact across Rhino layout changes.

Started by BlenderStart; never starts Grasshopper or opens a panel/document.
"""

import ctypes
from ctypes import wintypes

import clr
clr.AddReference("System.Windows.Forms")
import System
from System import Guid
from System.Reflection import BindingFlags
from System.Windows.Forms import Timer
from Rhino import RhinoApp, RhinoDoc
from Rhino.UI import Panels


KEY = "RenderingPipeline.SmartGhDock.Recovery.v1"
PANEL_ID = Guid("a3d94e72-5b1f-4c8a-b6e0-91d2f7c4a8b5")
PRIVATE_INSTANCE = BindingFlags.Instance | BindingFlags.NonPublic
INSTANCE_METHOD = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic
USER = ctypes.WinDLL("user32", use_last_error=True)
USER.GetParent.argtypes = (wintypes.HWND,)
USER.GetParent.restype = wintypes.HWND
USER.IsWindow.argtypes = (wintypes.HWND,)
USER.IsWindow.restype = wintypes.BOOL
USER.IsWindowVisible.argtypes = (wintypes.HWND,)
USER.IsWindowVisible.restype = wintypes.BOOL
USER.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
USER.ShowWindow.restype = wintypes.BOOL
SW_SHOWNA = 8


def _handle(control):
    # Accessing Control.Handle creates a handle. Never do so while Rhino is
    # destroying/recreating the panel for a layout change.
    if control is None or control.IsDisposed or not control.IsHandleCreated:
        return 0
    return control.Handle.ToInt64()


class Listener:
    def __init__(self):
        self.panel = None
        self.area = None
        self.area_hwnd = 0
        self.stable_ticks = 0
        self.repairing = False
        self.cooldown = 0
        self.last_error = None
        self.timer = Timer()
        self.timer.Interval = 400
        Panels.Show += self.on_show
        Panels.Closed += self.on_closed
        self.timer.Tick += self.tick
        self.timer.Start()

    def stop(self):
        self.timer.Stop()
        self.timer.Tick -= self.tick
        Panels.Show -= self.on_show
        Panels.Closed -= self.on_closed
        self._detach()
        self.timer.Dispose()

    def _detach(self):
        if self.area is not None:
            self.area.HandleCreated -= self.on_handle_changed
            self.area.HandleDestroyed -= self.on_handle_changed
        self.panel = None
        self.area = None
        self.area_hwnd = 0
        self.stable_ticks = 0

    def on_handle_changed(self, sender, args):
        self.stable_ticks = 0
        self.area_hwnd = 0

    def on_show(self, sender, args):
        if args.PanelId == PANEL_ID:
            self.stable_ticks = 0
            if not args.Show:
                self._detach()

    def on_closed(self, sender, args):
        if args.PanelId == PANEL_ID:
            self._detach()

    def _error(self, error):
        text = str(error)
        if text != self.last_error:
            RhinoApp.WriteLine("[GhDockRecovery] " + text)
            self.last_error = text

    def tick(self, sender, args):
        if self.repairing:
            return
        try:
            self._check()
            self.last_error = None
        except Exception as error:
            self._error(error)

    def _check(self):
        if not Panels.IsPanelVisible(PANEL_ID, True):
            self._detach()
            return
        doc = RhinoDoc.ActiveDoc
        if doc is None:
            return
        panel = Panels.GetPanel(PANEL_ID, doc)
        if panel is None or _handle(panel) == 0:
            self._detach()
            return
        field = panel.GetType().GetField("_area", PRIVATE_INSTANCE)
        if field is None:
            raise RuntimeError("Smart GH Dock panel has no _area container")
        area = field.GetValue(panel)
        if area is None or _handle(area) == 0:
            self._detach()
            return
        if not System.Object.ReferenceEquals(panel, self.panel) or not System.Object.ReferenceEquals(area, self.area):
            self._detach()
            self.panel = panel
            self.area = area
            area.HandleCreated += self.on_handle_changed
            area.HandleDestroyed += self.on_handle_changed
        host = _handle(area)
        if host != self.area_hwnd:
            RhinoApp.WriteLine("[GhDockRecovery] Panel container HWND: {} -> {}".format(self.area_hwnd, host))
            self.area_hwnd = host
            self.stable_ticks = 0
        if not USER.IsWindow(host) or not panel.Visible or not area.Visible:
            self.stable_ticks = 0
            return
        self.stable_ticks += 1
        if self.stable_ticks < 2:
            return  # Rhino may still be rebuilding the layout.
        if self.cooldown:
            self.cooldown -= 1
            return

        # Importing the assembly is safe only once the already-open panel exists;
        # do not execute the Grasshopper command or construct its editor.
        clr.AddReference("Grasshopper")
        from Grasshopper import Instances
        editor = Instances.DocumentEditor
        if editor is None or editor.IsDisposed:
            return  # Do not start Grasshopper or create a new editor.
        gh = _handle(editor)
        if not gh:
            # The editor object and documents still exist, but Rhino's layout
            # switch destroyed its native window. Recreate only that HWND so
            # EnsureHosted does not try to launch the Grasshopper command.
            gh = editor.Handle.ToInt64()
        if gh and not USER.IsWindow(gh):
            gh = 0
        if not gh:
            self._error("Existing GH editor has no valid window handle")
            self.cooldown = 3
            return
        parent = (USER.GetParent(gh) or 0) if gh else 0
        visible = bool(USER.IsWindowVisible(gh)) if gh else False
        hosted_property = panel.GetType().GetProperty("IsHosted")
        hosted = bool(hosted_property.GetValue(panel, None)) if hosted_property else False
        if parent == host and visible and hosted:
            return
        self.repairing = True
        try:
            RhinoApp.WriteLine("[GhDockRecovery] Repair: host={}, GH={}, parent={}, visible={}, hosted={}".format(
                host, gh, parent, visible, hosted))
            if parent == host and hosted:
                # Only visibility was lost; preserve the native embedding.
                USER.ShowWindow(gh, SW_SHOWNA)
            else:
                if hosted and parent != host:
                    # The plug-in's own Release resets its keyboard hook and
                    # hosting state; never patch its private fields directly.
                    release = panel.GetType().GetMethod("Release", INSTANCE_METHOD)
                    if release is None:
                        raise RuntimeError("Smart GH Dock Release method missing")
                    release.Invoke(panel, None)
                ensure = panel.GetType().GetMethod("EnsureHosted", INSTANCE_METHOD)
                if ensure is None:
                    raise RuntimeError("Smart GH Dock EnsureHosted method missing")
                ensure.Invoke(panel, None)
            # EnsureHosted may have recreated the existing editor's native HWND.
            gh = _handle(editor)
            parent = (USER.GetParent(gh) or 0) if gh else 0
            if gh and parent == host and not USER.IsWindowVisible(gh):
                USER.ShowWindow(gh, SW_SHOWNA)
            visible = bool(USER.IsWindowVisible(gh)) if gh else False
            RhinoApp.WriteLine("[GhDockRecovery] Result: GH={}, parent={}, visible={}".format(
                gh, parent, visible))
            if not gh or parent != host or not visible:
                self._error("Existing GH editor could not be re-embedded")
        finally:
            self.repairing = False
            self.cooldown = 3  # Avoid retrying continuously on a broken host.


def current():
    return System.AppDomain.CurrentDomain.GetData(KEY)


def start():
    existing = current()
    if existing is not None:
        return existing
    listener = Listener()
    System.AppDomain.CurrentDomain.SetData(KEY, listener)
    return listener