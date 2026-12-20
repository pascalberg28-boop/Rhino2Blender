import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(side):
    path = ROOT/side/'rhino_blender_sync/transport.py'
    spec = importlib.util.spec_from_file_location(side, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Protocol(unittest.TestCase):
    def setUp(self):
        self.tx, self.rx = load('rhino'), load('blender')
        self.assertEqual(self.tx.ROOT, self.rx.ROOT)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tx.ROOT = self.rx.ROOT = tmp.name

    def test_material_relocation(self):
        base = Path(self.rx.ROOT)
        self.rx.PROJECT = str(base)
        old = base/'former'
        new = base/'assets/materials'
        new.mkdir(parents=True)
        self.rx.PREVIOUS_LIBRARY = str(old)
        for folder in (old, new):
            self.assertEqual(Path(self.rx.material_path(str(folder/'maps/a.jpg'))), new/'maps/a.jpg')
        for path in (old/'../outside.jpg', base/'former2/a.jpg', Path('relative.jpg')):
            self.assertIsNone(self.rx.material_path(str(path)))
        self.rx.PREVIOUS_LIBRARY = None
        self.assertIsNone(self.rx.material_path(str(old/'maps/a.jpg')))

    def test_roundtrip(self):
        for mode in ('sync', 'push', 'materials', 'blocks'):
            uid, folder, path = self.tx.new_transfer()
            self.assertFalse(list(self.rx.ready_transfers()))
            if mode != 'materials':
                Path(path).write_bytes(b'glTF' + bytes(8))
            if mode in ('sync', 'push', 'blocks'):
                Path(folder, 'instances.json').write_text('{}')
            self.tx.publish(uid, folder, path, {'version': 3, 'materials': []}, mode)
            [(directory, msg)] = list(self.rx.ready_transfers())
            self.assertEqual(msg['mode'], mode)
            with self.rx.claim(directory) as first, self.rx.claim(directory) as second:
                self.assertTrue(first and not second)
                data = Path(self.rx.validate(directory, msg))
                if mode == 'sync':
                    meta = Path(folder, 'instances.json')
                    meta.write_text('[]')
                    with self.assertRaises(ValueError):
                        self.rx.validate(directory, msg)
                    meta.write_text('{}')
                data.write_bytes(b'bad')
                with self.assertRaises(ValueError):
                    self.rx.validate(directory, msg)
            self.rx.status(directory, msg, 'error')
            self.assertFalse(list(self.rx.ready_transfers()))

    def test_no_incomplete_blocks(self):
        uid, folder, path = self.tx.new_transfer()
        Path(path).write_bytes(b'glTF' + bytes(8))
        with self.assertRaises(ValueError):
            self.tx.publish(uid, folder, path, mode='blocks')
        self.tx.abort(folder)
        self.assertFalse(Path(folder).exists())