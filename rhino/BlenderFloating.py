"""Undock Blender and restore the general Rhino window layout."""

from Rhino import RhinoApp

WINDOW_LAYOUT = "00 General"


def main():
    import blender_viewport_listener
    listener = blender_viewport_listener.current()
    if listener is None:
        print("BlenderFloating: No BlenderStart listener is running; restart Blender via BlenderStart.")
        return
    result = listener.floating()
    if result.startswith("Error:"):
        print("BlenderFloating: " + result)
        return
    # Release the overlay before Rhino changes its window layout.
    if not RhinoApp.RunScript('_-WindowLayout "{}" _Enter'.format(WINDOW_LAYOUT), False):
        print("BlenderFloating: " + result + "; Window Layout '{}' was not loaded.".format(WINDOW_LAYOUT))
        return
    print("BlenderFloating: " + result)


if __name__ == "__main__":
    main()