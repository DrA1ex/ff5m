## Interactive Feather screen support
##
## Copyright (C) 2025-2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import errno
import fcntl
import logging
import os
import re
import signal
import sys
import struct
import time
from typing import NamedTuple, Optional

# Klipper loads this entry point as ``extras.feather_screen``, while
# Feather UI is intentionally shared with the standalone Designer under
# the canonical top-level namespaces ``ui`` and ``ff5m_ui``. Register
# the extras directory once, before importing either package, so every
# module is loaded under one stable name.
_PLUGIN_ROOT = os.path.dirname(os.path.realpath(__file__))
if not sys.path or sys.path[0] != _PLUGIN_ROOT:
    try:
        sys.path.remove(_PLUGIN_ROOT)
    except ValueError:
        pass
    sys.path.insert(0, _PLUGIN_ROOT)

from timelapse_state import TimelapsePhase

from ui import (
    ButtonEvent, Command, DismissToast, RenderReceipt, TapEvent, ThemeColor,
    TouchDeviceEvent, TouchEvent, normalize_theme_name,
)
from ui.actions import state_action_values
from feather.screen import prompt_titles
from ff5m_ui import dialogs as dialog_ui
from ff5m_ui import state_screens as state_ui
from ff5m_ui.dialogs import DialogRoute
from ff5m_ui.screen import ScreenDialog, ScreenPage
from ff5m_ui.keys import AppPage
from ff5m_ui.printing import runtime as printing_ui
from ff5m_ui.print_state import PrintState
from ff5m_ui.status_bar import PrinterRenderer as FeatherRenderer, footer_values
from feather.system_usage import SystemUsageSampler
from feather.screen.model_preview import ModelPreviewEntryMixin
from feather.screen.pages import FeatherPagesMixin
from feather.files import (
        DEFAULT_HISTORY_PATH, FileWorker, PrintHistory,
        UsbStorageMonitor)
from feather.previews import (
        DEFAULT_PREVIEW_CACHE_KB, MIN_PREVIEW_CACHE_KB, PreviewCache)
from feather.screen.controls import (
        FeatherControlsMixin,
        joystick_ui, keyboard_ui, move_ui, preview_actions)
from feather.materials import load_material_catalog
from feather.features.manager import (
        FeatureLoadError, FeatureSpec, LazyFeatureManager)
from feather.safety import SafetyRegistry
from feather.update_notification import ForgeXUpdateNotification


DISP_LCD_SET_BRIGHTNESS = 0x102
DISP_LCD_BACKLIGHT_ENABLE = 0x104
REFRESH_TIME = 1.0
ACTION_DEBOUNCE = 0.08
STARTUP_ANIMATION_PERIOD = 0.16
FORGE_X_SCREEN_BUSY_PATH = "/tmp/forge_x_screen_busy"


EXACT_ACTIONS = {
    ScreenPage.IDLE_HOME: (
        "nav.menu", "nav.heat", "nav.network", "nav.job",
        "home.last_job", "nav.filament", "nav.move"),
    ScreenPage.MAIN_MENU: ("nav.back", "nav.files", "nav.control", "nav.filament",
                     "nav.network", "menu.component_benchmark.tap"),
    ScreenPage.MODEL_PREVIEW: ("nav.back",),
    ScreenPage.PRINT_PREVIEW: ("nav.back",),
    ScreenPage.CONTROL_HOME: ("nav.back", "nav.move", "nav.heat", "nav.calibration",
                        "nav.settings"),
    ScreenPage.FILE_BROWSER: (
        "nav.back", "file.prev", "file.next", "file.refresh",
        "file.view.list", "file.view.tiles", "file.model_preview.tap"),
    ScreenPage.FILE_CONFIRM: (
        "nav.back", "file.start", "file.preview", "file.mesh.rebuild", "file.mesh.auto"),
    ScreenPage.PRINTING: ("nav.home", "print.pause", "print.filament",
                    "print.cancel", "print.z", "print.more"),
    ScreenPage.PAUSED: ("nav.home", "print.resume", "print.filament",
                  "print.cancel", "print.z", "print.more"),
    ScreenPage.EXCLUDE_MODEL: ("exclude.back", "exclude.prev", "exclude.next", "exclude.request"),
    ScreenPage.TIMELAPSE_WAIT: (
        "print.cancel", "timelapse.wait.cancel_render"),
    ScreenPage.OPERATION_CANCEL: (
        "operation.cancel.back", "operation.cancel.confirm",
        "operation.cancel.continue", "operation.cancel.force"),
    ScreenPage.CONTROL_MOVE: ("nav.back",),
    ScreenPage.CONTROL_HEAT: ("nav.back",),
    ScreenPage.IP_SETTINGS: ("nav.back",),
    ScreenPage.NETWORK_HOME: ("nav.back", "net.scan", "net.ethernet"),
    ScreenPage.SETUP_NETWORK: ("nav.back",),
    ScreenPage.WIFI_SCAN: ("nav.back", "net.prev", "net.next", "net.rescan"),
    ScreenPage.WIFI_PASSWORD: ("nav.back", "net.connect", "net.password.toggle"),
    ScreenPage.RECOVERY_PROMPT: (
        "recovery.restore", "recovery.cleanup", "recovery.later"),
    ScreenPage.RECOVERY_CONFIRM: ("nav.back", "recovery.confirm"),
    ScreenPage.UPDATE_NOTIFICATION: (
        "update.install", "update.later", "update.skip", "update.prev", "update.next",
        "update.reset", "update.reset.back", "update.reset.confirm"),
}

class StateScreen(NamedTuple):
    """A page that covers every other: its tree, its header's title (None: no header) and its values now."""
    page: object
    title: Optional[str]
    values: dict


class DialogSpec(NamedTuple):
    """Product policy for one dialog kind."""

    # Method name returning, for the accepted content, the declarative page
    # the screen draws as the layer.
    page: str
    # A lower-priority dialog cannot replace or hide a higher one; only
    # recovery dialogs stay visible above operation pages.
    priority: int
    # Kinds retained underneath instead of being replaced.
    covers: frozenset
    # Recovery must still reach a frozen shutdown/disconnect surface.
    shows_while_frozen: bool
    # Dialogs accepted later open beneath it: it explains why input is
    # unavailable, which stays true whatever content arrives.
    stays_on_top: bool
    # The screen dims under the layer.
    backdrop: bool = True


RECOVERY_DIALOG_PRIORITY = 1
DIALOGS = {
    ScreenDialog.QUICK_ACTIONS: DialogSpec(
        "_quick_actions_page", 0, frozenset(), False, False),
    ScreenDialog.PRINT_MORE: DialogSpec(
        "_print_more_page", 0, frozenset(), False, False, backdrop=False),
    ScreenDialog.ACTION_PROMPT: DialogSpec(
        "_action_prompt_page", 0, frozenset(), False, False),
    ScreenDialog.MESSAGE: DialogSpec(
        "_message_page", 0, frozenset((ScreenDialog.ACTION_PROMPT, ScreenDialog.NUMERIC_INPUT)), False, False),
    ScreenDialog.NETWORK_PROGRESS: DialogSpec(
        "_network_progress_dialog_page", 0, frozenset(), False, False),
    ScreenDialog.HEAT_TARGET: DialogSpec(
        "_heat_target_page", 0, frozenset(), False, False),
    ScreenDialog.NUMERIC_INPUT: DialogSpec(
        "_numeric_input_page", 0, frozenset(), False, False),
    ScreenDialog.RENDER_ERROR: DialogSpec(
        "_message_page", 0, frozenset(), False, False, backdrop=False),
    ScreenDialog.ERROR: DialogSpec(
        "_error_page", RECOVERY_DIALOG_PRIORITY, frozenset(), True, False),
    ScreenDialog.TOUCH_UNAVAILABLE: DialogSpec(
        "_touch_unavailable_page", RECOVERY_DIALOG_PRIORITY, frozenset(ScreenDialog), False, True),
}

NETWORK_SELECTION_PAGES = (ScreenPage.NETWORK_HOME, ScreenPage.SETUP_NETWORK, ScreenPage.WIFI_SCAN, ScreenPage.IP_SETTINGS)

ACTIVE_PRINT_STATES = frozenset((
    PrintState.PREPARING, PrintState.PRINTING, PrintState.PAUSED,
))

IDLE_ONLY_NAVIGATION_ACTIONS = frozenset((
    "nav.files", "nav.control", "nav.move", "nav.filament",
    "nav.calibration", "nav.settings", "home.last_job",
))

CORE_SAFETY_ARMED_PAGES = frozenset((
    ScreenPage.CONTROL_HEAT,
    ScreenPage.FILAMENT_MATERIAL, ScreenPage.FILAMENT_ACTION,
))


_FEATURE_MANAGER_PACKAGE = LazyFeatureManager.__module__.rpartition(".")[0]
_FEATURE_MODULE_PREFIX = (
    "%s." % _FEATURE_MANAGER_PACKAGE if _FEATURE_MANAGER_PACKAGE else "")


def _feature_module(name):
    return _FEATURE_MODULE_PREFIX + name


FEATURE_SPECS = (
    FeatureSpec("setup", _feature_module("setup"), "SetupFeature",
                (ScreenPage.SETUP, ScreenPage.SETUP_OPTIONS, ScreenPage.SETUP_CALIBRATION,
                 ScreenPage.SETUP_TIMEZONE, ScreenPage.SETUP_WELCOME)),
    FeatureSpec("model_preview", "feather.screen.pages.model_preview",
                "ModelPreviewFeature"),
    FeatureSpec("ui_test", _feature_module("ui_test"),
                "UITestFeature", (ScreenPage.UI_TEST_PREVIEW,)),
    FeatureSpec("filament", _feature_module("filament"),
                "FilamentFeature", (
                    ScreenPage.FILAMENT_MATERIAL, ScreenPage.FILAMENT_ACTION)),
    FeatureSpec("calibration", _feature_module("calibration"),
                "CalibrationFeature", (
                    ScreenPage.CALIBRATION_HOME, ScreenPage.CALIBRATION_GUIDE,
                    ScreenPage.CALIBRATION_CONFIRM, ScreenPage.CALIBRATION_PROGRESS,
                    ScreenPage.CALIBRATION_RESULT)),
    FeatureSpec("z", _feature_module("z"),
                "ZCalibrationFeature", (
        ScreenPage.CALIBRATION_Z, ScreenPage.Z_OFFSET_SUMMARY,
        ScreenPage.Z_OFFSET_PAPER_BRIEFING, ScreenPage.Z_OFFSET_PAPER,
        ScreenPage.SAFE_Z_BRIEFING, ScreenPage.SAFE_Z_CALIBRATION,
        ScreenPage.LIVE_Z_OFFSET)),
    FeatureSpec("extruder", _feature_module("extruder"),
                "ExtruderCalibrationFeature", (
                    ScreenPage.EXTRUDER_CALIBRATION,)),
    FeatureSpec("settings", _feature_module("settings"),
                "SettingsFeature", (
        ScreenPage.SETTINGS, ScreenPage.MOD_SETTINGS, ScreenPage.PREVIEW_SETTINGS,
        ScreenPage.PARAMETER_OPTIONS, ScreenPage.MOD_VALUE)),
    FeatureSpec("benchmark", _feature_module("benchmark"),
                "BenchmarkFeature", (
                    ScreenPage.RENDER_BENCHMARK,
                    ScreenPage.COMPONENT_BENCHMARK)),
)


class FeatherScreen(ModelPreviewEntryMixin, FeatherPagesMixin, FeatherControlsMixin):
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object("gcode")
        self.debug = config.getboolean("debug", False)
        self._init_quick_actions(config)
        self.blending = config.getboolean("blending", True)
        self.raster_acceleration = str(
            config.get("raster_acceleration", "scalar")).strip().lower()
        if self.raster_acceleration not in ("scalar", "neon"):
            raise config.error(
                "feather_screen raster_acceleration must be scalar or neon")
        self.ram_composition = config.getboolean("ram_composition", False)
        self.dim_timeout = config.getfloat("dim_timeout", 60.0, minval=10.0)
        self.z_offset_limit = config.getfloat("z_offset_limit", 2.0, minval=0.1)
        # Parse the retired option so existing user configs keep loading. The
        # guided paper test relies only on the configured hardware axis limits.
        config.getfloat("z_adjust_session_limit", 0.5, minval=0.05)
        self.z_adjust_warning_threshold = config.getfloat(
            "z_adjust_warning_threshold", 0.3, minval=0.05)
        self.print_history = PrintHistory(
            config.get("print_history_path", DEFAULT_HISTORY_PATH),
            schedule_write=self._queue_print_history_write)
        self.preview_cache_kb = config.getfloat(
            "preview_cache_kb", DEFAULT_PREVIEW_CACHE_KB,
            minval=MIN_PREVIEW_CACHE_KB)
        self.joystick_limits = (
            (config.getfloat("joystick_x_min", -110.0),
             config.getfloat("joystick_x_max", 110.0)),
            (config.getfloat("joystick_y_min", -110.0),
             config.getfloat("joystick_y_max", 110.0)),
            (config.getfloat("joystick_z_min", 0.0),
             config.getfloat("joystick_z_max", 220.0)),
        )
        if any(low >= high for low, high in self.joystick_limits):
            raise config.error(
                "feather_screen joystick minimum must be below maximum")
        self.heating_materials = ()
        self.heating_profiles = {}
        self.cold_pull_materials = ()
        self.cold_pull_profiles = {}
        self.renderer = FeatherRenderer(
            self.debug, blending=self.blending,
            raster_acceleration=self.raster_acceleration,
            ram_composition=self.ram_composition)
        # Construct the print page during configuration, before a print can
        # need reactor time for its first preview geometry lookup.
        printing_ui.get_page()
        register_async = getattr(
            self.reactor, "register_async_callback", None)
        if register_async is None:
            raise config.error(
                "feather_screen requires reactor.register_async_callback")
        self.file_worker_schedule_async = register_async
        self.renderer.configure_worker(
            self._renderer_event_fd_changed, self._renderer_restarted)
        self.renderer.set_sent_handler(self._renderer_sent)
        self.renderer.set_screen_error_handler(self._renderer_screen_failed)
        # While Forge-X's boot screen owns the panel the renderer is not
        # started: its frames are admitted without being written.
        self.boot_screen_held = os.path.exists(FORGE_X_SCREEN_BUSY_PATH)
        self.file_worker = FileWorker(register_async)
        self.feature_manager = LazyFeatureManager(self, FEATURE_SPECS)
        self.safety = self._build_safety_registry()
        self.update_notification = ForgeXUpdateNotification(
            self, self.printer.lookup_object("webhooks", None))

        self.page = ScreenPage.IDLE_HOME
        self.previous_page = ScreenPage.IDLE_HOME
        self.print_state = PrintState.INACTIVE
        self.state_time = self.reactor.monotonic()
        self.timer = None
        self.startup_timer = None
        self.startup_phase = 0
        self.event_handle = None
        self.touch_available = None
        self.last_touch_time = self.reactor.monotonic()
        self.last_action_time = -1.0
        self.dimmed = False
        self.pending_action = None
        self.pending_until = 0.0
        self.command_depth = 0
        self.cancel_requested = False
        self.cancel_waiting_for_heat = False
        self.cancel_mode = None
        self.operation_cancel_on_accept = None
        self.operation_cancel_on_clear = None
        self.operation_cancel_request_id = None
        self.operation_cancel_target_name = None
        self.operation_cancel_target_mode = None
        self.operation_context = None
        self._last_operation_revision = -1
        self._observed_external_frame_id = None
        self.home_during_print = False
        self.busy_message = None
        self.busy_phase = 0
        self.toast_until = 0.0
        self.toast_message = ""

        self.file_page = 0
        self.file_view = "tiles"
        self.file_entries = []
        self.file_entry_cache = {}
        self.file_entry_loaded_at = {}
        self.file_scan_loading = False
        self.file_scan_source = None
        self.file_scan_phase = 0
        self.file_scan_token = 0
        self.preview_cache = PreviewCache(int(self.preview_cache_kb * 1024))
        self.file_preview_request = None
        self.file_preview_failures = set()
        self.file_preview_preload_signature = ()
        self.file_preview_preload_attempted = set()
        self.file_preview_visible_attempted = set()
        self.selected_file = None
        self.file_confirm_return_page = ScreenPage.FILE_BROWSER
        self.file_confirm_repeat = False
        self.file_confirm_rebuild_mesh = False
        self.file_confirm_auto_mesh = False
        self.file_source = "internal"
        self.usb_storage = None
        self._gcode_preview = None
        self.jog_step = 1.0
        self.move_mode = "step"
        self.joystick = None
        self.joystick_stream = None
        self.joystick_timer = None
        self.joystick_queued = False
        self.joystick_action = None
        self.joystick_suppressed = None
        self.joystick_timer_active = False
        self.joystick_busy_since = None
        self.joystick_cursor = None
        self.joystick_feedback_at = 0.0
        self.move_caution_acknowledged = False
        self.move_caution_signature = None
        self.weight_sensor = None
        self.chamber_light = None

        self._init_network_ui()
        self.filament_material = "n/a"
        self._filament_request_token = 0
        self._last_filament_heat = None
        self.recovery_action = None
        self.recovery_status = None
        self._prompt_draft = None
        self._ensure_screen_root()
        self.operation_cancel_return_page = None
        self._filament_present = None

        self.shutdown_active = False
        self.system_shutdown_active = False
        self.restart_pending = False
        self.startup_restarting = False

        self._estimated_layer = None
        self._progress_floor = 0.0
        self._progress_source = None
        self._progress_start = (0.0, 0.0)
        self._m73_start_expiry = 0.0
        self._m73_active = False
        self._last_filename = None
        self._last_heat = None
        # A render or a page timer asked the next paint to write the page's values.
        self._page_values_due = False
        self.heat_return_page = ScreenPage.CONTROL_HOME
        self.move_return_page = ScreenPage.CONTROL_HOME
        self._last_dashboard = None
        self.last_job_path = self.print_history.latest_path()
        self.last_job_name = (os.path.basename(self.last_job_path)
                              if self.last_job_path else "NONE")

        self.gcode.register_output_handler(self._handle_gcode_output)
        self.printer.register_event_handler("klippy:ready", self._init)
        self.printer.register_event_handler("klippy:shutdown", self._shutdown)
        self.printer.register_event_handler("klippy:disconnect", self._disconnect)
        self.printer.register_event_handler(
            "operation_context:begin", self._handle_operation_begin)
        self.printer.register_event_handler(
            "operation_context:end", self._handle_operation_end)
        self.printer.register_event_handler(
            "mod_params:changed", self.update_notification.on_mod_params_changed)
        self.printer.register_event_handler("mod_params:changed", self._refresh_status_bar)
        self.printer.register_event_handler("mod_params:changed", self._quick_settings_changed)
        self.printer.register_event_handler("system_time:timezone_changed", self._handle_timezone_changed)
        self.gcode.register_command(
            "FEATHER_ABORT", self.cmd_FEATHER_ABORT,
            desc=self.cmd_FEATHER_ABORT_help)
        self.gcode.register_immediate_command("FEATHER_ABORT")
        self.gcode.register_command(
            "_REFRESH_FEATHER_THEME", self.cmd_REFRESH_FEATHER_THEME)
        # Intentionally undocumented.  The implementation remains a cold
        # lazy feature until ACTION=RUN is explicitly requested on a printer.
        self.gcode.register_command("_FEATHER_UI_TEST", self.cmd_FEATHER_UI_TEST)
        self.gcode.register_command("_FEATHER_PREVIEW_LAB", self.cmd_FEATHER_PREVIEW_LAB)
        self.gcode.register_command("_FEATHER_REACTOR_MONITOR", self.cmd_FEATHER_REACTOR_MONITOR)
        # Start only once the reactor can accept callbacks posted by worker.
        self.reactor.register_callback(self._deferred_start_pre_ready_ui)

    def _deferred_start_pre_ready_ui(self, eventtime):
        self._start_pre_ready_ui()

    def _release_boot_screen(self):
        if (not getattr(self, "boot_screen_held", False)
                or os.path.exists(FORGE_X_SCREEN_BUSY_PATH)):
            return False
        self.boot_screen_held = False
        # Starting clears the whole panel and thaws the output, so the current
        # screen is drawn whole; a safety screen frozen during the hold stays
        # the display's only owner.
        frozen = self.renderer.output_frozen
        self._ensure_renderer_started()
        if self.print_state == PrintState.INACTIVE and self._find_dialog(ScreenDialog.ERROR) is None:
            self._render_screen()
        else:
            self._show_page(self.page)
        if frozen:
            self.renderer.freeze_output()
        return True

    def _lookup_mod_params_before_ready(self):
        """Return already-loaded settings without waiting for klippy:ready."""
        params = getattr(self, "params", None)
        if params is not None:
            return params
        params = self.printer.lookup_object("mod_params", None)
        if params is not None:
            # Config objects are fully constructed before reactor callbacks run,
            # even though Klipper has not emitted klippy:ready yet. Keep the
            # same object for the regular ready path and all later restarts.
            self.params = params
        return params

    def _apply_configured_theme(self, refresh_catalog=False):
        """Select the persisted theme before any framebuffer output."""
        if refresh_catalog:
            self.renderer.ensure_user_theme_directory()
            self.renderer.reload_themes()
        params = self._lookup_mod_params_before_ready()
        variables = (getattr(params, "variables", {})
                     if params is not None else {})
        return self.renderer.set_theme(
            variables.get("feather_theme", "DEFAULT"))

    def _renderer_event_fd_changed(self, old_fd, new_fd):
        if self.event_handle is not None:
            try:
                self.reactor.unregister_fd(self.event_handle)
            except Exception:
                logging.exception(
                    "[feather_screen] unable to unregister old touch FIFO")
                raise
            self.event_handle = None
        if new_fd is not None:
            self.event_handle = self.reactor.register_fd(
                new_fd, self._process_touch_events)

    def _notify_features(self, hook, *args):
        manager = getattr(self, "feature_manager", None)
        notify = None if manager is None else getattr(manager, "notify", None)
        if notify is not None:
            notify(hook, *args)

    def _renderer_sent(self, token, eventtime):
        self._notify_features("on_render_sent", token, eventtime)

    def _renderer_restarted(self):
        # The framework has already drawn the whole screen from its tree.
        if not self.renderer.output_frozen:
            self._notify_features("on_renderer_restarted")

    def _renderer_screen_failed(self, message, generation, superseded):
        current_generation = self.renderer.generation
        if superseded or generation != current_generation:
            logging.error("[feather_screen] superseded frame failed generation=%d current=%d: %s",
                          generation, current_generation, message)
            return
        page = self.page
        previous = getattr(self, "previous_page", page)
        logging.error("[feather_screen] UI frame failed page=%s previous=%s generation=%d: %s",
                      page.name, previous.name, generation, message)
        if (self.renderer.output_frozen or self.print_state == PrintState.DESTROYED
                or self._state_screen() is not None
                or self._find_dialog(ScreenDialog.ERROR) is not None
                or self._find_dialog(ScreenDialog.TOUCH_UNAVAILABLE) is not None
                or self._find_dialog(ScreenDialog.RENDER_ERROR) is not None):
            return

        try:
            self.home_during_print = self.print_state in ACTIVE_PRINT_STATES
            self._show_dialog(ScreenDialog.RENDER_ERROR, page=ScreenPage.IDLE_HOME, content={
                "title": "Unable to display page",
                "message": "Return to the home screen to continue.",
                "tone": "warning",
                "actions": ((dialog_ui.RENDER_HOME, "HOME", "enabled"),),
            })
        except Exception:
            logging.exception("[feather_screen] unable to display UI recovery after frame failure")

    def _ensure_renderer_started(self):
        if self.renderer.active or getattr(self, "boot_screen_held", False):
            return False
        if not hasattr(self.renderer, "start"):
            return False
        self.renderer.start()
        return True

    def _start_pre_ready_ui(self, restarting=None):
        if restarting is not None:
            self.startup_restarting = bool(restarting)
        try:
            # The worker's first full-screen clear and the startup modal must
            # use the persisted theme. Applying it after renderer.start() leaves
            # the pre-ready UI on the fallback palette until klippy:ready.
            self._apply_configured_theme()
            self._enable_backlight()
            self._ensure_renderer_started()
            self._render_screen()
        except Exception:
            logging.exception("[feather_screen] unable to draw startup modal")
        if self.startup_timer is None:
            self.startup_timer = self.reactor.register_timer(
                self._startup_tick, self.reactor.NOW)

    def _startup_tick(self, eventtime):
        if (getattr(self, "boot_screen_held", False)
                and not self._release_boot_screen()):
            return eventtime + STARTUP_ANIMATION_PERIOD
        if self.print_state != PrintState.INACTIVE or self._find_dialog(ScreenDialog.ERROR) is not None:
            self.startup_timer = None
            return self.reactor.NEVER
        message, category = self.printer.get_state_message()
        if str(category).lower() in ("error", "shutdown", "disconnect"):
            self.startup_timer = None
            self._show_error(message or "Klipper is not ready", category)
            return self.reactor.NEVER
        try:
            restarted = self._ensure_renderer_started()
            self.startup_phase = (self.startup_phase + 1) % 4
            if restarted:
                self._render_screen()
            else:
                self._ensure_screen_root().paint()
        except Exception:
            logging.exception("[feather_screen] startup animation failed")
        return eventtime + STARTUP_ANIMATION_PERIOD

    def _stop_startup_animation(self):
        if self.startup_timer is None:
            return
        try:
            self.reactor.unregister_timer(self.startup_timer)
        except Exception:
            pass
        self.startup_timer = None

    def _init(self):
        if getattr(self, "file_worker", None) is None:
            self.file_worker = FileWorker(self.file_worker_schedule_async)
        self.file_entry_cache.clear()
        self.file_entry_loaded_at.clear()
        self.file_scan_loading = False
        self.file_scan_source = None
        self.shutdown_active = False
        self.system_shutdown_active = False
        self.restart_pending = False
        self.startup_restarting = False
        self.renderer.thaw_output()
        self.params = self.printer.lookup_object("mod_params")
        self._prepare_print_layout()
        self.file_view = self._configured_file_view()
        self.extruder = self.printer.lookup_object("extruder")
        self.heater_bed = self.printer.lookup_object("heater_bed")
        self.system_usage = SystemUsageSampler(self.file_worker, sample_clock=self.reactor.monotonic)
        catalog = load_material_catalog(
            self.printer, self.extruder, self.heater_bed)
        self.heating_materials = catalog.heating_materials
        self.heating_profiles = catalog.heating_profiles
        self.cold_pull_materials = catalog.cold_pull_materials
        self.cold_pull_profiles = catalog.cold_pull_profiles
        self._enable_backlight()
        self._set_backlight(self._setting("backlight", 100))
        # Refresh user files at ready, but keep theme selection centralized so
        # pre-ready loading, firmware restart, and the normal UI share exactly
        # the same persisted setting contract.
        self._apply_configured_theme(refresh_catalog=True)
        self.filament_material = self._current_material()
        self.toolhead = self.printer.lookup_object("toolhead")
        self.input_shaper = self.printer.lookup_object("input_shaper", None)
        self.motion_report = self.printer.lookup_object("motion_report", None)
        self.idle_timeout = self.printer.lookup_object("idle_timeout")
        self.pause_resume = self.printer.lookup_object("pause_resume")
        self.timelapse_state = self.printer.lookup_object("timelapse_state")
        self.display_status = self.printer.lookup_object("display_status")
        self._m73_start_expiry = float(
            getattr(self.display_status, "expire_progress", 0.0) or 0.0)
        self.print_stats = self.printer.lookup_object("print_stats")
        self.virtual_sdcard = self.printer.lookup_object("virtual_sdcard")
        self.usb_storage = UsbStorageMonitor(
            self.virtual_sdcard.sdcard_dirname, self.file_worker)
        self.gcode_move = self.printer.lookup_object("gcode_move")
        self.temperature_wait = self.printer.lookup_object(
            "gcode_macro _WAIT_TEMPERATURE", None)
        self.operation_context = self.printer.lookup_object(
            "operation_context", None)
        self._last_operation_revision = -1
        self._observed_external_frame_id = None
        self.start_print_macro = self.printer.lookup_object(
            "gcode_macro _START_PRINT", None)
        self.cancel_print_macro = self.printer.lookup_object(
            "gcode_macro CANCEL_PRINT", None)
        self.mesh_check_macro = self.printer.lookup_object(
            "gcode_macro _CHECK_BED_MESH", None)
        self.bed_mesh = self.printer.lookup_object("bed_mesh", None)
        self.probe = self.printer.lookup_object("probe")
        self.weight_sensor = self.printer.lookup_object(
            "temperature_sensor weightValue", None)
        self.chamber_light = self.printer.lookup_object(
            "led chamber_light", None)
        # FlashForge exposes the part-cooling fan as a named generic fan.
        self.fan = self.printer.lookup_object("fan_generic fanM106", None)
        self.fan_speed_macro = self.printer.lookup_object("gcode_macro SET_FAN_SPEED", None)
        self.filament_sensor = self.printer.lookup_object(
            "filament_switch_sensor e0_sensor", None)
        self.resurrection = self.printer.lookup_object("resurrection", None)
        self._create_joystick_planner()
        # Made with the first joystick move, for this ready's toolhead.
        self.joystick_stream = None
        self.joystick_timer = self.reactor.register_timer(
            self._joystick_tick, self.reactor.NEVER)

        self._ensure_renderer_started()
        self._stop_startup_animation()
        self.print_state = PrintState.IDLE
        self._show_ready_page()
        self.update_notification.start()
        self._initialize_network_monitoring()
        self._setup_startup_pending = True
        self.timer = self.reactor.register_timer(self._update, self.reactor.NOW)

    def _show_ready_page(self):
        if not self._present_pending_recovery_prompt():
            self._show_page(ScreenPage.IDLE_HOME)

    def _shutdown(self):
        # invoke_shutdown() calls this synchronously. Stop every producer and
        # discard its queued output before submitting the one final screen.
        if getattr(self, "system_shutdown_active", False):
            return
        self.shutdown_active = True
        try:
            self._deactivate_components()
        except Exception:
            # The shutdown screen is the one thing a stopped printer must
            # still show; a failing component must not suppress it.
            logging.exception(
                "[feather_screen] component deactivation failed on shutdown")
        if self.renderer.active:
            msg, _category = self.printer.get_state_message()
            message = msg if str(msg).strip() else "Printer is shutdown"
            self._show_terminal_error(message, "shutdown", "firmware_restart")

    def _disconnect(self):
        if not (self.shutdown_active
                or getattr(self, "system_shutdown_active", False)):
            self._deactivate_components()
            if not self.restart_pending and self.renderer.active:
                self._show_terminal_error("Klipper disconnected", "disconnect", None)
        # A Klipper restart builds the next screen in this process, and its
        # frame loop takes Typer over. This one writes its final screen and
        # ends, leaving Typer to show it until then.
        self.renderer.stop()

    def _show_terminal_error(self, message, category, recovery):
        """Leave one final screen for a stopped Klipper until it restarts."""
        self.renderer.discard_pending_output()
        self.renderer.thaw_output()
        self._show_error(message, category, recovery, terminal=True)
        self.renderer.freeze_output()

    def _deactivate_components(self):
        # Suppress any final ToolHead flush after the MCU has already stopped.
        self.print_state = PrintState.DESTROYED
        manager = getattr(self, "feature_manager", None)
        if manager is not None:
            manager.deactivate()
        safety = getattr(self, "safety", None)
        if safety is not None:
            safety.reset()
        update_notification = getattr(self, "update_notification", None)
        if update_notification is not None:
            update_notification.stop()
        self._stop_startup_animation()
        self._stop_joystick()
        self._stop_gcode_preview_loader()
        monitor = getattr(self, "_reactor_monitor", None)
        if monitor is not None:
            monitor.stop()
            self._reactor_monitor = None
        self.print_state = PrintState.INACTIVE
        if self.joystick_timer is not None:
            self.reactor.unregister_timer(self.joystick_timer)
            self.joystick_timer = None
        if self.timer is not None:
            self.reactor.unregister_timer(self.timer)
        self.timer = None
        self._stop_network_client()
        if self.usb_storage is not None:
            self.usb_storage.stop()
            self.usb_storage = None
        self.file_scan_token = getattr(self, "file_scan_token", 0) + 1
        self.file_scan_loading = False
        self._cancel_file_preview()
        self._cancel_gcode_preview()
        self._close_model_preview()
        file_worker = getattr(self, "file_worker", None)
        self.system_usage = None
        if file_worker is not None:
            file_worker.stop()
            self.file_worker = None
        self.pending_action = None
        self.cancel_requested = False
        self.cancel_waiting_for_heat = False
        self.cancel_mode = None
        self.operation_cancel_return_page = None
        self.operation_cancel_on_accept = None
        self.operation_cancel_on_clear = None
        self.operation_cancel_request_id = None
        self.operation_cancel_target_name = None
        self.operation_cancel_target_mode = None
        self.busy_message = None
        self._hide_toast(redraw=False)
        self._prompt_draft = None
        self._clear_dialogs()
        wait = getattr(self, "temperature_wait", None)
        if wait is not None:
            wait.variables = dict(getattr(wait, "variables", {}))
            wait.variables["active"] = False
            wait.variables["cancel"] = True

    def get_status(self, eventtime):
        status = self.renderer.get_status()
        operation = self._operation_context_status(eventtime)
        status.update({
            "page": getattr(self.page, "name", str(self.page)),
            "dialog": getattr(self._current_dialog(), "name", None),
            "generation": self.renderer.generation,
            "output_frozen": self.renderer.output_frozen,
            "touch_available": getattr(self, "touch_available", None),
            "touch_warning_visible":
                self._find_dialog(ScreenDialog.TOUCH_UNAVAILABLE) is not None,
            "context_path": operation["context_path"],
            "context_types": operation["context_types"],
            "current_state": operation["current_state"],
            "cancel_available": operation["cancel_available"],
            "cancel_pending": operation["cancel_pending"],
            "cancel_request_id": operation["cancel_request_id"],
            "cancel_error": operation["cancel_error"],
            "cancel_target_type": operation["cancel_target_type"],
            "cancel_target_name": operation["cancel_target_name"],
            "cancel_target_mode": operation["cancel_target_mode"],
            "cancel_blocker_type": operation["cancel_blocker_type"],
            "cancel_blocker_name": operation["cancel_blocker_name"],
            "operation_revision": operation["revision"],
        })
        manager = getattr(self, "feature_manager", None)
        ui_test = None if manager is None else manager.peek("ui_test")
        if ui_test is not None:
            status["ui_test"] = ui_test.get_status()
        benchmark = None if manager is None else manager.peek("benchmark")
        if benchmark is not None:
            status["benchmark"] = benchmark.get_status()
        return status

    def cmd_FEATHER_REACTOR_MONITOR(self, gcmd):
        """Temporary passive diagnostic, independent of the UI test harness."""
        action = gcmd.get("ACTION", "STATUS").strip().upper()
        monitor = getattr(self, "_reactor_monitor", None)
        if action == "START":
            if monitor is not None:
                raise gcmd.error("Feather reactor monitor already active")
            from feather.reactor_monitor import ReactorMonitor
            self._reactor_monitor = ReactorMonitor(self.reactor)
            gcmd.respond_info("Feather reactor monitor started (100 ms interval)")
        elif action in ("STATUS", "STOP"):
            if monitor is None:
                gcmd.respond_info("Feather reactor monitor is idle")
                return
            if action == "STOP":
                monitor.stop()
                self._reactor_monitor = None
            gcmd.respond_info(monitor.summary())
        else:
            raise gcmd.error("Expected ACTION=START, STATUS or STOP")

    def cmd_FEATHER_UI_TEST(self, gcmd):
        """Route the hidden on-printer test command without eager imports."""
        action = str(gcmd.get("ACTION", "STATUS")).strip().upper()
        feature = self.feature_manager.peek("ui_test")
        if action == "STATUS":
            if feature is None:
                gcmd.respond_info("Feather UI test: idle (feature not loaded)")
            else:
                feature.respond_status(gcmd)
            return
        if action == "ABORT":
            if feature is None:
                gcmd.respond_info("Feather UI test: nothing to abort")
            else:
                feature.abort(gcmd)
            return
        if action == "PROFILE_STOP":
            if feature is None:
                gcmd.respond_info("Feather CPU profile: idle")
            else:
                feature.stop_cpu_profile(gcmd)
            return
        if action not in ("RUN", "PROFILE_START", "MEMORY"):
            raise gcmd.error("Unknown Feather UI test ACTION=%s" % action)
        try:
            feature = self.feature_manager.get("ui_test")
            if action == "PROFILE_START":
                feature.start_cpu_profile(gcmd, gcmd.get("DURATION", "10"))
                return
            if action == "MEMORY":
                feature.memory_report(gcmd, int(gcmd.get_int("TRIM", 1)) != 0,
                                      int(gcmd.get_int("ATTRIBUTE", 0)) != 0)
                return
            feature.run(
                gcmd, str(gcmd.get("SUITE", "FULL")).strip().upper(),
                str(gcmd.get("MATERIAL", "")).strip(),
                int(gcmd.get_int("CONFIRM", 0)),
                str(gcmd.get("CASES", "")).strip(),
                str(gcmd.get("CAPTURE_INTERVAL", "0")).strip(),
                bool(gcmd.get_int("CAPTURE", 1)))
        except Exception as exc:
            raise gcmd.error(str(exc))

    def cmd_REFRESH_FEATHER_THEME(self, gcmd):
        """Reload user themes and redraw the configured palette."""
        self._require_idle()
        name = normalize_theme_name(self._setting("feather_theme", "DEFAULT"))
        self.renderer.reload_user_themes()
        if name not in self.renderer.theme_names():
            raise gcmd.error("Theme %s is unavailable or invalid" % name)
        self.renderer.set_theme(name)
        self._show_page(self.page)
        gcmd.respond_info("Feather theme refreshed: %s" % name)

    def _process_touch_events(self, eventtime):
        events = self.renderer.process_events(eventtime)
        for event in self._coalesce_model_preview_moves(events):
            if isinstance(event, RenderReceipt):
                self._model_preview_render_receipt(event)
                self._notify_features("on_render_receipt", event, eventtime)
            elif isinstance(event, TouchDeviceEvent):
                self._handle_touch_device_status(event.available)
            elif isinstance(event, TouchEvent):
                self._handle_continuous_touch(event)
            elif isinstance(event, ButtonEvent):
                self._handle_button_feedback(event)
            elif isinstance(event, TapEvent):
                now = self.reactor.monotonic()
                idle_for = max(0.0, now - self.last_touch_time)
                action = event.action
                logging.info(
                    "[feather_screen] touch action=%s page=%s dimmed=%s "
                    "idle=%.1fs command_depth=%d pending=%s",
                    action if action is not None else event.wire,
                    self.page.name, self.dimmed, idle_for,
                    getattr(self, "command_depth", 0), self.pending_action)
                self.last_touch_time = now
                # A normal tap both wakes the panel and activates its target.
                # Typer has already delivered a complete, current-generation
                # hitbox event, so discarding it only forces a second tap.
                self._wake_if_dimmed()
                if action is not None:
                    self._handle_touch_action(action)
                else:
                    logging.info("[feather_screen] stale touch ignored: %s", event.wire)

    def _show_touch_unavailable(self):
        if (self.boot_screen_held
                or self.touch_available is not False
                or self._find_dialog(ScreenDialog.TOUCH_UNAVAILABLE) is not None
                or self.system_shutdown_active
                or self._state_screen() is not None
                or not self.renderer.touch_warning_allowed):
            return False
        # The warning must also reach a frozen error screen. It then owns the
        # display: nothing else may paint while touch cannot dismiss it.
        self.renderer.thaw_output()
        self._show_dialog(ScreenDialog.TOUCH_UNAVAILABLE, content={})
        self.renderer.freeze_output()
        return True

    def _handle_touch_device_status(self, available):
        available = bool(available)
        previous = getattr(self, "touch_available", None)
        self.touch_available = available
        if previous != available:
            logging.info(
                "[feather_screen] touch device %s",
                "connected" if available else "unavailable")
        if getattr(self, "system_shutdown_active", False):
            return
        if not available:
            self._show_touch_unavailable()
            return
        warning = self._find_dialog(ScreenDialog.TOUCH_UNAVAILABLE)
        if warning is None:
            return

        error = self._find_dialog(ScreenDialog.ERROR)
        self.renderer.thaw_output()
        self._close_dialog(warning)
        self._show_page(self.page)
        # The error may have arrived under the warning; either way a stopped
        # Klipper keeps its final screen as the only display owner.
        if error is not None and error.content["terminal"]:
            self.renderer.freeze_output()
        else:
            self._flush_recovery_result()

    def _handle_continuous_touch(self, event):
        raw_action, phase, action = event.wire, event.phase, event.action
        x = max(0, min(799, event.x))
        y = max(0, min(479, event.y))
        now = self.reactor.monotonic()
        self.last_touch_time = now

        if raw_action == self.joystick_suppressed:
            if phase == "end":
                self.joystick_suppressed = None
            return
        semantic_action = (
            None if action is None else self._resolve_semantic_ui_action(action))
        if (self.page in (ScreenPage.MODEL_PREVIEW, ScreenPage.PRINT_PREVIEW)
                and isinstance(semantic_action, preview_actions.PreviewAction)):
            if phase == "begin" and self._wake_if_dimmed():
                self.joystick_suppressed = raw_action
                return
            self._handle_model_preview_touch(action, phase, x, y, now)
            return
        joystick_axis = None
        if isinstance(semantic_action, Command):
            if semantic_action.key == move_ui.MoveCommand.JOYSTICK_XY:
                joystick_axis = "xy"
            elif semantic_action.key == move_ui.MoveCommand.JOYSTICK_Z:
                joystick_axis = "z"
        if phase == "begin":
            logging.info("[feather_screen] continuous begin action=%s x=%d y=%d",
                         action if action is not None else raw_action, x, y)
            if self._wake_if_dimmed():
                self.joystick_suppressed = raw_action
                return
            if (joystick_axis == "xy"
                    and getattr(self, "move_caution_signature",
                                (False, None))[0]):
                self.joystick_suppressed = raw_action
                return
            if (joystick_axis is None
                    or self.page != ScreenPage.CONTROL_MOVE
                    or self.move_mode != "joystick"
                    or self.print_state != PrintState.IDLE
                    or self.command_depth > 0):
                self.joystick_suppressed = raw_action
                return
            homed = str(self.toolhead.get_status(now).get("homed_axes", ""))
            required = joystick_axis
            if any(axis not in homed for axis in required):
                self.joystick_suppressed = raw_action
                self._toast("HOME %s BEFORE MOVING" % required.upper())
                return
            region = self.renderer._shown_region(action)
            if region is None:
                self.joystick_suppressed = raw_action
                return
            self._joystick_geometry = move_ui.joystick_touch_geometry(self._move_page(), joystick_axis, region)
            self.joystick_action = action
        elif action is None or action != self.joystick_action:
            return

        if phase == "end":
            logging.info("[feather_screen] continuous end action=%s", action)
            self.joystick.release()
            self.joystick_action = None
            self._joystick_geometry = None
            self.joystick_cursor = None
        else:
            (center_x, center_y), radius = self._joystick_geometry
            if joystick_axis == "xy":
                self.joystick.set_xy(x, y, now, center_x, center_y, radius)
                self.joystick_cursor = (action, x, y)
            else:
                self.joystick.set_z(y, now, center_y, radius)
                self.joystick_cursor = (action, center_x, y)
        self._start_joystick_timer()
        self._update_joystick_feedback(now, force=phase in ("begin", "end"))

    def _handle_button_feedback(self, event):
        action = event.action
        if action is None:
            return
        if event.pressed:
            self.last_touch_time = self.reactor.monotonic()
            self._wake_if_dimmed()
            self.renderer.flash_button(action)
        else:
            self.renderer.restore_button(action)

    def _handle_touch_action(self, action):
        # The renderer's background hitbox makes empty-area taps observable.
        # _process_touch_events() has already refreshed last_touch_time and
        # restored the configured brightness, so no page action is required.
        if action == "global.wake":
            return
        if action == DismissToast().wire_id:
            self._hide_toast()
            return
        # Emergency actions and page-owned cancellation entry points must not
        # wait for an active G-code dispatcher mutex.
        if action == "global.abort":
            if not self._safety_decision().visible:
                logging.info(
                    "[feather_screen] ignored inactive emergency stop")
                return
            logging.warning(
                "[feather_screen] immediate emergency stop requested page=%s",
                self.page.name)
            self._run_immediate_command("M112")
            return
        if (action == "operation.cancel.force"
                and self.page == ScreenPage.OPERATION_CANCEL
                and (getattr(self, "cancel_mode", None) == "not_cancelable"
                     or getattr(self, "cancel_mode", None) == "pending")):
            logging.warning(
                "[feather_screen] confirmed immediate abort from operation "
                "cancellation page")
            self._run_immediate_command("M112")
            return
        if (action == "operation.cancel.continue"
                and self.page == ScreenPage.OPERATION_CANCEL
                and getattr(self, "cancel_mode", None) == "pending"):
            self._handle_operation_cancel_action(action)
            return
        if (action == "coldpull.cancel"
                and self._current_dialog() == ScreenDialog.ACTION_PROMPT
                and self._action_prompt_is_cold_pull()
                and "cold_pull" in self._operation_context_status().get(
                    "context_types", ())):
            self._open_operation_cancel(self.page)
            return
        manager = getattr(self, "feature_manager", None)
        if (self._current_dialog() is None and manager is not None and
                manager.handle_immediate_action(self.page, action)):
            logging.info(
                "[feather_screen] immediate feature action=%s page=%s",
                action, self.page.name)
            return
        if (self._current_dialog() is None
                and manager is None and action == "cal.cancel"
                and self.page == ScreenPage.CALIBRATION_PROGRESS
                and getattr(self, "calibration_kind", None) in (
                    "screws", "mesh", "z")):
            self._open_calibration_cancel()
            return
        if self._feature_input_blocked():
            logging.info(
                "[feather_screen] touch ignored while input is blocked: %s",
                action)
            return
        self._start_touch_action(action)

    def _feature_input_blocked(self):
        manager = getattr(self, "feature_manager", None)
        return (manager.input_blocked if manager is not None
                else getattr(self, "mod_update_pending", False))

    def _start_touch_action(self, action):
        """Dispatch a released button after the normal safety gates."""
        if self._blocking_operation_active():
            logging.info(
                "[feather_screen] touch ignored while blocking operation "
                "is active: action=%s operation=%s",
                action, self.busy_message)
            return
        busy_allowed = action in (
            "print.cancel", "timelapse.wait.cancel",
            "operation.cancel.confirm",
            "operation.cancel.back", "operation.cancel.continue",
            "operation.cancel.force")
        if (getattr(self, "command_depth", 0) > 0 and not busy_allowed
                and not self._quick_touch_during_command(action)):
            logging.info("[feather_screen] touch ignored while command is active: %s",
                         action)
            notice = getattr(self.renderer, "busy_notice", None)
            if notice is not None:
                notice("PLEASE WAIT")
            return
        self._dispatch_action(action)

    def _wake_if_dimmed(self):
        if not self.dimmed:
            return False
        brightness = self._setting("backlight", 100)
        logging.info("[feather_screen] waking display brightness=%s", brightness)
        self.dimmed = False
        self._set_backlight(brightness)
        return True

    def _update_eco_backlight(self, eventtime):
        eco_enabled = self._setting("display_eco", True)
        if not eco_enabled and self.dimmed:
            self._wake_if_dimmed()
        elif (eco_enabled and not self.dimmed
              and eventtime - self.last_touch_time >= self.dim_timeout):
            self.dimmed = True
            logging.info("[feather_screen] dimming display after %.1fs idle",
                         eventtime - self.last_touch_time)
            self._set_backlight(self._setting("backlight_eco", 10))

    def _restart_renderer(self, eventtime):
        # Lifecycle and backoff are worker-owned. The reactor only signals.
        return self.renderer.restart()

    def _dispatch_action(self, action):
        if self.print_state == PrintState.DESTROYED:
            return
        # Direct callers (including UI tests) must obey the same loader lock
        # as the touch entry point.
        if self._blocking_operation_active():
            logging.info(
                "[feather_screen] action ignored while blocking "
                "operation is active: action=%s operation=%s",
                action, self.busy_message)
            return
        manager = getattr(self, "feature_manager", None)
        blocks_action = (None if manager is None
                         else getattr(manager, "blocks_action", None))
        if blocks_action is not None and blocks_action(action):
            logging.warning(
                "[feather_screen] feature blocked action=%s", action)
            return
        owner = None
        dialog = self._current_dialog()
        network_content = (self._network_page_content(self.page)
                           if dialog is None and self.page in NETWORK_SELECTION_PAGES else None)
        if dialog is not None:
            semantic_action = self._current_dialog_instance().resolve_action(action)
        elif network_content is not None:
            semantic_action = network_content[0].resolve_action(action)
        elif manager is not None and manager.owner_name(self.page) is not None:
            try:
                owner, semantic_action = manager.resolve_semantic_action(
                    self.page, action)
            except FeatureLoadError as exc:
                self._show_message(str(exc), self.previous_page)
                return
        else:
            semantic_action = self._resolve_semantic_ui_action(action)
        now = self.reactor.monotonic()
        if now - self.last_action_time < ACTION_DEBOUNCE:
            logging.info("[feather_screen] debounced action=%s", action)
            return
        if self.pending_action is not None and action in (
                "print.pause", "print.resume", "print.cancel",
                "timelapse.wait.cancel_render",
                "timelapse.wait.cancel", "operation.cancel.confirm"):
            logging.info("[feather_screen] action already in progress=%s", action)
            return
        allowed = dialog is None and (
            owner.allows_action(self.page, action)
            if owner is not None else
            self._action_allowed(self.page, action))
        if semantic_action is None and not allowed:
            logging.info("[feather_screen] ignored action=%s page=%s",
                         action, self.page.name)
            return
        self.last_action_time = now
        logging.info("[feather_screen] action=%s page=%s", action, self.page.name)

        try:
            if (action in IDLE_ONLY_NAVIGATION_ACTIONS
                    and self._safety_print_active(now)):
                logging.info(
                    "[feather_screen] navigation blocked during print: %s",
                    action)
                self._toast("UNAVAILABLE DURING PRINT")
                return
            if semantic_action is not None:
                if dialog == ScreenDialog.NUMERIC_INPUT:
                    self._current_dialog_instance().content["handle"](semantic_action.wire_id)
                elif owner is not None:
                    owner.handle_semantic_action(self.page, semantic_action)
                elif network_content is not None:
                    self._handle_network_ui_action(semantic_action)
                else:
                    self._dispatch_semantic_ui_action(semantic_action)
            elif action == "nav.back":
                self._go_back()
            elif action == "nav.home":
                self.home_during_print = self.print_state in (
                    PrintState.PREPARING, PrintState.PRINTING,
                    PrintState.PAUSED)
                self._show_page(ScreenPage.IDLE_HOME)
            elif action == "nav.menu":
                self._show_page(ScreenPage.MAIN_MENU)
            elif action == "menu.component_benchmark.tap":
                self._handle_component_benchmark_tap()
            elif action == "file.model_preview.tap":
                self._handle_model_preview_tap()
            elif action == "nav.files":
                self.file_page = 0
                self.file_source = "internal"
                self._expire_file_entries_if_stale("internal")
                self._show_page(ScreenPage.FILE_BROWSER)
            elif action == "nav.control":
                self._require_idle()
                self._show_page(ScreenPage.CONTROL_HOME)
            elif action == "nav.move":
                self._require_idle()
                self.move_return_page = self.page
                self._cancel_delayed_tasks()
                self._show_page(ScreenPage.CONTROL_MOVE)
            elif action == "nav.heat":
                self._open_heat()
            elif action == "nav.filament":
                self._open_filament(False)
            elif action == "nav.calibration":
                self._require_idle()
                if manager is not None:
                    manager.get("calibration").calibration_page = 0
                self._show_page(ScreenPage.CALIBRATION_HOME)
            elif action == "nav.settings":
                self._require_idle()
                self._show_page(ScreenPage.SETTINGS)
            elif action == "nav.network":
                self.network_parent_page = self.page
                self._open_network_page()
            elif action == "nav.job":
                stats = self.print_stats.get_status(
                    self.reactor.monotonic()).get("state")
                if stats in ("printing", "paused"):
                    self.home_during_print = False
                    self._show_page(self.page_for_print_state())
                else:
                    self.file_page = 0
                    self.file_source = "internal"
                    self._expire_file_entries_if_stale("internal")
                    self._show_page(ScreenPage.FILE_BROWSER)
            elif owner is not None:
                if not owner.handle_action(self.page, action):
                    raise KeyError(
                        "Feature %s did not handle action %s" %
                        (owner.name, action))
            elif action.startswith("file."):
                self._handle_file_action(action)
            elif action.startswith("operation.cancel."):
                self._handle_operation_cancel_action(action)
            elif action.startswith("print."):
                self._handle_print_action(action)
            elif action.startswith("exclude."):
                self._handle_exclude_action(action)
            elif action.startswith("recovery."):
                self._handle_recovery_action(action)
            elif action.startswith("update."):
                self.update_notification.handle_action(action)
            elif (action.startswith("net.")
                  or (self.page == ScreenPage.WIFI_PASSWORD
                      and keyboard_ui.is_keyboard_action(action))):
                self._handle_network_action(action)
            elif action.startswith("timelapse."):
                self._handle_timelapse_action(action)
        except Exception as exc:
            logging.exception("[feather_screen] action failed: %s", action)
            self._show_message(str(exc), self.page)

    def _handle_timelapse_action(self, action):
        if action == "timelapse.wait.cancel_render":
            if self._timelapse_phase() == TimelapsePhase.WAITING:
                self._run_script(
                    "_TIMELAPSE_START_CONTINUE", show_notice=False)
                self._sync_timelapse_wait_page()

    def _action_allowed(self, page, action):
        if action in EXACT_ACTIONS.get(page, ()):
            return True
        return ((page == ScreenPage.FILE_BROWSER and action.startswith("file.item"))
                or (page == ScreenPage.EXCLUDE_MODEL and action.startswith("exclude.select."))
                or (page == ScreenPage.WIFI_SCAN and action.startswith("net.item"))
                or (page == ScreenPage.WIFI_PASSWORD and keyboard_ui.is_keyboard_action(action)))

    def _new_page_surface(self):
        from feather.screen.composition import PaintSurface

        return PaintSurface(self._paint_page, accepts_deltas=True)

    def _ensure_screen_root(self):
        root = getattr(self, "_screen_root", None)
        if root is None:
            from ui import Rect, ScreenRoot

            self._page_surface = self._new_page_surface()
            root = self._screen_root = ScreenRoot(
                self.renderer, self._page_surface,
                Rect(0, 0, 800, 480), AppPage.SCREEN_ROOT,
                select_content=self._screen_content, write_content=self._write_page_values)
        return root

    def _screen_content(self):
        """Return what the screen shows now, with its title and back button.

        The screen root asks before every paint, as the page painter decided
        at paint time. A state screen and a declarative page are the content
        themselves, a feature's page when it has one; the painter surface draws
        the other feature pages and imperative pages.
        """
        if self.page == ScreenPage.FILE_BROWSER:
            self._ensure_file_entries()
        state_screen = self._state_screen()
        if state_screen is not None:
            return state_screen.page, state_screen.title, False
        if self.page in NETWORK_SELECTION_PAGES:
            return self._network_page_content(self.page)
        manager = getattr(self, "feature_manager", None)
        if manager is not None and manager.owner_name(self.page) is not None:
            content = manager.get_for_page(self.page).page_content(self.page)
            if content is not None:
                return content
        elif self.page == ScreenPage.IDLE_HOME:
            if self._find_dialog(ScreenDialog.RENDER_ERROR) is not None:
                self._quick_layout = None
                return state_ui.render_error_background(), None, False
            self._quick_prepare_layout()
            return self._home_content()
        elif self.page == ScreenPage.CONTROL_HEAT:
            return self._heat_content()
        elif self.page in (ScreenPage.PRINTING, ScreenPage.PAUSED):
            self._quick_prepare_layout()
            return self._print_content()
        elif self._model_preview_shown():
            return self._model_preview_content()
        elif self.page == ScreenPage.OPERATION_CANCEL:
            return self._cancel_content()
        elif self.page in (ScreenPage.RECOVERY_PROMPT, ScreenPage.RECOVERY_CONFIRM):
            return self._recovery_content()
        elif self.page == ScreenPage.FILE_CONFIRM:
            return self._file_confirm_content()
        elif self.page == ScreenPage.FILE_BROWSER:
            return self._file_browser_content()
        elif self.page == ScreenPage.EXCLUDE_MODEL:
            return self._exclude_content()
        elif self.page == ScreenPage.CONTROL_MOVE:
            return self._move_content()
        return self._page_surface, None, False

    def _model_preview_shown(self):
        return (self.page in (ScreenPage.MODEL_PREVIEW, ScreenPage.PRINT_PREVIEW)
                and getattr(self, "model_preview", None) is not None)

    def _write_page_values(self):
        """Inside the screen root's paint (its write_content): write the current
        values of the declarative page the screen shows, when a render or a page
        timer asked for them. A frame loop may take the screen's tree between
        transactions, so the page's state changes only inside one."""
        due, self._page_values_due = getattr(self, "_page_values_due", False), False
        state_screen = self._state_screen()
        if state_screen is not None:
            self._quick_layout = None
            state_screen.page.state.update(state_screen.values)
            return
        manager = getattr(self, "feature_manager", None)
        if manager is not None and manager.owner_name(self.page) is not None:
            if due:
                manager.get_for_page(self.page).write_page_values(self.page)
            return
        if self.page in (ScreenPage.PRINTING, ScreenPage.PAUSED):
            # The printing page's loader turns between due writes.
            self._write_print_values(self.reactor.monotonic(), due)
            if due:
                self._quick_layout = self._quick_layout_state()
        elif self._model_preview_shown():
            self._write_model_preview_values(due)
        elif self.page == ScreenPage.EXCLUDE_MODEL:
            # What a dialog over the page changed shows when it closes, with no render of the page.
            self._write_exclude_values()
        elif not due:
            return
        elif self.page in NETWORK_SELECTION_PAGES:
            self._write_network_page(self.page)
        elif self.page == ScreenPage.IDLE_HOME:
            if self._find_dialog(ScreenDialog.RENDER_ERROR) is None:
                self._write_dashboard(self.reactor.monotonic())
                self._quick_layout = self._quick_layout_state()
        elif self.page == ScreenPage.CONTROL_HEAT:
            self._write_heat_values(self.reactor.monotonic())
        elif self.page == ScreenPage.OPERATION_CANCEL:
            self._write_cancel_values()
        elif self.page == ScreenPage.RECOVERY_PROMPT:
            self._write_recovery_values()
        elif self.page == ScreenPage.FILE_CONFIRM:
            self._write_file_confirm_values()
        elif self.page == ScreenPage.FILE_BROWSER:
            self._write_file_browser_values()
        elif self.page == ScreenPage.CONTROL_MOVE:
            self._write_move_values()

    def _current_dialog_instance(self):
        root = getattr(self, "_screen_root", None)
        if root is None:
            return None
        return root.visible_layers[-1] if root.visible_layers else None

    def _current_dialog(self):
        current = self._current_dialog_instance()
        return current.kind if current is not None else None

    def _find_dialog(self, kind):
        root = getattr(self, "_screen_root", None)
        return (next((layer for layer in reversed(root.layers) if layer.kind == kind), None)
                if root is not None else None)

    def _sync_dialog_layers(self):
        root = self._ensure_screen_root()
        top = root.layers[-1] if root.layers else None
        for layer in root.layers:
            hidden_by_operation = (
                (self.page == ScreenPage.OPERATION_CANCEL
                 or self._blocking_operation_active())
                and layer.priority < RECOVERY_DIALOG_PRIORITY)
            root.suspend(layer, hidden_by_operation or layer is not top, paint=False)

    def _clear_dialogs(self):
        if getattr(self, "_screen_root", None) is None:
            return
        root = self._ensure_screen_root()
        for layer in tuple(root.layers):
            root.close(layer, paint=False)

    def _show_dialog(self, dialog, page=None, *, content, paint=True):
        if not isinstance(dialog, ScreenDialog):
            raise TypeError("screen dialog must be a ScreenDialog member")
        spec = DIALOGS[dialog]
        if self.renderer.output_frozen and not spec.shows_while_frozen:
            return None
        root = self._ensure_screen_root()
        blocking = next((layer for layer in root.layers if layer.priority > spec.priority), None)
        if blocking is not None:
            logging.info("[feather_screen] %s dialog rejected under %s",
                         dialog.name, blocking.kind.name)
            return None
        from feather.screen.composition import DialogInstance

        instance = DialogInstance(
            dialog, content, spec.priority, getattr(self, spec.page)(content), backdrop=spec.backdrop)
        # Covered instances return when the new dialog closes; replaced
        # instances are closed and cannot return.
        on_top = next((layer for layer in root.layers if DIALOGS[layer.kind].stays_on_top), None)
        for layer in tuple(root.layers):
            if layer is not on_top and layer.kind not in spec.covers:
                root.close(layer, paint=False)
        root.open(instance, before=on_top, paint=False)
        if (getattr(self, "page", None) == ScreenPage.CONTROL_MOVE
                and getattr(self, "joystick_action", None) is not None):
            self._stop_joystick()
        stop_preview_loader = getattr(self, "_stop_gcode_preview_loader", None)
        if stop_preview_loader is not None:
            stop_preview_loader()
        if page is not None and page != self.page:
            self._show_page(page)
        self._sync_dialog_layers()
        if paint and not instance.suspended:
            root.paint()
        return instance

    def _close_dialog(self, dialog, *, paint=True):
        root = self._ensure_screen_root()
        instance = (next((layer for layer in reversed(root.layers)
                          if layer.kind == dialog), None)
                    if isinstance(dialog, ScreenDialog) else dialog)
        was_visible = instance in root.visible_layers
        if instance is not None and root.close(instance, paint=False):
            if paint and self.page == ScreenPage.NETWORK_PROGRESS:
                self._render_network_progress(paint=False)
            self._sync_dialog_layers()
            if paint and (was_visible or self.page != ScreenPage.OPERATION_CANCEL):
                root.paint()

    def _render_dialog(self):
        if self._current_dialog_instance() is not None:
            self._ensure_screen_root().paint()

    def _numeric_input_page(self, content):
        return content["page"]

    def _touch_unavailable_page(self, content):
        return dialog_ui.touch_unavailable_page()

    def _show_page(self, page):
        if not isinstance(page, ScreenPage):
            raise TypeError("screen page must be a ScreenPage member")
        if getattr(getattr(self, "renderer", None), "output_frozen", False):
            return
        self._cancel_file_preview()
        # A toast belongs to the page it was shown over; the page's paint below draws the screen without it.
        self._hide_toast(redraw=False)
        manager = getattr(self, "feature_manager", None)
        feature = None
        if manager is not None and manager.owner_name(page) is not None:
            try:
                feature = manager.get_for_page(page)
            except FeatureLoadError as exc:
                logging.error("[feather_screen] feature page failed: %s", exc)
                self._show_message(str(exc), getattr(self, "page", ScreenPage.IDLE_HOME))
                return
        self._apply_safety_visibility(page)
        if (self.page == ScreenPage.CONTROL_MOVE
                and (page != ScreenPage.CONTROL_MOVE
                     or getattr(self, "joystick_action", None) is not None)):
            self._stop_joystick()
        old_page = self.page
        # Opening another preview retires its old session before publishing the
        # replacement. Navigation closes the session only when leaving preview.
        if (getattr(self, "model_preview", None) is not None
                and page not in (ScreenPage.MODEL_PREVIEW, ScreenPage.PRINT_PREVIEW)):
            settings = manager.peek("settings") if manager is not None else None
            if settings is None or not settings.retains_model_preview(page):
                self._close_model_preview()
        if page not in (ScreenPage.FILE_BROWSER, ScreenPage.MODEL_PREVIEW):
            self.model_preview_file_select = False
        if old_page == ScreenPage.FILE_BROWSER and page != old_page:
            self._model_preview_taps = 0
        if (old_page in (ScreenPage.PRINTING, ScreenPage.PAUSED)
                and page not in (ScreenPage.PRINTING, ScreenPage.PAUSED)):
            stop_preview_loader = getattr(
                self, "_stop_gcode_preview_loader", None)
            if stop_preview_loader is not None:
                stop_preview_loader()
            preview = getattr(self, "_gcode_preview", None)
            if preview is not None and preview.get("source") == "model":
                self._cancel_gcode_preview()
        self.previous_page = old_page
        self.page = page
        root = getattr(self, "_screen_root", None)
        if root is not None and old_page != page:
            self._quick_page_changed(old_page, page)
            numeric = next((layer for layer in root.layers if layer.kind == ScreenDialog.NUMERIC_INPUT), None)
            # QUICK owns its editor across Printing/Paused; the surface change above
            # already retired it when leaving QUICK. Other keypads belong to one page.
            if numeric is not None and "quick_path" not in numeric.content:
                self._close_dialog(numeric, paint=False)
            if old_page == ScreenPage.NETWORK_PROGRESS:
                self._close_dialog(ScreenDialog.NETWORK_PROGRESS, paint=False)
            elif old_page == ScreenPage.CONTROL_HEAT:
                self._close_dialog(ScreenDialog.HEAT_TARGET, paint=False)
            self._page_surface = self._new_page_surface()
        self._notify_features("on_page_changed", old_page, page)
        if page == ScreenPage.FILE_BROWSER:
            self._render_file_browser()
        else:
            self._render_screen(feature=feature)
        update_notification = getattr(self, "update_notification", None)
        if update_notification is not None:
            update_notification.on_page_changed(old_page, page)

    def _paint_page_values(self, receipt=None, receipt_phase="presented"):
        """Paint the shown page with its current values: the paint writes them
        inside the screen's transaction."""
        self._page_values_due = True
        return self._ensure_screen_root().paint(receipt=receipt, receipt_phase=receipt_phase)

    def _render_screen(self, feature=None, force=False):
        root = self._ensure_screen_root()
        self._page_values_due = True
        if self.page == ScreenPage.NETWORK_PROGRESS:
            self._render_network_progress(paint=False)
        self._sync_dialog_layers()
        root.invalidate()
        accepted = root.paint(force=force)
        self._show_touch_unavailable()
        return accepted

    def _state_screen(self):
        """The state screen that covers the page now, with its values, or None."""
        if getattr(self, "system_shutdown_active", False):
            return StateScreen(state_ui.startup_page(), None, state_ui.startup_values("FORGE-X", "SHUTTING DOWN"))
        if getattr(self, "busy_message", None):
            return StateScreen(state_ui.loader_page(), state_ui.LOADER_TITLE,
                               state_ui.loader_values(self.busy_message, getattr(self, "busy_phase", 0)))
        if (getattr(self, "print_state", None) == PrintState.INACTIVE
                or getattr(self, "restart_pending", False)):
            detail = ("RESTART IN PROGRESS - DISPLAY MAY PAUSE" if getattr(self, "startup_restarting", False)
                      else "INITIALIZING PRINTER SERVICES")
            return StateScreen(state_ui.startup_page(), None, state_ui.startup_values(
                "INITIALIZING KLIPPER", detail, getattr(self, "startup_phase", 0)))
        if self._file_scan_shown():
            return StateScreen(state_ui.loader_page(), state_ui.LOADER_TITLE,
                               state_ui.loader_values(self._file_loading_label(), self.file_scan_phase))
        return None

    def _paint_page(self, feature=None):
        page = self.page
        if feature is None:
            manager = getattr(self, "feature_manager", None)
            if manager is not None and manager.owner_name(page) is not None:
                feature = manager.get_for_page(page)
        if feature is not None:
            feature.render(page)
        elif page == ScreenPage.MAIN_MENU:
            self._render_main_menu()
        elif page == ScreenPage.CONTROL_HOME:
            self._render_control_home()
        elif page == ScreenPage.TIMELAPSE_WAIT:
            self._render_timelapse_wait()
        elif page == ScreenPage.WIFI_PASSWORD:
            self._render_keyboard()
        elif page == ScreenPage.NETWORK_PROGRESS:
            self.renderer.send(self.renderer.begin_page("Network"))
        elif page == ScreenPage.UPDATE_NOTIFICATION:
            self.update_notification.render()

    def _go_back(self):
        if self._current_dialog() == ScreenDialog.HEAT_TARGET:
            self._close_dialog(ScreenDialog.HEAT_TARGET)
            return
        if self.page == ScreenPage.EXCLUDE_MODEL:
            self._show_page(self.page_for_print_state())
            return
        if self.page == ScreenPage.PRINT_PREVIEW:
            state = getattr(self, "model_preview", None)
            if state and state["mode"] == "file":
                self._show_page(ScreenPage.FILE_BROWSER if self._setting("feather_preview_back_to_files", True)
                                else ScreenPage.FILE_CONFIRM)
            else:
                self._show_page(self.page_for_print_state())
            return
        if self.page == ScreenPage.MODEL_PREVIEW:
            self._open_model_preview_browser()
            return
        if self.page == ScreenPage.OPERATION_CANCEL:
            self._close_operation_cancel()
            return
        manager = getattr(self, "feature_manager", None)
        if manager is not None:
            owner_name = manager.owner_name(self.page)
            if owner_name is not None:
                manager.get(owner_name).back(self.page)
                return
        if (self.page == ScreenPage.FILE_BROWSER
                and getattr(self, "file_source", "internal") == "usb"):
            self.file_source = "internal"
            self.file_page = 0
            self.selected_file = None
            self._show_page(ScreenPage.FILE_BROWSER)
        elif self.page == ScreenPage.FILE_CONFIRM:
            return_page = getattr(
                self, "file_confirm_return_page", ScreenPage.FILE_BROWSER)
            self.selected_file = None
            self.file_confirm_repeat = False
            self.file_confirm_rebuild_mesh = False
            self.file_confirm_auto_mesh = False
            self._show_page(return_page)
        elif self.page == ScreenPage.CONTROL_HOME:
            self._show_page(ScreenPage.MAIN_MENU)
        elif self.page == ScreenPage.NETWORK_HOME:
            self._show_page(getattr(
                self, "network_parent_page", ScreenPage.MAIN_MENU))
        elif self.page == ScreenPage.SETUP_NETWORK:
            self.feature_manager.get("setup").go_to_intro("welcome")
        elif self.page == ScreenPage.MAIN_MENU:
            self._show_page(ScreenPage.IDLE_HOME)
        elif self.page == ScreenPage.CONTROL_HEAT:
            return_page = getattr(self, "heat_return_page", ScreenPage.CONTROL_HOME)
            if return_page in (ScreenPage.PRINTING, ScreenPage.PAUSED):
                return_page = self.page_for_print_state()
            self._show_page(return_page)
        elif self.page == ScreenPage.CONTROL_MOVE:
            self._show_page(getattr(
                self, "move_return_page", ScreenPage.CONTROL_HOME))
        elif self.page == ScreenPage.RECOVERY_CONFIRM:
            self._show_page(ScreenPage.RECOVERY_PROMPT)
        elif self.page == ScreenPage.IP_SETTINGS:
            self.ip_saved = self.ip_draft = None
            self._show_page(self._network_home_page())
        elif self.page in (ScreenPage.WIFI_SCAN, ScreenPage.WIFI_PASSWORD):
            self._show_page(self._network_home_page() if self.page == ScreenPage.WIFI_SCAN
                            else ScreenPage.WIFI_SCAN)
        else:
            self._show_page(ScreenPage.IDLE_HOME)


    def page_for_print_state(self):
        try:
            state = self.print_stats.get_status(
                self.reactor.monotonic()).get("state")
        except Exception:
            state = None
        if state in ("printing", "paused"):
            phase = self._timelapse_phase()
            if phase == TimelapsePhase.WAITING:
                return ScreenPage.TIMELAPSE_WAIT
            # A held file is still being prepared, which the print page shows.
            if phase == TimelapsePhase.HELD:
                return ScreenPage.PRINTING
            state = phase.print_state(state)
        if state == "paused":
            return ScreenPage.PAUSED
        if state == "printing":
            return ScreenPage.PRINTING
        if state in ("complete", "cancelled", "error", "standby"):
            return ScreenPage.IDLE_HOME
        return (ScreenPage.PAUSED if self.print_state == PrintState.PAUSED
                else ScreenPage.PRINTING)

    def _setting(self, key, default):
        params = getattr(self, "params", None)
        return params.variables.get(key, default) if params is not None else default

    def _cancel_delayed_tasks(self):
        self._run_immediate_command("_CANCEL_DELAYED_COMMANDS")

    def _normalize_material(self, value):
        material = str(value or "n/a").strip().upper().replace("/", "-")
        if material in ("N/A", "NONE", "UNKNOWN", ""):
            return "n/a"
        return material if material in self.heating_materials else "n/a"

    def _current_material(self):
        return self._normalize_material(self._setting("current_material", "n/a"))

    def _enable_backlight(self):
        try:
            with open("/dev/disp", "wb") as device:
                try:
                    fcntl.ioctl(device, DISP_LCD_BACKLIGHT_ENABLE, b"")
                except OSError as exc:
                    # This driver reports EPERM when enable is repeated while
                    # the backlight is already on. Brightness is still writable.
                    if exc.errno != errno.EPERM:
                        raise
            logging.info("[feather_screen] backlight enabled")
        except Exception:
            logging.exception("[feather_screen] backlight enable failed")

    def _set_backlight(self, value):
        value = max(1, min(100, int(value)))
        try:
            with open("/dev/disp", "wb") as device:
                hardware_value = int(1 + value * (255 / 100.0))
                payload = struct.pack("=LL", 0, hardware_value)
                fcntl.ioctl(device, DISP_LCD_SET_BRIGHTNESS, payload)
            logging.info("[feather_screen] backlight applied=%d%%", value)
        except Exception:
            logging.exception("[feather_screen] backlight update failed")

    def _temperature_wait_active(self):
        wait = getattr(self, "temperature_wait", None)
        return bool(wait is not None and
                    getattr(wait, "variables", {}).get("active", False))

    def _handle_operation_begin(self, frame_id, context_type):
        # Only top-level contexts publish this event. An idle browsing page
        # may follow them; an existing workflow always keeps the screen.
        if self._current_dialog() == ScreenDialog.QUICK_ACTIONS:
            self._retire_quick_actions()
        self._adopt_external_operation(frame_id, context_type)

    def _adopt_external_operation(self, frame_id, context_type):
        kinds = {
            "bed_screws": "screws", "bed_screws_cooldown": "screws",
            "bed_screws_repeat": "screws", "auto_bed_level": "mesh",
            "bed_level": "mesh", "pid_bed": "pid_bed",
            "pid_extruder": "pid_extruder", "input_shaper": "shaper",
            "z_offset": "z", "recovery": "recovery",
        }
        kind = kinds.get(context_type)
        if kind is None or frame_id == getattr(
                self, "_observed_external_frame_id", None):
            return
        # A context rejected because another workflow owns the screen stays
        # rejected. State revisions inside that same operation must not make
        # an old launch unexpectedly replace a page later.
        self._observed_external_frame_id = frame_id
        if self.print_state != PrintState.IDLE:
            return
        if self._current_dialog() is not None:
            return
        pages = (
            ScreenPage.IDLE_HOME, ScreenPage.MAIN_MENU,
            ScreenPage.CONTROL_HOME, ScreenPage.CALIBRATION_HOME,
            ScreenPage.FILE_BROWSER, ScreenPage.SETTINGS,
        )
        calibration = self.feature_manager.peek("calibration")
        shaper_page = (kind == "shaper" and calibration is not None
                       and calibration.calibration_kind == "shaper"
                       and self.page in (ScreenPage.CALIBRATION_CONFIRM, ScreenPage.CALIBRATION_RESULT))
        recovery_page = (kind == "recovery" and self.page in (
            ScreenPage.RECOVERY_PROMPT, ScreenPage.RECOVERY_CONFIRM))
        # A local recovery already owns CALIBRATION_PROGRESS and finishes
        # through _run_recovery. Adopt only genuinely external operations.
        if self.page not in pages and not (shaper_page or recovery_page):
            return
        try:
            if (self._safety_print_active(self.reactor.monotonic())
                    or self._blocking_operation_active()
                    or getattr(self, "command_depth", 0) > 0
                    or getattr(self, "pending_action", None) is not None
                    or self.feature_manager.input_blocked):
                return
            self.feature_manager.get("calibration").begin_external(
                frame_id, kind, context_type)
        except Exception:
            # A display failure must never abort the externally run macro.
            logging.exception("[feather_screen] unable to show external operation")

    def _reconcile_external_operation(self, status):
        contexts = status.get("contexts", ())
        if not contexts:
            return
        root = contexts[0]
        if not isinstance(root, dict):
            return
        frame_id = root.get("id")
        context_type = root.get("type")
        if frame_id is None or context_type is None:
            return
        self._adopt_external_operation(frame_id, context_type)

    def _handle_operation_end(self, frame_id, outcome):
        try:
            self._notify_features("on_operation_end", frame_id, outcome)
        except Exception:
            logging.exception("[feather_screen] unable to finish external operation")
        if self.pending_action == "print.cancel.confirm":
            if outcome == "cancel_failed":
                self._show_print_cancel_failure(
                    self._operation_context_status().get("cancel_error")
                    or "Print cleanup failed")
            elif outcome == "cancelled":
                # Ending a context confirms only that its cleanup returned.
                # Observe print_stats and virtual SD after the command unwinds.
                self.reactor.register_callback(
                    lambda eventtime: self._reconcile_print_action())

    def _operation_context_status(self, eventtime=None):
        manager = getattr(self, "operation_context", None)
        if manager is None:
            return {
                "contexts": (), "context_path": (), "context_types": (),
                "current_state": None, "cancel_available": False,
                "cancel_pending": False, "cancel_request_id": None,
                "cancel_error": None,
                "cancel_target_type": None, "cancel_target_name": None,
                "cancel_target_mode": None, "cancel_blocker_type": None,
                "cancel_blocker_name": None, "revision": 0,
            }
        if eventtime is None:
            eventtime = self.reactor.monotonic()
        status = manager.get_status(eventtime)
        return {
            "contexts": tuple(status.get("contexts", ())),
            "context_path": tuple(status.get("context_path", ())),
            "context_types": tuple(status.get("context_types", ())),
            "current_state": status.get("current_state"),
            "cancel_available": bool(status.get("cancel_available", False)),
            "cancel_pending": bool(status.get("cancel_pending", False)),
            "cancel_error": status.get("cancel_error"),
            "cancel_request_id": status.get("cancel_request_id"),
            "cancel_target_type": status.get("cancel_target_type"),
            "cancel_target_name": status.get("cancel_target_name"),
            "cancel_target_mode": status.get("cancel_target_mode"),
            "cancel_blocker_type": status.get("cancel_blocker_type"),
            "cancel_blocker_name": status.get("cancel_blocker_name"),
            "revision": int(status.get("revision", 0)),
        }

    def _operation_context_parts(self, eventtime=None, status=None):
        if status is None:
            status = self._operation_context_status(eventtime)
        parts = [str(name).strip().upper()
                 for name in status["context_path"] if str(name).strip()]
        state = status["current_state"]
        if state is not None and str(state).strip():
            parts.append(str(state).strip().upper())
        return tuple(parts)

    def _operation_context_text(self, eventtime=None, status=None):
        return " -> ".join(self._operation_context_parts(eventtime, status))

    def _display_status_parts(self, eventtime=None, status=None):
        # The printing pages show the print's operation path, else its state.
        if status is None:
            status = self._operation_context_status(eventtime)
        if "print" in status["context_types"]:
            operation = self._operation_context_parts(status=status)
            if operation:
                return operation
        return ({
            PrintState.PREPARING: "PREPARING",
            PrintState.PAUSED: "PAUSED",
            PrintState.PRINTING: "PRINTING",
        }.get(getattr(self, "print_state", None), "PRINTING"),)

    def _build_safety_registry(self):
        # The file view and rescan controls occupy the header action slot.
        registry = SafetyRegistry(excluded_routes=(ScreenPage.IDLE_HOME, ScreenPage.FILE_BROWSER))
        registry.register_source("print-job", self._safety_print_active)
        registry.register_source("heaters", self._safety_heaters_active)
        registry.register_source(
            "temperature-wait",
            lambda _eventtime: self._temperature_wait_active())
        registry.register_source("motion", self._safety_motion_active)
        registry.register_source("joystick", self._safety_joystick_active)
        registry.register_source("features", self._safety_features_active)
        return registry

    def _ensure_safety_registry(self):
        registry = getattr(self, "safety", None)
        if registry is None:
            registry = self._build_safety_registry()
            self.safety = registry
        return registry

    def _safety_print_active(self, eventtime):
        if getattr(self, "print_state", None) in ACTIVE_PRINT_STATES:
            return True

        print_stats = getattr(self, "print_stats", None)
        if print_stats is not None:
            state = str(print_stats.get_status(eventtime).get(
                "state", "")).lower()
            if state in ("printing", "paused"):
                return True

        virtual_sdcard = getattr(self, "virtual_sdcard", None)
        if (virtual_sdcard is not None
                and callable(getattr(virtual_sdcard, "is_active", None))
                and virtual_sdcard.is_active()):
            return True
        return False

    def _update_notification_safe(self, eventtime):
        decision = self._ensure_safety_registry().evaluate(
            ScreenPage.UPDATE_NOTIFICATION, eventtime)
        return not decision.visible

    def _safety_heaters_active(self, eventtime):
        for heater in (getattr(self, "extruder", None),
                       getattr(self, "heater_bed", None)):
            if heater is None:
                continue
            target = float(heater.get_status(eventtime).get("target", 0.0))
            if target > 0.0:
                return True
        return False

    def _safety_motion_active(self, eventtime):
        report = getattr(self, "motion_report", None)
        if report is None:
            return False
        status = report.get_status(eventtime)
        velocity = abs(float(status.get("live_velocity", 0.0)))
        extruder_velocity = abs(float(
            status.get("live_extruder_velocity", 0.0)))
        return max(velocity, extruder_velocity) > 0.000001

    def _safety_joystick_active(self, eventtime):
        stream = getattr(self, "joystick_stream", None)
        return bool(getattr(stream, "active", False)
                    or getattr(self, "joystick_action", None) is not None)

    def _safety_features_active(self, eventtime):
        manager = getattr(self, "feature_manager", None)
        if manager is None:
            return False
        return bool(manager.safety_active_reasons(eventtime))

    def _homed_motion_available(self, eventtime):
        toolhead = getattr(self, "toolhead", None)
        if toolhead is None:
            return False
        try:
            homed = str(toolhead.get_status(eventtime).get(
                "homed_axes", "")).lower()
        except Exception:
            # Unknown homing state must not arm an otherwise idle movement
            # page. Actual operations remain covered by activity leases and
            # observable printer state.
            return False
        # Partial homing is useful and safe to expose: each movement action
        # still validates its own required axis before dispatch.
        return any(axis in homed for axis in "xyz")

    def _safety_armed_reasons(self, page, eventtime):
        reasons = []
        if page == ScreenPage.CONTROL_MOVE:
            if self._homed_motion_available(eventtime):
                reasons.append("homed-motion-controls")
        elif page in CORE_SAFETY_ARMED_PAGES:
            reasons.append("core-controls")
        manager = getattr(self, "feature_manager", None)
        if manager is not None:
            try:
                reasons.extend(manager.safety_armed_reasons(page, eventtime))
            except Exception:
                failures = getattr(self, "_feature_safety_failures", 0) + 1
                self._feature_safety_failures = failures
                if failures == 1 or failures % 60 == 0:
                    logging.exception(
                        "[feather_screen] feature safety policy failed "
                        "page=%s failures=%d",
                        getattr(page, "name", page), failures)
                # Policy failure is fail-safe just like a provider failure.
                reasons.append("feature-policy-error")
            else:
                self._feature_safety_failures = 0
        return tuple(reasons)

    def _safety_decision(self, page=None, eventtime=None):
        page = page if page is not None else getattr(
            self, "page", ScreenPage.IDLE_HOME)
        if eventtime is None:
            reactor = getattr(self, "reactor", None)
            eventtime = (reactor.monotonic()
                         if reactor is not None else time.monotonic())
        state = getattr(self, "print_state", PrintState.IDLE)
        renderer = getattr(self, "renderer", None)
        enabled = (state not in (PrintState.INACTIVE, PrintState.DESTROYED)
                   and not bool(getattr(renderer, "output_frozen", False)))
        return self._ensure_safety_registry().evaluate(
            page, eventtime,
            self._safety_armed_reasons(page, eventtime), enabled=enabled)

    def _apply_safety_visibility(self, page=None, eventtime=None):
        renderer = getattr(self, "renderer", None)
        setter = getattr(renderer, "set_header_action", None)
        if setter is None:
            return False
        page = page if page is not None else getattr(
            self, "page", ScreenPage.IDLE_HOME)
        decision = self._safety_decision(page, eventtime)
        action = "global.abort" if decision.visible else None
        if not setter(action, "ABORT", state="danger",
                      font="JetBrainsMono Bold 8pt"):
            return False
        logging.info(
            "[feather_screen] emergency action visible=%s page=%s reasons=%s",
            decision.visible, getattr(page, "name", page),
            ",".join(decision.reasons) or "none")
        return True

    def _refresh_emergency_stop(self, eventtime=None):
        if not self._apply_safety_visibility(eventtime=eventtime):
            return False
        # Redraw the active surface to clear the old Typer hitbox as well as
        # its pixels; painting over ABORT would leave an invisible M112 target.
        if self._current_dialog() is None:
            self._show_page(self.page)
        else:
            self._render_dialog()
        return True

    def _run_script(self, command, show_notice=True, *, mutex_held=False):
        """Serialize Feather G-code through Klipper's reactor mutex.

        run_script_from_command() bypasses the mutex and may recursively enter
        a yielding macro. run_script() serializes normal commands while still
        extracting patched immediate commands before acquiring the mutex.
        Serialization alone is not evidence of danger: callers which own a
        long-running operation must use _run_blocking_gcode() or an explicit
        safety activity lease.
        """
        outermost = getattr(self, "command_depth", 0) == 0
        reactor = getattr(self, "reactor", None)
        clock = reactor.monotonic if reactor is not None else time.monotonic
        started = clock()
        first_line = (str(command).strip().splitlines() or [""])[0]
        command_name = (first_line.split(None, 1) or ["UNKNOWN"])[0]
        self.command_depth = getattr(self, "command_depth", 0) + 1
        renderer = getattr(self, "renderer", None)
        try:
            if outermost:
                page = getattr(self, "page", "UNKNOWN")
                logging.info("[feather_screen] command start name=%s page=%s",
                             command_name, getattr(page, "name", page))
                if renderer is not None and show_notice:
                    notice = getattr(renderer, "busy_notice", None)
                    if notice is not None:
                        notice("KLIPPER BUSY")
                self._refresh_emergency_stop()
            runner = None if mutex_held else getattr(self.gcode, "run_script", None)
            if runner is not None:
                runner(command)
            else:
                # A deferred Quick Action already acquired and checked the same
                # dispatcher mutex. Host-test fakes may expose only this method.
                self.gcode.run_script_from_command(command)
        finally:
            self.command_depth = max(0, self.command_depth - 1)
            if outermost:
                logging.info("[feather_screen] command finish name=%s elapsed=%.3fs",
                             command_name, clock() - started)
                if renderer is not None and show_notice:
                    clear = getattr(renderer, "clear_busy_notice", None)
                    if clear is not None:
                        clear()
                self._refresh_emergency_stop()

    def _run_immediate_command(self, command):
        """Dispatch a patched immediate command without entering the G-code mutex.

        M108 interrupts a yielding temperature macro, M112 is the emergency
        stop, and FEATHER_ABORT is the external immediate bridge to the
        operation context manager. Normal UI cancellation calls the manager
        directly from the reactor and queues only a safe point when needed.
        _CANCEL_DELAYED_COMMANDS contains only timer updates and must run before
        manual control even when another command owns the mutex.
        """
        if command not in (
                "M108", "M112", "FEATHER_ABORT", "_CANCEL_DELAYED_COMMANDS"):
            raise ValueError("Unsupported immediate Feather command")
        self.gcode.run_script_from_command(command)

    def _blocking_operation_active(self):
        """Whether a loader owns the whole interactive surface.

        This is intentionally distinct from command_depth. Short serialized
        commands may keep normal page navigation, while a loader operation
        must reject every stale page action until its owning call completes.
        """
        return bool(getattr(self, "busy_message", None))

    def _page_paint_allowed(self, *pages):
        """A loader replaces the page; only its own tick should paint it."""
        return self.page in pages and not self._blocking_operation_active()

    def _run_blocking_gcode(self, command, message, next_page=None):
        """Run a command behind the loader.

        A caller that navigates afterwards passes ``next_page``: it replaces
        the redraw of the current page, so the loader is followed by one
        repaint instead of two. A failed command always restores the page.
        """
        # Unit tests and early startup may not have a live renderer yet.
        renderer = getattr(self, "renderer", None)
        if renderer is None or not hasattr(self, "busy_message"):
            self._run_script(command)
            if next_page is not None:
                self._show_page(next_page)
            return
        page = self.page
        safety_lease = self._ensure_safety_registry().activity(
            "blocking-gcode")
        self.busy_message = message
        self.busy_phase = 0
        logging.info("[feather_screen] operation start label=%s page=%s",
                     message, page.name)
        completed = False
        try:
            self._apply_safety_visibility()
            self._render_screen()
            self._run_script(command)
            completed = True
        finally:
            self.busy_message = None
            safety_lease.release()
            logging.info("[feather_screen] operation finish label=%s page=%s",
                         message, self.page.name)
            if self.print_state != PrintState.DESTROYED:
                if completed and next_page is not None:
                    self._show_page(next_page)
                elif self.page == page:
                    self._show_page(page)

    def _hide_toast(self, redraw=True):
        """Hide the toast: the screen draws what lies beneath it, or, without
        redraw, the caller's next paint does. The renderer's screen owns whether
        one shows (a UI test shows one with no expiry), so it is always asked."""
        active = bool(self.toast_until or self.toast_message)
        self.toast_until = 0.0
        self.toast_message = ""
        renderer = getattr(self, "renderer", None)
        if renderer is None:
            return active
        paint = redraw and getattr(self, "print_state", None) != PrintState.DESTROYED
        return renderer.hide_toast(paint=paint) or active

    def _toast(self, message):
        # The screen shows the new toast in place of the old one.
        self.toast_until = self.reactor.monotonic() + 2.0
        self.toast_message = str(message)
        self.renderer.toast(self.toast_message)

    def _show_message(self, message, return_page, actions=None, title=None, *, tone="info", min_height=None):
        recovery = self._classify_error(message)
        if recovery is not None:
            self._show_error(message, "runtime", recovery)
            return
        return self._show_dialog(ScreenDialog.MESSAGE, page=return_page, content={
            "message": str(message),
            "title": None if title is None else str(title),
            "tone": tone,
            "min_height": min_height,
            "actions": tuple(actions) if actions is not None
                       else ((dialog_ui.OK, "OK", "enabled"),),
        })

    def _show_print_result(self, message, title):
        dialog = self._show_message(message, ScreenPage.IDLE_HOME, title=title)
        if dialog is not None:
            dialog.content["print_result"] = True
        return dialog

    def _message_page(self, content):
        message, actions = content["message"], content["actions"]
        save_mesh = any(
            action == dialog_ui.SAVE_MESH
            for action, _label, _state in actions)
        title = (content["title"] or
                 ("Save bed mesh?" if save_mesh else "Message"))
        height = content.get("min_height") or (220 if message else 194)
        return dialog_ui.dialog_page(
            title, (message,) if message else (), actions,
            width=620 if message else 480, height=height, tone=content.get("tone", "info"))

    @staticmethod
    def _classify_error(message, category=""):
        text = str(message).upper()
        category = str(category).lower()
        # Klipper's state message is authoritative when it names the recovery
        # command. In particular, an MCU failure can be exposed with the
        # generic "error" category while still requiring FIRMWARE_RESTART.
        if "FIRMWARE_RESTART" in text or category == "shutdown":
            return "firmware_restart"
        if category == "error":
            return "restart"
        return None

    def _show_error(self, message, category="", recovery=None, *, terminal=False):
        # A shutdown/disconnect screen is frozen after its complete frame has
        # reached Typer.  A late exception from the interrupted operation may
        # report the same error again.  Calling begin_page() while output is
        # frozen would advance the renderer generation without replacing the
        # visible hitboxes, making the recovery button permanently stale.
        final = self._find_dialog(ScreenDialog.ERROR)
        if not terminal and final is not None and final.content["terminal"]:
            logging.info(
                "[feather_screen] late error ignored under the final error screen")
            return
        message, category = str(message), str(category or "")
        self._show_dialog(ScreenDialog.ERROR, content={
            "message": message, "category": category,
            "recovery": recovery if recovery is not None else self._classify_error(message, category),
            "terminal": terminal,
        })

    def _error_page(self, content):
        message = " ".join(content["message"].split())
        lines = None
        dialog_width = 480
        if content["recovery"] == "firmware_restart":
            advice = "Check the printer, then restart the MCU."
            buttons = ((dialog_ui.FIRMWARE_RESTART,
                        "FIRMWARE RESTART", "danger"),)
            title = "MCU RESTART REQUIRED"
            if content.get("category") == "shutdown":
                reason = content["message"].splitlines()[0].strip()
                weight = re.fullmatch(
                    r"Shutdown due to sensor value exceeding the limit "
                    r"\(weightValue: (-?\d+(?:\.\d+)?)(?: g)?\)", reason)
                if weight is not None:
                    title = "BED PRESSURE LIMIT"
                    dialog_width = 700
                    variables = getattr(getattr(self, "params", None),
                                        "variables", {})
                    limit = variables.get("weight_check_max")
                    load = "Measured load: %s g" % weight.group(1)
                    if isinstance(limit, (int, float)):
                        load += "    Limit: %g g" % limit
                    lines = (
                        "The printer stopped to protect the bed.",
                        "Bed pressure exceeded the safety limit.",
                        load,
                        "Check for a nozzle collision or load-cell fault.",
                        "Restart firmware after correcting the cause.")
                elif reason == "Shutdown due to M112 command":
                    title = "EMERGENCY STOP"
                    message = ("An M112 emergency stop was requested. "
                               "The printer shut down immediately.")
                    advice = "Check the printer before restarting firmware."
                elif re.match(
                        r"^Shutdown due to webhooks request(?:[.]|$)",
                        reason):
                    title = "REMOTE SHUTDOWN"
                    message = ("A connected app or remote client requested "
                               "the printer to shut down.")
                    advice = ("Check why the request was sent, then restart "
                              "firmware.")
        elif content["recovery"] == "restart":
            advice = "Correct the issue, then restart Klipper."
            buttons = ((dialog_ui.RESTART, "RESTART", "danger"),)
            title = "KLIPPER ERROR"
        else:
            advice = "Waiting for Klipper to reconnect."
            buttons = ()
            title = "KLIPPER IS NOT READY"
        if lines is None:
            lines = (message, advice)
        return dialog_ui.dialog_page(
            title, lines, buttons, width=dialog_width, tone="danger")

    def _turn_dialog_page(self, action):
        instance = self._current_dialog_instance()
        # A frozen error screen still turns its pages: the thaw admits this one paint.
        frozen = self.renderer.output_frozen
        if frozen:
            self.renderer.thaw_output()
        try:
            self._ensure_screen_root().write_layer(instance, state_action_values(instance.node.state, action))
        finally:
            if frozen:
                self.renderer.freeze_output()

    def _handle_dialog_action(self, route):
        if route == DialogRoute.OK:
            self._close_dialog(ScreenDialog.MESSAGE)
        elif route == DialogRoute.RENDER_HOME:
            self._page_values_due = True
            self._close_dialog(ScreenDialog.RENDER_ERROR)
        elif route == DialogRoute.RESTART:
            self._restart_klipper("RESTART")
        elif route == DialogRoute.FIRMWARE_RESTART:
            self._restart_klipper("FIRMWARE_RESTART")
        elif route == DialogRoute.SAVE_MESH:
            self._require_idle()
            mesh_status = (self.bed_mesh.get_status(self.reactor.monotonic())
                           if getattr(self, "bed_mesh", None) is not None
                           else {})
            if mesh_status.get("profile_name") != "auto":
                raise RuntimeError("The auto bed mesh is no longer active")
            self._restart_klipper("SAVE_CONFIG")
        elif route == DialogRoute.EXCLUDE_MODELS:
            self._exclude_confirmed_models()
        elif route == DialogRoute.CANCEL_HELD_PRINT:
            self._close_dialog(ScreenDialog.MESSAGE)
            self._request_print_cancel(confirmed=True)
        elif route in (DialogRoute.RESET_WIFI_PASSWORD, DialogRoute.KEEP_WAITING_FOR_NETWORK,
                       DialogRoute.CANCEL_NETWORK):
            self._handle_network_action(route.value)
        elif route == DialogRoute.CANCEL_COLD_PULL:
            self._open_operation_cancel(self.page)
        elif route in (DialogRoute.SETUP_APPLY, DialogRoute.SETUP_FINISH, DialogRoute.SETUP_SKIP):
            self.feature_manager.get("setup").confirm_dialog(route)
        else:
            self.feature_manager.get("calibration").confirm_shaper_action(
                "save" if route == DialogRoute.SAVE_SHAPER else "leave")

    def _restart_klipper(self, command):
        if not self._begin_restart_ui():
            return
        self._run_script(command, show_notice=False)

    def _begin_restart_ui(self):
        if self.restart_pending:
            return False
        self.renderer.thaw_output()
        self._clear_dialogs()
        self.shutdown_active = False
        self.restart_pending = True
        self.startup_phase = 0
        if getattr(self, "timer", None) is not None:
            try:
                self.reactor.unregister_timer(self.timer)
            except Exception:
                pass
            self.timer = None
        self._start_pre_ready_ui(restarting=True)
        return True

    def _cancel_restart_ui(self):
        """Restore normal screen updates when a requested restart did not happen."""
        if not self.restart_pending:
            return False
        self.restart_pending = False
        self.startup_restarting = False
        self._stop_startup_animation()
        if self.timer is None:
            self.timer = self.reactor.register_timer(self._update, self.reactor.NOW)
        return True

    def _begin_system_shutdown(self):
        if getattr(self, "system_shutdown_active", False):
            return
        self.system_shutdown_active = True
        self.renderer.discard_pending_output()
        self.renderer.thaw_output()
        self._clear_dialogs()
        self._render_screen()
        self.renderer.freeze_output()
        logging.info("[feather_screen] Forge-X system shutdown started")

    def _update(self, eventtime):
        if self.print_state == PrintState.DESTROYED:
            # This is a direct reactor timer callback. Deactivation can yield
            # while components are being torn down, so a final timer dispatch
            # may observe DESTROYED before the timer is unregistered. Returning
            # None corrupts the reactor timer heap; park the callback instead.
            return self.reactor.NEVER
        try:
            self._release_boot_screen()
            waketime = self._update_cycle(eventtime)
        except Exception:
            failures = getattr(self, "_update_failures", 0) + 1
            self._update_failures = failures
            # A UI/status failure must never escape a reactor timer callback:
            # Klipper treats that as a host failure and shuts the printer down.
            # Avoid flooding the log for a persistent bad status value while
            # retaining periodic evidence that the UI still needs attention.
            if failures == 1 or failures % 60 == 0:
                page = getattr(getattr(self, "page", None), "name", "UNKNOWN")
                logging.exception(
                    "[feather_screen] periodic update failed page=%s "
                    "failures=%d", page, failures)
            return eventtime + REFRESH_TIME
        self._update_failures = 0
        return waketime

    def _update_cycle(self, eventtime):
        manager = getattr(self, "feature_manager", None)
        if ((manager is None or not manager.theme_update_blocked)
                and self.renderer.set_theme(
                    self._setting("feather_theme", "DEFAULT"))):
            logging.info("[feather_screen] color theme changed to %s",
                         self.renderer.theme_name)
            self._show_page(self.page)
        self._service_network(eventtime)
        self._update_eco_backlight(eventtime)
        stats = self.print_stats.get_status(eventtime)
        virtual_sd_active = self.virtual_sdcard.is_active()
        previous_state = self.print_state
        state = self._reconcile_print_state(eventtime, stats)
        if self.print_state != previous_state:
            # A transition may paint a whole page. Run the rest of the cycle
            # in a later reactor dispatch, so motion timers due in between
            # (homing step replenishment) are not delayed by both halves.
            # The nested _update re-observes state under its error boundary.
            def continue_update(now):
                # Deactivation and restart remove the periodic timer.
                if getattr(self, "timer", None) is not None:
                    self._update(now)

            self.reactor.register_callback(continue_update)
            return eventtime + REFRESH_TIME
        self._sync_timelapse_wait_page()
        self._poll_usb_storage(eventtime)
        self._release_stale_file_entries()
        self._update_operation_context(eventtime)
        self._present_pending_recovery_prompt()
        if getattr(self, "_setup_startup_pending", False):
            self._setup_startup_pending = False
            if (self.page == ScreenPage.IDLE_HOME and not self._safety_print_active(eventtime)
                    and not self._operation_context_status(eventtime).get("contexts")
                    and self._current_dialog() is None):
                # Leave this boot to Resurrection even before its prompt arrives.
                recovery = getattr(self, "resurrection", None)
                if recovery is None or not recovery.get_status(eventtime).get("available"):
                    self.feature_manager.get("setup").startup()
        if manager is not None:
            manager.update(eventtime)
        # Recovery can be cleared from a web client without leaving Home.
        update_notification = getattr(self, "update_notification", None)
        if update_notification is not None and self.page == ScreenPage.IDLE_HOME:
            update_notification.maybe_present()
        self._refresh_quick_actions(eventtime)
        emergency_refreshed = self._refresh_emergency_stop(eventtime)
        self._reconcile_pending_action(eventtime, state, virtual_sd_active)
        prompt = self._find_dialog(ScreenDialog.ACTION_PROMPT)
        if (prompt is not None and prompt_titles.has_temperature_status(prompt.content)
                and not emergency_refreshed):
            self._refresh_status_prompt(prompt)
        # The page's update, the status bar and the toast show in one frame:
        # one transaction of the screen (none of them runs G-code, so nothing
        # yields to the reactor while it is open).
        with self._ensure_screen_root().transaction():
            if manager is not None:
                manager.update_view(eventtime)

            # Keep polling printer state, but defer hidden page preparation.
            if self._current_dialog() is None:
                if self.page == ScreenPage.OPERATION_CANCEL:
                    if getattr(self, "cancel_mode", None) == "pending":
                        self._update_cancel_progress()
                elif self.page == ScreenPage.TIMELAPSE_WAIT:
                    self._update_timelapse_wait()
                elif self.busy_message is not None:
                    self.busy_phase = (self.busy_phase + 1) % state_ui.LOADER_STEPS
                    self._ensure_screen_root().paint()
                elif self._file_scan_shown():
                    self.file_scan_phase = (self.file_scan_phase + 1) % state_ui.LOADER_STEPS
                    self._ensure_screen_root().paint()
                elif self.page in (ScreenPage.PRINTING, ScreenPage.PAUSED):
                    self._update_print_progress(eventtime)
                elif self.page == ScreenPage.PRINT_PREVIEW:
                    self._update_print_model_preview(eventtime)
                elif self.page == ScreenPage.EXCLUDE_MODEL:
                    self._render_screen()
                elif self.page == ScreenPage.IDLE_HOME:
                    self._update_dashboard(eventtime)
                elif self.page == ScreenPage.CONTROL_MOVE:
                    self._update_move_status(eventtime)
                elif self.page == ScreenPage.CONTROL_HEAT:
                    self._update_heat_status(eventtime)
            if self.filament_sensor is not None:
                sensor = self.filament_sensor.get_status(eventtime)
                present = sensor.get("filament_detected")
                if (self._filament_present is True and present is False and
                        self.print_state == PrintState.PAUSED and
                        self.page not in (ScreenPage.FILAMENT_MATERIAL, ScreenPage.FILAMENT_ACTION)):
                    self._open_filament(True)
                self._filament_present = present

            self._refresh_status_bar(eventtime, state=state)
            if self.toast_until and eventtime >= self.toast_until:
                self._hide_toast()
        return eventtime + REFRESH_TIME

    def _refresh_status_bar(self, eventtime=None, *, state=None, style=None):
        if self.print_state in (PrintState.INACTIVE, PrintState.DESTROYED):
            return
        if eventtime is None:
            eventtime = self.reactor.monotonic()
        if state is None:
            state, _phase = self._observed_print_state(eventtime)
        if style is None:
            manager = getattr(self, "feature_manager", None)
            settings = manager.peek("settings") if manager is not None else None
            style = ((settings.status_bar_preview if settings is not None else None)
                     or self._setting("feather_status_bar", "METRICS"))
        extruder = self.extruder.get_status(eventtime)
        bed = self.heater_bed.get_status(eventtime)
        network = self.network_status.get("ip") or "Offline"
        sampler = getattr(self, "system_usage", None)
        cpu, memory = sampler.get_usage(eventtime) if sampler is not None else (None, None)
        self.renderer.footer(*footer_values(extruder, bed, cpu, memory, network, state, style))

    def _observed_print_state(self, eventtime, stats=None):
        if stats is None:
            stats = self.print_stats.get_status(eventtime)
        phase = (self._timelapse_phase() if stats["state"] in ("printing", "paused")
                 else TimelapsePhase.NONE)
        state = phase.print_state(stats["state"])
        if state == "standby" and self.virtual_sdcard.is_active():
            # do_resume queues work before work_handler calls note_start().
            state = "printing"
        return state, phase

    def _observed_print_lifecycle(self, eventtime, stats):
        state, phase = self._observed_print_state(eventtime, stats)
        if state == "printing":
            observed = (PrintState.PREPARING
                        if (stats["print_duration"] == 0
                            and not self._restored_print_active(eventtime))
                        else PrintState.PRINTING)
        elif state == "paused":
            observed = (PrintState.PREPARING
                        if phase == TimelapsePhase.HELD
                        else PrintState.PAUSED)
        elif state in ("complete", "cancelled", "error") and self.virtual_sdcard.is_active():
            observed = self.print_state
        else:
            # Terminal SD states are operationally idle once the file stops.
            observed = PrintState.IDLE
        return state, phase, observed

    def _reconcile_print_state(self, eventtime, stats=None):
        if stats is None:
            stats = self.print_stats.get_status(eventtime)
        state, _phase, new_state = self._observed_print_lifecycle(eventtime, stats)
        if new_state != self.print_state:
            self._change_print_state(new_state, state)
        return state

    def _reconcile_pending_action(self, eventtime, state, virtual_sd_active):
        if self.pending_action is not None:
            expected = {"print.pause": "paused", "print.resume": "printing",
                        "print.cancel.confirm": "cancelled"}.get(self.pending_action)
            completed = state == expected
            if self.pending_action == "print.cancel.confirm":
                completed = (state in ("cancelled", "complete", "error", "standby")
                             and not virtual_sd_active)
            if completed:
                self.pending_action = None
                if getattr(self, "page", None) in (
                        ScreenPage.OPERATION_CANCEL, ScreenPage.TIMELAPSE_WAIT):
                    self.cancel_requested = False
                    self.cancel_waiting_for_heat = False
                    if self.page == ScreenPage.OPERATION_CANCEL:
                        self._reset_operation_cancel()
                    self._show_page(ScreenPage.IDLE_HOME)
                    self.print_state = PrintState.IDLE
                    self._show_print_result(
                        "", "Print cancelled" if state == "cancelled"
                        else "Print stopped")
                elif self.page in (ScreenPage.PRINTING, ScreenPage.PAUSED):
                    self._update_print_controls()
            elif (eventtime >= self.pending_until
                  and not self._blocking_operation_active()):
                if self.pending_action == "print.cancel.confirm":
                    # A long G28/mesh/prime operation is expected to finish at
                    # its next cooperative boundary. Keep the accepted request
                    # active instead of re-enabling the confirmation control.
                    self.pending_until = eventtime + 30.0
                elif self.page in (ScreenPage.PRINTING, ScreenPage.PAUSED):
                    self.pending_action = None
                    self._update_print_controls()

    def _poll_usb_storage(self, eventtime):
        monitor = getattr(self, "usb_storage", None)
        if monitor is None:
            return
        if self.print_state != PrintState.IDLE:
            monitor.pause()
            return
        monitor.resume(eventtime)
        if not monitor.tick(eventtime):
            return
        self._drop_file_entries()
        if (not monitor.available
                and getattr(self, "file_source", "internal") == "usb"):
            self.file_source = "internal"
            self.file_page = 0
            self.selected_file = None
            self.file_confirm_rebuild_mesh = False
            self.file_confirm_auto_mesh = False
            if (self.page == ScreenPage.FILE_CONFIRM or
                    (self.page == ScreenPage.PRINT_PREVIEW and self.model_preview["mode"] == "file")):
                self._show_message("USB drive removed", ScreenPage.FILE_BROWSER)
                return
        if self.page == ScreenPage.FILE_BROWSER:
            self._render_file_browser()

    def _restored_print_active(self, eventtime):
        resurrection = getattr(self, "resurrection", None)
        status = (resurrection.get_status(eventtime)
                  if resurrection is not None else {})
        return bool(status.get("restored"))

    def _change_print_state(self, new_state, stats_state):
        old_state = self.print_state
        self.print_state = new_state
        self.state_time = self.reactor.monotonic()
        if (new_state in (PrintState.PREPARING, PrintState.PRINTING)
                and old_state not in (
                    PrintState.PREPARING, PrintState.PRINTING,
                    PrintState.PAUSED)):
            self._record_current_print()
        if (old_state == PrintState.IDLE
                and new_state in (PrintState.PREPARING, PrintState.PRINTING,
                                  PrintState.PAUSED)):
            root = getattr(self, "_screen_root", None)
            if root is not None:
                for dialog in tuple(root.layers):
                    if (dialog.kind == ScreenDialog.MESSAGE
                            and dialog.content.get("print_result")):
                        self._close_dialog(dialog)
            # Retire the previous file before any observer can show the new
            # print and schedule its preview, even for the same path.
            self._cancel_gcode_preview()
            self.cancel_requested = False
            self._estimated_layer = None
            self._progress_floor = 0.0
            self._progress_source = None
            restored = self._restored_print_active(self.state_time)
            self._progress_start = (0.0, 0.0) if restored else None
            self._m73_active = False

        self._notify_features(
            "on_print_state_changed", old_state, new_state, stats_state)
        update_notification = getattr(self, "update_notification", None)
        if update_notification is not None:
            update_notification.on_print_state_changed(
                old_state, new_state, stats_state)
        if (new_state in (PrintState.PREPARING, PrintState.PRINTING,
                          PrintState.PAUSED)
                and getattr(self, "network_operation", None) is not None):
            # A print starting mid-attempt cancels it, but the rollback is the
            # daemon's: it owns the candidate netblock and the incumbent. The
            # subscription itself stays up so the home page keeps rendering the
            # link while printing.
            self._cancel_network_operation()
        if self.debug:
            logging.info("[feather_screen] %s -> %s", old_state.name, new_state.name)
        if (new_state in ACTIVE_PRINT_STATES
                and self._timelapse_phase() == TimelapsePhase.WAITING
                and self.page not in (ScreenPage.TIMELAPSE_WAIT,
                                      ScreenPage.OPERATION_CANCEL)):
            self._show_page(ScreenPage.TIMELAPSE_WAIT)
        elif (old_state in ACTIVE_PRINT_STATES and new_state in ACTIVE_PRINT_STATES
              and self.page == ScreenPage.CONTROL_HEAT):
            pass
        elif new_state in (PrintState.PREPARING, PrintState.PRINTING):
            if (self.page not in (
                    ScreenPage.PRINTING, ScreenPage.TIMELAPSE_WAIT,
                    ScreenPage.PRINT_PREVIEW,
                    ScreenPage.EXCLUDE_MODEL,
                    ScreenPage.LIVE_Z_OFFSET,
                    ScreenPage.OPERATION_CANCEL)
                    and not (self.page == ScreenPage.IDLE_HOME
                             and getattr(
                                 self, "home_during_print", False))):
                self._show_page(ScreenPage.PRINTING)
        elif new_state == PrintState.PAUSED:
            if self.page not in (
                    ScreenPage.FILAMENT_MATERIAL,
                    ScreenPage.FILAMENT_ACTION, ScreenPage.LIVE_Z_OFFSET,
                    ScreenPage.OPERATION_CANCEL,
                    ScreenPage.TIMELAPSE_WAIT, ScreenPage.PRINT_PREVIEW,
                    ScreenPage.EXCLUDE_MODEL) and not (
                        self.page == ScreenPage.IDLE_HOME
                        and getattr(self, "home_during_print", False)):
                self._show_page(ScreenPage.PAUSED)
        elif new_state == PrintState.IDLE:
            if getattr(self, "page", None) in (ScreenPage.PRINT_PREVIEW, ScreenPage.EXCLUDE_MODEL):
                self._show_page(ScreenPage.IDLE_HOME)
            self._filament_request_token = getattr(
                self, "_filament_request_token", 0) + 1
            if old_state in (PrintState.PREPARING, PrintState.PRINTING,
                             PrintState.PAUSED, PrintState.FINISHED):
                cancelled = stats_state == "cancelled"
                if cancelled:
                    macro = getattr(self, "cancel_print_macro", None)
                    variables = getattr(macro, "variables", {})
                    reason = str(
                        variables.get("cancel_reason") or ""
                    ).replace("\n", " ").strip()
                    title = "Print cancelled"
                    message = "Reason: %s" % reason if reason else ""
                else:
                    title = {
                        "complete": "Print finished",
                        "error": "Print failed",
                    }.get(stats_state, "Print stopped")
                    message = ""
                self.cancel_requested = False
                self.cancel_waiting_for_heat = False
                if getattr(self, "page", None) in (
                        ScreenPage.OPERATION_CANCEL, ScreenPage.TIMELAPSE_WAIT):
                    if self.page == ScreenPage.OPERATION_CANCEL:
                        self._reset_operation_cancel()
                    self._show_page(ScreenPage.IDLE_HOME)
                self.home_during_print = False
                self._m73_start_expiry = float(getattr(
                    getattr(self, "display_status", None),
                    "expire_progress", 0.0) or 0.0)
                self._m73_active = False
                start = getattr(
                    getattr(self, "start_print_macro", None),
                    "variables", {})
                mesh_status = (self.bed_mesh.get_status(self.state_time)
                               if getattr(self, "bed_mesh", None) is not None
                               else {})
                offer_mesh_save = (
                    stats_state == "complete"
                    and start.get("zmesh_generated") == "auto"
                    and mesh_status.get("profile_name") == "auto"
                    and not self._setting("print_leveling", 0))
                if offer_mesh_save:
                    self._show_message(
                        "THE NEW AUTO BED MESH IS ACTIVE FOR THIS SESSION. "
                        "SAVE IT TO PRINTER.CFG? KLIPPER WILL RESTART.",
                        ScreenPage.IDLE_HOME,
                        actions=((dialog_ui.SAVE_MESH, "SAVE & RESTART", "enabled"),
                                 (dialog_ui.OK, "LATER", "enabled")))
                else:
                    self._show_print_result(message, title)
            elif old_state == PrintState.INACTIVE:
                self._show_page(ScreenPage.IDLE_HOME)

    def _require_idle(self):
        if self._safety_print_active(self.reactor.monotonic()):
            raise RuntimeError("This action is available only while idle")

    def _get_time_estimation_str(self, eventtime):
        duration, remaining = self._print_time_values(eventtime)
        if self.print_state == PrintState.PRINTING:
            return "%s / %s" % (self._duration(duration),
                                 self._duration(remaining))
        return "~ %s" % self._duration(remaining, 2)

    @staticmethod
    def _clock_duration(value):
        if value is None:
            return "--:--:--"
        seconds = max(0, int(round(value)))
        days, seconds = divmod(seconds, 86400)
        hours, seconds = divmod(seconds, 3600)
        minutes, seconds = divmod(seconds, 60)
        clock = "%02d:%02d:%02d" % (hours, minutes, seconds)
        return "%dd %s" % (days, clock) if days else clock

    @staticmethod
    def _duration(value, digits=1):
        if value is None:
            return "???"
        value = round(value)
        result = []
        for unit, divider in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
            if value >= divider:
                result.append("%d%s" % (value // divider, unit))
                value %= divider
        return " ".join(result[:digits]) if result else "0s"

    @staticmethod
    def _read_text(path):
        try:
            with open(path, "r") as stream:
                return stream.readline().strip()
        except OSError:
            return None

    @staticmethod
    def _format_size(size):
        if size >= 1024 * 1024:
            return "%.1f MiB" % (size / (1024.0 * 1024.0))
        if size >= 1024:
            return "%.1f KiB" % (size / 1024.0)
        return "%d bytes" % size


def load_config(config):
    return FeatherScreen(config)
