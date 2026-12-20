"""SHoP selected GLB export; restore original selection afterward."""

import Rhino
import System


def choose_objects():
    getter = Rhino.Input.Custom.GetObject()
    getter.SetCommandPrompt("Select objects to synchronize with Blender")
    getter.EnablePreSelect(True, True)
    getter.EnablePostSelect(True)
    result = getter.GetMultiple(1, 0)
    if result != Rhino.Input.GetResult.Object:
        return None
    return [ref.ObjectId for ref in getter.Objects()]


def affine_instance_transform(obj):
    """Return an exact affine copy of a block placement, never edit the original."""
    transform = obj.InstanceXform
    transform.Affineize()
    if not transform.IsValid or not transform.IsAffine:
        raise ValueError("Invalid block transform: {} ({})".format(
            obj.InstanceDefinition.Name, obj.Id))
    return transform


def export_selected(doc, object_ids, path, clean_instances=False):
    original = [obj.Id for obj in doc.Objects.GetSelectedObjects(False, False)]
    temporary = []
    try:
        doc.Objects.UnselectAll()
        count = 0
        for object_id in object_ids:
            obj = doc.Objects.FindId(object_id)
            if clean_instances and isinstance(obj, Rhino.DocObjects.InstanceObject):
                transform = affine_instance_transform(obj)
                if not obj.InstanceXform.IsAffine:
                    # The SHoP writer reads actual document objects, not a
                    # replacement matrix. Keep the Rhino original and its ID.
                    attributes = obj.Attributes.Duplicate()
                    attributes.ObjectId = System.Guid.Empty
                    replacement = doc.Objects.AddInstanceObject(
                        obj.InstanceDefinition.Index, transform, attributes)
                    if replacement == System.Guid.Empty:
                        raise RuntimeError("Cannot create affine export instance: " + str(object_id))
                    temporary.append(replacement)
                    obj = doc.Objects.FindId(replacement)
            if obj is not None and obj.Select(True) > 0:
                count += 1
        if count != len(object_ids):
            raise RuntimeError("Not all requested objects could be selected")
        # Rhino's command-line Export uses the enabled SHoP .glb file type.
        if not Rhino.RhinoApp.RunScript('_-Export "{}" _Enter'.format(path), False):
            raise RuntimeError("SHoP GLB export failed")
    finally:
        doc.Objects.UnselectAll()
        for object_id in temporary:
            doc.Objects.Delete(object_id, True)
        for object_id in original:
            obj = doc.Objects.FindId(object_id)
            if obj is not None:
                obj.Select(True)
        doc.Views.Redraw()