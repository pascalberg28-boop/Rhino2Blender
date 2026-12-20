"""Start Blender with its default application template and user settings."""

import os
from System.Diagnostics import Process, ProcessStartInfo
from Rhino import RhinoApp


import json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, 'local', 'paths.json')) as stream:
    paths = json.load(stream)
BLENDER_EXE = paths['blender']
WINDOW_CONTROLLER = os.path.join(ROOT, 'core', 'blender_window_controller.py')
PYTHONW = paths['pythonw']


def main():
    try:
        import gh_dock_recovery_listener
        gh_dock_recovery_listener.start()
    except Exception as error:
        # Keep Blender startup independent of the GH panel listener.
        print("BlenderStart: Could not start GH dock recovery: " + str(error))
    if not os.path.isfile(PYTHONW) or not os.path.isfile(WINDOW_CONTROLLER):
        raise IOError('Check local/paths.json and the window controller before launching Blender')
    if not os.path.isfile(BLENDER_EXE):
        print("BlenderStart: Blender executable not found: " + BLENDER_EXE)
        return
    if any(not process.HasExited and process.MainWindowHandle.ToInt64()
           for process in Process.GetProcessesByName("blender")):
        print("BlenderStart: Blender is already running; close its window first.")
        return
    try:
        import blender_viewport_listener
        blender_viewport_listener.ensure_mode()
        from Rhino.ApplicationSettings import CommandAliasList
        floating_alias = 'BlenderFloating'
        floating_macro = '_-RunPythonScript "{}"'.format(
            os.path.join(os.path.dirname(__file__), "BlenderFloating.py"))
        if not CommandAliasList.IsAlias(floating_alias):
            if not CommandAliasList.Add(floating_alias, floating_macro):
                raise RuntimeError("Could not register BlenderFloating command alias")
        elif CommandAliasList.GetMacro(floating_alias) != floating_macro:
            raise RuntimeError("BlenderFloating alias already points to another command")
    except Exception as error:
        print("BlenderStart: Could not prepare BlenderViewport: " + str(error))
        return

    try:
        info = ProcessStartInfo()
        info.FileName = BLENDER_EXE
        info.Arguments = "--app-template default --window-border --window-geometry 100 100 1280 800"
        info.WorkingDirectory = os.path.dirname(BLENDER_EXE)
        info.UseShellExecute = False
        info.CreateNoWindow = True
        process = Process.Start(info)
    except Exception as error:
        print("BlenderStart: Could not start Blender: " + str(error))
        return

    print("BlenderStart: Blender started (PID {}).".format(process.Id))
    try:
        if not os.path.isfile(PYTHONW) or not os.path.isfile(WINDOW_CONTROLLER):
            raise IOError("Blender window controller or Python 3.12 not found")
        controller = ProcessStartInfo()
        controller.FileName = PYTHONW
        controller.Arguments = '-I "{}" --start {} {}'.format(
            WINDOW_CONTROLLER, process.Id, RhinoApp.MainWindowHandle().ToInt64())
        controller.WorkingDirectory = os.path.dirname(WINDOW_CONTROLLER)
        controller.UseShellExecute = False
        controller.CreateNoWindow = True
        Process.Start(controller)
        import blender_viewport_listener
        blender_viewport_listener.start(process.Id)
    except Exception as error:
        print("BlenderStart: Could not set Blender on top: " + str(error))


if __name__ == "__main__":
    main()