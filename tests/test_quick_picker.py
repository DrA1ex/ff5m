"""Typed picker snapshots, bounded icon decoding and per-row failure isolation."""
import base64
import json
import pathlib
import struct
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / '.py/klipper/plugins'))
from feather.quick.picker import (MAX_ROWS, MAX_TITLE_LENGTH, MAX_SUBTITLE_LENGTH,
                                  Picker, _decode_fxi1, parse_icon, valid_key)
from feather.quick.templates import QuickTemplates


def icon_blob(width=24, height=24, colors=2, compression=0, version=1, **overrides):
    bpp = 1 if colors == 2 else 2
    expected = (width * height * bpp + 7) // 8
    settings = {'magic': b'FXI1', 'version': version, 'compression': compression,
                'colors': colors, 'bpp': bpp, 'width': width, 'height': height,
                'raw': expected, 'size': expected}
    settings.update(overrides)
    return struct.pack('<4sBBBBHHII', *settings.values()) + bytes(colors * 4 + expected)


def encoded_icon(blob):
    return {'fxi1_b64': base64.b64encode(blob).decode('ascii')}


class QuickPickerTest(unittest.TestCase):
    def test_example_as_written_and_package_contribution(self):
        import ast
        import configparser
        from feather.quick.config import parse_actions, render_command
        book = (pathlib.Path(__file__).parents[1] / 'docs/QUICK.md').read_text()
        text = book.split('## Choose an item from a live list', 1)[1].split('```ini\n', 1)[1].split('```', 1)[0]
        cfg = configparser.RawConfigParser()
        cfg.read_string(text)
        items = cfg['feather_screen']['quick_actions_append']
        profiles = ast.literal_eval(cfg['gcode_macro PICK_PROFILE']['variable_profiles'])
        status = {'gcode_macro PICK_PROFILE': {'profiles': profiles}}
        for entry in (parse_actions('LIGHT', items)[-1],
                      parse_actions('LIGHT', groups=(('feather_quick example', items, None),))[-1]):
            self.assertEqual(entry.kind, "PICKER")
            rows = entry.picker.rows(status)
            self.assertEqual(entry.picker.display(rows['draft'], status), ('Draft', 'Fast preview', '55A070'))
            self.assertEqual(entry.picker.display(rows['fine'], status), ('Fine', 'Fine detail', None))
            self.assertEqual(render_command(entry.command, entry.on_template, status, item={'id': 'draft'}),
                             'PICK_PROFILE ID=draft')

    def setUp(self):
        self.fields = {'items': "{ printer['demo'].rows }", 'key': 'id',
                       'title': '{ item.name }', 'subtitle': '{ item.grams } g',
                       'icon': '{ item.icon }'}

    def picker(self, **fields):
        return Picker.from_config(dict(self.fields, **fields), QuickTemplates(None))

    def test_collection_remains_typed_and_ordered(self):
        picker = self.picker()
        def status(rows):
            return {'demo': {'rows': rows}}
        rows = [{'id': 42, 'name': 'Ocean Blue', 'grams': 117, 'icon': '#aAbBCC'},
                {'id': 'blue', 'name': 'Ocean Blue', 'grams': 253}]
        self.assertEqual(list(picker.rows(status(rows))), [42, 'blue'])
        self.assertEqual(picker.display(rows[0], {}), ('Ocean Blue', '117 g', 'AABBCC'))
        self.assertEqual(picker.display(rows[1], {}), ('Ocean Blue', '253 g', None))
        rows.reverse()
        self.assertEqual(list(picker.rows(status(rows))), ['blue', 42])
        self.assertEqual(picker.rows(status([])), {})
        self.assertEqual(picker.rows(status(tuple(rows))), {'blue': rows[0], 42: rows[1]})

    def test_maximum_and_invalid_rows_fail_closed(self):
        picker = self.picker()
        self.assertEqual(len(picker.rows({'demo': {'rows': [{'id': i} for i in range(MAX_ROWS)]}})),
                         MAX_ROWS)
        for rows in ([{'id': i} for i in range(MAX_ROWS + 1)],
                     [{'id': 1}, {'id': 1}], [{'id': 1}, {'id': '1'}], [{'id': '1'}, {'id': 1}],
                     [{'id': 'blue'}, {'id': 'blue'}], [{'id': 1}, {'name': 'none'}],
                     [{'id': 1}, {'id': True}], [{'id': 'a b'}], [None],
                     None, 1, '{}', {'id': 1}):
            with self.subTest(rows=repr(rows)[:150]):
                self.assertIsNone(picker.rows({'demo': {'rows': rows}}))
        self.assertIsNone(picker.rows({}))

    def test_safe_key_values(self):
        for value in (1, 0, -1, 2**53 - 1, '42', 'profile.A_2-3', 'x' * 64):
            self.assertTrue(valid_key(value), value)
        for value in (True, False, None, 3.2, 2**53, 'x' * 65, 'x y', '', 'A" B',
                      'id;M112', 'id\nM112', 'ключ', []):
            self.assertFalse(valid_key(value), value)

    def test_caption_limits_and_missing_optional_fields(self):
        picker = self.picker()
        row = {'id': 'x', 'name': 'X' * 60000, 'grams': '9' * 60000, 'icon': None}
        title, subtitle, icon = picker.display(row, {})
        self.assertEqual(len(title), MAX_TITLE_LENGTH)
        self.assertEqual(len(subtitle), MAX_SUBTITLE_LENGTH)
        self.assertEqual((title[-3:], subtitle[-3:], icon), ('...', '...', None))
        self.assertEqual(picker.display({'name': 'abc\nxyz'}, {}), ('abc xyz', '', None))
        self.assertEqual(picker.display({'id': 1}, {}), ('?', '', None))

    def test_missing_and_invalid_fields(self):
        for field in ('items', 'title', 'key'):
            fields = self.fields.copy()
            fields.pop(field)
            with self.assertRaises(ValueError):
                Picker.from_config(fields, QuickTemplates(None))
        for changes in ({'items': 'printer.demo.rows'}, {'items': '{ [] } { [] }'},
                        {'items': '{% for x in printer.demo.rows %}{{ x }}{% endfor %}'},
                        {'key': 'item.id'}, {'key': 'id;M112'}, {'title': 'x' * 257},
                        {'icon': '{ item.icon } more'}, {'icon': 'image.png'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.picker(**changes)
        fields = {k: v for k, v in self.fields.items() if k not in ('subtitle', 'icon')}
        minimal = Picker.from_config(fields, QuickTemplates(None))
        self.assertEqual(minimal.display({'id': 1, 'name': 'plain'}, {}), ('plain', '', None))

    def test_status_is_json_and_icon_bytes_are_cached(self):
        blob = icon_blob()
        icon = encoded_icon(blob)
        item = {'id': 1, 'name': 'Custom', 'grams': 125, 'icon': icon}
        status = json.loads(json.dumps({'demo': {'rows': [item]}}))
        picker = self.picker()
        row = picker.rows(status)[1]
        self.assertEqual(picker.display(row, status), ('Custom', '125 g', blob))
        self.assertIs(parse_icon(icon), parse_icon(icon))
        self.assertEqual(parse_icon(encoded_icon(icon_blob(32, 30, colors=4))),
                         icon_blob(32, 30, colors=4))
        self.assertEqual(parse_icon('#abcdef'), 'ABCDEF')

    def test_invalid_icons_never_invalidate_rows(self):
        picker = self.picker()
        invalid = [None, '#bad', 'AABBCC', '#AABBCC!',
                   '/path/to/icon.fxi1', b'bytes', [], True,
                   {'fxi1_b64': 'not base64'}, {'fxi1_b64': 'A' * 4000},
                   {'fxi1_b64': '⚠'}, {'other': 'xyz'},
                   {'fxi1_b64': 'AA==', 'path': '/secret'},
                   encoded_icon(icon_blob()[:-1]), encoded_icon(icon_blob() + b'x'),
                   encoded_icon(icon_blob(65, 24)), encoded_icon(icon_blob(0, 24)),
                   encoded_icon(icon_blob(64, 64, colors=4)),
                   encoded_icon(icon_blob(compression=1)), encoded_icon(icon_blob(version=2)),
                   encoded_icon(icon_blob(colors=3)), encoded_icon(icon_blob(bpp=4)),
                   encoded_icon(icon_blob(raw=99)), encoded_icon(icon_blob(size=99)),
                   encoded_icon(icon_blob(magic=b'NOPE'))]
        for icon in invalid:
            with self.subTest(icon=repr(icon)[:120]):
                row = {'id': 1, 'name': 'OK', 'grams': 40, 'icon': icon}
                self.assertIsNotNone(picker.rows({'demo': {'rows': [row]}}))
                self.assertEqual(picker.display(row, {}), ('OK', '40 g', None))
        self.assertLessEqual(_decode_fxi1.cache_info().currsize, 128)


if __name__ == '__main__':
    unittest.main()
