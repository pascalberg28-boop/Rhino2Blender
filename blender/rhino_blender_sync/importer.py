"""Staged glTF import with cleanup limited to newly imported resources."""

import bpy
import bmesh
import os
import json

from . import glb_repair, hierarchy, materials


def _snapshot():
    return (set(bpy.data.objects), set(bpy.data.collections),
            set(bpy.data.meshes), set(bpy.data.materials), set(bpy.data.images))


def _clear_failed_import(before, keep_objects=()):
    objects, collections, meshes, materials, images = before
    new_objects = set(bpy.data.objects) - objects - set(keep_objects)
    for obj in set(bpy.data.objects) & objects:
        if obj.parent in new_objects:
            world = obj.matrix_world.copy()
            obj.parent = None
            obj.matrix_world = world
    for obj in new_objects:
        bpy.data.objects.remove(obj, do_unlink=True)
    for group in set(bpy.data.collections) - collections:
        bpy.data.collections.remove(group, do_unlink=True)
    for store, originals in ((bpy.data.meshes, meshes),
                             (bpy.data.materials, materials),
                             (bpy.data.images, images)):
        for resource in set(store) - originals:
            if resource.users == 0:
                store.remove(resource)


def _weld_imported_meshes(objects):
    """Weld each newly imported mesh datablock once, preserving loop attributes."""
    meshes = {obj.data for obj in objects if obj.type == "MESH"}
    for mesh in meshes:
        bm = bmesh.new()
        try:
            bm.from_mesh(mesh)
            old_count = len(bm.verts)
            bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=0.000001)
            if len(bm.verts) != old_count:
                bm.to_mesh(mesh)
                mesh.update()
        finally:
            bm.free()


def _clear_imported_custom_normals(objects, existing_meshes):
    """Clear custom normals once per new mesh without changing other mesh data."""
    processed = set()
    for obj in objects:
        if obj.type != "MESH":
            continue
        mesh = obj.data
        if mesh in existing_meshes or mesh in processed:
            continue
        processed.add(mesh)
        if mesh.has_custom_normals:
            with bpy.context.temp_override(
                    object=obj, active_object=obj,
                    selected_objects=[obj], selected_editable_objects=[obj]):
                result = bpy.ops.mesh.customdata_custom_splitnormals_clear()
            if "FINISHED" not in result:
                raise RuntimeError("Could not clear custom normals on " + mesh.name)


def _add_displacement_subdivision(objects):
    """Add adaptive subdivision only where an active displacement is linked."""
    for obj in objects:
        if obj.type != "MESH":
            continue
        if not any(material and material.use_nodes and any(
                node.type == "OUTPUT_MATERIAL" and node.is_active_output
                and any(link.from_node.type == "DISPLACEMENT" and any(
                    height.from_node.type == "TEX_IMAGE" and height.from_node.image
                    for height in link.from_node.inputs["Height"].links)
                    for link in node.inputs["Displacement"].links)
                for node in material.node_tree.nodes)
                for slot in obj.material_slots for material in [slot.material]):
            continue
        modifier = obj.modifiers.new(name="Rhino Displacement Subdivision", type="SUBSURF")
        modifier.subdivision_type = "SIMPLE"
        modifier.use_adaptive_subdivision = True
        modifier.show_viewport = False
        modifier.show_render = False


def import_transfer(path, transfer_id, mode="sync"):
    if mode not in ("sync", "push", "blocks"):
        raise ValueError("Unsupported Blender transfer mode")
    instances_path = os.path.join(os.path.dirname(path), "instances.json")
    instances = None
    selected_definitions = None
    if os.path.isfile(instances_path):
        with open(instances_path, encoding="utf-8") as source:
            payload = json.load(source)
        if payload.get("version") != 1:
            raise ValueError("Unsupported block instance metadata")
        instances = hierarchy.placement_rows(payload, bpy.context.scene)
        if mode == "blocks" and "definitions" in payload:
            selected_definitions = payload["definitions"]
            if (not isinstance(selected_definitions, list) or not selected_definitions
                    or any(not isinstance(name, str) or not name for name in selected_definitions)
                    or len(selected_definitions) != len(set(selected_definitions))):
                raise ValueError("Invalid selected block definitions")
    if mode == "blocks" and instances is None:
        raise ValueError("Block update requires Rhino instance transforms")
    if mode == "blocks" and selected_definitions is None:
        raise ValueError("Block update requires selected block definitions")
    block_targets = None
    if mode == "blocks":
        root = bpy.context.scene.collection.children.get(hierarchy.ROOT_NAME)
        block_targets = {obj for obj in root.all_objects
                         if obj.type == "EMPTY" and obj.get("instanceOf") in selected_definitions} if root else set()
        available = {obj.get("instanceOf") for obj in block_targets}
        missing = sorted(set(selected_definitions) - available)
        if missing:
            print("RhinoBlenderSync: blocks not present in Blender (skipped): " + ", ".join(missing))
        if not block_targets:
            print("RhinoBlenderSync: no selected blocks to update; source GLB import skipped")
            return
    import_path, temporary = glb_repair.repair(path)
    before = _snapshot()
    # Capture concrete old objects before the glTF import: newly pushed blocks
    # must never become update targets merely by entering RHINO SYNC.
    old_root = bpy.context.scene.collection.children.get(hierarchy.ROOT_NAME)
    old_blocks = {obj for obj in old_root.all_objects
                  if obj.type == "EMPTY" and obj.get("instanceOf")} if mode == "push" and old_root else set()
    stage = bpy.data.collections.new("_RHINO_SYNC_STAGING")
    bpy.context.scene.collection.children.link(stage)
    try:
        result = bpy.ops.import_scene.gltf(
            filepath=import_path,
            merge_vertices=True,
            import_pack_images=True,
            import_scene_as_collection=True,
            import_scene_extras=True,
        )
        if "FINISHED" not in result:
            raise RuntimeError("glTF import did not finish")
        objects = set(bpy.data.objects) - before[0]
        collections = set(bpy.data.collections) - before[1] - {stage}
        if not any(obj.type != "EMPTY" for obj in objects):
            raise ValueError("GLB contains no renderable objects")
        if mode != 'blocks' and instances is not None:
            hierarchy.place_imported(objects, instances)
        _weld_imported_meshes(objects)
        _clear_imported_custom_normals(objects, before[2])
        materials.reconcile(path, objects, set(bpy.data.materials) - before[3],
                            set(bpy.data.images) - before[4])
        _add_displacement_subdivision(objects)
        if mode == "blocks":
            kept = hierarchy.update_blocks(bpy.context.scene, objects, instances,
                                            targets=block_targets)
            _clear_failed_import(before, kept)
        else:
            hierarchy.rebuild(stage, objects, collections)
        if mode == "push":
            definition_path = os.path.join(os.path.dirname(path), "definitions.glb")
            incoming_names = {obj.get("instanceOf") for obj in objects & set(bpy.data.objects)
                              if obj.type == "EMPTY" and obj.get("instanceOf")}
            update_targets = {obj for obj in old_blocks if obj.get("instanceOf") in incoming_names}
            if os.path.isfile(definition_path) and update_targets:
                if instances is None:
                    raise ValueError("Neutral block update requires Rhino instance transforms")
                definition_before = _snapshot()
                neutral_path, neutral_temporary = glb_repair.repair(definition_path)
                try:
                    result = bpy.ops.import_scene.gltf(
                        filepath=neutral_path, merge_vertices=True,
                        import_pack_images=True, import_scene_as_collection=True,
                        import_scene_extras=True)
                    if "FINISHED" not in result:
                        raise RuntimeError("Neutral block import did not finish")
                    neutral = set(bpy.data.objects) - definition_before[0]
                    if not any(obj.get("instanceOf") for obj in neutral):
                        raise ValueError("Neutral GLB contains no block definitions")
                    _weld_imported_meshes(neutral)
                    _clear_imported_custom_normals(neutral, definition_before[2])
                    materials.reconcile(definition_path, neutral,
                                        set(bpy.data.materials) - definition_before[3],
                                        set(bpy.data.images) - definition_before[4])
                    _add_displacement_subdivision(neutral)
                    hierarchy.push(bpy.context.scene, stage)
                    kept = hierarchy.update_blocks(
                        bpy.context.scene, neutral, instances, targets=update_targets)
                    _clear_failed_import(definition_before, kept)
                finally:
                    if neutral_temporary is not None and os.path.exists(neutral_temporary):
                        os.unlink(neutral_temporary)
            else:
                hierarchy.push(bpy.context.scene, stage)
                if update_targets:
                    print("RhinoBlenderSync: no neutral definition; old blocks unchanged")
                else:
                    print("RhinoBlenderSync: no previous matching blocks; neutral import skipped")
        elif mode == "sync":
            hierarchy.commit(bpy.context.scene, stage, transfer_id)
    except Exception:
        # A push may already have linked objects to existing layer collections.
        # Do not delete those objects during failure cleanup: that would mutate
        # a committed push. Report the failure instead.
        pushed = mode == "push" and any(
            any(group in before[1] for group in obj.users_collection)
            for obj in (set(bpy.data.objects) - before[0]))
        root = bpy.context.scene.collection.children.get(hierarchy.ROOT_NAME)
        committed = root is not None and any(
            group.get(hierarchy.OWNER_KEY) == transfer_id for group in root.children)
        committed |= root is not None and any(
            obj.get(hierarchy.OWNER_KEY) == transfer_id for obj in root.objects)
        if not committed and not pushed:
            _clear_failed_import(before)
        raise
    finally:
        if temporary is not None and os.path.exists(temporary):
            os.unlink(temporary)