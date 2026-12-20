"""Match Rhino material IDs and update their Blender shaders and displacement."""

import json
import math
import os
import re
import struct
from collections import Counter

import bpy


def _warn(message):
    print("RhinoBlenderSync materials: " + message)


def _gltf_document(path):
    with open(path, "rb") as stream:
        header = stream.read(20)
        if len(header) != 20 or header[:4] != b"glTF" or header[16:20] != b"JSON":
            raise ValueError("Invalid GLB JSON chunk")
        length = struct.unpack_from("<I", header, 12)[0]
        return json.loads(stream.read(length).decode("utf-8"))


def _unique_materials(path, objects, imported, assignments):
    """Correlate named GLB nodes -> mesh primitives -> imported objects -> material."""
    gltf = _gltf_document(path)
    names = Counter(a.get("object_name") for a in assignments if a.get("object_name"))
    blender_names = Counter(obj.name for obj in objects)
    nodes = Counter(node.get("name") for node in gltf.get("nodes", []) if "mesh" in node)
    gltf_material_names = Counter(m.get("name") for m in gltf.get("materials", []))
    result = {}
    invalid = set()
    assigned_materials = {}
    by_name = {obj.name: obj for obj in objects}
    for assignment in assignments:
        name = assignment.get("object_name")
        key = assignment["material_id"]
        candidate = None
        if name and names[name] == 1 and nodes[name] == 1 and blender_names[name] == 1:
            node = next(n for n in gltf["nodes"] if n.get("name") == name and "mesh" in n)
            mesh = gltf["meshes"][node["mesh"]]
            indices = {part.get("material") for part in mesh.get("primitives", [])}
            obj = by_name[name]
            if len(indices) == 1 and None not in indices and len(obj.material_slots) == 1:
                index = indices.pop()
                if index < len(gltf.get("materials", [])):
                    material = obj.material_slots[0].material
                    if material in imported:
                        candidate = (material, gltf["materials"][index])
        if candidate is None:
            # Rhino's GLB exporter can omit the object node name. In that case
            # an exact *unique* material name in both files is still safe.
            mat_name = assignment.get("material_name")
            if mat_name and gltf_material_names[mat_name] == 1:
                # Blender adds .001/.002 on repeated sync. Accept that suffix
                # only when the imported material is uniquely identifiable and
                # its suffixed name is not itself a GLB material name.
                matches = [m for m in imported if m.name == mat_name or (
                    re.fullmatch(re.escape(mat_name) + r"\.\d{3}", m.name)
                    and not gltf_material_names[m.name])]
                if len(matches) == 1:
                    candidate = (matches[0], next(
                        m for m in gltf["materials"] if m.get("name") == mat_name))
        if candidate is None:
            continue
        previous = assigned_materials.get(candidate[0])
        if previous is not None and previous != key:
            invalid.add(previous)
            invalid.add(key)
        assigned_materials[candidate[0]] = key
        if key in result and result[key][0] != candidate[0]:
            invalid.add(key)
        else:
            result[key] = candidate
    return {key: value for key, value in result.items() if key not in invalid}


ID_KEY = "rhino_sync_material_id"
NAME_KEY = "rhino_sync_material_name"


def _match(identifier, name, incoming=None):
    """Never claim an unrelated named material; legacy names require Rhino usage."""
    candidates = [m for m in bpy.data.materials if m != incoming and m.get(ID_KEY) == identifier]
    if len(candidates) > 1:
        _warn("multiple materials with Rhino ID " + identifier)
        return None, False
    if candidates:
        return candidates[0], True
    # Never borrow the name of a different identified Rhino material.
    if any(m.get(ID_KEY) and m.get(NAME_KEY) == name and m.get(ID_KEY) != identifier
           for m in bpy.data.materials):
        return None, False
    roots = set()
    for scene in bpy.data.scenes:
        root = scene.collection.children.get("RHINO SYNC")
        if root:
            roots.update(root.all_objects)
    legacy = [m for m in bpy.data.materials if m != incoming and not m.get(ID_KEY)
              and m.name == name and m.users > 0 and any(
                  obj.type == "MESH" and any(slot.material == m for slot in obj.material_slots)
                  for obj in roots)]
    if len(legacy) == 1 and not any(m.name == name and m != legacy[0] and m != incoming
                                     for m in bpy.data.materials):
        return legacy[0], True
    # An untagged existing Blender material is not safe to overwrite.
    collision = any(m.name == name for m in bpy.data.materials if m != incoming)
    return None, not collision


def _copy_nodes(source, target):
    """Replace the Rhino shader inside the same material datablock (slots stay valid)."""
    target.use_nodes = True
    target.surface_render_method = source.surface_render_method
    target.use_transparency_overlap = source.use_transparency_overlap
    target.displacement_method = source.displacement_method
    target.diffuse_color = source.diffuse_color[:]
    nodes = target.node_tree.nodes
    nodes.clear()
    mapping = {}
    for old in source.node_tree.nodes:
        new = nodes.new(old.bl_idname)
        mapping[old] = new
        new.name = old.name
        new.label = old.label
        new.location = old.location[:]
        for prop in old.bl_rna.properties:
            if prop.is_readonly or prop.identifier in ("rna_type", "name", "location", "label",
                                                       "inputs", "outputs", "internal_links", "dimensions"):
                continue
            try:
                setattr(new, prop.identifier, getattr(old, prop.identifier))
            except (AttributeError, TypeError, ValueError):
                pass
        for a, b in zip(old.inputs, new.inputs):
            if hasattr(a, "default_value") and not a.is_linked:
                try:
                    b.default_value = a.default_value[:]
                except (TypeError, AttributeError):
                    try:
                        b.default_value = a.default_value
                    except (TypeError, AttributeError, ValueError):
                        pass
        if old.type == "TEX_IMAGE" and old.image:
            new.image = old.image
            new.interpolation = old.interpolation
            new.extension = old.extension
            new.projection = old.projection
        if old.type == "UVMAP":
            new.uv_map = old.uv_map
        if old.type == "OUTPUT_MATERIAL":
            new.is_active_output = old.is_active_output
    for link in source.node_tree.links:
        a = list(link.from_node.outputs).index(link.from_socket)
        b = list(link.to_node.inputs).index(link.to_socket)
        target.node_tree.links.new(mapping[link.from_node].outputs[a],
                                   mapping[link.to_node].inputs[b])


def _assign_identity(material, item):
    material[ID_KEY] = item["id"]
    material[NAME_KEY] = item["name"]


def _displacement_update(material, item, images, objects=None):
    output = next((node for node in material.node_tree.nodes
                   if node.type == "OUTPUT_MATERIAL" and node.is_active_output), None)
    if output is None:
        return
    links = output.inputs["Displacement"].links
    current = links[0].from_node if len(links) == 1 and links[0].from_node.type == "DISPLACEMENT" else None
    if current and current.label == "Rhino Displacement":
        texture = item.get("displacement")
        if texture is None:
            upstream = [link.from_node for link in current.inputs["Height"].links]
            material.node_tree.nodes.remove(current)
            for node in upstream:
                if node.type == "TEX_IMAGE" and node.label == "Rhino Displacement (library, packed)":
                    material.node_tree.nodes.remove(node)
            return
        scale = texture.get("scale")
        if not isinstance(scale, (int, float)) or not math.isfinite(scale):
            raise ValueError("Invalid Rhino displacement scale")
        if not _safe_mapping(texture):
            _warn("unverified displacement UV mapping: " + item["name"])
            return
        current.inputs["Scale"].default_value = scale
        upstream = [link.from_node for link in current.inputs["Height"].links]
        if upstream and upstream[0].type == "TEX_IMAGE":
            old = upstream[0].image
            if old is None or os.path.normcase(old.filepath_from_user()) != os.path.normcase(texture["file"]):
                image = _image(texture, images)
                if image:
                    upstream[0].image = image
        return
    if item.get("displacement"):
        _displacement_texture(material, item, images, objects)


def reconcile(path, objects, imported_materials, imported_images):
    """Resolve one Rhino ID to one persistent Blender material before publishing geometry."""
    material_path = os.path.join(os.path.dirname(path), "materials.json")
    if not os.path.isfile(material_path):
        return
    with open(material_path, encoding="utf-8") as stream:
        payload = json.load(stream)
    if payload.get("version") not in (2, 3):
        raise ValueError("Unsupported materials.json version")
    used = {slot.material for obj in objects for slot in obj.material_slots if slot.material}
    unique = _unique_materials(path, objects, used & imported_materials,
                               payload.get("assignments", []))
    counts = Counter(item.get("id") for item in payload.get("materials", []))
    items = {item["id"]: item for item in payload.get("materials", [])
             if item.get("id") and counts[item["id"]] == 1}
    for identifier, (incoming, gltf) in unique.items():
        item = items.get(identifier)
        if not item or (gltf.get("name") and gltf["name"] != item["name"]):
            _warn("missing or mismatched Rhino material " + identifier)
            continue
        existing, safe = _match(identifier, item["name"], incoming)
        if not safe:
            _warn("ambiguous material identity: " + item["name"])
            continue
        if existing:
            for obj in objects:
                for slot in obj.material_slots:
                    if slot.material == incoming:
                        slot.material = existing
            if incoming.users == 0:
                bpy.data.materials.remove(incoming)
        else:
            _displacement_update(incoming, item, imported_images, objects)
            _assign_identity(incoming, item)


def _principled(material):
    if not material.use_nodes:
        return None
    output = next((node for node in material.node_tree.nodes
                   if node.type == "OUTPUT_MATERIAL" and node.is_active_output), None)
    if output is None:
        return None
    links = output.inputs["Surface"].links
    return links[0].from_node if len(links) == 1 and links[0].from_node.type == "BSDF_PRINCIPLED" else None


def _safe_mapping(texture):
    identity = [[float(i == j) for j in range(4)] for i in range(4)]
    transform = texture.get("transform")
    return (texture.get("channel") == 1
            and transform is not None
            and all(abs(transform[i][j] - identity[i][j]) < 1e-6
                    for i in range(4) for j in range(4))
            and texture.get("projection", "").lower() in ("uv", "mapping", "mappingchannel", "none"))


def _existing_uv_vector(material, objects=None):
    # Rhino's GLB exporter inserts a V-axis flip in its image mapping nodes.
    # Each GLB image has a separate Mapping node; reuse its output only if
    # every mapping agrees on type, UV set, location, rotation and scale.
    mappings = [node.inputs["Vector"].links[0].from_node
                for node in material.node_tree.nodes
                if node.type == "TEX_IMAGE" and node.image
                and node.inputs["Vector"].is_linked]
    if not mappings:
        # SHoP leaves glTF texture vectors unlinked: Blender then uses the
        # mesh's active UV map. Explicitly name that map for displacement.
        images = [node for node in material.node_tree.nodes
                  if node.type == "TEX_IMAGE" and node.image]
        if not images or any(node.inputs["Vector"].is_linked for node in images):
            return None
        meshes = [obj for obj in (objects if objects is not None else bpy.data.objects)
                  if obj.type == "MESH" and any(slot.material == material
                                                for slot in obj.material_slots)]
        uv_names = {obj.data.uv_layers.active.name if obj.data.uv_layers.active else None
                    for obj in meshes}
        if not meshes and objects is None:
            # Unassigned MaterialsPush material: the empty name follows
            # the active render UV layer of a future mesh.
            return material.node_tree.nodes.new('ShaderNodeUVMap').outputs['UV']
        if len(uv_names) != 1 or None in uv_names:
            return None
        uv = material.node_tree.nodes.new("ShaderNodeUVMap")
        uv.uv_map = uv_names.pop()
        return uv.outputs["UV"]
    if any(n.type != "MAPPING" for n in mappings):
        return None
    def signature(node):
        source = node.inputs["Vector"].links
        if len(source) != 1 or source[0].from_node.type != "UVMAP":
            return None
        return (source[0].from_node.uv_map,
                tuple(node.inputs[key].default_value[:] for key in ("Location", "Rotation", "Scale")))
    first = signature(mappings[0])
    return mappings[0].outputs["Vector"] if first is not None and all(
        signature(node) == first for node in mappings) else None


def _image(texture, imported_images, non_color=True):
    filename = texture.get("file")
    if not isinstance(filename, str) or not filename or not os.path.isabs(filename):
        _warn("texture requires an absolute library image path")
        return None
    from .transport import material_path
    path = material_path(filename)
    if path is None:
        _warn("texture outside the material library: " + filename)
        return None
    if not os.path.isfile(path):
        _warn("missing texture: " + path)
        return None
    from .reuse import digest, packed_cache
    with open(path, 'rb') as stream:
        key = digest(stream.read()), 'Non-Color' if non_color else 'sRGB'
    cached = packed_cache().get(key)
    if cached:
        return cached
    image = bpy.data.images.load(path, check_existing=False)
    imported_images.add(image)
    if non_color:
        image.colorspace_settings.name = "Non-Color"
    image.pack()
    return image


def _update_pbr(material, data, images):
    surface = _principled(material)
    if surface is None:
        _warn("no direct Principled surface: " + material.name)
        return
    colors = (("base_color", "Base Color"), ("emission", "Emission Color"))
    for key, socket in colors:
        if key in data:
            color = data[key]
            if not surface.inputs[socket].is_linked:
                surface.inputs[socket].default_value = tuple(float(c) for c in color)
    for key, socket in (("metallic", "Metallic"), ("roughness", "Roughness"),
                        ("alpha", "Alpha"), ("ior", "IOR"),
                        ("coat_weight", "Coat Weight"),
                        ("coat_roughness", "Coat Roughness")):
        if key in data:
            if not surface.inputs[socket].is_linked:
                surface.inputs[socket].default_value = float(data[key])
    # Explicit MaterialsPush only: retain procedural inputs we cannot identify.
    for key, socket in (("base_color", "Base Color"), ("metallic", "Metallic"),
                        ("roughness", "Roughness"), ("emission", "Emission Color"),
                        ("alpha", "Alpha"), ("normal", "Normal")):
        texture = data.get("textures", {}).get(key)
        if texture is None or texture.get("channel") != 1:
            continue
        dest = surface.inputs[socket]
        if key == 'normal' and dest.is_linked and dest.links[0].from_node.type == 'NORMAL_MAP':
            dest = dest.links[0].from_node.inputs['Color']
        if dest.is_linked and dest.links[0].from_node.type not in ('TEX_IMAGE', 'SEPARATE_COLOR'):
            continue
        image = _image(texture, images, non_color=key not in ("base_color", "emission"))
        if image:
            tree = material.node_tree
            if key == 'normal' and dest == surface.inputs['Normal']:
                normal = tree.nodes.new('ShaderNodeNormalMap')
                tree.links.new(normal.outputs['Normal'], dest)
                dest = normal.inputs['Color']
            current = dest.links[0].from_node if dest.is_linked else None
            if current and current.type == 'TEX_IMAGE' and sum(len(o.links) for o in current.outputs) == 1:
                current.image = image
            else:
                tex = tree.nodes.new('ShaderNodeTexImage')
                tex.image = image
                tree.links.new(tex.outputs['Color'], dest)


def update_only(path):
    """Update identified materials or create missing PBR materials, without geometry."""
    with open(path, encoding="utf-8") as stream:
        payload = json.load(stream)
    if payload.get("version") != 3:
        raise ValueError("Material-only transfer requires material payload version 3")
    ids = Counter(item.get("id") for item in payload.get("materials", []))
    names = Counter(item.get("name") for item in payload.get("materials", []))
    images = set()
    for item in payload.get("materials", []):
        identifier, name = item.get("id"), item.get("name")
        if not identifier or not name or ids[identifier] != 1 or names[name] != 1:
            _warn("ambiguous Rhino material: " + str(name))
            continue
        material, safe = _match(identifier, name)
        if safe and material is None and item.get('pbr'):
            material = bpy.data.materials.new(name)
            material.use_nodes = True
            material.use_fake_user = True
        if not safe or material is None:
            _warn("no uniquely identified existing Rhino material: " + name)
            continue
        if not material.use_nodes or _principled(material) is None:
            _warn("unsupported material shader: " + name)
            continue
        if item.get("pbr"):
            _update_pbr(material, item["pbr"], images)
        _displacement_update(material, item, images)
        _assign_identity(material, item)


def _displacement_texture(m, item, images, objects=None):
    texture = item.get("displacement")
    if texture is None:
        return
    scale = texture.get("scale")
    if not isinstance(scale, (int, float)) or isinstance(scale, bool) or not math.isfinite(scale):
        raise ValueError("Rhino displacement scale missing or invalid for " + str(item.get("name")))
    output = next((node for node in m.node_tree.nodes
                   if node.type == "OUTPUT_MATERIAL" and node.is_active_output), None)
    if output is None or output.inputs["Displacement"].is_linked:
        return
    if not _safe_mapping(texture):
        _warn("unverified displacement UV mapping: " + item["name"])
        return
    vector = _existing_uv_vector(m, objects)
    if vector is None:
        _warn("no unique GLB UV mapping for displacement: " + item["name"])
        return
    image = _image(texture, images)
    if image is None:
        return
    nodes = m.node_tree.nodes
    links = m.node_tree.links
    tex = nodes.new("ShaderNodeTexImage")
    tex.label = "Rhino Displacement (library, packed)"
    tex.image = image
    displacement = nodes.new("ShaderNodeDisplacement")
    displacement.space = "WORLD"
    displacement.inputs["Midlevel"].default_value = 0.0
    displacement.label = "Rhino Displacement"
    displacement.inputs["Scale"].default_value = scale
    links.new(vector, tex.inputs["Vector"])
    links.new(tex.outputs["Color"], displacement.inputs["Height"])
    links.new(displacement.outputs["Displacement"], output.inputs["Displacement"])
    m.displacement_method = "BOTH"
