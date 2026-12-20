"""Control only the BlenderStart window for one Rhino window (Windows/Python 3.12)."""

import argparse
import ctypes
from ctypes import wintypes
import os
import json
import socket
import sys
import tempfile
import time

USER = ctypes.WinDLL("user32", use_last_error=True)
KERNEL = ctypes.WinDLL("kernel32", use_last_error=True)
try:
    # Match Rhino's physical screen coordinates on mixed-DPI monitors.
    USER.SetProcessDpiAwarenessContext.argtypes = (wintypes.HANDLE,)
    USER.SetProcessDpiAwarenessContext(wintypes.HANDLE(-4))
except AttributeError:
    USER.SetProcessDPIAware()
ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT),
                ("rcWork", RECT), ("dwFlags", wintypes.DWORD)]


USER.EnumWindows.argtypes = (ENUM, wintypes.LPARAM)
USER.EnumChildWindows.argtypes = (wintypes.HWND, ENUM, wintypes.LPARAM)
USER.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
USER.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
USER.GetWindowTextW.restype = ctypes.c_int
USER.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
USER.GetClassNameW.restype = ctypes.c_int
USER.IsWindow.argtypes = (wintypes.HWND,)
USER.IsWindow.restype = wintypes.BOOL
USER.IsWindowVisible.argtypes = (wintypes.HWND,)
USER.IsWindowVisible.restype = wintypes.BOOL
USER.IsIconic.argtypes = (wintypes.HWND,)
USER.IsIconic.restype = wintypes.BOOL
USER.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(RECT))
USER.GetWindowRect.restype = wintypes.BOOL
USER.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
USER.GetWindowLongPtrW.restype = ctypes.c_ssize_t
USER.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
USER.SetWindowLongPtrW.restype = ctypes.c_ssize_t
USER.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)
USER.SetWindowPos.restype = wintypes.BOOL
USER.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
USER.ShowWindow.restype = wintypes.BOOL
USER.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
USER.MonitorFromWindow.restype = wintypes.HANDLE
USER.GetMonitorInfoW.argtypes = (wintypes.HANDLE, ctypes.POINTER(MONITORINFO))
USER.GetMonitorInfoW.restype = wintypes.BOOL
USER.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
USER.PostMessageW.restype = wintypes.BOOL
KERNEL.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
KERNEL.OpenProcess.restype = wintypes.HANDLE
KERNEL.QueryFullProcessImageNameW.argtypes = (
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
KERNEL.QueryFullProcessImageNameW.restype = wintypes.BOOL
KERNEL.CloseHandle.argtypes = (wintypes.HANDLE,)
KERNEL.CloseHandle.restype = wintypes.BOOL
KERNEL.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
KERNEL.WaitForSingleObject.restype = wintypes.DWORD

TOPMOST = wintypes.HWND(-1)
STYLE = -16
EXSTYLE = -20
WS_EX_TOPMOST = 0x8
WS_CAPTION = 0xC00000
WS_THICKFRAME = 0x40000
WS_MINIMIZEBOX = 0x20000
WS_MAXIMIZEBOX = 0x10000
SWP_NOACTIVATE = 0x10
SWP_FRAMECHANGED = 0x20
SWP_NOMOVE = 0x2
SWP_NOSIZE = 0x1
SW_HIDE = 0
SW_SHOWNA = 8
SW_RESTORE = 9
WM_CLOSE = 0x0010
SYNCHRONIZE = 0x00100000
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 258
with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       'local', 'paths.json'), encoding='utf-8') as stream:
    paths = json.load(stream)
BLENDER_EXE = os.path.normcase(paths['blender'])
RHINO_EXE = os.path.normcase(paths['rhino'])


def _pid(hwnd):
    pid = wintypes.DWORD()
    USER.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _exe(pid):
    handle = KERNEL.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        length = wintypes.DWORD(len(buffer))
        if KERNEL.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(length)):
            return os.path.normcase(buffer.value)
    finally:
        KERNEL.CloseHandle(handle)
    return None


def _text(hwnd, method):
    buffer = ctypes.create_unicode_buffer(512)
    method(hwnd, buffer, len(buffer))
    return buffer.value


def _rect(hwnd):
    rect = RECT()
    if not USER.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise ctypes.WinError(ctypes.get_last_error())
    return rect.left, rect.top, rect.right, rect.bottom


def _windows(enumerator, parent=None):
    found = []

    def visit(hwnd, _):
        found.append(int(hwnd))
        return True

    callback = ENUM(visit)
    if parent is None:
        enumerator(callback, 0)
    else:
        enumerator(parent, callback, 0)
    return found


def _blender_window(pid, include_hidden=False):
    hidden = None
    for hwnd in _windows(USER.EnumWindows):
        if _pid(hwnd) == pid and _text(hwnd, USER.GetClassNameW) == "GHOST_WindowClass":
            if USER.IsWindowVisible(hwnd) or USER.IsIconic(hwnd):
                return hwnd
            if include_hidden and hidden is None:
                hidden = hwnd
    return hidden


def _dock_rect(rhino, rect):
    """Validate the maximized Rhino viewport rectangle supplied by the listener."""
    if not USER.IsWindow(rhino) or not USER.IsWindowVisible(rhino):
        raise ValueError("Rhino window is not available")
    if rect is None or len(rect) != 4:
        raise ValueError("Rhino viewport rectangle is missing")
    left, top, right, bottom = rect
    if right - left < 200 or bottom - top < 200:
        raise ValueError("Rhino viewport is too small")
    frame = _rect(rhino)
    if (left < frame[0] or top < frame[1] or
            right > frame[2] or bottom > frame[3]):
        raise ValueError("Rhino viewport is outside the Rhino window")
    return rect


def _position(hwnd, rect=None, frame=False):
    flags = SWP_NOACTIVATE | (SWP_FRAMECHANGED if frame else 0)
    if rect is None:
        flags |= SWP_NOMOVE | SWP_NOSIZE
        x = y = w = h = 0
    else:
        x, y, right, bottom = rect
        w, h = right - x, bottom - y
    if not USER.SetWindowPos(hwnd, TOPMOST, x, y, w, h, flags):
        raise ctypes.WinError(ctypes.get_last_error())


def _style(hwnd, value):
    if USER.GetWindowLongPtrW(hwnd, STYLE) == value:
        return
    ctypes.set_last_error(0)
    previous = USER.SetWindowLongPtrW(hwnd, STYLE, value)
    if not previous and ctypes.get_last_error():
        raise ctypes.WinError(ctypes.get_last_error())


def _area_state_path(pid):
    return os.path.join(tempfile.gettempdir(), "rhino_blender_area_{}.json".format(pid))


def _area_state(pid, mode, generation):
    path = _area_state_path(pid)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as output:
        json.dump({"mode": mode, "generation": generation}, output)
    os.replace(temporary, path)


def _area_ready(pid, mode, generation):
    path = _area_ready_path(pid)
    try:
        with open(path, encoding="utf-8") as source:
            ready = json.load(source)
            return (ready.get("mode") == mode and
                    ready.get("generation") == generation)
    except (OSError, ValueError):
        return False


def _area_ready_path(pid):
    return os.path.join(tempfile.gettempdir(),
                        "rhino_blender_area_ready_{}.json".format(pid))


class Controller:
    def __init__(self, pid, rhino):
        self.pid = pid
        self.rhino = rhino
        self.hwnd = None
        self.docked = False
        self.dock_rect = None
        self.normal_style = None
        self.normal_rect = None
        self.viewport_rect = None
        self.area_mode = "normal"
        self.area_generation = 0
        self.hidden_for_rhino = False

    def window(self, include_hidden=False):
        if (self.hwnd and USER.IsWindow(self.hwnd) and _pid(self.hwnd) == self.pid
                and (USER.IsWindowVisible(self.hwnd) or USER.IsIconic(self.hwnd)
                     or self.hidden_for_rhino)):
            return self.hwnd
        self.hwnd = _blender_window(self.pid, include_hidden or self.hidden_for_rhino)
        if self.hwnd is None:
            self.hidden_for_rhino = False
        return self.hwnd

    def _restore_minimized(self, hwnd):
        if USER.IsIconic(hwnd):
            USER.ShowWindow(hwnd, SW_RESTORE)
            if USER.IsIconic(hwnd):
                raise ValueError("Blender window could not be restored from minimized state")

    def _save_normal_rect(self, hwnd):
        rect = _rect(hwnd)
        if rect[2] - rect[0] < 200 or rect[3] - rect[1] < 200:
            if self.normal_rect is None:
                raise ValueError("Blender window has no usable normal size")
            return  # Keep the last known good normal position.
        self.normal_rect = rect

    def restore(self):
        hwnd = self.window()
        if hwnd is None:
            raise ValueError("BlenderStart window is not ready")
        self._restore_minimized(hwnd)
        if self.normal_style is None or self.normal_rect is None:
            raise ValueError("Blender normal window state is unavailable")
        _style(hwnd, self.normal_style)
        _position(hwnd, self.normal_rect, frame=True)
        self.docked = False
        self.dock_rect = None
        self.viewport_rect = None
        self.area_mode = "normal"
        self.area_generation += 1
        _area_state(self.pid, "normal", self.area_generation)

    def floating(self):
        hwnd = self.window()
        if hwnd is None:
            raise ValueError("BlenderStart window is not ready")
        self._restore_minimized(hwnd)
        if self.normal_style is None:
            self.normal_style = USER.GetWindowLongPtrW(hwnd, STYLE)
            self._save_normal_rect(hwnd)
        if self.docked or self.viewport_rect is not None or self.area_mode != "normal":
            self.restore()
        else:
            _position(hwnd, self.normal_rect, frame=True)
        self.area_mode = "maximized"
        self.area_generation += 1
        _area_state(self.pid, "maximized", self.area_generation)
        return "Floating Blender with maximized 3D view"

    def center_start_window(self):
        """Center the initial Blender window on Rhino's monitor, once."""
        hwnd = self.window()
        monitor = USER.MonitorFromWindow(self.rhino, 2)  # MONITOR_DEFAULTTONEAREST
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not monitor or not USER.GetMonitorInfoW(monitor, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        left, top, right, bottom = _rect(hwnd)
        width, height = right - left, bottom - top
        work = info.rcWork
        x = work.left + (work.right - work.left - width) // 2
        y = work.top + (work.bottom - work.top - height) // 2
        _position(hwnd, (x, y, x + width, y + height))

    def toggle(self, rect=None):
        hwnd = self.window()
        if hwnd is None:
            return "BlenderStart window not ready or already closed"
        if self.docked:
            self.restore()
            return "Normal mode (bordered, movable, resizable, topmost)"
        target = _dock_rect(self.rhino, rect)  # Fail without changing Blender.
        self._restore_minimized(hwnd)
        style = USER.GetWindowLongPtrW(hwnd, STYLE)
        self._save_normal_rect(hwnd)
        self.normal_style = style
        locked = self.normal_style & ~(WS_CAPTION | WS_THICKFRAME |
                                       WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
        try:
            _style(hwnd, locked)
            _position(hwnd, target, frame=True)
        except Exception:
            self.restore()
            raise
        self.docked = True
        self.dock_rect = target
        self.area_mode = "normal"
        return "Docked to maximized Rhino viewport"

    def command(self, message):
        parts = message.split()
        action = parts[0] if parts else ""
        if action == "toggle":
            raise ValueError("Docking requires a Rhino viewport rectangle")
        if action == "dock" and len(parts) == 5:
            rect = tuple(map(int, parts[1:]))
            if self.docked:
                self.dock_rect = _dock_rect(self.rhino, rect)
                self.update()
                return "Already docked"
            needs_area_reset = self.viewport_rect is not None or self.area_mode != "normal"
            if needs_area_reset:
                _dock_rect(self.rhino, rect)  # Fail without changing Blender.
                self.restore()
            result = self.toggle(rect)
            if not needs_area_reset:
                self.area_generation += 1
                _area_state(self.pid, "normal", self.area_generation)
            return result
        if action == "dock_rect" and len(parts) == 5:
            if not self.docked:
                raise ValueError("Blender is not docked")
            self.dock_rect = _dock_rect(self.rhino, tuple(map(int, parts[1:])))
            self.update()
            return "Dock rectangle updated"
        if action == "floating":
            return self.floating()
        if action == "status":
            if self.window() is None:
                return "missing"
            if self.viewport_rect is not None:
                return "viewport" if _area_ready(self.pid, "fullscreen", self.area_generation) else "pending"
            if self.docked:
                return "dock" if _area_ready(self.pid, "normal", self.area_generation) else "pending"
            if self.area_mode == "maximized":
                return "floating" if _area_ready(self.pid, "maximized", self.area_generation) else "pending"
            return "normal"
        if action == "normal":
            if self.docked or self.viewport_rect is not None or self.area_mode != "normal":
                self.restore()
            return "Normal mode"
        if action == "dock_status":
            if self.docked and USER.IsWindowVisible(self.rhino) and not USER.IsIconic(self.rhino):
                try:
                    _dock_rect(self.rhino, self.dock_rect)
                except ValueError:
                    self.restore()
            if self.docked:
                return "dock" if _area_ready(self.pid, "normal", self.area_generation) else "pending"
            return "normal" if self.area_mode == "normal" else "floating"
        if action == "viewport" and len(parts) == 5:
            rect = tuple(map(int, parts[1:]))
            if rect[2] <= rect[0] or rect[3] <= rect[1]:
                raise ValueError("Invalid Rhino viewport rectangle")
            hwnd = self.window()
            if hwnd is None:
                raise ValueError("BlenderStart window is not ready")
            if self.viewport_rect is not None:
                self.viewport_rect = rect
                self.update()
                return "BlenderViewport active"
            if self.docked or self.viewport_rect is not None or self.area_mode != "normal":
                self.restore()
            if self.normal_style is None:
                self.normal_style = USER.GetWindowLongPtrW(hwnd, STYLE)
                self.normal_rect = _rect(hwnd)
            self.viewport_rect = rect
            self.area_mode = "fullscreen"
            self.area_generation += 1
            _area_state(self.pid, "fullscreen", self.area_generation)
            self.update()
            return "BlenderViewport active"
        raise ValueError("Unknown controller command")

    def update(self):
        hwnd = self.window()
        if hwnd is None:
            return
        if not USER.IsWindowVisible(self.rhino) or USER.IsIconic(self.rhino):
            if USER.IsWindowVisible(hwnd) and not USER.IsIconic(hwnd):
                USER.ShowWindow(hwnd, SW_HIDE)
                self.hidden_for_rhino = True
            return
        if self.hidden_for_rhino:
            USER.ShowWindow(hwnd, SW_RESTORE if USER.IsIconic(hwnd) else SW_SHOWNA)
            self.hidden_for_rhino = False
        if self.docked or self.viewport_rect is not None:
            try:
                target = _dock_rect(self.rhino, self.dock_rect) if self.docked else self.viewport_rect
            except ValueError:
                self.restore()
                return
            self._restore_minimized(hwnd)
            locked = self.normal_style & ~(WS_CAPTION | WS_THICKFRAME |
                                           WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
            frame_changed = USER.GetWindowLongPtrW(hwnd, STYLE) != locked
            if frame_changed:
                _style(hwnd, locked)
            if (frame_changed or _rect(hwnd) != target or
                    not USER.GetWindowLongPtrW(hwnd, EXSTYLE) & WS_EX_TOPMOST):
                _position(hwnd, target, frame=frame_changed)
        else:
            if not USER.GetWindowLongPtrW(hwnd, EXSTYLE) & WS_EX_TOPMOST:
                _position(hwnd)

    def close_with_blender_prompt(self):
        """Ask only this Blender window to close; never bypass its save prompt."""
        hwnd = self.window(include_hidden=True)
        if hwnd is None or _pid(hwnd) != self.pid or _exe(self.pid) != BLENDER_EXE:
            return
        if self.normal_style is not None:
            _style(hwnd, self.normal_style)
            if self.normal_rect is not None:
                _position(hwnd, self.normal_rect, frame=True)
        if USER.IsIconic(hwnd):
            USER.ShowWindow(hwnd, SW_RESTORE)
        elif not USER.IsWindowVisible(hwnd):
            USER.ShowWindow(hwnd, SW_SHOWNA)
        self.hidden_for_rhino = False
        if not USER.PostMessageW(hwnd, WM_CLOSE, 0, 0):
            raise ctypes.WinError(ctypes.get_last_error())


def _port(rhino):
    return 41000 + rhino % 20000


def run(pid, rhino):
    if not USER.IsWindow(rhino) or _exe(_pid(rhino)) != RHINO_EXE:
        raise ValueError("Rhino window not found")
    rhino_pid = _pid(rhino)
    rhino_process = KERNEL.OpenProcess(SYNCHRONIZE, False, rhino_pid)
    if not rhino_process:
        raise ctypes.WinError(ctypes.get_last_error())
    if _exe(pid) != BLENDER_EXE:
        KERNEL.CloseHandle(rhino_process)
        raise ValueError("BlenderStart process not found")
    try:
        with socket.socket() as server:
            server.bind(("127.0.0.1", _port(rhino)))
            server.listen(2)
            server.settimeout(0.1)
            control = Controller(pid, rhino)
            _area_state(pid, "normal", 0)
            try:
                os.remove(_area_ready_path(pid))
            except FileNotFoundError:
                pass
            deadline = time.monotonic() + 30
            initial_floating = False
            try:
                while KERNEL.WaitForSingleObject(rhino_process, 0) == WAIT_TIMEOUT:
                    if not USER.IsWindow(rhino) or _pid(rhino) != rhino_pid:
                        time.sleep(0.1)
                        continue
                    if _exe(pid) != BLENDER_EXE:
                        break
                    hwnd = control.window()
                    if hwnd is None and not initial_floating and time.monotonic() > deadline:
                        break
                    if hwnd is not None:
                        try:
                            if not initial_floating:
                                control.center_start_window()
                                control.floating()
                                initial_floating = True
                            control.update()
                        except OSError:
                            pass  # Transient window recreation; retry on the next tick.
                    try:
                        client, _ = server.accept()
                    except socket.timeout:
                        continue
                    with client:
                        try:
                            message = client.recv(128).decode("ascii")
                            response = control.command(message)
                        except (ValueError, OSError) as exc:
                            response = "Error: " + str(exc)
                        client.sendall(response.encode("utf-8"))
            finally:
                rhino_closed = KERNEL.WaitForSingleObject(rhino_process, 0) == WAIT_OBJECT_0
                try:
                    if (control.docked or control.viewport_rect is not None or
                            control.area_mode != "normal") and control.window() is not None:
                        control.restore()
                finally:
                    try:
                        if rhino_closed:
                            control.close_with_blender_prompt()
                    finally:
                        for path in (_area_state_path(pid), _area_ready_path(pid)):
                            try:
                                os.remove(path)
                            except FileNotFoundError:
                                pass
    finally:
        KERNEL.CloseHandle(rhino_process)


def main():
    parser = argparse.ArgumentParser()
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--start", type=int, nargs=2, metavar=("BLENDER_PID", "RHINO_HWND"))
    actions.add_argument("--toggle", type=int, metavar="RHINO_HWND")
    args = parser.parse_args()
    if args.start is not None:
        run(*args.start)
    else:
        rhino = args.toggle
        if not USER.IsWindow(rhino) or _exe(_pid(rhino)) != RHINO_EXE:
            raise ValueError("Rhino window not found")
        with socket.create_connection(("127.0.0.1", _port(rhino)), timeout=2) as client:
            client.sendall(b"toggle")
            print(client.recv(4096).decode("utf-8"))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        print("Error: " + str(error))
        sys.exit(1)