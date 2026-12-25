## Temporary, nonphysical Quick Actions fixture for the printer UI regression.
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license

from feather.quick.actions import QuickCommand as Key, action
from feather.quick.config import DEFAULT_ACTIONS, parse_actions
from feather.quick.controller import QUICK_ON_HOME, QUICK_ON_PRINT
from ff5m_ui.screen import ScreenDialog, ScreenPage


COMMAND = "_FEATHER_UI_QUICK_FIXTURE"
FLAG = "_FEATHER_UI_QUICK_FLAG"
CONFIG = '''toggle "FIXTURE LIGHT"
state: { 1 if "_FEATHER_UI_QUICK_FLAG" in printer.gcode.commands else 0 }
on: _FEATHER_UI_QUICK_FIXTURE ON=1
off: _FEATHER_UI_QUICK_FIXTURE ON=0
end
menu "FIXTURE MENU"
menu "FIXTURE NESTED"
row
command "FIXTURE COMMAND": _FEATHER_UI_QUICK_FIXTURE COUNT={ 2 + 3 }
command "SET FLAG: { 'ON' if '_FEATHER_UI_QUICK_FLAG' in printer.gcode.commands else 'OFF' }"
  keep_open: yes
  gcode: _FEATHER_UI_QUICK_FIXTURE ON=1
end
end
separator
wrap
label "FLAG": { 'ON' if '_FEATHER_UI_QUICK_FLAG' in printer.gcode.commands else 'OFF' }
label "MISSING": { printer['_feather_ui_missing'].value }
end
end
end
label "FLAG": { 'ON' if '_FEATHER_UI_QUICK_FLAG' in printer.gcode.commands else 'OFF' }
label "BED": { '%.1f' | format(printer.heater_bed.temperature) } C'''


class QuickFixture:
    def __init__(self, scenarios):
        self.scenarios = scenarios
        self.original = None
        self.restore_layout = None
        self.count = None
        self.enabled = False
        self.dispatcher_release = None
        self.dispatcher_held = False

    @property
    def host(self):
        return self.scenarios.host

    def enable_layouts(self):
        # Override only this renderer's read of these two settings, never mod_params.
        if self.restore_layout is not None:
            return
        host = self.host
        original = vars(host).get("_setting")
        active_setting = host._setting
        host._setting = lambda name, default: (
            True if name in (QUICK_ON_HOME, QUICK_ON_PRINT) else active_setting(name, default))

        def restore():
            if original is None:
                del host._setting
            else:
                host._setting = original

        self.restore_layout = restore

    def restore_layouts(self):
        if self.restore_layout is not None:
            self.restore_layout()
            self.restore_layout = None
            self.host._quick_settings_changed()

    def _invoke(self, gcmd):
        if gcmd.get("ON", None) is not None:
            enabled = bool(gcmd.get_int("ON", minval=0, maxval=1))
            if enabled != self.enabled:
                self.host.gcode.register_command(FLAG, (lambda _gcmd: None) if enabled else None)
                self.enabled = enabled
        else:
            self.count = gcmd.get_int("COUNT")

    def begin(self):
        host = self.host
        now = host.reactor.monotonic()
        registered = host.gcode.get_status(now)["commands"]
        if COMMAND in registered or FLAG in registered or self.original is not None:
            raise RuntimeError("Quick UI test command name already in use")
        if not host._quick_power_allowed(now):
            raise RuntimeError("Quick UI test requires an idle printer")
        macro = host.printer.lookup_object("gcode_macro")
        fixture = parse_actions(DEFAULT_ACTIONS, CONFIG, macro.env)
        host.gcode.register_command(COMMAND, self._invoke)
        self.original = host.quick_actions
        host.quick_actions = fixture
        self.count = None

    def restore(self):
        self.restore_layouts()
        self.restore_commands()
        self.release_dispatcher()

    def restore_commands(self):
        if self.original is None:
            return
        self.host.quick_actions = self.original
        self.original = None
        if self.enabled:
            self.host.gcode.register_command(FLAG, None)
            self.enabled = False
        self.host.gcode.register_command(COMMAND, None)

    def verify_stock(self):
        shown = self.host.renderer.shown_actions()
        if self.host._current_dialog() != ScreenDialog.QUICK_ACTIONS:
            raise RuntimeError("Quick did not open over the current screen")
        if (self.host.quick_printer_model != "Adventurer5MPro"
                and action(Key.AIR).wire_id in shown):
            raise RuntimeError("Pro circulation exposed on a non-Pro screen")
        if action(Key.RUN_POWER, "SHUTDOWN").wire_id in shown or action(Key.RUN_POWER, "REBOOT").wire_id in shown:
            raise RuntimeError("Power command exposed without confirmation")
        now = self.host.reactor.monotonic()
        if (not self.host._quick_power_allowed(now)
                and action(Key.POWER).wire_id in shown):
            raise RuntimeError("Power exposed when the printer is not eligible")
        if action(Key.CLOSE).wire_id not in shown:
            raise RuntimeError("Quick has no CLOSE button")

    def verify_toggle(self, enabled):
        button = self.scenarios.shown_buttons().get(action(Key.TOGGLE, (3,)).wire_id)
        expected = "FIXTURE LIGHT: " + ("ON" if enabled else "OFF")
        if self.enabled != enabled or button is None or button["label"] != expected:
            raise RuntimeError("Quick test did not observe the expected fixture state: %s" % expected)
        self.verify_label("FLAG: " + ("ON" if enabled else "OFF"), (5,))

    def verify_label(self, expected, path):
        dialog = self.host._current_dialog_instance()
        if not any(command is None and label == expected for command, label, _ in dialog.content["items"]):
            raise RuntimeError("Quick did not display the read-only label: %s" % expected)
        if action(Key.MACRO, path).wire_id in self.host.renderer.shown_actions():
            raise RuntimeError("Quick label exposed a command action")

    def verify_bed(self):
        host = self.host
        now = host.reactor.monotonic()
        dialog = host._current_dialog_instance()
        label = next((label for command, label, _ in dialog.content["items"]
                      if command is None and label.startswith("BED: ")), "")
        try:
            value = float(label[5:-2])
        except ValueError:
            # Report a failed template read in the regression rather than
            # silently accepting the normal unavailable-value placeholder.
            entry = host.quick_actions[6]
            rendered = entry.label_template.render(printer=host._quick_status(now))
            raise RuntimeError("Quick bed label is unavailable: %s (rendered %s)" % (label, rendered))
        expected = host.heater_bed.get_status(now)["temperature"]
        if abs(value - expected) > 1:
            raise RuntimeError("Quick bed label differs from the measured temperature")

    def verify_command(self):
        if self.count != 5:
            raise RuntimeError("Quick did not dispatch the evaluated fixture argument")

    def verify_kept_open(self):
        button = self.scenarios.shown_buttons().get(action(Key.MACRO, (4, 0, 1)).wire_id)
        if (not self.enabled or self.host._current_dialog() != ScreenDialog.QUICK_ACTIONS
                or button is None or button["label"] != "SET FLAG: ON"):
            raise RuntimeError("Quick did not keep the menu open and update the fixture label")
        self.verify_label("FLAG: ON", (4, 0, 3))
        self.verify_label("MISSING: ?", (4, 0, 4))

    def verify_unchanged_refresh(self):
        dialog = self.host._current_dialog_instance()
        self.host._refresh_quick_actions(self.host.reactor.monotonic())
        if self.host._current_dialog_instance() is not dialog:
            raise RuntimeError("Quick repainted an unchanged metric")

    def verify_external_refresh(self):
        dialog = self.host._current_dialog_instance()
        self.host._refresh_quick_actions(self.host.reactor.monotonic())
        self.verify_label("FLAG: OFF", (4, 0, 3))
        if self.host._current_dialog_instance() is dialog:
            raise RuntimeError("Quick did not repaint a changed metric")

    def hold_dispatcher(self):
        reactor = self.host.reactor
        release = self.dispatcher_release = reactor.completion()

        def hold(eventtime):
            with self.host.gcode.get_mutex():
                self.dispatcher_held = True
                try:
                    release.wait(eventtime + 15.0)
                finally:
                    self.dispatcher_held = False

        reactor.register_callback(hold)

    def release_dispatcher(self):
        if self.dispatcher_release is not None:
            self.dispatcher_release.complete(True)
            self.dispatcher_release = None

    def verify_pending(self):
        wire = action(Key.TOGGLE, (3,)).wire_id
        if not self.dispatcher_held or self.enabled or wire in self.host.renderer.shown_actions():
            raise RuntimeError("Quick toggle was not held disabled by the G-code dispatcher")
        # A stale second action must also be rejected by the controller.
        self.host._handle_quick_action(action(Key.TOGGLE, (3,)))

    def verify_queued_notice(self):
        self.verify_pending()
        if self.host.toast_message != "PRINTER BUSY. ACTION QUEUED UNTIL COMMANDS FINISH":
            raise RuntimeError("Quick did not acknowledge the queued command")

    def pending_label_visible(self):
        dialog = self.host._current_dialog_instance()
        return (dialog is not None and dialog.kind == ScreenDialog.QUICK_ACTIONS
                and any(label == ("FIXTURE LIGHT", "PENDING") for _, label, _ in dialog.content["items"]))

    def pending_steps(self, steps):
        add_call, add_tap = self.scenarios._add_call, self.scenarios._add_tap
        add_wait, capture = self.scenarios._add_wait, self.scenarios._add_capture
        home, dialog = ScreenPage.IDLE_HOME, ScreenDialog.QUICK_ACTIONS
        toggle = action(Key.TOGGLE, (3,)).wire_id
        close = action(Key.CLOSE).wire_id
        add_call(steps, "quick-test-pending-fixture", self.begin)
        add_tap(steps, "nav.quick", dialog, label="quick-test-pending-open")
        add_call(steps, "quick-test-hold-dispatcher", self.hold_dispatcher)
        add_wait(steps, "quick-test-dispatcher-held", lambda: self.dispatcher_held, 5)
        add_tap(steps, toggle, dialog, label="quick-test-queue-toggle")
        add_call(steps, "quick-test-queued-notice", self.verify_queued_notice)
        add_wait(steps, "quick-test-pending-label", self.pending_label_visible, 2, interval=0.1)
        capture(steps, "ui-quick-actions-pending")
        add_tap(steps, close, home, label="quick-test-close-while-queued")
        add_tap(steps, "nav.quick", dialog, label="quick-test-reopen-while-queued")
        add_call(steps, "quick-test-still-pending", self.verify_pending)
        add_call(steps, "quick-test-release-dispatcher", self.release_dispatcher)
        add_wait(steps, "quick-test-toggle-completed", lambda:
                 self.enabled and toggle in self.host.renderer.shown_actions(), 5)
        add_call(steps, "quick-test-queued-observed-on", lambda: self.verify_toggle(True))
        capture(steps, "ui-quick-actions-completed")
        add_tap(steps, toggle, dialog, label="quick-test-pending-restore-toggle")
        add_call(steps, "quick-test-pending-observed-off", lambda: self.verify_toggle(False))
        add_tap(steps, close, home, label="quick-test-pending-close")
        add_call(steps, "quick-test-pending-restore-commands", self.restore_commands)

    def steps(self, steps):
        add_call, add_tap = self.scenarios._add_call, self.scenarios._add_tap
        home, dialog = ScreenPage.IDLE_HOME, ScreenDialog.QUICK_ACTIONS
        def tap(key, label, value=None, page=dialog):
            add_tap(steps, action(key, value).wire_id, page, label="quick-test-" + label)
        add_call(steps, "quick-test-fixture", self.begin)
        add_tap(steps, "nav.quick", dialog, label="quick-test-open")
        add_call(steps, "quick-test-stock-safety", self.verify_stock)
        add_call(steps, "quick-test-initial-off", lambda: self.verify_toggle(False))
        add_call(steps, "quick-test-bed-value", self.verify_bed)
        self.scenarios._add_capture(steps, "ui-quick-labels-off")
        tap(Key.TOGGLE, "toggle-on", (3,))
        add_call(steps, "quick-test-observed-on", lambda: self.verify_toggle(True))
        self.scenarios._add_capture(steps, "ui-quick-labels-on")
        tap(Key.TOGGLE, "toggle-off", (3,))
        add_call(steps, "quick-test-observed-off", lambda: self.verify_toggle(False))
        tap(Key.SUBMENU, "menu", (4,))
        tap(Key.SUBMENU, "nested", (4, 0))
        tap(Key.SUBMENU, "back-to-parent", (4,))
        tap(Key.MENU, "back-to-quick")
        tap(Key.SUBMENU, "reopen-menu", (4,))
        tap(Key.SUBMENU, "reopen-nested", (4, 0))
        add_call(steps, "quick-test-nested-off", lambda: self.verify_label("FLAG: OFF", (4, 0, 3)), delay=1.0)
        add_call(steps, "quick-test-unchanged-refresh", self.verify_unchanged_refresh)
        self.scenarios._add_capture(steps, "ui-quick-labels-nested-off")
        tap(Key.MACRO, "keep-open-command", (4, 0, 1))
        add_call(steps, "quick-test-live-label", self.verify_kept_open)
        self.scenarios._add_capture(steps, "ui-quick-labels-nested-on")
        add_call(steps, "quick-test-external-flag", lambda: self.host.gcode.run_script_from_command(COMMAND + " ON=0"),
                 delay=1.0)
        add_call(steps, "quick-test-periodic-refresh", self.verify_external_refresh)
        tap(Key.MACRO, "command", (4, 0, 0), page=home)
        add_call(steps, "quick-test-command-result", self.verify_command)
        add_call(steps, "quick-test-restore-commands", self.restore_commands)


    def print_steps(self, steps):
        add_call, add_tap = self.scenarios._add_call, self.scenarios._add_tap

        def show_print():
            operation = self.scenarios._operation_context_snapshot({"path": ("print",)}, "PRINTING")
            self.scenarios._render_operation_print(operation, "printing", "PRINTING")

        add_call(steps, "quick-test-print-fixture", self.begin)
        add_call(steps, "quick-test-show-print", show_print)
        add_tap(steps, "nav.quick", ScreenDialog.QUICK_ACTIONS, label="quick-test-print-open")
        add_call(steps, "quick-test-print-safety", self.verify_stock)
        add_call(steps, "quick-test-print-label", lambda: self.verify_label("FLAG: OFF", (5,)))
        add_call(steps, "quick-test-print-bed-value", self.verify_bed)
        self.scenarios._add_capture(steps, "ui-quick-actions-print")
        add_tap(steps, action(Key.CLOSE).wire_id, ScreenPage.PRINTING, label="quick-test-print-close")
        add_tap(steps, "nav.home", ScreenPage.IDLE_HOME, label="quick-test-print-return-home")
        add_call(steps, "quick-test-print-restore-commands", self.restore_commands)
        add_call(steps, "quick-test-restore-layouts", self.restore_layouts)
