## Tests for Feather screen behavior.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import configparser
import importlib.util
import itertools
import enum
import json
import pathlib
import re
import shlex
import sys
import tempfile
import threading
import unittest
from unittest import mock
from tests.feather_timelapse_test_helper import make_timelapse_state


MODULE_PATH = (pathlib.Path(__file__).parents[1] / ".py" / "klipper" /
               "plugins" / "feather_screen.py")
SPEC = importlib.util.spec_from_file_location("feather_screen", MODULE_PATH)
FEATHER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FEATHER)
UI = __import__("ui")
from ff5m_ui import dialogs as dialog_ui
from ff5m_ui import state_screens as state_ui
from ui.layout_helpers import (
    DIALOG_BUTTON_FONT, dialog_vertical_bounds,
)
from feather.network import protocol as NETWORK_PROTOCOL
from ff5m_ui.move import runtime as MOVE_LAYOUT
from ff5m_ui.z_offset import runtime as Z_OFFSET_LAYOUT
from feather.features.z import ZCalibrationFeature
from tests.feather_render_test_helper import (
    RenderCapture, RenderFrame, page_screen, paint_content, press, prompt_wire, refused_render,
    shown_hitboxes, state_screen, tapped_action)

# Unit controllers created with __new__ do not receive klippy:ready. Give
# those isolated fixtures the same catalog that config/material.cfg provides;
# production code has no Python-side material defaults.
FEATHER.FeatherScreen.heating_materials = (
    "PLA", "PETG", "ABS", "ABS-PC", "TPU")
FEATHER.FeatherScreen.heating_profiles = {
    "PLA": (220, 60), "PETG": (250, 70), "ABS": (260, 85),
    "ABS-PC": (270, 105), "TPU": (220, 50),
}
FEATHER.FeatherScreen.cold_pull_materials = (
    "PLA", "PETG", "ABS", "NYLON")
FEATHER.FeatherScreen.cold_pull_profiles = {
    "PLA": (220, 100), "PETG": (250, 100), "ABS": (260, 105),
    "NYLON": (265, 120),
}


def joystick_values(snapshot, inertia=0.0, cursor=None):
    values = MOVE_LAYOUT.snapshot_values(snapshot)
    values[MOVE_LAYOUT.MoveState.INERTIA] = float(inertia)
    values[MOVE_LAYOUT.MoveState.CURSOR] = cursor
    return values


from feather.settings import mod as MOD_UI
from feather.features import settings as SETTINGS
from feather.screen import pages as PAGES
from feather.screen.pages import files as FILE_PAGES
from feather.screen import keyboard as KEYBOARD
from feather.screen import pagination as PAGINATION

MOD_PARAMS_PATH = (pathlib.Path(__file__).parents[1] / ".py" / "klipper" /
                   "plugins" / "mod_params.py")
MOD_PARAMS_SPEC = importlib.util.spec_from_file_location(
    "feather_mod_params", MOD_PARAMS_PATH)
MOD_PARAMS = importlib.util.module_from_spec(MOD_PARAMS_SPEC)
MOD_PARAMS_SPEC.loader.exec_module(MOD_PARAMS)

KLIPPER_PATH = pathlib.Path(__file__).parents[1] / ".py" / "klipper"
sys.path.insert(0, str(KLIPPER_PATH))

from plugins import resurrection as RESURRECTION  # noqa: E402


def blank_page(screen, page=FEATHER.ScreenPage.IDLE_HOME):
    """Put dialog tests over a page whose own content is irrelevant."""
    screen.page = page
    screen._paint_page = lambda feature=None: None
    paint_home(screen, lambda: screen._paint_page())


def paint_home(screen, painter):
    """Show the home page through a painter instead of its declarative page."""
    from feather.screen.composition import PaintSurface

    surface = PaintSurface(painter)
    screen._home_content = lambda: (surface, None, False)
    screen._write_dashboard = lambda eventtime: False


def paint_printing(screen, painter):
    """Show the printing pages through a painter instead of their declarative page."""
    from feather.screen.composition import PaintSurface

    # PRINTING and PAUSED are one page under another title: each its own content.
    surfaces = {}
    screen._print_content = lambda: (surfaces.setdefault(screen.page, PaintSurface(painter)), None, False)
    screen._write_print_values = lambda eventtime, due: None


class StatusObject:
    def __init__(self, status):
        self.status = status

    def get_status(self, eventtime):
        return dict(self.status)


class GCodeRecorder:
    def __init__(self):
        self.commands = []

    def run_script_from_command(self, command):
        self.commands.append(command)


class FailingGCode:
    def run_script_from_command(self, command):
        raise RuntimeError("macro failed")


class Reactor:
    def __init__(self, now=100.0):
        self.now = now

    def monotonic(self):
        return self.now

    def register_callback(self, callback, when=None):
        callback(self.now if when is None else when)


class DeferredReactor:
    def __init__(self, now=100.0):
        self.now = now
        self.callbacks = []
        self.sequence = 0

    def monotonic(self):
        return self.now

    def register_callback(self, callback, when=None):
        self.sequence += 1
        self.callbacks.append((
            self.now if when is None else when, self.sequence, callback))

    def run_until(self, deadline):
        while self.callbacks:
            scheduled, sequence, callback = min(
                self.callbacks, key=lambda item: (item[0], item[1]))
            if scheduled > deadline:
                break
            self.callbacks.remove((scheduled, sequence, callback))
            self.now = max(self.now, scheduled)
            callback(self.now)
        self.now = max(self.now, deadline)


class ModManager:
    def __init__(self, params, variables):
        self.params = params
        self.variables = dict(variables)
        self.updated = []
        self.params_map = dict((param.key, param) for param in params)
        category_ids = set(
            getattr(param, "ui_category", None) for param in params)
        self.ui_categories_map = dict(
            (category_id, type("Category", (), {
                "label": str(category_id).upper()})())
            for category_id in category_ids if category_id is not None)

    def set_value(self, key, value):
        param = next(param for param in self.params if param.key == key)
        kind = MOD_UI.parameter_kind(param)
        if kind == "bool":
            value = bool(int(value))
        elif kind == "enum":
            value = param.type[str(value)].value
        elif kind == "int":
            value = int(value)
        elif kind == "float":
            value = float(value)
        else:
            value = str(value)
        self.variables[key] = value
        self.updated.append((key, value))
        return value


def mod_param(key, param_type, default, label, description="Description",
              options=None, readonly=False, hidden=False, restart=None,
              ui_inverted=False, ui_category=None, ui_visible_if=None):
    return type("Param", (), {
        "key": key, "type": param_type, "default": default,
        "label": label, "description": description, "options": options,
        "readonly": readonly, "hidden": hidden, "warning": None,
        "restart": restart, "ui_inverted": ui_inverted,
        "ui_category": ui_category, "ui_visible_if": ui_visible_if,
    })()


def mod_controller(params, variables):
    host = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
    host.renderer = FEATHER.FeatherRenderer()
    host.draw_batches = RenderCapture(host.renderer).batches
    host.params = ModManager(params, variables)
    host.reactor = Reactor()
    host.print_stats = StatusObject({"state": "standby"})
    host.virtual_sdcard = type(
        "SD", (), {"is_active": lambda self: False})()
    host.print_state = FEATHER.PrintState.IDLE
    host.page = FEATHER.ScreenPage.MOD_SETTINGS
    host.previous_page = FEATHER.ScreenPage.SETTINGS
    host.toast_until = 0
    host.toast_message = ""
    host._toast = lambda message: None

    feature = SETTINGS.SettingsFeature(host)

    def render_screen(feature_=None, force=False):
        # As the screen root draws a page: a feature's tree with its values, else its painter.
        content = feature.page_content(host.page)
        if content is None:
            feature.render(host.page)
            return
        feature.write_page_values(host.page)
        paint_content(feature, content)

    host._render_screen = render_screen
    host._paint_page_values = render_screen

    def show_page(page):
        host.previous_page = host.page
        host.page = page
        if page in (FEATHER.ScreenPage.SETTINGS, FEATHER.ScreenPage.MOD_SETTINGS,
                    FEATHER.ScreenPage.PARAMETER_OPTIONS, FEATHER.ScreenPage.MOD_VALUE):
            render_screen()

    host._show_page = show_page
    return feature



class FeatherUtilitiesTest(unittest.TestCase):
    def test_shared_pagination_clamps_and_maps_visible_indices(self):
        pagination = PAGINATION.Pagination(list(range(8)), 99, 3)

        self.assertEqual(pagination.page, 2)
        self.assertEqual(pagination.page_count, 3)
        self.assertEqual(pagination.visible, [6, 7])
        self.assertTrue(pagination.has_previous)
        self.assertFalse(pagination.has_next)
        self.assertEqual(pagination.absolute_index(1), 7)
        self.assertIsNone(pagination.absolute_index(2))

    def test_file_entries_use_compact_slots_and_attributes(self):
        entry = FILE_PAGES.FileEntry(
            "part.gcode", "/data/gcodes/part.gcode", False, 1024, 42)

        self.assertFalse(hasattr(entry, "__dict__"))
        self.assertEqual(entry.name, "part.gcode")
        self.assertEqual(entry.size, 1024)

    def test_renderer_escapes_untrusted_text(self):
        value = 'file "one"\\two\nnext'

        quoted = FEATHER.FeatherRenderer.quote(value)

        self.assertEqual(shlex.split(quoted), [value])

    def test_renderer_keeps_frame_sentinel_inside_text_harmless(self):
        value = "before\n--end\nafter"

        quoted = FEATHER.FeatherRenderer.quote(value)

        self.assertNotIn("\n--end\n", "\n%s\n" % quoted)
        self.assertEqual(
            shlex.split(quoted), ["before\n --end\nafter"])

    def test_renderer_normalizes_fonts_from_active_manifest(self):
        from ui import font_metrics

        synthetic = font_metrics.parse_manifest({
            "schema": "font-metrics/v1",
            "wrap_algorithm": "word-v1",
            "fonts": [
                {
                    "name": "Display 12pt", "advance_x": 9,
                    "monospaced": True, "advance_y": 14,
                    "glyph_bounds": {"top": -11, "bottom": 2},
                    "unicode_ranges": [[32, 126]],
                },
                {
                    "name": "Display 8pt", "advance_x": 6,
                    "monospaced": True, "advance_y": 10,
                    "glyph_bounds": {"top": -8, "bottom": 1},
                    "unicode_ranges": [[32, 126]],
                },
            ],
        })
        self.addCleanup(font_metrics.set_font_metrics,
                        font_metrics.get_font_metrics())
        font_metrics.set_font_metrics(synthetic)
        normalize = FEATHER.FeatherRenderer.normalize_font
        self.assertEqual(normalize("Display 9pt"), "Display 8pt")
        self.assertEqual(normalize("Display 11pt"), "Display 12pt")
        command = FEATHER.FeatherRenderer().text(
            10, 10, "Visible", font="Display 10pt")

        self.assertIn('-f "Display 8pt"', command)
        self.assertNotIn("10pt", command)

    def test_leading_minus_is_not_parsed_as_a_typer_option(self):
        command = FEATHER.FeatherRenderer().text(10, 10, "-5")
        self.assertIn('-t " -5"', command)

    def test_wifi_password_validation(self):
        validate = FEATHER.FeatherScreen._valid_password
        self.assertFalse(validate("short"))
        self.assertTrue(validate("password"))
        self.assertTrue(validate("a" * 63))
        self.assertTrue(validate("a1" * 32))
        self.assertFalse(validate("z" * 64))
        self.assertFalse(validate("validpass\n"))

    def test_text_keyboards_share_digits_and_symbol_rows(self):
        rows = KEYBOARD.keyboard_rows(symbols=True)

        self.assertEqual(
            tuple(label for _token, label in rows[0]), tuple("1234567890"))
        self.assertIn(("hash", "#"), rows[1])
        self.assertIn(("dot", "."), rows[2])

    def test_shared_text_keyboard_covers_printable_ascii(self):
        characters = {" "}
        for symbols, shift in (
                (False, False), (False, True),
                (True, False), (True, True)):
            characters.update(
                label for row in KEYBOARD.keyboard_rows(symbols, shift)
                for _token, label in row)

        self.assertEqual(
            characters, set(chr(value) for value in range(32, 127)))
        shifted_symbols = KEYBOARD.keyboard_rows(symbols=True, shift=True)
        self.assertIn(("apostrophe", "'"), shifted_symbols[0])
        self.assertIn(("pipe", "|"), shifted_symbols[2])

    def test_shared_text_keyboard_applies_layout_filter_and_length(self):
        keyboard = KEYBOARD.TEXT_KEYBOARD
        value, cursor, shift, symbols = keyboard.apply(
            "", 0, "keyboard.shift", False, False)
        value, cursor, shift, symbols = keyboard.apply(
            value, cursor, "keyboard.key.a", shift, symbols)
        self.assertEqual((value, cursor, shift, symbols),
                         ("A", 1, True, False))

        value, cursor, shift, symbols = keyboard.apply(
            value, cursor, "keyboard.symbols", shift, symbols)
        self.assertEqual((shift, symbols), (False, True))
        value, cursor, shift, symbols = keyboard.apply(
            value, cursor, "keyboard.shift", shift, symbols)
        value, cursor, shift, symbols = keyboard.apply(
            value, cursor, "keyboard.key.pipe", shift, symbols)
        self.assertEqual(value, "A|")

        value, cursor, shift, symbols = keyboard.apply(
            value, cursor, "keyboard.key.tilde", shift, symbols,
            allowed_characters=lambda character: character.isalnum())
        self.assertEqual(value, "A|")
        value, cursor, shift, symbols = keyboard.apply(
            value, cursor, "keyboard.space", shift, symbols, max_length=2)
        self.assertEqual(value, "A|")

    def test_shared_text_keyboard_edits_at_cursor_and_clamps_movement(self):
        keyboard = KEYBOARD.TEXT_KEYBOARD
        value, cursor, shift, symbols = keyboard.apply(
            "ac", 2, "keyboard.left")
        value, cursor, shift, symbols = keyboard.apply(
            value, cursor, "keyboard.key.b", shift, symbols)
        self.assertEqual((value, cursor), ("abc", 2))

        value, cursor, shift, symbols = keyboard.apply(
            value, cursor, "keyboard.backspace", shift, symbols)
        self.assertEqual((value, cursor), ("ac", 1))
        for _step in range(3):
            value, cursor, shift, symbols = keyboard.apply(
                value, cursor, "keyboard.left", shift, symbols)
        self.assertEqual((value, cursor), ("ac", 0))
        for _step in range(4):
            value, cursor, shift, symbols = keyboard.apply(
                value, cursor, "keyboard.right", shift, symbols)
        self.assertEqual((value, cursor), ("ac", 2))

    def test_duration_formatting(self):
        duration = FEATHER.FeatherScreen._duration
        self.assertEqual(duration(None), "???")
        self.assertEqual(duration(0), "0s")
        self.assertEqual(duration(3661, 2), "1h 1m")

    def test_clock_duration_is_stable_and_handles_unknown_time(self):
        clock = FEATHER.FeatherScreen._clock_duration
        self.assertEqual(clock(None), "--:--:--")
        self.assertEqual(clock(4354), "01:12:34")
        self.assertEqual(clock(90061), "1d 01:01:01")

    def test_stale_actions_are_rejected(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        allowed = controller._action_allowed
        self.assertTrue(allowed(FEATHER.ScreenPage.FILE_CONFIRM, "file.start"))
        self.assertFalse(allowed(FEATHER.ScreenPage.IDLE_HOME, "file.start"))
        self.assertTrue(allowed(
            FEATHER.ScreenPage.OPERATION_CANCEL, "operation.cancel.confirm"))
        self.assertTrue(allowed(
            FEATHER.ScreenPage.OPERATION_CANCEL, "operation.cancel.back"))
        self.assertFalse(allowed(FEATHER.ScreenPage.PRINTING,
                                 "print.cancel.confirm"))

    def test_heater_targets_use_configured_limits(self):
        heater = type("Heater", (), {"min_temp": 10, "max_temp": 300})()
        clamp = FEATHER.FeatherScreen._clamp_heater_target
        self.assertEqual(clamp(0, heater, 250), 0)
        self.assertEqual(clamp(5, heater, 250), 10)
        self.assertEqual(clamp(350, heater, 250), 299)

    def test_page_actions_cover_navigation_and_reject_stale_taps(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        allowed = controller._action_allowed
        self.assertTrue(allowed(FEATHER.ScreenPage.IDLE_HOME, "nav.menu"))
        self.assertTrue(allowed(FEATHER.ScreenPage.IDLE_HOME, "nav.heat"))
        self.assertTrue(allowed(FEATHER.ScreenPage.IDLE_HOME, "nav.network"))
        self.assertTrue(allowed(FEATHER.ScreenPage.IDLE_HOME, "nav.job"))
        self.assertTrue(allowed(FEATHER.ScreenPage.IDLE_HOME, "home.last_job"))
        self.assertTrue(allowed(FEATHER.ScreenPage.IDLE_HOME, "nav.filament"))
        self.assertTrue(allowed(FEATHER.ScreenPage.IDLE_HOME, "nav.move"))
        self.assertTrue(allowed(FEATHER.ScreenPage.PRINTING, "nav.home"))
        self.assertFalse(allowed(FEATHER.ScreenPage.IDLE_HOME, "nav.settings"))
        self.assertTrue(allowed(FEATHER.ScreenPage.MAIN_MENU, "nav.filament"))
        self.assertTrue(allowed(FEATHER.ScreenPage.CONTROL_HOME, "nav.calibration"))
        # Feature-owned actions never fall back to the controller table.
        self.assertFalse(allowed(FEATHER.ScreenPage.CALIBRATION_CONFIRM,
                                 "cal.material.PETG"))
        self.assertFalse(allowed(FEATHER.ScreenPage.EXTRUDER_CALIBRATION,
                                 "extruder.feed100"))
        self.assertFalse(allowed(FEATHER.ScreenPage.CALIBRATION_HOME,
                                 "extruder.feed100"))
        # Declarative pages accept only actions registered in their real tree.
        self.assertFalse(allowed(FEATHER.ScreenPage.Z_OFFSET_SUMMARY,
                                 "z.zone.front_left"))
        self.assertFalse(allowed(FEATHER.ScreenPage.Z_OFFSET_PAPER, "z.probe"))
        host = type("Host", (), {})()
        host.page = FEATHER.ScreenPage.Z_OFFSET_SUMMARY
        z_feature = ZCalibrationFeature(host)
        self.assertEqual(
            z_feature.resolve_semantic_action(
                host.page,
                Z_OFFSET_LAYOUT.ZONE_ACTIONS["front_left"].wire_id),
            Z_OFFSET_LAYOUT.ZONE_ACTIONS["front_left"])
        host.page = FEATHER.ScreenPage.Z_OFFSET_PAPER
        self.assertEqual(
            z_feature.resolve_semantic_action(
                host.page, Z_OFFSET_LAYOUT.PROBE.wire_id),
            Z_OFFSET_LAYOUT.PROBE)
        self.assertFalse(allowed(FEATHER.ScreenPage.LIVE_Z_OFFSET,
                                 "live_z.closer"))
        self.assertFalse(allowed(FEATHER.ScreenPage.LIVE_Z_OFFSET,
                                 "live_z.save"))
        self.assertFalse(allowed(FEATHER.ScreenPage.Z_OFFSET_SUMMARY,
                                 "live_z.closer"))
        self.assertFalse(allowed(FEATHER.ScreenPage.LIVE_Z_OFFSET, "z.probe"))
        self.assertFalse(allowed(FEATHER.ScreenPage.CONTROL_MOVE,
                                 "z.zone.front_left"))
        self.assertFalse(allowed(FEATHER.ScreenPage.SETTINGS, "cal.confirm"))
        self.assertFalse(allowed(FEATHER.ScreenPage.SETTINGS, "settings.mod"))
        self.assertFalse(allowed(FEATHER.ScreenPage.SETTINGS, "settings.led"))
        self.assertFalse(allowed(FEATHER.ScreenPage.SETTINGS,
                                 "settings.led.minus"))
        self.assertFalse(allowed(FEATHER.ScreenPage.SETTINGS,
                                 "settings.led.plus"))
        self.assertFalse(allowed(FEATHER.ScreenPage.MOD_SETTINGS, "mod.item.12"))
        self.assertFalse(allowed(FEATHER.ScreenPage.PARAMETER_OPTIONS, "mod.item.12"))
        self.assertFalse(allowed(FEATHER.ScreenPage.PARAMETER_OPTIONS,
                                 "mod.option.2"))
        self.assertFalse(allowed(FEATHER.ScreenPage.MOD_VALUE, "mod.key.7"))
        self.assertFalse(allowed(
            FEATHER.ScreenPage.MOD_VALUE, "keyboard.key.hash"))
        self.assertTrue(allowed(
            FEATHER.ScreenPage.WIFI_PASSWORD, "keyboard.backspace"))
        self.assertFalse(allowed(
            FEATHER.ScreenPage.WIFI_SCAN, "net.reset.saved"))
        controller.renderer = FEATHER.FeatherRenderer()
        blank_page(controller)
        def offered(action):
            return controller._current_dialog_instance().resolve_action(action) is not None

        controller._show_message("", controller.page, actions=())
        self.assertFalse(offered("net.reset.saved"))
        self.assertFalse(offered("mesh.save"))
        controller._show_message("", controller.page, actions=(
            (dialog_ui.OK, "CANCEL", "enabled"),
            (dialog_ui.RESET_WIFI_PASSWORD, "RESET PASSWORD", "warning")))
        self.assertTrue(offered("net.reset.saved"))
        controller._show_message("", controller.page, actions=(
            (dialog_ui.SAVE_MESH, "SAVE & RESTART", "enabled"),
            (dialog_ui.OK, "LATER", "enabled")))
        self.assertTrue(offered("mesh.save"))
        self.assertFalse(allowed(
            FEATHER.ScreenPage.MOD_SETTINGS, "keyboard.key.hash"))

        self.assertFalse(allowed(FEATHER.ScreenPage.MOD_SETTINGS, "mod.save"))
        self.assertTrue(allowed(
            FEATHER.ScreenPage.UPDATE_NOTIFICATION, "update.install"))
        self.assertTrue(allowed(
            FEATHER.ScreenPage.UPDATE_NOTIFICATION, "update.later"))
        self.assertTrue(allowed(
            FEATHER.ScreenPage.UPDATE_NOTIFICATION, "update.reset.confirm"))
        self.assertFalse(allowed(
            FEATHER.ScreenPage.IDLE_HOME, "update.install"))
        self.assertFalse(allowed(
            FEATHER.ScreenPage.IDLE_HOME, "update.reset.confirm"))

    def test_skip_update_dispatches_only_from_update_page(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.print_state = FEATHER.PrintState.IDLE
        controller.reactor = mock.Mock()
        controller.reactor.monotonic.return_value = 100.0
        controller.last_action_time = float("-inf")
        controller.pending_action = None
        controller._blocking_operation_active = mock.Mock(return_value=False)
        controller._current_dialog = mock.Mock(return_value=None)
        controller._resolve_semantic_ui_action = mock.Mock(return_value=None)
        controller.update_notification = mock.Mock()

        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller._dispatch_action("update.skip")
        controller.update_notification.handle_action.assert_not_called()

        controller.page = FEATHER.ScreenPage.UPDATE_NOTIFICATION
        controller._dispatch_action("update.skip")
        controller.update_notification.handle_action.assert_called_once_with("update.skip")

    def test_network_status_parser_is_bounded_to_public_fields(self):
        # Unknown keys must be silently dropped; only SNAPSHOT_KEYS survive.
        # SSIDs travel as base64 on the wire; STATE= is published explicitly.
        ssid = NETWORK_PROTOCOL.encode_field("Workshop")
        parsed = FEATHER.FeatherScreen.parse_network_status(
            "MODE=WIFI\nSTATE=CONNECTED\nSSID=%s\nSIGNAL=-54\nIP=192.168.2.10\nSECRET=no\n" % ssid)
        self.assertEqual(parsed, {"mode": "WIFI", "state": "CONNECTED",
                                  "ssid": "Workshop", "signal": "-54",
                                  "ip": "192.168.2.10", "reason": "",
                                  "progress": "", "attempt": ""})

    def test_network_status_parser_keeps_lease_fields_when_present(self):
        parsed = FEATHER.FeatherScreen.parse_network_status(
            "STATE=CONNECTED\nIP=192.168.10.41\nLEASE_MASK=255.255.255.0\n"
            "LEASE_GATEWAY=192.168.10.1\nLEASE_DNS1=1.1.1.1\n"
            "LEASE_DNS2=9.9.9.9\nLEASE_DNS_MODE=AUTO\nLEASE_OTHER=ignored\n")
        self.assertEqual({key: value for key, value in parsed.items() if key.startswith("lease_")}, {
            "lease_mask": "255.255.255.0", "lease_gateway": "192.168.10.1",
            "lease_dns1": "1.1.1.1", "lease_dns2": "9.9.9.9", "lease_dns_mode": "AUTO",
        })

    def test_material_values_are_normalized_for_persistence(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        normalize = controller._normalize_material
        self.assertEqual(normalize(None), "n/a")
        self.assertEqual(normalize("abs/pc"), "ABS-PC")
        self.assertEqual(normalize("custom"), "n/a")



    def test_visible_mod_parameters_fit_their_settings_row(self):
        # The screen truncates whatever does not fit a row, so a long label or
        # description silently loses its ending on the printer.  Render the real
        # declaration and measure every row against the width it is drawn with.
        declaration_path = pathlib.Path(__file__).parents[1] / "mod_params.json"
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.declaration = str(declaration_path)
        manager.printer = type("Printer", (), {
            "command_error": staticmethod(RuntimeError)})()
        manager._load_declaration()

        def loaded_default(param):
            if issubclass(param.type, enum.Enum):
                return param.type[param.default].value
            if param.type is bool:
                return bool(param.default)
            return param.type(param.default)

        variables = dict(
            (param.key, loaded_default(param)) for param in manager.params)
        # Reveal conditional parameters across their mutually exclusive modes;
        # hidden rows are never drawn and would escape the measurement.
        variables.update({
            "camera": True, "timelapse": True, "display_eco": True,
            "weight_check": True,
            "bed_mesh_validation": True, "disable_cleaning": False,
            "use_swap": manager.params_map["use_swap"].type["ZRAM"].value,
        })
        drawn = {}
        all_visible = {}
        for display, (mode, action) in itertools.product(
                manager.params_map["display"].type,
                (("LAYER", "CANCEL"), ("TIME", "RECALIBRATE"), ("PERCENT", "Z_OFFSET"))):
            variables["display"] = display.value
            variables["timelapse_mode"] = mode
            variables["bed_mesh_validation_action"] = manager.params_map["bed_mesh_validation_action"].type[action].value
            feature = mod_controller(manager.params, variables)
            expected = MOD_UI.visible_parameters(feature.params)
            all_visible.update((param.key, param) for param in expected)

            with mock.patch.object(feature.renderer, "text",
                                   wraps=feature.renderer.text) as text:
                feature._render_mod_settings()
                while True:
                    page = feature.mod_page
                    feature._handle_mod_action("mod.next")
                    if feature.mod_page == page:
                        break

            for call in text.call_args_list:
                if not call.kwargs.get("truncate") or call.kwargs.get("wrap"):
                    continue
                font = call.kwargs.get(
                    "font", call.args[4] if len(call.args) > 4 else None)
                drawn.setdefault(str(call.args[2]), set()).add(
                    (font, int(call.kwargs["max_width"])))

        self.assertEqual(
            sorted(all_visible),
            sorted(param.key for param in manager.params if not param.hidden))
        for param in all_visible.values():
            for value in (str(param.label).upper(), MOD_UI.description(param)):
                self.assertTrue(value, param.key)
                self.assertIn(value, drawn, param.key)
                for font, max_width in drawn[value]:
                    self.assertLessEqual(
                        FEATHER.FeatherRenderer.text_width(value, font),
                        max_width, "%s: %s" % (param.key, value))

    def test_mod_category_pages_keep_every_heading_with_its_rows(self):
        params = (
            [mod_param("a%d" % index, bool, False, "A %d" % index,
                       ui_category="alpha") for index in range(12)]
            + [mod_param("b0", bool, False, "B 0", ui_category="beta")]
            + [mod_param("g%d" % index, bool, False, "G %d" % index,
                         ui_category="gamma") for index in range(7)])
        manager = ModManager(params, {})
        capacity = MOD_UI.LIST_BOTTOM - MOD_UI.LIST_TOP

        pages = MOD_UI.category_pages(manager, params)

        self.assertTrue(pages)
        for sections in pages:
            self.assertTrue(sections)
            height = MOD_UI.page_height(sections)
            self.assertLessEqual(height, capacity)
            # Later bands are padded to a row pitch, so the rows of every page
            # stay on one grid and no page ends with a half-row gap.
            self.assertEqual((height - MOD_UI.band_pitch(0)) % MOD_UI.ITEM_PITCH,
                             0, [section.label for section in sections])
            for section in sections:
                # A heading with nothing under it is exactly what the pixel
                # pagination exists to prevent.
                self.assertTrue(section.items, section.label)

        self.assertEqual(
            [entry for sections in pages
             for entry in MOD_UI.page_parameters(sections)],
            list(enumerate(params)))

        # A category too long for one page repeats its heading, and every
        # repeat reports where its rows sit inside the whole category.
        for label, start in (("ALPHA", 0), ("BETA", 12), ("GAMMA", 13)):
            sections = [section for sections in pages for section in sections
                        if section.label == label]
            total = sum(len(section.items) for section in sections)
            self.assertEqual([section.continued for section in sections],
                             [False] + [True] * (len(sections) - 1))
            for section in sections:
                self.assertEqual(section.total, total)
                self.assertEqual(section.first,
                                 section.items[0][0] - start + 1)
        self.assertGreater(
            len([section for sections in pages for section in sections
                 if section.label == "ALPHA"]), 1)

        for number, sections in enumerate(pages):
            for _, param in MOD_UI.page_parameters(sections):
                self.assertEqual(
                    MOD_UI.page_of_parameter(pages, param.key), number)
        self.assertIsNone(MOD_UI.page_of_parameter(pages, "absent"))

        # A category that did not fit leaves a row-sized hole; that page names
        # what follows rather than ending in blank space.
        hints = [MOD_UI.next_category_hint(pages, number)
                 for number in range(len(pages))]
        self.assertTrue(any(hints), hints)
        for number, hint in enumerate(hints):
            if hint is None:
                continue
            self.assertGreaterEqual(
                capacity - MOD_UI.page_height(pages[number]),
                MOD_UI.ITEM_PITCH)
            self.assertEqual(hint, pages[number + 1][0].label)
        # The last page has nothing to announce, however much room is left.
        self.assertIsNone(MOD_UI.next_category_hint(pages, len(pages) - 1))

    def test_mod_value_validation_is_type_specific_and_bounded(self):
        integer = mod_param("count", int, 0, "Count")
        decimal = mod_param("offset", float, 0.0, "Offset")
        text = mod_param("name", str, "", "Name")
        self.assertEqual(MOD_UI.validate_value(integer, "-12"), -12)
        self.assertEqual(MOD_UI.validate_value(decimal, ".25"), 0.25)
        self.assertEqual(MOD_UI.validate_value(text, "hello world"),
                         "hello world")
        with self.assertRaisesRegex(ValueError, "whole number"):
            MOD_UI.validate_value(integer, "1.5")
        with self.assertRaisesRegex(ValueError, "printable ASCII"):
            MOD_UI.validate_value(text, "bad\nvalue")
        with self.assertRaisesRegex(ValueError, "too long"):
            MOD_UI.validate_value(text, "x" * 65)

    def test_mod_boolean_switch_uses_declared_semantic_labels(self):
        parameter = mod_param("disable_priming", bool, False, "Priming",
                              options=["left", "right"])
        self.assertEqual(MOD_UI.bool_labels(parameter),
                         tuple(label.upper() for label in parameter.options))
        parameter.options = None
        labels = MOD_UI.bool_labels(parameter)
        self.assertEqual(len(labels), 2)
        self.assertNotEqual(labels[0], labels[1])

    def test_mod_boolean_display_inversion_does_not_change_raw_value(self):
        normal = mod_param("normal", bool, False, "Normal")
        inverted = mod_param(
            "inverted", bool, False, "Inverted", ui_inverted=True)

        self.assertFalse(MOD_UI.bool_display_active(normal, False))
        self.assertTrue(MOD_UI.bool_display_active(normal, True))
        self.assertTrue(MOD_UI.bool_display_active(inverted, False))
        self.assertFalse(MOD_UI.bool_display_active(inverted, True))
        with self.assertRaisesRegex(TypeError, "not boolean"):
            MOD_UI.bool_display_active(
                mod_param("count", int, 0, "Count"), 0)

    def test_mod_declaration_loads_optional_ui_inversion(self):
        declaration = {
            "parameters": [
                {"key": "normal", "type": "bool", "default": 0,
                 "label": "Normal"},
                {"key": "inverted", "type": "bool", "default": 0,
                 "label": "Inverted", "ui": {"inverted": True}},
            ]
        }
        with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".json") as declaration_file:
            json.dump(declaration, declaration_file)
            declaration_file.flush()
            manager = MOD_PARAMS.ModParamManagement.__new__(
                MOD_PARAMS.ModParamManagement)
            manager.declaration = declaration_file.name
            manager.printer = type("Printer", (), {
                "command_error": staticmethod(RuntimeError)})()

            manager._load_declaration()

        params = {parameter.key: parameter for parameter in manager.params}
        self.assertFalse(params["normal"].ui_inverted)
        self.assertTrue(params["inverted"].ui_inverted)

    def test_unknown_mod_parameter_uses_the_fallback_category(self):
        declaration_path = pathlib.Path(__file__).parents[1] / "mod_params.json"
        declaration = json.loads(declaration_path.read_text(encoding="utf-8"))
        declaration["parameters"].append({
            "key": "future_parameter",
            "type": "bool",
            "default": 0,
            "label": "Future parameter",
            "description": "A parameter unknown to this category schema.",
        })
        with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".json") as declaration_file:
            json.dump(declaration, declaration_file)
            declaration_file.flush()
            future_manager = MOD_PARAMS.ModParamManagement.__new__(
                MOD_PARAMS.ModParamManagement)
            future_manager.declaration = declaration_file.name
            future_manager.printer = type("Printer", (), {
                "command_error": staticmethod(RuntimeError)})()
            future_manager._load_declaration()

        future = future_manager.params_map["future_parameter"]
        self.assertEqual(future.ui_category, "other")
        other = [param.key for param in future_manager.params
                 if param.ui_category == "other"]
        self.assertEqual(other, sorted(
            other, key=lambda key: (future_manager.params_map[key].order, key)))

    def test_mod_parameter_ui_order_contract(self):
        declaration = {
            "ui": {
                "categories": [
                    {"id": "other", "label": "OTHER", "order": 30,
                     "fallback": True, "parameters": []},
                    {"id": "second", "label": "SECOND", "order": 20,
                     "parameters": ["second_manual"]},
                    {"id": "first", "label": "FIRST", "order": 10,
                     "parameters": ["first_manual_b", "first_manual_a"]},
                ]
            },
            "parameters": [
                {"key": "fallback_z", "type": "bool", "default": 0,
                 "label": "Fallback Z", "order": 5},
                {"key": "first_unlisted_b", "type": "bool", "default": 0,
                 "label": "First unlisted B", "order": 10,
                 "ui": {"category": "first"}},
                {"key": "second_manual", "type": "bool", "default": 0,
                 "label": "Second manual", "order": 1},
                {"key": "first_manual_a", "type": "bool", "default": 0,
                 "label": "First manual A", "order": 1},
                {"key": "fallback_a", "type": "bool", "default": 0,
                 "label": "Fallback A", "order": 5},
                {"key": "first_unlisted_a", "type": "bool", "default": 0,
                 "label": "First unlisted A", "order": 10,
                 "ui": {"category": "first"}},
                {"key": "first_unlisted_early", "type": "bool", "default": 0,
                 "label": "First unlisted early", "order": 2,
                 "ui": {"category": "first"}},
                {"key": "fallback_no_order_b", "type": "bool", "default": 0,
                 "label": "Fallback no order B"},
                {"key": "first_manual_b", "type": "bool", "default": 0,
                 "label": "First manual B", "order": 999},
                {"key": "fallback_no_order_a", "type": "bool", "default": 0,
                 "label": "Fallback no order A"},
            ]
        }
        with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".json") as declaration_file:
            json.dump(declaration, declaration_file)
            declaration_file.flush()
            manager = MOD_PARAMS.ModParamManagement.__new__(
                MOD_PARAMS.ModParamManagement)
            manager.declaration = declaration_file.name
            manager.printer = type("Printer", (), {
                "command_error": staticmethod(RuntimeError)})()
            manager._load_declaration()

        self.assertEqual([category.id for category in manager.ui_categories],
                         ["first", "second", "other"])
        self.assertEqual([param.key for param in manager.params], [
            "first_manual_b",
            "first_manual_a",
            "first_unlisted_early",
            "first_unlisted_a",
            "first_unlisted_b",
            "second_manual",
            "fallback_no_order_a",
            "fallback_no_order_b",
            "fallback_a",
            "fallback_z",
        ])

    def test_all_strict_mod_visibility_dependencies(self):
        declaration_path = pathlib.Path(__file__).parents[1] / "mod_params.json"
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.declaration = str(declaration_path)
        manager.printer = type("Printer", (), {
            "command_error": staticmethod(RuntimeError)})()
        manager._load_declaration()
        manager.variables = {param.key: manager._load_param(param, None)
                             for param in manager.params}
        cases = (
            ("timelapse", "camera", False, True),
            ("mod_check_update_interval", "mod_check_update", False, True),
            ("backlight_eco", "display_eco", False, True),
            ("weight_check_mode", "weight_check", False, True),
            ("bed_mesh_validation_clear", "bed_mesh_validation", False, True),
            ("bed_mesh_validation_tolerance", "bed_mesh_validation", False, True),
            ("zram_algo", "use_swap", 1, 3),
        )
        for child, parent, hidden_value, visible_value in cases:
            with self.subTest(child=child):
                manager.variables[parent] = hidden_value
                self.assertNotIn(
                    child, [param.key for param in
                            MOD_UI.visible_parameters(manager)])
                manager.variables[parent] = visible_value
                self.assertIn(
                    child, [param.key for param in
                            MOD_UI.visible_parameters(manager)])

    def test_mesh_validation_settings_follow_enablement_and_action(self):
        manager = MOD_PARAMS.ModParamManagement.__new__(MOD_PARAMS.ModParamManagement)
        manager.declaration = str(pathlib.Path(__file__).parents[1] / "mod_params.json")
        manager.printer = type("Printer", (), {
            "command_error": staticmethod(RuntimeError)})()
        manager._load_declaration()
        manager.variables = {param.key: manager._load_param(param, None)
                             for param in manager.params}
        action = manager.params_map["bed_mesh_validation_action"]
        mode = manager.params_map["bed_mesh_validation_z_offset_mode"]
        self.assertEqual(MOD_UI.parameter_category(manager, action),
                         MOD_UI.parameter_category(manager, manager.params_map["bed_mesh_validation"]))
        self.assertEqual(MOD_UI.parameter_category(manager, mode),
                         MOD_UI.parameter_category(manager, action))
        for enabled in (False, True):
            for selected_action in action.type:
                with self.subTest(enabled=enabled, action=selected_action.name):
                    manager.variables.update(bed_mesh_validation=enabled,
                                             bed_mesh_validation_action=selected_action.value)
                    visible = {param.key for param in MOD_UI.visible_parameters(manager)}
                    self.assertEqual(action.key in visible, enabled)
                    self.assertEqual(mode.key in visible, enabled and selected_action.name == "Z_OFFSET")
                    self.assertEqual("bed_mesh_validation_tolerance" in visible,
                                     enabled and selected_action.name in ("CANCEL", "RECALIBRATE"))

    def test_collision_modes_fit_settings_and_option_buttons(self):
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.declaration = str(pathlib.Path(__file__).parents[1] / "mod_params.json")
        manager.printer = type("Printer", (), {
            "command_error": staticmethod(RuntimeError)})()
        manager._load_declaration()
        parameter = manager.params_map["weight_check_mode"]
        self.assertEqual(parameter.default, "EMERGENCY")
        self.assertEqual(tuple(parameter.type.__members__),
                         ("EMERGENCY", "PAUSE", "WARNING"))
        for mode in parameter.type:
            with self.subTest(mode=mode):
                feature = mod_controller([parameter], {
                    "weight_check": True, "weight_check_mode": mode.value})
                feature._render_mod_settings()
                row = RenderFrame(feature.draw_batches[-1], feature.renderer)
                # Include the currently selected value on the settings row.
                for text in row.texts:
                    if text.truncate and text.max_width is not None:
                        self.assertLessEqual(feature.renderer.text_width(
                            text.value, text.font), text.max_width)
                from ff5m_ui.parameter_controls import parameter_action
                value_button = row.button(parameter_action(parameter.key))
                self.assertLessEqual(feature.renderer.text_width(
                    value_button.label, value_button.font), value_button.bounds.width
                    - 2 * feature.renderer.BUTTON_TEXT_PADDING)
                feature._open_mod_parameter(0)
                options = RenderFrame(feature.draw_batches[-1], feature.renderer)
                buttons = [button for action, button in options.buttons.items()
                           if action.startswith("mod.option.")]
                self.assertEqual(len(buttons), 3)
                for button in buttons:
                    self.assertLessEqual(feature.renderer.text_width(
                        button.label, button.font), button.bounds.width
                        - 2 * feature.renderer.BUTTON_TEXT_PADDING)

    def test_load_limit_is_visible_when_either_bed_check_is_enabled(self):
        declaration_path = pathlib.Path(__file__).parents[1] / "mod_params.json"
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.declaration = str(declaration_path)
        manager.printer = type("Printer", (), {
            "command_error": staticmethod(RuntimeError)})()
        manager._load_declaration()
        manager.variables = dict((param.key, param.default)
                                 for param in manager.params)

        def limit_visible(weight_check, contact_check):
            manager.variables["weight_check"] = weight_check
            manager.variables["nozzle_contact_check"] = contact_check
            return "weight_check_max" in [
                param.key for param in MOD_UI.visible_parameters(manager)]

        self.assertFalse(limit_visible(False, False))
        self.assertTrue(limit_visible(True, False))
        self.assertTrue(limit_visible(False, True))
        self.assertTrue(limit_visible(True, True))

    def test_timelapse_interval_visibility_follows_enabled_mode(self):
        declaration_path = pathlib.Path(__file__).parents[1] / "mod_params.json"
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.declaration = str(declaration_path)
        manager.printer = type("Printer", (), {
            "command_error": staticmethod(RuntimeError)})()
        manager._load_declaration()
        manager.variables = dict((param.key, param.default)
                                 for param in manager.params)

        keys = lambda: {param.key for param in MOD_UI.visible_parameters(manager)}
        self.assertNotIn("timelapse_mode", keys())
        manager.variables["camera"] = True
        self.assertNotIn("timelapse_mode", keys())
        self.assertNotIn("timelapse_park", keys())
        self.assertNotIn("timelapse_final_frame", keys())
        manager.variables["timelapse"] = True
        self.assertIn("timelapse_mode", keys())
        self.assertIn("timelapse_park", keys())
        self.assertIn("timelapse_final_frame", keys())
        self.assertIn("timelapse_every_layers", keys())
        self.assertNotIn("timelapse_every_seconds", keys())

        manager.variables["timelapse_mode"] = "TIME"
        self.assertIn("timelapse_every_seconds", keys())
        self.assertNotIn("timelapse_every_layers", keys())

        manager.variables["timelapse_mode"] = "PERCENT"
        self.assertIn("timelapse_every_percent", keys())
        percent_input = MOD_UI.numeric_input_spec(
            manager.params_map["timelapse_every_percent"])
        self.assertEqual(percent_input.parse("0.5"), 0.5)
        self.assertEqual(percent_input.parse("0.25"), 0.25)
        with self.assertRaises(ValueError):
            percent_input.parse("0.05")

        manager.variables["timelapse"] = False
        self.assertNotIn("timelapse_mode", keys())
        self.assertNotIn("timelapse_park", keys())
        self.assertNotIn("timelapse_final_frame", keys())
        self.assertNotIn("timelapse_every_percent", keys())

    def test_timelapse_defaults_off_but_preserves_persisted_on(self):
        declaration_path = pathlib.Path(__file__).parents[1] / "mod_params.json"
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.declaration = str(declaration_path)
        manager.printer = type("Printer", (), {
            "command_error": staticmethod(RuntimeError)})()
        manager._load_declaration()

        with tempfile.TemporaryDirectory() as directory:
            manager.filename = str(pathlib.Path(directory) / "variables.cfg")
            pathlib.Path(manager.filename).write_text(
                "[Variables]\n", encoding="utf-8")
            manager._reload()
            self.assertFalse(manager.variables["timelapse"])

            pathlib.Path(manager.filename).write_text(
                "[Variables]\ntimelapse = 1\n", encoding="utf-8")
            manager._reload()
            self.assertTrue(manager.variables["timelapse"])

    def test_existing_whole_percent_interval_loads_as_decimal(self):
        declaration_path = pathlib.Path(__file__).parents[1] / "mod_params.json"
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.declaration = str(declaration_path)
        manager.printer = type("Printer", (), {
            "command_error": staticmethod(RuntimeError)})()
        manager._load_declaration()

        with tempfile.TemporaryDirectory() as directory:
            manager.filename = str(pathlib.Path(directory) / "variables.cfg")
            pathlib.Path(manager.filename).write_text(
                "[Variables]\ntimelapse_every_percent = 5\n",
                encoding="utf-8")
            manager._reload()
            self.assertEqual(manager.variables["timelapse_every_percent"],
                             5.0)

    def test_update_check_declaration_exposes_runtime_defaults_and_bounds(self):
        declaration_path = pathlib.Path(__file__).parents[1] / "mod_params.json"
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.declaration = str(declaration_path)
        manager.printer = type("Printer", (), {
            "command_error": staticmethod(RuntimeError)})()
        manager._load_declaration()

        enabled = manager.params_map["mod_check_update"]
        interval = manager.params_map["mod_check_update_interval"]
        self.assertIs(enabled.type, bool)
        self.assertTrue(enabled.default)
        self.assertIs(interval.type, int)
        self.assertEqual(interval.default, 360)
        self.assertEqual(interval.minimum, 1)
        self.assertIsNone(interval.restart)
        self.assertEqual(enabled.ui_category, "updates_integrity")
        self.assertEqual(interval.ui_category, "updates_integrity")

    def test_renamed_parameter_carries_stored_values_to_the_current_key(self):
        declaration_path = pathlib.Path(__file__).parents[1] / "mod_params.json"

        def reload_variables(text):
            manager = MOD_PARAMS.ModParamManagement.__new__(
                MOD_PARAMS.ModParamManagement)
            manager.declaration = str(declaration_path)
            manager.printer = type("Printer", (), {
                "command_error": staticmethod(RuntimeError)})()
            manager._load_declaration()
            with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", suffix=".cfg") as variables_file:
                variables_file.write(text)
                variables_file.flush()
                manager.filename = variables_file.name
                # Each reload reports the migration decision it made; capture
                # that output instead of printing it.
                with self.assertLogs(level="INFO") as logs:
                    manager._reload()
            return manager, logs.output

        # A tuned M600 park height keeps its meaning under the new name.  The
        # rename carries every value, including one that equals the default, so
        # no height is silently reinterpreted as "never configured".
        configured, output = reload_variables("[Variables]\nm600_z_min = 75.0\n")
        self.assertEqual(configured.variables["pause_z_min"], 75.0)
        self.assertTrue(any("m600_z_min" in line and "pause_z_min" in line
                            for line in output), output)
        stock, _ = reload_variables("[Variables]\nm600_z_min = 50.0\n")
        self.assertEqual(stock.variables["pause_z_min"], 50.0)

        # The current key wins over a leftover, whichever order they appear in.
        for text in ("[Variables]\npause_z_min = 120.0\nm600_z_min = 75.0\n",
                     "[Variables]\nm600_z_min = 75.0\npause_z_min = 120.0\n"):
            with self.subTest(text=text):
                both, _ = reload_variables(text)
                self.assertEqual(both.variables["pause_z_min"], 120.0)

    def test_mod_variables_without_enum_keys_load_defaults_without_errors(self):
        # A fresh install (or a key introduced by an update) has no stored value
        # for an enum parameter.  That is a normal state, not a parse failure.
        declaration_path = pathlib.Path(__file__).parents[1] / "mod_params.json"
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.declaration = str(declaration_path)
        manager.printer = type("Printer", (), {
            "command_error": staticmethod(RuntimeError)})()
        manager._load_declaration()
        enums = [param for param in manager.params
                 if issubclass(param.type, enum.Enum)]
        self.assertTrue(enums)

        with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".cfg") as variables_file:
            variables_file.write("[Variables]\n")
            variables_file.flush()
            manager.filename = variables_file.name

            with mock.patch.object(MOD_PARAMS.logging, "error") as logged:
                manager._reload()

            self.assertEqual(logged.call_args_list, [])
            display = manager.params_map["display"]
            self.assertEqual(
                manager.variables["display"], display.type["FEATHER"].value)
            self.assertEqual(
                {param.key: manager._transform(
                    param, manager.variables[param.key]) for param in enums},
                {param.key: param.default for param in enums})

            # An unknown member name in the file remains a real parse error: it
            # is reported once and the declared default is restored.
            broken = enums[0]
            variables_file.write("%s = %r\n" % (broken.key, "NOT_A_MEMBER"))
            variables_file.flush()

            with mock.patch.object(MOD_PARAMS.logging, "error") as logged:
                manager._reload()

            self.assertEqual(len(logged.call_args_list), 1)
            self.assertIn(broken.key, logged.call_args_list[0].args[0])
            self.assertEqual(
                manager._transform(broken, manager.variables[broken.key]),
                broken.default)

    def test_mod_parameter_writes_are_serialized_and_preserve_full_state(self):
        params = [
            MOD_PARAMS.Parameter("first", int, 0, "First"),
            MOD_PARAMS.Parameter("second", int, 0, "Second"),
        ]
        with tempfile.NamedTemporaryFile(suffix=".cfg") as variables_file:
            manager = MOD_PARAMS.ModParamManagement.__new__(
                MOD_PARAMS.ModParamManagement)
            manager.params = params
            manager.params_map = dict((param.key, param) for param in params)
            manager.migration_map = {}
            manager.variables = {"first": 0, "second": 0}
            manager.filename = variables_file.name
            manager._variables_lock = threading.RLock()
            manager.changes_gcode_present = False
            manager.reactor = Reactor()
            manager.printer = type("Printer", (), {
                "send_event": staticmethod(lambda _name: None)})()
            manager.gcode = type("GCode", (), {
                "error": staticmethod(RuntimeError)})()

            manager.set_value("first", "11")

            class SetCommand:
                values = {"PARAM": "second", "VALUE": "22"}

                def get(command, key, default=None):
                    return command.values.get(key, default)

                @staticmethod
                def error(message):
                    return RuntimeError(message)

                @staticmethod
                def respond_raw(message):
                    pass

            manager.cmd_SET_MOD_PARAM(SetCommand())
            manager._reload()

            self.assertEqual(manager.variables, {"first": 11, "second": 22})
            parser = configparser.ConfigParser()
            parser.read(variables_file.name)
            self.assertEqual(parser.getint("Variables", "first"), 11)
            self.assertEqual(parser.getint("Variables", "second"), 22)

            original_save = manager._save_all
            entered = []

            def reentrant_save():
                if not entered:
                    entered.append(True)
                    manager.set_value("second", "33")
                original_save()

            manager._save_all = reentrant_save
            manager.set_value("first", "44")
            manager._save_all = original_save
            manager._reload()
            self.assertEqual(manager.variables, {"first": 44, "second": 33})

    def test_concurrent_mod_parameter_writes_cannot_overwrite_newer_snapshot(self):
        params = [
            MOD_PARAMS.Parameter("first", int, 0, "First"),
            MOD_PARAMS.Parameter("second", int, 0, "Second"),
        ]
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.params = params
        manager.params_map = dict((param.key, param) for param in params)
        manager.variables = {"first": 0, "second": 0}
        manager._variables_lock = threading.RLock()
        manager.changes_gcode_present = False
        manager.reactor = Reactor()
        manager.printer = type("Printer", (), {
            "send_event": staticmethod(lambda _name: None)})()
        first_snapshot_ready = threading.Event()
        release_first_snapshot = threading.Event()
        second_save_entered = threading.Event()
        persisted = {}
        failures = []

        def controlled_save():
            snapshot = dict(manager.variables)
            if threading.current_thread().name == "first-mod-writer":
                first_snapshot_ready.set()
                if not release_first_snapshot.wait(1.0):
                    raise RuntimeError("first writer was not released")
            else:
                second_save_entered.set()
            persisted.clear()
            persisted.update(snapshot)

        def write(key, value):
            try:
                manager.set_value(key, value)
            except Exception as exc:
                failures.append(exc)

        manager._save_all = controlled_save
        first = threading.Thread(
            target=write, args=("first", "11"), name="first-mod-writer")
        second = threading.Thread(
            target=write, args=("second", "22"), name="second-mod-writer")
        first.start()
        self.assertTrue(first_snapshot_ready.wait(1.0))
        second.start()
        self.assertFalse(second_save_entered.wait(0.1))
        release_first_snapshot.set()
        first.join(1.0)
        second.join(1.0)

        self.assertFalse(first.is_alive())
        self.assertFalse(second.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual(manager.variables, {"first": 11, "second": 22})
        self.assertEqual(persisted, {"first": 11, "second": 22})

    def test_failed_mod_parameter_write_rolls_back_without_notification(self):
        parameter = MOD_PARAMS.Parameter("value", int, 1, "Value")
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.params = [parameter]
        manager.params_map = {parameter.key: parameter}
        manager.variables = {parameter.key: 1}
        manager._variables_lock = threading.RLock()
        manager.changes_gcode_present = True
        callbacks = []
        manager.reactor = type("Reactor", (), {
            "register_callback": callbacks.append})()
        manager._save_all = mock.Mock(side_effect=RuntimeError("write failed"))

        with self.assertRaisesRegex(RuntimeError, "write failed"):
            manager.set_value("value", "2")

        self.assertEqual(manager.variables, {"value": 1})
        self.assertEqual(callbacks, [])

    def test_mod_declaration_rejects_ui_inversion_for_non_boolean(self):
        declaration = {
            "parameters": [
                {"key": "count", "type": "int", "default": 0,
                 "label": "Count", "ui": {"inverted": False}},
            ]
        }
        with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".json") as declaration_file:
            json.dump(declaration, declaration_file)
            declaration_file.flush()
            manager = MOD_PARAMS.ModParamManagement.__new__(
                MOD_PARAMS.ModParamManagement)
            manager.declaration = declaration_file.name
            manager.printer = type("Printer", (), {
                "command_error": staticmethod(RuntimeError)})()

            with self.assertRaisesRegex(ValueError, "not boolean"):
                manager._load_declaration()

    def test_ui_inversion_does_not_affect_mod_parameter_storage(self):
        parameter = MOD_PARAMS.Parameter(
            key="disable_priming", type=bool, default=False,
            label="Nozzle priming", options=["YES", "NO"],
            ui_inverted=True)
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.params_map = {parameter.key: parameter}
        manager.variables = {parameter.key: False}
        saved = []
        manager._save_all = lambda: saved.append(dict(manager.variables))
        manager.changes_gcode_present = False
        manager.reactor = Reactor()
        manager.printer = type("Printer", (), {
            "send_event": staticmethod(lambda _name: None)})()

        result = manager.set_value(parameter.key, "1")

        self.assertEqual(result, 1)
        self.assertTrue(manager.variables[parameter.key])
        self.assertEqual(saved, [{parameter.key: True}])
        self.assertFalse(manager._load_param(parameter, "0"))
        self.assertTrue(manager._load_param(parameter, "1"))
        self.assertEqual(manager._transform(parameter, False), 0)
        self.assertEqual(manager._transform(parameter, True), 1)
        self.assertEqual(manager._format_label(parameter, False),
                         "Nozzle priming: YES")
        self.assertEqual(manager._format_label(parameter, True),
                         "Nozzle priming: NO")

    def test_mod_params_public_setter_preserves_types_and_notifies(self):
        Display = enum.Enum("Display", {"FEATHER": 1, "GUPPY": 3})
        parameter = MOD_PARAMS.Parameter(
            key="display", type=Display, default=1, label="Display")
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.params_map = {"display": parameter}
        manager.variables = {"display": 1}
        saved = []
        notified = []
        manager._save_all = lambda: saved.append(dict(manager.variables))
        manager.changes_gcode_present = True
        manager.reactor = Reactor()
        manager.printer = type("Printer", (), {
            "send_event": staticmethod(lambda _name: None)})()
        manager._notify_changed = lambda param: notified.append(param.key)

        result = manager.set_value("display", "GUPPY")

        self.assertEqual(result, "GUPPY")
        self.assertEqual(manager.variables["display"], 3)
        self.assertEqual(saved, [{"display": 3}])
        self.assertEqual(notified, ["display"])

    def test_mod_params_emits_post_commit_event_before_optional_change_gcode(self):
        parameter = MOD_PARAMS.Parameter("value", int, 1, "Value")
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.params = [parameter]
        manager.params_map = {parameter.key: parameter}
        manager.variables = {parameter.key: 1}
        manager._variables_lock = threading.RLock()
        manager.changes_gcode_present = True
        manager.reactor = Reactor()
        order = []
        manager._save_all = lambda: order.append("persisted")
        manager.printer = type("Printer", (), {
            "send_event": lambda _self, name: order.append(name)})()
        manager._notify_changed = lambda _param: order.append("changes_gcode")

        manager.set_value("value", "2")
        manager.set_value("value", "2")

        self.assertEqual(order, [
            "persisted", "mod_params:changed", "changes_gcode"])

    def test_reload_emits_once_only_for_effective_snapshot_change(self):
        manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        manager.variables = {"value": 1}
        manager.reactor = DeferredReactor()
        events = []
        manager.printer = type("Printer", (), {
            "send_event": lambda _self, name: events.append(name)})()
        manager._reload = lambda: setattr(manager, "variables", {"value": 2})

        manager.cmd_RELOAD_MOD_PARAMS(None)
        self.assertEqual(events, [])
        manager.reactor.run_until(manager.reactor.now)
        self.assertEqual(events, ["mod_params:changed"])

        manager.cmd_RELOAD_MOD_PARAMS(None)
        manager.reactor.run_until(manager.reactor.now)
        self.assertEqual(events, ["mod_params:changed"])

        manager._reload = mock.Mock(side_effect=RuntimeError("reload failed"))
        with self.assertRaisesRegex(RuntimeError, "reload failed"):
            manager.cmd_RELOAD_MOD_PARAMS(None)
        manager.reactor.run_until(manager.reactor.now)
        self.assertEqual(events, ["mod_params:changed"])

    def test_screws_output_parser(self):
        parse = FEATHER.FeatherScreen.parse_screw_result
        self.assertEqual(parse("rear right : x=1, y=2, z=0.1 : adjust CCW 00:13"),
                         {"name": "rear right", "direction": "CCW", "turns": "00:13"})
        self.assertEqual(parse("front left (base) : x=1, y=2, z=0"),
                         {"name": "front left", "direction": "BASE", "turns": "-"})


def touch_warning_layer():
    from ff5m_ui import dialogs as dialog_ui
    from ui import ScreenLayer
    return ScreenLayer(dialog_ui.touch_unavailable_page(), retain_background=True, backdrop=True)


class RendererStateTest(unittest.TestCase):
    def test_touch_warning_fits_body_and_invalidates_cached_footer(self):
        renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(renderer).batches

        def ready():
            commands = renderer.begin_page("Ready")
            commands += renderer.button(
                "ready.confirm", 220, 300, 360, 100, "CONTINUE")
            renderer.send(commands)
        shown = [ready]
        root = page_screen(renderer, lambda: shown[0]())
        renderer.footer(
            "NOZZLE 21/220C | BED 24/60C", "192.168.2.4 | IDLE")
        root.paint()

        warning_layer = touch_warning_layer()
        root.open(warning_layer)

        frame = RenderFrame(batches[-1], renderer)
        title = frame.text("TOUCH INPUT UNAVAILABLE")
        body = frame.text("THE TOUCH DEVICE IS NOT AVAILABLE. WAITING FOR AUTOMATIC RECONNECTION.")
        self.assertIn(renderer.modal_scrim(), batches[-1])
        self.assertEqual(body.font, "JetBrainsMono 12pt")
        self.assertTrue(body.wrap)
        self.assertGreaterEqual(body.y - body.max_height // 2 - title.y, 30)
        panel = next(shape.bounds for shape in reversed(frame.shapes) if shape.kind == "stroke")
        bottom_padding = panel.bottom - body.y - (body.max_height + 1) // 2
        self.assertGreaterEqual(bottom_padding, 20)
        self.assertLessEqual(bottom_padding, 34)

        # The warning covers the footer: updates wait for the next page.
        drawn = len(batches)
        renderer.freeze_output()
        renderer.footer(
            "NOZZLE 22/220C | BED 24/60C", "192.168.2.4 | PRINTING")
        self.assertEqual(len(batches), drawn)
        renderer.thaw_output()
        root.close(warning_layer)
        restored = "\n".join(batches[-1])
        footer_clear = renderer.fill(
            0, UI.FOOTER_Y - 2, UI.SCREEN_WIDTH,
            UI.SCREEN_HEIGHT - (UI.FOOTER_Y - 2),
            UI.ThemeColor.BACKGROUND)
        self.assertIn(footer_clear, restored)
        self.assertIn("192.168.2.4 | PRINTING", restored)

    def test_touch_warning_requires_an_interactive_surface(self):
        renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(renderer).batches

        self.assertFalse(renderer.touch_warning_allowed)

        renderer.set_header_action("emergency.stop", "STOP")
        commands = renderer.begin_page("Ready")
        commands += renderer.button(
            "ready.confirm", 220, 300, 360, 100, "CONTINUE")
        renderer.send(commands)
        self.assertTrue(renderer.touch_warning_allowed)

        page_screen(renderer, lambda: renderer.send(commands)).open(touch_warning_layer())

        self.assertIn("TOUCH INPUT UNAVAILABLE", "\n".join(batches[-1]))
        # The header action stays dimmed under the warning: nothing on it takes input.
        self.assertNotIn("STOP", "\n".join(batches[-1]).split(renderer.modal_scrim())[1])
        self.assertEqual(renderer.shown_actions(), {"global.wake"})
        self.assertFalse(renderer.touch_warning_allowed)

    def test_layout_primitives_compose_sections_metrics_and_grids(self):
        renderer = FEATHER.FeatherRenderer()

        commands = renderer.section_panel("Position", 10, 60, 200, 300)
        commands += renderer.metric_row(
            25, 120, 150, "X", "110.0", "mm")
        commands += renderer.dot_grid(30, 150, 100, 50, columns=3, rows=2)
        commands += renderer.corner_marks(20, 90, 160, 120)
        commands += renderer.joystick_knob(100, 220, "xy")
        commands += renderer.joystick_knob(140, 220, "z")
        drawing = "\n".join(commands)

        self.assertIn("POSITION", drawing)
        self.assertIn('"110.0"', drawing)
        self.assertIn('"mm"', drawing)
        self.assertIn("-p 30 150 -s 1 1", drawing)
        self.assertIn("-p 130 200 -s 1 1", drawing)
        self.assertIn("-p 20 90 -s 12 1", drawing)
        self.assertIn("-p 88 208 -s 25 25", drawing)
        self.assertIn("-p 128 208 -s 25 25", drawing)
        self.assertIn("-p 94 220 -s 13 1", drawing)
        self.assertIn("-p 134 217 -s 13 1", drawing)
        self.assertIn(
            "-p 95 250",
            renderer.text(100, 250, "-Y", font="JetBrainsMono 8pt",
                          h_align="center"))

    def test_dialog_composes_panel_text_and_modal_buttons(self):
        renderer = FEATHER.FeatherRenderer()

        commands = renderer.dialog(
            "Caution", ("FIRST LINE", "SECOND LINE"),
            (("dialog.close", "CLOSE", "enabled"),
             ("dialog.apply", "APPLY", "warning")),
            x=25, y=75, width=430, height=285)
        drawing = "\n".join(commands)

        self.assertEqual(
            commands[0], "--batch clear-hitboxes --layer base")
        self.assertIn("--batch fill -p 135 97 -s 530 285", drawing)
        self.assertIn("--batch stroke -p 135 97 -s 530 285", drawing)
        self.assertIn("CAUTION", drawing)
        self.assertIn("FIRST LINE", drawing)
        self.assertIn("--id 0:dialog.close", drawing)
        self.assertIn("--id 0:dialog.apply", drawing)
        self.assertEqual(
            set(renderer._buttons), {"dialog.close", "dialog.apply"})

    def test_dialog_actions_keep_separate_usable_touch_targets(self):
        renderer = FEATHER.FeatherRenderer()
        cases = (
            (("ok", "OK", "enabled"),),
            (("back", "BACK", "enabled"), ("restart", "FIRMWARE RESTART", "danger")),
            (("one", "ONE", "enabled"), ("two", "TWO", "enabled")),
        )
        for actions in cases:
            with self.subTest(actions=actions):
                renderer.dialog("Notice", (), actions, x=25, y=75, width=300, height=220)
                targets = {box.action: box for box in shown_hitboxes(renderer)}
                boxes = [targets[action] for action, _, _ in actions]
                for box in boxes:
                    self.assertGreaterEqual(min(box.width, box.height), 44)
                for left, right in zip(boxes, boxes[1:]):
                    self.assertLessEqual(left.x + left.width, right.x)

    def test_title_only_dialog_moves_title_and_preserves_multiline_heading(self):
        renderer = FEATHER.FeatherRenderer()
        buttons = (("ok", "OK", "enabled"),)
        bounds = dict(x=90, y=130, width=620, height=180)

        single = RenderFrame(renderer.dialog(
            "Print cancelled", (), buttons, **bounds), renderer)
        ordinary = RenderFrame(renderer.dialog(
            "Print cancelled", ("Reason: filament runout",),
            buttons, **bounds), renderer)
        self.assertGreater(single.text("PRINT CANCELLED").y,
                           ordinary.text("PRINT CANCELLED").y)

        multiline = RenderFrame(renderer.dialog(
            "Print\ncancelled\nby user", (), buttons, **bounds), renderer)
        title_lines = [multiline.text(value)
                       for value in ("PRINT", "CANCELLED", "BY USER")]
        self.assertLess(title_lines[0].y, title_lines[1].y)
        self.assertLess(title_lines[1].y, title_lines[2].y)
        self.assertLess(title_lines[2].y + 16,
                        multiline.button("ok").bounds.y)

    def test_printer_message_uses_shared_compact_dialog(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.renderer = FEATHER.FeatherRenderer()
        rendering = RenderCapture(screen.renderer)
        blank_page(screen)
        screen._handle_gcode_output("\n".join((
            "// action:prompt_begin Printer command",
            "// action:prompt_text First instruction.",
            "// action:prompt_text Second instruction.",
            "// action:prompt_footer_button OK",
            "// action:prompt_show")))

        frame = rendering.latest
        self.assertTrue(frame.has_text("First instruction."))
        self.assertTrue(frame.has_text("Second instruction."))
        self.assertEqual(frame.button(prompt_wire(screen)).bounds.width, 144)
        self.assertLess(frame.button(prompt_wire(screen)).bounds.y, 370)
        self.assertTrue(any(
            shape.kind == "fill" and 480 <= shape.bounds.width < 700
            and shape.bounds.height < 365 for shape in frame.shapes))

    def test_replaced_prompt_rejects_old_button_event(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.renderer = FEATHER.FeatherRenderer()
        screen._clear_dialogs()
        screen.page = FEATHER.ScreenPage.IDLE_HOME
        screen._show_touch_unavailable = lambda: None
        paint_home(screen, lambda: screen.renderer.send(
            screen.renderer.begin_page("Home")))
        screen._run_script = mock.Mock()
        screen._start_action_prompt("Old")
        screen._append_action_prompt_button("CONFIRM|OLD_COMMAND")
        screen._show_action_prompt()
        old_wire = prompt_wire(screen)
        old_action = screen.renderer._wire_action(old_wire)

        screen._start_action_prompt("New")
        screen._append_action_prompt_button("CONFIRM|NEW_COMMAND")
        self.assertEqual(screen.renderer.decode_action(old_action), old_wire)
        press(screen, old_wire)
        screen._run_script.assert_called_once_with("OLD_COMMAND")
        screen._run_script.reset_mock()

        screen._show_action_prompt()
        self.assertIsNone(screen.renderer.decode_action(old_action))
        self.assertIsNone(screen._current_dialog_instance().resolve_action(old_wire))
        press(screen, screen.renderer.decode_action(screen.renderer._wire_action(prompt_wire(screen))))
        screen._run_script.assert_called_once_with("NEW_COMMAND")

    def test_a_prompt_button_without_a_command_runs_nothing(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.renderer = FEATHER.FeatherRenderer()
        blank_page(screen)
        screen._run_script = mock.Mock()
        screen._start_action_prompt("Empty")
        screen._append_action_prompt_button("")
        screen._show_action_prompt()

        press(screen, prompt_wire(screen))

        screen._run_script.assert_not_called()

    def test_rejected_prompt_frame_keeps_old_commands_until_admitted(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.renderer = FEATHER.FeatherRenderer()
        screen.page = FEATHER.ScreenPage.IDLE_HOME
        screen._show_touch_unavailable = lambda: None
        paint_home(screen, lambda: screen.renderer.send(
            screen.renderer.begin_page("Home")))
        screen._run_script = mock.Mock()
        screen._start_action_prompt("Old")
        screen._append_action_prompt_button("CONFIRM|OLD_COMMAND")
        screen._show_action_prompt()
        old_tap = screen.renderer._wire_action(prompt_wire(screen))
        with refused_render(screen.renderer):
            screen._start_action_prompt("New")
            screen._append_action_prompt_button("CONFIRM|NEW_COMMAND")
            screen._show_action_prompt()
            press(screen, screen.renderer.decode_action(old_tap))
            screen._run_script.assert_called_once_with("OLD_COMMAND")
            screen._run_script.reset_mock()

        screen._screen_root.paint()
        self.assertIsNone(screen.renderer.decode_action(old_tap))
        press(screen, prompt_wire(screen))
        screen._run_script.assert_called_once_with("NEW_COMMAND")

    def test_prompt_end_can_close_visible_instance_while_next_prompt_is_built(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.renderer = FEATHER.FeatherRenderer()
        screen.page = FEATHER.ScreenPage.IDLE_HOME
        paint_home(screen, lambda: screen.renderer.send(
            screen.renderer.begin_page("Home")))
        screen._start_action_prompt("Old")
        screen._show_action_prompt()
        screen._start_action_prompt("New draft")

        screen._handle_action_prompt_response("action:prompt_end Old")

        self.assertIsNone(screen._current_dialog())
        self.assertEqual(screen._prompt_draft["title"], "New draft")
        screen._show_action_prompt()
        self.assertEqual(screen._find_dialog(FEATHER.ScreenDialog.ACTION_PROMPT).content["title"], "New draft")

    def test_suppressed_prompt_keeps_visible_error_and_cancel_controls_live(self):
        for dialog, page, frozen in (
                (FEATHER.ScreenDialog.ERROR, FEATHER.ScreenPage.IDLE_HOME, True),
                (None, FEATHER.ScreenPage.OPERATION_CANCEL, False)):
            with self.subTest(dialog=dialog, page=page):
                screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
                screen.renderer = FEATHER.FeatherRenderer()
                screen.renderer.send(screen.renderer.begin_page("Current"))
                blank_page(screen, page)
                if dialog is not None:
                    screen._show_error("Configuration failed", "error", "restart")
                action = ("error.restart" if frozen
                          else "operation.cancel.confirm")
                old_action = screen.renderer._wire_action(action)
                screen.renderer._output_frozen = frozen

                screen._start_action_prompt("Late prompt")
                screen._show_action_prompt()

                self.assertEqual(screen.renderer.decode_action(old_action), action)

    def test_message_restores_prompt_and_replacement_repaints_page(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.renderer = FEATHER.FeatherRenderer()
        screen.page = FEATHER.ScreenPage.IDLE_HOME
        screen._clear_dialogs()
        screen._show_touch_unavailable = lambda: None
        paint_home(screen, lambda: screen.renderer.send(
            screen.renderer.begin_page("Home")))
        screen._start_action_prompt("Waiting")
        screen._append_action_prompt_button("CANCEL|CANCEL_COMMAND")
        screen._show_action_prompt()
        prompt_generation = screen.renderer.generation

        screen._show_message("Long message " * 12, screen.page)
        self.assertEqual([layer.kind for layer in screen._ensure_screen_root().layers], [FEATHER.ScreenDialog.ACTION_PROMPT,
                                          FEATHER.ScreenDialog.MESSAGE])
        first_message_generation = screen.renderer.generation
        self.assertGreater(first_message_generation, prompt_generation)
        screen._show_message("Short", screen.page)
        self.assertGreater(screen.renderer.generation, first_message_generation)

        screen._close_dialog(FEATHER.ScreenDialog.MESSAGE)
        self.assertEqual(screen._current_dialog(),
                         FEATHER.ScreenDialog.ACTION_PROMPT)
        self.assertIn(prompt_wire(screen), screen.renderer.shown_actions())

        screen._show_message("Notice", screen.page)
        screen._handle_action_prompt_response(
            "action:prompt_end Waiting")
        self.assertEqual([layer.kind for layer in screen._ensure_screen_root().layers], [FEATHER.ScreenDialog.MESSAGE])
        screen._handle_action_prompt_response(
            "action:prompt_end Different prompt")
        self.assertEqual([layer.kind for layer in screen._ensure_screen_root().layers], [FEATHER.ScreenDialog.MESSAGE])

        screen._start_action_prompt("New owner")
        screen._append_action_prompt_button("OK|NEW_COMMAND")
        screen._show_action_prompt()
        screen._handle_action_prompt_response(
            "action:prompt_end Previous timelapse")
        self.assertEqual(screen._find_dialog(FEATHER.ScreenDialog.ACTION_PROMPT).content["title"], "New owner")
        self.assertEqual(screen._current_dialog(),
                         FEATHER.ScreenDialog.ACTION_PROMPT)

    def test_print_preparation_keeps_confirmed_cancel(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.reactor = mock.Mock()
        screen.reactor.monotonic.return_value = 10.0
        screen.print_stats = mock.Mock()
        screen.print_stats.get_status.return_value = {"state": "paused"}
        screen.page = FEATHER.ScreenPage.PRINTING
        guard = mock.Mock()
        guard.get_status.return_value = {"waiting": False, "sd_held": True}
        screen.timelapse_state = make_timelapse_state(guard=guard)
        screen._run_script = mock.Mock()
        screen._show_message = mock.Mock()
        screen._toast = mock.Mock()
        screen._operation_context_status = lambda eventtime=None: {
            "contexts": ()}
        screen._handle_print_action("print.resume")
        screen._run_script.assert_not_called()
        screen._toast.assert_called_once()
        screen._handle_print_action("print.cancel")
        screen._show_message.assert_called_once()
        actions = screen._show_message.call_args.kwargs["actions"]
        self.assertEqual(actions[0][0], dialog_ui.CANCEL_HELD_PRINT)

        screen.print_state = FEATHER.PrintState.PAUSED
        screen.renderer = FEATHER.FeatherRenderer()
        blank_page(screen, FEATHER.ScreenPage.PAUSED)
        screen._show_dialog(FEATHER.ScreenDialog.MESSAGE, content={
            "message": "", "title": None, "actions": actions})
        screen.last_action_time = 0.0
        screen.pending_action = None
        screen.cancel_requested = False
        screen._blocking_operation_active = lambda: False
        screen._close_dialog = mock.Mock()
        screen._show_page = mock.Mock()
        screen._dispatch_action("timelapse.wait.cancel")
        screen._run_script.assert_called_with(
            "CANCEL_PRINT", show_notice=False)
        self.assertEqual(screen.pending_action, "print.cancel.confirm")
        self.assertTrue(screen.cancel_requested)

    def test_timelapse_wait_has_only_cancel_choices_and_emergency_abort(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.renderer = FEATHER.FeatherRenderer()
        screen.reactor = mock.Mock()
        screen.reactor.monotonic.return_value = 10.0
        screen.print_state = FEATHER.PrintState.PAUSED
        screen.busy_phase = 0
        guard = mock.Mock()
        guard.get_status.return_value = {"waiting": True, "sd_held": True}
        screen.timelapse_state = make_timelapse_state(guard=guard)
        screen.page = FEATHER.ScreenPage.TIMELAPSE_WAIT
        screen._apply_safety_visibility()

        screen._render_timelapse_wait()
        self.assertEqual(set(screen.renderer._buttons), {
            "print.cancel", "timelapse.wait.cancel_render", "global.abort"})

        screen._run_immediate_command = mock.Mock()
        screen._handle_touch_action("global.abort")
        screen._run_immediate_command.assert_called_once_with("M112")

    def test_timelapse_prompt_is_suppressed_and_page_owns_choices(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.renderer = FEATHER.FeatherRenderer()
        screen.page = FEATHER.ScreenPage.TIMELAPSE_WAIT
        screen._timelapse_phase = lambda: FEATHER.TimelapsePhase.WAITING
        screen._sync_timelapse_wait_page = mock.Mock()
        screen._handle_gcode_output("\n".join((
            "// action:prompt_begin Previous timelapse",
            "// action:prompt_text Waiting for the previous timelapse",
            "// action:prompt_footer_button WAIT|_TIMELAPSE_START_WAIT_CHOICE|primary",
            "// action:prompt_footer_button CANCEL PRINT|_TIMELAPSE_START_CANCEL|error",
            "// action:prompt_footer_button CANCEL TIMELAPSE|_TIMELAPSE_START_CONTINUE|warning",
            "// action:prompt_show")))
        self.assertIsNone(screen._find_dialog(FEATHER.ScreenDialog.ACTION_PROMPT))
        self.assertIsNone(screen._prompt_draft)
        screen._sync_timelapse_wait_page.assert_called_once()
        self.assertTrue(screen._action_allowed(screen.page, "print.cancel"))
        self.assertTrue(screen._action_allowed(screen.page, "timelapse.wait.cancel_render"))

    def test_timelapse_page_cancel_keeps_wait_page_until_file_is_closed(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.reactor = Reactor(now=10.0)
        screen.print_state = FEATHER.PrintState.PAUSED
        screen.page = FEATHER.ScreenPage.TIMELAPSE_WAIT
        screen.print_stats = StatusObject({"state": "paused"})
        screen._timelapse_phase = lambda: FEATHER.TimelapsePhase.WAITING
        screen._operation_context_status = lambda eventtime=None: {"contexts": ()}
        screen.last_action_time = 0.0
        screen.pending_action = None
        screen._reconcile_print_action = lambda: None
        screen._show_page = mock.Mock(side_effect=lambda page: setattr(screen, "page", page))
        screen._show_print_result = mock.Mock()
        screen._run_script = mock.Mock()
        screen._dispatch_action("print.cancel")
        self.assertEqual(screen.pending_action, "print.cancel.confirm")
        screen._run_script.assert_called_once_with("CANCEL_PRINT", show_notice=False)
        screen._timelapse_phase = lambda: FEATHER.TimelapsePhase.HELD
        screen._sync_timelapse_wait_page()
        self.assertEqual(screen.page, FEATHER.ScreenPage.TIMELAPSE_WAIT)
        screen._reconcile_pending_action(11.0, "cancelled", False)
        self.assertEqual(screen.page, FEATHER.ScreenPage.IDLE_HOME)
        self.assertIsNone(screen.pending_action)
        screen._show_print_result.assert_called_once()

    def test_timelapse_wait_page_ends_when_preparation_begins(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.page = FEATHER.ScreenPage.PAUSED
        screen.reactor = mock.Mock()
        screen.reactor.monotonic.return_value = 10.0
        screen.print_stats = mock.Mock()
        screen.print_stats.get_status.return_value = {"state": "paused"}
        guard = mock.Mock()
        guard.get_status.return_value = {"waiting": True, "sd_held": True}
        screen.timelapse_state = make_timelapse_state(guard=guard)
        screen._show_page = mock.Mock(side_effect=lambda page: setattr(
            screen, "page", page))

        screen._sync_timelapse_wait_page()
        self.assertEqual(screen.page, FEATHER.ScreenPage.TIMELAPSE_WAIT)
        guard.get_status.return_value = {"waiting": False, "sd_held": True}
        screen._sync_timelapse_wait_page()
        self.assertEqual(screen.page, FEATHER.ScreenPage.PRINTING)

    def test_wait_cancel_confirmation_survives_auto_continue(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.reactor = mock.Mock()
        screen.reactor.monotonic.return_value = 10.0
        screen.print_state = FEATHER.PrintState.PAUSED
        screen.print_stats = mock.Mock()
        screen.print_stats.get_status.return_value = {"state": "paused"}
        screen.renderer = FEATHER.FeatherRenderer()
        blank_page(screen, FEATHER.ScreenPage.TIMELAPSE_WAIT)
        screen._show_dialog(FEATHER.ScreenDialog.MESSAGE, content={
            "message": "", "title": None,
            "actions": ((dialog_ui.CANCEL_HELD_PRINT, "CANCEL PRINT", "danger"),)})
        screen.last_action_time = 0.0
        screen.pending_action = None
        screen._blocking_operation_active = lambda: False
        screen._close_dialog = mock.Mock()
        screen._open_operation_cancel = mock.Mock()
        screen._handle_operation_cancel_action = mock.Mock()
        screen._run_script = mock.Mock()
        screen._operation_context_status = lambda eventtime=None: {
            "contexts": ("print",), "cancel_available": True}
        guard = mock.Mock()
        guard.get_status.return_value = {"waiting": False, "sd_held": False}
        screen.timelapse_state = make_timelapse_state(guard=guard)

        screen._dispatch_action("timelapse.wait.cancel")
        screen._open_operation_cancel.assert_called_once()
        screen._handle_operation_cancel_action.assert_called_once_with(
            "operation.cancel.confirm")
        screen._run_script.assert_not_called()

    def test_cancel_during_timelapse_release_returns_to_print_page(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.reactor = mock.Mock()
        screen.reactor.monotonic.return_value = 10.0
        screen.print_stats = mock.Mock()
        screen.print_stats.get_status.return_value = {"state": "paused"}
        screen.page = FEATHER.ScreenPage.PRINTING
        guard = mock.Mock()
        guard.get_status.return_value = {"waiting": False, "sd_held": True}
        screen.timelapse_state = make_timelapse_state(guard=guard)
        screen._operation_context_status = lambda eventtime=None: {
            "contexts": ("print",), "cancel_available": False}
        screen._open_operation_cancel = mock.Mock()
        screen._show_message = mock.Mock()

        screen._handle_print_action("print.cancel")
        screen._open_operation_cancel.assert_called_once()
        self.assertEqual(screen._open_operation_cancel.call_args.args[0],
                         FEATHER.ScreenPage.PRINTING)
        screen._show_message.assert_not_called()

        screen._operation_context_status = lambda eventtime=None: {
            "contexts": ()}
        screen._handle_print_action("print.cancel")
        self.assertEqual(screen._show_message.call_args.args[:2], (
            "Cancel this print during preparation?",
            FEATHER.ScreenPage.PRINTING))

    def test_printer_message_keeps_text_pagination(self):
        screen = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        screen.renderer = FEATHER.FeatherRenderer()
        rendering = RenderCapture(screen.renderer)
        blank_page(screen)
        screen._handle_gcode_output("\n".join(
            ["// action:prompt_begin Long message"]
            + ["// action:prompt_text Instruction %d" % index for index in range(10)]
            + ["// action:prompt_footer_button OK", "// action:prompt_show"]))

        self.assertTrue(rendering.latest.has_action(dialog_ui.NEXT_PAGE.wire_id))
        self.assertFalse(rendering.latest.has_text("Instruction 9"))

        press(screen, dialog_ui.NEXT_PAGE.wire_id)
        self.assertTrue(rendering.latest.has_text("Instruction 9"))

    def test_dialog_expands_for_five_lines_and_a_button(self):
        renderer = FEATHER.FeatherRenderer()
        lines = tuple("LINE %d" % index for index in range(1, 6))

        drawing = "\n".join(renderer.dialog(
            "Full dialog", lines, (("continue", "CONTINUE", "enabled"),),
            x=160, y=130, width=480, height=220))

        self.assertIn("--batch fill -p 135 85 -s 530 310", drawing)
        self.assertIn("-p 400 280", drawing)
        self.assertEqual(renderer._buttons["continue"].y, 321)
        self.assertEqual(dialog_vertical_bounds(350, 220, 5, True),
                         (112, 310))

    def test_dialog_allows_a_wider_button_for_a_long_label(self):
        renderer = FEATHER.FeatherRenderer()

        renderer.dialog("Restart", (),
                        (("save", "SAVE SETTINGS AND RESTART", "warning"),),
                        x=160, y=130, width=480, height=220)

        button = renderer._buttons["save"]
        self.assertGreater(button.width, 240)
        self.assertLessEqual(button.width, 508 - 48)
        self.assertLessEqual(abs(button.x + button.width // 2 - 400), 1)
        self.assertGreaterEqual(
            button.width - 2 * renderer.BUTTON_TEXT_PADDING,
            renderer.text_width(button.label, DIALOG_BUTTON_FONT))

    def test_dialog_without_actions_shows_all_six_lines(self):
        renderer = FEATHER.FeatherRenderer()
        lines = tuple("LINE %d" % index for index in range(1, 7))

        drawing = "\n".join(renderer.dialog(
            "Notice", lines, (), x=80, y=85, width=640, height=325,
            page_actions=("notice.prev", "notice.next")))

        for index in range(1, 7):
            self.assertIn("LINE %d" % index, drawing)
        self.assertNotIn("notice.next", renderer._buttons)

    def test_long_hint_can_truncate_and_dialog_preserves_its_content(self):
        renderer = FEATHER.FeatherRenderer()
        long_text = "X" * 120

        hint = RenderFrame(renderer.hint_box(long_text, 400, 397, max_width=740), renderer)
        text = hint.text(long_text)
        self.assertTrue(text.truncate)
        self.assertLessEqual(text.max_width, 740)

        dialog = RenderFrame(renderer.dialog(
            "Notice", (long_text,), (), x=80, y=90, width=640, height=240), renderer)
        self.assertEqual("".join(text.value for text in dialog.texts
                                 if text.value.startswith("X")), long_text)

    def test_text_bounds_are_delegated_to_typer(self):
        renderer = FEATHER.FeatherRenderer()
        wrapped = renderer.text(
            400, 160, "one two three", max_width=584, max_height=66,
            wrap=True, truncate=True)
        truncated = renderer.text(
            400, 160, "one two three", max_width=584, truncate=True)

        self.assertIn(
            "--max-width 584 --max-height 66 --wrap --truncate", wrapped)
        self.assertIn("--max-width 584 --truncate", truncated)

    def test_the_startup_screen_pulses_by_a_state_write(self):
        renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(renderer).batches
        page = state_ui.startup_page()

        root = state_screen(renderer, page, state_ui.startup_values("INITIALIZING KLIPPER", "STARTING", 0))
        first = "\n".join(batches[-1])
        self.assertIn("-p 392 232 -s 17 1", first)
        self.assertIn("--batch clear-hitboxes", first)
        self.assertEqual(renderer.shown_actions(), {"global.wake"})

        for phase, row in ((1, "-p 388 232 -s 25 1"), (2, "-p 384 232 -s 33 1")):
            page.state.update(state_ui.startup_values("INITIALIZING KLIPPER", "STARTING", phase))
            root.paint()
            pulse = "\n".join(batches[-1])
            self.assertIn(row, pulse)
            self.assertNotIn("--batch clear-hitboxes", pulse)
            self.assertNotIn("-p 0 0 -s 800 480", pulse)

    def test_restart_startup_modal_cancels_late_toggle_animation_frames(self):
        renderer = FEATHER.FeatherRenderer()
        callbacks = []
        batches = RenderCapture(renderer).batches
        renderer.send(renderer.toggle("mod.item.0", 624, 101, 76, 38, False))
        renderer.animate_toggle(
            "mod.item.0", True,
            lambda callback, delay: callbacks.append((delay, callback)))

        page_generation = renderer.generation
        state_screen(renderer, state_ui.startup_page(), state_ui.startup_values("INITIALIZING KLIPPER", "RESTARTING"))
        loader_batch_count = len(batches)
        for delay, callback in callbacks:
            callback(100.0 + delay)

        self.assertEqual(renderer.generation, page_generation + 1)
        self.assertEqual(len(batches), loader_batch_count)

    def test_local_dialog_preserves_existing_controls_and_hitboxes(self):
        renderer = FEATHER.FeatherRenderer()
        renderer.button("outside", 10, 10, 100, 40, "OUTSIDE")

        commands = renderer.dialog(
            "Caution", ("LOCAL OVERLAY",),
            (("dialog.ok", "OK", "enabled"),),
            x=30, y=96, width=420, height=266, modal=False)
        drawing = "\n".join(commands)

        self.assertNotIn("--batch clear-hitboxes", drawing)
        self.assertEqual(
            set(renderer._buttons), {"outside", "dialog.ok"})

    def test_bundled_themes_live_with_the_versioned_ui_package(self):
        expected = MODULE_PATH.parent / "ui" / "themes"
        self.assertEqual(
            pathlib.Path(UI.THEME_DIRECTORY).resolve(), expected.resolve())
        self.assertTrue(expected.is_dir())

    def test_bundled_themes_apply_base_colors_and_context_roles(self):
        renderer = FEATHER.FeatherRenderer()
        self.assertTrue(
            {"DEFAULT", "DARK", "DESERT", "AMBER"}.issubset(
                renderer.theme_names()))
        renderer.set_theme("SYNTH")
        synth_data = json.loads(
            pathlib.Path(UI.THEME_DIRECTORY, "synth.json").read_text(
                encoding="utf-8"))
        _name, _description, synth = UI.validate_theme_data(synth_data)

        page = "\n".join(renderer.begin_page("Themes"))
        self.assertIn(
            "-c %s" % synth.resolve(UI.ThemeColor.BACKGROUND), page)
        self.assertIn(
            "-c %s" % synth.resolve(UI.ThemeColor.PRIMARY), page)

        button = "\n".join(renderer.button(
            "test", 10, 70, 180, 44, "BUTTON"))
        self.assertIn(
            "--background %s" %
            synth.resolve(UI.ThemeRole.BUTTON_BACKGROUND), button)
        self.assertIn(
            "--border %s" % synth.resolve(UI.ThemeRole.BUTTON_BORDER),
            button)
        selected = "\n".join(renderer.button(
            "selected", 200, 70, 180, 44, "SELECTED",
            state="selected"))
        self.assertIn(
            "--border %s" %
            synth.resolve(UI.ThemeRole.BUTTON_SELECTED_BORDER), selected)

        bed = renderer.text(
            10, 10, "BED", UI.ThemeRole.TEMPERATURE_BED)
        self.assertIn(
            "-c %s" % synth.resolve(UI.ThemeRole.TEMPERATURE_BED), bed)


    def test_user_theme_directory_can_add_and_override_themes(self):
        with tempfile.TemporaryDirectory() as user_directory:
            custom = {
                "schema_version": 2,
                "name": "CUSTOM_BLUE",
                "description": "User supplied blue",
                "colors": dict(UI.FALLBACK_THEME, primary="123abc"),
            }
            override = {
                "schema_version": 2,
                "name": "SYNTH",
                "description": "User override",
                "colors": dict(UI.FALLBACK_THEME, primary="abcdef"),
            }
            pathlib.Path(user_directory, "custom.json").write_text(
                json.dumps(custom), encoding="utf-8")
            pathlib.Path(user_directory, "override.json").write_text(
                json.dumps(override), encoding="utf-8")
            pathlib.Path(user_directory, "invalid.json").write_text(
                '{"schema_version": 2, "name": "BROKEN"}', encoding="utf-8")

            with self.assertLogs(level="WARNING") as logs:
                renderer = FEATHER.FeatherRenderer(
                    theme_directories=(UI.THEME_DIRECTORY, user_directory))
            self.assertIn("CUSTOM_BLUE", renderer.theme_names())
            self.assertIn("invalid theme", "\n".join(logs.output))
            renderer.set_theme("CUSTOM_BLUE")
            self.assertEqual(renderer.color(UI.ThemeColor.PRIMARY), "123abc")
            renderer.set_theme("SYNTH")
            self.assertEqual(renderer.color(UI.ThemeColor.PRIMARY), "abcdef")
            self.assertEqual(renderer.theme_description("SYNTH"),
                             "User override")

    def test_python_renderer_matches_cpp_protocol_fixture(self):
        fixture = pathlib.Path(__file__).parent / "fixtures" / "feather_draw_protocol.txt"
        renderer = FEATHER.FeatherRenderer()
        colors = dict(UI.FALLBACK_THEME)
        colors[UI.ThemeColor.BACKGROUND.value] = "a0b1c2"
        renderer._palette = UI.resolve_theme(colors)
        commands = [
            renderer.clear_hitboxes("base"),
            "--batch clear -c 000000",
            renderer.fill(10, 20, 30, 40, UI.ThemeColor.BACKGROUND),
            renderer.stroke(11, 21, 31, 41, UI.ThemeColor.SECONDARY_DARK, 3),
            renderer.text(
                100, 120, 'file "one" \\ Привет', UI.ThemeColor.BRIGHT, "Roboto 12pt",
                "center", "middle"),
            renderer._hitbox("print.pause", 20, 315, 175, 100),
            "--batch flush",
            "--end",
        ]
        self.assertEqual(fixture.read_text(encoding="utf-8"),
                         "\n".join(commands) + "\n")

    def test_selected_and_danger_buttons_remain_clickable(self):
        renderer = FEATHER.FeatherRenderer()
        for state in ("enabled", "selected", "danger"):
            commands = renderer.button("tap", 0, 0, 10, 10, "A", state=state)
            self.assertTrue(any("--id " in command for command in commands), state)

    def test_plain_button_uses_one_composite_cpp_command(self):
        renderer = FEATHER.FeatherRenderer()
        renderer.begin_page("Home")
        commands = renderer.button("nav.files", 25, 90, 365, 125,
                                   "[PRINT FILES]", font="JetBrainsMono 16pt")
        self.assertEqual(len(commands), 1)
        self.assertIn("--batch button", commands[0])
        self.assertIn("--id 1:nav.files", commands[0])

    def test_action_hitbox_is_registered_for_runtime_introspection(self):
        renderer = FEATHER.FeatherRenderer()
        renderer.begin_page("Home")

        command = renderer.action_hitbox("nav.move", 10, 20, 30, 40)

        self.assertIn("--id 1:nav.move", command)
        self.assertEqual(next((region.x, region.y, region.width, region.height, region.continuous)
                              for region in renderer.hitboxes if region.action == "nav.move"),
                         (10, 20, 30, 40, False))

    def test_composite_button_protects_leading_minus_from_argparse(self):
        renderer = FEATHER.FeatherRenderer()
        renderer.begin_page("Heat")
        commands = renderer.button("heat.minus", 20, 80, 100, 50, "-5")
        self.assertIn('-t " -5"', commands[0])
        self.assertIn("--id 1:heat.minus", commands[0])

    def test_row_button_keeps_independent_text_layout(self):
        renderer = FEATHER.FeatherRenderer()
        renderer.begin_page("Calibration")
        commands = renderer.button(
            "cal.screws", 30, 185, 740, 90, "BED SCREWS",
            subtitle="LEVEL BED USING ADJUSTMENT SCREWS", layout="row")
        self.assertGreater(len(commands), 1)
        self.assertFalse(any("--batch button" in command for command in commands))

        compact = renderer.button(
            "filament.unload", 320, 164, 460, 76, "02  UNLOAD",
            subtitle="RETRACT FILAMENT", layout="row")
        drawing = "\n".join(compact)
        self.assertIn("-p 535 202", drawing)
        self.assertIn("--max-width 187 --truncate", drawing)

    def test_center_button_omits_empty_subtitle_and_renders_lines_without_python_repr(self):
        renderer = FEATHER.FeatherRenderer()
        empty = renderer.button(
            "empty", 0, 0, 240, 80, "LABEL", subtitle=())
        self.assertEqual(len(empty), 1)
        self.assertIn("--batch button", empty[0])

        lines = renderer.button(
            "lines", 0, 0, 240, 100, "LABEL",
            subtitle=("FIRST LINE", "SECOND LINE"))
        rendered = "\n".join(lines)
        self.assertIn('"FIRST LINE"', rendered)
        self.assertIn('"SECOND LINE"', rendered)
        self.assertNotIn("('FIRST LINE'", rendered)

    def test_center_button_supports_readable_subtitle_style(self):
        renderer = FEATHER.FeatherRenderer()
        commands = renderer.button(
            "material", 0, 0, 230, 135, "ABS-PC",
            subtitle="NOZZLE 270C",
            subtitle_font="JetBrainsMono Bold 12pt",
            subtitle_color=UI.ThemeColor.TEXT)
        rendered = "\n".join(commands)

        self.assertIn('"NOZZLE 270C"', rendered)
        self.assertIn('-c d9e4e8', rendered)
        self.assertIn('-f "JetBrainsMono Bold 12pt"', rendered)

    def test_disabled_and_busy_buttons_have_no_hitbox(self):
        renderer = FEATHER.FeatherRenderer()
        for state in ("disabled", "busy"):
            commands = renderer.button("tap", 0, 0, 10, 10, "A", state=state)
            self.assertFalse(any("--id " in command for command in commands), state)

    def test_back_button_is_a_large_consistent_touch_target(self):
        renderer = FEATHER.FeatherRenderer()
        commands = renderer.begin_page("Menu", back=True)
        hitbox = next(command for command in commands
                      if "nav.back" in command and "--id " in command)
        self.assertIn("-s 146 46", hitbox)

    def test_button_text_bounds_are_delegated_to_typer(self):
        renderer = FEATHER.FeatherRenderer()
        renderer.begin_page("Audit")
        cases = (
            ("back", 146, "[< BACK]", "JetBrainsMono Bold 12pt"),
            ("step", 105, "0.1", "JetBrainsMono 12pt"),
            ("motors", 200, "MOTORS OFF", "JetBrainsMono 12pt"),
            ("brighter", 200, "BRIGHTER 5", "JetBrainsMono 12pt"),
            ("cancel", 260, "CANCEL PRINT", "Roboto Bold 16pt"),
            ("backspace", 165, "BACKSPACE", "Roboto Bold 12pt"),
        )
        for action, width, label, requested in cases:
            commands = renderer.button(
                action, 0, 60, width, 50, label, font=requested)
            self.assertIn(
                "--max-width %d --truncate" %
                (width - 2 * renderer.BUTTON_TEXT_PADDING), commands[0])

    def test_large_label_keeps_source_text_and_font_for_native_truncation(self):
        renderer = FEATHER.FeatherRenderer()
        renderer.begin_page("Cancel")
        renderer.button("cancel", 0, 60, 260, 100, "CANCEL PRINT",
                        font="Roboto Bold 16pt")
        self.assertEqual(renderer._buttons["cancel"][6],
                         "Roboto Bold 16pt")
        self.assertEqual(renderer._buttons["cancel"][4], "CANCEL PRINT")

    def test_footer_is_preserved_across_page_frames(self):
        renderer = FEATHER.FeatherRenderer()
        sent = RenderCapture(renderer).batches
        title = ["Control"]
        root = page_screen(renderer, lambda: renderer.send(renderer.begin_page(title[0])))
        renderer.footer(
            "NOZZLE 21/220C | BED 24/60C", "192.168.2.4 | IDLE")
        root.paint()
        title[0] = "Settings"
        root.paint(force=True)

        # Pages leave the footer's pixels alone; it was drawn once.
        self.assertEqual(len(sent), 2)
        self.assertIn("192.168.2.4 | IDLE", "\n".join(sent[0]))
        page = "\n".join(sent[1])
        self.assertNotIn("192.168.2.4 | IDLE", page)
        self.assertIn("-s 800 442", page)
        self.assertNotIn("-s 784 472", page)
        self.assertIn("-s 784 439", page)

    def test_footer_fits_full_network_and_standby_status(self):
        renderer = FEATHER.FeatherRenderer()
        sent = RenderCapture(renderer).batches
        page_screen(renderer).paint()
        renderer.footer("NOZZLE 250/250C | BED 32/0C", "192.168.2.124 | STANDBY")
        drawing = "\n".join(sent[-1])

        self.assertIn('"192.168.2.124 | STANDBY"', drawing)
        self.assertIn("--max-width 340 --truncate", drawing)
        self.assertLessEqual(renderer.text_width(
            "192.168.2.124 | STANDBY", "JetBrainsMono 8pt"), 340)

    def test_theme_change_repaints_cached_footer(self):
        renderer = FEATHER.FeatherRenderer()
        sent = RenderCapture(renderer).batches
        root = page_screen(renderer, "Settings")
        root.paint()
        renderer.footer(
            "NOZZLE 21/220C | BED 24/60C", "192.168.2.4 | IDLE")

        self.assertTrue(renderer.set_theme("SYNTH"))
        expected_primary = renderer.color(UI.ThemeColor.PRIMARY)
        root.paint(force=True)
        footer = "\n".join(sent[-1])
        self.assertIn("-c %s" % expected_primary, footer)
        footer_clear = renderer.fill(
            0, UI.FOOTER_Y - 2, UI.SCREEN_WIDTH,
            UI.SCREEN_HEIGHT - (UI.FOOTER_Y - 2),
            UI.ThemeColor.BACKGROUND)
        self.assertIn(footer_clear, footer)

        drawn = len(sent)
        root.paint(force=True)
        self.assertEqual(len(sent), drawn + 1)

    def test_footer_repaint_removes_previous_fullscreen_overlay_pixels(self):
        renderer = FEATHER.FeatherRenderer()
        sent = RenderCapture(renderer).batches
        overlay = renderer.color(UI.ThemeColor.OVERLAY)
        root = state_screen(renderer, state_ui.startup_page(),
                            state_ui.startup_values("INITIALIZING KLIPPER", "INITIALIZING PRINTER SERVICES"))

        colors = dict(UI.FALLBACK_THEME)
        colors["background"] = (
            "abcdef" if overlay != "abcdef" else "fedcba")
        renderer._palette = UI.resolve_theme(colors)
        background = renderer.color(UI.ThemeColor.BACKGROUND)
        renderer.footer("NOZZLE 21/220C | BED 24/60C", "192.168.2.4 | IDLE")
        root.replace_content(page_screen(renderer, "Settings").content)
        root.paint(force=True)
        page = [command for batch in sent[1:] for command in batch]

        fill_pattern = re.compile(
            r"^--batch fill -p (\d+) (\d+) -s (\d+) (\d+) "
            r"-c ([0-9a-f]{6})$")
        top = UI.FOOTER_Y - 2
        pixels = [
            [None for _x in range(UI.SCREEN_WIDTH)]
            for _y in range(UI.SCREEN_HEIGHT - top)
        ]
        for command in list(sent[0]) + list(page):
            match = fill_pattern.match(command)
            if match is None:
                continue
            x, y, width, height = map(int, match.groups()[:4])
            color = match.group(5)
            left = max(0, x)
            right = min(UI.SCREEN_WIDTH, x + width)
            start_y = max(top, y)
            end_y = min(UI.SCREEN_HEIGHT, y + height)
            for screen_y in range(start_y, end_y):
                row = pixels[screen_y - top]
                row[left:right] = [color] * max(0, right - left)

        self.assertTrue(all(
            color is not None and color != overlay
            for row in pixels for color in row))
        for x, y in ((0, top), (UI.SCREEN_WIDTH - 1, top),
                     (0, UI.SCREEN_HEIGHT - 1),
                     (UI.SCREEN_WIDTH - 1, UI.SCREEN_HEIGHT - 1)):
            self.assertEqual(pixels[y - top][x], background)

    def test_mesh_matrix_validation_and_color_bands(self):
        normalize = FEATHER.FeatherScreen.normalize_mesh_matrix
        self.assertEqual(normalize([[0, "0.1"], [-0.2, 0.3]]),
                         [[0.0, 0.1], [-0.2, 0.3]])
        self.assertEqual(normalize([[0], [1, 2]]), [])
        self.assertEqual(normalize([0, 1]), [])
        color = FEATHER.FeatherScreen._mesh_color
        self.assertEqual(color(-0.2, -0.2, 0.3), UI.ThemeColor.PRIMARY_DARK)
        self.assertEqual(color(0.3, -0.2, 0.3), UI.ThemeColor.DANGER)

    def test_row_subtitle_has_space_after_long_calibration_label(self):
        commands = FEATHER.FeatherRenderer()._button_commands(
            "cal.screws", 30, 185, 740, 90, "BED SCREWS", "enabled",
            "JetBrainsMono 16pt", "LEVEL BED USING ADJUSTMENT SCREWS",
            True, "row")
        subtitle = next(command for command in commands
                        if "LEVEL BED" in command)
        self.assertIn("-p 315 ", subtitle)

    def test_page_generation_rejects_late_taps_without_input_delay(self):
        renderer = FEATHER.FeatherRenderer()
        first = renderer.begin_page("Home")
        first += renderer.button("nav.files", 0, 60, 100, 100, "FILES")
        wire_action = next(command.split("--id ", 1)[1].split(" ", 1)[0]
                           for command in first if "--id " in command)
        renderer.send(first)
        renderer.send(renderer.begin_page("Files", back=True))
        self.assertIsNone(renderer.decode_action(wire_action))
        self.assertEqual(renderer.decode_action("2:nav.back"), "nav.back")

    def test_page_background_wakes_without_covering_later_buttons(self):
        renderer = FEATHER.FeatherRenderer()

        commands = renderer.begin_page("Home")
        commands += renderer.button(
            "nav.files", 20, 60, 100, 100, "FILES")
        drawing = "\n".join(commands)

        wake = "--id 1:global.wake -p 0 0 -s 800 480"
        button = "--id 1:nav.files"
        self.assertIn(wake, drawing)
        self.assertIn(button, drawing)
        self.assertLess(drawing.index(wake), drawing.index(button))

    def test_send_only_publishes_without_io_process_or_wait(self):
        renderer = FEATHER.FeatherRenderer()
        with mock.patch("os.write") as write, \
                mock.patch("subprocess.Popen") as popen, \
                mock.patch("time.sleep") as sleep:
            accepted = renderer.send(["--batch clear -c 030607"])
        self.assertTrue(accepted)
        write.assert_not_called()
        popen.assert_not_called()
        sleep.assert_not_called()

    def test_frame_limit_counts_utf8_bytes(self):
        renderer = FEATHER.FeatherRenderer()
        sent = RenderCapture(renderer).batches

        with self.assertLogs(level="WARNING"):
            self.assertFalse(renderer.send(["--batch text -t " + ("Я" * 4100)]))
        self.assertEqual(sent, [])

    def test_toast_touch_action_dismisses_before_normal_routing(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller._hide_toast = mock.Mock()

        controller._handle_touch_action(FEATHER.DismissToast().wire_id)

        controller._hide_toast.assert_called_once_with()

    def test_render_batch_serialized_size_is_bounded(self):
        renderer = FEATHER.FeatherRenderer()
        sent = RenderCapture(renderer).batches
        with self.assertLogs(level="WARNING"):
            self.assertFalse(renderer.send(["x" * 80] * (UI.MAX_PENDING_DRAW // 80 + 1)))
        self.assertEqual(sent, [])

    def test_button_press_feedback_redraws_without_duplicate_hitbox(self):
        renderer = FEATHER.FeatherRenderer()
        sent = RenderCapture(renderer).batches
        renderer.send(renderer.button("nav.control", 20, 60, 200, 100, "CONTROL",
                        subtitle="Move and heat"))
        sent.clear()
        self.assertTrue(renderer.flash_button("nav.control"))
        self.assertTrue(renderer.restore_button("nav.control"))
        self.assertEqual(len(sent), 2)
        self.assertFalse(any("--id " in command for batch in sent for command in batch))
        self.assertTrue(any("ffffff" in command for command in sent[0]))

    def test_arrow_button_uses_geometry_and_preserves_it_during_feedback(self):
        renderer = FEATHER.FeatherRenderer()
        up = renderer.arrow_button("mod.prev", 728, 88, 52, 48, "up")
        down = renderer.arrow_button(
            "mod.next", 728, 365, 52, 48, "down", state="disabled")
        self.assertFalse(any(" -t " in command for command in up + down))
        self.assertIn(renderer.fill(751, 111, 7, 12, UI.ThemeRole.BUTTON_TEXT), up)
        self.assertIn(renderer.fill(745, 390, 19, 2, UI.ThemeColor.DIM), down)
        self.assertTrue(any("--id 0:mod.prev" in command for command in up))
        self.assertFalse(any("--id " in command for command in down))

        renderer.send(up + down)
        sent = RenderCapture(renderer).batches
        self.assertTrue(renderer.flash_button("mod.prev"))
        self.assertTrue(renderer.restore_button("mod.prev"))
        self.assertEqual(len(sent), 2)
        self.assertFalse(any(" -t " in command
                             for batch in sent for command in batch))
        self.assertTrue(all(any("--batch fill" in command for command in batch)
                            for batch in sent))
        self.assertFalse(any("--id " in command
                             for batch in sent for command in batch))

    def test_footer_updates_only_when_values_change(self):
        renderer = FEATHER.FeatherRenderer()
        sent = RenderCapture(renderer).batches
        page_screen(renderer).paint()
        drawn = len(sent)
        renderer.footer("NOZZLE 20/0C | BED 25/0C", "Offline | IDLE")
        renderer.footer("NOZZLE 20/0C | BED 25/0C", "Offline | IDLE")
        renderer.footer("NOZZLE 21/0C | BED 25/0C", "Offline | IDLE")
        self.assertEqual(len(sent), drawn + 2)

    def test_wifi_password_shows_only_when_asked(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.renderer = FEATHER.FeatherRenderer()
        capture = RenderCapture(controller.renderer)
        controller.selected_network = {"ssid": "Workshop"}
        controller.password, controller.password_cursor = "secret123", 4
        controller.keyboard_symbols = controller.keyboard_shift = False
        for visible, shown, hidden in ((False, "*" * 9, "secret123"), (True, "secret123", "*" * 9)):
            with self.subTest(visible=visible):
                controller.password_visible = visible
                controller._render_keyboard()
                self.assertTrue(capture.latest.has_text(shown))
                self.assertFalse(capture.latest.has_text(hidden))

    def test_dynamic_list_and_keyboard_hitboxes_stay_between_chrome(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.renderer = FEATHER.FeatherRenderer()
        RenderCapture(controller.renderer)

        controller.file_entries = [
            FILE_PAGES.FileEntry(
                "part-%d.gcode" % index, "/data/part-%d.gcode" % index)
            for index in range(5)]
        controller.file_page = 0
        controller.file_view = "list"
        controller.file_source = "internal"
        controller._write_file_browser_values()
        paint_content(controller, controller._file_browser_content())
        file_buttons = dict(controller.renderer._buttons)

        controller.networks = [
            {"ssid": "Workshop-%d" % index, "signal": -40 - index}
            for index in range(5)]
        controller.network_page = 0
        network = controller._network_page_content(FEATHER.ScreenPage.WIFI_SCAN)
        controller._write_network_page(FEATHER.ScreenPage.WIFI_SCAN)
        paint_content(controller, network)
        wifi_buttons = {hit.action: (hit.x, hit.y, hit.width, hit.height)
                        for hit in shown_hitboxes(controller.renderer) if hit.action != "global.wake"}
        self.assertNotIn("net.reset.saved", wifi_buttons)

        controller.selected_network = {"ssid": "Workshop"}
        controller.password = "secret123"
        controller.password_cursor = len(controller.password)
        controller.password_visible = False
        controller.keyboard_symbols = False
        controller.keyboard_shift = False
        controller._render_keyboard()
        keyboard_buttons = dict(controller.renderer._buttons)

        for page_buttons in (file_buttons, wifi_buttons, keyboard_buttons):
            rectangles = []
            for action, spec in page_buttons.items():
                if action in (
                        "nav.back", "file.refresh", "file.view.list",
                        "file.view.tiles"):
                    continue
                rectangle = spec[:4]
                self.assertGreaterEqual(rectangle[1], UI.HEADER_BOTTOM + 1,
                                        action)
                self.assertLessEqual(rectangle[1] + rectangle[3],
                                     UI.CONTENT_BOTTOM, action)
                rectangles.append((action, rectangle))
            for index, (action, rectangle) in enumerate(rectangles):
                for other_action, other in rectangles[index + 1:]:
                    self.assertFalse(
                        UI.rectangles_overlap(rectangle, other),
                        "%s overlaps %s" % (action, other_action))

    def test_busy_notice_is_persistent_and_deduplicated(self):
        renderer = FEATHER.FeatherRenderer()
        self.assertTrue(renderer.set_theme("SYNTH"))
        header_background = renderer.color(UI.ThemeRole.HEADER_BACKGROUND)
        warning = renderer.color(UI.ThemeColor.WARNING)
        sent = RenderCapture(renderer).batches
        renderer.busy_notice("Klipper busy")
        renderer.busy_notice("Klipper busy")
        page = renderer.begin_page("Control")
        renderer.clear_busy_notice()
        self.assertEqual(len(sent), 2)
        self.assertIsNone(renderer._busy_label)
        notice = "\n".join(sent[0])
        page_drawing = "\n".join(page)
        cleared = "\n".join(sent[1])
        self.assertIn("-c %s" % header_background, notice)
        self.assertIn("-c %s" % warning, notice)
        self.assertIn("-c %s" % header_background, page_drawing)
        self.assertIn("-c %s" % warning, page_drawing)
        self.assertNotIn("stroke", cleared)
        self.assertIn("-c %s" % header_background, cleared)

    def test_busy_notice_replaces_menu_until_command_finishes(self):
        renderer = FEATHER.FeatherRenderer()
        sent = RenderCapture(renderer).batches
        renderer.busy_notice("Klipper busy")

        page = renderer.begin_page("Home")
        menu = renderer.button(
            "nav.menu", 650, 11, 132, 38, "MENU")

        self.assertTrue(page)
        self.assertEqual(menu, [])
        self.assertIn("nav.menu", renderer._buttons)

        renderer.clear_busy_notice()

        restored = "\n".join(sent[-1])
        self.assertEqual(sent[-1][0], sent[0][0])
        self.assertIn("nav.menu", restored)
        self.assertNotIn("KLIPPER BUSY", restored)

    def test_emergency_stop_has_priority_over_busy_notice_and_loader(self):
        renderer = FEATHER.FeatherRenderer()
        sent = RenderCapture(renderer).batches
        renderer.set_header_action("global.abort", "ABORT")
        page = renderer.begin_page("Printing", back=True)
        renderer.send(page)
        page_generation = renderer.generation

        renderer.busy_notice("Klipper busy")
        loader_page = state_ui.loader_page()
        root = state_screen(renderer, loader_page, state_ui.loader_values("Moving", 0), state_ui.LOADER_TITLE)
        renderer.clear_busy_notice()

        self.assertIn("global.abort", "\n".join(page))
        self.assertIn("nav.back", "\n".join(page))
        loader = "\n".join(sent[-1])
        loader_generation = renderer.generation
        self.assertGreater(loader_generation, page_generation)
        self.assertIn("global.abort", loader)
        self.assertNotIn("nav.back", loader)
        self.assertNotIn("Klipper busy".upper(), loader)
        self.assertEqual(renderer.shown_actions(), {"global.abort", "global.wake"})
        self.assertIsNone(renderer.decode_action(
            "%d:nav.back" % page_generation))

        loader_page.state.update(state_ui.loader_values("Moving", 1))
        root.paint()
        self.assertEqual(renderer.generation, loader_generation)
        self.assertEqual(renderer.shown_actions(), {"global.abort", "global.wake"})

    def test_modal_dialog_preserves_emergency_stop_hitbox(self):
        renderer = FEATHER.FeatherRenderer()
        renderer.set_header_action("global.abort", "ABORT")
        commands = renderer.begin_page("Live Z")
        commands += renderer.dialog(
            "Warning", ("Check the first layer",),
            (("warning.ok", "OK", "warning"),))

        drawing = "\n".join(commands)
        self.assertEqual(drawing.count("--batch clear-hitboxes"), 4)
        self.assertEqual(drawing.count("--layer overlay"), 2)
        self.assertIn("warning.ok", renderer._buttons)
        self.assertIn("global.abort", renderer._buttons)
        self.assertGreater(
            drawing.rfind("global.abort"),
            drawing.rfind("clear-hitboxes"))
        self.assertIsNotNone(renderer._header_action)

    def test_primary_layouts_do_not_overlap_footer(self):
        footer = (0, UI.FOOTER_Y, UI.SCREEN_WIDTH, UI.FOOTER_HEIGHT)
        rectangles = [
            (35, 70, 350, 150), (415, 70, 350, 150),
            (35, 255, 350, 150), (415, 255, 350, 150),
            (20, 315, 175, 100), (215, 315, 175, 100),
            (410, 315, 175, 100), (605, 315, 175, 100),
            (25, 383, 750, 54),
        ]
        self.assertTrue(all(not UI.rectangles_overlap(rect, footer)
                            for rect in rectangles))

    def test_step_homing_controls_follow_live_axis_availability(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.boot_screen_held = False
        controller.touch_available = None
        RenderCapture(controller.renderer)
        controller.reactor = Reactor()
        controller.jog_step = 1.0
        controller.move_mode = "step"
        controller.toolhead = StatusObject({
            "position": (103.45, 67.89, 20., 0.),
            "homed_axes": "",
        })
        controller._require_idle = lambda: None
        controller.page = FEATHER.ScreenPage.CONTROL_MOVE

        jogs = (
            ("x", MOVE_LAYOUT.X_PLUS, MOVE_LAYOUT.X_MINUS),
            ("y", MOVE_LAYOUT.Y_PLUS, MOVE_LAYOUT.Y_MINUS),
            ("z", MOVE_LAYOUT.Z_PLUS, MOVE_LAYOUT.Z_MINUS),
        )
        homes = {action.wire_id for action in
                 (MOVE_LAYOUT.HOME_XY, MOVE_LAYOUT.HOME_Z, MOVE_LAYOUT.HOME_ALL)}
        movement = {action.wire_id for _, plus, minus in jogs
                    for action in (plus, minus)} | homes

        controller._render_move()
        # Exercise initial entry, partial homing, full homing and motor release
        # on the same live page rather than constructing a fresh page each time.
        for index, homed in enumerate(("", "x", "y", "z", "xy", "xz", "yz", "xyz", "")):
            with self.subTest(homed=homed):
                controller.toolhead.status["homed_axes"] = homed
                controller._update_move_status(index + 1)
                regions = shown_hitboxes(controller.renderer)
                expected = homes | {action.wire_id for axis, plus, minus in jogs
                                    if axis in homed for action in (plus, minus)}
                active = [region for region in regions if region.action in movement]
                self.assertCountEqual([region.action for region in active], expected)

                for region in active:
                    self.assertGreater(region.width, 0)
                    self.assertGreater(region.height, 0)
                    self.assertEqual(tapped_action(
                        regions, region.x + region.width // 2,
                        region.y + region.height // 2), region.action)

                for first, second in itertools.combinations(active, 2):
                    self.assertFalse(UI.rectangles_overlap(
                        (first.x, first.y, first.width, first.height),
                        (second.x, second.y, second.width, second.height)))

    def test_move_status_does_not_repaint_unchanged_telemetry(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.page = FEATHER.ScreenPage.CONTROL_MOVE
        controller.boot_screen_held = False
        controller.touch_available = None
        controller.reactor = Reactor()
        controller.jog_step = 1.0
        controller.move_mode = "step"
        capture = RenderCapture(controller.renderer)
        controller.toolhead = StatusObject({
            "position": (1.0, 2.0, 10.0, 0.0),
            "homed_axes": "xyz",
        })
        controller._last_move = None

        controller._update_move_status(0)
        submitted = len(capture.submitted)
        controller._update_move_status(1)
        self.assertEqual(len(capture.submitted), submitted)

        controller.toolhead.status["position"] = (1.0, 2.0, 10.1, 0.0)
        controller._update_move_status(2)
        self.assertGreater(len(capture.submitted), submitted)
        numbers = {float(value) for text in capture.latest.texts
                   for value in re.findall(r"[-+]?\d+(?:\.\d+)?", text.value)}
        self.assertIn(10.1, numbers)

    def test_step_position_readouts_hide_unhomed_coordinates(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.page = FEATHER.ScreenPage.CONTROL_MOVE
        controller.boot_screen_held = False
        controller.touch_available = None
        controller.reactor = Reactor()
        controller.jog_step = 1.0
        controller.move_mode = "step"
        capture = RenderCapture(controller.renderer)
        controller._require_idle = lambda: None
        # Homing can legitimately report positions outside the manual jog range.
        controller.toolhead = StatusObject({
            "position": (120., 121., 230., 0.),
            "homed_axes": "xyz",
        })
        controller._render_move()

        def readout_numbers():
            card = MOVE_LAYOUT.STEP_PAGE.rect("status.card")
            texts = [text for text in capture.latest.texts
                     if card.x <= text.x < card.right and card.y <= text.y < card.bottom]
            self.assertTrue(texts)
            return {float(value) for text in texts
                    for value in re.findall(r"[-+]?\d+(?:\.\d+)?", text.value)}

        coordinates = {120., 121., 230.}
        self.assertEqual(readout_numbers() & coordinates, coordinates)

        controller.toolhead.status["homed_axes"] = ""
        controller._update_move_status(1)
        self.assertFalse(readout_numbers() & coordinates)

        controller.toolhead.status["homed_axes"] = "xz"
        controller._update_move_status(2)
        self.assertEqual(readout_numbers() & coordinates, {120., 230.})

        controller.toolhead.status["homed_axes"] = "xyz"
        controller._update_move_status(3)
        self.assertIn(121., readout_numbers())

    def test_periodic_update_contains_any_ui_failure_and_recovers(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.print_state = FEATHER.PrintState.IDLE
        controller.page = FEATHER.ScreenPage.CONTROL_HEAT
        controller._update_cycle = mock.Mock(side_effect=(
            ValueError("bad heat telemetry"),
            ValueError("bad footer telemetry"),
            103.0,
        ))

        with mock.patch.object(FEATHER.logging, "exception") as logged:
            self.assertEqual(controller._update(100.0), 101.0)
            self.assertEqual(controller._update(101.0), 102.0)
            self.assertEqual(controller._update(102.0), 103.0)

        logged.assert_called_once_with(
            "[feather_screen] periodic update failed page=%s failures=%d",
            "CONTROL_HEAT", 1)
        self.assertEqual(controller._update_failures, 0)

    def test_destroyed_periodic_update_parks_the_direct_reactor_timer(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.print_state = FEATHER.PrintState.DESTROYED
        controller.reactor = type("Reactor", (), {"NEVER": 12345.0})()

        self.assertEqual(controller._update(100.0), 12345.0)

    def test_joystick_move_page_registers_two_continuous_regions(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.boot_screen_held = False
        controller.touch_available = None
        RenderCapture(controller.renderer)
        controller.reactor = Reactor()
        controller.move_mode = "joystick"
        controller.joystick = type("Planner", (), {
            "xy_speed": 600.0, "z_speed": 25.0})()
        controller.toolhead = StatusObject({
            "position": (1.0, 2.0, 10.0, 0.0), "homed_axes": "xyz"})
        controller._require_idle = lambda: None

        controller.page = FEATHER.ScreenPage.CONTROL_MOVE
        controller._render_move()

        shown = shown_hitboxes(controller.renderer)
        actions = {region.action for region in shown}
        self.assertIn("navigate.move.step", actions)
        self.assertIn(MOVE_LAYOUT.HOME_Z.wire_id, actions)
        self.assertEqual(
            {region.action for region in shown if region.continuous},
            {MOVE_LAYOUT.JOYSTICK_XY.wire_id,
             MOVE_LAYOUT.JOYSTICK_Z.wire_id})

    def test_low_z_move_page_always_warns_and_reports_auto_profile_state(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.boot_screen_held = False
        controller.touch_available = None
        batches = RenderCapture(controller.renderer).batches
        controller.reactor = Reactor()
        controller.move_mode = "joystick"
        controller.move_caution_acknowledged = False
        controller.params = type("Params", (), {
            "variables": {"safe_z": 12.0}})()
        controller.joystick = type("Planner", (), {
            "xy_speed": 600.0, "z_speed": 25.0})()
        controller.toolhead = StatusObject({
            "position": (1.0, 2.0, 5.99, 0.0), "homed_axes": "xyz"})
        controller.bed_mesh = StatusObject({
            "profile_name": "", "profiles": {"auto": {"points": []}}})
        controller._require_idle = lambda: None

        controller.page = FEATHER.ScreenPage.CONTROL_MOVE
        controller._render_move()
        warning = "\n".join(batches[-1])

        def starts(actions, prefix):
            return any(action.startswith(prefix) for action in actions)

        actions = {region.action for region in shown_hitboxes(controller.renderer)}
        dismiss_id = UI.SetValue(
            MOVE_LAYOUT.MoveState.CAUTION_ACKNOWLEDGED, True).wire_id
        self.assertEqual(warning.count("--batch clear-hitboxes"), 2)
        self.assertIn(dismiss_id, actions)
        self.assertTrue(starts(actions, "move.caution.auto"))
        self.assertTrue(starts(actions, "move.joy.z"))
        self.assertTrue(starts(actions, "move.joy.xy"))

        controller.bed_mesh.status["profile_name"] = "auto"
        controller.page = FEATHER.ScreenPage.CONTROL_MOVE
        controller._render_move()
        actions = {region.action for region in shown_hitboxes(controller.renderer)}

        self.assertIn(dismiss_id, actions)
        self.assertTrue(starts(actions, "move.caution.unload"))
        self.assertTrue(starts(actions, "move.homez"))
        self.assertTrue(starts(actions, "move.joy.z"))
        self.assertTrue(starts(actions, "move.joy.xy"))
        self.assertFalse(controller.move_caution_acknowledged)

    def test_joystick_feedback_tracks_cursor_and_position_in_realtime(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        controller.page = FEATHER.ScreenPage.CONTROL_MOVE
        controller.move_mode = "joystick"
        controller.toolhead = StatusObject({
            "position": (1.0, 2.0, 10.0, 0.0), "homed_axes": "xyz"})
        controller._last_move = (1.0, 2.0, 10.0, True, True, True)
        cursor = (320, 180)
        controller.joystick_cursor = (
            MOVE_LAYOUT.JOYSTICK_XY.wire_id, cursor[0], cursor[1])
        controller.joystick_feedback_at = 0.0
        controller.joystick = type("Planner", (), {
            "inertia": lambda self: {
                "velocity": (42.0, -18.0, 1.5),
                "xy_speed": 45.7,
                "z_speed": 1.5,
                "acceleration_magnitude": 850.0,
            },
        })()

        controller._update_joystick_feedback(
            1.0, position=(2.0, 3.0, 11.0))

        live = "\n".join(batches[-1])
        knob_size = MOVE_LAYOUT.JOYSTICK_PAGE.node("xy.knob").size
        self.assertIn(
            "--batch stroke -p %d %d -s %d %d" % (
                cursor[0] - knob_size // 2,
                cursor[1] - knob_size // 2,
                knob_size, knob_size),
            live)
        for value in ('"   2.0"', '"   3.0"', '"  11.0"', '" 45.7"'):
            self.assertIn(value, live)
        self.assertNotIn('"VX"', live)
        self.assertNotIn('"VY"', live)
        self.assertNotIn('"VZ', live)

        controller.joystick_cursor = None
        controller._update_joystick_feedback(1.1, force=True)
        released = "\n".join(batches[-1])
        center = MOVE_LAYOUT.JOYSTICK_PAGE.rect("xy.pad").center
        dirty_padding = 2
        self.assertIn(
            "--batch fill -p %d %d -s %d %d" % (
                cursor[0] - knob_size // 2 - dirty_padding,
                cursor[1] - knob_size // 2 - dirty_padding,
                knob_size + dirty_padding * 2,
                knob_size + dirty_padding * 2),
            released)
        self.assertIn(
            "--batch stroke -p %d %d -s %d %d" % (
                center[0] - knob_size // 2,
                center[1] - knob_size // 2,
                knob_size, knob_size),
            released)


    def test_joystick_knob_dirty_region_stays_inside_static_artwork(self):
        renderer = FEATHER.FeatherRenderer()
        snapshot = (1.0, 2.0, 10.0, True, True, True)
        page = MOVE_LAYOUT.JOYSTICK_PAGE
        xy_pad = page.rect("xy.pad")
        z_hitbox = page.node("z.panel").touch_bounds(page.rect("z.panel"))

        for raw_x, raw_y in ((-100, -100), (900, 900)):
            MOVE_LAYOUT.JOYSTICK_PAGE.draw(
                renderer, joystick_values(snapshot))
            drawing = "\n".join(MOVE_LAYOUT.JOYSTICK_PAGE.update(
                renderer, joystick_values(
                    snapshot, cursor=(MOVE_LAYOUT.JOYSTICK_XY.wire_id, raw_x, raw_y))))
            strokes = [line for line in drawing.splitlines()
                       if "--batch stroke" in line and "-s 25 25" in line]
            self.assertEqual(len(strokes), 1)
            match = re.search(r"-p (\d+) (\d+) -s 25 25", strokes[0])
            left, top = int(match.group(1)), int(match.group(2))
            self.assertGreaterEqual(left - 2, xy_pad.x)
            self.assertLessEqual(left + 27, xy_pad.right)
            self.assertGreaterEqual(top - 2, xy_pad.y)
            self.assertLessEqual(top + 27, xy_pad.bottom)

        for raw_y in (-100, 900):
            MOVE_LAYOUT.JOYSTICK_PAGE.draw(
                renderer, joystick_values(snapshot))
            drawing = "\n".join(MOVE_LAYOUT.JOYSTICK_PAGE.update(
                renderer, joystick_values(
                    snapshot, cursor=(MOVE_LAYOUT.JOYSTICK_Z.wire_id, 0, raw_y))))
            strokes = [line for line in drawing.splitlines()
                       if "--batch stroke" in line and "-s 25 25" in line]
            self.assertEqual(len(strokes), 1)
            match = re.search(r"-p (\d+) (\d+) -s 25 25", strokes[0])
            top = int(match.group(2))
            self.assertGreaterEqual(top - 2, z_hitbox.y)
            self.assertLessEqual(top + 27, z_hitbox.bottom)

    def test_joystick_knob_move_clears_previous_position_without_ghost(self):
        renderer = FEATHER.FeatherRenderer()
        snapshot = (1.0, 2.0, 10.0, True, True, True)
        old_cursor = (240, 229)
        new_cursor = (320, 180)
        MOVE_LAYOUT.JOYSTICK_PAGE.draw(
            renderer, joystick_values(
                snapshot, cursor=(
                    MOVE_LAYOUT.JOYSTICK_XY.wire_id, *old_cursor)))

        commands = MOVE_LAYOUT.JOYSTICK_PAGE.update(
            renderer, joystick_values(
                snapshot, cursor=(
                    MOVE_LAYOUT.JOYSTICK_XY.wire_id, *new_cursor)))
        drawing = "\n".join(commands)
        knob_size = MOVE_LAYOUT.JOYSTICK_PAGE.node("xy.knob").size
        dirty_padding = 2

        self.assertIn(
            "--batch fill -p %d %d -s %d %d" % (
                old_cursor[0] - knob_size // 2 - dirty_padding,
                old_cursor[1] - knob_size // 2 - dirty_padding,
                knob_size + dirty_padding * 2,
                knob_size + dirty_padding * 2),
            drawing)
        self.assertIn(
            "--batch stroke -p %d %d -s %d %d" % (
                new_cursor[0] - knob_size // 2,
                new_cursor[1] - knob_size // 2,
                knob_size, knob_size),
            drawing)
        self.assertNotIn(
            "--batch stroke -p %d %d -s %d %d" % (
                old_cursor[0] - knob_size // 2,
                old_cursor[1] - knob_size // 2,
                knob_size, knob_size),
            drawing)
        self.assertFalse(hasattr(
            FEATHER.FeatherScreen, "_joystick_indicator_commands"))


    def test_joystick_refill_resamples_monotonic_time_for_each_segment(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.page = FEATHER.ScreenPage.CONTROL_MOVE
        controller.move_mode = "joystick"
        controller.print_state = FEATHER.PrintState.IDLE
        controller.joystick_action = MOVE_LAYOUT.JOYSTICK_XY.wire_id
        controller.joystick_busy_since = None
        controller.joystick_queued = False

        class TickReactor:
            NEVER = 9999.0

            def __init__(self):
                self.now = 10.0

            def monotonic(self):
                self.now += 0.001
                return self.now

        class Planner:
            held = True

            @staticmethod
            def watchdog(eventtime):
                return False

            @staticmethod
            def motion_active():
                return True

            @staticmethod
            def advance(position, period):
                next_position = list(position)
                next_position[0] += 0.01
                return type("Segment", (), {
                    "position": next_position,
                    "speed": 1.0,
                    "acceleration": 1.0,
                })()

        class Stream:
            active = True

            def __init__(self):
                self.wants_times = []
                self.queued = []

            @staticmethod
            def ahead(eventtime):
                return 0.2

            def wants_segment(self, eventtime):
                self.wants_times.append(eventtime)
                return len(self.wants_times) <= 2

            def queue_segment(self, segment):
                self.queued.append(segment)

        controller.reactor = TickReactor()
        controller.joystick = Planner()
        controller.toolhead = type("Toolhead", (), {
            "get_status": lambda self, eventtime: {"homed_axes": "xyz"},
            "get_position": lambda self: [0.0, 0.0, 0.0, 0.0],
            "special_queuing_state": "",
        })()
        stream = Stream()
        controller.joystick_stream = stream
        controller._update_joystick_feedback = lambda *args, **kwargs: None

        result = controller._joystick_tick(10.0)

        self.assertGreater(result, 10.0)
        self.assertEqual(len(stream.queued), 2)
        self.assertGreaterEqual(len(stream.wants_times), 3)
        self.assertTrue(all(
            later > earlier for earlier, later in zip(
                stream.wants_times, stream.wants_times[1:])))
        self.assertTrue(all(value > 10.0 for value in stream.wants_times))


    def test_joystick_tick_forces_final_zero_inertia_frame(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.page = FEATHER.ScreenPage.CONTROL_MOVE
        controller.move_mode = "joystick"
        controller.print_state = FEATHER.PrintState.IDLE
        controller.joystick_action = None
        controller.joystick_busy_since = None
        controller.joystick_queued = True
        controller.joystick_timer_active = True
        controller.reactor = type("TimerReactor", (), {
            "NEVER": 9999.0,
            "monotonic": lambda self: 10.001,
        })()
        controller.toolhead = type("Toolhead", (), {
            "get_status": lambda self, eventtime: {"homed_axes": "xyz"},
            "get_position": lambda self: (0.0, 0.0, 10.0),
        })()

        class SettledPlanner:
            held = False

            @staticmethod
            def watchdog(eventtime):
                return False

            @staticmethod
            def motion_active():
                return False

            @staticmethod
            def advance(position, period):
                return None

        class ActiveStream:
            active = True

            def __init__(self):
                self.finished = False


            def ahead(self, eventtime):
                return 0.0

            @staticmethod
            def wants_segment(eventtime):
                return True


            def finish(self):
                self.finished = True

        stream = ActiveStream()
        controller.joystick = SettledPlanner()
        controller._get_joystick_stream = lambda: stream
        feedback = []
        controller._update_joystick_feedback = (
            lambda eventtime, position=None, force=False:
            feedback.append((eventtime, position, force)))

        result = controller._joystick_tick(10.0)

        self.assertEqual(result, controller.reactor.NEVER)
        self.assertTrue(stream.finished)
        self.assertEqual(feedback[-1], (10.0, None, True))

    def test_low_z_queued_position_is_used_for_immediate_caution(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.boot_screen_held = False
        controller.touch_available = None
        controller.reactor = Reactor()
        controller._require_idle = lambda: None
        batches = RenderCapture(controller.renderer).batches
        controller.page = FEATHER.ScreenPage.CONTROL_MOVE
        controller.move_mode = "joystick"
        controller.move_caution_signature = (False, None)
        controller.move_caution_acknowledged = False
        controller.toolhead = StatusObject({
            "position": (0.0, 0.0, 10.0, 0.0), "homed_axes": "xyz"})
        controller.bed_mesh = StatusObject({
            "profile_name": "auto", "profiles": {"auto": {"points": []}}})
        stopped = []
        controller._stop_joystick = lambda: stopped.append(True)
        controller._render_move()
        del batches[:]
        generation = controller.renderer.generation

        controller._update_joystick_feedback(
            1.0, position=(1.0, 2.0, 4.9), force=True)

        self.assertEqual(stopped, [])
        self.assertEqual(controller.move_caution_signature, (True, "active"))
        self.assertIn('"CAUTION"', "\n".join(batches[0]))
        # A gesture under way keeps sending this generation's action.
        self.assertEqual(generation, controller.renderer.generation)

    def test_low_z_overlay_keeps_z_feedback_live(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        controller.page = FEATHER.ScreenPage.CONTROL_MOVE
        controller.move_mode = "joystick"
        controller.move_caution_signature = (True, "active")
        controller.move_caution_acknowledged = False
        controller.toolhead = StatusObject({
            "position": (1.0, 2.0, 4.8, 0.0), "homed_axes": "xyz"})
        controller.bed_mesh = StatusObject({
            "profile_name": "auto", "profiles": {"auto": {"points": []}}})
        controller._last_move = (
            1.0, 2.0, 4.9, True, True, True)
        controller.joystick_cursor = (MOVE_LAYOUT.JOYSTICK_Z.wire_id, 510, 150)
        controller.joystick_feedback_at = 0.0
        controller.joystick = type("Planner", (), {
            "inertia": lambda self: {"velocity": (0.0, 0.0, -2.0)},
        })()

        controller._update_joystick_feedback(
            1.0, position=(1.0, 2.0, 4.8), force=True)

        drawing = "\n".join(batches[-1])
        knob_size = MOVE_LAYOUT.JOYSTICK_PAGE.node("z.panel").size
        page = MOVE_LAYOUT.JOYSTICK_PAGE
        knob_left = page.node("z.panel").track_bounds(page.rect("z.panel")).center[0] - knob_size // 2
        knob_top = 150 - knob_size // 2
        self.assertIn(
            "--batch stroke -p %d %d -s 25 25" %
            (knob_left, knob_top), drawing)
        self.assertIn('"  2.0"', drawing)
        self.assertIn('"   4.8"', drawing)

    def test_step_mode_caution_offers_acknowledgement_and_profile_unload(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.boot_screen_held = False
        controller.touch_available = None
        controller.reactor = Reactor()
        controller.page = FEATHER.ScreenPage.CONTROL_MOVE
        controller.jog_step = 1.0
        controller.move_caution_acknowledged = False
        controller.toolhead = StatusObject({
            "position": (0.0, 0.0, 10.0, 0.0), "homed_axes": "xyz"})
        controller.bed_mesh = StatusObject({
            "profile_name": "auto", "profiles": {"auto": {"points": []}}})
        controller._require_idle = lambda: None
        RenderCapture(controller.renderer)
        controller._render_move()

        controller.toolhead.status["position"] = (0.0, 0.0, 4.9, 0.0)
        controller._update_move_status(1.0)

        actions = {region.action for region in shown_hitboxes(controller.renderer)}
        dismiss = UI.SetValue(MOVE_LAYOUT.MoveState.CAUTION_ACKNOWLEDGED, True)
        self.assertIn(dismiss.wire_id, actions)
        self.assertIn(MOVE_LAYOUT.CAUTION_UNLOAD.wire_id, actions)

        controller._dispatch_semantic_ui_action(dismiss)
        actions = {region.action for region in shown_hitboxes(controller.renderer)}
        self.assertNotIn(dismiss.wire_id, actions)
        self.assertNotIn(MOVE_LAYOUT.CAUTION_UNLOAD.wire_id, actions)
        self.assertIn(MOVE_LAYOUT.X_PLUS.wire_id, actions)
