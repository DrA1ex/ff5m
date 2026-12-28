## Controller and recovery tests for the Feather screen.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import enum
import errno
import json
import pathlib
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock
from tests.feather_timelapse_test_helper import make_timelapse_state

from tests.feather_render_test_helper import typer_events
from tests.test_feather_screen import (
    blank_page,
    paint_home,
    DeferredReactor,
    FEATHER,
    FailingGCode,
    GCodeRecorder,
    MOD_PARAMS,
    MOD_UI,
    ModManager,
    RESURRECTION,
    Reactor,
    StatusObject,
    UI,
    mod_controller,
    mod_param,
)
from ff5m_ui.move import runtime as MOVE_UI
from ff5m_ui.heat import actions as HEAT_ACTIONS
from ff5m_ui.filament import actions as FILAMENT_ACTIONS
from ff5m_ui.filament import runtime as FILAMENT_UI
from ff5m_ui.home import page as HOME_PAGE
from ff5m_ui.home import state as HOME_STATE
from ff5m_ui.z_offset import runtime as z_offset_ui
from ff5m_ui.z_offset import actions as Z_ACTIONS
from ff5m_ui import dialogs as dialog_ui
from ff5m_ui.dialogs import DialogRoute
from ff5m_ui.keys import AppPage
from ff5m_ui.parameter_controls import parameter_action
from feather.previews import PreviewCache
from feather.features.filament import FilamentFeature
from feather.calibration.z import (
    FeatherZCalibrationMixin, ZCalibrationSession)
from feather.calibration.extruder import FeatherExtruderCalibrationMixin
from tests.feather_render_test_helper import Bounds, RenderCapture, RenderFrame, page_screen, prompt_wire, shown_actions
from tests.test_feather_workflows import attach_z_motion, base_controller, feature_on_screen


def z_page_screen(controller, page):
    """A screen root showing a Z calibration page as its content, with the page's
    values written inside each paint, as FeatherScreen shows the Z feature's pages."""
    from ui import Fill, Rect, ScreenRoot, ThemeColor
    from ui.renderer import SCREEN_HEIGHT, SCREEN_WIDTH
    tree, title, back, values = controller._z_page_content(page)
    root = ScreenRoot(controller.renderer, Fill(ThemeColor.BACKGROUND), Rect(0, 0, SCREEN_WIDTH, SCREEN_HEIGHT),
                      AppPage.SCREEN_ROOT, write_content=lambda: tree.state.update(values()))
    root.replace_content(tree, title=title, back=back)
    root.paint()
    return root


class ScenarioController(FeatherZCalibrationMixin,
                         FeatherExtruderCalibrationMixin,
                         FEATHER.FeatherScreen):
    """Test harness for scenario implementations no longer on the host."""

    boot_screen_held = False
    timelapse_state = make_timelapse_state()
    touch_available = None
    system_shutdown_active = False
    toast_until = 0.0
    toast_message = ""


class BedMeshState(StatusObject):
    def __init__(self, mesh_object, profile_name):
        super().__init__({"profile_name": profile_name, "profiles": {}})
        self.z_mesh = mesh_object
        self.pmgr = SimpleNamespace(current_profile=profile_name)
        self.restored = []

    def get_mesh(self):
        return self.z_mesh

    def set_mesh(self, mesh_object):
        self.z_mesh = mesh_object
        self.status["profile_name"] = (
            self.pmgr.current_profile if mesh_object is not None else "")
        self.restored.append(mesh_object)


def drawn_toggle(controller, action):
    return RenderFrame(controller.draw_batches[-1], controller.renderer).toggle(action)


def calibration_confirmation(kind, *, with_materials=True):
    controller = base_controller()
    controller.heating_profiles = (
        {"PLA": (205, 60), "PETG": (245, 75), "ABS": (255, 95),
         "TPU": (225, 45), "ABS-PC": (260, 100)}
        if with_materials else {}
    )
    controller.heating_materials = tuple(controller.heating_profiles)
    controller.extruder = SimpleNamespace(heater=SimpleNamespace(max_temp=280))
    controller.heater_bed = SimpleNamespace(max_temp=120)
    controller.params = SimpleNamespace(variables={"clear_cooldown_temp": 135})
    controller._forge_shaper = lambda: None
    controller.last_action_time = -100
    controller.page = FEATHER.ScreenPage.CALIBRATION_CONFIRM
    feature, capture = feature_on_screen(controller, "calibration")
    feature.calibration_kind = kind
    controller._render_screen()
    return controller, feature, capture


def tap_calibration(controller, action):
    controller.reactor.now += 1
    controller._dispatch_action(action)
    controller._render_screen()


class ControllerSafetyTest(unittest.TestCase):
    def test_transport_completion_reaches_loaded_features_with_its_token(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.feature_manager = SimpleNamespace(notify=mock.Mock())
        controller._renderer_sent("3:17", 12.5)
        controller.feature_manager.notify.assert_called_once_with(
            "on_render_sent", "3:17", 12.5)

    def test_restart_redraw_keeps_active_joystick_and_current_cursor(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        capture = RenderCapture(controller.renderer)
        controller.reactor = Reactor()
        controller.print_state = FEATHER.PrintState.IDLE
        controller.page = FEATHER.ScreenPage.CONTROL_MOVE
        controller.move_mode = "joystick"
        controller._require_idle = lambda: None
        controller.toolhead = StatusObject({
            "position": (1., 2., 30., 0.), "homed_axes": "xyz"})
        controller.joystick = mock.Mock()
        controller.joystick.inertia.return_value = {"velocity": (10., 0., 0.)}
        controller.joystick_cursor = (MOVE_UI.JOYSTICK_XY.wire_id, 150, 200)
        controller.joystick_action = MOVE_UI.JOYSTICK_XY.wire_id
        controller.joystick_timer_active = True
        controller._stop_joystick = mock.Mock()
        controller._show_page = mock.Mock()
        controller._render_screen()
        capture.submitted.clear()
        capture.batches.clear()

        # As the renderer handles Typer's restart notice.
        controller._screen_root.restarted()
        controller._renderer_restarted()

        self.assertIn(controller.renderer.joystick_knob(150, 200)[1], capture.batches[-1])
        self.assertEqual(MOVE_UI.JOYSTICK_PAGE.state[MOVE_UI.MoveState.CURSOR],
                         controller.joystick_cursor)
        self.assertTrue(controller.joystick_timer_active)
        self.assertEqual(controller.joystick_action, MOVE_UI.JOYSTICK_XY.wire_id)
        controller._stop_joystick.assert_not_called()
        controller._show_page.assert_not_called()

    def test_home_dashboard_is_a_discoverable_declarative_page(self):
        self.assertIsInstance(HOME_PAGE.PAGE, UI.DeclarativePage)
        self.assertEqual(HOME_PAGE.PAGE.page_key, AppPage.HOME)
        self.assertFalse(HOME_PAGE.PAGE.show_back)
        available = set(
            action.wire_id for action in HOME_PAGE.PAGE.actions.values())
        for wire_id in (
                "nav.menu", "nav.heat", "nav.network", "nav.job",
                "home.last_job", "nav.filament", "nav.move"):
            self.assertIn(wire_id, available)

    def test_home_semantic_route_preserves_existing_navigation(self):
        controller = base_controller()
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller._cancel_delayed_tasks = mock.Mock()
        shown = []
        controller._show_page = shown.append

        action = controller._resolve_semantic_ui_action("nav.heat")
        controller._dispatch_semantic_ui_action(action)

        self.assertEqual(controller.heat_return_page, FEATHER.ScreenPage.IDLE_HOME)
        controller._cancel_delayed_tasks.assert_called_once_with()
        self.assertEqual(shown, [FEATHER.ScreenPage.CONTROL_HEAT])

    def test_declarative_navigation_rejects_non_controller_page_ids(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller._show_page = mock.Mock()

        with self.assertRaisesRegex(KeyError, "Unsupported application page"):
            controller._navigate_app_page(AppPage.HOME)

        controller._show_page.assert_not_called()

    def test_declarative_navigation_accepts_move_mode_route(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.move_mode = "joystick"
        controller._stop_joystick = mock.Mock()
        controller._render_move = mock.Mock()

        controller._navigate_app_page(AppPage.MOVE_STEP)

        self.assertEqual(controller.move_mode, "step")
        controller._stop_joystick.assert_called_once_with()
        controller._render_move.assert_called_once_with()

    def test_screen_transition_rejects_declarative_page_identity(self):
        controller = ScenarioController.__new__(ScenarioController)

        with self.assertRaisesRegex(TypeError, "ScreenPage"):
            controller._show_page(AppPage.HOME)

    def test_home_cards_register_navigation_without_icon_font(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller._last_dashboard = None
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller.renderer = FEATHER.FeatherRenderer()
        controller.reactor = Reactor()
        controller.extruder = StatusObject(
            {"temperature": 20.0, "target": 0.0})
        controller.heater_bed = StatusObject(
            {"temperature": 21.0, "target": 0.0})
        controller.toolhead = StatusObject({"homed_axes": "xyz"})
        controller.network_status = {
            "mode": "ETHERNET", "ssid": "", "ip": "192.168.2.124"}
        controller.last_job_name = "NONE"
        controller._current_material = lambda: "PLA"
        controller._read_text = lambda _path: ""
        batches = RenderCapture(controller.renderer).batches

        controller._render_screen()

        drawing = "\n".join(batches[0])
        self.assertNotIn("Typicons", drawing)
        shown = shown_actions(controller._screen_root)
        for action in (
                "nav.menu", "nav.heat", "nav.network", "nav.job",
                "home.last_job", "nav.filament", "nav.move"):
            self.assertIn(action, shown)

    def test_move_caution_loads_existing_auto_bed_profile(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.gcode = GCodeRecorder()
        controller.bed_mesh = StatusObject({
            "profile_name": "", "profiles": {"auto": {"points": []}}})
        controller.move_caution_acknowledged = False
        controller._require_idle = lambda: None
        controller._stop_joystick = lambda: None
        controller._render_move = lambda: None
        notices = []
        controller._toast = notices.append

        controller._handle_move_command(MOVE_UI.CAUTION_AUTO)

        self.assertEqual(
            controller.gcode.commands, ["BED_MESH_PROFILE LOAD=auto"])
        self.assertTrue(controller.move_caution_acknowledged)
        self.assertEqual(len(notices), 1)

    def test_move_caution_can_unload_active_bed_profile(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.gcode = GCodeRecorder()
        controller.move_caution_acknowledged = False
        controller._require_idle = lambda: None
        controller._stop_joystick = lambda: None
        rendered = []
        controller._render_move = lambda: rendered.append(True)
        notices = []
        controller._toast = notices.append

        controller._handle_move_command(MOVE_UI.CAUTION_UNLOAD)

        self.assertEqual(controller.gcode.commands, ["BED_MESH_CLEAR"])
        self.assertTrue(controller.move_caution_acknowledged)
        self.assertEqual(rendered, [True])
        self.assertEqual(len(notices), 1)

    def test_move_caution_dismissal_resets_after_z_becomes_safe(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.bed_mesh = StatusObject({
            "profile_name": "", "profiles": {"auto": {"points": []}}})
        controller.move_caution_acknowledged = False
        low = (0.0, 0.0, 4.99, True, True, True)
        safe = (0.0, 0.0, 5.0, True, True, True)

        self.assertEqual(controller._move_caution_state(low, 0),
                         (True, "available"))
        controller.move_caution_acknowledged = True
        self.assertEqual(controller._move_caution_state(low, 0),
                         (False, None))
        self.assertEqual(controller._move_caution_state(safe, 0),
                         (False, None))
        self.assertFalse(controller.move_caution_acknowledged)
        self.assertEqual(controller._move_caution_state(low, 0),
                         (True, "available"))

    def test_every_page_routes_to_a_renderer(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller.renderer = FEATHER.FeatherRenderer()
        called = []
        routes = {
            FEATHER.ScreenPage.MAIN_MENU: "_render_main_menu",
            FEATHER.ScreenPage.CONTROL_HOME: "_render_control_home",
            FEATHER.ScreenPage.FILE_BROWSER: "_render_file_browser",
            FEATHER.ScreenPage.CALIBRATION_HOME: "_render_calibration_home",
            FEATHER.ScreenPage.CALIBRATION_GUIDE: "_render_calibration_guide",
            FEATHER.ScreenPage.EXTRUDER_CALIBRATION:
                "_render_extruder_calibration",
            FEATHER.ScreenPage.CALIBRATION_Z: "_render_z_summary",
            FEATHER.ScreenPage.Z_OFFSET_SUMMARY: "_render_z_summary",
            FEATHER.ScreenPage.Z_OFFSET_PAPER_BRIEFING: "_render_z_paper_briefing",
            FEATHER.ScreenPage.Z_OFFSET_PAPER: "_render_z_paper",
            FEATHER.ScreenPage.SAFE_Z_BRIEFING: "_render_safe_z_briefing",
            FEATHER.ScreenPage.SAFE_Z_CALIBRATION: "_render_safe_z",
            FEATHER.ScreenPage.LIVE_Z_OFFSET: "_render_live_z_offset",
            FEATHER.ScreenPage.CALIBRATION_PROGRESS: "_render_calibration_progress",
            FEATHER.ScreenPage.CALIBRATION_RESULT: "_render_calibration_result",
            FEATHER.ScreenPage.SETTINGS: "_render_settings",
            FEATHER.ScreenPage.MOD_SETTINGS: "_render_mod_settings",
            FEATHER.ScreenPage.PARAMETER_OPTIONS: "_render_parameter_options",
            FEATHER.ScreenPage.MOD_VALUE: "_render_mod_value",
            FEATHER.ScreenPage.WIFI_PASSWORD: "_render_keyboard",
            FEATHER.ScreenPage.NETWORK_PROGRESS: "_render_network_progress",
        }
        feature_pages = {
            page for spec in FEATHER.FEATURE_SPECS for page in spec.pages
        }

        class Feature:
            def page_content(self, page):
                return None

            def write_page_values(self, page):
                pass

            def render(self, page):
                getattr(controller, routes[page])()

        class FeatureManager:
            def owner_name(self, page):
                return "test" if page in feature_pages else None

            def get_for_page(self, page):
                return Feature()

        controller.feature_manager = FeatureManager()
        for method in set(routes.values()):
            setattr(controller, method,
                    lambda method=method, **kwargs: called.append(method))
        controller._ensure_file_entries = lambda: None
        # Declarative pages are the screen content themselves.
        contents = {
            FEATHER.ScreenPage.IDLE_HOME: "_home_content",
            FEATHER.ScreenPage.CONTROL_HEAT: "_heat_content",
            FEATHER.ScreenPage.PRINTING: "_print_content",
            FEATHER.ScreenPage.PAUSED: "_print_content",
            FEATHER.ScreenPage.RECOVERY_PROMPT: "_recovery_content",
            FEATHER.ScreenPage.RECOVERY_CONFIRM: "_recovery_content",
            FEATHER.ScreenPage.OPERATION_CANCEL: "_cancel_content",
        }
        for method in contents.values():
            setattr(controller, method, lambda method=method: (
                called.append(method), (controller._page_surface, None, False))[1])
        controller._write_dashboard = lambda eventtime: False
        controller._write_heat_values = lambda eventtime: False
        controller._write_print_values = lambda eventtime, due: None
        controller._write_recovery_values = lambda: None
        controller._write_cancel_values = lambda: None
        controller.reactor = Reactor()
        routes.update(contents)
        for page, method in routes.items():
            called[:] = []
            controller._show_page(page)
            self.assertEqual(called, [method], page)

    def test_active_print_keeps_menu_available_on_home_page(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.print_state = FEATHER.PrintState.PRINTING
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        drawing = []

        def render_home():
            commands = controller.renderer.begin_page("Home")
            commands += controller.renderer.button(
                "nav.menu", 648, 9, 132, 38, "MENU")
            drawing.extend(commands)

        paint_home(controller, render_home)
        controller.reactor = Reactor()

        controller._show_page(FEATHER.ScreenPage.IDLE_HOME)

        self.assertIsNone(controller.renderer._header_action)
        self.assertIn("nav.menu", "\n".join(drawing))
        self.assertNotIn("global.abort", "\n".join(drawing))

    def test_safety_composes_armed_pages_and_global_printer_activity(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.page = FEATHER.ScreenPage.MAIN_MENU
        controller.print_state = FEATHER.PrintState.IDLE
        controller.print_stats = StatusObject({"state": "standby"})
        controller.idle_timeout = StatusObject({"state": "Ready"})
        controller.temperature_wait = type(
            "Wait", (), {"variables": {"active": False}})()
        controller.extruder = StatusObject({"target": 0.0})
        controller.heater_bed = StatusObject({"target": 0.0})
        controller.motion_report = StatusObject({
            "live_velocity": 0.0, "live_extruder_velocity": 0.0})
        controller.toolhead = StatusObject({"homed_axes": ""})
        controller.joystick_stream = type(
            "Stream", (), {"active": False})()
        controller.joystick_action = None

        class Mutex:
            busy = False

            def test(self):
                return self.busy

        mutex = Mutex()
        controller.gcode = type("GCode", (), {
            "get_mutex": lambda self: mutex,
        })()

        for state in ("standby", "complete", "cancelled", "error"):
            controller.print_stats.status["state"] = state
            self.assertFalse(
                controller._safety_decision().visible, state)

        controller.print_stats.status["state"] = "paused"
        self.assertTrue(controller._safety_decision().visible)

        controller.print_stats.status["state"] = "printing"
        self.assertTrue(controller._safety_decision().visible)
        self.assertFalse(controller._safety_decision(
            FEATHER.ScreenPage.IDLE_HOME).visible)

        controller.print_stats.status["state"] = "standby"
        mutex.busy = True
        self.assertFalse(controller._safety_decision().visible)
        mutex.busy = False

        controller.idle_timeout.status["state"] = "Printing"
        self.assertFalse(controller._safety_decision().visible)
        controller.idle_timeout.status["state"] = "Ready"

        controller.temperature_wait.variables["active"] = True
        self.assertTrue(controller._safety_decision().visible)
        controller.temperature_wait.variables["active"] = False

        controller.extruder.status["target"] = 180.0
        self.assertTrue(controller._safety_decision().visible)
        controller.extruder.status["target"] = 0.0

        controller.motion_report.status["live_velocity"] = 25.0
        self.assertTrue(controller._safety_decision().visible)
        controller.motion_report.status["live_velocity"] = 0.0

        controller.joystick_stream.active = True
        self.assertTrue(controller._safety_decision().visible)
        controller.joystick_stream.active = False

        self.assertFalse(controller._safety_decision(
            FEATHER.ScreenPage.CONTROL_MOVE).visible)
        controller.toolhead.status["homed_axes"] = "x"
        move = controller._safety_decision(FEATHER.ScreenPage.CONTROL_MOVE)
        self.assertTrue(move.visible)
        self.assertEqual(move.armed_reasons, ("homed-motion-controls",))
        self.assertTrue(controller._safety_decision(
            FEATHER.ScreenPage.CONTROL_HEAT).visible)
        self.assertFalse(controller._safety_decision(
            FEATHER.ScreenPage.FILE_CONFIRM).visible)

    def test_active_process_shows_abort_except_on_home_and_the_file_toolbar(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.page = FEATHER.ScreenPage.MAIN_MENU
        controller.print_state = FEATHER.PrintState.PRINTING
        controller.print_stats = StatusObject({"state": "printing"})

        for page in FEATHER.ScreenPage:
            decision = controller._safety_decision(page)
            self.assertEqual(decision.visible,
                             page not in (FEATHER.ScreenPage.IDLE_HOME, FEATHER.ScreenPage.FILE_BROWSER), page)

    def test_feature_armed_policy_failure_is_fail_safe(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.page = FEATHER.ScreenPage.SETTINGS
        controller.print_state = FEATHER.PrintState.IDLE
        controller.feature_manager = type("Manager", (), {
            "safety_active_reasons": lambda self, eventtime: (),
            "safety_armed_reasons": lambda self, page, eventtime: (
                (_ for _ in ()).throw(ValueError("bad feature state"))),
        })()

        with mock.patch.object(FEATHER.logging, "exception") as logged:
            decision = controller._safety_decision()
            controller._safety_decision()

        self.assertTrue(decision.visible)
        self.assertEqual(decision.armed_reasons,
                         ("feature-policy-error",))
        logged.assert_called_once()

    def test_short_gcode_state_does_not_flash_abort(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.page = FEATHER.ScreenPage.MAIN_MENU
        controller.print_state = FEATHER.PrintState.IDLE
        controller.print_stats = StatusObject({"state": "standby"})
        controller.idle_timeout = StatusObject({"state": "Ready"})
        controller.command_depth = 0
        controller.busy_message = None

        class Mutex:
            busy = False

            def test(self):
                return self.busy

        mutex = Mutex()
        controller.gcode = type("GCode", (), {
            "get_mutex": lambda self: mutex,
        })()
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches

        def render_menu():
            controller.renderer.send(
                controller.renderer.begin_page("Menu", back=True))

        controller._render_main_menu = render_menu
        render_menu()
        self.assertNotIn("global.abort", controller.renderer._buttons)
        batch_count = len(batches)

        # Klipper briefly reports both of these for ordinary bookkeeping
        # commands. They are not an emergency-operation contract.
        mutex.busy = True
        controller.idle_timeout.status["state"] = "Printing"
        self.assertFalse(controller._refresh_emergency_stop())
        self.assertNotIn("global.abort", controller.renderer._buttons)
        self.assertEqual(len(batches), batch_count)

        mutex.busy = False
        controller.idle_timeout.status["state"] = "Ready"
        lease = controller._ensure_safety_registry().activity(
            "explicit-operation")
        self.assertTrue(controller._refresh_emergency_stop())
        self.assertIn("global.abort", controller.renderer._buttons)

        lease.release()
        self.assertTrue(controller._refresh_emergency_stop())
        self.assertNotIn("global.abort", controller.renderer._buttons)
        self.assertNotIn("global.abort", "\n".join(batches[-1]))

    def test_dashboard_refresh_redraws_only_changed_panel(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller.renderer = FEATHER.FeatherRenderer()
        controller.reactor = Reactor()
        batches = RenderCapture(controller.renderer).batches
        controller.extruder = StatusObject({"temperature": 20.0, "target": 0.0})
        controller.heater_bed = StatusObject({"temperature": 21.0, "target": 0.0})
        controller.toolhead = StatusObject({"homed_axes": ""})
        controller.network_status = {"mode": "ETHERNET", "ssid": "",
                                     "signal": "", "ip": "192.168.2.124"}
        controller.last_job_name = "NONE"
        controller.filament_material = "PLA"
        controller._last_dashboard = None
        controller._read_text = lambda path: ""

        with mock.patch.object(
                HOME_STATE.time, "strftime", return_value="20:00"):
            controller._render_screen()
            initial_state = controller._last_dashboard
            controller.extruder.status["temperature"] = 22.0
            controller._update_dashboard(101)

        self.assertEqual(len(batches), 2)
        update = "\n".join(batches[1])
        self.assertIn('-t "22 / 0 C"', update)
        for unchanged in (
                '21 / 0 C', 'ETHERNET', '192.168.2.124',
                'NO ACTIVE JOB', 'READY', 'MENU'):
            self.assertNotIn(unchanged, update)
        self.assertNotIn("--batch clear-hitboxes", update)
        self.assertNotIn("--batch hitbox", update)
        self.assertNotIn("--batch button", update)
        self.assertEqual(controller._last_dashboard.nozzle, 22)
        self.assertEqual(
            controller._last_dashboard._replace(nozzle=initial_state.nozzle),
            initial_state)

    def test_dashboard_worst_case_content_is_bounded(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller.print_state = FEATHER.PrintState.PREPARING
        controller.renderer = FEATHER.FeatherRenderer()
        controller.reactor = Reactor()
        capture = RenderCapture(controller.renderer)
        batches = capture.batches
        controller.extruder = StatusObject(
            {"temperature": 299.0, "target": 300.0})
        controller.heater_bed = StatusObject(
            {"temperature": 129.0, "target": 130.0})
        controller.toolhead = StatusObject({"homed_axes": "xyz"})
        controller.network_status = {
            "mode": "WIFI", "ssid": "VERY-LONG-WIRELESS-NETWORK-NAME",
            "signal": "100%", "ip": "255.255.255.255",
        }
        controller.last_job_name = (
            "THIS-IS-A-VERY-LONG-PREVIOUS-PRINT-FILENAME.gcode")
        controller._current_material = (
            lambda: "CARBON-FIBER-POLYCARBONATE")
        controller.print_stats = StatusObject({
            "state": "printing", "print_duration": 359999.0,
            "info": {"current_layer": 9999, "total_layer": 9999},
        })
        controller.virtual_sdcard = type("VirtualSD", (), {
            "is_active": lambda self: True,
            "file_path": lambda self:
                "/data/THIS-IS-A-VERY-LONG-PRINT-FILENAME-FOR-UI.gcode",
        })()
        controller._print_progress = lambda eventtime, stats: 1.0
        controller._print_time_values = (
            lambda eventtime, stats, progress: (359999.0, 359999.0))
        controller.operation_context = StatusObject({
            "context_types": ("print",),
            "context_path": ("Print",),
            "current_state": "CALIBRATING AND PREPARING PRINT SURFACE",
            "revision": 1,
        })
        controller._last_dashboard = None
        controller._read_text = lambda path: ""

        controller._render_screen()

        drawing = "\n".join("\n".join(batch) for batch in batches)
        for value in (
                "CARBON-FIBER-POLYCARBONATE",
                "VERY-LONG-WIRELESS-NETWORK-NAME",
                "100% //"):
            command = next(
                line for line in drawing.splitlines() if value in line)
            self.assertIn("--truncate", command)
            match = re.search(r"--max-width ([0-9]+)", command)
            self.assertIsNotNone(match)
            self.assertGreater(int(match.group(1)), 0)
            self.assertLessEqual(int(match.group(1)), UI.SCREEN_WIDTH)

        from ui.font_metrics import get_font_metrics
        progress = next(text for text in capture.latest.texts if "100% //" in text.value)
        self.assertIn("4d 03:59:59 / 4d 03:59:59", progress.value)
        self.assertLessEqual(
            get_font_metrics().text_width(progress.value, progress.font),
            progress.max_width)


    def test_calibration_menu_paginates_available_workflows(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        RenderCapture(controller.renderer)
        controller.params = type("Params", (), {
            "variables": {"z_offset": 0.125}})()

        controller._render_calibration_home()
        self.assertIn("cal.mesh", controller.renderer._buttons)
        self.assertIn("cal.next", controller.renderer._buttons)
        self.assertNotIn("cal.prev", controller.renderer._buttons)

        controller.calibration_page = 1
        controller._render_calibration_home()
        for action in ("cal.extruder", "cal.shaper", "cal.axes"):
            self.assertIn(action, controller.renderer._buttons)
        self.assertIn("cal.prev", controller.renderer._buttons)

        controller.calibration_page = 2
        controller._render_calibration_home()
        for action in ("cal.pid_bed", "cal.pid_extruder"):
            self.assertIn(action, controller.renderer._buttons)
        self.assertIn("cal.prev", controller.renderer._buttons)
        self.assertNotIn("cal.next", controller.renderer._buttons)

    def test_extruder_opens_guided_workflow_and_axes_keeps_measurement_guide(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        controller._require_idle = lambda: None
        pages = []
        controller._show_page = pages.append
        extruder_started = []
        controller._start_extruder_calibration = (
            lambda: extruder_started.append(True))

        controller._handle_calibration_action("cal.extruder")
        self.assertEqual(extruder_started, [True])

        controller._handle_calibration_action("cal.axes")
        self.assertEqual(pages[-1], FEATHER.ScreenPage.CALIBRATION_GUIDE)

    def test_pid_confirmation_updates_the_target_when_material_changes(self):
        for kind, first, alternative in (("pid_bed", "60 C", "75 C"),
                                         ("pid_extruder", "205 C", "245 C")):
            with self.subTest(kind=kind):
                controller, feature, capture = calibration_confirmation(kind)
                self.assertTrue(capture.latest.has_text(first))
                self.assertNotIn("cal.clean.skip", shown_actions(controller._screen_root))

                tap_calibration(controller, "cal.material.PETG")

                self.assertEqual(feature.calibration_material, "PETG")
                self.assertTrue(capture.latest.has_text(alternative))

    def test_pid_workflows_use_supported_macros(self):
        cases = (
            ("pid_bed",
             ["PID_TUNE_BED TEMPERATURE=70", "M140 S0", "_SCHEDULE_MOTOR_OFF"]),
            ("pid_extruder",
             ["PID_TUNE_EXTRUDER TEMPERATURE=250", "M104 S0", "_SCHEDULE_MOTOR_OFF"]),
        )
        for kind, expected in cases:
            with self.subTest(kind=kind):
                controller = ScenarioController.__new__(ScenarioController)
                controller.calibration_kind = kind
                controller.calibration_material = "PETG"
                controller.calibration_error = None
                controller.calibration_cancelled = False
                controller.gcode = GCodeRecorder()
                controller._require_idle = lambda: None
                controller._limited_preheat = lambda material: (250, 70)
                pages = []
                controller._show_page = pages.append

                controller._run_calibration(0)

                self.assertEqual(controller.gcode.commands, expected)
                self.assertEqual(
                    pages, [FEATHER.ScreenPage.CALIBRATION_RESULT])

    def test_tuning_result_can_save_or_return_without_saving(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        capture = RenderCapture(controller.renderer)
        controller.calibration_kind = "shaper"
        controller.calibration_error = None
        controller.calibration_cancelled = False

        controller._render_calibration_result()

        self.assertTrue(capture.latest.has_action('cal.tuning.discard'))
        self.assertTrue(capture.latest.has_action('cal.tuning.save'))
        restarts = []
        pages = []
        controller._restart_klipper = restarts.append
        controller._show_page = pages.append
        controller._handle_calibration_action("cal.tuning.save")
        self.assertEqual(restarts, ["SAVE_CONFIG"])

        controller._handle_calibration_action("cal.tuning.discard")
        self.assertEqual(pages, [FEATHER.ScreenPage.CALIBRATION_HOME])


    def test_z_offset_summary_registers_all_positions(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.toolhead = StatusObject({"homed_axes": "xyz"})
        controller.renderer = FEATHER.FeatherRenderer()
        RenderCapture(controller.renderer)
        controller.z_calibration = ZCalibrationSession()
        controller.z_calibration.begin(
            0.125, None, "adaptive", -0.25, True)

        root = z_page_screen(controller, FEATHER.ScreenPage.Z_OFFSET_SUMMARY)

        zones = ("front_left", "front_right", "center", "rear_left", "rear_right")
        regions = root.shown_input()["base"]
        rectangles = [next(region[1:5] for region in regions if region[0] == Z_ACTIONS.ZONE_ACTIONS[zone].wire_id)
                      for zone in zones]
        for index, rectangle in enumerate(rectangles):
            for other in rectangles[index + 1:]:
                self.assertFalse(UI.rectangles_overlap(rectangle, other))

    def test_z_paper_controls_are_disabled_until_probe_or_manual_start(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.toolhead = StatusObject({
            "axis_minimum": (-125, -125, -10),
            "axis_maximum": (125, 125, 230),
        })
        controller.renderer = FEATHER.FeatherRenderer()
        RenderCapture(controller.renderer)
        controller.reactor = Reactor()
        controller.z_calibration = ZCalibrationSession()
        controller.z_calibration.begin(0.0, None, "", -0.25, False)
        controller.z_calibration.choose_zone("center")

        shown = shown_actions(z_page_screen(controller, FEATHER.ScreenPage.Z_OFFSET_PAPER))

        self.assertIn(Z_ACTIONS.MOVE_SAFE_HALF.wire_id, shown)
        for action in (Z_ACTIONS.CLOSER, Z_ACTIONS.FARTHER, Z_ACTIONS.RESET, Z_ACTIONS.ACCEPT):
            self.assertNotIn(action.wire_id, shown)

    def test_safe_z_pages_explain_measurement_and_gate_adjustment_until_probe(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.toolhead = StatusObject({
            "axis_minimum": (-125, -125, -10),
            "axis_maximum": (125, 125, 230),
        })
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        controller.z_calibration = ZCalibrationSession()
        controller.z_calibration.begin(
            0.0, None, "", -0.25, False, safe_z=8.0)

        briefing = shown_actions(z_page_screen(controller, FEATHER.ScreenPage.SAFE_Z_BRIEFING))
        self.assertEqual(
            controller._safe_z_briefing_ui_state()[
                z_offset_ui.SafeBriefingState.CURRENT], 8.0)
        self.assertIn(Z_ACTIONS.SAFE_SKIP.wire_id, briefing)
        self.assertIn(Z_ACTIONS.SAFE_CALIBRATE.wire_id, briefing)

        root = z_page_screen(controller, FEATHER.ScreenPage.SAFE_Z_CALIBRATION)
        before_probe = shown_actions(root)
        adjust = (Z_ACTIONS.SAFE_LOWER, Z_ACTIONS.SAFE_HIGHER, Z_ACTIONS.SAFE_SAVE)
        self.assertIn(Z_ACTIONS.SAFE_PROBE.wire_id, before_probe)
        for action in adjust:
            self.assertNotIn(action.wire_id, before_probe)

        controller.z_calibration.set_safe_z_trigger(-0.4)
        root.paint()
        self.assertIn("4.600 MM", "\n".join(batches[-1]))
        for action in adjust:
            self.assertIn(action.wire_id, shown_actions(root))

    def test_live_z_offset_page_separates_saved_current_and_unsaved(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        controller.reactor = Reactor()
        controller.print_state = FEATHER.PrintState.PRINTING
        controller.print_stats = StatusObject({"state": "printing"})
        controller.toolhead = StatusObject({"homed_axes": "xyz"})
        controller.gcode_move = StatusObject(
            {"homing_origin": (0.0, 0.0, 0.635)})
        controller.params = type("Params", (), {
            "variables": {"z_offset": 0.125, "load_zoffset": 1}})()
        controller.live_z_step = 0.005
        controller.live_z_dialog = None
        controller.z_adjust_warning_threshold = 0.3
        controller.renderer.set_header_action("global.abort", "ABORT")

        controller._render_live_z_offset()

        drawing = "\n".join(batches[-1])
        self.assertIn("+0.125 mm", drawing)
        self.assertIn("+0.635 mm", drawing)
        self.assertIn("+0.510 mm", drawing)
        self.assertIn("global.abort", controller.renderer._buttons)
        self.assertIn("live_z.save", controller.renderer._buttons)
        self.assertFalse(UI.rectangles_overlap(
            controller.renderer._buttons["global.abort"][:4],
            controller.renderer._buttons["live_z.save"][:4]))

    def test_live_z_adjustment_labels_and_steps_fit_enabled_and_disabled_buttons(self):
        from ui.font_metrics import get_font_metrics
        from tests.visual_checks.composition_scenes import drawing_operations

        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        capture = RenderCapture(controller.renderer)
        controller.reactor = Reactor()
        controller.print_state = FEATHER.PrintState.PRINTING
        controller.print_stats = StatusObject({"state": "printing"})
        controller.gcode_move = StatusObject({"homing_origin": (0., 0., -.057)})
        controller.params = SimpleNamespace(variables={"z_offset": -.077})
        controller.live_z_dialog = None
        controller.z_adjust_warning_threshold = .3

        for enabled in (True, False):
            controller.toolhead = StatusObject({"homed_axes": "xyz" if enabled else ""})
            for step in (.005, .010, .050):
                with self.subTest(enabled=enabled, step=step):
                    controller.live_z_step = step
                    controller._render_live_z_offset()
                    frame = capture.latest
                    operations = drawing_operations(capture.batches[-1])
                    control_bounds = []
                    for label, sign, action in (
                            ("CLOSER", "-", "live_z.closer"),
                            ("FARTHER", "+", "live_z.farther"),
                            ("SAVE", None, "live_z.save")):
                        value = label if sign is None else "%s  %s%.3f" % (label, sign, step)
                        matches = [op for op in operations
                                   if op["type"] == "text" and op["value"] == value]
                        self.assertEqual(len(matches), 1, "Expected a complete single-line label: " + value)
                        text = matches[0]
                        bounds = min((Bounds(op["x"], op["y"], op["width"], op["height"])
                                      for op in operations if op["type"] == "fill"
                                      and op["x"] <= text["x"] < op["x"] + op["width"]
                                      and op["y"] <= text["y"] < op["y"] + op["height"]),
                                     key=lambda item: item.width * item.height)
                        width = controller.renderer.text_width(text["value"], text["font"])
                        metric = get_font_metrics().metric(text["font"])
                        self.assertLessEqual(width, text["max_width"])
                        self.assertFalse(text["wrap"])
                        self.assertGreaterEqual(text["x"] - width // 2, bounds.x)
                        self.assertLessEqual(text["x"] + width // 2, bounds.right)
                        self.assertGreaterEqual(text["y"] - metric.glyph_height // 2, bounds.y)
                        self.assertLessEqual(text["y"] + metric.glyph_height // 2, bounds.bottom)
                        self.assertEqual(frame.has_action(action), enabled if sign else True)
                        control_bounds.append((bounds.x, bounds.y, bounds.width, bounds.height))
                    gauge_label = frame.text("FORCE")
                    gauge = min((shape.bounds for shape in frame.shapes
                                 if shape.kind == "fill"
                                 and shape.bounds.x <= gauge_label.x < shape.bounds.right
                                 and shape.bounds.y <= gauge_label.y < shape.bounds.bottom),
                                key=lambda item: item.width * item.height)
                    for index, bounds in enumerate(control_bounds):
                        self.assertFalse(UI.rectangles_overlap(
                            bounds, (gauge.x, gauge.y, gauge.width, gauge.height)))
                        for other in control_bounds[index + 1:]:
                            self.assertFalse(UI.rectangles_overlap(bounds, other))

    def test_live_z_save_is_locked_while_mesh_compensation_is_active(self):
        from tests.test_bed_mesh_validation import Harness

        for mode in (0, 1):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                harness = Harness(directory, action=2, offset_mode=mode)
                harness.mod.variables['load_zoffset'] = 1
                harness.run('_CHECK_BED_MESH')
                controller = ScenarioController.__new__(ScenarioController)
                controller.renderer = FEATHER.FeatherRenderer()
                batches = RenderCapture(controller.renderer).batches
                controller.reactor = Reactor()
                controller.print_state = FEATHER.PrintState.PRINTING
                controller.print_stats = StatusObject({"state": "printing"})
                controller.toolhead = StatusObject({"homed_axes": "xyz"})
                controller.gcode_move = harness.move
                controller.params = harness.mod
                controller.mesh_check_macro = SimpleNamespace(
                    variables=harness.variables['gcode_macro _CHECK_BED_MESH'])
                controller.live_z_step = .01
                controller.live_z_dialog = None
                controller.z_offset_limit = 2.
                controller.z_adjust_warning_threshold = .5
                controller.live_z_limit_warned = True
                controller._run_blocking_gcode = lambda script, title: [
                    harness.execute(line) for line in script.splitlines()]
                messages = []
                controller._toast = messages.append

                controller._handle_live_z_action("live_z.farther")
                compensated = harness.offset
                self.assertIn("TEMPORARY", "\n".join(batches[-1]))
                # A disabled button has no touch target.
                self.assertNotIn("live_z.save", controller.renderer._buttons)
                with self.assertRaises(RuntimeError):
                    controller._handle_live_z_action("live_z.save")
                self.assertAlmostEqual(harness.offset, compensated)
                self.assertAlmostEqual(harness.mod.variables['z_offset'], .05)
                self.assertEqual(messages, [])

                harness.run('_STOP')
                self.assertAlmostEqual(harness.offset, .05)
                controller._handle_live_z_action("live_z.farther")
                controller._handle_live_z_action("live_z.save")
                self.assertIn("live_z.save", controller.renderer._buttons)
                self.assertEqual(len(messages), 1)
                harness.mod._reload()
                self.assertAlmostEqual(harness.mod.variables['z_offset'], .06)

                harness.run('_START_PRINT_PREPARE')
                harness.shifts = [-.3] * 5
                harness.run('_CHECK_BED_MESH')
                self.assertAlmostEqual(harness.offset, -.3 if mode else -.24)

    def test_live_z_offset_load_warning_has_explicit_choice(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        controller.reactor = Reactor()
        controller.print_state = FEATHER.PrintState.PAUSED
        controller.print_stats = StatusObject({"state": "paused"})
        controller.toolhead = StatusObject({"homed_axes": "xyz"})
        controller.gcode_move = StatusObject(
            {"homing_origin": (0.0, 0.0, 0.2)})
        controller.params = type("Params", (), {
            "variables": {"z_offset": 0.1, "load_zoffset": 0}})()
        controller.live_z_step = 0.01
        controller.live_z_dialog = "save"
        controller.z_adjust_warning_threshold = 0.3

        controller._render_live_z_offset()

        drawing = "\n".join(batches[-1])
        self.assertIn("live_z.save.no", drawing)
        self.assertIn("live_z.save.yes", drawing)
        self.assertNotIn("global.abort", controller.renderer._buttons)

    def test_weight_gauge_uses_history_and_expands_without_clamping(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.reactor = Reactor()
        controller.weight_sensor = StatusObject({
            "temperature": 100.0,
            "measured_min_temp": 80.0,
            "measured_max_temp": 120.0,
        })
        controller.z_weight_gauge = None

        controller._begin_z_weight_gauge()

        gauge = controller.z_weight_gauge
        self.assertEqual(gauge, {
            "initial": 100.0,
            "minimum": 80.0,
            "maximum": 120.0,
            "value": 100.0,
        })
        initial_commands = controller._z_weight_gauge_commands(0)
        initial_marker = next(
            line for line in initial_commands
            if "-s 58 2 -c b47aff" in line)
        self.assertFalse(any('-t "START"' in line
                             for line in initial_commands))
        self.assertFalse(any('-t "+80.0"' in line
                             for line in initial_commands))
        self.assertFalse(any('-t "+120.0"' in line
                             for line in initial_commands))

        controller.weight_sensor.status.update({
            "temperature": 160.0,
            "measured_max_temp": 160.0,
        })
        expanded_commands = controller._z_weight_gauge_commands(1)
        expanded_marker = next(
            line for line in expanded_commands
            if "-s 58 2 -c b47aff" in line)

        self.assertEqual(gauge["initial"], 100.0)
        self.assertEqual(gauge["minimum"], 80.0)
        self.assertEqual(gauge["maximum"], 160.0)
        self.assertEqual(gauge["value"], 160.0)
        self.assertNotEqual(initial_marker, expanded_marker)

        controller.weight_sensor.status.update({
            "temperature": 40.0,
            "measured_min_temp": 40.0,
        })
        controller._update_z_weight_gauge(2)
        self.assertEqual(gauge["minimum"], 40.0)
        self.assertEqual(gauge["maximum"], 160.0)
        self.assertEqual(gauge["initial"], 100.0)

    def test_weight_gauge_ignores_uninitialized_sensor_extrema(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.weight_sensor = StatusObject({
            "temperature": 0.0,
            "measured_min_temp": 99999999.0,
            "measured_max_temp": 0.0,
        })
        controller.z_weight_gauge = None

        controller._begin_z_weight_gauge()

        self.assertEqual(controller.z_weight_gauge, {
            "initial": 0.0,
            "minimum": 0.0,
            "maximum": 0.0,
            "value": 0.0,
        })

    def test_weight_gauge_displays_integer_but_keeps_sensor_precision(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.weight_sensor = StatusObject({
            "temperature": 0.0,
            "measured_min_temp": -200.0,
            "measured_max_temp": 9999.0,
        })
        controller.z_weight_gauge = None

        for value, expected in ((110.6, "111"), (-110.6, "-111"),
                                (9999.0, "9999"), (-0.2, "0")):
            with self.subTest(value=value):
                controller.weight_sensor.status["temperature"] = value
                frame = RenderFrame(
                    controller._z_weight_gauge_commands(0),
                    controller.renderer)
                reading = frame.text(
                    " " + expected if expected.startswith("-") else expected)
                panel = max((shape.bounds for shape in frame.shapes
                             if shape.kind == "stroke"),
                            key=lambda bounds: bounds.width)
                visible_center = reading.x + (
                    controller.renderer.font_advance(reading.font) // 2
                    if expected.startswith("-") else 0)
                self.assertEqual(visible_center, panel.x + panel.width // 2)
                self.assertLessEqual(
                    controller.renderer.text_width(expected, reading.font),
                    panel.width - 12)
                self.assertEqual(controller.z_weight_gauge["value"], value)

    def test_weight_gauge_turns_red_only_above_four_hundred(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        self.assertTrue(controller.renderer.set_theme("SYNTH"))
        primary = controller.renderer.color(UI.ThemeColor.PRIMARY)
        danger_color = controller.renderer.color(UI.ThemeColor.DANGER)
        controller.reactor = Reactor()
        controller.weight_sensor = StatusObject({
            "temperature": 400.0,
            "measured_min_temp": 0.0,
            "measured_max_temp": 400.0,
        })
        controller.z_weight_gauge = None

        normal = controller._z_weight_gauge_commands(0)
        self.assertTrue(
            any("-c %s" % primary in line for line in normal))
        self.assertFalse(
            any("-c %s" % danger_color in line for line in normal))

        controller.weight_sensor.status.update({
            "temperature": 401.0,
            "measured_max_temp": 401.0,
        })
        danger = controller._z_weight_gauge_commands(1)
        self.assertTrue(
            any("-c %s" % danger_color in line for line in danger))

    def test_optional_cleaning_switches_to_cooldown_and_keeps_the_material(self):
        for kind in ("screws", "z"):
            with self.subTest(kind=kind):
                controller, feature, capture = calibration_confirmation(kind)
                tap_calibration(controller, "cal.material.PETG")
                self.assertTrue(capture.latest.has_text("245 C"))
                self.assertTrue(capture.latest.has_text("75 C"))

                tap_calibration(controller, "cal.clean.skip")

                self.assertFalse(feature.calibration_clean_nozzle)
                self.assertEqual(feature.calibration_material, "PETG")
                self.assertTrue(capture.latest.has_text("135 C"))
                self.assertFalse(capture.latest.has_text("75 C"))

                controller.params.variables["clear_cooldown_temp"] = 165
                controller._render_screen()
                self.assertTrue(capture.latest.has_text("165 C"))

                tap_calibration(controller, "cal.material.PETG")
                self.assertTrue(feature.calibration_clean_nozzle)
                self.assertTrue(capture.latest.has_text("245 C"))

    def test_mesh_confirmation_exposes_every_configured_material(self):
        controller, feature, capture = calibration_confirmation("mesh")
        actions = shown_actions(controller._screen_root)
        self.assertTrue({f"cal.material.{material}" for material in controller.heating_materials} <= actions)
        self.assertNotIn("cal.clean.skip", actions)
        tap_calibration(controller, "cal.material.ABS-PC")
        self.assertEqual(feature.calibration_material, "ABS-PC")
        self.assertTrue(capture.latest.has_text("260 C"))

    def test_empty_heating_only_allows_starting_after_an_available_skip(self):
        for kind in ("mesh", "pid_bed", "pid_extruder", "screws", "z"):
            with self.subTest(kind=kind):
                controller, feature, _ = calibration_confirmation(kind, with_materials=False)
                actions = shown_actions(controller._screen_root)
                self.assertNotIn("cal.confirm", actions)
                self.assertFalse(any(action.startswith("cal.material.") for action in actions))
                if kind in ("screws", "z"):
                    self.assertIn("cal.clean.skip", actions)
                    tap_calibration(controller, "cal.clean.skip")
                    self.assertFalse(feature.calibration_clean_nozzle)
                    self.assertIn("cal.confirm", shown_actions(controller._screen_root))
                else:
                    self.assertNotIn("cal.clean.skip", actions)

    def test_screw_calibration_marks_only_current_phase_with_accent(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.calibration_kind = "screws"
        controller.calibration_clean_nozzle = True
        controller.calibration_repeat_probe = False

        controller._calibration_stage_commands("CALIBRATION: STARTING")

        with mock.patch.object(
                controller.renderer, "text",
                wraps=controller.renderer.text) as text:
            controller._calibration_stage_commands("BED SCREWS: HEATING")

        colors = dict((call.args[2], call.args[3])
                      for call in text.call_args_list)
        self.assertEqual(colors["PREP"], UI.ThemeColor.PRIMARY)
        self.assertEqual(colors["HEAT"], UI.ThemeColor.BRIGHT)
        for stage in ("CLEAN", "PROBE", "DONE"):
            self.assertEqual(colors[stage], UI.ThemeColor.TEXT)

    def test_mesh_progress_uses_current_state_not_context_path(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.calibration_kind = "mesh"

        controller._calibration_stage_commands("CALIBRATION: STARTING")
        with mock.patch.object(
                controller.renderer, "text",
                wraps=controller.renderer.text) as text:
            controller._calibration_stage_commands(
                "BED LEVEL -> BED MESH -> NOZZLE CLEANING -> CLEANING", {
                    "context_path": (
                        "Bed Level", "Bed Mesh", "Nozzle Cleaning"),
                    "current_state": "CLEANING",
                })

        colors = dict((call.args[2], call.args[3])
                      for call in text.call_args_list)
        self.assertEqual(colors["PREP"], UI.ThemeColor.PRIMARY)
        self.assertEqual(colors["CLEAN"], UI.ThemeColor.BRIGHT)
        self.assertEqual(colors["LEVEL"], UI.ThemeColor.TEXT)

    def test_mesh_progress_does_not_regress_during_post_clean_cooling(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.calibration_kind = "mesh"
        operation = {
            "context_path": ("Bed Level", "Bed Mesh", "Nozzle Cleaning"),
            "current_state": None,
        }

        def active_phase(state):
            operation["current_state"] = state
            with mock.patch.object(
                    controller.renderer, "text",
                    wraps=controller.renderer.text) as text:
                controller._calibration_stage_commands("", operation)
            return next(
                call.args[2] for call in text.call_args_list
                if call.args[3] == UI.ThemeColor.BRIGHT)

        self.assertEqual([
            active_phase("HEATING NOZZLE"),
            active_phase("CLEANING"),
            active_phase("COOLING NOZZLE"),
            active_phase("LEVELING"),
        ], ["HEAT", "CLEAN", "CLEAN", "LEVEL"])

    def test_context_name_without_state_does_not_advance_progress(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.calibration_kind = "mesh"

        with mock.patch.object(
                controller.renderer, "text",
                wraps=controller.renderer.text) as text:
            controller._calibration_stage_commands("BED LEVEL", {
                "context_path": ("Bed Level",),
                "current_state": None,
            })

        colors = dict((call.args[2], call.args[3])
                      for call in text.call_args_list)
        self.assertEqual(colors["PREP"], UI.ThemeColor.BRIGHT)
        self.assertEqual(colors["LEVEL"], UI.ThemeColor.TEXT)

    def test_skipped_and_pending_calibration_phases_use_distinct_colors(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.calibration_kind = "mesh"

        controller._calibration_stage_commands("CALIBRATION: STARTING")
        with mock.patch.object(
                controller.renderer, "text",
                wraps=controller.renderer.text) as text:
            controller._calibration_stage_commands(
                "BED LEVEL -> BED MESH -> NOZZLE CLEANING -> HEATING NOZZLE")

        colors = dict((call.args[2], call.args[3])
                      for call in text.call_args_list)
        self.assertEqual(colors["PREP"], UI.ThemeColor.PRIMARY)
        self.assertEqual(colors["HOME"], UI.ThemeColor.DIM)
        self.assertEqual(colors["HEAT"], UI.ThemeColor.BRIGHT)
        labels = [call.args[2] for call in text.call_args_list]
        self.assertNotIn("SKIPPED", labels)
        self.assertNotIn("PENDING", labels)
        self.assertNotIn("ACTIVE", labels)

    def test_cancelable_calibration_offers_context_cancel_and_global_abort(self):
        for kind in ("screws", "mesh", "z"):
            with self.subTest(kind=kind):
                controller = ScenarioController.__new__(ScenarioController)
                controller.renderer = FEATHER.FeatherRenderer()
                controller.calibration_kind = kind
                controller.calibration_repeat_probe = False
                controller.calibration_clean_nozzle = True
                controller.calibration_cancel_requested = False
                controller.operation_context = type("Contexts", (), {
                    "get_status": lambda self, eventtime: {
                        "context_path": ("Calibration",),
                        "current_state": "HEATING NOZZLE",
                        "cancel_available": True,
                        "cancel_pending": False,
                        "cancel_target_name": "Calibration",
                        "revision": 1,
                    }})()
                controller.reactor = Reactor()
                RenderCapture(controller.renderer)
                controller.renderer.set_header_action("global.abort", "ABORT")

                controller._render_calibration_progress()

                self.assertIn(
                    "cal.cancel", controller.renderer._buttons)
                self.assertEqual(
                    controller.renderer._buttons["cal.cancel"][5],
                    "danger")
                self.assertIn("global.abort", controller.renderer._buttons)

    def test_z_preparation_leaves_safe_height_and_tared_load_cell(self):
        for clean in (True, False):
            with self.subTest(clean=clean):
                controller = ScenarioController.__new__(ScenarioController)
                controller.reactor = Reactor()
                controller.gcode = GCodeRecorder()
                controller.toolhead = StatusObject({
                    "homed_axes": "xyz", "position": (0., 0., 2., 0.),
                    "axis_minimum": (-125, -125, -10),
                    "axis_maximum": (125, 125, 230),
                })
                controller.calibration_material = "ABS-PC"
                controller._limited_preheat = lambda material: (270, 105)
                controller.params = SimpleNamespace(variables={
                    "clear_cooldown_temp": 120, "safe_z": 12.5})
                controller.calibration_clean_nozzle = clean
                motion = attach_z_motion(controller)
                motion.run("SET_GCODE_OFFSET Z=3\nG92 Z30\nG91")
                nozzle = SimpleNamespace(target=0., temperature=25.)
                tare_state = []

                def set_target(gcmd):
                    nozzle.target = gcmd.get_float("S")

                def wait_temperature(gcmd):
                    nozzle.target = nozzle.temperature = gcmd.get_float("VALUE")

                def tare(gcmd):
                    tare_state.append((motion.toolhead.position[2], nozzle.temperature))

                motion.gcode.register_command("M104", set_target)
                motion.gcode.register_command("_WAIT_TEMPERATURE", wait_temperature)
                motion.gcode.register_command("LOAD_CELL_TARE", None)
                motion.gcode.register_command("LOAD_CELL_TARE", tare)

                controller.gcode.run_script_from_command(controller._z_preparation_command())

                self.assertEqual(motion.toolhead.position[:3], [0., 0., 12.5])
                self.assertEqual(len(tare_state), 1)
                self.assertEqual(tare_state[0][0], 12.5)
                self.assertFalse(motion.toolhead.homes)
                if clean:
                    self.assertEqual(motion.cleaning_temperatures, (270., 105.))
                else:
                    self.assertIsNone(motion.cleaning_temperatures)
                    self.assertEqual(nozzle.target, 120.)
                    self.assertEqual(tare_state[0][1], 120.)

    def test_z_progress_stages_match_cleaning_choice(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.calibration_kind = "z"
        controller.calibration_clean_nozzle = True
        clean = "\n".join(controller._calibration_stage_commands(
            "Z OFFSET: TARE"))
        for stage in ("PREP", "HOME", "HEAT", "CLEAN", "TARE", "READY"):
            self.assertIn('-t "%s"' % stage, clean)

        controller.calibration_clean_nozzle = False
        no_clean = "\n".join(controller._calibration_stage_commands(
            "Z OFFSET: TARE"))
        self.assertNotIn('-t "CLEAN"', no_clean)

    def test_z_session_captures_runtime_and_exact_mesh_before_clearing(self):
        mesh_object = object()
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = DeferredReactor()
        controller.gcode = GCodeRecorder()
        controller.gcode_move = StatusObject({
            "homing_origin": (0.0, 0.0, 0.187)})
        controller.bed_mesh = BedMeshState(mesh_object, "adaptive-run")
        controller.probe = type("Probe", (), {"z_offset": -0.25})()
        controller.params = type("Params", (), {
            "variables": {"load_zoffset": 1}})()
        controller.z_calibration = ZCalibrationSession()
        controller._require_idle = lambda: None
        pages = []
        controller._show_page = pages.append

        controller._start_z_calibration()

        session = controller.z_calibration
        self.assertTrue(session.active)
        self.assertEqual(session.original_runtime_offset, 0.187)
        self.assertIs(session.original_mesh, mesh_object)
        self.assertEqual(session.original_mesh_profile, "adaptive-run")
        self.assertEqual(controller.gcode.commands, [
            "_CANCEL_DELAYED_COMMANDS",
            "SET_SKEW CLEAR=1",
            "_SET_GCODE_OFFSET Z=0 MOVE=0",
            "BED_MESH_CLEAR"])
        self.assertEqual(pages, [FEATHER.ScreenPage.SAFE_Z_BRIEFING])
        self.assertEqual(controller.reactor.callbacks, [])

    def test_z_session_entry_failure_restores_runtime_and_mesh(self):
        class FailClear(GCodeRecorder):
            def run_script_from_command(self, command):
                super().run_script_from_command(command)
                if command == "BED_MESH_CLEAR":
                    raise RuntimeError("clear failed")

        mesh_object = object()
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.gcode = FailClear()
        controller.gcode_move = StatusObject({
            "homing_origin": (0.0, 0.0, -0.187)})
        controller.bed_mesh = BedMeshState(None, "")
        controller.bed_mesh.z_mesh = mesh_object
        controller.bed_mesh.status["profile_name"] = "temporary"
        controller.probe = type("Probe", (), {"z_offset": -0.25})()
        controller.params = type("Params", (), {
            "variables": {"load_zoffset": 0}})()
        controller.z_calibration = ZCalibrationSession()
        controller._require_idle = lambda: None

        with self.assertRaisesRegex(RuntimeError, "clear failed"):
            controller._start_z_calibration()

        self.assertEqual(controller.gcode.commands, [
            "_CANCEL_DELAYED_COMMANDS",
            "SET_SKEW CLEAR=1",
            "_SET_GCODE_OFFSET Z=0 MOVE=0",
            "BED_MESH_CLEAR",
            "_SET_GCODE_OFFSET Z=-0.187000 MOVE=0",
        ])
        self.assertIs(controller.bed_mesh.z_mesh, mesh_object)
        self.assertEqual(controller.bed_mesh.get_status(0)["profile_name"], "temporary")
        self.assertFalse(controller.z_calibration.active)

    def test_z_normal_exit_restores_absent_named_and_temporary_mesh(self):
        for original, profile in (
                (None, ""), (object(), "auto"),
                (object(), "adaptive-run")):
            with self.subTest(profile=profile or "absent"):
                controller = ScenarioController.__new__(ScenarioController)
                controller.reactor = Reactor()
                controller.gcode = GCodeRecorder()
                controller.toolhead = StatusObject({
                    "homed_axes": "xyz",
                    "position": (0.0, 0.0, 0.2, 0.0)})
                controller.bed_mesh = BedMeshState(object(), "runner-kamp")
                controller.z_calibration = ZCalibrationSession()
                controller.z_calibration.begin(
                    0.321, original, profile, -0.25, False)

                motion = attach_z_motion(controller)
                motion.run("G92 Z25\nG91")
                nozzle = SimpleNamespace(target=200.)
                motion.gcode.register_command("TURN_OFF_HEATERS",
                    lambda gcmd: setattr(nozzle, "target", 0.))
                motion.gcode.register_command("M104",
                    lambda gcmd: setattr(nozzle, "target", gcmd.get_float("S")))

                controller._finish_z_calibration(None)

                self.assertEqual(motion.toolhead.position[:3], [0., 0., 10.])
                self.assertTrue(motion.motor_off_scheduled)
                self.assertEqual(nozzle.target, 200.)
                self.assertAlmostEqual(motion.move.get_status()["homing_origin"].z, 0.321)
                self.assertIs(controller.bed_mesh.z_mesh, original)
                self.assertEqual(controller.bed_mesh.get_status(0)["profile_name"], profile)
                self.assertEqual(controller.bed_mesh.pmgr.current_profile, profile)
                self.assertFalse(controller.z_calibration.active)

    def test_z_save_applies_runtime_persists_offset_and_auto_load(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.gcode = GCodeRecorder()
        controller.toolhead = StatusObject({
            "homed_axes": "xyz", "position": (0.0, 0.0, 0.2, 0.0)})
        controller.bed_mesh = BedMeshState(None, "")
        controller.z_calibration = ZCalibrationSession()
        controller.z_calibration.begin(
            -0.100, None, "", -0.25, True)

        controller._finish_z_calibration(0.123)

        command = "\n".join(controller.gcode.commands)
        self.assertIn("_SET_GCODE_OFFSET Z=+0.123000 MOVE=0", command)
        self.assertIn("SET_MOD PARAM=z_offset VALUE=0.123", command)
        self.assertIn("SET_MOD PARAM=load_zoffset VALUE=1", command)
        self.assertIn("_SCHEDULE_MOTOR_OFF", command)
        self.assertNotIn("TURN_OFF_HEATERS", command)

    def test_z_pressure_dialog_is_suppressed_during_probe_then_rearms(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.page = FEATHER.ScreenPage.Z_OFFSET_PAPER
        controller.weight_sensor = StatusObject({
            "temperature": 850.0,
            "measured_min_temp": 0.0,
            "measured_max_temp": 850.0,
        })
        controller.z_weight_gauge = None
        controller.z_calibration = ZCalibrationSession()
        controller.z_calibration.begin(
            0.0, None, "", -0.25, False)
        rendered = []
        controller._render_z_paper = lambda: rendered.append(True)

        controller.z_calibration.probing = True
        self.assertFalse(controller._check_z_pressure(100.0))
        self.assertIsNone(controller.z_calibration.dialog)

        controller.z_calibration.probing = False
        self.assertTrue(controller._check_z_pressure(100.0))
        self.assertEqual(controller.z_calibration.dialog, "pressure")
        self.assertEqual(rendered, [True])
        self.assertFalse(controller._check_z_pressure(101.0))

        controller.weight_sensor.status["temperature"] = 599.0
        self.assertFalse(controller._check_z_pressure(102.0))
        controller.z_calibration.dialog = None
        controller.weight_sensor.status["temperature"] = 850.0
        self.assertTrue(controller._check_z_pressure(103.0))

    def test_z_cancelled_cooldown_turns_off_nozzle_and_restores_state(self):
        class AbortPreparation:
            def __init__(self):
                self.commands = []

            def run_script_from_command(self, command):
                self.commands.append(command)
                if len(self.commands) == 1:
                    raise RuntimeError("cancelled")

        original_mesh = object()
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.gcode = AbortPreparation()
        controller.page = FEATHER.ScreenPage.CALIBRATION_PROGRESS
        controller.print_state = FEATHER.PrintState.IDLE
        controller.shutdown_active = False
        controller.toolhead = StatusObject({
            "homed_axes": "xyz", "position": (0.0, 0.0, 1.0, 0.0)})
        controller.bed_mesh = BedMeshState(None, "")
        controller.params = type("Params", (), {
            "variables": {"clear_cooldown_temp": 120}})()
        controller.calibration_clean_nozzle = False
        controller.calibration_cancel_requested = True
        controller.calibration_cancel_dispatched = True
        controller.z_calibration = ZCalibrationSession()
        controller.z_calibration.begin(
            0.111, original_mesh, "adaptive", -0.25, False)
        controller._require_idle = lambda: None
        messages = []
        controller._show_message = (
            lambda message, page: messages.append((message, page)))

        controller._run_z_calibration_preparation(100.0)

        cleanup = "\n".join(controller.gcode.commands[1:])
        self.assertIn("M104 S0", cleanup)
        self.assertNotIn("TURN_OFF_HEATERS", cleanup)
        self.assertNotIn("M140 S0", cleanup)
        self.assertIn("_SCHEDULE_MOTOR_OFF", cleanup)
        self.assertIn("_SET_GCODE_OFFSET Z=+0.111000 MOVE=0", cleanup)
        self.assertIs(controller.bed_mesh.z_mesh, original_mesh)
        self.assertEqual(controller.bed_mesh.get_status(0)["profile_name"], "adaptive")
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0][1], FEATHER.ScreenPage.CALIBRATION_HOME)

    def test_z_shutdown_clears_local_session_without_replacing_error_page(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.gcode = FailingGCode()
        controller.renderer = FEATHER.FeatherRenderer()
        blank_page(controller, FEATHER.ScreenPage.CALIBRATION_PROGRESS)
        controller._show_error("Test error")
        controller.print_state = FEATHER.PrintState.IDLE
        controller.shutdown_active = True
        controller.calibration_clean_nozzle = False
        controller.z_calibration = ZCalibrationSession()
        controller.z_calibration.begin(
            0.111, object(), "adaptive", -0.25, False)
        controller._require_idle = lambda: None
        controller._z_preparation_command = lambda: "FAIL"
        pages = []
        controller._show_page = pages.append
        controller._show_message = (
            lambda message, page: pages.append((message, page)))

        controller._run_z_calibration_preparation(100.0)

        self.assertFalse(controller.z_calibration.active)
        self.assertEqual(controller._current_dialog(), FEATHER.ScreenDialog.ERROR)
        self.assertEqual(pages, [])

    def test_calibration_cancel_requests_context_domain_once(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.calibration_kind = "mesh"
        controller.calibration_cancel_requested = False
        controller.calibration_cancel_dispatched = False
        controller.reactor = Reactor()
        controller.operation_cancel_on_accept = None
        controller.operation_cancel_on_clear = None
        controller.operation_cancel_request_id = None
        controller.operation_cancel_target_name = None
        controller.operation_cancel_target_mode = None
        controller.cancel_mode = None
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller.renderer = mock.MagicMock()
        controller.renderer.output_frozen = False
        controller._show_page = lambda page: setattr(controller, "page", page)
        controller._render_screen = lambda: FEATHER.FeatherScreen._render_dialog(controller)
        controller._render_cancel_confirm = lambda: None
        requests = []
        controller.operation_context = type("Contexts", (), {
            "get_status": lambda self, eventtime: {
                "context_path": ("Bed Level",),
                "current_state": "LEVELING",
                "cancel_available": True,
                "cancel_pending": False,
                "cancel_request_id": None,
                "cancel_target_name": "Bed Level",
                "cancel_target_mode": "cancelable",
                "revision": 1,
            },
            "request_cancel": lambda self: (
                requests.append("cancel") or {
                    "accepted": True, "status": "accepted",
                    "request_id": 1, "target_name": "Bed Level",
                    "target_mode": "cancelable"})})()

        controller._handle_calibration_action("cal.cancel")
        controller._handle_operation_cancel_action(
            "operation.cancel.confirm")
        controller._handle_operation_cancel_action(
            "operation.cancel.confirm")

        self.assertEqual(requests, ["cancel"])
        self.assertTrue(controller.calibration_cancel_requested)
        self.assertTrue(controller.calibration_cancel_dispatched)

    def test_calibration_cancel_page_is_not_blocked_by_active_macro(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.page = FEATHER.ScreenPage.CALIBRATION_PROGRESS
        controller.calibration_kind = "mesh"
        controller.command_depth = 1
        controller.mod_update_pending = False
        controller.renderer = type("Renderer", (), {
            "flash_button": lambda self, action: True,
            "generation": 1,
        })()
        cancelled = []
        controller._open_calibration_cancel = lambda: cancelled.append(True)

        controller._handle_touch_action("cal.cancel")

        self.assertEqual(cancelled, [True])

    def test_button_feedback_is_immediate_and_does_not_dispatch(self):
        controller = ScenarioController.__new__(ScenarioController)
        events = []
        controller.reactor = type("Reactor", (), {"monotonic": lambda self: 10.0})()
        controller.dimmed = False
        controller.renderer = type("Renderer", (), {
            "decode_action": lambda self, action: "nav.control",
            "flash_button": lambda self, action: events.append(("down", action)),
            "restore_button": lambda self, action: events.append(("up", action)),
        })()
        controller._dispatch_action = lambda action: self.fail("feedback dispatched an action")
        controller._handle_button_feedback(
            *typer_events(controller.renderer.decode_action, "button 1:nav.control down"))
        self.assertEqual(events, [("down", "nav.control")])
        self.assertEqual(controller.last_touch_time, 10.0)
        controller._handle_button_feedback(
            *typer_events(controller.renderer.decode_action, "button 1:nav.control up"))
        self.assertEqual(events, [("down", "nav.control"), ("up", "nav.control")])

    def test_frozen_error_button_shows_pressed_feedback(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.dimmed = False
        controller.renderer = FEATHER.FeatherRenderer()
        capture = RenderCapture(controller.renderer)
        controller.renderer.send(controller.renderer.dialog(
            "MCU restart required", (),
            (("error.firmware_restart", "FIRMWARE RESTART", "danger"),)))
        capture.get()
        controller.renderer.freeze_output()

        controller._handle_button_feedback(*typer_events(
            controller.renderer.decode_action, "button 0:error.firmware_restart down"))

        self.assertTrue(controller.renderer.output_frozen)
        pressed = capture.get()
        self.assertIsNotNone(pressed)
        self.assertIn(
            "--background " + controller.renderer.color(
                UI.ThemeColor.PRESSED_BACKGROUND), pressed.commands[0])
        self.assertFalse(any("--id " in command for command in pressed.commands))

        controller._handle_button_feedback(*typer_events(
            controller.renderer.decode_action, "button 0:error.firmware_restart up"))

        self.assertTrue(controller.renderer.output_frozen)
        restored = capture.get()
        self.assertIsNotNone(restored)
        self.assertNotEqual(pressed.commands, restored.commands)

    def test_stale_button_feedback_is_ignored(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = type("Renderer", (), {
            "flash_button": lambda renderer, action: self.fail("stale feedback drawn"),
            "restore_button": lambda renderer, action: self.fail("stale feedback drawn"),
        })()
        for event in typer_events(lambda wire: None, "button stale down", "button stale up"):
            controller._handle_button_feedback(event)

    def test_homing_progress_keeps_global_abort_registered(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.calibration_kind = "mesh"
        controller.calibration_repeat_probe = False
        controller.calibration_cancel_requested = False
        controller.temperature_wait = type(
            "Wait", (), {"variables": {
                "active": False, "cancel": False}})()
        operation = {
            "context_types": ("bed_level",),
            "context_path": ("Bed Mesh",),
            "current_state": None,
            "revision": 1,
        }
        controller.operation_context = type("Contexts", (), {
            "get_status": lambda self, eventtime: dict(operation),
        })()
        controller.reactor = Reactor()
        batches = RenderCapture(controller.renderer).batches
        controller.renderer.set_header_action("global.abort", "ABORT")
        controller._render_calibration_progress()
        initial_generation = controller.renderer.generation

        operation.update(current_state="HOMING", revision=2)
        controller._update_calibration_progress()

        self.assertGreater(controller.renderer.generation, initial_generation)
        self.assertIn("global.abort", controller.renderer._buttons)
        self.assertIn("--batch clear-hitboxes", "\n".join(batches[-1]))

    def test_global_abort_bypasses_busy_and_touch_feedback(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.page = FEATHER.ScreenPage.MAIN_MENU
        controller.print_state = FEATHER.PrintState.IDLE
        controller.command_depth = 1
        controller.mod_update_pending = False
        immediate = []
        controller._run_immediate_command = immediate.append
        lease = controller._ensure_safety_registry().activity("test-operation")

        controller._handle_touch_action("global.abort")

        self.assertEqual(immediate, ["M112"])

        controller.page = FEATHER.ScreenPage.FILE_BROWSER
        controller._handle_touch_action("global.abort")
        self.assertEqual(immediate, ["M112"])
        controller.page = FEATHER.ScreenPage.MAIN_MENU
        lease.release()
        controller.command_depth = 0
        immediate[:] = []
        controller._handle_touch_action("global.abort")
        self.assertEqual(immediate, [])

    def test_screw_repeat_progress_marks_probe_as_current_stage(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.calibration_kind = "screws"
        controller.calibration_repeat_probe = True

        with mock.patch.object(
                controller.renderer, "text",
                wraps=controller.renderer.text) as text:
            controller._calibration_stage_commands("BED SCREWS: PROBING")

        colors = dict((call.args[2], call.args[3])
                      for call in text.call_args_list)
        self.assertEqual(colors["PROBE"], UI.ThemeColor.BRIGHT)
        self.assertEqual(colors["DONE"], UI.ThemeColor.TEXT)

    def test_settings_use_switch_for_sound_and_show_light_level(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.reactor = Reactor()
        batches = RenderCapture(controller.renderer).batches
        controller.params = type("Params", (), {"variables": {
            "backlight": 50, "backlight_eco": 10, "sound": 1,
            "chamber_light": 40}})()
        controller.chamber_light = StatusObject({
            "color_data": [(0.0, 0.0, 0.0, 0.0)]})

        controller._render_settings()

        drawing = "\n".join(batches[0])
        self.assertIn('-t "40%"', drawing)
        self.assertTrue(RenderFrame(batches[0], controller.renderer).toggle("settings.sound").active)
        for action in (
                "settings.brightness.minus", "settings.brightness.plus",
                "settings.led.minus", "settings.led.plus",
                "settings.theme", "settings.mod"):
            self.assertIn(action, controller.renderer._buttons)
        self.assertNotIn('[ OFF |', drawing)
        self.assertNotIn('[ >OFF< |', drawing)

    def test_mod_settings_list_scrolls_and_uses_toggle_controls(self):
        params = [mod_param("flag%d" % index, bool, False,
                            "Feature %d" % index,
                            "Feature description %d." % index)
                  for index in range(7)]
        controller = mod_controller(
            params, {param.key: False for param in params})

        controller._render_mod_settings()
        first = "\n".join(controller.draw_batches[-1])
        self.assertIn("01-05 / 07", first)
        self.assertEqual(
            set(RenderFrame(controller.draw_batches[-1], controller.renderer).toggles),
            {parameter_action(params[index].key) for index in range(5)})
        self.assertIn("mod.next", controller.renderer._buttons)
        self.assertNotIn("mod.prev", controller.renderer._buttons)
        self.assertNotIn('-t "^"', first)
        self.assertNotIn('-t "v"', first)

        controller._handle_mod_action("mod.next")
        second = "\n".join(controller.draw_batches[-1])
        self.assertIn("06-07 / 07", second)
        self.assertEqual(
            set(RenderFrame(controller.draw_batches[-1], controller.renderer).toggles),
            {parameter_action(params[5].key), parameter_action(params[6].key)})
        self.assertIn("mod.prev", controller.renderer._buttons)
        self.assertNotIn("mod.next", controller.renderer._buttons)

    def test_mod_settings_repeats_category_headings_inside_the_list(self):
        params = [
            mod_param("a%d" % index, bool, False, "A %d" % index,
                      ui_category="first") for index in range(6)] + [
            mod_param("b0", bool, False, "B 0", ui_category="second")]
        controller = mod_controller(
            params, dict((param.key, False) for param in params))
        controller.params.ui_categories_map["first"].label = "FIRST"
        controller.params.ui_categories_map["second"].label = "SECOND"

        controller._render_mod_settings()
        first = "\n".join(controller.draw_batches[-1])
        self.assertIn('-t "FIRST"', first)
        self.assertIn('-t "01-05 / 06"', first)
        self.assertNotIn("SECOND", first)
        self.assertEqual(
            set(RenderFrame(controller.draw_batches[-1], controller.renderer).toggles),
            {parameter_action(params[index].key) for index in range(5)})

        # The last row of FIRST keeps a heading of its own instead of leaving
        # the reader without context, and SECOND opens its own section below.
        controller._handle_mod_action("mod.next")
        second = "\n".join(controller.draw_batches[-1])
        self.assertIn('-t "FIRST (CONT.)"', second)
        self.assertIn('-t "06-06 / 06"', second)
        self.assertIn('-t "SECOND"', second)
        self.assertIn('-t "01-01 / 01"', second)
        self.assertEqual(set(RenderFrame(controller.draw_batches[-1], controller.renderer).toggles),
                         {parameter_action(params[5].key), parameter_action(params[6].key)})

        controller._handle_mod_action("mod.prev")
        back = "\n".join(controller.draw_batches[-1])
        self.assertIn('-t "FIRST"', back)
        self.assertNotIn("(CONT.)", back)

    def test_mod_settings_turns_the_leftover_row_into_the_way_forward(self):
        params = [
            mod_param("a%d" % index, bool, False, "A %d" % index,
                      ui_category="first") for index in range(9)] + [
            mod_param("b0", bool, False, "B 0", ui_category="second")]
        controller = mod_controller(
            params, dict((param.key, False) for param in params))
        controller.params.ui_categories_map["first"].label = "FIRST"
        controller.params.ui_categories_map["second"].label = "SECOND"

        controller._render_mod_settings()
        self.assertNotIn("mod.more", [region.action for region in controller.renderer.hitboxes])

        # SECOND needs a heading and a row, and only one row of space is left.
        # An empty strip there would read as the end of the list, so the page
        # spends it on a tappable card that leads to SECOND.
        controller._handle_mod_action("mod.next")
        second = "\n".join(controller.draw_batches[-1])
        self.assertIn('-t "NEXT: SECOND >"', second)
        self.assertEqual(
            set(RenderFrame(controller.draw_batches[-1], controller.renderer).toggles),
            {parameter_action(params[index].key) for index in range(5, 9)})

        # The card is an ordinary list block that happens to be touchable, not
        # a button, so it fills one row slot inside the list without button
        # chrome, and the page lets the tap through.
        self.assertNotIn("mod.more", controller.renderer._buttons)
        x, y, width, height = next((region.x, region.y, region.width, region.height)
                                  for region in controller.renderer.hitboxes if region.action == "mod.more")
        self.assertEqual((x, width, height),
                         (MOD_UI.LIST_X, MOD_UI.LIST_WIDTH, MOD_UI.ITEM_HEIGHT))
        self.assertLessEqual(y + height, MOD_UI.LIST_BOTTOM)
        self.assertTrue(controller.allows_action(
            FEATHER.ScreenPage.MOD_SETTINGS, "mod.more"))

        controller._handle_mod_action("mod.more")
        third = "\n".join(controller.draw_batches[-1])
        self.assertEqual(controller.mod_page, 2)
        self.assertIn('-t "SECOND"', third)
        self.assertNotIn("mod.more", [region.action for region in controller.renderer.hitboxes])

    def test_mod_dependency_toggle_repaginates_and_preserves_anchor(self):
        condition = {"parameter": "parent", "operator": "equals",
                     "value": True}
        params = [
            mod_param("before%d" % index, bool, False, "Before %d" % index,
                      ui_category="first") for index in range(4)] + [
            mod_param("parent", bool, False, "Parent", ui_category="first"),
            mod_param("child", int, 1, "Child", ui_category="first",
                      ui_visible_if=condition),
            mod_param("tail", bool, False, "Tail", ui_category="second"),
        ]
        controller = mod_controller(
            params, dict((param.key, param.default) for param in params))
        controller.params.ui_categories_map["first"].label = "FIRST"
        controller.params.ui_categories_map["second"].label = "SECOND"

        controller._render_mod_settings()
        self.assertIn('-t "01-05 / 05"', "\n".join(controller.draw_batches[-1]))
        controller._handle_mod_action("mod.item.4")

        expanded = "\n".join(controller.draw_batches[-1])
        self.assertIn('-t "01-05 / 06"', expanded)
        self.assertEqual(controller.mod_page, 0)
        controller._handle_mod_action("mod.next")
        expanded_second = "\n".join(controller.draw_batches[-1])
        self.assertIn('-t "FIRST (CONT.)"', expanded_second)
        self.assertIn('-t "06-06 / 06"', expanded_second)
        self.assertIn('-t "SECOND"', expanded_second)
        self.assertEqual(
            set(controller.renderer._buttons) & {parameter_action(params[5].key), parameter_action(params[6].key)},
            {parameter_action(params[5].key)})

        controller._handle_mod_action("mod.prev")
        controller._handle_mod_action("mod.item.4")
        self.assertIn('-t "01-05 / 05"', "\n".join(controller.draw_batches[-1]))
        controller.mod_page = 99
        controller._render_mod_settings()
        self.assertEqual(controller.mod_page, 1)
        collapsed_second = "\n".join(controller.draw_batches[-1])
        self.assertIn('-t "SECOND"', collapsed_second)
        self.assertIn('-t "01-01 / 01"', collapsed_second)
        self.assertNotIn("FIRST", collapsed_second)

    def test_mod_enum_dependency_updates_after_apply_in_both_directions(self):
        Swap = enum.Enum("Swap", {"OFF": 0, "ZRAM": 3})
        condition = {"parameter": "use_swap", "operator": "equals",
                     "value": "ZRAM"}
        params = [
            mod_param("before%d" % index, bool, False, "Before %d" % index)
            for index in range(4)] + [
            mod_param("use_swap", Swap, 0, "Swap"),
            mod_param("zram_algo", str, "zstd", "Compression",
                      ui_visible_if=condition),
        ]
        controller = mod_controller(
            params, dict((param.key, param.default) for param in params))

        controller._render_mod_settings()
        self.assertIn("01-05 / 05", "\n".join(controller.draw_batches[-1]))
        controller._handle_mod_action("mod.item.4")
        controller._choose_parameter_option(1)
        controller._handle_mod_action("mod.apply")

        self.assertEqual(controller.page, FEATHER.ScreenPage.MOD_SETTINGS)
        self.assertIn("01-05 / 06", "\n".join(controller.draw_batches[-1]))
        self.assertEqual(controller.mod_page, 0)
        controller._handle_mod_action("mod.next")
        self.assertIn("06-06 / 06", "\n".join(controller.draw_batches[-1]))

        controller._handle_mod_action("mod.prev")
        controller._handle_mod_action("mod.item.4")
        controller._choose_parameter_option(0)
        controller._handle_mod_action("mod.apply")

        self.assertEqual(controller.mod_page, 0)
        self.assertIn("01-05 / 05", "\n".join(controller.draw_batches[-1]))

    def test_stale_mod_action_index_never_opens_a_different_parameter(self):
        condition = {"parameter": "parent", "operator": "equals",
                     "value": True}
        parent = mod_param("parent", bool, True, "Parent")
        child = mod_param("child", int, 1, "Child", ui_visible_if=condition)
        tail = mod_param("tail", bool, False, "Tail")
        controller = mod_controller(
            [parent, child, tail],
            {"parent": True, "child": 1, "tail": False})
        controller._render_mod_settings()

        controller.params.variables["parent"] = False
        controller._handle_mod_action("mod.item.2")

        self.assertEqual(controller.params.updated, [("tail", True)])

    def test_mod_ui_uses_only_public_setter_for_updates(self):
        flag = mod_param("camera", bool, False, "Camera")

        class GuardedVariables(dict):
            def __setitem__(self, key, value):
                raise AssertionError("UI mutated variables directly")

        class PublicManager:
            def __init__(manager):
                manager.params = [flag]
                manager.params_map = {flag.key: flag}
                manager.variables = GuardedVariables(camera=False)
                manager.calls = []

            def set_value(manager, key, value):
                manager.calls.append((key, value))
                dict.__setitem__(manager.variables, key, bool(int(value)))
                return int(manager.variables[key])

        controller = mod_controller([flag], {"camera": False})
        manager = PublicManager()
        controller.params = manager

        controller._handle_mod_action("mod.item.0")

        self.assertEqual(manager.calls, [("camera", "1")])

    def test_mod_settings_renders_raw_and_inverted_boolean_states(self):
        params = [
            mod_param("normal_false", bool, False, "Normal false"),
            mod_param("normal_true", bool, True, "Normal true"),
            mod_param("inverted_false", bool, False, "Inverted false",
                      ui_inverted=True),
            mod_param("inverted_true", bool, True, "Inverted true",
                      ui_inverted=True),
        ]
        controller = mod_controller(params, {
            "normal_false": False,
            "normal_true": True,
            "inverted_false": False,
            "inverted_true": True,
        })

        controller._render_mod_settings()

        states = [
            drawn_toggle(controller, parameter_action(params[index].key)).active
            for index in range(4)
        ]
        self.assertEqual(states, [False, True, True, False])

    def test_mod_boolean_toggle_updates_without_opening_an_editor(self):
        flag = mod_param("camera", bool, False, "Alt camera")
        controller = mod_controller([flag], {"camera": False})

        controller._handle_mod_action("mod.item.0")

        self.assertEqual(controller.params.updated, [("camera", True)])
        self.assertIsNone(controller.mod_parameter)
        self.assertTrue(drawn_toggle(controller, parameter_action(flag.key)).active)

    def test_mod_toggle_frames_reuse_the_pages_until_its_value_changes(self):
        params = [mod_param("flag%d" % index, bool, False, "Flag %d" % index) for index in range(12)]
        controller = mod_controller(params, dict((param.key, False) for param in params))
        controller._render_mod_settings()
        shown = dict(controller.mod_action_keys)

        # Visibility walks every parameter; the animation frames before the save change no input of it.
        with mock.patch.object(MOD_UI, "visible_parameters", wraps=MOD_UI.visible_parameters) as visible:
            controller._handle_mod_action("mod.item.0")

        self.assertEqual(controller.params.updated, [("flag0", True)])
        self.assertEqual(visible.call_count, 1)
        self.assertTrue(drawn_toggle(controller, parameter_action("flag0")).active)
        self.assertEqual(controller.mod_action_keys, shown)

    def test_mod_pages_follow_the_list_bounds_and_a_reloaded_declaration(self):
        params = [mod_param("flag%d" % index, bool, False, "Flag %d" % index) for index in range(12)]
        controller = mod_controller(params, dict((param.key, False) for param in params))
        controller._render_mod_settings()
        tall = controller.mod_action_keys

        from ff5m_ui import parameter_controls
        controller.renderer.screen_height = parameter_controls.SCREEN_HEIGHT - 120
        controller._render_mod_settings()
        short = controller.mod_action_keys
        self.assertLess(len(short), len(tall))
        self.assertEqual(list(short.values()), list(tall.values())[:len(short)])

        added = mod_param("added", bool, False, "Added")
        controller.params.params = [added] + params
        controller.params.params_map["added"] = added
        controller._render_mod_settings()
        self.assertEqual(controller.mod_action_keys[0], "added")

    def test_inverted_mod_toggle_animates_display_but_saves_raw_value(self):
        flag = mod_param(
            "disable_priming", bool, False, "Nozzle priming",
            ui_inverted=True)
        controller = mod_controller([flag], {"disable_priming": False})
        controller._render_mod_settings()
        self.assertTrue(drawn_toggle(controller, parameter_action(flag.key)).active)

        controller._handle_mod_action("mod.item.0")

        self.assertEqual(controller.params.updated,
                         [("disable_priming", True)])
        self.assertFalse(drawn_toggle(controller, parameter_action(flag.key)).active)

        controller._handle_mod_action("mod.item.0")

        self.assertEqual(controller.params.updated, [
            ("disable_priming", True),
            ("disable_priming", False),
        ])
        self.assertTrue(drawn_toggle(controller, parameter_action(flag.key)).active)

    def test_theme_parameter_refreshes_users_once_and_uses_stable_snapshot(self):
        theme = mod_param("feather_theme", str, "DEFAULT",
                          "Feather color theme")
        controller = mod_controller([theme], {"feather_theme": "DEFAULT"})

        with mock.patch.object(
                controller.renderer, "reload_user_themes",
                wraps=controller.renderer.reload_user_themes) as refresh:
            controller._handle_mod_action("mod.item.0")
            options = tuple(controller.parameter_options)
            page_count = (len(options) + 5) // 6
            first = "\n".join(controller.draw_batches[-1])
            self.assertEqual(controller.page, FEATHER.ScreenPage.PARAMETER_OPTIONS)
            self.assertIn("1/%d" % page_count, first)
            self.assertIn('-t "SAVE"', first)
            self.assertNotIn("Choose the Feather color palette", first)
            self.assertIn("--batch button -p 25 390 -s 90 47", first)
            self.assertIn("--batch button -p 205 390 -s 90 47", first)
            self.assertEqual(refresh.call_count, 1)
            self.assertTrue(controller.theme_update_blocked)

            synth_index = options.index("SYNTH")
            for _ in range(synth_index // 6):
                controller._handle_mod_action("mod.options.next")
            controller._choose_parameter_option(synth_index)
            self.assertEqual(refresh.call_count, 1)
            self.assertEqual(tuple(controller.parameter_options), options)
            self.assertEqual(controller.params.updated, [])
            self.assertEqual(controller.renderer.theme_name, "SYNTH")
            preview = "\n".join(controller.draw_batches[-1])
            self.assertIn('-t "PRINT READY"', preview)
            self.assertIn('-t "SELECTED"', preview)
            controller._handle_mod_action("mod.apply")

        self.assertEqual(controller.params.updated,
                         [("feather_theme", "SYNTH")])
        self.assertEqual(controller.renderer.theme_name, "SYNTH")
        expected_background = controller.renderer.color(UI.ThemeColor.BACKGROUND)
        drawing = "\n".join(controller.draw_batches[-1])
        self.assertIn("-c %s" % expected_background, drawing)

    def test_theme_picker_discovers_user_file_added_after_start(self):
        theme = mod_param("feather_theme", str, "DEFAULT",
                          "Feather color theme")
        controller = mod_controller([theme], {"feather_theme": "DEFAULT"})
        with tempfile.TemporaryDirectory() as user_directory:
            controller.renderer = FEATHER.FeatherRenderer(
                theme_directories=(UI.THEME_DIRECTORY, user_directory))
            controller.draw_batches = RenderCapture(controller.renderer).batches
            runtime_theme = {
                "schema_version": 2,
                "name": "RUNTIME_ADDED",
                "description": "Added without restarting Klipper",
                "colors": dict(UI.FALLBACK_THEME, primary="123abc"),
            }
            pathlib.Path(user_directory, "runtime.json").write_text(
                json.dumps(runtime_theme), encoding="utf-8")

            controller._handle_mod_action("mod.item.0")

            self.assertIn("RUNTIME_ADDED", controller.parameter_options)
            index = controller.parameter_options.index("RUNTIME_ADDED")
            controller._choose_parameter_option(index)
            controller._handle_mod_action("mod.apply")
            self.assertEqual(
                controller.params.updated,
                [("feather_theme", "RUNTIME_ADDED")])
            self.assertEqual(controller.renderer.theme_name, "RUNTIME_ADDED")

    def test_theme_picker_shows_invalid_user_file_as_disabled_row(self):
        theme = mod_param("feather_theme", str, "DEFAULT",
                          "Feather color theme")
        controller = mod_controller([theme], {"feather_theme": "DEFAULT"})
        with tempfile.TemporaryDirectory() as user_directory:
            controller.renderer = FEATHER.FeatherRenderer(
                theme_directories=(UI.THEME_DIRECTORY, user_directory))
            controller.draw_batches = RenderCapture(controller.renderer).batches
            invalid = {
                "schema_version": 2,
                "name": "BROKEN_USER",
                "description": "Invalid user theme",
                "colors": dict(UI.FALLBACK_THEME, primary="not-a-color"),
            }
            pathlib.Path(user_directory, "broken.json").write_text(
                json.dumps(invalid), encoding="utf-8")

            with self.assertLogs(level="WARNING"):
                controller._handle_mod_action("mod.item.0")

            entries = controller.parameter_option_entries
            issue_index = next(
                index for index, option in enumerate(entries)
                if not option.enabled and option.label == "BROKEN_USER")
            target_page = issue_index // 6
            while controller.parameter_options_page_index < target_page:
                controller._handle_mod_action("mod.options.next")

            drawing = "\n".join(controller.draw_batches[-1])
            issue_command = next(
                line for line in drawing.splitlines()
                if '-t "BROKEN_USER"' in line)
            self.assertNotIn("--id ", issue_command)

            selected = controller.selected_parameter_option
            batch_count = len(controller.draw_batches)
            controller._choose_parameter_option(issue_index)
            self.assertEqual(controller.selected_parameter_option, selected)
            self.assertEqual(len(controller.draw_batches), batch_count)

    def test_settings_opens_theme_picker_and_returns_to_settings(self):
        theme = mod_param("feather_theme", str, "DEFAULT",
                          "Feather color theme")
        controller = mod_controller([theme], {"feather_theme": "DEFAULT"})
        controller.page = FEATHER.ScreenPage.SETTINGS

        controller._handle_settings_action("settings.theme")

        self.assertEqual(controller.page, FEATHER.ScreenPage.PARAMETER_OPTIONS)
        self.assertEqual(controller.mod_return_page, FEATHER.ScreenPage.SETTINGS)
        options = tuple(controller.parameter_options)
        dark_index = options.index("DARK")
        controller._choose_parameter_option(dark_index)
        controller._handle_mod_action("mod.apply")
        self.assertEqual(controller.page, FEATHER.ScreenPage.SETTINGS)

    def test_theme_preview_cancel_and_back_restore_opening_theme(self):
        theme = mod_param("feather_theme", str, "DEFAULT",
                          "Feather color theme")
        controller = mod_controller([theme], {"feather_theme": "DEFAULT"})
        controller.page = FEATHER.ScreenPage.SETTINGS

        controller._handle_settings_action("settings.theme")
        options = tuple(controller.parameter_options)
        dark_index = options.index("DARK")
        for _ in range(dark_index // 6):
            controller._handle_mod_action("mod.options.next")
        controller._choose_parameter_option(dark_index)
        self.assertEqual(controller.renderer.theme_name, "DARK")

        controller._handle_mod_action("mod.cancel")
        self.assertEqual(controller.renderer.theme_name, "DEFAULT")
        self.assertEqual(controller.params.updated, [])

        controller._handle_settings_action("settings.theme")
        for _ in range(dark_index // 6):
            controller._handle_mod_action("mod.options.next")
        controller._choose_parameter_option(dark_index)
        controller.back(FEATHER.ScreenPage.PARAMETER_OPTIONS)

        self.assertEqual(controller.renderer.theme_name, "DEFAULT")
        self.assertEqual(controller.params.updated, [])

    def _status_bar_picker(self):
        styles = enum.Enum('Styles', {name: name for name in ('METRICS', 'COLORFUL', 'VANILLA')})
        param = mod_param('feather_status_bar', styles, 'METRICS', 'Feather status bar')
        feature = mod_controller([param], {'feather_status_bar': 'METRICS'})
        host = feature._host
        host.feature_manager = SimpleNamespace(peek=lambda name: feature if name == 'settings' else None)
        host.extruder = StatusObject(dict(temperature=42, target=0))
        host.heater_bed = StatusObject(dict(temperature=30, target=0))
        host.network_status = dict(ip='192.168.2.124')
        capture = RenderCapture(host.renderer)
        host.draw_batches = capture.batches
        page_screen(host.renderer, lambda: host._render_screen(), deltas=True).paint()
        host._refresh_status_bar()
        feature._handle_mod_action('mod.item.0')
        return feature, capture

    def test_status_bar_selection_previews_immediately_and_survives_status_refresh(self):
        feature, capture = self._status_bar_picker()
        self.assertEqual(feature.parameter_options, ('METRICS', 'COLORFUL', 'VANILLA'))
        feature._choose_parameter_option(1)
        self.assertTrue(capture.latest.has_text('NOZZLE 42/0C'))
        self.assertFalse(capture.latest.has_text('CPU --%'))
        self.assertEqual(feature.params.updated, [])
        self.assertEqual(feature.params.variables['feather_status_bar'], 'METRICS')
        feature._host.extruder.status['temperature'] = 43
        feature._host._refresh_status_bar()
        self.assertTrue(capture.latest.has_text('NOZZLE 43/0C'))
        self.assertFalse(capture.latest.has_text('CPU --%'))
        feature._choose_parameter_option(2)
        self.assertTrue(capture.latest.has_text('NOZZLE 43/0C | BED 30/0C'))

    def test_status_bar_preview_cancel_back_and_deactivation_restore_saved_mode(self):
        for action in ('cancel', 'back', 'deactivate'):
            with self.subTest(action=action):
                feature, capture = self._status_bar_picker()
                feature._choose_parameter_option(1)
                before = len(capture.frames)
                if action == 'cancel':
                    feature._handle_mod_action('mod.cancel')
                elif action == 'back':
                    feature.back(FEATHER.ScreenPage.PARAMETER_OPTIONS)
                else:
                    feature.deactivate()
                self.assertTrue(any(frame.has_text('CPU --%') for frame in capture.frames[before:]))
                self.assertIsNone(feature.status_bar_preview)
                self.assertEqual(feature.params.updated, [])

    def test_status_bar_preview_save_persists_selection_and_failed_save_remains_cancelable(self):
        feature, capture = self._status_bar_picker()
        feature._choose_parameter_option(1)
        feature._handle_mod_action('mod.apply')
        self.assertEqual(feature.params.updated, [('feather_status_bar', 'COLORFUL')])
        self.assertIsNone(feature.status_bar_preview)
        feature._host.extruder.status['temperature'] = 43
        feature._host._refresh_status_bar()
        self.assertTrue(capture.latest.has_text('NOZZLE 43/0C'))

        feature, capture = self._status_bar_picker()
        feature._choose_parameter_option(1)
        with mock.patch.object(feature.params, 'set_value', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                feature._handle_mod_action('mod.apply')
        self.assertEqual(feature.params.variables['feather_status_bar'], 'METRICS')
        before = len(capture.frames)
        feature._handle_mod_action('mod.cancel')
        self.assertTrue(any(frame.has_text('CPU --%') for frame in capture.frames[before:]))

    def test_status_bar_preview_survives_external_change_and_cancel_uses_latest_saved_mode(self):
        feature, capture = self._status_bar_picker()
        feature._choose_parameter_option(1)
        feature.params.variables['feather_status_bar'] = 'VANILLA'
        feature._host._refresh_status_bar()
        feature._host.extruder.status['temperature'] = 43
        feature._host._refresh_status_bar()
        self.assertTrue(capture.latest.has_text('NOZZLE 43/0C'))
        before = len(capture.frames)
        feature._handle_mod_action('mod.cancel')
        self.assertTrue(any(frame.has_text('NOZZLE 43/0C | BED 30/0C')
                            for frame in capture.frames[before:]))

    def test_status_bar_preview_deactivation_does_not_read_a_stopped_printer(self):
        feature, capture = self._status_bar_picker()
        feature._choose_parameter_option(1)
        feature._host.print_state = FEATHER.PrintState.DESTROYED
        feature._host.print_stats.get_status = mock.Mock(side_effect=AssertionError('Stopped printer read'))
        before = len(capture.frames)
        feature.deactivate()
        self.assertEqual(len(capture.frames), before)
        self.assertIsNone(feature.mod_parameter)

    def test_toggle_thumb_is_centered_and_animates_between_halves(self):
        renderer = FEATHER.FeatherRenderer()
        callbacks = []
        batches = RenderCapture(renderer).batches
        renderer.send(renderer.toggle("flag", 100, 50, 76, 38, False))
        self.assertIn("--batch fill -p 105 55 -s 28 28", "\n".join(batches[-1]))

        renderer.animate_toggle(
            "flag", True,
            lambda callback, delay: callbacks.append((delay, callback)))
        self.assertIn("--batch fill -p 114 55 -s 28 28",
                      "\n".join(batches[-1]))
        for delay, callback in callbacks:
            callback(100 + delay)
        self.assertIn("--batch fill -p 143 55 -s 28 28",
                      "\n".join(batches[-1]))

    def test_fast_mod_update_blocks_input_without_showing_modal(self):
        flag = mod_param("camera", bool, False, "Alt camera")
        controller = mod_controller([flag], {"camera": False})
        controller.reactor = DeferredReactor()
        controller._render_mod_settings()

        controller._handle_mod_action("mod.item.0")
        self.assertTrue(controller.mod_update_pending)
        self.assertIn("clear-hitboxes",
                      "\n".join(controller.draw_batches[-1]))

        controller.reactor.run_until(100.14)
        self.assertFalse(controller.mod_update_pending)
        controller.reactor.run_until(100.3)

    def test_slow_mod_update_keeps_modal_visible_for_minimum_time(self):
        flag = mod_param("camera", bool, False, "Alt camera")
        controller = mod_controller([flag], {"camera": False})
        reactor = DeferredReactor()
        controller.reactor = reactor
        completed = []

        class SlowManager(ModManager):
            def set_value(manager, key, value):
                result = super(SlowManager, manager).set_value(key, value)

                def notify(eventtime):
                    controller._show_mod_update_modal(
                        eventtime + 0.3, controller.mod_update_token)
                    reactor.now = eventtime + 0.4

                reactor.register_callback(notify)
                return result

        controller.params = SlowManager([flag], {"camera": False})
        controller._set_mod_value(flag, "1",
                                  lambda: completed.append(reactor.monotonic()))
        reactor.run_until(100.4)
        self.assertTrue(controller.mod_update_pending)

        reactor.run_until(100.524)
        self.assertTrue(controller.mod_update_pending)
        self.assertEqual(completed, [])
        reactor.run_until(100.525)
        self.assertFalse(controller.mod_update_pending)
        self.assertEqual(len(completed), 1)
        self.assertAlmostEqual(completed[0], 100.525)

    def test_restart_parameter_draws_loader_before_scheduled_change_hook(self):
        param = mod_param(
            "klipper_rt", bool, False, "Klipper real-time priority",
            restart="klipper")
        controller = mod_controller([param], {"klipper_rt": False})
        reactor = DeferredReactor()
        controller.reactor = reactor
        events = []

        class RestartingManager(ModManager):
            def set_value(manager, key, value):
                result = super(RestartingManager, manager).set_value(key, value)
                reactor.register_callback(
                    lambda eventtime: events.append("change-hook"))
                return result

        controller.params = RestartingManager(
            [param], {"klipper_rt": False})
        controller._begin_restart_ui = (
            lambda: events.append("restart-loader") or True)

        controller._set_mod_value(param, "1")

        self.assertEqual(events, ["restart-loader"])
        self.assertEqual(controller.params.updated, [("klipper_rt", True)])
        self.assertFalse(controller.mod_update_pending)
        reactor.run_until(100.0)
        self.assertEqual(events, ["restart-loader", "change-hook"])

    def test_unchanged_restart_parameter_does_not_show_loader(self):
        param = mod_param(
            "klipper_rt", bool, True, "Klipper real-time priority",
            restart="klipper")
        controller = mod_controller([param], {"klipper_rt": True})
        controller.reactor = DeferredReactor()
        loaders = []
        controller._begin_restart_ui = lambda: loaders.append(True) or True

        controller._set_mod_value(param, "1")
        controller.reactor.run_until(100.0)

        self.assertEqual(loaders, [])
        self.assertFalse(controller.mod_update_pending)


    def test_selected_parameter_option_is_staged_until_apply(self):
        Display = enum.Enum("Display", {"STOCK": 0, "FEATHER": 1,
                                         "HEADLESS": 2, "GUPPY": 3})
        param = mod_param("display", Display, 1, "Display",
                          "Choose the active local screen.",
                          {"STOCK": "Stock", "FEATHER": "Feather",
                           "HEADLESS": "Headless", "GUPPY": "Guppy"})
        controller = mod_controller([param], {"display": 1})

        controller._handle_mod_action("mod.item.0")
        self.assertEqual(controller.page, FEATHER.ScreenPage.PARAMETER_OPTIONS)
        self.assertEqual(controller.params.updated, [])
        controller._choose_parameter_option(3)
        controller._handle_mod_action("mod.apply")

        self.assertEqual(controller.params.updated, [("display", 3)])
        self.assertEqual(controller.page, FEATHER.ScreenPage.MOD_SETTINGS)

    def test_mod_numeric_editor_rejects_decimal_for_integer(self):
        param = mod_param("park_dz", int, 50, "Park offset")
        controller = mod_controller([param], {"park_dz": 50})
        controller._handle_mod_action("mod.item.0")
        self.assertEqual(controller.page, FEATHER.ScreenPage.MOD_SETTINGS)
        self.assertEqual(controller._current_dialog(), FEATHER.ScreenDialog.NUMERIC_INPUT)
        controller.mod_edit_value = ""
        controller._handle_mod_action("mod.key.7")
        controller._handle_mod_action("mod.dot")
        controller._handle_mod_action("mod.key.5")
        self.assertEqual(controller.mod_edit_value, "75")
        controller._handle_mod_action("mod.save")
        self.assertEqual(controller.params.updated, [("park_dz", 75)])

    def test_mod_numeric_editor_uses_shared_controls_and_constraints(self):
        param = mod_param("speed", float, 5.0, "Travel speed")
        param.minimum = 1.0
        param.maximum = 10.0
        param.fraction_digits = 1
        controller = mod_controller([param], {"speed": 5.0})

        controller._handle_mod_action("mod.item.0")
        actions = controller.renderer.shown_actions()
        self.assertIn("mod.dot", actions)
        self.assertTrue({"mod.sign", "keyboard.left", "keyboard.right"}.isdisjoint(actions))
        controller.mod_edit_value = ""
        for action in ("mod.key.9", "mod.dot", "mod.key.5", "mod.key.9"):
            controller._handle_mod_action(action)
        self.assertEqual(controller.mod_edit_value, "9.5")
        controller.mod_edit_value = "11"
        with self.assertRaisesRegex(ValueError, "at most 10"):
            controller._handle_mod_action("mod.save")

    def test_mod_string_editor_uses_shared_text_keyboard(self):
        param = mod_param("midi_on", str, "", "Startup MIDI")
        controller = mod_controller([param], {"midi_on": ""})
        controller._handle_mod_action("mod.item.0")
        for action in (
                "keyboard.shift", "keyboard.key.a", "keyboard.space",
                "keyboard.symbols"):
            self.assertTrue(controller.handle_action(
                FEATHER.ScreenPage.MOD_VALUE, action))
        self.assertIn("keyboard.key.1", dict(controller.renderer._buttons))
        self.assertIn("keyboard.key.0", dict(controller.renderer._buttons))
        controller._handle_mod_action("keyboard.key.hash")
        controller._handle_mod_action("keyboard.left")
        controller._handle_mod_action("keyboard.key.dot")
        controller._handle_mod_action("keyboard.right")
        controller._handle_mod_action("keyboard.backspace")
        controller._handle_mod_action("mod.save")

        self.assertEqual(controller.params.updated, [("midi_on", "A .")])

    def test_wifi_and_mod_settings_use_identical_text_keyboard_geometry(self):
        param = mod_param("midi_on", str, "", "Startup MIDI")
        mod = mod_controller([param], {"midi_on": ""})
        mod._handle_mod_action("mod.item.0")
        mod_buttons = dict(mod.renderer._buttons)

        wifi = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        wifi.renderer = FEATHER.FeatherRenderer()
        RenderCapture(wifi.renderer)
        wifi.selected_network = {"ssid": "Workshop"}
        wifi.password = "secret123"
        wifi.password_cursor = len(wifi.password)
        wifi.password_visible = False
        wifi.keyboard_symbols = False
        wifi.keyboard_shift = False
        wifi._render_keyboard()
        wifi_buttons = dict(wifi.renderer._buttons)

        shared_actions = sorted(
            action for action in mod_buttons
            if action.startswith("keyboard."))
        self.assertTrue(shared_actions)
        self.assertEqual(
            shared_actions,
            sorted(action for action in wifi_buttons
                   if action.startswith("keyboard.")))
        for action in shared_actions:
            self.assertEqual(mod_buttons[action], wifi_buttons[action], action)
        left = mod_buttons["keyboard.left"]
        space = mod_buttons["keyboard.space"]
        right = mod_buttons["keyboard.right"]
        self.assertLessEqual(left[0] + left[2], space[0])
        self.assertLessEqual(space[0] + space[2], right[0])
        self.assertIn("net.password.toggle", wifi_buttons)
        self.assertIn("net.connect", wifi_buttons)

    def test_wifi_password_editor_inserts_at_moved_cursor(self):
        wifi = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        wifi.renderer = FEATHER.FeatherRenderer()
        RenderCapture(wifi.renderer)
        wifi.selected_network = {"ssid": "Workshop"}
        wifi.password = "pasword"
        wifi.password_cursor = len(wifi.password)
        wifi.password_visible = False
        wifi.keyboard_symbols = False
        wifi.keyboard_shift = False

        for _step in range(4):
            wifi._handle_network_action("keyboard.left")
        wifi._handle_network_action("keyboard.key.s")

        self.assertEqual(wifi.password, "password")
        self.assertEqual(wifi.password_cursor, 4)

    def test_mod_page_hitboxes_stay_above_persistent_footer(self):
        params = [mod_param("flag%d" % index, bool, False,
                            "Feature %d" % index)
                  for index in range(5)]
        controller = mod_controller(params, {param.key: False for param in params})
        controller._render_mod_settings()
        footer = (0, UI.FOOTER_Y, UI.SCREEN_WIDTH, UI.FOOTER_HEIGHT)
        for action, spec in controller.renderer._buttons.items():
            if action == "nav.back":
                continue
            self.assertFalse(UI.rectangles_overlap(spec[:4], footer), action)

    def test_eco_wake_restores_backlight_once(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.dimmed = True
        values = []
        controller._setting = lambda key, default: 55
        controller._set_backlight = values.append
        self.assertTrue(controller._wake_if_dimmed())
        self.assertFalse(controller._wake_if_dimmed())
        self.assertEqual(values, [55])

    def test_eco_setting_controls_idle_dimming_and_wakes_when_disabled(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.last_touch_time = 0.0
        controller.dim_timeout = 60.0
        controller.dimmed = False
        controller.params = type("Params", (), {"variables": {
            "backlight": 65, "backlight_eco": 10,
            "display_eco": False}})()
        values = []
        controller._set_backlight = values.append

        controller._update_eco_backlight(61.0)
        self.assertFalse(controller.dimmed)
        self.assertEqual(values, [])

        controller.params.variables["display_eco"] = True
        controller._update_eco_backlight(62.0)
        self.assertTrue(controller.dimmed)
        self.assertEqual(values, [10])

        controller.params.variables["display_eco"] = False
        controller._update_eco_backlight(63.0)
        self.assertFalse(controller.dimmed)
        self.assertEqual(values, [10, 65])

    def test_background_wake_action_has_no_page_side_effect(self):
        controller = ScenarioController.__new__(ScenarioController)

        controller._handle_touch_action("global.wake")

    def test_pending_print_action_rejects_repeat_tap(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.print_state = FEATHER.PrintState.PRINTING
        controller.reactor = Reactor()
        controller.last_action_time = -1
        controller.pending_action = "print.pause"
        controller.page = FEATHER.ScreenPage.PRINTING
        controller.debug = False
        calls = []
        controller._handle_print_action = calls.append
        controller._dispatch_action("print.pause")
        self.assertEqual(calls, [])

    def test_print_page_always_registers_cancel_action(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        capture = RenderCapture(controller.renderer)
        controller.reactor = Reactor()
        controller.print_state = FEATHER.PrintState.PRINTING
        controller.pending_action = None
        controller.operation_context = None
        controller.virtual_sdcard = type("SD", (), {
            "file_path": lambda self: "/data/test.gcode"})()
        controller.selected_file = None
        controller.preview_cache = PreviewCache(256 * 1024)
        controller.file_worker = None
        controller._live_z_adjust_allowed = lambda eventtime: False
        controller._current_print_progress_values = (
            lambda eventtime, stats=None: (0, ("--:--:--", "--:--:--", "? / ?", 0.0)))
        controller.renderer.set_header_action("global.abort", "ABORT")
        controller.page = FEATHER.ScreenPage.PRINTING

        controller._render_screen()

        buttons = capture.latest.buttons
        self.assertIn("global.abort", buttons)
        self.assertIn("print.cancel", buttons)
        self.assertEqual(buttons["print.cancel"].state, "danger")
        self.assertNotIn("print.live_z", buttons)
        abort, cancel = buttons["global.abort"].bounds, buttons["print.cancel"].bounds
        self.assertFalse(UI.rectangles_overlap(
            (abort.x, abort.y, abort.width, abort.height),
            (cancel.x, cancel.y, cancel.width, cancel.height)))

    def test_print_preparation_disables_pause_and_filament(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        capture = RenderCapture(controller.renderer)
        controller.reactor = Reactor()
        controller.print_state = FEATHER.PrintState.PREPARING
        controller.pending_action = None
        controller.operation_context = None
        controller.virtual_sdcard = type("SD", (), {
            "file_path": lambda self: "/data/test.gcode"})()
        controller.selected_file = None
        controller.preview_cache = PreviewCache(256 * 1024)
        controller.file_worker = None
        controller.print_flow = type("Flow", (), {"variables": {
            "active": False, "phase": "PREPARING"}})()
        controller.start_print_macro = type("Start", (), {"variables": {
            "print_started": False}})()
        controller._live_z_adjust_allowed = lambda eventtime: False
        controller._current_print_progress_values = (
            lambda eventtime, stats=None: (0, ("--:--:--", "--:--:--", "? / ?", 0.0)))
        controller.renderer.set_header_action("global.abort", "ABORT")
        controller.page = FEATHER.ScreenPage.PRINTING

        controller._render_screen()

        buttons = capture.latest.buttons
        self.assertNotIn("print.pause", buttons)
        self.assertNotIn("print.filament", buttons)
        self.assertIn("print.cancel", buttons)
        self.assertIn("global.abort", buttons)

    def test_print_progress_prefers_live_height_and_falls_back(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        controller.page = FEATHER.ScreenPage.PRINTING
        controller.pending_action = None
        controller._live_z_adjust_allowed = lambda eventtime: False
        controller._progress_floor = 0.0
        controller.print_state = FEATHER.PrintState.PRINTING
        controller.operation_context = None
        controller.selected_file = None
        controller.preview_cache = PreviewCache(256 * 1024)
        controller.file_worker = None
        controller.print_stats = StatusObject({
            "state": "printing", "print_duration": 100,
            "info": {"current_layer": None, "total_layer": None},
        })
        controller.virtual_sdcard = StatusObject({"progress": 0.25})
        controller.virtual_sdcard.status["gcode_metadata"] = {"estimated_time": 400.0}
        controller.virtual_sdcard.file_path = lambda: "/data/test.gcode"
        controller.toolhead = StatusObject({
            "position": (10.0, 20.0, 9.75, 0.0), "homed_axes": "xyz"})
        controller.motion_report = StatusObject({
            "live_position": (10.0, 20.0, 3.25, 0.0)})

        controller._render_screen()

        drawing = "\n".join(batches[0])
        self.assertIn("00:01:40", drawing)
        self.assertIn("00:05:00", drawing)
        self.assertIn('? / ?', drawing)
        self.assertIn("3.25 MM", drawing)

        controller.motion_report = None
        controller.toolhead.status["position"] = (10.0, 20.0, 4.5, 0.0)

        controller._update_print_progress(101)

        self.assertIn("4.50 MM", "\n".join(batches[1]))

    def test_print_layers_fall_back_to_file_metadata(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller._print_controls_ready = lambda: True
        controller.virtual_sdcard = StatusObject({"gcode_metadata": {
            "layer_count": 250, "layer_height": 0.2, "object_height": 50.04,
        }})
        controller.gcode_move = StatusObject({"gcode_position": (0.0, 0.0, 1.04, 0.0)})
        stats = {"print_duration": 10.0, "info": {}}
        self.assertEqual(controller._print_layers(1.0, stats), (5, 250))

        stats["info"] = {"current_layer": 7, "total_layer": 300}
        self.assertEqual(controller._print_layers(1.0, stats), (7, 300))
        stats["info"] = {"current_layer": 7}
        self.assertEqual(controller._print_layers(1.0, stats), (7, 250))
        stats["info"] = {"total_layer": 300}
        self.assertEqual(controller._print_layers(1.0, stats), (6, 300))

        stats["info"] = {}
        for metadata, expected in (
                ({"layer_count": 15, "object_height": 3.0}, (5, 15)),
                ({"layer_count": 250, "layer_height": 0.2}, (5, 250)),
                ({"object_height": 50.04, "layer_height": 0.2}, (5, 250)),
                ({"layer_count": 250}, (None, 250)),
                ({"object_height": 50.04}, (None, None)),
                ({}, (None, None))):
            with self.subTest(metadata=metadata):
                controller.virtual_sdcard.status["gcode_metadata"] = metadata
                self.assertEqual(controller._print_layers(1.0, stats), expected)

        controller.virtual_sdcard.status["gcode_metadata"] = {"layer_count": 15, "object_height": 3.0}
        controller.gcode_move.status["gcode_position"] = (0.0, 0.0, 4.0, 0.0)
        self.assertEqual(controller._print_layers(1.0, stats), (15, 15))
        controller.gcode_move.status["gcode_position"] = (0.0, 0.0, 0.0, 0.0)
        self.assertEqual(controller._print_layers(1.0, stats), (1, 15))
        controller._print_controls_ready = lambda: False
        self.assertEqual(controller._print_layers(1.0, stats), (1, 15))
        controller._print_controls_ready = lambda: True
        stats["print_duration"] = 0.0
        self.assertEqual(controller._print_layers(1.0, stats), (0, 15))

    def test_estimated_layers_account_for_first_layer_height(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.print_state = FEATHER.PrintState.PRINTING
        controller.start_print_macro = SimpleNamespace(variables={"print_started": False})
        controller.virtual_sdcard = StatusObject({"gcode_metadata": {
            "layer_count": 100, "object_height": 16.12,
            "first_layer_height": 0.28, "layer_height": 0.16,
        }})
        controller.gcode_move = StatusObject({"gcode_position": (0.0, 0.0, 1.6, 0.0)})
        stats = {"state": "printing", "print_duration": 10.0, "info": {}}
        self.assertEqual(controller._print_layers(1.0, stats), (0, 100))

        controller.start_print_macro.variables["print_started"] = True
        for z, expected in ((0.28, 1), (0.44, 2), (3.16, 19), (3.32, 20), (16.12, 100)):
            with self.subTest(z=z):
                controller.gcode_move.status["gcode_position"] = (0.0, 0.0, z, 0.0)
                self.assertEqual(controller._print_layers(1.0, stats), (expected, 100))

        del controller.virtual_sdcard.status["gcode_metadata"]["layer_count"]
        controller.gcode_move.status["gcode_position"] = (0.0, 0.0, 0.28, 0.0)
        self.assertEqual(controller._print_layers(1.0, stats), (1, 100))

    def test_print_layers_at_start_and_recovery(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.virtual_sdcard = StatusObject({"gcode_metadata": {
            "layer_count": 250, "object_height": 50.0,
        }})
        controller.gcode_move = StatusObject({"gcode_position": (0.0, 0.0, 30.0, 0.0)})
        controller.resurrection = StatusObject({"state": "idle", "restored": False})
        controller.print_state = FEATHER.PrintState.PREPARING
        controller.start_print_macro = SimpleNamespace(variables={"print_started": False})
        stats = {"state": "printing", "print_duration": 0.0, "info": {}}

        self.assertEqual(controller._print_layers(1.0, stats), (0, 250))
        stats["print_duration"] = 10.0
        controller.print_state = FEATHER.PrintState.PRINTING
        self.assertEqual(controller._print_layers(1.0, stats), (0, 250))

        controller.start_print_macro.variables["print_started"] = True
        controller.gcode_move.status["gcode_position"] = (0.0, 0.0, 0.2, 0.0)
        self.assertEqual(controller._print_layers(1.0, stats), (1, 250))

        stats["print_duration"] = 0.0
        controller.resurrection.status["restored"] = True
        controller.gcode_move.status["gcode_position"] = (0.0, 0.0, 30.0, 0.0)
        self.assertEqual(controller._print_layers(1.0, stats), (150, 250))

        stats["info"] = {"current_layer": 149, "total_layer": 250}
        self.assertEqual(controller._print_layers(1.0, stats), (149, 250))
        stats["info"] = {}
        controller.virtual_sdcard.status["gcode_metadata"] = {"layer_count": 250}
        self.assertEqual(controller._print_layers(1.0, stats), (None, 250))

        controller.resurrection.status.update(state="idle", restored=False)
        controller.virtual_sdcard.status["gcode_metadata"]["object_height"] = 50.0
        controller.gcode_move.status["gcode_position"] = (0.0, 0.0, 0.2, 0.0)
        stats["print_duration"] = 1.0
        self.assertEqual(controller._print_layers(1.0, stats), (1, 250))

    def test_estimated_layer_freezes_during_pause_and_timelapse(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.virtual_sdcard = StatusObject({"gcode_metadata": {
            "layer_count": 250, "object_height": 50.0,
        }})
        controller.gcode_move = StatusObject({"gcode_position": (0.0, 0.0, 30.0, 0.0)})
        controller.pause_resume = StatusObject({"is_paused": False})
        controller._print_controls_ready = lambda: True
        stats = {"state": "printing", "print_duration": 10.0, "info": {}}
        self.assertEqual(controller._print_layers(1.0, stats), (150, 250))

        controller.pause_resume.status["is_paused"] = True
        controller.gcode_move.status["gcode_position"] = (0.0, 0.0, 50.0, 0.0)
        self.assertEqual(controller._print_layers(2.0, stats), (150, 250))

        controller.pause_resume.status["is_paused"] = False
        stats["state"] = "paused"
        self.assertEqual(controller._print_layers(3.0, stats), (150, 250))

        stats["state"] = "printing"
        controller._print_controls_ready = lambda: False
        self.assertEqual(controller._print_layers(4.0, stats), (150, 250))
        stats["info"] = {"current_layer": 149, "total_layer": 250}
        self.assertEqual(controller._print_layers(4.0, stats), (149, 250))

        stats["info"] = {}
        controller._print_controls_ready = lambda: True
        controller.gcode_move.status["gcode_position"] = (0.0, 0.0, 30.2, 0.0)
        self.assertEqual(controller._print_layers(5.0, stats), (151, 250))

    def test_estimated_layer_ignores_live_z_offset(self):
        from tests.test_gcode_origin import HomingHarness

        motion = HomingHarness()
        controller = ScenarioController.__new__(ScenarioController)
        controller.virtual_sdcard = StatusObject({"gcode_metadata": {
            "layer_count": 250, "object_height": 50.0,
        }})
        controller.gcode_move = motion.move
        controller._print_controls_ready = lambda: True
        stats = {"state": "printing", "print_duration": 10.0, "info": {}}

        motion.run("G90\nG1 Z30 F600")
        self.assertEqual(controller._print_layers(1.0, stats), (150, 250))
        for adjustment in (0.25, -0.5):
            motion.run("SET_GCODE_OFFSET Z_ADJUST=%s MOVE=1" % adjustment)
            self.assertAlmostEqual(motion.move.get_status()["gcode_position"][2], 30.0)
            self.assertEqual(controller._print_layers(1.0, stats), (150, 250))

    def test_print_progress_uses_sd_position_and_never_moves_backwards(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller._progress_floor = 0.0
        controller._m73_start_expiry = 0.0
        controller._m73_active = False
        controller.display_status = type("Display", (), {
            "progress": None, "expire_progress": 0.0})()
        controller.print_stats = StatusObject({"print_duration": 0.0})
        sdcard = StatusObject({"progress": 0.12})
        controller.virtual_sdcard = sdcard

        self.assertEqual(controller._print_progress(1.0), 0.12)
        sdcard.status["progress"] = 0.09
        self.assertEqual(controller._print_progress(2.0), 0.12)
        sdcard.status["progress"] = 0.15
        self.assertEqual(controller._print_progress(3.0), 0.15)

    def test_print_progress_prefers_current_print_m73(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller._progress_floor = 0.0
        controller._m73_start_expiry = 10.0
        controller._m73_active = False
        controller.display_status = type("Display", (), {
            "progress": 0.37, "expire_progress": 25.0})()
        controller.print_stats = StatusObject({"print_duration": 50.0})
        controller.virtual_sdcard = StatusObject({
            "progress": 0.80, "gcode_metadata": {"estimated_time": 100.0}})

        self.assertEqual(controller._print_progress(20.0), 0.37)
        self.assertEqual(controller._progress_source, "M73")
        controller.display_status.progress = 0.29
        controller.display_status.expire_progress = 30.0
        self.assertEqual(controller._print_progress(25.0), 0.37)

    def test_print_progress_uses_time_estimate_before_sd_fallback(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller._progress_floor = 0.0
        controller._m73_start_expiry = 10.0
        controller._m73_active = False
        controller.display_status = type("Display", (), {
            "progress": 0.75, "expire_progress": 10.0})()
        controller.print_stats = StatusObject({"print_duration": 25.0})
        controller.virtual_sdcard = StatusObject({
            "progress": 0.80, "gcode_metadata": {"estimated_time": 100.0}})

        self.assertEqual(controller._print_progress(20.0), 0.25)
        self.assertEqual(controller._progress_source, "TIME")

    def test_print_progress_excludes_start_print_time(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.print_state = FEATHER.PrintState.PRINTING
        controller._progress_floor = 0.52
        controller._progress_start = None
        controller._m73_start_expiry = 0.0
        controller._m73_active = False
        controller.display_status = type("Display", (), {
            "progress": None, "expire_progress": 0.0})()
        controller.start_print_macro = type("Start", (), {"variables": {
            "print_started": False}})()
        controller.print_stats = StatusObject({"print_duration": 52.0})
        controller.virtual_sdcard = StatusObject({
            "progress": 0.40, "gcode_metadata": {"estimated_time": 100.0}})

        self.assertEqual(controller._print_progress(1.0), 0.0)
        self.assertEqual(controller._progress_floor, 0.0)
        controller.start_print_macro.variables["print_started"] = True
        self.assertEqual(controller._print_progress(2.0), 0.0)
        controller.print_stats.status["print_duration"] = 77.0
        self.assertEqual(controller._print_progress(3.0), 0.25)

    def test_print_progress_rebases_sd_after_start_print(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.print_state = FEATHER.PrintState.PRINTING
        controller._progress_floor = 0.0
        controller._progress_start = None
        controller._m73_start_expiry = 0.0
        controller._m73_active = False
        controller.display_status = type("Display", (), {
            "progress": None, "expire_progress": 0.0})()
        controller.start_print_macro = type("Start", (), {"variables": {
            "print_started": False}})()
        controller.print_stats = StatusObject({"print_duration": 10.0})
        controller.virtual_sdcard = StatusObject({"progress": 0.52})

        self.assertEqual(controller._print_progress(1.0), 0.0)
        controller.start_print_macro.variables["print_started"] = True
        self.assertEqual(controller._print_progress(2.0), 0.0)
        controller.virtual_sdcard.status["progress"] = 0.76
        self.assertAlmostEqual(controller._print_progress(3.0), 0.5)

    def test_resurrected_print_keeps_progress_and_print_duration(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.print_state = FEATHER.PrintState.IDLE
        controller.reactor = Reactor()
        controller.resurrection = StatusObject({"restored": True})
        controller._progress_floor = 0.0
        controller._progress_source = None
        controller._progress_start = None
        controller._m73_active = False
        controller._m73_start_expiry = 0.0
        controller.cancel_requested = False
        controller.page = FEATHER.ScreenPage.PRINTING
        controller.start_print_macro = type("Start", (), {"variables": {
            "print_started": True}})()
        controller.print_stats = StatusObject({
            "state": "printing", "print_duration": 0.0,
            "total_duration": 105.0})
        controller.virtual_sdcard = StatusObject({"progress": 0.52})
        controller.virtual_sdcard.status["gcode_metadata"] = {"estimated_time": 200.0}
        controller.display_status = type("Display", (), {
            "progress": None, "expire_progress": 0.0})()
        controller._record_current_print = mock.Mock()
        controller._notify_features = mock.Mock()
        controller._show_page = mock.Mock()
        controller.debug = False

        controller._change_print_state(
            FEATHER.PrintState.PRINTING, "printing")

        self.assertEqual(controller._print_progress(1.0), 0.52)
        controller.virtual_sdcard.status["progress"] = 0.50
        self.assertEqual(controller._print_progress(2.0), 0.52)
        controller.virtual_sdcard.status["progress"] = 0.60
        self.assertEqual(controller._print_progress(3.0), 0.60)

        elapsed, remaining = controller._print_time_values(
            105.0, controller.print_stats.get_status(105.0), 0.60)
        self.assertEqual(elapsed, 0.0)
        self.assertEqual(remaining, 80.0)

        controller.print_stats.status["print_duration"] = 5.0
        elapsed, remaining = controller._print_time_values(
            110.0, controller.print_stats.get_status(110.0), 0.60)
        self.assertEqual(elapsed, 5.0)
        self.assertEqual(remaining, 80.0)

        controller.print_stats.status["state"] = "paused"
        controller.print_stats.status["total_duration"] = 125.0
        paused_elapsed, paused_remaining = controller._print_time_values(
            125.0, controller.print_stats.get_status(125.0), 0.60)
        self.assertEqual(paused_elapsed, 5.0)
        self.assertEqual(paused_remaining, 80.0)

    def _recovered_print_update_controller(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.print_state = FEATHER.PrintState.IDLE
        controller.page = FEATHER.ScreenPage.PRINTING
        controller.reactor = DeferredReactor(now=1.0)
        controller.renderer = FEATHER.FeatherRenderer()
        RenderCapture(controller.renderer)
        # The product's root exists from the screen's start; the tick groups its paints.
        controller._screen_root = page_screen(controller.renderer)
        controller._setting = lambda name, default=None: default
        controller._service_network = mock.Mock()
        controller._update_eco_backlight = mock.Mock()
        controller.print_stats = StatusObject({
            "state": "printing", "print_duration": 0.0,
        })
        controller.virtual_sdcard = StatusObject({"progress": 0.52})
        controller.virtual_sdcard.is_active = lambda: True
        controller.resurrection = StatusObject({"restored": True})
        controller._progress_floor = 0.91
        controller._progress_source = "OLD"
        controller._progress_start = (10.0, 0.8)
        controller._m73_active = True
        controller.cancel_requested = True
        controller._record_current_print = mock.Mock()
        controller._notify_features = mock.Mock()
        controller.network_operation = None
        controller.debug = False
        controller._update_operation_context = mock.Mock()
        controller._refresh_emergency_stop = mock.Mock()
        controller.pending_action = None
        controller.file_scan_loading = False
        controller.busy_message = None
        controller._update_print_progress = mock.Mock()
        controller.filament_sensor = None
        controller.extruder = StatusObject({
            "temperature": 20.0, "target": 0.0})
        controller.heater_bed = StatusObject({
            "temperature": 21.0, "target": 0.0})
        controller.network_status = {"ip": "Offline"}
        controller.toast_until = 0.0
        controller.timer = object()
        return controller

    def test_update_cycle_enters_recovered_print_before_extrusion(self):
        controller = self._recovered_print_update_controller()

        wake = controller._update_cycle(1.0)

        self.assertEqual(controller.print_state, FEATHER.PrintState.PRINTING)
        self.assertEqual(controller._progress_start, (0.0, 0.0))
        self.assertEqual(controller._progress_floor, 0.0)
        self.assertIsNone(controller._progress_source)
        self.assertFalse(controller._m73_active)
        self.assertFalse(controller.cancel_requested)
        controller._update_print_progress.assert_not_called()
        controller.reactor.run_until(1.0)
        controller._update_print_progress.assert_called_once_with(1.0)
        self.assertEqual(wake, 1.0 + FEATHER.REFRESH_TIME)

    def test_transition_continuation_stops_with_the_periodic_timer(self):
        controller = self._recovered_print_update_controller()

        controller._update_cycle(1.0)
        controller.timer = None
        controller.reactor.run_until(1.0)

        controller._update_print_progress.assert_not_called()

    def test_status_tick_reads_cached_resources_and_publishes_one_footer_batch(self):
        controller = self._recovered_print_update_controller()
        controller.print_state = FEATHER.PrintState.PRINTING
        controller.renderer = FEATHER.FeatherRenderer()
        capture = RenderCapture(controller.renderer)
        controller._screen_root = page_screen(controller.renderer)
        controller._screen_root.paint()
        drawn = len(capture.submitted)
        worker = SimpleNamespace(add_service=lambda service: True)
        cpu = mock.Mock(side_effect=((100, 50), (200, 75), (300, 100)))
        memory = mock.Mock(side_effect=(1536, 1536, 1638))
        controller.system_usage = FEATHER.SystemUsageSampler(worker, cpu, memory)
        controller.system_usage.poll(0.0)
        controller.system_usage.poll(1.0)

        with mock.patch("builtins.open", side_effect=AssertionError("Reactor performed file I/O")):
            controller._update_cycle(1.0)
            controller._update_cycle(1.1)
            self.assertEqual(len(capture.submitted), drawn + 1)
            self.assertTrue(capture.latest.has_text("CPU 75%"))
            self.assertTrue(capture.latest.has_text("FREE 1MB"))
            self.assertTrue(capture.latest.has_text("PRINTING"))
            controller.system_usage.poll(2.0)
            controller._update_cycle(2.0)
            self.assertTrue(capture.latest.has_text("FREE 2MB"))
            controller._update_cycle(5.1)
            self.assertTrue(capture.latest.has_text("CPU --%"))
            self.assertTrue(capture.latest.has_text("FREE --MB"))
        self.assertEqual(cpu.call_count, 3)
        self.assertEqual(memory.call_count, 3)

    def test_first_observed_pause_starts_clean_progress(self):
        for restored, expected_start in (
                (False, None), (True, (0.0, 0.0))):
            with self.subTest(restored=restored):
                controller = ScenarioController.__new__(ScenarioController)
                controller.print_state = FEATHER.PrintState.IDLE
                controller.page = FEATHER.ScreenPage.PAUSED
                controller.reactor = Reactor()
                controller.resurrection = StatusObject({
                    "restored": restored})
                controller._estimated_layer = 123
                controller.virtual_sdcard = StatusObject({"gcode_metadata": {
                    "layer_count": 250, "object_height": 50.0,
                }})
                controller._progress_floor = 0.91
                controller._progress_source = "OLD"
                controller._progress_start = (10.0, 0.8)
                controller._m73_active = True
                controller.cancel_requested = True
                controller._notify_features = mock.Mock()
                controller.network_operation = None
                controller.debug = False
                controller._show_page = mock.Mock()

                controller._change_print_state(
                    FEATHER.PrintState.PAUSED, "paused")

                self.assertEqual(
                    controller._progress_start, expected_start)
                self.assertEqual(controller._progress_floor, 0.0)
                self.assertEqual(controller._print_layers(1.0, {
                    "state": "paused", "print_duration": 10.0, "info": {},
                }), (None, 250))
                self.assertIsNone(controller._progress_source)
                self.assertFalse(controller._m73_active)
                self.assertFalse(controller.cancel_requested)

    def test_estimated_layer_is_reset_between_prints(self):
        controller = self._recovered_print_update_controller()
        controller.resurrection.status["restored"] = False
        controller.print_state = FEATHER.PrintState.PRINTING
        controller.virtual_sdcard.status["gcode_metadata"] = {
            "layer_count": 250, "object_height": 50.0}
        controller.gcode_move = StatusObject({"gcode_position": (0.0, 0.0, 50.0, 0.0)})
        controller._show_page = mock.Mock()
        controller._show_print_result = mock.Mock()
        stats = {"state": "printing", "print_duration": 100.0, "info": {}}
        self.assertEqual(controller._print_layers(1.0, stats), (250, 250))

        controller._change_print_state(FEATHER.PrintState.IDLE, "complete")
        controller.virtual_sdcard.status["gcode_metadata"] = {
            "layer_count": 100, "object_height": 20.0}
        controller.start_print_macro = SimpleNamespace(variables={"print_started": False})
        controller._change_print_state(FEATHER.PrintState.PREPARING, "printing")
        stats["print_duration"] = 0.0
        self.assertEqual(controller._print_layers(2.0, stats), (0, 100))

        controller.start_print_macro.variables["print_started"] = True
        controller._change_print_state(FEATHER.PrintState.PRINTING, "printing")
        stats.update(state="paused", print_duration=10.0)
        self.assertEqual(controller._print_layers(3.0, stats), (None, 100))

    def test_recovered_progress_prefers_m73_and_never_moves_backwards(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.resurrection = StatusObject({"restored": True})
        controller._progress_floor = 0.0
        controller._progress_start = (0.0, 0.0)
        controller._m73_start_expiry = 0.0
        controller._m73_active = False
        controller.display_status = type("Display", (), {
            "progress": 0.55, "expire_progress": 10.0})()
        controller.start_print_macro = type("Start", (), {"variables": {
            "print_started": True}})()
        controller.print_stats = StatusObject({"print_duration": 5.0})
        controller.virtual_sdcard = StatusObject({"progress": 0.52})
        controller.virtual_sdcard.status["gcode_metadata"] = {"estimated_time": 200.0}

        self.assertEqual(controller._print_progress(1.0), 0.55)
        self.assertEqual(controller._progress_source, "M73")
        controller.display_status.progress = 0.50
        controller.display_status.expire_progress = 11.0
        self.assertEqual(controller._print_progress(2.0), 0.55)

        controller._m73_active = False
        controller._m73_start_expiry = 11.0
        controller.display_status.progress = None
        controller.virtual_sdcard.status["progress"] = 0.50
        self.assertEqual(controller._print_progress(3.0), 0.55)
        self.assertEqual(controller._progress_source, "SD")
        controller.virtual_sdcard.status["progress"] = 0.60
        self.assertEqual(controller._print_progress(4.0), 0.60)

    def show_filament_action(self, temperature, target, from_pause=False):
        """The filament action page shown by the screen, as its feature gives it."""
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        rendering = RenderCapture(controller.renderer)
        controller.reactor = Reactor()
        controller.page = FEATHER.ScreenPage.FILAMENT_ACTION
        controller.filament_material = "PLA"
        controller.extruder = StatusObject({
            "temperature": temperature, "target": target})
        controller.extruder.min_extrude_temp = 170.0
        controller.feature_manager = FEATHER.LazyFeatureManager(
            controller, FEATHER.FEATURE_SPECS)
        controller.feature_manager.get("filament").from_pause = from_pause
        controller._render_screen()
        return controller, rendering

    def test_filament_continue_is_next_to_action_buttons(self):
        controller, rendering = self.show_filament_action(
            220.0, 220.0, from_pause=True)

        drawing = "\n".join(rendering.batches[-1])
        self.assertIn("FILAMENT - PLA", drawing)
        for y in (72, 164, 256):
            self.assertIn("-p 320 %d -s 460 76" % y, drawing)
        self.assertEqual(
            {FILAMENT_ACTIONS.LOAD.wire_id, FILAMENT_ACTIONS.UNLOAD.wire_id,
             FILAMENT_ACTIONS.PURGE.wire_id, FILAMENT_ACTIONS.RESUME.wire_id}
            - shown_actions(controller._screen_root), set())

    def test_filament_actions_enable_only_at_selected_target_temperature(self):
        controller, _rendering = self.show_filament_action(200.0, 250.0)
        controller.filament_material = "PETG"
        page = FILAMENT_UI.get_action_page(False)
        state = FILAMENT_UI.FilamentState
        actions = {FILAMENT_ACTIONS.LOAD.wire_id, FILAMENT_ACTIONS.UNLOAD.wire_id,
                   FILAMENT_ACTIONS.PURGE.wire_id}

        for temperature, ready, cooling in ((200.0, False, False),
                                            (248.0, True, False),
                                            (260.0, False, True)):
            with self.subTest(temperature=temperature):
                controller.extruder.status["temperature"] = temperature
                now = controller.reactor.monotonic()
                controller.feature_manager.update(now)
                controller.feature_manager.update_view(now)
                self.assertEqual(page.state[state.TEMPERATURE], temperature)
                self.assertEqual(page.state[state.READY], ready)
                self.assertEqual(page.state[state.COOLING], cooling)
                self.assertEqual(actions & shown_actions(controller._screen_root),
                                 actions if ready else set())

    def test_terminal_cancel_reports_current_reason_or_generic_result(self):
        for reason, expected in (
                ("", ""),
                ("FILAMENT RUNOUT", "Reason: FILAMENT RUNOUT")):
            with self.subTest(reason=reason):
                controller = ScenarioController.__new__(ScenarioController)
                controller.print_state = FEATHER.PrintState.PAUSED
                controller.pending_action = "print.cancel.confirm"
                controller.cancel_print_macro = type(
                    "CancelMacro", (), {
                        "variables": {"cancel_reason": reason}})()
                controller.reactor = Reactor()
                controller.debug = False
                messages = []
                controller._show_message = (
                    lambda message, page, title=None:
                    messages.append((message, page, title)))

                controller._change_print_state(
                    FEATHER.PrintState.IDLE, "cancelled")

                self.assertEqual(
                    controller.print_state, FEATHER.PrintState.IDLE)
                self.assertEqual(messages, [
                    (expected, FEATHER.ScreenPage.IDLE_HOME,
                     "Print cancelled")])

    def test_preheat_presets_respect_real_heater_limits(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.extruder = type("Extruder", (), {
            "heater": type("Heater", (), {"min_temp": 0, "max_temp": 251})()})()
        controller.heater_bed = type("Bed", (), {"min_temp": 0, "max_temp": 91})()
        self.assertEqual(controller._limited_preheat("ABS"), (250, 85))

    def test_first_manual_heat_tap_snaps_to_nearest_actual_temperature(self):
        for action, command in (
            (HEAT_ACTIONS.NOZZLE_MINUS, "M104"),
            (HEAT_ACTIONS.BED_PLUS, "M140"),
            (HEAT_ACTIONS.BED_MINUS, "M140"),
        ):
            for temperature, expected in ((25.5, 25), (28.0, 30), (68.0, 70), (22.5, 25)):
                with self.subTest(action=action.key, temperature=temperature):
                    controller = ScenarioController.__new__(ScenarioController)
                    controller.reactor = DeferredReactor()
                    heater = StatusObject({"temperature": temperature, "target": 0})
                    heater.min_temp, heater.max_temp = 0, 130
                    heater.heater = heater
                    controller.extruder = controller.heater_bed = heater
                    commands = []
                    controller._run_script = commands.append

                    controller._handle_heat_command(action)

                    self.assertEqual(commands, ["%s S%d" % (command, expected)])

    def test_first_nozzle_increase_uses_cooldown_within_heater_limits(self):
        for settings, max_temp, expected in (
            ({}, 300, "M104 S150"),
            ({"clear_cooldown_temp": 163}, 300, "M104 S163"),
            ({"clear_cooldown_temp": 163}, 151, "M104 S150"),
        ):
            with self.subTest(settings=settings, max_temp=max_temp):
                controller = ScenarioController.__new__(ScenarioController)
                controller.reactor = DeferredReactor()
                controller.params = SimpleNamespace(variables=settings)
                controller.extruder = StatusObject({"temperature": 25.5, "target": 0})
                controller.extruder.heater = SimpleNamespace(min_temp=0, max_temp=max_temp)
                commands = []
                controller._run_script = commands.append

                controller._handle_heat_command(HEAT_ACTIONS.NOZZLE_PLUS)

                self.assertEqual(commands, [expected])

    def test_manual_heat_taps_continue_from_target_and_obey_limits(self):
        for plus, minus, off, command in (
                (HEAT_ACTIONS.NOZZLE_PLUS, HEAT_ACTIONS.NOZZLE_MINUS,
                 HEAT_ACTIONS.NOZZLE_OFF, "M104"),
                (HEAT_ACTIONS.BED_PLUS, HEAT_ACTIONS.BED_MINUS,
                 HEAT_ACTIONS.BED_OFF, "M140")):
            with self.subTest(heater=command):
                controller = ScenarioController.__new__(ScenarioController)
                controller.reactor = DeferredReactor()
                heater = StatusObject({"temperature": 68.0, "target": 70.0})
                heater.min_temp = 0
                heater.max_temp = 75
                heater.heater = heater
                controller.extruder = heater
                controller.heater_bed = heater
                commands = []
                controller._run_script = commands.append

                controller._handle_heat_command(plus)
                heater.status["target"] = 70.0
                controller._handle_heat_command(minus)
                controller._handle_heat_command(off)

                self.assertEqual(commands, [
                    "%s S74" % command, "%s S65" % command,
                    "%s S0" % command])

    def test_filament_extrusion_is_blocked_when_cold(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        feature = FilamentFeature(controller)
        feature.from_pause = True
        controller.print_stats = StatusObject({"state": "paused"})
        controller.extruder = StatusObject({
            "temperature": 160, "target": 220})
        controller.extruder.min_extrude_temp = 170
        controller.gcode = GCodeRecorder()
        controller._require_idle = lambda: None
        with self.assertRaisesRegex(RuntimeError, "has not reached the target"):
            feature.handle_semantic_action(FEATHER.ScreenPage.FILAMENT_ACTION, FILAMENT_ACTIONS.LOAD)
        controller.extruder.status["temperature"] = 180
        with self.assertRaisesRegex(RuntimeError, "has not reached the target"):
            feature.handle_semantic_action(FEATHER.ScreenPage.FILAMENT_ACTION, FILAMENT_ACTIONS.PURGE)
        controller.extruder.status["temperature"] = 218
        controller._toast = lambda message: None
        feature.handle_semantic_action(FEATHER.ScreenPage.FILAMENT_ACTION, FILAMENT_ACTIONS.PURGE)
        self.assertEqual(controller.gcode.commands, ["PURGE_FILAMENT"])

    def test_idle_filament_flow_restores_original_target(self):
        controller = ScenarioController.__new__(ScenarioController)
        feature = FilamentFeature(controller)
        feature.original_target = 185
        controller.gcode = GCodeRecorder()
        pages = []
        controller._show_page = pages.append
        feature._finish(False)
        self.assertEqual(controller.gcode.commands, ["M104 S185"])
        self.assertEqual(pages, [FEATHER.ScreenPage.IDLE_HOME])

    def test_live_z_adjust_is_available_on_every_layer_when_z_is_homed(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.reactor = Reactor()
        controller.print_state = FEATHER.PrintState.PRINTING
        controller.print_stats = StatusObject(
            {"state": "printing", "info": {"current_layer": None}})
        controller.toolhead = StatusObject({"homed_axes": "xyz"})
        self.assertTrue(controller._live_z_adjust_allowed(0))
        controller.print_stats.status["info"]["current_layer"] = 1
        self.assertTrue(controller._live_z_adjust_allowed(0))
        controller.print_stats.status["info"]["current_layer"] = 2
        self.assertTrue(controller._live_z_adjust_allowed(0))
        controller.toolhead.status["homed_axes"] = "xy"
        self.assertFalse(controller._live_z_adjust_allowed(0))
        controller.toolhead.status["homed_axes"] = "xyz"
        controller.print_state = FEATHER.PrintState.PREPARING
        self.assertFalse(controller._live_z_adjust_allowed(0))

    def test_mesh_uses_auto_profile_and_selected_preheat(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.calibration_kind = "mesh"
        controller.calibration_material = "PETG"
        controller.calibration_error = None
        controller.gcode = GCodeRecorder()
        controller._require_idle = lambda: None
        controller._limited_preheat = lambda material: (245, 68)
        pages = []
        controller._show_page = pages.append
        controller._run_calibration(0)
        self.assertEqual(controller.gcode.commands,
                         ["AUTO_FULL_BED_LEVEL EXTRUDER_TEMP=245 BED_TEMP=68 PROFILE=auto",
                          "_SCHEDULE_MOTOR_OFF"])
        self.assertEqual(pages, [FEATHER.ScreenPage.CALIBRATION_RESULT])

    def test_screw_calibration_passes_selected_cleaning_path(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.calibration_kind = "screws"
        controller.calibration_material = "PETG"
        controller.calibration_clean_nozzle = False
        controller.calibration_repeat_probe = False
        controller.calibration_error = None
        controller.gcode = GCodeRecorder()
        controller._require_idle = lambda: None
        controller._limited_preheat = lambda material: (245, 68)
        pages = []
        controller._show_page = pages.append
        controller._run_calibration(0)
        self.assertEqual(controller.gcode.commands, [
            "BED_LEVEL_SCREWS_TUNE CLEAN=0"])
        self.assertEqual(pages, [FEATHER.ScreenPage.CALIBRATION_RESULT])

    def test_cancelled_calibration_result_does_not_offer_unsafe_repeat(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.calibration_kind = "screws"
        controller.calibration_error = None
        controller.calibration_cancelled = True
        batches = RenderCapture(controller.renderer).batches

        controller._render_calibration_result()

        drawing = "\n".join(batches[-1])
        self.assertIn("cal.done", drawing)
        self.assertNotIn("cal.repeat", drawing)

    def test_screw_result_response_prefix_is_not_part_of_name(self):
        for prefix in ("", "// ", "  //  "):
            for response, expected in (
                ("rear left screw (base) : x=20, y=20, z=0.10000",
                 {"name": "rear left screw", "direction": "BASE", "turns": "-"}),
                ("front right screw : x=20, y=20, z=0.20000 : adjust CCW 01:15",
                 {"name": "front right screw", "direction": "CCW", "turns": "01:15"}),
            ):
                with self.subTest(prefix=prefix, response=response):
                    self.assertEqual(ScenarioController.parse_screw_result(prefix + response), expected)

    @staticmethod
    def _screw_result_frame(controller):
        """The result page as the screen shows it: the tree and values the feature gives."""
        controller.feature_manager = FEATHER.LazyFeatureManager(controller, FEATHER.FEATURE_SPECS)
        feature = controller.feature_manager.get("calibration")
        feature.calibration_kind, feature.calibration_results = "screws", controller.calibration_results
        feature.calibration_error, feature.calibration_cancelled = None, False
        page, title, back = feature.page_content(FEATHER.ScreenPage.CALIBRATION_RESULT)
        feature.write_page_values(FEATHER.ScreenPage.CALIBRATION_RESULT)
        capture = RenderCapture(controller.renderer)
        renderer = controller.renderer
        commands = renderer.begin_page(title, back=back)
        commands += page.draw(renderer, page.state)
        renderer.send(commands)
        return capture.latest

    def test_screw_result_maps_adjustments_to_bed_corners_and_explains_turns(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.calibration_results = [controller.parse_screw_result(message) for message in (
            "// rear right screw : x=20, y=20, z=0.2 : adjust CCW 00:04",
            "// front left screw : x=20, y=20, z=0.2 : adjust CW 00:05",
            "// rear left screw (base) : x=20, y=20, z=0.1",
            "// front right screw : x=20, y=20, z=0.1 : adjust CCW 00:00",
        )]

        frame = self._screw_result_frame(controller)

        self.assertTrue(frame.has_text("ADJUST FROM BELOW"))
        self.assertTrue(frame.has_text("BASE (REFERENCE)"))
        self.assertFalse(frame.has_text("DO NOT TURN"))
        self.assertTrue(frame.has_text("CCW 00:04"))
        self.assertTrue(frame.has_text("CW 00:05"))
        self.assertTrue(frame.has_text("TURNS:CLOCK MINUTES"))
        self.assertTrue(frame.has_text("00:15 = QUARTER TURN"))
        self.assertTrue(frame.has_text("00:30 = HALF TURN"))
        self.assertTrue(frame.has_text("01:00 = FULL TURN"))
        self.assertLess(frame.text("FRONT LEFT").x, frame.text("FRONT RIGHT").x)
        self.assertLess(frame.text("REAR LEFT").y, frame.text("FRONT LEFT").y)
        self.assertTrue(frame.has_action("cal.repeat"))
        self.assertTrue(frame.has_action("cal.done"))

    def test_screw_result_uses_configured_reference_corner(self):
        class ConfigFile:
            def get_status(self, eventtime):
                del eventtime
                return {"settings": {"screws_tilt_adjust": {
                    "screw1_name": "rear left screw",
                }}}

        class Printer:
            def lookup_object(self, name, default=None):
                return ConfigFile() if name == "configfile" else default

        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.printer = Printer()
        controller.calibration_results = [
            {"name": "front left screw", "direction": "BASE", "turns": "-"},
            {"name": "front right screw", "direction": "CW", "turns": "00:02"},
            {"name": "rear right screw", "direction": "CCW", "turns": "00:04"},
            {"name": "rear left screw", "direction": "CW", "turns": "00:05"},
        ]

        frame = self._screw_result_frame(controller)

        reference = frame.text("BASE (REFERENCE)")
        self.assertGreater(reference.y, frame.text("REAR LEFT").y)
        self.assertLess(reference.y, frame.text("FRONT LEFT").y)

    def test_mesh_result_offers_repeat_discard_and_save(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.calibration_kind = "mesh"
        controller.calibration_mesh = [[-0.1, 0.0], [0.05, 0.1]]
        controller.calibration_error = None
        controller.calibration_cancelled = False
        batches = RenderCapture(controller.renderer).batches

        controller._render_calibration_result()

        drawing = "\n".join(batches[-1])
        self.assertIn("cal.repeat", drawing)
        self.assertIn("cal.mesh.discard", drawing)
        self.assertIn("cal.mesh.save", drawing)
        self.assertNotIn("cal.done", drawing)

    def test_mesh_result_save_starts_restart_ui_with_save_config(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.calibration_kind = "mesh"
        controller.calibration_mesh = [[0.0]]
        controller.calibration_error = None
        controller.calibration_cancelled = False
        restarts = []
        controller._restart_klipper = restarts.append

        controller._handle_calibration_action("cal.mesh.save")

        self.assertEqual(restarts, ["SAVE_CONFIG"])

    def test_mesh_result_discard_keeps_previous_done_behavior(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.calibration_kind = "mesh"
        controller.calibration_mesh = [[0.0]]
        controller.calibration_error = None
        controller.calibration_cancelled = False
        pages = []
        controller._show_page = pages.append

        controller._handle_calibration_action("cal.mesh.discard")

        self.assertEqual(pages, [FEATHER.ScreenPage.CALIBRATION_HOME])

    def test_mesh_save_actions_are_ignored_without_valid_result(self):
        for error, cancelled, mesh in (
                ("failed", False, [[0.0]]),
                (None, True, [[0.0]]),
                (None, False, [])):
            with self.subTest(error=error, cancelled=cancelled, mesh=mesh):
                controller = ScenarioController.__new__(ScenarioController)
                controller.calibration_kind = "mesh"
                controller.calibration_mesh = mesh
                controller.calibration_error = error
                controller.calibration_cancelled = cancelled
                controller.gcode = GCodeRecorder()
                pages = []
                controller._show_page = pages.append

                controller._handle_calibration_action("cal.mesh.save")
                controller._handle_calibration_action("cal.mesh.discard")

                self.assertEqual(controller.gcode.commands, [])
                self.assertEqual(pages, [])

    def test_cancelled_calibration_heating_is_stopped_by_screen_code(self):
        class CancelThenRecord:
            def __init__(self):
                self.commands = []

            def run_script_from_command(self, command):
                self.commands.append(command)
                if len(self.commands) == 1:
                    raise RuntimeError("Aborted")

        cases = (
            ("screws", False, "BED_LEVEL_SCREWS_TUNE CLEAN=0", "M104 S0"),
            ("screws", True,
             "BED_LEVEL_SCREWS_TUNE EXTRUDER_TEMP=245 BED_TEMP=68 CLEAN=1",
             "TURN_OFF_HEATERS"),
            ("mesh", True,
             "AUTO_FULL_BED_LEVEL EXTRUDER_TEMP=245 BED_TEMP=68 PROFILE=auto",
             "TURN_OFF_HEATERS"),
        )
        for kind, clean, start_command, cleanup_command in cases:
            with self.subTest(kind=kind, clean=clean):
                controller = ScenarioController.__new__(ScenarioController)
                controller.calibration_kind = kind
                controller.calibration_material = "PETG"
                controller.calibration_clean_nozzle = clean
                controller.calibration_repeat_probe = False
                controller.calibration_cancel_requested = True
                controller.calibration_cancel_dispatched = True
                controller.calibration_cancelled = False
                controller.calibration_error = None
                controller.gcode = CancelThenRecord()
                controller._require_idle = lambda: None
                controller._limited_preheat = lambda material: (245, 68)
                pages = []
                controller._show_page = pages.append

                controller._run_calibration(0)

                self.assertEqual(
                    controller.gcode.commands,
                    [start_command, cleanup_command, "_SCHEDULE_MOTOR_OFF"])
                self.assertTrue(controller.calibration_cancelled)
                self.assertIsNone(controller.calibration_error)
                self.assertEqual(
                    pages, [FEATHER.ScreenPage.CALIBRATION_RESULT])

    def test_screw_repeat_starts_probe_immediately_without_confirm(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.calibration_kind = "screws"
        controller.calibration_results = [{"name": "old"}]
        controller.calibration_mesh = []
        controller.calibration_error = None
        controller.reactor = DeferredReactor()
        controller.gcode = GCodeRecorder()
        controller._require_idle = lambda: None
        pages = []
        controller._show_page = pages.append
        controller._handle_calibration_action("cal.repeat")
        self.assertEqual(pages, [FEATHER.ScreenPage.CALIBRATION_PROGRESS])
        self.assertTrue(controller.calibration_repeat_probe)
        self.assertEqual(controller.calibration_results, [])
        self.assertEqual(len(controller.reactor.callbacks), 1)
        self.assertEqual(
            controller.gcode.commands, ["_CANCEL_DELAYED_COMMANDS"])

        controller.gcode.commands[:] = []
        controller._show_page = pages.append
        controller._run_calibration(0)
        self.assertEqual(controller.gcode.commands, ["BED_LEVEL_SCREWS_PROBE"])

    def test_calibration_error_returns_result_page(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.calibration_kind = "mesh"
        controller.calibration_material = "PLA"
        controller.calibration_error = None
        controller.gcode = FailingGCode()
        controller._require_idle = lambda: None
        controller._limited_preheat = lambda material: (220, 60)
        pages = []
        controller._show_page = pages.append
        with self.assertLogs(level="ERROR"):
            controller._run_calibration(0)
        self.assertEqual(controller.calibration_error, "macro failed")
        self.assertEqual(pages, [FEATHER.ScreenPage.CALIBRATION_RESULT])

    def test_calibration_shutdown_preserves_firmware_restart_screen(self):
        class ShutdownGCode:
            def run_script_from_command(self, command):
                raise RuntimeError("opaque command failure")

        controller = ScenarioController.__new__(ScenarioController)
        controller.calibration_kind = "mesh"
        controller.calibration_material = "PLA"
        controller.calibration_error = None
        controller.calibration_cancel_requested = False
        controller.gcode = ShutdownGCode()
        controller.renderer = FEATHER.FeatherRenderer()
        blank_page(controller, FEATHER.ScreenPage.CALIBRATION_PROGRESS)
        controller._show_error('MCU shutdown', '', 'firmware_restart')
        controller.renderer.freeze_output()
        controller._require_idle = lambda: None
        controller._limited_preheat = lambda material: (220, 60)
        rendered = []
        controller._render_calibration_result = lambda: rendered.append(True)

        with self.assertLogs(level="ERROR"):
            controller._run_calibration(0)

        self.assertEqual(controller.calibration_error, "opaque command failure")
        self.assertEqual(controller._current_dialog(), FEATHER.ScreenDialog.ERROR)
        self.assertEqual(rendered, [])

    def test_workflow_pages_cannot_replace_firmware_restart_screen(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        blank_page(controller, FEATHER.ScreenPage.CALIBRATION_PROGRESS)
        controller._show_error('MCU shutdown', '', 'firmware_restart')
        controller.renderer.freeze_output()
        controller._stop_joystick = lambda: None
        rendered = []
        controller._render_calibration_result = lambda: rendered.append(True)

        controller._show_page(FEATHER.ScreenPage.CALIBRATION_RESULT)

        self.assertEqual(controller._current_dialog(), FEATHER.ScreenDialog.ERROR)
        self.assertEqual(rendered, [])

    def test_frozen_shutdown_screen_ignores_late_action_error_page(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        blank_page(controller, FEATHER.ScreenPage.CALIBRATION_PROGRESS)
        controller.print_state = FEATHER.PrintState.IDLE
        controller.last_action_time = 0
        controller.pending_action = None
        controller.reactor = Reactor(now=100)
        controller._show_error('MCU shutdown', '', 'firmware_restart')
        controller.renderer.freeze_output()
        painted = len(batches)

        controller._show_message(
            "opaque command failure", FEATHER.ScreenPage.CONTROL_HOME)

        self.assertEqual(controller._current_dialog(), FEATHER.ScreenDialog.ERROR)
        self.assertEqual(controller.page, FEATHER.ScreenPage.CALIBRATION_PROGRESS)
        self.assertEqual(len(batches), painted)

    def test_frozen_shutdown_screen_preserves_recovery_hitbox_generation(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        blank_page(controller, FEATHER.ScreenPage.CALIBRATION_PROGRESS)
        controller._show_terminal_error('Shutdown due to M112 command', 'shutdown', 'firmware_restart')
        generation = controller.renderer.generation

        controller._show_message(
            "Shutdown due to M112 command; use FIRMWARE_RESTART",
            FEATHER.ScreenPage.CALIBRATION_PROGRESS)

        self.assertEqual(controller.renderer.generation, generation)
        self.assertEqual(controller._find_dialog(FEATHER.ScreenDialog.ERROR).content['message'],
                         "Shutdown due to M112 command")
        self.assertEqual(controller._find_dialog(FEATHER.ScreenDialog.ERROR).content['category'], "shutdown")
        self.assertEqual(controller._find_dialog(FEATHER.ScreenDialog.ERROR).content['recovery'], "firmware_restart")

    def test_error_classification_honors_firmware_restart_state_message(self):
        classify = FEATHER.FeatherScreen._classify_error
        self.assertIsNone(classify("MCU 'mcu' shutdown: Timer too close"))
        self.assertIsNone(classify("Lost communication with MCU 'mcu'"))
        self.assertEqual(
            classify("ADC out of range", "shutdown"),
            "firmware_restart")
        self.assertEqual(
            classify(
                "MCU 'mcu' shutdown: Timer too close\n"
                "Once the underlying issue is corrected, use the "
                "\"FIRMWARE_RESTART\" command.",
                "error"),
            "firmware_restart")
        self.assertEqual(
            classify("Option 'foo' is not valid", "error"),
            "restart")
        self.assertIsNone(classify("Klipper disconnected", "disconnect"))
        self.assertIsNone(classify("Home X before moving"))

    def test_shutdown_event_owns_firmware_restart_screen(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.shutdown_active = False
        controller.renderer = FEATHER.FeatherRenderer()
        controller.renderer._loop = mock.Mock(running=True)  # Typer is running.
        rendering = RenderCapture(controller.renderer)
        blank_page(controller, FEATHER.ScreenPage.CALIBRATION_PROGRESS)
        controller.printer = type("Printer", (), {
            "get_state_message": lambda self: (
                "Shutdown due to M112 command\nPrinter is shutdown",
                "shutdown"),
        })()
        stopped = []
        controller._deactivate_components = lambda: stopped.append(True)

        controller._shutdown()

        self.assertTrue(controller.shutdown_active)
        self.assertEqual(stopped, [True])
        self.assertTrue(controller.renderer.output_frozen)
        error = controller._find_dialog(FEATHER.ScreenDialog.ERROR)
        self.assertEqual(error.content["recovery"], "firmware_restart")
        self.assertTrue(error.content["terminal"])
        self.assertTrue(rendering.latest.has_action("error.firmware_restart"))

    def test_disconnect_writes_the_final_screen_then_stops_the_frame_loop(self):
        # A Klipper restart builds the next screen in this process; this
        # screen's frame loop must not keep owning Typer.
        for restart_pending in (False, True):
            with self.subTest(restart_pending=restart_pending):
                controller = ScenarioController.__new__(ScenarioController)
                controller.shutdown_active = False
                controller.restart_pending = restart_pending
                controller.renderer = FEATHER.FeatherRenderer()
                controller.renderer.configure_worker(lambda old, new: None)
                controller.renderer._loop = mock.Mock(running=True)
                rendering = RenderCapture(controller.renderer)
                written_before_stop = []
                controller.renderer._loop.stop.side_effect = (
                    lambda: written_before_stop.append(len(rendering.submitted)))
                blank_page(controller)
                controller._deactivate_components = lambda: None
                painted = len(rendering.submitted)

                controller._disconnect()

                self.assertEqual(written_before_stop, [len(rendering.submitted)])
                error = controller._find_dialog(FEATHER.ScreenDialog.ERROR)
                if restart_pending:
                    self.assertIsNone(error)
                    self.assertEqual(len(rendering.submitted), painted)
                else:
                    self.assertEqual(error.content["category"], "disconnect")
                    self.assertGreater(len(rendering.submitted), painted)

    def test_shutdown_screen_replaces_a_prompt_even_if_deactivation_fails(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.shutdown_active = False
        controller.renderer = FEATHER.FeatherRenderer()
        controller.renderer._loop = mock.Mock(running=True)
        rendering = RenderCapture(controller.renderer)
        blank_page(controller)
        controller._handle_gcode_output("\n".join((
            "// action:prompt_begin Material menu",
            "// action:prompt_text Select a material",
            "// action:prompt_button PETG",
            "// action:prompt_show")))
        controller.printer = type("Printer", (), {
            "get_state_message": lambda self: (
                "MCU 'mcu' shutdown: Timer too close\nPrinter is shutdown",
                "shutdown"),
        })()

        def deactivate():
            raise RuntimeError("component cleanup failed")

        controller._deactivate_components = deactivate
        with self.assertLogs(level="ERROR"):
            controller._shutdown()

        self.assertEqual(
            controller._current_dialog(), FEATHER.ScreenDialog.ERROR)
        self.assertIsNone(
            controller._find_dialog(FEATHER.ScreenDialog.ACTION_PROMPT))
        self.assertTrue(rendering.latest.has_action("error.firmware_restart"))

    def test_error_page_offers_firmware_restart_recovery(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        rendering = RenderCapture(controller.renderer)
        batches = rendering.batches
        blank_page(controller)

        controller._show_error("MCU 'mcu' shutdown: Timer too close", '', 'firmware_restart')

        drawing = "\n".join(batches[-1])
        self.assertIn(controller._find_dialog(FEATHER.ScreenDialog.ERROR).content['message'], drawing)
        self.assertEqual(rendering.latest.button("error.firmware_restart").state, "danger")
        self.assertIn("MCU RESTART REQUIRED", drawing)

    def test_weight_limit_shutdown_explains_value_and_recovery(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        blank_page(controller)
        controller.params = type("Params", (), {
            "variables": {"weight_check_max": 1200}})()

        controller._show_error('Shutdown due to sensor value exceeding the limit (weightValue: 1284.75)\nPrinter is shutdown', 'shutdown', 'firmware_restart')

        drawing = "\n".join(batches[-1])
        rendered = " ".join(re.findall(r'-t "([^"]+)"', drawing))
        body = [re.search(r'-t "([^"]+)"', command).group(1)
                for command in batches[-1]
                if '-f "JetBrainsMono 8pt"' in command]
        self.assertIn("BED PRESSURE LIMIT", rendered)
        self.assertEqual(len(body), 5)
        self.assertIn("protect the bed", body[0])
        self.assertIn("pressure exceeded", body[1])
        self.assertIn("Measured load: 1284.75 g", body[2])
        self.assertIn("Limit: 1200 g", body[2])
        self.assertIn("nozzle collision or load-cell fault", body[3])
        self.assertIn("Restart firmware", body[4])
        self.assertTrue(all(
            controller.renderer.text_width(line, "JetBrainsMono 8pt") <= 644
            for line in body))
        self.assertRegex(drawing, r"--batch fill -p 50 \d+ -s 700 \d+")
        self.assertNotIn("MCU RESTART REQUIRED", rendered)
        self.assertIn("error.firmware_restart", controller.renderer.shown_actions())

    def test_m112_shutdown_explains_emergency_stop_and_recovery(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        blank_page(controller)

        controller._show_error('Shutdown due to M112 command\nPrinter is shutdown', 'shutdown', 'firmware_restart')

        drawing = "\n".join(batches[-1])
        rendered = " ".join(re.findall(r'-t "([^"]+)"', drawing))
        self.assertIn("EMERGENCY STOP", rendered)
        self.assertIn("M112 emergency stop was requested", rendered)
        self.assertIn("Check the printer before restarting firmware", rendered)
        self.assertNotIn("MCU RESTART REQUIRED", rendered)
        self.assertIn("error.firmware_restart", controller.renderer.shown_actions())

    def test_webhooks_shutdown_explains_remote_request_and_recovery(self):
        for separator in (". ", "\n"):
            with self.subTest(separator=separator):
                controller = ScenarioController.__new__(ScenarioController)
                controller.renderer = FEATHER.FeatherRenderer()
                batches = RenderCapture(controller.renderer).batches
                blank_page(controller)

                controller._show_error('Shutdown due to webhooks request' + separator + 'Once the underlying issue is corrected, use the FIRMWARE_RESTART command to reset the firmware.', 'shutdown', 'firmware_restart')

                drawing = "\n".join(batches[-1])
                rendered = " ".join(re.findall(r'-t "([^"]+)"', drawing))
                self.assertIn("REMOTE SHUTDOWN", rendered)
                self.assertIn("connected app or remote client", rendered)
                self.assertIn("Check why the request was sent", rendered)
                self.assertNotIn("MCU RESTART REQUIRED", rendered)
                self.assertNotIn("M112 emergency stop", rendered)
                self.assertIn("error.firmware_restart", controller.renderer.shown_actions())

    def test_touch_warning_covers_and_restores_frozen_restart_dialog(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        controller.page = FEATHER.ScreenPage.CALIBRATION_PROGRESS
        controller._paint_page = lambda feature=None: controller.renderer.send(
            controller.renderer.begin_page("Current page"))
        controller.touch_available = True
        controller.renderer.footer(
            "NOZZLE 21/220C | BED 24/60C", "192.168.2.4 | IDLE")
        controller._ensure_screen_root().paint()
        controller._show_terminal_error('MCU shutdown', '', 'firmware_restart')
        controller._show_page = lambda page: controller._render_dialog()

        controller._handle_touch_device_status(False)

        self.assertFalse(controller.touch_available)
        self.assertIsNotNone(controller._find_dialog(FEATHER.ScreenDialog.TOUCH_UNAVAILABLE))
        self.assertTrue(controller.renderer.output_frozen)
        self.assertIn("TOUCH INPUT UNAVAILABLE", "\n".join(batches[-1]))

        controller._handle_touch_device_status(True)

        self.assertTrue(controller.touch_available)
        self.assertIsNone(controller._find_dialog(FEATHER.ScreenDialog.TOUCH_UNAVAILABLE))
        self.assertTrue(controller.renderer.output_frozen)
        self.assertIn("MCU shutdown", "\n".join(batches[-1]))
        self.assertTrue(any("192.168.2.4 | IDLE" in "\n".join(batch)
                            for batch in batches))
        self.assertIn(
            "error.firmware_restart", controller.renderer.shown_actions())

    def test_error_arriving_under_touch_warning_survives_reconnection(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        controller.page = FEATHER.ScreenPage.MAIN_MENU
        controller._paint_page = lambda: controller.renderer.send(
            controller.renderer.begin_page("Ready") + controller.renderer.button(
                "ready.confirm", 220, 300, 360, 100, "CONTINUE"))
        controller._render_screen()
        controller.touch_available = True
        controller._handle_touch_device_status(False)

        controller._show_terminal_error("MCU shutdown", "shutdown", "firmware_restart")

        self.assertEqual([layer.kind for layer in controller._ensure_screen_root().layers],
                         [FEATHER.ScreenDialog.ERROR,
                          FEATHER.ScreenDialog.TOUCH_UNAVAILABLE])
        self.assertIsNotNone(controller._find_dialog(FEATHER.ScreenDialog.TOUCH_UNAVAILABLE))
        self.assertIn("TOUCH INPUT UNAVAILABLE", "\n".join(batches[-1]))

        controller._handle_touch_device_status(True)

        self.assertIsNone(controller._find_dialog(FEATHER.ScreenDialog.TOUCH_UNAVAILABLE))
        self.assertTrue(controller.renderer.output_frozen)
        self.assertEqual(controller._current_dialog(), FEATHER.ScreenDialog.ERROR)
        self.assertIn("MCU shutdown", "\n".join(batches[-1]))
        self.assertIn("error.firmware_restart", controller.renderer.shown_actions())

    def test_runtime_error_under_touch_warning_is_revealed_unfrozen(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        rendering = RenderCapture(controller.renderer)
        controller.page = FEATHER.ScreenPage.MAIN_MENU
        controller._paint_page = lambda: controller.renderer.send(
            controller.renderer.begin_page("Ready") + controller.renderer.button(
                "ready.confirm", 220, 300, 360, 100, "CONTINUE"))
        controller._render_screen()
        controller.touch_available = True
        controller._handle_touch_device_status(False)

        controller._show_error("Option 'foo' is not valid", "error")
        controller._handle_touch_device_status(False)

        self.assertEqual([layer.kind for layer in controller._ensure_screen_root().layers],
                         [FEATHER.ScreenDialog.ERROR,
                          FEATHER.ScreenDialog.TOUCH_UNAVAILABLE])

        controller._handle_touch_device_status(True)

        self.assertFalse(controller.renderer.output_frozen)
        self.assertEqual(controller._current_dialog(), FEATHER.ScreenDialog.ERROR)
        self.assertTrue(rendering.latest.has_action("error.restart"))

    def test_touch_warning_waits_until_startup_loader_is_replaced(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller._paint_page = lambda: controller.renderer.send(
            controller.renderer.begin_page("Ready") + controller.renderer.button(
                "ready.confirm", 220, 300, 360, 100, "CONTINUE"))
        batches = RenderCapture(controller.renderer).batches
        controller.touch_available = True
        controller.restart_pending = True

        controller._handle_touch_device_status(False)

        self.assertFalse(controller.touch_available)
        self.assertIsNone(controller._find_dialog(FEATHER.ScreenDialog.TOUCH_UNAVAILABLE))
        self.assertEqual(batches, [])

        controller.restart_pending = False
        commands = controller.renderer.begin_page("Ready")
        commands += controller.renderer.button(
            "ready.confirm", 220, 300, 360, 100, "CONTINUE")
        controller.renderer.send(commands)
        controller._show_touch_unavailable()

        self.assertIsNotNone(controller._find_dialog(FEATHER.ScreenDialog.TOUCH_UNAVAILABLE))
        self.assertIn("TOUCH INPUT UNAVAILABLE", "\n".join(batches[-1]))

    def test_system_shutdown_surface_owns_late_teardown_events(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        controller.shutdown_active = False
        controller.system_shutdown_active = False
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller.touch_available = True

        controller._handle_gcode_output(
            "// action:forge_x_shutting_down")

        self.assertTrue(controller.system_shutdown_active)
        self.assertTrue(controller.renderer.output_frozen)
        shutdown = "\n".join(batches[-1])
        self.assertIn("FORGE-X", shutdown)
        self.assertIn("SHUTTING DOWN", shutdown)
        batch_count = len(batches)

        controller._handle_touch_device_status(False)
        controller._shutdown()
        controller._handle_gcode_output("// action:forge_x_redraw")

        self.assertFalse(controller.touch_available)
        self.assertIsNone(controller._find_dialog(FEATHER.ScreenDialog.TOUCH_UNAVAILABLE))
        self.assertEqual(len(batches), batch_count)
        self.assertTrue(controller.renderer.output_frozen)

        controller._disconnect()

        self.assertEqual(len(batches), batch_count)

    def test_system_shutdown_replaces_the_firmware_error_after_klipper_stops(self):
        controller = base_controller()
        controller.renderer = FEATHER.FeatherRenderer()
        controller.renderer._loop = mock.Mock(running=True)
        capture = RenderCapture(controller.renderer)
        blank_page(controller)
        controller.printer = SimpleNamespace(get_state_message=lambda: ("Shutdown due to M112", "shutdown"))
        controller.joystick_timer = controller.timer = controller.startup_timer = None

        controller._shutdown()
        self.assertTrue(capture.latest.has_action("error.firmware_restart"))

        controller._handle_gcode_output("// action:forge_x_shutting_down")
        self.assertTrue(capture.latest.has_text("SHUTTING DOWN"))
        self.assertFalse(capture.latest.has_action("error.firmware_restart"))
        self.assertTrue(controller.renderer.output_frozen)

    def test_system_shutdown_screen_follows_touch_warning(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        capture = RenderCapture(controller.renderer)
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        paint_home(controller, lambda: controller.renderer.send(
            controller.renderer.begin_page("Ready") + controller.renderer.button(
                "ready.confirm", 220, 300, 360, 100, "CONTINUE")))
        controller.shutdown_active = False
        controller.system_shutdown_active = False
        controller.boot_screen_held = False
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller.touch_available = True

        commands = controller.renderer.begin_page("Ready")
        commands += controller.renderer.button(
            "ready.confirm", 220, 300, 360, 100, "CONTINUE")
        controller.renderer.send(commands)
        controller._handle_touch_device_status(False)

        controller._handle_gcode_output(
            "// action:forge_x_shutting_down")

        self.assertTrue(any("TOUCH INPUT UNAVAILABLE" in "\n".join(batch)
                            for batch in capture.batches))
        shutdown = capture.submitted[-1]
        drawing = "\n".join(shutdown.commands)
        self.assertIn("FORGE-X", drawing)
        self.assertIn("SHUTTING DOWN", drawing)
        self.assertNotIn("TOUCH INPUT UNAVAILABLE", drawing)

    def test_root_service_redraws_the_current_page(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.page = FEATHER.ScreenPage.CONTROL_HEAT
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        controller._paint_page = lambda feature=None: controller.renderer.send(
            controller.renderer.begin_page("Control heat"))
        root = controller._ensure_screen_root()
        controller.renderer.footer(
            "NOZZLE 21/220C | BED 24/60C", "192.168.2.4 | IDLE")
        root.paint()
        batches.clear()

        def show_page(page):
            self.assertEqual(page, FEATHER.ScreenPage.CONTROL_HEAT)
            root.paint()

        controller._show_page = show_page

        controller._handle_gcode_output("// action:forge_x_redraw")

        drawing = "\n".join(batches[-1])
        footer_clear = controller.renderer.fill(
            0, UI.FOOTER_Y - 2, UI.SCREEN_WIDTH,
            UI.SCREEN_HEIGHT - (UI.FOOTER_Y - 2),
            UI.ThemeColor.BACKGROUND)
        self.assertIn(footer_clear, drawing)
        self.assertIn("192.168.2.4 | IDLE", drawing)

    def test_root_service_redraw_releases_boot_screen_without_waiting(self):
        events = []

        class Renderer:
            output_frozen = False

        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = Renderer()
        controller.boot_screen_held = True
        controller.startup_timer = None
        controller.print_state = FEATHER.PrintState.IDLE
        controller.page = FEATHER.ScreenPage.CONTROL_HEAT
        controller._ensure_renderer_started = (
            lambda: events.append("ensure-renderer"))
        controller._show_page = lambda page: events.append(("show", page))

        with mock.patch.object(FEATHER.os.path, "exists", return_value=False):
            controller._handle_gcode_output("// action:forge_x_redraw")

        self.assertFalse(controller.boot_screen_held)
        # Starting the renderer clears the panel for the hand-off.
        self.assertEqual(events, [
            "ensure-renderer", ("show", FEATHER.ScreenPage.CONTROL_HEAT),
        ])

    def test_the_renderer_starts_when_the_boot_screen_is_released(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = mock.Mock(active=False, output_frozen=False)
        controller.boot_screen_held = True
        controller.print_state = FEATHER.PrintState.IDLE
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller._show_page = mock.Mock()

        # Typer is not launched while Forge-X's boot screen owns the panel.
        self.assertFalse(controller._ensure_renderer_started())
        controller.renderer.start.assert_not_called()

        with mock.patch.object(FEATHER.os.path, "exists", return_value=False):
            self.assertTrue(controller._release_boot_screen())

        controller.renderer.start.assert_called_once_with()
        controller._show_page.assert_called_once_with(FEATHER.ScreenPage.IDLE_HOME)

    def test_a_screen_frozen_during_the_boot_hold_is_drawn_and_stays_frozen(self):
        drawn = []

        class Renderer:
            active = False
            output_frozen = True

            def start(self):
                # As the renderer's start: it thaws the output.
                self.output_frozen = False

            def freeze_output(self):
                self.output_frozen = True

        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = Renderer()
        controller.boot_screen_held = True
        controller.print_state = FEATHER.PrintState.IDLE
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller._show_page = lambda page: drawn.append(
            (page, controller.renderer.output_frozen))

        with mock.patch.object(FEATHER.os.path, "exists", return_value=False):
            self.assertTrue(controller._release_boot_screen())

        self.assertEqual(drawn, [(FEATHER.ScreenPage.IDLE_HOME, False)])
        self.assertTrue(controller.renderer.output_frozen)

    def test_touch_warning_waits_for_boot_screen_release(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        capture = RenderCapture(controller.renderer)
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller._paint_page = lambda: controller.renderer.send(
            controller.renderer.begin_page("Ready") + controller.renderer.button(
                "ready.confirm", 220, 300, 360, 100, "CONTINUE"))
        controller.boot_screen_held = True
        controller.print_state = FEATHER.PrintState.IDLE
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller.touch_available = False
        controller.system_shutdown_active = False
        controller._ensure_renderer_started = lambda: False

        commands = controller.renderer.begin_page("Ready")
        commands += controller.renderer.button(
            "ready.confirm", 220, 300, 360, 100, "CONTINUE")
        controller.renderer.send(commands)

        self.assertFalse(controller._show_touch_unavailable())
        self.assertIsNone(controller._find_dialog(FEATHER.ScreenDialog.TOUCH_UNAVAILABLE))
        self.assertFalse(controller.renderer.output_frozen)

        def show_page(page):
            self.assertEqual(page, FEATHER.ScreenPage.IDLE_HOME)
            page_commands = controller.renderer.begin_page("Ready")
            page_commands += controller.renderer.button(
                "ready.confirm", 220, 300, 360, 100, "CONTINUE")
            controller.renderer.send(page_commands)
            controller._show_touch_unavailable()

        controller._show_page = show_page

        with mock.patch.object(FEATHER.os.path, "exists", return_value=False):
            self.assertTrue(controller._release_boot_screen())

        self.assertFalse(controller.boot_screen_held)
        self.assertIsNotNone(controller._find_dialog(FEATHER.ScreenDialog.TOUCH_UNAVAILABLE))
        self.assertTrue(controller.renderer.output_frozen)
        self.assertTrue(capture.latest.has_text("TOUCH INPUT UNAVAILABLE"))

    def test_boot_screen_release_waits_while_marker_exists(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.boot_screen_held = True
        controller.renderer = mock.Mock()
        controller._ensure_renderer_started = mock.Mock()

        with mock.patch.object(FEATHER.os.path, "exists", return_value=True):
            released = controller._release_boot_screen()

        self.assertFalse(released)
        self.assertTrue(controller.boot_screen_held)
        controller._ensure_renderer_started.assert_not_called()

    def test_startup_timer_rechecks_busy_screen_without_drawing(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.boot_screen_held = True
        controller._release_boot_screen = mock.Mock(return_value=False)

        wake = controller._startup_tick(100.0)

        self.assertEqual(wake, 100.0 + FEATHER.STARTUP_ANIMATION_PERIOD)
        controller._release_boot_screen.assert_called_once_with()

    def test_periodic_update_rechecks_boot_screen_after_ready(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.print_state = FEATHER.PrintState.IDLE
        controller._release_boot_screen = mock.Mock(return_value=False)
        controller._update_cycle = mock.Mock(return_value=123.0)

        wake = controller._update(100.0)

        self.assertEqual(wake, 123.0)
        controller._release_boot_screen.assert_called_once_with()
        controller._update_cycle.assert_called_once_with(100.0)

    def test_touch_device_protocol_dispatches_availability_transitions(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = SimpleNamespace(process_events=lambda eventtime: typer_events(
            lambda wire: wire, "touch-device unavailable", "touch-device connected"))
        transitions = []
        controller._handle_touch_device_status = transitions.append

        controller._process_touch_events(100.0)

        self.assertEqual(transitions, [False, True])

    def test_shutdown_message_is_wrapped_inside_dialog(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        blank_page(controller)

        controller._show_error('Shutdown caused by a toolhead communication timeout while the printer was waiting for the motion queue to finish safely', '', 'firmware_restart')

        drawing = "\n".join(batches[-1])
        self.assertRegex(
            drawing, r"--batch fill -p 50 \d+ -s 700 \d+ -c 050c0f")
        text_commands = [line for line in batches[-1]
                         if ('--batch text ' in line
                             and '-f "JetBrainsMono 8pt"' in line)]
        fragments = [re.search(r'-t "([^"]+)"', line).group(1)
                     for line in text_commands]
        self.assertGreater(len(fragments), 1)
        self.assertEqual(' '.join(fragments), controller._find_dialog(FEATHER.ScreenDialog.ERROR).content['message'] +
                         " Check the printer, then restart the MCU.")
        self.assertNotIn(dialog_ui.NEXT_PAGE.wire_id, controller.renderer.shown_actions())

    def test_timer_too_close_error_remains_reachable_across_pages(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        rendering = RenderCapture(controller.renderer)
        batches = rendering.batches
        blank_page(controller)
        controller._show_error("MCU 'mcu' shutdown: Timer too close. This often indicates that the host computer is overloaded. Check the Klipper log and the host load. Once the underlying issue is corrected, use the FIRMWARE_RESTART command to reset the firmware, reload the config, and restart the host software. Printer is shutdown.", '', 'firmware_restart')


        fragments = []
        for page in range(2):
            if page:
                controller._turn_dialog_page(dialog_ui.NEXT_PAGE)
            body = [command for command in batches[-1]
                    if ('--batch text ' in command
                        and '-f "JetBrainsMono 8pt"' in command
                        and re.search(r'--max-width ([2-9]\d{2})', command))]
            fragments.extend(re.search(r'-t "([^"]+)"', command).group(1)
                             for command in body)
            self.assertGreaterEqual(
                rendering.latest.button("error.firmware_restart").bounds.y
                - int(re.search(r'-p \d+ (\d+)', body[-1]).group(1)) - 11,
                30)
        self.assertEqual(
            " ".join(fragments), controller._find_dialog(FEATHER.ScreenDialog.ERROR).content['message'] +
            " Check the printer, then restart the MCU.")
        self.assertNotIn(dialog_ui.NEXT_PAGE.wire_id, controller.renderer.shown_actions())

    def test_print_outcome_dialog_uses_status_heading_and_standard_action(self):
        for title, message in (("Print finished", ""),
                               ("Print cancelled", "Reason: FILAMENT RUNOUT"),
                               ("Print failed", "")):
            with self.subTest(title=title):
                controller = ScenarioController.__new__(ScenarioController)
                controller.renderer = FEATHER.FeatherRenderer()
                rendering = RenderCapture(controller.renderer)
                batches = rendering.batches
                controller.page = FEATHER.ScreenPage.IDLE_HOME
                controller._paint_page = lambda: controller.renderer.send(
                    controller.renderer.begin_page("Ready") + controller.renderer.button(
                        "ready.confirm", 220, 300, 360, 100, "CONTINUE"))
                controller.page = FEATHER.ScreenPage.IDLE_HOME

                controller._show_message(
                    message, FEATHER.ScreenPage.IDLE_HOME, title=title)

                drawing = "\n".join(batches[-1])
                self.assertIn(title.upper(), drawing)
                self.assertNotIn('-t "MESSAGE"', drawing)
                if message:
                    self.assertIn(message, drawing)
                    self.assertIn('-f "JetBrainsMono 8pt"', drawing)
                button = rendering.latest.button("message.ok")
                self.assertEqual(button.font, "JetBrainsMono Bold 12pt")
                self.assertLessEqual(button.bounds.y + button.bounds.height, 422)

    def test_long_shutdown_message_reflows_and_pages_inside_content(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        blank_page(controller)
        controller._show_error("MCU 'mcu' shutdown: Timer too close\n" + 'Once the underlying issue is corrected, reload the\nconfig and restart the host software. ' * 5 + '\nPrinter is shutdown', '', 'firmware_restart')

        normalized = " ".join(controller._find_dialog(FEATHER.ScreenDialog.ERROR).content['message'].split())
        fragments = []
        for page in range(20):
            if page:
                controller._turn_dialog_page(dialog_ui.NEXT_PAGE)
            drawing = "\n".join(batches[-1])
            panels = re.findall(
                r"--batch fill -p (\d+) (\d+) -s (\d+) (\d+) -c 050c0f",
                drawing)
            panel = next((item for item in panels if int(item[3]) >= 220), None)
            self.assertIsNotNone(panel)
            x, y, width, height = (int(value) for value in panel)
            self.assertEqual(x + width // 2, 400)
            self.assertGreaterEqual(width, 480)
            self.assertGreaterEqual(y, 74)
            self.assertLessEqual(y + height, 422)
            self.assertIn("error.firmware_restart", controller.renderer.shown_actions())
            if page:
                self.assertIn(dialog_ui.PREVIOUS_PAGE.wire_id, controller.renderer.shown_actions())
            fragments.extend(
                re.search(r'-t "([^"]+)"', command).group(1)
                for command in batches[-1]
                if ('--batch text ' in command
                    and '-f "JetBrainsMono 8pt"' in command
                    and re.search(r'--max-width ([2-9]\d{2})', command)))
            if dialog_ui.NEXT_PAGE.wire_id not in controller.renderer.shown_actions():
                break
        else:
            self.fail("error pagination did not terminate")

        self.assertGreater(page, 0)

        self.assertEqual(" ".join(fragments), normalized +
                         " Check the printer, then restart the MCU.")

    def test_action_prompt_renders_groups_footer_and_pagination(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        batches = RenderCapture(controller.renderer).batches
        blank_page(controller)

        controller._handle_gcode_output("\n".join((
            "// action:prompt_begin Material menu",
            "// action:prompt_text Select a profile",
            "// action:prompt_button_group_start",
            "// action:prompt_button PLA",
            "// action:prompt_button PETG",
            "// action:prompt_button_group_end",
            "// action:prompt_button ABS",
            "// action:prompt_button ASA",
            "// action:prompt_button PA",
            "// action:prompt_footer_button CANCEL",
            "// action:prompt_show")))

        drawing = "\n".join(batches[-1])
        self.assertIn("--batch clear-hitboxes --layer base", drawing)
        self.assertIn(controller.renderer.modal_scrim(), batches[-1])
        self.assertIn("MATERIAL MENU", drawing)
        self.assertIn("Select a profile", drawing)
        for index, shown in ((0, True), (5, True), (4, False)):
            self.assertEqual(prompt_wire(controller, index) in drawing, shown)
        self.assertIn(dialog_ui.NEXT_PAGE.wire_id, drawing)

    def test_firmware_restart_action_switches_to_animated_startup(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        blank_page(controller)
        controller._show_error('shutdown', 'shutdown', 'firmware_restart')
        controller.renderer.freeze_output()
        controller.shutdown_active = True
        controller.restart_pending = False
        controller.startup_phase = 3
        controller.startup_timer = None
        controller.timer = None
        started = []
        controller._start_pre_ready_ui = (
            lambda restarting=False: started.append(restarting))
        controller.gcode = GCodeRecorder()
        controller.reactor = Reactor()
        controller.command_depth = 0

        controller._handle_dialog_action(DialogRoute.FIRMWARE_RESTART)

        self.assertEqual(started, [True])
        self.assertEqual(controller.gcode.commands, ["FIRMWARE_RESTART"])
        self.assertEqual(controller.startup_phase, 0)
        self.assertIsNone(controller._find_dialog(FEATHER.ScreenDialog.ERROR))
        self.assertFalse(controller.shutdown_active)
        self.assertTrue(controller.restart_pending)

    def test_restart_ui_is_drawn_before_restart_command(self):
        events = []

        class RestartGCode:
            def run_script_from_command(self, command):
                events.append(("command", command))

        controller = ScenarioController.__new__(ScenarioController)
        controller.shutdown_active = False
        controller.restart_pending = False
        controller.renderer = type("Renderer", (), {
            "thaw_output": lambda self: events.append(("thaw", None)),
        })()
        controller.startup_phase = 3
        controller.startup_timer = None
        controller.timer = None
        controller._start_pre_ready_ui = (
            lambda restarting=False: events.append(("startup", restarting)))
        controller.gcode = RestartGCode()
        controller.reactor = Reactor()
        controller.command_depth = 0

        controller._restart_klipper("SAVE_CONFIG")

        self.assertEqual(events, [
            ("thaw", None),
            ("startup", True),
            ("command", "SAVE_CONFIG"),
        ])
        self.assertTrue(controller.restart_pending)
        self.assertEqual(controller.startup_phase, 0)

        controller._restart_klipper("SAVE_CONFIG")
        self.assertEqual(len(events), 3)

    def test_mesh_calibration_shows_homing_immediately_after_prep(self):
        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = FEATHER.FeatherRenderer()
        controller.calibration_kind = "mesh"

        drawing = "\n".join(controller._calibration_stage_commands(
            "BED MESH: PREPARING"))
        labels = re.findall(r'-t "([^"]+)"', drawing)

        self.assertEqual(
            [label for label in labels if label in (
                "PREP", "HOME", "HEAT", "CLEAN", "LEVEL")],
            ["PREP", "HOME", "HEAT", "CLEAN", "LEVEL"])
        self.assertNotIn("ACTIVE", labels)
        self.assertNotIn("PENDING", labels)

    def test_persisted_theme_is_selected_before_first_renderer_output(self):
        with tempfile.TemporaryDirectory() as directory:
            theme_directory = pathlib.Path(directory)
            schema = pathlib.Path(UI.THEME_SCHEMA_PATH).read_text(
                encoding="utf-8")
            (theme_directory / "theme.schema.json").write_text(
                schema, encoding="utf-8")
            colors = dict(UI.FALLBACK_THEME)
            colors.update({
                "overlay": "102030",
                "panel": "203040",
                "primary": "304050",
                "secondary": "405060",
                "text": "506070",
                "dim": "607080",
            })
            (theme_directory / "early.json").write_text(json.dumps({
                "schema_version": 2,
                "name": "EARLY",
                "description": "Early startup behavioral theme",
                "colors": colors,
            }), encoding="utf-8")

            renderer = FEATHER.FeatherRenderer(
                theme_directories=(str(theme_directory),))
            events = []
            batches = RenderCapture(renderer).batches
            renderer.start = lambda: events.append((
                "start", renderer.theme_name,
                renderer.color(UI.ThemeColor.OVERLAY), len(batches)))
            params = type("Params", (), {
                "variables": {"feather_theme": "EARLY"},
            })()

            class Printer:
                def lookup_object(self, name, default=None):
                    return params if name == "mod_params" else default

            class TimerReactor:
                NOW = 0.0

                def register_timer(self, callback, when):
                    return (callback, when)

            controller = ScenarioController.__new__(ScenarioController)
            controller.renderer = renderer
            controller.printer = Printer()
            controller.reactor = TimerReactor()
            controller._enable_backlight = lambda: None
            controller.page = FEATHER.ScreenPage.IDLE_HOME
            controller.print_state = FEATHER.PrintState.INACTIVE
            controller.startup_phase = 0
            controller.startup_restarting = False
            controller.startup_timer = None

            controller._start_pre_ready_ui()

            self.assertIs(controller.params, params)
            self.assertEqual(events, [("start", "EARLY", "102030", 0)])
            self.assertEqual(renderer.theme_name, "EARLY")
            self.assertIn(
                "-p 0 0 -s %d %d -c 102030" %
                (UI.SCREEN_WIDTH, UI.SCREEN_HEIGHT),
                "\n".join(batches[0]))

    def test_firmware_restart_reapplies_persisted_theme_before_modal(self):
        events = []

        class Renderer:
            active = True
            _worker = object()

            def set_theme(self, name):
                events.append(("theme", name))
                return True

        class TimerReactor:
            NOW = 0.0

            def register_timer(self, callback, when):
                return (callback, when)

        controller = ScenarioController.__new__(ScenarioController)
        controller.renderer = Renderer()
        controller.params = type("Params", (), {
            "variables": {"feather_theme": "USER_THEME"},
        })()
        controller.printer = object()
        controller.reactor = TimerReactor()
        controller._enable_backlight = lambda: None
        controller.startup_phase = 2
        controller.startup_restarting = False
        controller.startup_timer = None

        controller._render_screen = lambda: events.append(("screen", controller.startup_restarting))

        controller._start_pre_ready_ui(restarting=True)

        self.assertEqual(events, [("theme", "USER_THEME"), ("screen", True)])

    def test_startup_tick_advances_pulse_until_klipper_is_ready(self):
        controller = ScenarioController.__new__(ScenarioController)
        pulses = []
        controller.renderer = type("Renderer", (), {"active": True})()
        controller._ensure_screen_root = lambda: type("Root", (), {
            "paint": lambda self: pulses.append(controller.startup_phase)})()
        controller.printer = type("Printer", (), {
            "get_state_message": lambda self: ("Printer is not ready", "startup"),
        })()
        controller.reactor = type("Reactor", (), {"NEVER": 1.0e30})()
        controller.event_handle = object()
        controller.print_state = FEATHER.PrintState.INACTIVE
        controller.startup_phase = 0
        controller.startup_restarting = False

        wake = controller._startup_tick(10.0)
        self.assertEqual(pulses, [1])
        self.assertAlmostEqual(wake, 10.0 + FEATHER.STARTUP_ANIMATION_PERIOD)

        controller.print_state = FEATHER.PrintState.IDLE
        self.assertEqual(controller._startup_tick(11.0),
                         controller.reactor.NEVER)

    def test_startup_tick_replaces_animation_with_config_error(self):
        controller = ScenarioController.__new__(ScenarioController)
        shown = []
        controller.renderer = type("Renderer", (), {"active": True})()
        controller.reactor = type("Reactor", (), {"NEVER": 1.0e30})()
        controller.printer = type("Printer", (), {
            "get_state_message": lambda self: (
                "Option 'foo' is not valid", "error"),
        })()
        controller.event_handle = object()
        controller.print_state = FEATHER.PrintState.INACTIVE
        controller.startup_timer = object()
        controller._show_error = (
            lambda message, category: shown.append((message, category)))

        wake = controller._startup_tick(10.0)

        self.assertEqual(wake, controller.reactor.NEVER)
        self.assertEqual(controller.startup_timer, None)
        self.assertEqual(len(shown), 1)
        self.assertEqual(shown[0][1], "error")


class ResurrectionStatusTest(unittest.TestCase):
    def test_restored_status_follows_the_recovery_lifecycle(self):
        resurrector = RESURRECTION.Resurrector.__new__(
            RESURRECTION.Resurrector)
        resurrector.state = RESURRECTION.ResurrectorState.PRINTING
        stats = {"state": "printing"}
        resurrector._recovery_active = True
        resurrector.print_stats = type("Stats", (), {
            "get_status": lambda self, eventtime: stats,
        })()
        resurrector.file_path = "/missing"

        self.assertTrue(resurrector.get_status(0)["restored"])
        stats["state"] = "paused"
        resurrector._change_state(RESURRECTION.ResurrectorState.PAUSED)
        self.assertTrue(resurrector.get_status(1)["restored"])

        stats["state"] = "error"
        self.assertFalse(resurrector.get_status(2)["restored"])
        resurrector.dump_time = 3.
        resurrector._dump = mock.Mock()
        resurrector._dump_timer_handler(2.)
        self.assertEqual(resurrector.state, RESURRECTION.ResurrectorState.IDLE)
        self.assertFalse(resurrector._recovery_active)
        resurrector._dump.assert_not_called()

        resurrector._change_state(RESURRECTION.ResurrectorState.PRINTING)
        resurrector._recovery_active = True
        stats["state"] = "complete"
        self.assertFalse(resurrector.get_status(3)["restored"])

        stats["state"] = "paused"
        self.assertTrue(resurrector.get_status(4)["restored"])
        resurrector._handle_virtual_sd_reset()
        self.assertFalse(resurrector.get_status(4)["restored"])

        for terminal_state in (
                RESURRECTION.ResurrectorState.IDLE,
                RESURRECTION.ResurrectorState.RESURRECTION,
                RESURRECTION.ResurrectorState.DESTROYED,
        ):
            with self.subTest(terminal_state=terminal_state):
                resurrector.state = RESURRECTION.ResurrectorState.PRINTING
                resurrector._recovery_active = True
                resurrector._change_state(terminal_state)
                self.assertFalse(resurrector.get_status(5)["restored"])

    def test_status_hides_absolute_path_and_reports_progress(self):
        with tempfile.NamedTemporaryFile(mode="w", delete=True) as stream:
            json.dump({"file_path": "/data/gcodes/part.gcode", "file_position": 25,
                       "file_size": 100, "extruder_temp": 220, "bed_temp": 60,
                       "mesh": "auto"}, stream)
            stream.flush()
            resurrector = RESURRECTION.Resurrector.__new__(RESURRECTION.Resurrector)
            resurrector.state = RESURRECTION.ResurrectorState.RESURRECTION
            resurrector._recovery_active = False
            resurrector._checkpoint_cache_loaded = False
            resurrector.file_path = stream.name
            status = resurrector.get_status(0)
        self.assertTrue(status["available"])
        self.assertEqual(status["filename"], "part.gcode")
        self.assertEqual(status["progress"], 0.25)
        self.assertNotIn("file_path", status)


if __name__ == "__main__":
    unittest.main()
