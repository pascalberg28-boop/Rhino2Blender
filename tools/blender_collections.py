"""Create missing reference collections without moving objects or saving a file."""
import json
from pathlib import Path
import bpy


def ensure(scene, spec):
    parents = {child: parent for parent, children in spec.items() for child in children}
    names = list(spec) + list(parents)
    # Do not silently link another scene's data or accept Blender's .001 suffix.
    for name in names:
        parent = bpy.data.collections.get(parents[name]) if name in parents else scene.collection
        existing = bpy.data.collections.get(name)
        if existing and (not parent or parent.children.get(name) != existing or existing.library):
            raise RuntimeError('Resolve collection conflict first: ' + name)
    for name in names:
        parent = bpy.data.collections[parents[name]] if name in parents else scene.collection
        if name not in parent.children:
            parent.children.link(bpy.data.collections.new(name))
        assert parent.children[name].name == name


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    reference = json.loads((root/'manifest.json').read_text(encoding='utf-8'))['blender']
    ensure(bpy.context.scene, reference['collections'])
    print('Reference hierarchy ready; scene not saved.')