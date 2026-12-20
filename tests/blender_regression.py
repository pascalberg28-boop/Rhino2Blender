"""Factory Blender only. Supply a private fixture root after -- (see validation skill)."""
import json
import sys
import tempfile
import shutil
from pathlib import Path
import bpy

assert bpy.app.background and '--factory-startup' in sys.argv and not bpy.data.filepath
base = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(base/'blender'))
from rhino_blender_sync import importer, materials, transport

fixture = Path(sys.argv[sys.argv.index('--') + 1])
assert Path(importer.__file__).resolve().is_relative_to(base)
scene = bpy.context.scene
permanent = bpy.data.collections.new('PERMANENT')
scene.collection.children.link(permanent)
control = bpy.data.objects.new('Control', None)
permanent.objects.link(control)


def run(mode):
    folder = fixture/mode
    msg = json.loads((folder/'manifest.json').read_text())
    path = transport.validate(str(folder), msg)
    if msg['mode'] == 'materials':
        materials.update_only(path)
    else:
        importer.import_transfer(path, msg['transfer_id'], mode=mode)
    bpy.context.view_layer.update()
    assert list(permanent.objects) == [control]
    return list(scene.collection.children['RHINO SYNC'].all_objects)


def resources():
    return tuple({item.as_pointer() for item in store} for store in (bpy.data.materials, bpy.data.images))


def check_placements(objects, copies):
    rows = json.loads((fixture/'sync/instances.json').read_text())
    scale = rows['meters_per_unit'] / scene.unit_settings.scale_length
    for row in rows['instances']:
        m = row['matrix']
        matches = [o for o in objects if o.get('instanceOf') == row['name'] and
                   all(abs(o.matrix_world[i][j] - m[i][j]*(scale if j == 3 else 1)) < .0001
                       for i in range(3) for j in range(4))]
        assert len(matches) == copies, (row['name'], len(matches), copies)


objects = run('sync')
initial = resources()
check_placements(objects, 1)
shader = next(m for m in bpy.data.materials if m.get(materials.ID_KEY))
marker = shader.node_tree.nodes.new('ShaderNodeValue')
marker.name = 'Keep this custom node'
marker.outputs[0].default_value = 0.375
for i in range(9):
    objects = run('sync')
    assert resources() == initial, i
    check_placements(objects, 1)
print('TEN SYNC PASS', len(initial[0]), len(initial[1]), sum(bool(i.packed_file) for i in bpy.data.images))

for mode in ('push', 'blocks'):
    # Simulate stale assignments and UVs on every current instance. Expect
    # definition replacement, not just correct attributes on newly pushed objects.
    parents = [o for o in objects if o.get('instanceOf') and not o.parent]
    assert parents
    for obj in objects:
        if obj.type == 'MESH':
            obj.data.materials.clear()
            obj.data.uv_layers.active.data[0].uv = (9999, 9999)
    objects = run(mode)
    check_placements(objects, 2)
    for parent in parents:
        meshes = [child for child in parent.children_recursive if child.type == 'MESH']
        assert meshes and all(m.material_slots and m.material_slots[0].material for m in meshes)
        assert all(m.data.uv_layers.active.data[0].uv.x != 9999 for m in meshes)
    assert resources() == initial
    assert shader.node_tree.nodes[marker.name].outputs[0].default_value == 0.375
    print(mode, 'PASS', len(parents))
with tempfile.TemporaryDirectory() as tmp:
    # A new material identity with identical channel bytes should create
    # a shader, but must not allocate another image.
    path = Path(tmp)/'scene.glb'
    shutil.copyfile(fixture/'sync/scene.glb', path)
    payload = json.loads((fixture/'sync/materials.json').read_text())
    old_id = shader[materials.ID_KEY]
    for item in payload['materials']:
        if item['id'] == old_id:
            item['id'] = 'test-new-id'
    for entry in payload['assignments']:
        if entry['material_id'] == old_id:
            entry['material_id'] = 'test-new-id'
    # Distinct display name avoids a deliberate same-name identity conflict.
    shader[materials.NAME_KEY] = shader.name = 'Edited local shader'
    (Path(tmp)/'materials.json').write_text(json.dumps(payload))
    importer.import_transfer(str(path), 'additional', mode='sync')
    assert resources()[1] == initial[1]
    assert len(resources()[0]) == len(initial[0]) + 1
    new = next(m for m in bpy.data.materials if m.get(materials.ID_KEY) == 'test-new-id')
    assert any(n.type == 'TEX_IMAGE' and n.image for n in new.node_tree.nodes)
    print('SHARED IMAGE PASS')
run('materials')
updated = resources()
run('materials')
assert resources() == updated
print('MATERIAL REPEAT PASS', len(updated[0]), len(updated[1]))