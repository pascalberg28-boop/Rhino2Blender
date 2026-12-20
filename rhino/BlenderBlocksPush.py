"""Update existing Blender blocks from one temporary Rhino instance per definition."""

import Rhino
import System
from rhino_blender_sync import exporter, materials, transport, block_definitions


def main():
    try:
        reload(exporter)
        reload(materials)
        reload(transport)
        reload(block_definitions)
    except NameError:
        import importlib
        importlib.reload(exporter)
        importlib.reload(materials)
        importlib.reload(transport)
        importlib.reload(block_definitions)
    doc = Rhino.RhinoDoc.ActiveDoc
    getter = Rhino.Input.Custom.GetObject()
    getter.SetCommandPrompt("Select block instances to update in Blender")
    getter.GeometryFilter = Rhino.DocObjects.ObjectType.InstanceReference
    getter.EnablePreSelect(True, True)
    getter.EnablePostSelect(True)
    if getter.GetMultiple(1, 0) != Rhino.Input.GetResult.Object:
        print("BlenderBlocksPush: cancelled; no block instances selected")
        return
    definitions = {}
    for reference in getter.Objects():
        obj = doc.Objects.FindId(reference.ObjectId)
        if isinstance(obj, Rhino.DocObjects.InstanceObject):
            definition = obj.InstanceDefinition
            if definition is not None and not definition.IsDeleted:
                definitions[definition.Name] = definition
    if not definitions:
        print("BlenderBlocksPush: no valid block instances selected")
        return
    temporary = []
    directory = None
    try:
        for definition in definitions.values():
            object_id = doc.Objects.AddInstanceObject(
                definition.Index, Rhino.Geometry.Transform.Identity)
            if object_id == System.Guid.Empty:
                raise RuntimeError("Cannot create temporary block: " + definition.Name)
            temporary.append(object_id)
        if not temporary:
            print("BlenderBlocksPush: no block definitions to export")
            return
        transfer_id, directory, path = transport.new_transfer()
        payload = materials.collect(doc, temporary, directory)
        exporter.export_selected(doc, temporary, path)
        block_definitions.write_instances(doc, directory, temporary,
                                          clean_instances=True, names=definitions)
        transport.publish(transfer_id, directory, path,
                          payload if payload["materials"] else None, mode="blocks")
        print("BlenderBlocksPush: published {} block definitions (transfer {}).".format(
            len(temporary), transfer_id))
    except Exception as error:
        if directory is not None:
            transport.abort(directory)
        print("BlenderBlocksPush: export failed: " + str(error))
    finally:
        for object_id in temporary:
            doc.Objects.Delete(object_id, True)
        doc.Views.Redraw()


if __name__ == "__main__":
    main()