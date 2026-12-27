"""Configuration and actual hardware observations, independent of Feather's native runtime."""
import configparser
import pathlib
import sys
import tempfile
import unittest
sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / '.py/klipper/plugins'))
from feather.quick.config import DEFAULT_ACTIONS, load_actions, parse_actions
from feather.quick.hardware import light_state, circulation_state, stock_model


class QuickConfigurationTest(unittest.TestCase):
    def test_presence_and_list_read_no_values_and_field_reads_borrow_once_per_pass(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from feather.quick.templates import QuickStatus, QuickTemplates, read_state
        stock = {"items": [{"grams": 10}]}
        warehouse = Mock(return_value=stock)
        sensor = Mock(return_value={})
        registry = {"warehouse": SimpleNamespace(get_status=warehouse),
                    "temperature_sensor left": SimpleNamespace(get_status=sensor),
                    "service": object(), "not_callable": SimpleNamespace(get_status=None)}
        printer = SimpleNamespace(lookup_object=registry.get, lookup_objects=registry.items)
        fields = QuickTemplates(None)
        names = fields.state("{ 'warehouse' in printer and 'missing' not in printer "
                             "and printer|list == ['warehouse', 'temperature_sensor left'] }")
        value = fields.state("{ printer.warehouse['items'][0].grams == 10 }")
        def context(now):
            return QuickStatus(printer, now)
        for now in range(10):
            self.assertTrue(read_state(names, context(now)))
        warehouse.assert_not_called()
        sensor.assert_not_called()
        snapshot = context(10)
        self.assertTrue(read_state(value, snapshot))
        self.assertIs(snapshot[" warehouse "], stock)  # borrow; key spelling does not reread
        replacement = {"items": [{"grams": 20}]}
        warehouse.return_value = replacement
        self.assertTrue(read_state(value, snapshot))  # replacing a publication does not retarget this pass
        warehouse.assert_called_once_with(10)
        self.assertFalse(read_state(value, context(11)))
        replacement["items"][0]["grams"] = 10  # between passes; same object identity
        self.assertTrue(read_state(value, context(12)))
        self.assertEqual(warehouse.call_count, 3)
        sensor.assert_not_called()

    def test_status_helpers_and_private_slots_do_not_shadow_dotted_provider_names(self):
        from types import SimpleNamespace
        from feather.quick.templates import QuickStatus, QuickTemplates
        provider = SimpleNamespace(get_status=lambda now: {"version": "1.4"})
        names = ("release", "_values", "_eventtime")
        printer = SimpleNamespace(lookup_object=dict.fromkeys(names, provider).get)
        for name in names:
            with self.subTest(name=name):
                label = QuickTemplates(None).command("Version { printer.%s.version }" % name)
                self.assertEqual(label.render(printer=QuickStatus(printer, 1.0)), "Version 1.4")

    def test_quick_filters_and_read_only_expressions_do_not_modify_borrowed_status(self):
        from types import SimpleNamespace
        from jinja2 import TemplateError
        from feather.quick.templates import QuickStatus, QuickTemplates
        values = {"nested": {"numbers": [3, 1, 2]}}
        provider = SimpleNamespace(get_status=lambda now: values)
        status = QuickStatus(SimpleNamespace(lookup_object={"inventory": provider}.get), 1.0)
        templates = QuickTemplates(None)
        view = templates.command("{ printer.inventory.nested.numbers|sort|join(',') }")
        self.assertEqual(view.render(printer=status), "1,2,3")
        change = templates.command("{ printer.inventory.nested.numbers.append(4) }")
        with self.assertRaises(TemplateError):
            change.render(printer=status)
        self.assertEqual(values, {"nested": {"numbers": [3, 1, 2]}})

    def test_default_and_reordered_favorites(self):
        self.assertEqual([item.kind for item in parse_actions(DEFAULT_ACTIONS)], ['LIGHT', 'AIR', 'POWER'])
        entries = parse_actions('My dialog | SHOW_MENU MATERIAL=PLA\nLIGHT\nPOWER')
        self.assertEqual(entries[0].label, 'MY DIALOG')
        self.assertEqual(entries[0].command, 'SHOW_MENU MATERIAL=PLA')
        self.assertEqual([item.kind for item in entries], ['MACRO', 'LIGHT', 'POWER'])

    def test_declarative_keypad_bounds_a_stock_command_from_current_config(self):
        from feather.quick.config import render_command
        from feather.quick.templates import read_state
        source = """number "SET TARGET"
min: 0
initial: { printer['heater_generic chamber'].target | int }
gcode: SET_HEATER_TEMPERATURE HEATER=chamber TARGET={ [value, printer.configfile.config['gcode_macro _CLIENT_VARIABLE'].variable_cq_max|int]|min }
end"""
        when = ("{ 'heater_generic chamber' in printer and printer.webhooks.state == 'ready' "
                "and printer.configfile.config['gcode_macro _CLIENT_VARIABLE'].variable_cq_max|int > 0 }")
        field = parse_actions('LIGHT', groups=[('chamber', source, when)])[1]
        cfg = {'variable_cq_max': '0'}
        status = {'webhooks': {'state': 'ready'},
                  'configfile': {'config': {'gcode_macro _CLIENT_VARIABLE': cfg}}}
        self.assertFalse(read_state(field.condition, status))
        status['heater_generic chamber'] = {'target': 45}
        self.assertFalse(read_state(field.condition, status))
        cfg['variable_cq_max'] = '50'
        self.assertTrue(read_state(field.condition, status))
        self.assertEqual(field.number.start(status, field.number.resolve(status)), '45')
        for draft, expected in (('0', 0), ('48', 48), ('70', 50)):
            typed = field.number.spec.parse(draft)
            self.assertEqual(render_command(field.command, field.on_template, status, value=typed),
                             'SET_HEATER_TEMPERATURE HEATER=chamber TARGET=%d' % expected)
        status['webhooks']['state'] = 'shutdown'
        self.assertFalse(read_state(field.condition, status))

    def test_one_typed_numeric_bound_expression_must_make_a_reachable_keypad(self):
        def field(options):
            return parse_actions('LIGHT', 'number "OFFSET"\n'+options+
                                 '\ngcode: USER_MENU VALUE={value}\nend')[1].number
        for options in ('max: { 1 }{ 2 }', 'min: { bad[ }', 'min: 1 degree',
                        'min: { printer.low }\nmax: 2.5'):
            with self.subTest(options=options), self.assertRaises(ValueError):
                field(options)
        integer = field('min: { printer.low }\nmax: { printer.high }')
        for low, high in ((1, None), (1, True), (1, '12'), (1, []), (1, float('inf')),
                          (float('nan'), 2), (5, 4), (0, 2.5), (0, 10**14)):
            with self.subTest(low=low, high=high):
                self.assertFalse(integer.accepts(1, {'low':low, 'high':high}))
        for low, high, first in ((2, 5.0, '2'), (-4, -2, '-2'), (-4, 3, '0'), (0, 0, '0')):
            status = {'low':low, 'high':high}
            spec = integer.resolve(status)
            self.assertEqual(integer.start(status, spec), first)
            self.assertTrue(integer.accepts(spec.parse(first), status))
        decimals = field('type: float\ndecimals: 8\nmin: { printer.low }')
        status = {'low': 1e-8}
        self.assertEqual(decimals.start(status, decimals.resolve(status)), '0.00000001')
        self.assertFalse(decimals.accepts(1, {'low': 1e-9}))
        self.assertFalse(decimals.accepts(1, {}))

    def test_invalid_actions_are_rejected_instead_of_executed(self):
        for value in ('', 'LIGHT\nLIGHT', 'not_a_macro', ' | TEST',
                      'A|SHUTDOWN', 'A|REBOOT', 'A|G28\tX',
                      '\n'.join('Action%d|MACRO%d' % (i, i) for i in range(9))):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_actions(value)


    def test_append_through_klipper_style_ini_keeps_defaults_and_explicit_order(self):
        config = configparser.RawConfigParser()
        config.read_string("""[feather_screen]
quick_actions_append:
  Park | PARK_HEAD SPEED=40
  Filter | TOGGLE | gcode_macro FILTER | enabled | FILTER_ON | FILTER_OFF
  Service | MENU
    > Clean | CLEAN_NOZZLE
    > Filter | TOGGLE | output_pin filter | value | FILTER_ON | FILTER_OFF
""")
        appended = config.get('feather_screen', 'quick_actions_append')
        entries = parse_actions(DEFAULT_ACTIONS, appended)
        self.assertEqual([entry.kind for entry in entries], ['LIGHT', 'AIR', 'POWER', 'MACRO', 'TOGGLE', 'MENU'])
        self.assertEqual(entries[3].command, 'PARK_HEAD SPEED=40')
        self.assertEqual(entries[4].off_command, 'FILTER_OFF')
        self.assertTrue(entries[4].state_template(printer={'gcode_macro FILTER': {'enabled': True}}))
        self.assertEqual([item.kind for item in entries[5].children], ['MACRO', 'TOGGLE'])
        legacy = parse_actions('POWER\nOpen menu | MENU\nLIGHT', 'PARK | PARK_HEAD')
        self.assertEqual([entry.kind for entry in legacy], ['POWER', 'MACRO', 'LIGHT', 'MACRO'])
        self.assertEqual(legacy[1].command, 'MENU')

    def test_append_diagnostics_identify_option_and_bad_line(self):
        for extra, message in (
                ('LIGHT', 'line 1: built-ins belong'),
                ('> Park | PARK_HEAD', 'line 1: a > shortcut must follow'),
                ('Service | MENU', 'add at least one > shortcut'),
                ('Service | MENU\n> Nested | MENU', 'line 2: use menu blocks'),
                ('Filter | TOGGLE | gcode_macro FILTER | value | FILTER_ON', r'line 1: use LABEL \| TOGGLE'),
                ('Filter | TOGGLE | output_pin filter | value | SHUTDOWN | FILTER_OFF', 'line 1: use POWER'),
                ('\n'.join('Action%d|MACRO%d' % (i, i) for i in range(6)), 'up to 8 total')):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, message):
                parse_actions(DEFAULT_ACTIONS, extra)


    def test_explicit_blocks_follow_configparser_flattened_indentation(self):
        settings = configparser.RawConfigParser()
        settings.read_string('''[feather_screen]
quick_actions_append:
  command "Park head": PARK_HEAD SPEED={ 2 * 20 }
  menu "Workshop"
    toggle "Case filter"
      state: { 1 if printer["output_pin case_filter"].value > 0 else 0 }
      on: FILTER_ON
      off: FILTER_OFF
    end
    menu "Tools"
      command "Clean": CLEAN_NOZZLE
    end
  end
''')
        entries = parse_actions(DEFAULT_ACTIONS, settings.get('feather_screen', 'quick_actions_append'))
        self.assertEqual(entries[3].on_template.render(printer={}), 'PARK_HEAD SPEED=40')
        toggle, menu = entries[4].children
        self.assertEqual(toggle.state_template(printer={'output_pin case_filter': {'value': .75}}), 1)
        self.assertEqual(menu.children[0].command, 'CLEAN_NOZZLE')

    def test_scopes_parse_for_each_block_and_keep_shorthand_and_defaults(self):
        extra = """command "PARK"
during_print: no
gcode: PARK_HEAD SPEED={ 2 * 20 }
end
toggle "FILTER"
state: { printer.filter.enabled }
on: FILTER_ON
off: FILTER_OFF
during_print: yes
end
menu "TOOLS"
during_print: always
command "STATUS": STATUS
end"""
        light, air, power, command, toggle, menu = parse_actions(DEFAULT_ACTIONS, extra)
        self.assertEqual([entry.during_print for entry in (light, air, power)],
                         ['always', 'always', 'no'])
        self.assertEqual([entry.during_print for entry in (command, toggle, menu, menu.children[0])],
                         ['no', 'yes', 'always', 'always'])
        self.assertEqual(command.on_template.render(printer={}), 'PARK_HEAD SPEED=40')

    def test_keep_open_accepts_explicit_overrides_for_commands_and_toggles(self):
        entries = parse_actions(DEFAULT_ACTIONS, '''command "Repeated"
keep_open: yes
gcode: STATUS
end
command "Single": STATUS
toggle "Filter"
keep_open: no
state: false
on: FILTER_ON
off: FILTER_OFF
end
toggle "Other"
state: false
on: FILTER_ON
off: FILTER_OFF
end''')
        self.assertEqual([entry.keep_open for entry in entries[3:]], [True, False, False, True])
        legacy = parse_actions(DEFAULT_ACTIONS, 'Filter | TOGGLE | output_pin filter | value | FILTER_ON | FILTER_OFF')
        self.assertTrue(legacy[3].keep_open)

    def test_invalid_blocks_fail_configuration_without_evaluating_fields(self):
        for extra, message in (
                ('menu "WORKSHOP"', 'missing end'),
                ('command "A"\nduring_print: no\nend', 'command A needs gcode'),
                ('command "A"\ngcode: STATUS\nduring_print: active', 'must be yes, no, or always'),
                ('command "A"\ngcode: STATUS\nkeep_open: maybe', 'keep_open must be yes or no'),
                ('command "A"\nkeep_open: yes\nkeep_open: no', 'duplicate keep_open'),
                ('menu "A"\nkeep_open: yes', 'menu fields are during_print'),
                ('menu "A"\nduring_print: yes\nduring_print: no', 'duplicate during_print'),
                ('menu "WORKSHOP"\nend', 'must include an action'),
                ('menu "A"\nmenu "B"\nmenu "C"\nmenu "D"', 'at most 3'),
                ('toggle "A"\nstate: true\non: START\nend', 'needs off'),
                ('toggle "A"\nstate: true\nstate: false', 'duplicate state'),
                ('label "A":', 'needs a value'),
                ('label "A"\ngcode: STATUS', 'label fields are'),
                ('label "A"\nkeep_open: yes', 'label fields are'),
                ('label "A"\nvalue: 1\nvalue: 2', 'duplicate value'),
                ('label "A": { printer[ }', 'invalid label template'),
                ('toggle "A"\nstate: { 1 } { 0 }\non: START\noff: STOP\nend', r'one \{ expression'),
                ('command "A": { printer.name }', 'literal name'),
                ('command "A { printer[ }": STATUS', 'invalid label template'),
                ('command "A {% for a in b %}{ a }{% endfor %}": STATUS', 'not Jinja blocks'),
                ('command "A": START {% for a in b %}{ a }{% endfor %}', 'not Jinja blocks'),
                ('command "A": START ARG={ printer[ }', 'invalid command template')):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, message):
                parse_actions(DEFAULT_ACTIONS, extra)


class QuickPluginConfigTest(unittest.TestCase):
    def config(self, text):
        from tests.test_klipper_plugins import configfile
        parser = configparser.RawConfigParser()
        parser.read_string(text)
        return configfile.ConfigWrapper(None, parser, {}, "feather_screen")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.manifest = self.root/'plugins.cfg'

    def package(self, name, data, selected=True):
        package = self.root/'plugins'/name
        package.mkdir(parents=True)
        (package/'config.cfg').touch()
        if selected:
            with self.manifest.open('a') as f:
                f.write('[include %s]\n' % (package/'config.cfg'))
        path = package/'quick.cfg'
        path.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))
        return path

    def load(self, cfg='[feather_screen]\n'):
        return load_actions(self.config(cfg), manifest=self.manifest)

    def test_disable_defaults_keeps_append_and_named_groups_without_a_primary_list(self):
        self.package('tools', '[feather_quick plugin.tools]\nitems: command "PLUGIN": STATUS\n')
        entries = self.load('''[feather_screen]
quick_actions_defaults: no
quick_actions_append:
  menu "TOOLS"
    command "POSITION"
      keep_open: yes
      gcode: GET_POSITION
    end
  end
[feather_quick user.local]
items: command "USER": HELP
''')
        self.assertEqual([e.label for e in entries], ['TOOLS', 'PLUGIN', 'USER'])
        self.assertEqual(entries[0].children[0].command, 'GET_POSITION')
        self.assertTrue(entries[0].children[0].keep_open)

    def test_defaults_flag_only_changes_the_implicit_primary_list(self):
        for flag, expected in (('yes', ['LIGHT', 'AIR', 'POWER']),
                               ('no', []), ('false', [])):
            with self.subTest(flag=flag):
                cfg = '[feather_screen]\nquick_actions_defaults: %s\n' % flag
                self.assertEqual([e.kind for e in self.load(cfg)], expected)
                entries = self.load(cfg + 'quick_actions: LIGHT\n  POSITION | GET_POSITION\n')
                self.assertEqual([e.label or e.kind for e in entries], ['LIGHT', 'POSITION'])

    def test_invalid_primary_does_not_restore_disabled_defaults(self):
        with self.assertLogs(level='WARNING'):
            entries = self.load('[feather_screen]\nquick_actions_defaults: no\n'
                                'quick_actions: INVALID\nquick_actions_append: command "OK": STATUS\n')
        self.assertEqual([e.label for e in entries], ['OK'])

    def test_invalid_defaults_flag_logs_and_does_not_prevent_startup(self):
        from tests.test_klipper_plugins import configfile
        from types import SimpleNamespace
        cfg = self.config('[feather_screen]\nquick_actions_defaults: invalid\n'
                          'quick_actions_append: command "OK": STATUS\n')
        with self.assertLogs(level='WARNING') as logs:
            entries = load_actions(cfg, manifest=self.manifest)
        self.assertIn('quick_actions_defaults', '\n'.join(logs.output))
        self.assertEqual([e.label or e.kind for e in entries], ['LIGHT', 'AIR', 'POWER', 'OK'])
        parser = configfile.PrinterConfig.__new__(configfile.PrinterConfig)
        parser.printer = SimpleNamespace(lookup_objects=lambda: [])
        parser.deprecated = {}
        parser.autosave = self.config('')
        parser.check_unused_options(cfg)

    def test_only_overlay_selected_packages_contribute_and_user_entries_survive(self):
        cfg = ('[feather_screen]\nquick_actions_append: command "USER": USER_MACRO\n'
               '[feather_quick user.local]\nitems: label "LOCAL": 1\n')
        for name in ('beta', 'alpha', 'disabled', 'conflict'):
            self.package(name, '[feather_quick %s]\nwhen: { "heater_generic chamber" in printer }\n'
                         'items: command "%s": TEST\n' % (name, name.upper()), name in ('beta', 'alpha'))
        entries = self.load(cfg)
        self.assertEqual([e.label for e in entries[3:]], ['USER', 'ALPHA', 'BETA', 'LOCAL: 1'])
        self.assertTrue(entries[4].condition(printer={'heater_generic chamber': {}}))
        self.assertFalse(entries[4].condition(printer={}))
        self.manifest.unlink()
        self.assertEqual([e.label for e in self.load(cfg)[3:]], ['USER', 'LOCAL: 1'])

    def test_existing_package_can_include_ordinary_klipper_macros_from_quick_cfg(self):
        from tests.test_klipper_plugins import configfile
        file = self.package('materialpack', '[gcode_macro REPORT_MATERIAL]\ngcode:\n  {% set help %}\n'
                            '  [feather_quick sample]\n  {% endset %}\n  RESPOND MSG="{help}"\n')
        (file.parent/'config.cfg').write_text('[include quick.cfg]\n')
        loader = configfile.PrinterConfig.__new__(configfile.PrinterConfig)
        loader.printer = None
        for linked in (False, True):
            with self.subTest(linked=linked):
                if linked:
                    file.rename(file.parent/'commands.cfg')
                    file.symlink_to('commands.cfg')
                cfg = loader.read_config(str(self.manifest))
                self.assertEqual(cfg.fileconfig.sections(), ['gcode_macro REPORT_MATERIAL'])
                self.assertIn('[feather_quick sample]', cfg.getsection('gcode_macro REPORT_MATERIAL').get('gcode'))
                self.assertEqual([e.kind for e in load_actions(cfg, manifest=self.manifest)], ['LIGHT', 'AIR', 'POWER'])
        outside = self.root/'outside.cfg'
        outside.write_text('[feather_quick unexpected]\nitems: label "OUTSIDE": 1\n')
        file.unlink()
        file.symlink_to(outside)
        self.assertEqual(len(self.load()), 3)

    def test_unparseable_file_is_skipped_without_affecting_other_packages(self):
        bad = self.package('first', '')
        good = '[feather_quick surviving]\nitems: command "SURVIVOR": STATUS\n'
        self.package('second', good)
        for data in (b'# Param\xe8tres\n[interface]\nlanguage: fr\n',
                     good.replace('surviving', 'other').encode('utf-8-sig'),
                     b'[feather_quick missing_bracket\nitems: aaa\n',
                     b'[feather_quick duplicate]\nitems: a\nitems: b\n',
                     b'[feather_quick early]\nitems: command "EARLY": STATUS\n[broken\n'):
            with self.subTest(data=data):
                bad.write_bytes(data)
                with self.assertLogs(level='WARNING') as logs:
                    self.assertEqual([e.label for e in self.load()[3:]], ['SURVIVOR'])
                self.assertIn(str(bad), '\n'.join(logs.output))

    def test_sidecar_without_any_quick_sections_reports_the_filename(self):
        ignored = self.package('settings', '[feather_quick.chamber]\nitems: command "HEAT": STATUS\n'
                               '[feather_quick.fan]\nitems: command "FAN": STATUS\n')
        self.package('other', '[feather_quick ok]\nitems: command "KEEP": STATUS\n')
        with self.assertLogs(level='INFO') as logs:
            self.assertEqual([e.label for e in self.load()[3:]], ['KEEP'])
        self.assertTrue(any(str(ignored) in msg and 'no [feather_quick <id>]' in msg for msg in logs.output))

    def test_bad_sections_do_not_replace_or_discard_independent_sections(self):
        cfg = '[feather_screen]\n[feather_quick local]\nitems: command "DIRECT": STATUS\n'
        outside = self.root/'external.cfg'
        outside.write_text('[feather_quick outside]\nitems: command "OUTSIDE": STATUS\n')
        file = self.package('settings', '''
[feather_quick a]
items: command "BEFORE": STATUS
[feather_quick local]
items: command "OVERRIDE": STATUS
[include %s]
[feather_quick missing]
when: true
[feather_quick unknown]
items: command "IGNORED": STATUS
extra: yes
[feather_quick bad_dsl]
items:
  command "PARTIAL": STATUS
  row
[feather_quick bad_template]
when: { printer[ }
items: command "IGNORED": STATUS
[feather_quick z]
items: command "AFTER": STATUS
''' % outside)
        self.package('later', '[feather_quick missing]\nitems: command "VALID LATER": STATUS\n')
        with self.assertLogs(level='WARNING') as logs:
            self.assertEqual([e.label for e in self.load(cfg)[3:]], ['BEFORE', 'DIRECT', 'VALID LATER', 'AFTER'])
        for section in ('feather_quick local', 'include %s' % outside, 'feather_quick missing',
                        'feather_quick unknown', 'feather_quick bad_dsl', 'feather_quick bad_template'):
            self.assertTrue(any(str(file) in msg and '[%s]' % section in msg for msg in logs.output), section)
        self.assertTrue(any('duplicate' in msg for msg in logs.output))

    def test_unreadable_or_removed_file_isolated_to_its_package(self):
        from unittest import mock
        first = self.package('first', '[feather_quick omitted]\nitems: label "NO": 1')
        self.package('second', '[feather_quick good]\nitems: command "GOOD": STATUS')
        real_open = pathlib.Path.open
        for failure in (PermissionError, FileNotFoundError):
            def open_file(path, *args, **kwargs):
                if path == first:
                    raise failure('cannot open')
                return real_open(path, *args, **kwargs)
            with self.subTest(failure=failure), mock.patch.object(pathlib.Path, 'open', open_file):
                with self.assertLogs(level='WARNING') as logs:
                    self.assertEqual([e.label for e in self.load()[3:]], ['GOOD'])
                self.assertTrue(any(str(first) in msg and 'cannot open' in msg for msg in logs.output))

    def test_invalid_favorites_or_append_do_not_discard_each_other(self):
        for base, extra, expected, warning in (
                ('BAD', 'command "WORKS": STATUS', ['LIGHT', 'AIR', 'POWER', 'WORKS'], 'quick_actions:'),
                ('POWER', 'command "PARTIAL": STATUS\n  row', ['POWER'], 'quick_actions_append')):
            with self.subTest(base=base), self.assertLogs(level='WARNING') as logs:
                entries = self.load('[feather_screen]\nquick_actions: %s\nquick_actions_append: %s\n' % (base, extra))
                self.assertEqual([e.label or e.kind for e in entries], expected)
                self.assertTrue(any(warning in msg for msg in logs.output))

    def test_named_section_is_inert_without_a_feather_display(self):
        import feather_quick
        from tests.test_klipper_plugins import configfile
        from types import SimpleNamespace
        cfg = self.config('[feather_quick example]\nitems: label "OFF": 1\nwhen: false')
        # Klipper launches prefix extras and verifies that all options were read.
        cfg.printer = SimpleNamespace(lookup_objects=lambda: [])
        parser = configfile.PrinterConfig.__new__(configfile.PrinterConfig)
        parser.printer = cfg.printer
        parser.deprecated = {}
        parser.autosave = self.config('')
        feather_quick.load_config_prefix(cfg.getsection('feather_quick example'))
        parser.check_unused_options(cfg)
        self.assertEqual(set(cfg.fileconfig.sections()), {'feather_quick example'})

    def test_invalid_visual_groups_report_configuration_line(self):
        for text, message in [('wrap\nend', 'at least one'),
                              ('wrap\nseparator\nend', 'between menu items'),
                              ('separator "LABEL"', 'expected'),
                              ('menu "EMPTY"\nseparator\nend', 'must include'),
                              ('row\nrow\nend\nend', 'inside another block'),
                              ('wrap\ncommand "OK": STATUS', 'missing end'),
                              ('row\n' + '\n'.join('command "B%d": STATUS' % i for i in range(4))
                               + '\nend', 'row needs')]:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, message):
                parse_actions(DEFAULT_ACTIONS, groups=(('feather_quick bad', text, None),))


class QuickHardwareStateTest(unittest.TestCase):
    def test_light_reads_actual_output_not_saved_brightness(self):
        self.assertTrue(light_state({'color_data': [(0, 0, 0, .35)]}))
        self.assertFalse(light_state({'color_data': [(0, 0, 0, 0)]}))
        for status in ({}, {'color_data': []}, {'color_data': [(0, 0, 0, float('nan'))]}):
            self.assertIsNone(light_state(status))

    def test_stock_air_modes_require_fans_and_actual_damper_position(self):
        config = {'minimum_pulse_width': '.0005', 'maximum_pulse_width': '.0025', 'maximum_servo_angle': '180'}
        at95 = (.0005 + .002 * 95 / 180) / .020
        at180 = .0025 / .020
        for first, second, duty, expected in (
            (0, 0, at95, 'OFF'), (0, 1, at95, 'INTERNAL'), (.8, 1, at180, 'EXTERNAL'),
            (.8, 1, at95, 'CUSTOM'), (0, 1, at180, 'CUSTOM'), (0, 0, 0, 'CUSTOM')):
            with self.subTest(expected=expected, duty=duty):
                self.assertEqual(circulation_state({'speed': first}, {'speed': second}, {'value': duty}, config), expected)
        self.assertEqual(circulation_state({}, {}, {}, config), 'CUSTOM')



class StockModelTest(unittest.TestCase):
    def test_only_validated_stock_identity_advertises_hardware(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            (root/'root').mkdir()
            (root/'opt/PROGRAM/software/1.2.3').mkdir(parents=True)
            version = root/'root/version'
            launcher = root/'opt/PROGRAM/software/1.2.3/auto_run.sh'
            self.assertIsNone(stock_model(folder))
            version.write_text('1.2.3\n')
            for model, pid, expected in (
                    ('Adventurer5M', '0023', 'Adventurer5M'),
                    ('Adventurer5MPro', '0024', 'Adventurer5MPro'),
                    ('Adventurer5MPro', '0023', None), ('Other', '0024', None)):
                launcher.write_text('MACHINE=%s\nPID=%s\n' % (model, pid))
                self.assertEqual(stock_model(folder), expected)
            version.write_text('../bad-path')
            self.assertIsNone(stock_model(folder))

if __name__ == '__main__':
    unittest.main()
