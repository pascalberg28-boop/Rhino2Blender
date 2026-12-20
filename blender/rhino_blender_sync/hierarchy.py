"""Convert Rhino layers to collections; push additions or replace the sync tree."""

import bpy
import math
from collections import defaultdict
from mathutils import Matrix

ROOT_NAME = "RHINO SYNC"
OWNER_KEY = "rhino_sync_transfer_id"
LAYER_KEY = "rhino_sync_layer_name"


def ensure_root(scene):
    """Use the user's startup collection; never replace it or its settings."""
    root = scene.collection.children.get(ROOT_NAME)
    if root is not None:
        return root
    # Do not silently link a collection from another scene with the same name.
    root = bpy.data.collections.new(ROOT_NAME)
    scene.collection.children.link(root)
    return root


def _tree(collection):
    yield collection
    for child in list(collection.children):
        yield from _tree(child)


def _move(obj, destination):
    world = obj.matrix_world.copy()
    for collection in list(obj.users_collection):
        collection.objects.unlink(obj)
    destination.objects.link(obj)
    obj.matrix_world = world


def rebuild(stage, imported_objects, imported_collections):
    """Replace layer empties with nested collections without changing world coordinates."""
    imported = set(imported_objects)
    # SHoP marks block-instance nodes (including nested blocks) in glTF extras.
    # Only layer nodes become collections; block origins remain real empties.
    empties = {obj for obj in imported if obj.type == "EMPTY" and not obj.get("instanceOf")}
    levels = {}

    def destination(obj):
        parent = obj.parent
        if parent in empties:
            if parent not in levels:
                container = destination(parent)
                layer = bpy.data.collections.new(parent.get("gltf_node_name", parent.name))
                layer[LAYER_KEY] = parent.get("gltf_node_name", parent.name)
                container.children.link(layer)
                levels[parent] = layer
            return levels[parent]
        if parent in imported:
            return destination(parent)
        return stage

    for obj in imported - empties:
        _move(obj, destination(obj))
    for empty in empties:
        if empty not in levels:
            container = destination(empty)
            layer = bpy.data.collections.new(empty.get("gltf_node_name", empty.name))
            layer[LAYER_KEY] = empty.get("gltf_node_name", empty.name)
            container.children.link(layer)
            levels[empty] = layer
    for empty in empties:
        for child in list(empty.children):
            world = child.matrix_world.copy()
            child.parent = None
            child.matrix_world = world
        bpy.data.objects.remove(empty, do_unlink=True)
    for collection in list(imported_collections):
        if collection.name in bpy.data.collections and not collection.all_objects:
            bpy.data.collections.remove(collection, do_unlink=True)


def remove_owned(collection):
    """Delete an owned tree but leave objects linked to any external collection."""
    tree = list(_tree(collection))
    owned = set(tree)
    objects = {obj for group in tree for obj in group.objects}
    removable = {obj for obj in objects
                 if all(group in owned for group in obj.users_collection)}
    for obj in bpy.data.objects:
        if obj not in removable and obj.parent in removable:
            world = obj.matrix_world.copy()
            obj.parent = None
            obj.matrix_world = world
    for obj in objects:
        if obj in removable:
            bpy.data.objects.remove(obj, do_unlink=True)
        else:
            for group in tree:
                if obj in group.objects.values():
                    group.objects.unlink(obj)
    for group in reversed(tree):
        bpy.data.collections.remove(group, do_unlink=True)


def _retire_direct(root, transfer_id):
    for obj in list(root.objects):
        if obj.get(OWNER_KEY) != transfer_id:
            continue
        if len(obj.users_collection) > 1:
            root.objects.unlink(obj)
        else:
            # Keep external children of this object and their world transforms.
            for child in list(obj.children):
                if any(c is not root for c in child.users_collection):
                    world = child.matrix_world.copy()
                    child.parent = None
                    child.matrix_world = world
            bpy.data.objects.remove(obj, do_unlink=True)


def _normalize_names(children):
    """Restore Blender's temporary .001 collision suffix after deleting old layers."""
    for child in children:
        for group in _tree(child):
            base, sep, suffix = group.name.rpartition(".")
            if (sep and len(suffix) == 3 and suffix.isdigit()
                    and bpy.data.collections.get(base) is None):
                group.name = base


def commit(scene, stage, transfer_id):
    root = ensure_root(scene)
    old_groups = [group for group in root.children if group is not stage]
    new_groups = list(stage.children)
    new_objects = list(stage.objects)

    # Publish only after validation. The staging collection stays linked to the
    # scene until all the new objects have a permanent owner.
    for group in new_groups:
        root.children.link(group)
        group[OWNER_KEY] = transfer_id
        for layer in _tree(group):
            layer.color_tag = root.color_tag
    for obj in new_objects:
        root.objects.link(obj)
        obj[OWNER_KEY] = transfer_id
    for group in old_groups:
        if group.users > 1:
            # This collection is also linked outside RHINO SYNC. Removing the
            # datablock would destroy that independent hierarchy as well.
            root.children.unlink(group)
        else:
            remove_owned(group)
    # RHINO SYNC is a dedicated pipeline area. Remove all direct objects too,
    # including those from previous pushes and untagged/legacy imports.
    for obj in list(root.objects):
        if obj not in new_objects:
            if len(obj.users_collection) > 1:
                root.objects.unlink(obj)
            else:
                for child in list(obj.children):
                    if any(c is not root for c in child.users_collection):
                        world = child.matrix_world.copy()
                        child.parent = None
                        child.matrix_world = world
                bpy.data.objects.remove(obj, do_unlink=True)
    for group in new_groups:
        stage.children.unlink(group)
    for obj in new_objects:
        stage.objects.unlink(obj)
    bpy.data.collections.remove(stage, do_unlink=True)
    _normalize_names(new_groups)


def _block_meshes(block):
    """Match mesh nodes by their path within a named block definition."""
    result = {}
    ambiguous = False

    def walk(parent, path):
        nonlocal ambiguous
        for child in parent.children:
            name = child.get("gltf_node_name", child.name)
            # Blender adds numeric suffixes when a pushed object collides.
            base, dot, suffix = name.rpartition(".")
            if dot and len(suffix) == 3 and suffix.isdigit():
                name = base
            key = path + ((child.type, child.get("instanceOf", name)
                           if child.type == "EMPTY" else name),)
            if child.type == "MESH":
                if key in result:
                    ambiguous = True
                result[key] = child
            walk(child, key)

    walk(block, ())
    return None if ambiguous else result


def placement_rows(payload, scene):
    factor = payload.get('meters_per_unit', 1.0) / scene.unit_settings.scale_length
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError('Invalid instance units')
    for row in payload['instances']:
        m = row['matrix']
        if (len(m) != 4 or any(len(r) != 4 for r in m) or
                not all(math.isfinite(x) for r in m for x in r) or m[3] != [0, 0, 0, 1]):
            raise ValueError('Invalid affine matrix for ' + row['name'])
        for r in m[:3]:
            r[3] *= factor
    return payload['instances']


def place_imported(objects, instances):
    by_name = defaultdict(list)
    for row in instances:
        if row.get('selected', True):
            by_name[row['name']].append(row)
    groups = defaultdict(list)
    for obj in objects:
        if obj.get('instanceOf') and not any(p.get('instanceOf') for p in _parents(obj)):
            groups[obj['instanceOf']].append(obj)
    bpy.context.view_layer.update()
    for name, targets in groups.items():
        matches = _match_instances(targets, by_name[name])
        if len(matches) != len(targets):
            raise ValueError('Ambiguous incoming block placements: ' + name)
        for target, row in matches.items():
            target.matrix_world = Matrix(row['matrix'])
    bpy.context.view_layer.update()


def update_blocks(scene, imported_objects, instances=None, excluded=(), targets=None):
    """Replace contents by definition name, retaining unmatched placements.

    When targets is supplied, only objects present before the current push
    may be updated. The blocks-only command keeps its original behavior.
    """
    root = scene.collection.children.get(ROOT_NAME)
    if root is None:
        return set()
    imported = set(imported_objects)
    excluded = set(excluded)
    targets = set(targets) if targets is not None else None
    created = set()
    existing = {}
    for obj in root.all_objects:
        if (obj.type == "EMPTY" and obj.get("instanceOf")
                and obj not in imported and obj not in excluded
                and (targets is None or obj in targets)):
            existing.setdefault(obj["instanceOf"], []).append(obj)
    by_name = defaultdict(list)
    for row in instances or []:
        if len(row.get("matrix", [])) == 4:
            by_name[row["name"]].append(row)
    # Only the exported top-level instance represents each definition. Nested
    # nodes are copied as part of that definition, not processed a second time.
    templates = {}
    for block in imported:
        if block.type == "EMPTY" and block.get("instanceOf"):
            if not any(parent in imported and parent.get("instanceOf")
                       for parent in _parents(block)):
                templates.setdefault(block["instanceOf"], []).append(block)

    # A nested definition is already replaced with its parent. Do not retain
    # references to children that are about to be removed.
    replaced = {obj for name in templates for obj in existing.get(name, [])}
    nested = {o for o in replaced if any(p in replaced for p in _parents(o))}
    for name, candidates in templates.items():
        targets = [o for o in existing.get(name, []) if o not in nested]
        if not targets:
            continue
        if len(candidates) != 1:
            print("RhinoBlenderSync: ambiguous block definition, not updating " + name)
            continue
        source = candidates[0]
        if any(not _block_contents_supported(obj) for obj in [source] + targets):
            print("RhinoBlenderSync: unsupported block contents, not updating " + name)
            continue
        top = [o for o in targets if not any(p.get('instanceOf') for p in _parents(o))]
        matched = _match_instances(top, by_name[name]) if instances is not None else {}
        updated = 0
        for target in targets:
            # Preserve the instance empty, its transform and its collection.
            # Every new child is linked to the same layer as that instance.
            layer = target.users_collection[0]
            old = list(target.children_recursive)
            for child in source.children:
                _copy_block_child(child, target, layer, created)
            if target in matched:
                row = matched[target]
                target.matrix_world = Matrix(row["matrix"])
            for child in reversed(old):
                if child.name in bpy.data.objects:
                    bpy.data.objects.remove(child, do_unlink=True)
            updated += 1
        print("RhinoBlenderSync: updated {} existing instances of {}".format(
            updated, name))
    return created


def _match_instances(targets, rows):
    """Match without guessing when SHoP collapsed several reflected transforms."""
    matches = defaultdict(list)
    used = defaultdict(list)
    by_origin = defaultdict(list)
    for row in rows:
        matrix = row.get("matrix")
        if (len(matrix) != 4 or any(len(axis) != 4 for axis in matrix)
                or not row.get("id")):
            continue
        by_origin[tuple(round(matrix[i][3], 3) for i in range(3))].append(row)
    for target in targets:
        actual = target.matrix_world
        candidates = []
        origin = tuple(round(actual[i][3], 3) for i in range(3))
        # A quick origin lookup handles the common exact case. Boundary
        # rounding still needs the nearby entries for fractional coordinates.
        possible = by_origin.get(origin) or [row for row in rows if all(
            len(row.get("matrix", [])) == 4
            and all(len(axis) == 4 for axis in row["matrix"])
            and abs(actual[i][3] - row["matrix"][i][3]) < .002
            for i in range(3))]
        for row in possible:
            wanted = Matrix(row["matrix"])
            if not all(abs(actual[i][3] - wanted[i][3]) < .002 for i in range(3)):
                continue
            exact = all(abs(actual[i][j] - wanted[i][j]) < .001
                        for i in range(3) for j in range(3))
            baked = any(all(abs(actual[i][j] - wanted[i][j] * signs[j]) < .001
                            for i in range(3) for j in range(3))
                        for signs in ((-1, 1, 1), (1, -1, 1),
                                      (1, 1, -1), (-1, -1, -1)))
            if exact or baked:
                candidates.append(row)
        if len(candidates) > 1:
            exact = [r for r in candidates if all(abs(actual[i][j]-r['matrix'][i][j]) < .001
                                                  for i in range(3) for j in range(3))]
            if exact:
                candidates = exact
        if len(candidates) == 1:
            matches[target].append(candidates[0])
            used[candidates[0]["id"]].append(target)
    result = {target: values[0] for target, values in matches.items()
              if len(used[values[0]["id"]]) == 1}
    if len(result) != len(targets):
        print("RhinoBlenderSync: {} block placements not uniquely matched".format(
            len(targets) - len(result)))
    return result


def _parents(obj):
    parent = obj.parent
    while parent is not None:
        yield parent
        parent = parent.parent


def _block_contents_supported(block):
    return all(child.type == "MESH" or
               (child.type == "EMPTY" and child.get("instanceOf"))
               and _block_contents_supported(child)
               for child in block.children)


def _copy_block_child(source, parent, layer, created):
    clone = source.copy()
    layer.objects.link(clone)
    created.add(clone)
    clone.parent = parent
    # Copy the local child transform, not its world matrix: the target's
    # existing block origin (including its individual rotation) stays intact.
    clone.matrix_parent_inverse = source.matrix_parent_inverse.copy()
    clone.matrix_basis = source.matrix_basis.copy()
    for child in source.children:
        _copy_block_child(child, clone, layer, created)


def push(scene, stage):
    """Append staged objects by complete layer path; update matching blocks."""
    root = ensure_root(scene)
    incoming_objects = set(stage.all_objects)

    def matching(parent, incoming):
        name = incoming.get(LAYER_KEY, incoming.name)
        matches = [child for child in parent.children
                   if child.get(LAYER_KEY, child.name) == name]
        if len(matches) > 1:
            raise ValueError("Ambiguous Rhino layer path: " + name)
        return matches[0] if matches else None

    # Check every existing path before moving any object into it. If a parent
    # exists, newly inserted children will be validated against each other as
    # well, so collisions cannot make a partial push ambiguous.
    def check(parent, incoming):
        target = matching(parent, incoming)
        if target is not None:
            for child in incoming.children:
                check(target, child)

    for child in stage.children:
        check(root, child)

    def destination(parent, source, incoming):
        target = matching(parent, incoming)
        if target is not None:
            for child in list(incoming.children):
                destination(target, incoming, child)
            for obj in list(incoming.objects):
                target.objects.link(obj)
                incoming.objects.unlink(obj)
            bpy.data.collections.remove(incoming, do_unlink=True)
            return target
        parent.children.link(incoming)
        source.children.unlink(incoming)
        for layer in _tree(incoming):
            layer.color_tag = root.color_tag
        return incoming

    for child in list(stage.children):
        destination(root, stage, child)
    for obj in list(stage.objects):
        root.objects.link(obj)
        stage.objects.unlink(obj)
    bpy.data.collections.remove(stage, do_unlink=True)
    return incoming_objects