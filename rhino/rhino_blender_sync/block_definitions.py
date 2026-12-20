"""Export neutral block definitions and Rhino's per-instance transforms."""

import json
import math
import os

import Rhino
import System

from . import exporter


def write_instances(doc, directory, excluded=(), clean_instances=False, names=None):
    entries = []
    excluded = set(excluded)
    selected_names = set(names) if names is not None else None
    for obj in doc.Objects:
        if obj.Id in excluded:
            continue
        if not isinstance(obj, Rhino.DocObjects.InstanceObject):
            continue
        definition = obj.InstanceDefinition
        if definition is None or definition.IsDeleted:
            continue
        if selected_names is not None and definition.Name not in selected_names:
            continue
        transform = (exporter.affine_instance_transform(obj) if clean_instances
                     else obj.InstanceXform)
        matrix = [[float(getattr(transform, "M{}{}".format(i, j)))
                   for j in range(4)] for i in range(4)]
        if not all(not math.isnan(v) and not math.isinf(v)
                   for row in matrix for v in row):
            continue
        entries.append({"id": str(obj.Id), "name": definition.Name,
                        "matrix": matrix})
    payload = {"version": 1, "instances": entries}
    if selected_names is not None:
        payload["definitions"] = sorted(selected_names)
    with open(os.path.join(directory, "instances.json"), "w") as stream:
        json.dump(payload, stream, allow_nan=False)


def export_neutral(doc, selected_ids, path):
    """Export each selected top-level definition once, at the world origin."""
    names = set()
    temporary = []
    try:
        for object_id in selected_ids:
            obj = doc.Objects.FindId(object_id)
            if not isinstance(obj, Rhino.DocObjects.InstanceObject):
                continue
            definition = obj.InstanceDefinition
            if definition is None or definition.Name in names:
                continue
            names.add(definition.Name)
            new_id = doc.Objects.AddInstanceObject(
                definition.Index, Rhino.Geometry.Transform.Identity)
            if new_id == System.Guid.Empty:
                raise RuntimeError("Cannot export block definition: " + definition.Name)
            temporary.append(new_id)
        if temporary:
            exporter.export_selected(doc, temporary, path)
        return len(temporary)
    finally:
        for object_id in temporary:
            doc.Objects.Delete(object_id, True)
        doc.Views.Redraw()