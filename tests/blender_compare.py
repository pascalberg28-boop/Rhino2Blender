"""Run once per implementation with factory Blender, passing package parent and queue."""
import bpy
import json
from pathlib import Path
import sys

assert bpy.app.background and '--factory-startup' in sys.argv and not bpy.data.filepath
parent, queue = map(Path, sys.argv[sys.argv.index('--') + 1:])
sys.path.insert(0, str(parent))
from rhino_blender_sync import importer, transport

assert Path(transport.__file__).resolve().parent == (parent/'rhino_blender_sync').resolve()
transport.ROOT = str(queue)
[(folder, manifest)] = list(transport.ready_transfers())
path = transport.validate(folder, manifest)
scene = bpy.context.scene
permanent = bpy.data.collections.new('PERMANENT')
scene.collection.children.link(permanent)
marker = bpy.data.objects.new('Control', None)
permanent.objects.link(marker)
results = []
for mode in ('sync', 'sync', 'push'):
    importer.import_transfer(path, manifest['transfer_id'], mode=mode)
    bpy.context.view_layer.update()
    assert list(permanent.objects) == [marker]
    objects = list(scene.collection.children['RHINO SYNC'].all_objects)
    meshes = [o for o in objects if o.type == 'MESH']
    blocks = [o for o in objects if o.get('instanceOf')]
    assert blocks and meshes
    result = dict(mode=mode, blocks=len(blocks), meshes=len(meshes),
                  mirrored=sum(o.matrix_world.to_3x3().determinant() < 0 for o in blocks),
                  faces=sum(len(o.data.polygons) for o in meshes),
                  uv=sum(bool(o.data.uv_layers) for o in meshes),
                  packed=sum(bool(i.packed_file) for i in bpy.data.images))
    print('R2B', result)
    result['geometry'] = sorted((o.type, o.get('instanceOf', ''),
                                 [round(x, 5) for row in o.matrix_world for x in row],
                                 sorted(s.material.name for s in o.material_slots if s.material),
                                 len(o.data.vertices) if o.type == 'MESH' else 0)
                                for o in objects)
    results.append(result)
(queue/'comparison.json').write_text(json.dumps(results, indent=2), encoding='utf-8')