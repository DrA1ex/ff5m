"""Home touch → native Quick dialog → existing G-code/prompt lifecycle."""
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.test_feather_screen import FEATHER, StatusObject
from tests import test_feather_workflows as workflows
from tests.feather_render_test_helper import RenderCapture, shown_hitboxes, tapped_action
from feather.quick.config import DEFAULT_ACTIONS, parse_actions
from tests.test_gcode_template_cache import macro as klipper_macro
from feather.quick.actions import QuickCommand as Key, action
from feather.quick.controller import QUICK_ON_HOME, QUICK_ON_PRINT
from ff5m_ui.screen import ScreenDialog, ScreenPage


class TestMutex:
    def __init__(self):
        self.held = False
        self.checks = 0

    def test(self):
        self.checks += 1
        return self.held

    def __enter__(self):
        if self.held:
            raise RuntimeError("The test still owns the G-code mutex")
        self.held = True

    def __exit__(self, *_):
        self.held = False


def screen(state='idle', pro=False, favorites='LIGHT\nAIR\nPOWER\nMY MENU | USER_MENU', extra='',
           home_quick=True, print_quick=True, groups=()):
    host, _ = workflows.ActionPromptProtocolTest.controller_with_navigation()
    del host._apply_safety_visibility
    del host._toast  # verify notices through the real Feather compositor
    del host._home_content  # use the real Home PageTree, not the fixture's blank painter
    host.last_action_time = -100
    host.heater_bed = StatusObject({'temperature': 25, 'target': 0})
    host.filament_sensor = host.busy_message = None
    host.network_client = mock.Mock(spec=['service'])
    host.dimmed, host.last_touch_time, host.dim_timeout = False, 100, 10000
    # Unrelated dashboard sources are fixed; the real periodic controller still
    # reconciles printing, operations, recovery and Quick in production order.
    host._update_dashboard = lambda eventtime: None
    host.quick_printer_model = 'Adventurer5MPro' if pro else None if pro is None else 'Adventurer5M'
    host.params = SimpleNamespace(variables={'chamber_light': 35, QUICK_ON_HOME: home_quick,
                                               QUICK_ON_PRINT: print_quick})
    host.chamber_light = StatusObject({'color_data': [(0, 0, 0, .35)]})
    host.hardware = {
        'heater_bed': host.heater_bed,
        'fan_generic internal_fan': StatusObject({'speed': 0}),
        'fan_generic external_fan': StatusObject({'speed': 0}),
        'servo my_servo': StatusObject({'value': (.0005 + .002*95/180)/.020}),
        'gcode_macro FILTER': StatusObject({'enabled': 0}),
        'configfile': StatusObject({'config': {'servo my_servo': {
            'minimum_pulse_width': '.0005', 'maximum_pulse_width': '.0025'}}}),
    }
    host.macros = {name: object() for name in ('LED_ON', 'LED_OFF', 'AIR_CIRCULATION_STOP',
        'AIR_CIRCULATION_INTERNAL', 'AIR_CIRCULATION_EXTERNAL', 'SHUTDOWN', 'REBOOT', 'USER_MENU',
            'FILTER_ON', 'FILTER_OFF', 'PARK_HEAD', 'CLEAN_NOZZLE')}
    host.gcode.get_status = lambda eventtime: {'commands': host.macros}
    mutex = TestMutex()
    host.gcode.get_mutex = lambda: mutex
    host.hardware['gcode'] = host.gcode
    host.printer = SimpleNamespace(lookup_object=lambda name, default=None: host.hardware.get(name, default))
    with mock.patch.object(klipper_macro, 'template_cache', return_value=None):
        macro = klipper_macro.PrinterGCodeMacro(SimpleNamespace(get_printer=lambda: host.printer))
    host.hardware['gcode_macro'] = macro
    host.quick_actions = parse_actions(favorites, extra, macro.env, groups)
    host.quick_pending = {}
    if state in ('printing', 'paused'):
        host.print_stats.status.update(state=state, print_duration=12.0)
        host.print_state = FEATHER.PrintState.PRINTING if state == 'printing' else FEATHER.PrintState.PAUSED
        host.virtual_sdcard.active = True
        host.home_during_print = True
    capture = RenderCapture(host.renderer)
    host._render_screen()
    return host, capture


def tap(host, wire):
    host.reactor.now += 1
    host._handle_touch_action(wire)


def click(host, x, y):
    wire = tapped_action(shown_hitboxes(host.renderer), x, y)
    if wire is not None:
        tap(host, wire)
    return wire


def quick_hitbox(host):
    return next((region for region in shown_hitboxes(host.renderer) if region.action == 'nav.quick'), None)


def show_print(host, page=ScreenPage.PRINTING):
    del host._print_content, host._write_print_values
    host._prepare_gcode_preview = lambda: None
    host._current_print_progress_values = lambda *_: (56, ('00:28:14', '00:22:11', '68 / 121', 13.6))
    host._display_status_parts = lambda *_, **_kwargs: ('PAUSED' if page == ScreenPage.PAUSED else 'PRINTING',)
    host._show_page(page)


class HomeQuickTouchTest(unittest.TestCase):
    def test_print_opens_with_its_configured_inset_without_reapplying_styles(self):
        from ff5m_ui.printing import page as printing

        for enabled in (False, True):
            with self.subTest(enabled=enabled), mock.patch.object(printing, "PAGE", printing.create_page()):
                host, capture = screen(state="printing", print_quick=enabled)
                host._prepare_print_layout()
                page = host._printing_page()
                self.assertEqual(page.rect(printing.PrintingRef.ELAPSED).x, 75 if enabled else 20)
                self.assertEqual(page.resolve_action("nav.quick") is not None, enabled)
                with mock.patch.object(page.styles, "apply", wraps=page.styles.apply) as apply:
                    show_print(host)
                    self.assertIs(host._printing_page(), page)
                    self.assertEqual(capture.latest.text("ELAPSED").x, 75 if enabled else 20)
                    self.assertEqual(quick_hitbox(host) is not None, enabled)
                    apply.assert_not_called()

    def test_quick_changed_on_home_is_ready_before_entering_print(self):
        from ff5m_ui.printing import page as printing

        with mock.patch.object(printing, "PAGE", printing.create_page()):
            host, capture = screen(state="printing")
            host.params.variables[QUICK_ON_PRINT] = False
            frames = len(capture.submitted)
            host._quick_settings_changed()
            self.assertEqual(len(capture.submitted), frames)
            page = host._printing_page()
            with mock.patch.object(page.styles, "apply", wraps=page.styles.apply) as apply:
                host._quick_settings_changed()
                show_print(host)
                self.assertIsNone(quick_hitbox(host))
                self.assertEqual(capture.latest.text("ELAPSED").x, 20)
                apply.assert_not_called()

    def test_quick_changed_after_a_print_is_ready_on_reopening(self):
        host, capture = screen(state="printing")
        show_print(host)
        page = host._printing_page()
        for enabled in (False, True):
            host._show_page(ScreenPage.IDLE_HOME)
            host.params.variables[QUICK_ON_PRINT] = enabled
            host._quick_settings_changed()
            with mock.patch.object(page.styles, "apply", wraps=page.styles.apply) as apply:
                host._show_page(ScreenPage.PRINTING)
                self.assertEqual(capture.latest.text("ELAPSED").x, 75 if enabled else 20)
                self.assertEqual(quick_hitbox(host) is not None, enabled)
                apply.assert_not_called()

    def test_quick_letters_are_upright_and_stacked_on_home_and_print(self):
        host, capture = screen(state='printing')
        def assert_label(bounds):
            letters = [capture.latest.text(letter) for letter in 'QUICK']
            self.assertTrue(all(letter.x == bounds.x + bounds.width // 2 for letter in letters))
            self.assertEqual([second.y - first.y for first, second in zip(letters, letters[1:])], [22] * 4)
            self.assertTrue(all(bounds.y <= letter.y < bounds.y + bounds.height for letter in letters))
        assert_label(quick_hitbox(host))
        show_print(host)
        assert_label(quick_hitbox(host))

    def test_exact_hitbox_edges_and_gap_do_not_steal_heat_or_network(self):
        host, capture = screen()
        hitboxes = shown_hitboxes(host.renderer)
        for x, y in ((25, 72), (62, 72), (25, 203), (62, 203)):
            self.assertEqual(tapped_action(hitboxes, x, y), 'nav.quick')
        for x, y in ((24, 72), (63, 72), (25, 71), (25, 204), (74, 100)):
            self.assertNotEqual(tapped_action(hitboxes, x, y), 'nav.quick')
        for x in (75, 296, 313, 534):
            self.assertEqual(tapped_action(hitboxes, x, 100), 'nav.heat')
        for x in (551, 774):
            self.assertEqual(tapped_action(hitboxes, x, 100), 'nav.network')
        self.assertEqual(tapped_action(hitboxes, 500, 300), 'nav.job')
        self.assertEqual(tapped_action(hitboxes, 700, 30), 'nav.menu')
        self.assertEqual(click(host, 44, 138), 'nav.quick')
        self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
        self.assertTrue(capture.latest.has_text('QUICK ACTIONS'))
        tap(host, action(Key.CLOSE).wire_id)
        self.assertIsNone(host._current_dialog())
        self.assertEqual(tapped_action(shown_hitboxes(host.renderer), 44, 138), 'nav.quick')

    def test_other_home_navigation_does_not_gain_quick(self):
        host, _ = screen()
        click(host, 700, 30)
        self.assertEqual(host.page, ScreenPage.MAIN_MENU)
        tap(host, 'nav.quick')
        self.assertIsNone(host._current_dialog())

    def test_runtime_toggles_are_independent_and_restore_original_hitboxes(self):
        host, capture = screen(state='printing', home_quick=False)
        self.assertIsNone(quick_hitbox(host))
        self.assertEqual(tapped_action(shown_hitboxes(host.renderer), 44, 138), 'nav.heat')
        tap(host, 'nav.quick')
        self.assertIsNone(host._current_dialog())
        show_print(host)
        self.assertEqual((quick_hitbox(host).x, quick_hitbox(host).y), (25, 230))
        self.assertEqual(click(host, 44, 288), 'nav.quick')
        self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
        host.params.variables[QUICK_ON_PRINT] = False
        host._quick_settings_changed()
        self.assertEqual(host.page, ScreenPage.PRINTING)
        self.assertIsNone(host._current_dialog())
        self.assertIsNone(quick_hitbox(host))
        self.assertEqual(capture.latest.text('ELAPSED').x, 20)
        tap(host, 'nav.quick')
        self.assertIsNone(host._current_dialog())
        self.assertIn('global.abort', host.renderer.shown_actions())
        host.params.variables[QUICK_ON_HOME] = True
        host._quick_settings_changed()
        self.assertIsNone(quick_hitbox(host))
        tap(host, 'nav.home')
        self.assertEqual(host.page, ScreenPage.IDLE_HOME)
        self.assertEqual((quick_hitbox(host).x, quick_hitbox(host).y), (25, 72))

    def test_settings_notification_only_repaints_for_current_quick_flag(self):
        host, capture = screen(state='printing')
        for page, active_flag, other_flag in (
                (ScreenPage.IDLE_HOME, QUICK_ON_HOME, QUICK_ON_PRINT),
                (ScreenPage.PRINTING, QUICK_ON_PRINT, QUICK_ON_HOME),
                (ScreenPage.PAUSED, QUICK_ON_PRINT, QUICK_ON_HOME)):
            if page == ScreenPage.PRINTING:
                show_print(host)
            elif page == ScreenPage.PAUSED:
                host.print_state = FEATHER.PrintState.PAUSED
                host.print_stats.status['state'] = 'paused'
                host._show_page(page)
            for opened in (False, True):
                with self.subTest(page=page, opened=opened):
                    if opened:
                        box = quick_hitbox(host)
                        click(host, box.x + 5, box.y + 5)
                        self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
                    dialog = host._current_dialog_instance()
                    frames = len(capture.submitted)
                    with mock.patch.object(host, '_paint_page_values',
                                           wraps=host._paint_page_values) as paint:
                        # mod_params:changed does not carry a key, and may be
                        # sent repeatedly for unrelated settings in one batch.
                        for i in range(10):
                            host.params.variables['chamber_light'] = 40 + i
                            host._quick_settings_changed()
                        host.params.variables[other_flag] = not host.params.variables[other_flag]
                        host._quick_settings_changed()
                        paint.assert_not_called()
                        self.assertEqual(len(capture.submitted), frames)
                        self.assertIs(host._current_dialog_instance(), dialog)

                        host.params.variables[active_flag] = False
                        host._quick_settings_changed()
                        paint.assert_called_once()
                        self.assertIsNone(host._current_dialog())
                        self.assertIsNone(quick_hitbox(host))
                        frames = len(capture.submitted)
                        host._quick_settings_changed()
                        paint.assert_called_once()
                        self.assertEqual(len(capture.submitted), frames)

                        host.params.variables[active_flag] = True
                        host._quick_settings_changed()
                        self.assertEqual(paint.call_count, 2)
                        self.assertIsNotNone(quick_hitbox(host))
                        frames = len(capture.submitted)
                        host._quick_settings_changed()
                        self.assertEqual(paint.call_count, 2)
                        self.assertEqual(len(capture.submitted), frames)

        host._show_page(ScreenPage.MAIN_MENU)
        frames = len(capture.submitted)
        host.params.variables.update({QUICK_ON_HOME: False, QUICK_ON_PRINT: False})
        host._quick_settings_changed()
        self.assertEqual(len(capture.submitted), frames)
        host._show_page(ScreenPage.IDLE_HOME)
        self.assertIsNone(quick_hitbox(host))
        frames = len(capture.submitted)
        with mock.patch.object(host, '_paint_page_values',
                               wraps=host._paint_page_values) as paint:
            host._quick_settings_changed()
            paint.assert_not_called()
        self.assertEqual(len(capture.submitted), frames)

    def test_partial_paint_between_two_settings_changes_tracks_current_layout(self):
        host, capture = screen(state='printing')
        for page, flag in ((ScreenPage.IDLE_HOME, QUICK_ON_HOME),
                           (ScreenPage.PRINTING, QUICK_ON_PRINT)):
            with self.subTest(page=page):
                if page == ScreenPage.PRINTING:
                    show_print(host)
                self.assertIsNotNone(quick_hitbox(host))
                host.params.variables[flag] = False
                # Toast/animation paints do not normally write all page values.
                # If one observes this new layout before the queued mod_params
                # event, the next event must compare against that layout.
                host._toast("SETTINGS PENDING")
                self.assertIsNone(quick_hitbox(host))
                host.params.variables[flag] = True
                with mock.patch.object(host, '_paint_page_values',
                                       wraps=host._paint_page_values) as paint:
                    host._quick_settings_changed()
                    self.assertIsNotNone(quick_hitbox(host))
                    frames = len(capture.submitted)
                    host._quick_settings_changed()
                    paint.assert_called_once()
                    self.assertEqual(len(capture.submitted), frames)

    def test_disable_quick_still_closes_open_dialog_after_another_page_paint(self):
        host, capture = screen()
        box = quick_hitbox(host)
        click(host, box.x + 5, box.y + 5)
        self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
        host.params.variables[QUICK_ON_HOME] = False
        # Another legitimate page-values write can happen before the queued
        # settings notification. The cached layout is already up to date,
        # but the dialog must still be retired immediately.
        host._paint_page_values()
        host._quick_settings_changed()
        self.assertIsNone(host._current_dialog())
        self.assertIsNone(quick_hitbox(host))
        frames = len(capture.submitted)
        with mock.patch.object(host, '_paint_page_values',
                               wraps=host._paint_page_values) as paint:
            host._quick_settings_changed()
            paint.assert_not_called()
        self.assertEqual(len(capture.submitted), frames)

    def test_disable_quick_under_cover_retires_it_without_repainting_unchanged_layout(self):
        host, capture = screen()
        box = quick_hitbox(host)
        click(host, box.x + 5, box.y + 5)
        host._show_dialog(ScreenDialog.TOUCH_UNAVAILABLE, content={})
        self.assertIsNotNone(host._find_dialog(ScreenDialog.QUICK_ACTIONS))
        self.assertEqual(host._current_dialog(), ScreenDialog.TOUCH_UNAVAILABLE)
        host.params.variables[QUICK_ON_HOME] = False
        host._paint_page_values()
        frames = len(capture.submitted)
        host._quick_settings_changed()
        self.assertEqual(len(capture.submitted), frames)
        self.assertIsNone(host._find_dialog(ScreenDialog.QUICK_ACTIONS))
        self.assertEqual(host._current_dialog(), ScreenDialog.TOUCH_UNAVAILABLE)
        host._close_dialog(ScreenDialog.TOUCH_UNAVAILABLE)
        self.assertIsNone(host._current_dialog())
        self.assertIsNone(quick_hitbox(host))

    def test_disabled_print_layout_keeps_all_unrelated_geometry_even_when_compact(self):
        from ff5m_ui.printing.page import PrintingRef, create_page, set_quick
        from ui.layout import Rect
        fixed = (PrintingRef.HEADER, PrintingRef.FILENAME, PrintingRef.STATUS,
                 PrintingRef.PROGRESS, PrintingRef.PROGRESS_VALUE, PrintingRef.PREVIEW,
                 PrintingRef.PREVIEW_BOX, PrintingRef.PAUSE, PrintingRef.Z_ADJUST,
                 PrintingRef.MORE, PrintingRef.CANCEL)
        for bounds in (Rect(0, 0, 800, 442), Rect(0, 0, 640, 400)):
            with self.subTest(bounds=bounds):
                default, plain = create_page(bounds), create_page(bounds)
                set_quick(plain, False)
                for page in (default, plain):
                    page.prepare_layout()
                for ref in fixed:
                    self.assertEqual(default.rect(ref), plain.rect(ref), ref)
                button = default.rect('printing.quick')
                self.assertEqual((button.x, button.width), (25, 38))
                self.assertEqual(plain.rect(PrintingRef.ELAPSED).x, 20)
                self.assertEqual(default.rect(PrintingRef.ELAPSED).x, 75)
                self.assertEqual(default.rect(PrintingRef.LAYER).x, 75)
                self.assertLessEqual(button.bottom, default.rect(PrintingRef.PREVIEW).bottom)
                renderer = FEATHER.FeatherRenderer()
                capture = RenderCapture(renderer)
                renderer.send(plain.draw(renderer))
                self.assertIsNone(tapped_action(capture.latest.hitboxes, button.x + 1, button.y + 1))
                self.assertEqual(plain.rect(PrintingRef.ELAPSED).x, 20)
                set_quick(plain, True)
                renderer.send(plain.draw(renderer))
                self.assertEqual(tapped_action(capture.latest.hitboxes, button.x + 1, button.y + 1), 'nav.quick')
                self.assertEqual(plain.rect(PrintingRef.ELAPSED).x, 75)

    def test_menu_is_retired_when_external_navigation_leaves_home(self):
        host, _ = screen()
        click(host, 44, 138)
        host._show_page(ScreenPage.MAIN_MENU)
        self.assertIsNone(host._find_dialog(ScreenDialog.QUICK_ACTIONS))
        host._show_page(ScreenPage.IDLE_HOME)
        self.assertIsNone(host._current_dialog())


class QuickWorkflowTest(unittest.TestCase):
    def open(self, **kwargs):
        host, capture = screen(**kwargs)
        click(host, 44, 138)
        self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
        return host, capture

    def assertUnavailable(self, host, wire):
        self.assertNotIn(wire, host.renderer.shown_actions())
        before = list(host.gcode.commands)
        tap(host, wire)
        self.assertEqual(host.gcode.commands, before)

    def test_defaults_disabled_shows_only_custom_actions_or_an_empty_menu(self):
        import configparser
        import tempfile
        from pathlib import Path
        from feather.quick.config import load_actions
        from tests.test_klipper_plugins import configfile

        custom = '''
[feather_quick user.tools]
items:
  menu "TOOLS"
    command "STATUS"
      keep_open: yes
      gcode: STATUS
    end
  end
'''
        with tempfile.TemporaryDirectory() as tmp:
            for contribution in ('', custom):
                with self.subTest(custom=bool(contribution)):
                    host, capture = screen(pro=True)
                    host.macros['STATUS'] = object()
                    parser = configparser.RawConfigParser()
                    parser.read_string('[feather_screen]\nquick_actions_defaults: no\n' + contribution)
                    cfg = configfile.ConfigWrapper(None, parser, {}, 'feather_screen')
                    host.quick_actions = load_actions(cfg, manifest=Path(tmp)/'plugins.cfg')
                    click(host, 44, 138)
                    self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
                    for key in (Key.LIGHT, Key.AIR, Key.POWER):
                        self.assertNotIn(action(key).wire_id, host.renderer.shown_actions())
                    if contribution:
                        tap(host, action(Key.SUBMENU, (0,)).wire_id)
                        tap(host, action(Key.MACRO, (0, 0)).wire_id)
                        self.assertEqual(host.gcode.commands, ['STATUS'])
                        self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
                        self.assertTrue(capture.latest.has_text('TOOLS'))
                        tap(host, action(Key.MENU).wire_id)
                    else:
                        self.assertTrue(capture.latest.has_text('NO ACTIONS AVAILABLE'))
                    tap(host, action(Key.CLOSE).wire_id)
                    self.assertIsNone(host._current_dialog())

    def test_independent_wrap_rows_mixed_with_labels_paginate_without_losing_actions(self):
        blocks = """row
label "BED": { printer.heater_bed.temperature }
command "ONE": USER_MENU
end
wrap
command "TWO": USER_MENU
command "THREE": USER_MENU
command "FOUR": USER_MENU
command "FIVE": USER_MENU
end
row
command "SIX": USER_MENU
end
row
command "SEVEN": USER_MENU
end
wrap
command "EIGHT": USER_MENU
end
wrap
command "NINE": USER_MENU
command "TEN": USER_MENU
command "ELEVEN": USER_MENU
command "TWELVE": USER_MENU
command "THIRTEEN": USER_MENU
end"""
        for nested in (False, True):
            with self.subTest(nested=nested):
                host, capture = self.open(favorites='LIGHT', extra=(
                    'menu "TEST"\n' + blocks + '\nend' if nested else blocks))
                prefix, offset = ((1,), 0) if nested else ((), 1)
                if nested:
                    tap(host, action(Key.SUBMENU, prefix).wire_id)
                seen = {}
                def bounds(i):
                    return capture.latest.button(action(Key.MACRO, prefix + (i + offset,)).wire_id).bounds
                def collect(page):
                    for i in range(1, 14):
                        wire = action(Key.MACRO, prefix + (i + offset,)).wire_id
                        if wire in host.renderer.shown_actions():
                            rect = bounds(i)
                            self.assertNotIn(i, seen)
                            self.assertGreaterEqual(rect.height, 44)
                            self.assertLessEqual(rect.bottom, capture.latest.button(
                                action(Key.MENU if nested else Key.CLOSE).wire_id).bounds.y)
                            seen[i] = (page, rect.y)
                label = capture.latest.text('BED: 25')
                self.assertLess(label.x, bounds(1).x)
                self.assertTrue(bounds(1).y <= label.y <= bounds(1).bottom)
                click(host, label.x + 2, label.y)
                self.assertFalse(host.gcode.commands)
                self.assertEqual(len({bounds(i).y for i in (2, 3, 4, 5)}), 1)
                collect(0)
                tap(host, action(Key.PAGE, 1).wire_id)
                collect(1)
                self.assertEqual(set(seen), set(range(1, 14)))
                self.assertTrue(seen[5] < seen[6] < seen[7] < seen[8] < seen[9])
                self.assertEqual(len({seen[i] for i in (9, 10, 11, 12)}), 1)
                self.assertTrue(seen[12] < seen[13])
                tap(host, action(Key.PAGE, 0).wire_id)
                box = bounds(1)
                click(host, box.x + box.width // 2, box.y + box.height // 2)
                self.assertEqual(host.gcode.commands, ['USER_MENU'])

    def test_rules_between_groups_are_passive_and_suppressed_at_page_boundaries(self):
        items = """menu "WORKBENCH"
separator
row
command "FIRST": USER_MENU
end
separator
separator
wrap
command "A": USER_MENU
command "B": USER_MENU
command "C": USER_MENU
command "D": USER_MENU
end
separator
command "SINGLE": USER_MENU
separator
row
label "BED": { printer.heater_bed.temperature }
command "ADJUST"
keep_open: yes
gcode: FILTER_ON
end
end
separator
menu "DETAILS"
separator
command "DO": USER_MENU
separator
end
separator
end"""
        groups = (("feather_quick bench", items, "{ 'gcode_macro FILTER' in printer }"),
                  ("feather_quick extra", 'separator\ncommand "SECOND PACKAGE": USER_MENU', None))
        for state, page in (("idle", ScreenPage.IDLE_HOME), ("printing", ScreenPage.PRINTING),
                            ("paused", ScreenPage.PAUSED)):
            with self.subTest(state=state):
                host, capture = screen(state=state, favorites="LIGHT", groups=groups)
                if state != "idle":
                    show_print(host, page)
                def bounds(key, path=None):
                    return capture.latest.button(action(key, path).wire_id).bounds
                def press(key, path=None):
                    box = bounds(key, path)
                    click(host, box.x + box.width // 2, box.y + box.height // 2)
                def rules_between(upper, lower):
                    return [shape.bounds for shape in capture.latest.shapes
                            if shape.kind == "fill" and shape.bounds.height == 1
                            and (shape.bounds.x, shape.bounds.width) == (first.x, first.width)
                            and upper <= shape.bounds.y < lower]
                box = quick_hitbox(host)
                click(host, box.x + 5, box.y + 5)
                press(Key.SUBMENU, (1,))
                first, a, d, single, adjust = (bounds(Key.MACRO, (1, n)) for n in (1, 4, 7, 9, 12))
                self.assertEqual(a.y, d.y)
                self.assertGreaterEqual(a.width, 160)
                self.assertGreaterEqual(a.height, 44)
                for upper, lower in ((first, a), (d, single), (single, adjust)):
                    lines = rules_between(upper.bottom, lower.y)
                    self.assertEqual(len(lines), 1)
                    self.assertGreaterEqual(lines[0].y - upper.bottom, 8)
                    self.assertGreaterEqual(lower.y - lines[0].bottom, 8)
                    self.assertNotIn(click(host, lines[0].x + 5, lines[0].y),
                                     (action(Key.MACRO, (1, 9)).wire_id, action(Key.MACRO, (1, 12)).wire_id))
                self.assertFalse(rules_between(a.bottom, d.y))
                self.assertFalse(host.gcode.commands)
                host.heater_bed.status['temperature'] = 32
                host._update_cycle(host.reactor.now)
                self.assertTrue(capture.latest.has_text("BED: 32"))
                press(Key.PAGE, 1)
                detail = bounds(Key.SUBMENU, (1, 14))
                title = capture.latest.text("WORKBENCH")
                self.assertFalse(rules_between(title.y + 5, detail.y))
                # Only Feather's ordinary footer rule follows the last control.
                self.assertEqual(len(rules_between(detail.bottom, bounds(Key.PAGE, 0).y)), 1)
                press(Key.SUBMENU, (1, 14))
                press(Key.SUBMENU, (1,))
                self.assertIn(action(Key.SUBMENU, (1, 14)).wire_id, host.renderer.shown_actions())
                press(Key.PAGE, 0)
                mutex, pending = self.hold_dispatcher(host)
                press(Key.MACRO, (1, 12))
                self.assertEqual(len(pending), 1)
                self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
                del host.hardware['gcode_macro FILTER']
                host._update_cycle(host.reactor.now)
                self.assertTrue(capture.latest.has_text('QUICK ACTIONS'))
                self.release_dispatcher(host, mutex, pending)
                self.assertFalse(host.gcode.commands)

    def test_plugin_when_rechecked_in_submenu_and_before_queued_dispatch(self):
        group = ('feather_quick filter', 'menu "FILTER"\ncommand "APPLY"\n'
                 'keep_open: yes\ngcode: FILTER_ON\nend\nend',
                 "{ 'gcode_macro FILTER' in printer }")
        host, capture = self.open(favorites='LIGHT', groups=(group,))
        tap(host, action(Key.SUBMENU, (1,)).wire_id)
        self.assertTrue(capture.latest.has_text('FILTER'))
        mutex, pending = self.hold_dispatcher(host)
        tap(host, action(Key.MACRO, (1, 0)).wire_id)
        self.assertEqual(len(pending), 1)
        del host.hardware['gcode_macro FILTER']
        host._update_cycle(host.reactor.now)
        self.assertTrue(capture.latest.has_text('QUICK ACTIONS'))
        self.assertNotIn(action(Key.SUBMENU, (1,)).wire_id, host.renderer.shown_actions())
        self.release_dispatcher(host, mutex, pending)
        self.assertEqual(host.gcode.commands, [])

    def test_ninth_ungrouped_plugin_keeps_root_grid_and_back_returns_to_child_page(self):
        favorites = "LIGHT\n" + "\n".join("B%d | USER_MENU" % i for i in range(1, 8))
        commands = lambda n: "\n".join('command "C%d": USER_MENU' % i for i in range(n))
        def press(host, capture, key, payload=None):
            box = capture.latest.button(action(key, payload).wire_id).bounds
            return click(host, box.x + box.width // 2, box.y + box.height // 2)
        for state, surface in (("idle", ScreenPage.IDLE_HOME), ("printing", ScreenPage.PRINTING),
                               ("paused", ScreenPage.PAUSED)):
            with self.subTest(state=state):
                first = ('feather_quick first', 'menu "PLUGIN"\ncommand "RUN": USER_MENU\nend', None)
                host, capture = screen(state=state, favorites=favorites, groups=(first,))
                if state != "idle":
                    show_print(host, surface)
                box = quick_hitbox(host)
                click(host, box.x + 5, box.y + 5)
                left = capture.latest.button(action(Key.LIGHT).wire_id).bounds
                right = capture.latest.button(action(Key.MACRO, (1,)).wire_id).bounds
                self.assertEqual(left.y, right.y)
                self.assertLess(left.x, right.x)
                self.assertIn(action(Key.SUBMENU, (8,)).wire_id, host.renderer.shown_actions())
                self.assertNotIn(action(Key.PAGE, 1).wire_id, host.renderer.shown_actions())

                second = ('feather_quick last', commands(4) + '\nmenu "PARENT"\n' + commands(6) +
                          '\nmenu "CHILD"\ncommand "RUN": USER_MENU\nend\nend', None)
                host, capture = screen(state=state, favorites=favorites, groups=(second,))
                if state != "idle":
                    show_print(host, surface)
                box = quick_hitbox(host)
                click(host, box.x + 5, box.y + 5)
                press(host, capture, Key.PAGE, 1)
                press(host, capture, Key.SUBMENU, (12,))
                press(host, capture, Key.PAGE, 1)
                press(host, capture, Key.SUBMENU, (12, 6))
                press(host, capture, Key.SUBMENU, (12,))
                self.assertIn(action(Key.SUBMENU, (12, 6)).wire_id, host.renderer.shown_actions())
                press(host, capture, Key.MENU)
                self.assertIn(action(Key.SUBMENU, (12,)).wire_id, host.renderer.shown_actions())
                self.assertFalse(host.gcode.commands)

    def test_hidden_page_and_closed_quick_do_not_poll_label_provider(self):
        blocks = "\n".join('command "B%d": USER_MENU' % i for i in range(11))
        extra = blocks + '\nlabel "LAST": { printer.probe.value }'
        host, capture = screen(favorites="LIGHT", extra=extra)
        probe = mock.Mock()
        probe.get_status.return_value = {"value": 7}
        host.hardware['probe'] = probe
        click(host, 44, 138)
        host._update_cycle(host.reactor.now)
        probe.get_status.assert_not_called()
        tap(host, action(Key.PAGE, 1).wire_id)
        self.assertTrue(capture.latest.has_text("LAST: 7"))
        probe.get_status.reset_mock()
        first = len(capture.frames)
        host._update_cycle(host.reactor.now)
        self.assertFalse(any(frame.has_text("LAST: 7") for frame in capture.frames[first:]))
        probe.get_status.assert_called_once()
        tap(host, action(Key.CLOSE).wire_id)
        probe.get_status.reset_mock()
        host._update_cycle(host.reactor.now)
        probe.get_status.assert_not_called()

    def test_light_uses_live_output_and_preserves_saved_brightness(self):
        host, capture = self.open()
        self.assertEqual(capture.latest.button(action(Key.LIGHT).wire_id).label, 'LIGHT: ON')
        tap(host, action(Key.LIGHT).wire_id)
        self.assertEqual(host.gcode.commands, ['LED_OFF'])
        host.chamber_light.status['color_data'] = [(0, 0, 0, 0)]
        host._update_cycle(host.reactor.now)
        self.assertEqual(capture.latest.button(action(Key.LIGHT).wire_id).label, 'LIGHT: OFF')
        tap(host, action(Key.LIGHT).wire_id)
        self.assertEqual(host.gcode.commands, ['LED_OFF', 'LED_ON'])
        self.assertEqual(host.params.variables['chamber_light'], 35)

    def test_pro_air_modes_use_real_macros_and_external_state(self):
        host, capture = self.open(pro=True)
        self.assertEqual(capture.latest.button(action(Key.AIR).wire_id).label, 'AIR: OFF ›')
        tap(host, action(Key.AIR).wire_id)
        tap(host, action(Key.SET_AIR, 'EXTERNAL').wire_id)
        self.assertEqual(host.gcode.commands, ['AIR_CIRCULATION_EXTERNAL'])
        host.hardware['fan_generic internal_fan'].status['speed'] = .8
        host.hardware['fan_generic external_fan'].status['speed'] = 1
        host.hardware['servo my_servo'].status['value'] = .0025/.020
        host._update_cycle(host.reactor.now)
        self.assertTrue(capture.latest.has_text('CURRENT: EXTERNAL'))
        tap(host, action(Key.SET_AIR, 'OFF').wire_id)
        self.assertEqual(host.gcode.commands[-1], 'AIR_CIRCULATION_STOP')

    def test_non_pro_has_no_air_even_with_dummy_hardware_objects(self):
        host, _ = self.open(pro=False)
        self.assertUnavailable(host, action(Key.AIR).wire_id)

    def test_home_actions_work_at_standby_during_print_and_while_paused(self):
        for state in ('idle', 'printing', 'paused'):
            with self.subTest(state=state):
                host, _ = self.open(state=state, pro=True)
                power = action(Key.POWER).wire_id
                if state == 'idle':
                    self.assertIn(power, host.renderer.shown_actions())
                else:
                    self.assertUnavailable(host, power)
                tap(host, action(Key.LIGHT).wire_id)
                tap(host, action(Key.AIR).wire_id)
                tap(host, action(Key.SET_AIR, 'INTERNAL').wire_id)
                tap(host, action(Key.MENU).wire_id)
                macro = action(Key.MACRO, (3,)).wire_id
                self.assertIn(macro, host.renderer.shown_actions())
                tap(host, macro)
                self.assertEqual(host.gcode.commands, ['LED_OFF', 'AIR_CIRCULATION_INTERNAL', 'USER_MENU'])
                self.assertIsNone(host._current_dialog())

    def test_print_and_pause_tap_use_same_quick_and_return_to_same_surface(self):
        for state, page in (('printing', ScreenPage.PRINTING), ('paused', ScreenPage.PAUSED)):
            with self.subTest(state=state):
                host, capture = screen(state=state, pro=True)
                show_print(host, page)
                self.assertEqual(click(host, 44, 288), 'nav.quick')
                self.assertTrue(capture.latest.has_text('QUICK ACTIONS'))
                self.assertUnavailable(host, action(Key.POWER).wire_id)
                tap(host, action(Key.LIGHT).wire_id)
                tap(host, action(Key.CLOSE).wire_id)
                self.assertEqual(host.page, page)
                self.assertIsNone(host._current_dialog())
                self.assertEqual(click(host, 44, 288), 'nav.quick')
                tap(host, action(Key.MACRO, (3,)).wire_id)
                self.assertEqual(host.gcode.commands, ['LED_OFF', 'USER_MENU'])
                self.assertEqual(host.page, page)
                self.assertIsNone(host._current_dialog())

    def test_print_quick_keeps_existing_abort_touch_even_during_a_command(self):
        host, _ = screen(state='printing')
        show_print(host)
        abort = next(h for h in shown_hitboxes(host.renderer) if h.action == 'global.abort')
        self.assertEqual(click(host, 44, 288), 'nav.quick')
        host.command_depth = 1
        self.assertEqual(click(host, abort.x + 10, abort.y + 10), 'global.abort')
        self.assertEqual(host.gcode.commands, ['M112'])

    def test_power_needs_explicit_confirmation_and_rechecks_at_final_tap(self):
        host, capture = self.open()
        tap(host, action(Key.POWER).wire_id)
        tap(host, action(Key.CONFIRM_POWER, 'SHUTDOWN').wire_id)
        self.assertTrue(capture.latest.has_text('SHUTDOWN PRINTER?'))
        self.assertEqual(host.gcode.commands, [])
        host.print_stats.status['state'] = 'printing'  # before next UI refresh
        tap(host, action(Key.RUN_POWER, 'SHUTDOWN').wire_id)
        self.assertEqual(host.gcode.commands, [])
        self.assertUnavailable(host, action(Key.RUN_POWER, 'SHUTDOWN').wire_id)
        self.assertTrue(capture.latest.has_text('QUICK ACTIONS'))
        self.assertIn(action(Key.MACRO, (3,)).wire_id, host.renderer.shown_actions())

    def test_confirmed_idle_power_uses_existing_macro(self):
        for command in ('REBOOT', 'SHUTDOWN'):
            host, _ = self.open()
            tap(host, action(Key.POWER).wire_id)
            tap(host, action(Key.CONFIRM_POWER, command).wire_id)
            tap(host, action(Key.RUN_POWER, command).wire_id)
            self.assertEqual(host.gcode.commands, [command])
            self.assertIsNone(host._current_dialog())

    def test_macro_opens_native_prompt_without_quick_replacing_it(self):
        host, capture = self.open()
        def execute(command):
            host.gcode.commands.append(command)
            host._handle_gcode_output('\n'.join((
                '// action:prompt_begin My custom dialog', '// action:prompt_text Choose a profile',
                '// action:prompt_footer_button Done|USER_DONE', '// action:prompt_show')))
        host.gcode.run_script = execute
        tap(host, action(Key.MACRO, (3,)).wire_id)
        self.assertEqual(host.gcode.commands, ['USER_MENU'])
        self.assertEqual(host._current_dialog(), ScreenDialog.ACTION_PROMPT)
        self.assertIsNone(host._find_dialog(ScreenDialog.QUICK_ACTIONS))
        self.assertTrue(capture.latest.has_text('MY CUSTOM DIALOG'))
        self.assertNotEqual(host.toast_message, 'ACTION COMPLETE')
        host._handle_gcode_output('// action:prompt_end')
        self.assertIsNone(host._current_dialog())

    def test_pending_recovery_and_operation_still_block_power(self):
        for kind in ('recovery', 'operation'):
            with self.subTest(kind=kind):
                host, _ = self.open()
                if kind == 'recovery':
                    host.resurrection = StatusObject({'available': True})
                else:
                    host.operation_context.status['contexts'] = ('Calibration',)
                # The touch arrives on an old frame with POWER still visible.
                tap(host, action(Key.POWER).wire_id)
                self.assertEqual(host.gcode.commands, [])
                self.assertUnavailable(host, action(Key.POWER).wire_id)

    def hold_dispatcher(self, host, reject=False):
        mutex = host.gcode.get_mutex()
        mutex.held = True
        host.command_depth = 1
        pending = []
        host.reactor.delayed_callbacks = []
        def schedule(callback, when=None):
            if reject:
                return False
            if when is None:
                pending.append(callback)
            else:
                host.reactor.delayed_callbacks.append((when, callback))
            return object()
        host.reactor.register_callback = schedule
        return mutex, pending

    def advance_dispatcher(self, host, delay):
        host.reactor.now += delay
        for when, callback in list(host.reactor.delayed_callbacks):
            if when <= host.reactor.now:
                host.reactor.delayed_callbacks.remove((when, callback))
                callback(host.reactor.now)

    def release_dispatcher(self, host, mutex, pending):
        mutex.held = False
        host.command_depth = 0
        for callback in pending:
            callback(host.reactor.now)

    def test_menu_touches_do_not_check_or_wait_for_the_gcode_mutex(self):
        host, capture = screen(favorites=DEFAULT_ACTIONS, extra="""menu "WORKSHOP"
command "STATUS": USER_MENU
end""")
        mutex, pending = self.hold_dispatcher(host)
        click(host, 44, 138)
        tap(host, action(Key.SUBMENU, (3,)).wire_id)
        self.assertTrue(capture.latest.has_text('WORKSHOP'))
        tap(host, action(Key.MENU).wire_id)
        self.assertTrue(capture.latest.has_text('QUICK ACTIONS'))
        tap(host, action(Key.CLOSE).wire_id)
        self.assertIsNone(host._current_dialog())
        self.assertEqual((mutex.checks, pending, host.gcode.commands), (0, [], []))
        self.assertEqual(host.toast_message, '')

    def test_busy_commands_queue_then_execute_without_blocking_navigation(self):
        host, capture = self.open()
        mutex, pending = self.hold_dispatcher(host)
        def normal_dispatch(command):
            with mutex:
                host.gcode.run_script_from_command(command)
        host.gcode.run_script = normal_dispatch
        tap(host, action(Key.MACRO, (3,)).wire_id)
        self.assertIsNone(host._current_dialog())
        self.assertEqual(host.toast_message, 'PRINTER BUSY. ACTION QUEUED UNTIL COMMANDS FINISH')
        self.assertTrue(capture.latest.has_text('PRINTER BUSY. ACTION QUEUED UNTIL COMMANDS FINISH'))
        self.assertEqual((len(pending), host.gcode.commands), (1, []))
        click(host, 44, 138)
        self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
        self.assertUnavailable(host, action(Key.MACRO, (3,)).wire_id)
        self.assertEqual(len(pending), 1)
        self.release_dispatcher(host, mutex, pending)
        self.assertEqual(host.gcode.commands, ['USER_MENU'])
        self.assertIn(action(Key.MACRO, (3,)).wire_id, host.renderer.shown_actions())

    def test_light_waits_once_while_dispatcher_is_busy_and_returns_to_live_state(self):
        for depth in (0, 1):
            with self.subTest(command_depth=depth):
                host, capture = self.open(state='printing')
                mutex, pending = self.hold_dispatcher(host)
                host.command_depth = depth
                wire = action(Key.LIGHT).wire_id
                def execute(command):
                    host.gcode.commands.append(command)
                    host.chamber_light.status['color_data'] = [(0, 0, 0, 0)]
                host.gcode.run_script_from_command = execute
                first = len(capture.batches)
                tap(host, wire)
                self.assertEqual(host.toast_message, 'PRINTER BUSY. ACTION QUEUED UNTIL COMMANDS FINISH')
                self.assertTrue(capture.latest.has_text('PRINTER BUSY. ACTION QUEUED UNTIL COMMANDS FINISH'))
                self.assertNotIn(wire, host.renderer.shown_actions())
                self.advance_dispatcher(host, 0.49)
                self.assertFalse(any('"LIGHT: PENDING"' in command
                                     for batch in capture.batches[first:] for command in batch))
                self.advance_dispatcher(host, 0.02)
                self.assertTrue(any('"LIGHT: PENDING"' in command
                                    for batch in capture.batches[first:] for command in batch))
                self.assertUnavailable(host, wire)
                host._handle_quick_action(action(Key.LIGHT))
                tap(host, action(Key.CLOSE).wire_id)
                click(host, 44, 138)
                self.assertUnavailable(host, wire)
                self.assertEqual((len(pending), host.gcode.commands), (1, []))
                self.release_dispatcher(host, mutex, pending)
                self.assertEqual(host.gcode.commands, ['LED_OFF'])
                self.assertEqual(host.toast_message, 'ACTION COMPLETE')
                self.assertEqual(capture.latest.button(wire).label, 'LIGHT: OFF')

    def test_queued_compact_command_keeps_its_pending_line_and_neighbor_target(self):
        for keep_open in ("yes", "no"):
            with self.subTest(keep_open=keep_open):
                host, cap = screen(favorites="LIGHT", extra=(
                    'row\ncommand "ПРОФИЛЬ"\nkeep_open: %s\ngcode: USER_MENU\nend\ncommand "B": FILTER_ON\nend' % keep_open))
                q = quick_hitbox(host)
                click(host, q.x + 3, q.y + 3)
                button = cap.latest.button(action(Key.MACRO, (1,)).wire_id).bounds
                neighbor = action(Key.MACRO, (2,)).wire_id
                before = cap.latest.button(neighbor).bounds
                mutex, jobs = self.hold_dispatcher(host)
                click(host, button.x + button.width//2, button.y + button.height//2)
                if keep_open == "no":
                    q = quick_hitbox(host)
                    click(host, q.x + 3, q.y + 3)
                self.advance_dispatcher(host, .51)
                self.assertTrue(cap.latest.has_text('ПРОФИЛЬ'))
                self.assertTrue(cap.latest.has_text('PENDING'))
                self.assertEqual(cap.latest.button(neighbor).bounds, before)
                self.release_dispatcher(host, mutex, jobs)
                self.assertEqual(host.gcode.commands, ['USER_MENU'])
                self.assertEqual(cap.latest.button(neighbor).bounds, before)

    def test_quick_light_finishing_before_half_a_second_never_draws_pending(self):
        host, capture = self.open()
        mutex, pending = self.hold_dispatcher(host)
        wire = action(Key.LIGHT).wire_id
        def execute(command):
            host.gcode.commands.append(command)
            host.chamber_light.status['color_data'] = [(0, 0, 0, 0)]
        host.gcode.run_script_from_command = execute
        first = len(capture.batches)
        tap(host, wire)
        self.assertNotIn(wire, host.renderer.shown_actions())
        self.advance_dispatcher(host, 0.2)
        self.release_dispatcher(host, mutex, pending)
        self.advance_dispatcher(host, 0.4)
        self.assertFalse(any('"LIGHT: PENDING"' in command
                             for batch in capture.batches[first:] for command in batch))
        self.assertEqual(host.gcode.commands, ['LED_OFF'])
        self.assertEqual(capture.latest.button(wire).label, 'LIGHT: OFF')

    def test_queued_macro_opens_prompt_without_leaving_a_completion_or_queue_toast(self):
        for earlier_command_completed in (False, True):
            with self.subTest(earlier_command_completed=earlier_command_completed):
                host, capture = self.open()
                mutex, pending = self.hold_dispatcher(host)
                def execute(command):
                    host.gcode.commands.append(command)
                    host._handle_gcode_output('// action:prompt_begin Queued dialog\n// action:prompt_show')
                host.gcode.run_script_from_command = execute
                tap(host, action(Key.MACRO, (3,)).wire_id)
                self.assertEqual(host.toast_message, 'PRINTER BUSY. ACTION QUEUED UNTIL COMMANDS FINISH')
                if earlier_command_completed:
                    host._toast('ACTION COMPLETE')
                self.release_dispatcher(host, mutex, pending)
                self.assertEqual(host.gcode.commands, ['USER_MENU'])
                self.assertEqual(host._current_dialog(), ScreenDialog.ACTION_PROMPT)
                self.assertEqual(host.toast_message, '')
                self.assertTrue(capture.latest.has_text('QUEUED DIALOG'))

    def test_failed_queued_light_releases_button_and_does_not_claim_success(self):
        host, _ = self.open()
        mutex, pending = self.hold_dispatcher(host)
        wire = action(Key.LIGHT).wire_id
        host.gcode.run_script_from_command = mock.Mock(side_effect=RuntimeError('LED failed'))
        tap(host, wire)
        self.assertUnavailable(host, wire)
        self.release_dispatcher(host, mutex, pending)
        self.assertEqual(host._current_dialog(), ScreenDialog.MESSAGE)
        self.assertNotEqual(host.toast_message, 'ACTION COMPLETE')
        tap(host, 'message.ok')
        click(host, 44, 138)
        self.assertIn(wire, host.renderer.shown_actions())

    def test_air_modes_wait_as_one_action_without_disabling_navigation(self):
        host, capture = self.open(pro=True)
        mutex, pending = self.hold_dispatcher(host)
        tap(host, action(Key.AIR).wire_id)
        tap(host, action(Key.SET_AIR, 'EXTERNAL').wire_id)
        self.assertFalse(capture.latest.has_text('ACTION PENDING'))
        self.advance_dispatcher(host, 0.51)
        self.assertTrue(any(frame.has_text('ACTION PENDING') for frame in capture.frames[-3:]))
        for value in ('OFF', 'INTERNAL', 'EXTERNAL'):
            self.assertUnavailable(host, action(Key.SET_AIR, value).wire_id)
        tap(host, action(Key.MENU).wire_id)
        tap(host, action(Key.AIR).wire_id)
        self.assertEqual(len(pending), 1)
        self.release_dispatcher(host, mutex, pending)
        self.assertEqual(host.gcode.commands, ['AIR_CIRCULATION_EXTERNAL'])
        self.assertIn(action(Key.SET_AIR, 'OFF').wire_id, host.renderer.shown_actions())

    def test_busy_toggle_rechecks_scope_and_live_selection_before_dispatch(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                host, _ = self.open(state='printing', favorites=DEFAULT_ACTIONS, extra="""toggle "FILTER"
state: { printer["gcode_macro FILTER"].enabled }
on: FILTER_ON
off: FILTER_OFF
during_print: yes
end""")
                mutex, pending = self.hold_dispatcher(host)
                tap(host, action(Key.TOGGLE, (3,)).wire_id)
                self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
                self.assertEqual(host.toast_message, 'PRINTER BUSY. ACTION QUEUED UNTIL COMMANDS FINISH')
                self.assertEqual((len(pending), host.gcode.commands), (1, []))
                self.assertUnavailable(host, action(Key.TOGGLE, (3,)).wire_id)
                host._handle_quick_action(action(Key.TOGGLE, (3,)))
                self.assertEqual(len(pending), 1)
                if changed:
                    host.hardware['gcode_macro FILTER'].status['enabled'] = 1
                self.release_dispatcher(host, mutex, pending)
                self.assertEqual(host.gcode.commands, [] if changed else ['FILTER_ON'])
                self.assertIn(action(Key.TOGGLE, (3,)).wire_id, host.renderer.shown_actions())
                if changed:
                    self.assertEqual(host.toast_message, 'ACTION NO LONGER AVAILABLE')

    def test_queued_toggle_with_a_shared_macro_preserves_the_requested_direction(self):
        config = ('toggle "FILTER"\nstate: { printer["gcode_macro FILTER"].enabled }\n'
                  'on: FILTER_TOGGLE\noff: FILTER_TOGGLE\nend')
        for start in (False, True):
            for external_change in (False, True):
                with self.subTest(start=start, external_change=external_change):
                    host, capture = screen(favorites='LIGHT', extra=config)
                    host.macros['FILTER_TOGGLE'] = object()
                    live = host.hardware['gcode_macro FILTER'].status
                    live['enabled'] = start
                    def execute(command):
                        host.gcode.commands.append(command)
                        live['enabled'] = not live['enabled']
                    host.gcode.run_script_from_command = execute
                    click(host, 44, 138)
                    button = capture.latest.button(action(Key.TOGGLE, (1,)).wire_id).bounds
                    mutex, pending = self.hold_dispatcher(host)
                    click(host, button.x + button.width // 2, button.y + button.height // 2)
                    self.assertEqual(len(pending), 1)
                    if external_change:
                        live['enabled'] = not start
                    self.release_dispatcher(host, mutex, pending)
                    self.assertEqual(host.gcode.commands, [] if external_change else ['FILTER_TOGGLE'])
                    self.assertEqual(live['enabled'], not start)

    def test_queued_idle_command_is_rejected_if_a_job_starts_or_prompt_takes_priority(self):
        for show_prompt in (False, True):
            with self.subTest(prompt=show_prompt):
                host, _ = self.open(favorites=DEFAULT_ACTIONS, extra="""command "PARK HEAD"
gcode: PARK_HEAD
during_print: no
end""")
                mutex, pending = self.hold_dispatcher(host)
                tap(host, action(Key.MACRO, (3,)).wire_id)
                self.assertEqual(host.toast_message, 'PRINTER BUSY. ACTION QUEUED UNTIL COMMANDS FINISH')
                if show_prompt:
                    host._handle_gcode_output('// action:prompt_begin Calibration\n// action:prompt_show')
                else:
                    host.print_stats.status.update(state='printing', print_duration=2.0)
                    host.virtual_sdcard.active = True
                self.release_dispatcher(host, mutex, pending)
                self.assertEqual(host.gcode.commands, [])
                self.assertNotEqual(host.toast_message, 'ACTION COMPLETE')
                if show_prompt:
                    self.assertEqual(host._current_dialog(), ScreenDialog.ACTION_PROMPT)

    def test_power_never_waits_in_the_queue(self):
        host, _ = self.open()
        tap(host, action(Key.POWER).wire_id)
        tap(host, action(Key.CONFIRM_POWER, 'SHUTDOWN').wire_id)
        mutex, pending = self.hold_dispatcher(host)
        host.command_depth = 0   # A Klipper client, not Feather, owns the mutex.
        tap(host, action(Key.RUN_POWER, 'SHUTDOWN').wire_id)
        self.assertEqual((pending, host.gcode.commands), ([], []))
        mutex.held = False
        host.print_stats.status.update(state='printing', print_duration=3.0)
        tap(host, action(Key.RUN_POWER, 'SHUTDOWN').wire_id)
        self.assertEqual(host.gcode.commands, [])

    def test_busy_denial_and_immediate_error_never_claim_success(self):
        for rejected in (False, True):
            with self.subTest(rejected=rejected):
                host, _ = self.open()
                if rejected:
                    _, pending = self.hold_dispatcher(host, reject=True)
                else:
                    host.gcode.run_script = mock.Mock(side_effect=RuntimeError('macro failed'))
                tap(host, action(Key.MACRO, (3,)).wire_id)
                self.assertEqual(host._current_dialog(), ScreenDialog.MESSAGE)
                self.assertNotIn(host.toast_message, ('PRINTER BUSY. ACTION QUEUED UNTIL COMMANDS FINISH', 'ACTION COMPLETE'))

    def test_immediate_command_acknowledges_only_after_running(self):
        host, capture = self.open()
        def execute(command):
            self.assertNotEqual(host.toast_message, 'ACTION COMPLETE')
            host.gcode.commands.append(command)
        host.gcode.run_script = execute
        tap(host, action(Key.MACRO, (3,)).wire_id)
        self.assertEqual(host.gcode.commands, ['USER_MENU'])
        self.assertEqual(host.toast_message, 'ACTION COMPLETE')
        self.assertTrue(capture.latest.has_text('ACTION COMPLETE'))

    def test_keep_open_command_updates_the_live_label_and_submenu_title(self):
        extra = '''menu "Counter { printer['gcode_macro FILTER'].count }"
command "Increment: { printer['gcode_macro FILTER'].count }"
  keep_open: yes
  gcode: USER_MENU COUNT={ printer["gcode_macro FILTER"].count + 1 }
end
command "Finish"
  keep_open: no
  gcode: STATUS
end
end'''
        host, capture = screen(favorites=DEFAULT_ACTIONS, extra=extra)
        host.macros['STATUS'] = object()
        state = host.hardware['gcode_macro FILTER'].status
        state['count'] = 0
        def execute(command):
            host.gcode.commands.append(command)
            if command.startswith('USER_MENU COUNT='):
                state['count'] = int(command.partition('=')[2])
        host.gcode.run_script = execute
        submenu = action(Key.SUBMENU, (3,)).wire_id
        increment = action(Key.MACRO, (3, 0)).wire_id
        click(host, 44, 138)
        self.assertEqual(capture.latest.button(submenu).label, 'COUNTER 0 ›')
        tap(host, submenu)
        for count in (1, 2):
            tap(host, increment)
            self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
            self.assertEqual(capture.latest.button(increment).label, 'INCREMENT: %d' % count)
            self.assertTrue(capture.latest.has_text('COUNTER %d' % count))
        self.assertEqual(host.gcode.commands, ['USER_MENU COUNT=1', 'USER_MENU COUNT=2'])
        state['count'] = 5
        host._update_cycle(host.reactor.now)
        self.assertEqual(capture.latest.button(increment).label, 'INCREMENT: 5')
        self.assertTrue(capture.latest.has_text('COUNTER 5'))
        tap(host, action(Key.MACRO, (3, 1)).wire_id)
        self.assertIsNone(host._current_dialog())
        self.assertEqual(host.gcode.commands[-1], 'STATUS')

    def test_keep_open_queued_command_blocks_repeated_taps_then_updates_label(self):
        host, capture = self.open(favorites=DEFAULT_ACTIONS, extra='''command "QA INCREMENT: { printer['gcode_macro FILTER'].enabled }"
keep_open: yes
gcode: FILTER_ON
end
command "FIRST": USER_MENU
command "SECOND": USER_MENU
command "THIRD": USER_MENU
command "FOURTH": USER_MENU''')
        state = host.hardware['gcode_macro FILTER'].status
        mutex, pending = self.hold_dispatcher(host)
        wire = action(Key.MACRO, (3,)).wire_id
        def execute(command):
            host.gcode.commands.append(command)
            state['enabled'] = 1
        host.gcode.run_script_from_command = execute
        tap(host, wire)
        self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
        self.advance_dispatcher(host, 0.51)
        for label in ('QA INCREMENT: 0', 'PENDING'):
            text = capture.latest.text(label)
            self.assertLessEqual(host.renderer.text_width(label, text.font), text.max_width)
        self.assertUnavailable(host, wire)
        self.assertEqual(len(pending), 1)
        self.release_dispatcher(host, mutex, pending)
        self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
        self.assertEqual(host.gcode.commands, ['FILTER_ON'])
        self.assertEqual(capture.latest.button(wire).label, 'QA INCREMENT: 1')

    def test_dynamic_label_falls_back_to_readable_text_and_recovers(self):
        host, capture = self.open(favorites=DEFAULT_ACTIONS, extra='''command "Value: { printer['gcode_macro FILTER'].count }": USER_MENU
command "Unsafe: { printer.printer.lookup_object('gcode') }": USER_MENU''')
        value = action(Key.MACRO, (3,)).wire_id
        unsafe = action(Key.MACRO, (4,)).wire_id
        self.assertEqual(capture.latest.button(value).label, 'VALUE: ?')
        self.assertEqual(capture.latest.button(unsafe).label, 'UNSAFE: ?')
        state = host.hardware['gcode_macro FILTER'].status
        state['count'] = 'MixedCase'
        host._update_cycle(host.reactor.now)
        self.assertEqual(capture.latest.button(value).label, 'VALUE: MIXEDCASE')
        state['count'] = 'too long to fit any Quick Actions button'
        host._update_cycle(host.reactor.now)
        self.assertEqual(capture.latest.button(value).label, 'VALUE: ?')

    def test_read_only_label_updates_and_recovers_without_a_touch_action(self):
        host, capture = self.open(favorites='LIGHT', extra='''label "Count": { printer['gcode_macro FILTER'].count }
command "Macro": USER_MENU''')
        frame = capture.latest
        label = frame.text('COUNT: ?')
        light = frame.button(action(Key.LIGHT).wire_id).bounds
        macro = frame.button(action(Key.MACRO, (2,)).wire_id).bounds
        self.assertLess(light.bottom, label.y)
        self.assertLess(label.y, macro.y)
        self.assertUnavailable(host, action(Key.MACRO, (1,)).wire_id)
        click(host, label.x + 5, label.y)
        self.assertEqual(host.gcode.commands, [])
        self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)
        live = host.hardware['gcode_macro FILTER'].status
        live['count'] = 7
        host._update_cycle(host.reactor.now)
        self.assertTrue(capture.latest.has_text('COUNT: 7'))
        self.assertEqual(capture.latest.button(action(Key.MACRO, (2,)).wire_id).bounds, macro)
        del live['count']
        host._update_cycle(host.reactor.now)
        self.assertTrue(capture.latest.has_text('COUNT: ?'))
        tap(host, action(Key.MACRO, (2,)).wire_id)
        self.assertEqual(host.gcode.commands, ['USER_MENU'])

    def test_periodic_metric_repaints_only_when_the_displayed_value_changes(self):
        host, capture = self.open(favorites='LIGHT', extra='''label "BED": { '%.1f' | format(printer.heater_bed.temperature) } C''')
        metric = host.heater_bed.status
        metric['temperature'] = 25.01
        host.reactor.now += 1
        next_tick = host._update_cycle(host.reactor.now)
        self.assertEqual(next_tick, host.reactor.now + 1)
        self.assertTrue(capture.latest.has_text('BED: 25.0 C'))
        shown = host._current_dialog_instance()

        metric['temperature'] = 25.04
        host.reactor.now = next_tick
        next_tick = host._update_cycle(host.reactor.now)
        self.assertIs(host._current_dialog_instance(), shown)

        metric['temperature'] = 25.16
        host.reactor.now = next_tick
        next_tick = host._update_cycle(host.reactor.now)
        self.assertIsNot(host._current_dialog_instance(), shown)
        self.assertTrue(capture.latest.has_text('BED: 25.2 C'))
        shown = host._current_dialog_instance()

        host.reactor.now = next_tick
        host._update_cycle(host.reactor.now)
        self.assertIs(host._current_dialog_instance(), shown)

    def test_label_only_submenu_respects_print_scope_and_recovers_values(self):
        extra = '''menu "Readings"
label "Idle"
  during_print: no
  value: READY
end
label "Active"
  during_print: yes
  value: PRINTING
end
label "Enabled: { printer['gcode_macro FILTER'].enabled }"
end
end'''
        for state, visible, hidden in (('idle', 'IDLE: READY', 'ACTIVE: PRINTING'),
                                       ('printing', 'ACTIVE: PRINTING', 'IDLE: READY'),
                                       ('paused', 'ACTIVE: PRINTING', 'IDLE: READY')):
            with self.subTest(state=state):
                host, capture = screen(state=state, favorites='LIGHT', extra=extra)
                if state != 'idle':
                    show_print(host, ScreenPage.PAUSED if state == 'paused' else ScreenPage.PRINTING)
                tap(host, 'nav.quick')
                tap(host, action(Key.SUBMENU, (1,)).wire_id)
                frame = capture.latest
                self.assertTrue(frame.has_text(visible))
                self.assertFalse(frame.has_text(hidden))
                self.assertFalse(frame.has_text('NO ACTIONS AVAILABLE'))
                self.assertTrue(frame.has_text('ENABLED: 0'))
                host.hardware['gcode_macro FILTER'].status['enabled'] = 1
                host._update_cycle(host.reactor.now)
                self.assertTrue(capture.latest.has_text('ENABLED: 1'))
                tap(host, action(Key.MENU).wire_id)
                self.assertTrue(capture.latest.has_text('QUICK ACTIONS'))

    def test_full_mixed_menu_fits_and_labels_remain_inert(self):
        extra = '\n'.join('label "READING %d": %d\ncommand "ACTION %d": USER_MENU' % (i, i, i)
                          for i in range(3)) + '\nlabel "MAXIMUM LABEL": 123456789'
        for theme in ('DEFAULT', 'INDUSTRIAL'):
            with self.subTest(theme=theme):
                host, capture = screen(favorites='LIGHT', extra=extra)
                host.renderer.set_theme(theme)
                tap(host, 'nav.quick')
                frame = capture.latest
                footer = frame.button(action(Key.CLOSE).wire_id).bounds
                for key in (action(Key.LIGHT), *(action(Key.MACRO, (i,)) for i in (2, 4, 6))):
                    bounds = frame.button(key.wire_id).bounds
                    self.assertGreaterEqual(bounds.y, 56)
                    self.assertGreaterEqual(bounds.height, 44)
                    self.assertLess(bounds.bottom, footer.y)
                self.assertLessEqual(footer.bottom, 442)
                for value in ('READING 0: 0', 'READING 1: 1', 'READING 2: 2', 'MAXIMUM LABEL: 123456789'):
                    label = frame.text(value)
                    self.assertLess(label.y, footer.y)
                    self.assertGreaterEqual(label.y, 56)
                    self.assertLessEqual(host.renderer.text_width(value, label.font), label.max_width)
                    click(host, label.x + 5, label.y)
                self.assertEqual(host.gcode.commands, [])
                self.assertEqual(host._current_dialog(), ScreenDialog.QUICK_ACTIONS)

    def test_keep_open_command_can_still_open_a_standard_prompt(self):
        host, capture = self.open(favorites=DEFAULT_ACTIONS, extra='''command "Show prompt"
keep_open: yes
gcode: USER_MENU
end''')
        def execute(command):
            host.gcode.commands.append(command)
            host._handle_gcode_output('// action:prompt_begin Custom dialog\n// action:prompt_show')
        host.gcode.run_script = execute
        tap(host, action(Key.MACRO, (3,)).wire_id)
        self.assertEqual(host._current_dialog(), ScreenDialog.ACTION_PROMPT)
        self.assertIsNone(host._find_dialog(ScreenDialog.QUICK_ACTIONS))
        self.assertTrue(capture.latest.has_text('CUSTOM DIALOG'))

    def test_loader_still_blocks_custom_macro_even_if_mutex_is_free(self):
        host, _ = self.open(state='printing')
        wire = action(Key.MACRO, (3,)).wire_id
        self.assertIn(wire, host.renderer.shown_actions())
        host.busy_message = 'Service in progress'
        tap(host, wire)
        self.assertEqual(host.gcode.commands, [])
        host.busy_message = None
        tap(host, wire)
        self.assertEqual(host.gcode.commands, ['USER_MENU'])

    def test_finished_failed_or_cancelled_job_counts_as_idle_only_when_sd_stops(self):
        for state in ('complete', 'cancelled', 'error'):
            for active in (False, True):
                with self.subTest(state=state, active=active):
                    host, _ = screen(favorites=DEFAULT_ACTIONS, extra="""command "PARK"
gcode: PARK_HEAD
during_print: no
end""")
                    host.print_stats.status['state'] = state
                    host.virtual_sdcard.active = active
                    click(host, 44, 138)
                    self.assertEqual(action(Key.MACRO, (3,)).wire_id in host.renderer.shown_actions(),
                                     not active)

    def test_error_or_custom_prompt_wins_and_stale_quick_taps_do_nothing(self):
        for error in (False, True):
            host, _ = self.open()
            if error:
                host._show_error('A test error')
            else:
                host._handle_gcode_output('// action:prompt_begin Recovery\n// action:prompt_show')
            current = host._current_dialog_instance()
            tap(host, 'nav.quick')
            tap(host, action(Key.LIGHT).wire_id)
            tap(host, action(Key.MACRO, (3,)).wire_id)
            host._update_cycle(host.reactor.now)
            self.assertIs(host._current_dialog_instance(), current)
            self.assertEqual(host.gcode.commands, [])

    def test_real_resurrection_prompt_immediately_retires_quick(self):
        host, capture = self.open()
        host.resurrection = StatusObject({'state': 'resurrection', 'available': True})
        host._handle_gcode_output('// action:prompt_begin Resurrection\n// action:prompt_show')
        self.assertEqual(host.page, ScreenPage.RECOVERY_PROMPT)
        self.assertIsNone(host._find_dialog(ScreenDialog.QUICK_ACTIONS))
        tap(host, 'nav.quick')
        self.assertIsNone(host._find_dialog(ScreenDialog.QUICK_ACTIONS))
        self.assertEqual(host.gcode.commands, [])

    def test_unknown_macro_is_disabled_not_blindly_dispatched(self):
        host, _ = self.open(favorites='MISSING | NONEXISTENT')
        self.assertUnavailable(host, action(Key.MACRO, (0,)).wire_id)


    def test_stock_actions_share_equal_width_one_row_and_footer_does_not_interleave(self):
        host, capture = self.open(pro=True, favorites=DEFAULT_ACTIONS)
        frame = capture.latest
        self.assertEqual(frame.button(action(Key.POWER).wire_id).label, 'POWER ›')
        self.assertEqual(frame.button(action(Key.AIR).wire_id).label, 'AIR: OFF ›')
        light, air, power, close = [frame.button(action(key).wire_id).bounds
                                    for key in (Key.LIGHT, Key.AIR, Key.POWER, Key.CLOSE)]
        self.assertEqual((light.y, light.width, light.height), (air.y, air.width, air.height))
        self.assertEqual((light.y, light.width, light.height), (power.y, power.width, power.height))
        self.assertEqual(air.x - light.right, power.x - air.right)
        self.assertGreater(close.y, power.bottom)
        self.assertEqual(click(host, close.x + 10, close.y + 10), action(Key.CLOSE).wire_id)
        self.assertIsNone(host._current_dialog())

    def test_short_dialog_has_breathing_room_and_the_longest_submenu_fits(self):
        host, capture = self.open(favorites='LIGHT')
        frame = capture.latest
        light = frame.button(action(Key.LIGHT).wire_id).bounds
        close = frame.button(action(Key.CLOSE).wire_id).bounds
        panel = next(shape.bounds for shape in frame.shapes if shape.kind == 'stroke'
                     and shape.bounds.x < light.x < shape.bounds.right)
        self.assertGreaterEqual(panel.height, 240)
        self.assertLess(panel.width, 700)
        self.assertGreaterEqual(light.y - frame.text('QUICK ACTIONS').y, 36)
        self.assertGreaterEqual(close.y - light.bottom, 24)

        extra = 'menu "WORKSHOP"\n' + '\n'.join(
            'command "ACTION %d": USER_MENU SPEED=%d' % (i, i) for i in range(5)) + '\nend'
        host, capture = self.open(favorites=DEFAULT_ACTIONS, extra=extra)
        tap(host, action(Key.SUBMENU, (3,)).wire_id)
        regions = {item.action: item for item in shown_hitboxes(host.renderer)}
        rows = [regions[action(Key.MACRO, (3, i)).wire_id] for i in range(5)]
        for row in rows:
            self.assertGreaterEqual(row.height, 44)
            self.assertGreaterEqual(row.y, 56)
        for first, second in zip(rows, rows[1:]):
            self.assertGreaterEqual(second.y - first.y - first.height, 8)
        back = regions[action(Key.MENU).wire_id]
        self.assertGreater(back.y, rows[-1].y + rows[-1].height)
        self.assertLessEqual(back.y + back.height, 442)

    def test_unknown_model_does_not_expose_pro_air(self):
        host, _ = self.open(pro=None, favorites=DEFAULT_ACTIONS)
        self.assertUnavailable(host, action(Key.AIR).wire_id)

    def test_live_scopes_show_and_dispatch_correctly_on_idle_print_and_pause(self):
        choices = """command "PARK"
gcode: PARK_HEAD
during_print: no
end
toggle "FILTER"
state: { printer["gcode_macro FILTER"].enabled }
on: FILTER_ON
off: FILTER_OFF
during_print: yes
end
menu "TOOLS"
during_print: always
command "MOVE": USER_MENU
end"""
        idle, active, both = (action(Key.MACRO, (3,)).wire_id, action(Key.TOGGLE, (4,)).wire_id,
                              action(Key.SUBMENU, (5,)).wire_id)
        for state, policy in (('idle', (True, False)), ('printing', (False, True)),
                              ('paused', (False, True)), ('preparing', (False, False))):
            with self.subTest(state=state):
                host, _ = screen(state='printing' if state == 'preparing' else state,
                                 favorites=DEFAULT_ACTIONS, extra=choices)
                if state == 'preparing':
                    host.print_state = FEATHER.PrintState.PREPARING
                    host.print_stats.status['print_duration'] = 0
                if state != 'idle':
                    show_print(host, ScreenPage.PAUSED if state == 'paused' else ScreenPage.PRINTING)
                click(host, 44, 138 if state == 'idle' else 288)
                shown = host.renderer.shown_actions()
                self.assertEqual((idle in shown, active in shown), policy)
                self.assertIn(both, shown)
                if policy[0]:
                    tap(host, idle)
                    self.assertEqual(host.gcode.commands, ['PARK_HEAD'])
                elif policy[1]:
                    tap(host, active)
                    self.assertEqual(host.gcode.commands, ['FILTER_ON'])
                else:
                    self.assertUnavailable(host, idle)
                    self.assertUnavailable(host, active)

    def test_stale_nested_action_cannot_bypass_parent_after_a_scope_change(self):
        choices = """menu "WORKSHOP"
command "STATUS": USER_MENU
menu "IDLE TOOLS"
during_print: no
command "PARK": PARK_HEAD
end
end"""
        host, capture = self.open(favorites=DEFAULT_ACTIONS, extra=choices)
        tap(host, action(Key.SUBMENU, (3,)).wire_id)
        tap(host, action(Key.SUBMENU, (3, 1)).wire_id)
        parked = action(Key.MACRO, (3, 1, 0)).wire_id
        self.assertIn(parked, host.renderer.shown_actions())
        # Flip the observed lifecycle without painting a new frame first.
        host.print_stats.status.update(state='printing', print_duration=30.0)
        host.virtual_sdcard.active = True
        tap(host, parked)
        self.assertEqual(host.gcode.commands, [])
        self.assertTrue(capture.latest.has_text('WORKSHOP'))
        self.assertUnavailable(host, action(Key.SUBMENU, (3, 1)).wire_id)
        tap(host, action(Key.MACRO, (3, 0)).wire_id)
        self.assertEqual(host.gcode.commands, ['USER_MENU'])

    def test_visible_panel_reconciles_invalid_root_submenu_without_a_tap(self):
        choices = """menu "PRINT TOOLS"
during_print: yes
menu "TOOLS"
command "STATUS": USER_MENU
end
end"""
        host, capture = self.open(state='printing', favorites=DEFAULT_ACTIONS, extra=choices)
        tap(host, action(Key.SUBMENU, (3,)).wire_id)
        tap(host, action(Key.SUBMENU, (3, 0)).wire_id)
        self.assertTrue(capture.latest.has_text('TOOLS'))
        host.print_stats.status.update(state='standby', print_duration=0.0)
        host.print_state = FEATHER.PrintState.IDLE
        host.virtual_sdcard.active = False
        host._update_cycle(host.reactor.now)
        self.assertTrue(capture.latest.has_text('QUICK ACTIONS'))
        self.assertUnavailable(host, action(Key.SUBMENU, (3,)).wire_id)

    def test_bad_optional_contributions_do_not_block_klipper_startup_or_healthy_buttons(self):
        import tempfile
        from pathlib import Path
        import feather_quick
        from tests.test_klipper_plugins import configfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            user = root/'user.cfg'
            user.write_text('[feather_screen]\nquick_actions: LIGHT\n'
                            '[feather_quick direct]\nitems: command "DIRECT": FILTER_ON\n'
                            '[feather_quick typo]\nwrong_field: x\n'
                            '[feather_quick missing]\nwhen: true\n'
                            '[feather_quick bad_dsl]\nitems: row\n')
            packages = ('alpha', 'beta', 'broken', 'delta', 'epsilon')
            manifest = root/'plugins.cfg'
            includes = []
            for name in packages:
                package = root/'plugins'/name
                package.mkdir(parents=True)
                (package/'config.cfg').touch()
                includes.append('[include %s]\n' % (package/'config.cfg'))
                file = package/'quick.cfg'
                if name == 'broken':
                    file.write_bytes(b'\xff\xfe\n')
                else:
                    file.write_text('[feather_quick %s]\nitems: command "%s": USER_MENU\n' % (name, name.upper()))
                if name == 'delta':
                    with file.open('a') as f:
                        f.write('[feather_quick bad_template]\nwhen: { broken[ }\nitems: command "BAD": FILTER_OFF\n')
            manifest.write_text(''.join(includes))
            printer = mock.Mock()
            dispatcher = mock.Mock()
            printer.lookup_object.side_effect = lambda name, *args: dispatcher if name == 'gcode' else None
            printer.get_reactor.return_value.monotonic.return_value = 10.
            parser = configfile.PrinterConfig.__new__(configfile.PrinterConfig)
            parser.printer = printer
            parser.deprecated = {}
            printer.get_start_args.return_value = {'config_file': str(user)}
            cfg = parser.read_main_config()
            sections = cfg.get_prefix_sections('feather_quick ')
            printer.lookup_objects.return_value = [(s.get_name(), feather_quick.load_config_prefix(s)) for s in sections]
            with mock.patch('feather.quick.groups.PLUGIN_MANIFEST', manifest), self.assertLogs(level='WARNING') as logs:
                loaded = FEATHER.load_config(cfg.getsection('feather_screen'))
            parser.check_unused_options(cfg)
            for source in ('typo', 'missing', 'bad_dsl', str(root/'plugins/broken/quick.cfg'), 'bad_template'):
                self.assertIn(source, '\n'.join(logs.output))
            self.assertEqual([e.label for e in loaded.quick_actions], ['', 'ALPHA', 'BETA', 'DELTA', 'DIRECT', 'EPSILON'])
            # Render exactly the actions returned by the real constructor in the touch fixture.
            host, cap = screen()
            host.quick_actions = loaded.quick_actions
            click(host, 44, 138)
            button = cap.latest.button(action(Key.MACRO, (4,)).wire_id)
            self.assertEqual(button.label, 'DIRECT')
            click(host, button.bounds.x + button.bounds.width // 2, button.bounds.y + button.bounds.height // 2)
            self.assertEqual(host.gcode.commands, ['FILTER_ON'])
            # Still reject unconsumed options outside the Quick namespace.
            cfg.fileconfig.set('feather_screen', 'unknown_regular_setting', '1')
            with self.assertRaisesRegex(configfile.error, 'unknown_regular_setting'):
                parser.check_unused_options(cfg)

    def test_disappearing_submenu_restores_the_final_root_on_the_first_frame(self):
        groups = (("feather_quick tools", 'menu "TOOLS"\ncommand "STATUS": USER_MENU\nend',
                   '{ printer.heater_bed.show_tools }'),)
        for state in ('idle', 'printing'):
            with self.subTest(state=state):
                host, capture = screen(state=state, favorites='LIGHT\nPOWER', groups=groups)
                host.heater_bed.status['show_tools'] = True
                box = quick_hitbox(host)
                click(host, box.x + 3, box.y + 3)
                submenu = capture.latest.button(action(Key.SUBMENU, (2,)).wire_id).bounds
                click(host, submenu.x + submenu.width // 2, submenu.y + submenu.height // 2)
                self.assertTrue(capture.latest.has_text('TOOLS'))
                host.heater_bed.status['show_tools'] = False
                host._update_cycle(host.reactor.now + 1)
                self.assertTrue(capture.latest.has_text('QUICK ACTIONS'))
                power = action(Key.POWER).wire_id
                self.assertEqual(power in host.renderer.shown_actions(), state == 'idle')
                light = action(Key.LIGHT).wire_id
                before = capture.latest.button(light).bounds
                host._update_cycle(host.reactor.now + 2)
                self.assertEqual(capture.latest.button(light).bounds, before)
                self.assertEqual(click(host, before.x + before.width // 2, before.y + before.height // 2), light)
                self.assertEqual(host.gcode.commands, ['LED_OFF'])

    def test_toggle_uses_observed_state_at_tap_and_does_not_assume_command_success(self):
        host, capture = self.open(favorites=DEFAULT_ACTIONS, extra=
            'Filter | TOGGLE | gcode_macro FILTER | enabled | FILTER_ON | FILTER_OFF')
        wire = action(Key.TOGGLE, (3,)).wire_id
        self.assertEqual(capture.latest.button(wire).label, 'FILTER: OFF')
        live = host.hardware['gcode_macro FILTER'].status
        live['enabled'] = True  # outside change before the screen gets its periodic tick
        bounds = capture.latest.button(wire).bounds
        self.assertEqual(click(host, bounds.x + 10, bounds.y + 10), wire)
        self.assertEqual(host.gcode.commands, ['FILTER_OFF'])
        self.assertEqual(capture.latest.button(wire).label, 'FILTER: ON')
        live['enabled'] = 0
        host._update_cycle(host.reactor.now)
        self.assertEqual(capture.latest.button(wire).label, 'FILTER: OFF')
        tap(host, wire)
        self.assertEqual(host.gcode.commands, ['FILTER_OFF', 'FILTER_ON'])
        self.assertEqual(capture.latest.button(wire).label, 'FILTER: OFF')

    def test_toggle_disables_when_state_or_either_macro_is_missing(self):
        host, capture = self.open(favorites=DEFAULT_ACTIONS, extra=
            'Filter | TOGGLE | gcode_macro FILTER | enabled | FILTER_ON | FILTER_OFF')
        wire = action(Key.TOGGLE, (3,)).wire_id
        host.hardware['gcode_macro FILTER'].status['enabled'] = 'unknown'
        tap(host, wire)  # previous frame still showed a live switch
        self.assertEqual(host.gcode.commands, [])
        self.assertUnavailable(host, wire)
        host.hardware['gcode_macro FILTER'].status['enabled'] = 0
        del host.macros['FILTER_OFF']
        host._update_cycle(host.reactor.now)
        self.assertUnavailable(host, wire)

    def test_submenu_back_retains_home_and_macro_shortcuts_dispatch(self):
        host, capture = self.open(favorites=DEFAULT_ACTIONS, extra=
            'Service | MENU\n> Park | PARK_HEAD SPEED=40\n> Clean | CLEAN_NOZZLE')
        submenu = action(Key.SUBMENU, (3,)).wire_id
        self.assertEqual(capture.latest.button(submenu).label, 'SERVICE ›')
        bounds = capture.latest.button(submenu).bounds
        self.assertEqual(click(host, bounds.x + 10, bounds.y + 10), submenu)
        self.assertTrue(capture.latest.has_text('SERVICE'))
        park = action(Key.MACRO, (3, 0)).wire_id
        clean = action(Key.MACRO, (3, 1)).wire_id
        back = action(Key.MENU).wire_id
        self.assertEqual(capture.latest.button(park).label, 'PARK')
        self.assertEqual(capture.latest.button(clean).label, 'CLEAN')
        self.assertFalse(capture.latest.has_text('>'))
        regions = {item.action: item for item in shown_hitboxes(host.renderer)}
        park_bounds, clean_bounds = regions[park], regions[clean]
        self.assertEqual((park_bounds.x, park_bounds.width), (clean_bounds.x, clean_bounds.width))
        self.assertGreater(clean_bounds.y, park_bounds.y + park_bounds.height)
        self.assertGreater(capture.latest.button(back).bounds.y, clean_bounds.y + clean_bounds.height)
        tap(host, back)
        self.assertTrue(capture.latest.has_text('QUICK ACTIONS'))
        self.assertEqual(host.page, ScreenPage.IDLE_HOME)
        tap(host, submenu)
        tap(host, park)
        self.assertEqual(host.gcode.commands, ['PARK_HEAD SPEED=40'])
        self.assertIsNone(host._current_dialog())

    def test_submenu_and_live_toggle_survive_job_status_change_before_refresh(self):
        extra = ("menu \"Service\"\n"
                 "toggle \"Filter\"\nstate: { printer[\"gcode_macro FILTER\"].enabled }\n"
                 "on: FILTER_ON\noff: FILTER_OFF\nend\nend")
        host, capture = self.open(favorites=DEFAULT_ACTIONS, extra=extra)
        submenu = action(Key.SUBMENU, (3,)).wire_id
        wire = action(Key.TOGGLE, (3, 0)).wire_id
        tap(host, submenu)
        self.assertEqual(capture.latest.button(wire).label, 'FILTER: OFF')
        self.assertIn(wire, host.renderer.shown_actions())
        host.print_stats.status['state'] = 'printing'
        host.hardware['gcode_macro FILTER'].status['enabled'] = True
        tap(host, wire)
        self.assertEqual(host.gcode.commands, ['FILTER_OFF'])
        self.assertEqual(capture.latest.button(wire).label, 'FILTER: ON')
        tap(host, action(Key.MENU).wire_id)
        self.assertUnavailable(host, action(Key.POWER).wire_id)
        self.assertIn(submenu, host.renderer.shown_actions())
        host.print_stats.status['state'] = 'paused'
        host.hardware['gcode_macro FILTER'].status['enabled'] = False
        tap(host, submenu)
        self.assertEqual(capture.latest.button(wire).label, 'FILTER: OFF')
        tap(host, wire)
        self.assertEqual(host.gcode.commands, ['FILTER_OFF', 'FILTER_ON'])
        tap(host, action(Key.MENU).wire_id)
        host.print_stats.status['state'] = 'standby'
        host._update_cycle(host.reactor.now)
        self.assertIn(action(Key.POWER).wire_id, host.renderer.shown_actions())

    def test_klipper_expression_observes_status_not_actions_or_templated_commands_on_paint(self):
        host, capture = screen(favorites=DEFAULT_ACTIONS, extra='''toggle "Case filter"
state: { true if printer["gcode_macro FILTER"].enabled else false }
on: FILTER_ON SPEED={ printer["gcode_macro ARG"].speed }
off: FILTER_OFF
end''')
        reads = []
        host.hardware['gcode_macro ARG'] = SimpleNamespace(get_status=lambda now:
            (reads.append(now) or {'speed': 40}))
        click(host, 44, 138)
        wire = action(Key.TOGGLE, (3,)).wire_id
        self.assertEqual(capture.latest.button(wire).label, 'CASE FILTER: OFF')
        host.hardware['gcode_macro FILTER'].status['enabled'] = 1
        host._update_cycle(host.reactor.now)
        self.assertEqual(capture.latest.button(wire).label, 'CASE FILTER: ON')
        self.assertEqual(reads, [])
        host.hardware['gcode_macro FILTER'].status['enabled'] = 0
        tap(host, wire)
        self.assertEqual(host.gcode.commands, ['FILTER_ON SPEED=40'])
        self.assertEqual(len(reads), 1)

    def test_missing_invalid_or_privileged_state_is_not_treated_as_off(self):
        for expression in ('2', '\"0\"', 'printer[\"missing\"].value',
                           'action_respond_info(\"not allowed\")', 'printer.printer.lookup_object(\"gcode\")'):
            with self.subTest(expression=expression):
                host, _ = self.open(favorites=DEFAULT_ACTIONS, extra=(
                    'toggle "Bad"\nstate: { %s }\non: FILTER_ON\noff: FILTER_OFF\nend' % expression))
                self.assertUnavailable(host, action(Key.TOGGLE, (3,)).wire_id)

    def test_nested_back_paths_and_templated_macro_prompt(self):
        host, capture = self.open(favorites=DEFAULT_ACTIONS, extra='''menu "Workshop"
menu "Cleaning"
command "Show menu": USER_MENU SPEED={ 2 * 20 }
end
end''')
        workshop = action(Key.SUBMENU, (3,)).wire_id
        cleaning = action(Key.SUBMENU, (3, 0)).wire_id
        tap(host, workshop)
        self.assertTrue(capture.latest.has_text('WORKSHOP'))
        self.assertEqual(capture.latest.button(cleaning).label, 'CLEANING ›')
        self.assertFalse(capture.latest.has_text('>'))
        tap(host, cleaning)
        self.assertTrue(capture.latest.has_text('CLEANING'))
        tap(host, workshop)
        self.assertTrue(capture.latest.has_text('WORKSHOP'))
        tap(host, action(Key.MENU).wire_id)
        self.assertTrue(capture.latest.has_text('QUICK ACTIONS'))
        def execute(command):
            host.gcode.commands.append(command)
            host._handle_gcode_output('// action:prompt_begin Custom cleaning\n// action:prompt_show')
        host.gcode.run_script = execute
        tap(host, workshop)
        tap(host, cleaning)
        tap(host, action(Key.MACRO, (3, 0, 0)).wire_id)
        self.assertEqual(host.gcode.commands, ['USER_MENU SPEED=40'])
        self.assertEqual(host._current_dialog(), ScreenDialog.ACTION_PROMPT)
        self.assertIsNone(host._find_dialog(ScreenDialog.QUICK_ACTIONS))


    def test_device_runner_fixture_taps_and_unwinds_real_registered_commands(self):
        from feather_ui_test.quick import COMMAND, FLAG
        from feather_ui_test.scenarios import ScenarioCatalog
        from tests.test_gcode_patch import GCODE, RecordingMutex

        host, _ = screen(favorites=DEFAULT_ACTIONS, home_quick=False, print_quick=False)
        del host._print_content, host._write_print_values
        host._prepare_gcode_preview = lambda: None
        original = host.quick_actions
        printer = host.printer
        printer.get_start_args = lambda: {}
        printer.register_event_handler = lambda *_: None
        printer.get_reactor = lambda: SimpleNamespace(mutex=RecordingMutex)
        printer.config_error = RuntimeError
        printer.get_state_message = lambda: ('Ready', 'ready')
        printer.invoke_shutdown = self.fail
        printer.send_event = lambda name: self.fail(name)
        dispatch = GCODE.GCodeDispatch(printer)
        dispatch._handle_ready()
        dispatch.get_mutex().test = lambda: False
        host.gcode = host.hardware['gcode'] = dispatch
        scenarios = ScenarioCatalog(SimpleNamespace(host=host))
        steps = []
        self.assertIsNone(quick_hitbox(host))
        scenarios.quick_fixture.enable_layouts()
        host._quick_settings_changed()
        scenarios.quick_fixture.steps(steps)
        scenarios.quick_fixture.print_steps(steps)
        try:
            for step in steps:
                with self.subTest(step=step['label']):
                    if step['kind'] == 'call':
                        step['callback']()
                    elif step['kind'] == 'capture':
                        continue
                    else:
                        self.assertIn(step['action'], host.renderer.shown_actions())
                        tap(host, step['action'])
                        self.assertEqual(host._current_dialog() or host.page, step['page'])
        finally:
            scenarios.restore_synthetic_state()
        self.assertIs(host.quick_actions, original)
        self.assertIsNone(quick_hitbox(host))
        self.assertFalse(host.params.variables[QUICK_ON_HOME])
        self.assertFalse(host.params.variables[QUICK_ON_PRINT])
        self.assertNotIn(COMMAND, dispatch.get_status(host.reactor.now)['commands'])
        self.assertNotIn(FLAG, dispatch.get_status(host.reactor.now)['commands'])


if __name__ == '__main__':
    unittest.main()
