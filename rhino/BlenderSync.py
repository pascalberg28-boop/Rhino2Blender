"""Rhino alias entry point: select, export, then publish a GLB transfer."""

import Rhino
import os
from rhino_blender_sync import exporter, transport, materials, block_definitions


def main(mode="sync"):
    # Rhino's IronPython process retains imported modules across alias runs.
    # Reload material collection so a newly deployed scale reader is used by
    # the normal BlenderSync command, not only by isolated Python 3 probes.
    try:
        reload(materials)
        reload(transport)
        reload(block_definitions)
        reload(exporter)
    except NameError:
        import importlib
        importlib.reload(materials)
        importlib.reload(transport)
        importlib.reload(block_definitions)
        importlib.reload(exporter)
    ids = exporter.choose_objects()
    if not ids:
        print("Blender{}: cancelled; no objects exported".format("Push" if mode == "push" else "Sync"))
        return
    transfer_id, directory, partial = transport.new_transfer()
    try:
        doc = Rhino.RhinoDoc.ActiveDoc
        payload = materials.collect(doc, ids, directory)
        exporter.export_selected(doc, ids, partial, clean_instances=True)
        block_definitions.write_instances(doc, directory, clean_instances=True,
                                          selected_ids=ids, only_selected=mode == 'sync')
        if mode == "push":
            block_definitions.export_neutral(
                doc, ids, os.path.join(directory, "definitions.glb"))
        transport.publish(transfer_id, directory, partial,
                          payload if payload["materials"] else None, mode=mode)
    except Exception as error:
        transport.abort(directory)
        print("Blender{}: export failed: {}".format("Push" if mode == "push" else "Sync", error))
        return
    print("Blender{}: published {} objects (transfer {}).".format(
        "Push" if mode == "push" else "Sync", len(ids), transfer_id))


if __name__ == "__main__":
    main()