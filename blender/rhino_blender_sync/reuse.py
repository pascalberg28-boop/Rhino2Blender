"""Per-import hooks for Blender 5.2's bundled glTF importer. No global hooks."""
import hashlib
import json
import os
from collections import Counter

import bpy

from . import materials


def digest(data):
    return hashlib.sha256(data).hexdigest()


def packed_cache():
    cache = {}
    for image in bpy.data.images:
        if image.packed_file and not image.is_dirty and image.source == 'FILE' and not image.library:
            key = (digest(image.packed_file.data), image.colorspace_settings.name)
            cache.setdefault(key, image)
    return cache


class Reuse:
    is_critical = True

    def __init__(self, path):
        sidecar = os.path.join(os.path.dirname(path), 'materials.json')
        items = []
        if os.path.isfile(sidecar):
            with open(sidecar, encoding='utf-8') as stream:
                items = json.load(stream)['materials']
        counts = Counter(item['name'] for item in items)
        self.items = {item['name']: item for item in items if counts[item['name']] == 1}
        self.keys = {}
        self.cache = None
        self.hashes = {}

    def image_hash(self, gltf, index):
        from io_scene_gltf2.io.imp.gltf2_io_binary import BinaryData
        if index not in self.hashes:
            self.hashes[index] = digest(BinaryData.get_image_data(gltf, index))
        return self.hashes[index]

    def gather_import_scene_before_hook(self, scene, blender_scene, gltf):
        raw = materials._gltf_document(gltf.filename)
        counts = Counter(m.name for m in gltf.data.materials or [])
        for index, mat in enumerate(gltf.data.materials or []):
            item = self.items.get(mat.name) if counts[mat.name] == 1 else None
            if item:
                existing, safe = materials._match(item['id'], item['name'])
                if not safe:
                    raise ValueError('Ambiguous Rhino material: ' + item['name'])
            else:
                # SHoP can generate anonymous materials. Never identify them
                # by an unstable NNMat number alone. Include referenced images.
                def signature(value):
                    if isinstance(value, list):
                        return [signature(v) for v in value]
                    if not isinstance(value, dict):
                        return value
                    result = {k: signature(v) for k, v in value.items()}
                    if 'index' in value:
                        tex = raw['textures'][value['index']]
                        result['index'] = self.image_hash(gltf, tex['source'])
                        if 'sampler' in tex:
                            result['sampler'] = raw['samplers'][tex['sampler']]
                    return result
                key = digest(json.dumps(signature(raw['materials'][index]), sort_keys=True).encode())
                self.keys[id(mat)] = key
                candidates = [m for m in bpy.data.materials if m.get('r2b_gltf_key') == key]
                if len(candidates) > 1:
                    raise ValueError('Ambiguous anonymous material: ' + str(mat.name))
                existing = candidates[0] if candidates else None
            if existing:
                mat.blender_material.update({None: existing.name, 'COLOR_0': existing.name})

    def gather_import_material_after_hook(self, mat, vertex_color, result, gltf):
        if id(mat) in self.keys:
            result['r2b_gltf_key'] = self.keys[id(mat)]

    def gather_import_texture_before_hook(self, tex, helper, info, location, label,
                                          color, alpha, is_data, gltf):
        if tex.source is None:
            return
        if self.cache is None:
            self.cache = packed_cache()
        key = self.image_hash(gltf, tex.source), 'Non-Color' if is_data else 'sRGB'
        image = self.cache.get(key)
        gltf.data.images[tex.source].blender_image_name = image.name if image else None

    def gather_import_texture_after_hook(self, tex, tree, helper, info, location, label,
                                         color, alpha, is_data, gltf):
        if tex.source is not None:
            image = bpy.data.images.get(gltf.data.images[tex.source].blender_image_name or '')
            if image:
                self.cache[self.image_hash(gltf, tex.source), image.colorspace_settings.name] = image


def load(path, source):
    from io_scene_gltf2.io.imp.gltf2_io_gltf import glTFImporter
    from io_scene_gltf2.blender.imp.blender_gltf import BlenderGlTF
    props = bpy.ops.import_scene.gltf.get_rna_type().properties
    options = {p.identifier: p.default for p in props if hasattr(p, 'default')}
    options.update(filepath=path, merge_vertices=True, import_pack_images=True,
                   import_scene_as_collection=True, import_scene_extras=True,
                   import_unused_materials=False, import_user_extensions=[Reuse(source)])
    gltf = glTFImporter(path, options)
    try:
        gltf.read()
        gltf.checks()
        BlenderGlTF.create(gltf)
    finally:
        gltf.log.flush()