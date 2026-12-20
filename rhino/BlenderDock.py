"""Load the Blender workspace and dock Blender over the active Rhino viewport."""

from Rhino import RhinoApp

WINDOW_LAYOUT = "01 BlenderDock"

def main():
    import blender_viewport_listener
    listener = blender_viewport_listener.current()
    if listener is None:
        print("BlenderDock: No BlenderStart listener is running; restart Blender via BlenderStart.")
        return
    if not listener.docked:
        # Rhino may prompt to save a modified current layout; do not dismiss it
        # automatically. RunScript returns false if the restore is cancelled.
        if not RhinoApp.RunScript('_-WindowLayout "{}" _Enter'.format(WINDOW_LAYOUT), False):
            print("BlenderDock: Window Layout '{}' was not loaded.".format(WINDOW_LAYOUT))
            return
    print("BlenderDock: " + listener.toggle_dock())


if __name__ == "__main__":
    main()