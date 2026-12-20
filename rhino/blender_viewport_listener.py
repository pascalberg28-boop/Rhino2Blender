"""Observe BlenderViewport in Rhino; started by BlenderStart, not Rhino startup."""

import ctypes
from ctypes import wintypes

import clr
clr.AddReference("System.Windows.Forms")
import System
from System import Guid
from System.Drawing import Rectangle
from System.Diagnostics import Process
from System.Net import IPAddress, IPEndPoint
from System.Net.Sockets import AddressFamily, ProtocolType, Socket, SocketType
from System.Text import Encoding
from System.Windows.Forms import Timer
from Rhino import RhinoApp, RhinoDoc
from Rhino.Display import DisplayModeDescription, DisplayPipeline, DefinedViewportProjection

NAME = "BlenderViewport"
KEY = "RenderingPipeline.BlenderViewport.Listener.v1"
FALLBACK = DisplayModeDescription.WireframeId
USER = ctypes.WinDLL("user32", use_last_error=True)


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


USER.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(RECT))
USER.GetWindowRect.restype = wintypes.BOOL


def ensure_mode():
    existing = DisplayModeDescription.FindByName(NAME)
    if existing is not None:
        return existing.Id
    mode_id = DisplayModeDescription.CopyDisplayMode(FALLBACK, NAME)
    if mode_id == Guid.Empty:
        raise RuntimeError("Could not create BlenderViewport display mode")
    mode = DisplayModeDescription.GetDisplayMode(mode_id)
    attrs = mode.DisplayAttributes
    for name in ("ShowCurves", "ShowPoints", "ShowSurfaceEdges", "ShowIsoCurves",
                 "ShowMeshEdges", "ShowLights", "ShowText", "ShowAnnotations",
                 "ShowPointClouds", "ShowGrips", "ShowSubDEdges"):
        setattr(attrs, name, False)
    attrs.GridTransparency = 100
    attrs.ShowSurfaceNakedEdge = False
    attrs.ShowMeshNakedEdges = False
    attrs.ShowMeshNonmanifoldEdges = False
    attrs.ShowSubDBoundary = False
    attrs.ShowSubDCreases = False
    if not DisplayModeDescription.UpdateDisplayMode(mode):
        raise RuntimeError("Could not persist BlenderViewport display mode")
    return mode_id


class Listener:
    def __init__(self, pid):
        self.pid = pid
        self.rhino = RhinoApp.MainWindowHandle().ToInt64()
        self.mode_id = ensure_mode()
        self.previous = {}
        self.owner = None
        self.docked = False
        self.changing = False
        self.last_rect = None
        self.last_error = None
        self.timer = Timer()
        self.timer.Interval = 250
        DisplayPipeline.DisplayModeChanged += self.changed
        self.timer.Tick += self.tick
        self.timer.Start()

    def stop(self):
        self.timer.Stop()
        self.timer.Tick -= self.tick
        DisplayPipeline.DisplayModeChanged -= self.changed

    def _views(self):
        doc = RhinoDoc.ActiveDoc
        return list(doc.Views.GetStandardRhinoViews()) if doc else []

    def _active_views(self):
        return [view for view in self._views() if self._mode(view) == self.mode_id]

    def _alive(self):
        try:
            return not Process.GetProcessById(self.pid).HasExited
        except System.ArgumentException:
            return False

    def _visible(self):
        views = self._views()
        # Rhino's MDI child windows remain technically visible even when a
        # single viewport is maximized. Use Rhino's own view state instead of
        # passing its .NET window handles through Python ctypes.
        maximized = [view for view in views if view.Maximized]
        return maximized if len(maximized) == 1 else views

    def _key(self, view):
        return str(view.ActiveViewport.Id)

    def _mode(self, view):
        return view.ActiveViewport.DisplayMode.Id

    def _set_mode(self, view, mode_id):
        self.changing = True
        try:
            view.ActiveViewport.DisplayMode = DisplayModeDescription.GetDisplayMode(mode_id)
            view.Redraw()
        finally:
            self.changing = False

    def changed(self, sender, args):
        if self.changing or args.Viewport is None or args.ChangedDisplayModeId != self.mode_id:
            return
        key = str(args.Viewport.Id)
        if args.OldDisplayModeId != self.mode_id:
            self.previous[key] = args.OldDisplayModeId

    def _send(self, command, rect=None):
        message = command if rect is None else command + " " + " ".join(str(v) for v in rect)
        # Use .NET's numeric loopback address: Rhino's embedded Python can fail
        # in getaddrinfo even for 127.0.0.1.
        client = Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp)
        try:
            client.SendTimeout = 1000
            client.ReceiveTimeout = 1000
            client.Connect(IPEndPoint(IPAddress.Loopback, 41000 + self.rhino % 20000))
            client.Send(Encoding.ASCII.GetBytes(message))
            data = System.Array.CreateInstance(System.Byte, 4096)
            count = client.Receive(data)
            answer = Encoding.UTF8.GetString(data, 0, count)
        finally:
            client.Close()
        if answer.startswith("Error:"):
            raise RuntimeError(answer)
        return answer

    def _rect(self, view):
        bounds = RECT()
        if not USER.GetWindowRect(view.Handle.ToInt64(), ctypes.byref(bounds)):
            raise ctypes.WinError(ctypes.get_last_error())
        return (bounds.left, bounds.top, bounds.right, bounds.bottom)

    def _restore(self, view):
        key = self._key(view)
        if self._mode(view) == self.mode_id:
            self._set_mode(view, self.previous.get(key, FALLBACK))
        self.previous.pop(key, None)

    def _error(self, text):
        if text != self.last_error:
            RhinoApp.WriteLine("BlenderViewport: " + text)
            self.last_error = text

    def toggle_dock(self):
        views = self._views()
        if not views:
            return "Error: No Rhino viewport is available"
        doc = RhinoDoc.ActiveDoc
        view = (next((v for v in views if v.Maximized), None)
                or doc.Views.ActiveView or views[0])
        try:
            if self.docked:
                return "Already docked; use BlenderFloating to leave the dock"
            # Leaving a previous overlay may still be pending in Blender.
            # The dock command requests the standard UI again.
            was_maximized = view.Maximized
            if not view.Maximized:
                doc.Views.ActiveView = view
                view.Maximized = True
            # A Window Layout does not store the viewport arrangement. Always
            # maximize the selected view after the layout has been restored.
            try:
                result = self._send("dock", self._rect(view))
                if result.startswith("BlenderStart window not ready"):
                    raise RuntimeError(result)
            except Exception:
                if not was_maximized:
                    view.Maximized = False
                raise
            self.docked = True
            self.owner = self._key(view)
            self.last_rect = self._rect(view)
            doc.Views.ActiveView = view
            for other in self._active_views():
                if self._key(other) != self.owner:
                    self._restore(other)
                    self._error("Only one BlenderViewport is allowed")
            target = next(v for v in views if self._key(v) == self.owner)
            if self._mode(target) != self.mode_id:
                self.previous[self.owner] = self._mode(target)
                self._set_mode(target, self.mode_id)
            return result
        except Exception as error:
            return "Error: " + str(error)

    def floating(self):
        try:
            result = self._send("floating")
            if result.startswith("BlenderStart window not ready"):
                return "Error: " + result
            for view in self._active_views():
                self._restore(view)
            self.docked = False
            self.owner = None
            self.last_rect = None
            doc = RhinoDoc.ActiveDoc
            views = self._views()
            perspective = next((view for view in views
                                if view.ActiveViewport.IsPerspectiveProjection), None)
            if perspective is None:
                perspective = doc.Views.Add("Perspective", DefinedViewportProjection.Perspective,
                                            Rectangle(0, 0, 800, 600), False)
            if perspective is None:
                raise RuntimeError("Could not create a Perspective viewport")
            doc.Views.ActiveView = perspective
            if self._mode(perspective) == self.mode_id:
                self._restore(perspective)
            perspective.Maximized = True
            perspective.Redraw()
            return result
        except Exception as error:
            return "Error: " + str(error)

    def tick(self, sender, args):
        try:
            if not self._alive():
                for view in self._views():
                    if self._mode(view) == self.mode_id:
                        self._restore(view)
                self.stop()
                System.AppDomain.CurrentDomain.SetData(KEY, None)
                return
            views = self._views()
            active = [v for v in views if self._mode(v) == self.mode_id]
            for view in active:
                key = self._key(view)
                if self.owner is not None and key != self.owner:
                    self._restore(view)
                    self._error("Only one BlenderViewport is allowed")
                    continue
                if self.owner is None:
                    self.owner = key
                    self.previous.setdefault(key, FALLBACK)
            owner_view = next((v for v in views if self._key(v) == self.owner), None)
            if self.docked:
                dock_status = self._send("dock_status")
                if owner_view is None or dock_status in ("normal", "floating"):
                    if owner_view is None:
                        self._send("normal")
                    for view in self._active_views():
                        self._restore(view)
                    self.docked = False
                    self.owner = None
                    self.last_rect = None
                else:
                    if not owner_view.Maximized:
                        owner_view.Maximized = True
                    rect = self._rect(owner_view)
                    if rect != self.last_rect:
                        self._send("dock_rect", rect)
                        self.last_rect = rect
                    if self._mode(owner_view) != self.mode_id:
                        self._set_mode(owner_view, self.mode_id)
                return
            if owner_view is not None and self._mode(owner_view) == self.mode_id:
                rect = self._rect(owner_view)
                if rect != self.last_rect or self._send("status") != "viewport":
                    self._send("viewport", rect)
                    self.last_rect = rect
            elif self.owner is not None:
                self._send("normal")
                self.owner = None
                self.last_rect = None
        except Exception as error:
            self._error(str(error))


def current():
    return System.AppDomain.CurrentDomain.GetData(KEY)


def start(pid):
    old = current()
    if old is not None:
        old.stop()
    listener = Listener(pid)
    System.AppDomain.CurrentDomain.SetData(KEY, listener)
    return listener