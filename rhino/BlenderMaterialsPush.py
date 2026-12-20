"""Rhino alias: update Blender's existing Rhino materials without exporting geometry."""

import Rhino
from rhino_blender_sync import materials, transport


def main():
    try:
        reload(materials)
        reload(transport)
    except NameError:
        import importlib
        importlib.reload(materials)
        importlib.reload(transport)
    transfer_id, directory, partial = transport.new_transfer()
    try:
        payload = materials.collect_all(Rhino.RhinoDoc.ActiveDoc)
        transport.publish(transfer_id, directory, partial, payload, mode="materials")
    except Exception as error:
        transport.abort(directory)
        print("BlenderMaterialsPush: export failed: " + str(error))
        return
    print("BlenderMaterialsPush: published {} materials (transfer {}).".format(
        len(payload["materials"]), transfer_id))


if __name__ == "__main__":
    main()