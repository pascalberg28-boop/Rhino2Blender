"""Run only with --background --factory-startup --disable-autoexec."""
import bpy
import sys
from pathlib import Path

assert bpy.app.background and '--factory-startup' in sys.argv and not bpy.data.filepath
base = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(base/'blender'))
import rhino_blender_sync as addon
from rhino_blender_sync import hierarchy as h

assert Path(addon.__file__).resolve().is_relative_to(base)
addon.register()
assert bpy.app.timers.is_registered(addon._poll)
addon.unregister()
assert not bpy.app.timers.is_registered(addon._poll)
scene = bpy.context.scene
permanent = bpy.data.collections.new('PERMANENT')
scene.collection.children.link(permanent)
root = h.ensure_root(scene)
marker = bpy.data.objects.new('Shared', None)
permanent.objects.link(marker)
root.objects.link(marker)
for i in range(2):
    stage = bpy.data.collections.new('Stage')
    scene.collection.children.link(stage)
    obj = bpy.data.objects.new('Test' + str(i), None)
    obj.scale.x = -1
    stage.objects.link(obj)
    h.commit(scene, stage, str(i))
    bpy.context.view_layer.update()
    assert h.ensure_root(scene) == root and list(root.objects) == [obj]
    assert obj.matrix_world.to_3x3().determinant() < 0
    assert list(permanent.objects) == [marker]
print('R2B BLENDER SMOKE PASS')