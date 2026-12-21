import json
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ToolbarTest(unittest.TestCase):
    def test_native_buttons(self):
        spec = json.loads((ROOT / 'manifest.json').read_text(encoding='utf-8'))['rhino']['toolbar']
        lib = ET.parse(ROOT / spec['path']).getroot()
        self.assertEqual(lib.get('guid'), spec['libraryId'])
        bar, = lib.iter('tool_bar')
        self.assertEqual(bar.get('guid'), spec['toolbarId'])
        macros = {m.get('guid'): m for m in lib.iter('macro_item')}
        icons = {i.get('guid'): i for i in lib.iter('icon')}
        buttons = [macros[b.text] for b in bar.iter('left_macro_id')]
        self.assertEqual([m.findtext('script') for m in buttons], spec['buttons'])
        self.assertEqual(len(set(spec['buttons'])), 9)
        self.assertIsNone(bar.find('.//right_macro_id'))
        for macro in buttons:
            name = macro.findtext('script')
            with self.subTest(alias=name):
                icon = icons[macro.get('bitmap_id')]
                image = icon.find('./light/{*}svg/{*}image').get('href')
                self.assertTrue(image.startswith('data:image/png;base64,'))
                source = ET.parse(ROOT / spec['icons'] / (name + '-light_svg.svg'))
                self.assertEqual(source.find('.//{*}image').get('href'), image)