"""Identify Rhino materials and transfer material-only PBR and displacement data."""

import os
import math
import xml.etree.ElementTree as ET

import Rhino

VERSION = 3


def _warn(message):
    print("BlenderSync materials: " + message)


def _render_material(doc, obj):
    attrs = obj.Attributes
    source = attrs.MaterialSource
    if source == Rhino.DocObjects.ObjectMaterialSource.MaterialFromLayer:
        layer = doc.Layers.FindIndex(attrs.LayerIndex)
        return layer.RenderMaterial if layer is not None else None
    if source == Rhino.DocObjects.ObjectMaterialSource.MaterialFromObject:
        return obj.RenderMaterial
    # Parent/block and other sources cannot safely be reduced to one material.
    _warn("unsupported material source on " + str(obj.Id))
    return None


def _displacement(render):
    name = Rhino.Render.ChildSlotNames.PhysicallyBased.Displacement
    child = render.FindChild(name)
    if child is None or not render.ChildSlotOn(name):
        return None
    if not isinstance(child, Rhino.Render.RenderTexture):
        _warn("unsupported procedural texture in slot " + name)
        return None
    # Read directly from the existing material library, without duplicating
    # the image in the transfer. Blender packs the image during import.
    candidates = [child.Filename]
    try:
        candidates.extend(child.GetEmbeddedFilesList())
    except Exception:
        pass
    path = next((os.path.abspath(candidate) for candidate in candidates
                 if candidate and os.path.isfile(candidate)), None)
    if path is None:
        _warn("displacement library image unavailable: " + str(child.Filename))
        return None
    try:
        simulated = child.SimulatedTexture(Rhino.Render.RenderTexture.TextureGeneration.Disallow, 0, None)
        channel = int(simulated.MappingChannel)
        transform = child.LocalMappingTransform
        matrix = [[float(getattr(transform, "M%d%d" % (i, j))) for j in range(4)]
                  for i in range(4)]
        projection = str(simulated.ProjectionMode)
    except Exception as error:
        _warn("mapping unavailable for " + name + ": " + str(error))
        return None
    result = {"file": path, "channel": channel, "transform": matrix,
              "projection": projection}
    try:
        root = ET.fromstring(str(render.Xml))
        # Rhino's ChildSlotAmount is a separate texture amount (0.1 for the
        # sample rock), NOT the PBR displacement distance (0.001).
        fields = root.find("parameters-v8")
        amount = next((field.text for field in fields
                       if field.get("name") == "pbr-displacement-double-amount"), None) if fields is not None else None
        if amount is None:
            field = root.find("./parameters/pbr-displacement-double-amount")
            amount = field.text if field is not None else None
        if amount is not None:
            value = float(amount)
            if not math.isnan(value) and not math.isinf(value):
                result["scale"] = value
            else:
                _warn("non-finite displacement amount for " + render.Name)
        else:
            _warn("displacement amount missing for " + render.Name)
    except (ValueError, TypeError, ET.ParseError) as error:
        _warn("displacement amount unavailable for " + render.Name + ": " + str(error))
    if "scale" not in result:
        raise ValueError("Rhino displacement scale missing or invalid for " + render.Name)
    return result


def _color(color):
    return [float(color.R), float(color.G), float(color.B), float(color.A)]


def _pbr(render):
    """Use Rhino's simulated material, never export a dummy geometry object."""
    simulated = render.ToMaterial(Rhino.Render.RenderTexture.TextureGeneration.Disallow)
    if simulated is None or not simulated.IsPhysicallyBased:
        _warn("no physical material simulation: " + render.Name)
        return None
    p = simulated.PhysicallyBased
    values = {"base_color": _color(p.BaseColor), "metallic": float(p.Metallic),
              "roughness": float(p.Roughness), "alpha": float(p.Alpha),
              "emission": _color(p.Emission),
              "coat_weight": float(p.Clearcoat),
              "coat_roughness": float(p.ClearcoatRoughness)}
    types = {"base_color": "PBR_BaseColor", "metallic": "PBR_Metallic",
             "roughness": "PBR_Roughness", "emission": "PBR_Emission",
              "alpha": "Opacity", "normal": "Bump"}
    textures = {}
    for channel, texture_type in types.items():
        texture = p.GetTexture(getattr(Rhino.DocObjects.TextureType, texture_type))
        if texture is None or not texture.Enabled:
            continue
        path = texture.FileName
        if not path or not os.path.isfile(path):
            _warn("texture unavailable for " + render.Name + ": " + str(path))
            continue
        # A non-default mapping is deliberately not approximated by a plain UV.
        if channel == 'normal' and 'normalgl' not in os.path.basename(path).lower():
            _warn('unsupported bump or normal convention: ' + render.Name)
            continue
        transform = texture.UvwTransform
        # Rhino can project W to 0 for 2D maps. Only the U,V and
        # homogeneous rows affect the sampled texture coordinates.
        identity = all(abs(float(getattr(transform, "M%d%d" % (i, j))) - float(i == j)) < 1e-6
                       for i in (0, 1, 3) for j in range(4))
        if not identity or str(texture.ProjectionMode).lower() not in (
                "uv", "mapping", "mappingchannel", "none"):
            _warn("unsupported texture mapping for " + render.Name + ": " + channel)
            continue
        textures[channel] = {"file": os.path.abspath(path),
                             "channel": int(texture.MappingChannelId)}
    values["textures"] = textures
    return values


def _item(render, include_pbr=False):
    item = {"id": str(render.Id), "name": render.Name,
            "displacement": _displacement(render)}
    if include_pbr:
        item["pbr"] = _pbr(render)
    return item


def collect_all(doc):
    """Include unassigned render materials and materials on every document object."""
    found = {str(render.Id): render for render in doc.RenderMaterials}
    for obj in doc.Objects:
        render = _render_material(doc, obj)
        if render is not None:
            found[str(render.Id)] = render
    return {"version": VERSION,
            "materials": [_item(render, include_pbr=True) for render in found.values()],
            "assignments": []}


def collect(doc, object_ids, directory):
    """Record object and layer assignments, including selected block contents."""
    materials = {}
    assignments = []
    visited_definitions = set()

    def collect_object(obj):
        render = _render_material(doc, obj)
        if render is not None:
            identifier = str(render.Id)
            if identifier not in materials:
                materials[identifier] = _item(render)
            assignments.append({"object_name": obj.Attributes.Name, "material_id": identifier,
                                "material_name": render.Name})
        if isinstance(obj, Rhino.DocObjects.InstanceObject):
            definition = obj.InstanceDefinition
            if definition is not None and definition.Id not in visited_definitions:
                visited_definitions.add(definition.Id)
                for child in definition.GetObjects():
                    collect_object(child)

    for object_id in object_ids:
        obj = doc.Objects.FindId(object_id)
        if obj is not None:
            collect_object(obj)
    return {"version": VERSION, "materials": list(materials.values()),
            "assignments": assignments}