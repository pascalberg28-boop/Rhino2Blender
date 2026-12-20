"""Rhino alias entry point: add selected objects to Blender's RHINO SYNC."""

import BlenderSync


if __name__ == "__main__":
    # Rhino caches imported IronPython modules across command invocations.
    # Ensure this alias calls the deployed shared entry point, not an earlier
    # in-memory BlenderSync.main without its mode argument.
    reload(BlenderSync)
    BlenderSync.main(mode="push")