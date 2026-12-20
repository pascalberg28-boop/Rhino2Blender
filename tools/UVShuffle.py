#! python 3
"""Shuffle the position of existing box texture mappings on the dark-wood layer.

Run in Rhino 8 using the UVShuffle alias. The maximum displacement is prompted
in the current document's model units (metres here).
"""

import math
import random

import Rhino
import System


LAYER_PATH = "BLOCKS::3D::HOLZ DUNKEL GLATT"
CHANNEL = 1
DEFAULT_MAX_OFFSET = 0.10  # metres, for Enter at the command-line prompt


def ask_max_offset():
    getter = Rhino.Input.Custom.GetNumber()
    getter.SetCommandPrompt("Maximaler UV-Versatz je Achse (Dokumenteinheiten)")
    getter.SetDefaultNumber(DEFAULT_MAX_OFFSET)
    getter.SetLowerLimit(0.0, False)
    result = getter.Get()
    if result != Rhino.Input.GetResult.Number:
        return None
    value = getter.Number()
    return value if math.isfinite(value) and value >= 0.0 else None


def get_mapping_and_transform(obj):
    # Python.NET needs reflection for RhinoCommon's Transform out parameter.
    overload = next(
        method for method in obj.GetType().GetMethods()
        if method.Name == "GetTextureMapping" and len(method.GetParameters()) == 2
    )
    args = System.Array[System.Object]([System.Int32(CHANNEL), Rhino.Geometry.Transform.Identity])
    mapping = overload.Invoke(obj, args)
    return mapping, args[1]


def shifted_mapping(mapping, dx, dy, dz):
    result = mapping.TryGetMappingBox()
    if not result[0]:
        return None

    _, plane, x_interval, y_interval, z_interval = result
    moved_plane = Rhino.Geometry.Plane(plane)
    moved_plane.Origin = plane.Origin + Rhino.Geometry.Vector3d(dx, dy, dz)
    replacement = Rhino.Render.TextureMapping.CreateBoxMapping(
        moved_plane, x_interval, y_interval, z_interval, mapping.Capped
    )
    if replacement is None:
        return None

    # The box constructor resets these properties; restore them explicitly.
    replacement.UvwTransform = mapping.UvwTransform
    replacement.TextureSpace = mapping.TextureSpace
    replacement.Projection = mapping.Projection
    return replacement


def main(doc, dry_run=False, max_offset=None):
    layers = [
        layer for layer in doc.Layers
        if not layer.IsDeleted and layer.FullPath.casefold() == LAYER_PATH.casefold()
    ]
    if len(layers) != 1:
        raise ValueError("Exactly one target layer expected: " + LAYER_PATH)

    if max_offset is None:
        if dry_run:
            max_offset = DEFAULT_MAX_OFFSET
        else:
            max_offset = ask_max_offset()
            if max_offset is None:
                print("UVShuffle abgebrochen; keine Mappings geaendert.")
                return 0, 0
    if not math.isfinite(max_offset) or max_offset < 0.0:
        raise ValueError("Maximum offset must be a finite nonnegative number")

    objects = [
        obj for obj in doc.Objects
        if obj.Attributes.LayerIndex == layers[0].Index
        and obj.ObjectType == Rhino.DocObjects.ObjectType.Brep
    ]
    rng = random.Random()
    changes = []
    skipped = 0
    for obj in objects:
        mapping, object_transform = get_mapping_and_transform(obj)
        if mapping is None or mapping.MappingType != Rhino.Render.TextureMappingType.BoxMapping:
            skipped += 1
            continue
        offsets = [rng.uniform(-max_offset, max_offset) for _ in range(3)]
        new_mapping = shifted_mapping(mapping, *offsets)
        if new_mapping is None:
            skipped += 1
            continue
        changes.append((obj, new_mapping, object_transform))

    if dry_run:
        print("UVShuffle preview: {} mappings ready, {} skipped; no changes made.".format(
            len(changes), skipped
        ))
        return len(changes), skipped

    if not changes:
        print("UVShuffle: no suitable box mappings found on {}.".format(LAYER_PATH))
        return 0, skipped

    undo_id = doc.BeginUndoRecord("UVShuffle")
    changed = 0
    failed = 0
    try:
        for obj, new_mapping, object_transform in changes:
            # Keep the original per-object mapping transform, too.
            if obj.SetTextureMapping(CHANNEL, new_mapping, object_transform) >= 0:
                changed += 1
            else:
                failed += 1
    finally:
        if undo_id:
            doc.EndUndoRecord(undo_id)
        doc.Views.Redraw()
    print("UVShuffle: {} box mappings shifted (+/- {} document units on X/Y/Z); "
          "{} skipped, {} failed. Undo with Ctrl+Z.".format(
              changed, max_offset, skipped, failed
          ))
    return changed, skipped + failed


if __name__ == "__main__":
    main(globals().get("DOC_OVERRIDE") or Rhino.RhinoDoc.ActiveDoc,
         globals().get("DRY_RUN", False))