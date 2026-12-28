## Quick Actions using Feather's Home and Print, modal lifecycle, and G-code dispatcher.
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license

import logging
from itertools import islice

from ff5m_ui.home.actions import QUICK
from ff5m_ui.print_state import PrintState
from ff5m_ui.screen import ScreenDialog, ScreenPage
from timelapse_state import TimelapsePhase
from ui.lazy import LazyModule
from .actions import QuickCommand as Key, action
from .config import MAX_ACTIONS, MAX_SHORTCUTS, PICKER_PAGE_SIZE, load_actions, render_command, render_label
from .hardware import circulation_state, light_state, stock_model
from .templates import QuickStatus, read_state, release_quick_status


quick_ui = LazyModule("feather.quick.page")
AIR_COMMANDS = {"OFF": "AIR_CIRCULATION_STOP", "INTERNAL": "AIR_CIRCULATION_INTERNAL",
                "EXTERNAL": "AIR_CIRCULATION_EXTERNAL"}
PENDING_DELAY = 0.5
PICKER_POLL_INTERVAL = 1.0
QUEUED_NOTICE = "PRINTER BUSY. ACTION QUEUED UNTIL COMMANDS FINISH"


QUICK_ON_HOME = "feather_quick_on_home"
QUICK_ON_PRINT = "feather_quick_on_print"
QUICK_SETTINGS = {ScreenPage.IDLE_HOME: QUICK_ON_HOME,
                  ScreenPage.PRINTING: QUICK_ON_PRINT, ScreenPage.PAUSED: QUICK_ON_PRINT}


def _button(key, label, payload=None, state="enabled"):
    return action(key, payload), label, state


def _command_text(source, template, status, **arguments):
    text = render_command(source, template, status, **arguments)
    # Dispatch may yield to another reactor pass. Keep the rendered command,
    # not references to an old provider inventory on the caller's stack.
    release_quick_status(status)
    return text


class QuickActionsPagesMixin:
    _quick_menu_plan = None
    _quick_layout = None

    def _init_quick_actions(self, config):
        macro = self.printer.lookup_object("gcode_macro", None)
        self.quick_actions = load_actions(config, getattr(macro, "env", None))
        self.quick_printer_model = stock_model()
        self.quick_pending = {}

    def _quick_enabled(self, page):
        setting = QUICK_SETTINGS.get(page)
        return setting is not None and bool(self._setting(setting, True))

    def _quick_layout_state(self):
        return QUICK_SETTINGS[self.page], self._quick_enabled(self.page)

    def _quick_prepare_layout(self):
        # A toast or another paint may select a new layout before the
        # pending settings notification reaches us. Populate that layout
        # once, even without an explicit values refresh.
        if self._quick_layout is not None and self._quick_layout_state() != self._quick_layout:
            self._page_values_due = True

    def _quick_settings_changed(self):
        # A change in Settings can precede the very first print.
        if self.page not in (ScreenPage.PRINTING, ScreenPage.PAUSED):
            self._prepare_print_layout()
        # The event carries no changed key. Repaint only the active surface.
        root = getattr(self, "_screen_root", None)
        if self.page not in QUICK_SETTINGS or root is None or self.renderer.output_frozen:
            return
        layout = self._quick_layout_state()
        retired = not layout[1] and bool(root.layers) and self._retire_quick_actions(paint=False)
        if retired or (self._quick_layout is not None
                       and self._quick_layout[0] == layout[0]
                       and self._quick_layout != layout):
            self._paint_page_values()

    def _quick_touch_during_command(self, wire):
        dialog = self._current_dialog()
        if dialog is None:
            return wire == QUICK.wire_id and self._quick_enabled(self.page)
        instance = self._current_dialog_instance()
        if dialog == ScreenDialog.NUMERIC_INPUT and "quick_path" in instance.content:
            return instance.resolve_action(wire) is not None
        if dialog != ScreenDialog.QUICK_ACTIONS:
            return False
        command = instance.resolve_action(wire)
        return command is not None and command.key in (
            Key.CLOSE, Key.PAGE, Key.MENU, Key.SUBMENU, Key.AIR, Key.POWER,
            Key.CONFIRM_POWER, Key.MACRO, Key.NUMBER, Key.TOGGLE, Key.LIGHT, Key.SET_AIR,
            Key.PICKER, Key.PICK)

    def _quick_page_changed(self, old, new):
        # Printing and paused are two states of the same visible surface.
        if QUICK_SETTINGS.get(old) != QUICK_SETTINGS.get(new):
            self._quick_layout = None
            if old in QUICK_SETTINGS:
                self._retire_quick_actions(paint=False)

    def _quick_status(self, eventtime):
        macro = self.printer.lookup_object("gcode_macro", None)
        if macro is None:
            return {}
        return QuickStatus(self.printer, eventtime)

    def _quick_commands(self, eventtime):
        return self.gcode.get_status(eventtime)["commands"]

    @staticmethod
    def _quick_registered(command, commands):
        return command.split(None, 1)[0].upper() in commands

    def _quick_power_allowed(self, eventtime):
        recovery = getattr(self, "resurrection", None)
        return (self.page == ScreenPage.IDLE_HOME
                and self.print_state == PrintState.IDLE
                and not self._safety_print_active(eventtime)
                and not self._operation_context_status(eventtime).get("contexts")
                and not self._blocking_operation_active()
                and not (recovery is not None and recovery.get_status(eventtime).get("available")))

    def _quick_air_hardware(self):
        # Base configurations can declare dummy fan/servo objects too.
        if self.quick_printer_model != "Adventurer5MPro":
            return None
        hardware = tuple(self.printer.lookup_object(name, None) for name in (
            "fan_generic internal_fan", "fan_generic external_fan", "servo my_servo"))
        return hardware if all(obj is not None for obj in hardware) else None

    def _quick_air_state(self, eventtime, hardware):
        configfile = self.printer.lookup_object("configfile", None)
        config = {} if configfile is None else configfile.get_status(eventtime).get("config", {})
        return circulation_state(*(obj.get_status(eventtime) for obj in hardware),
                                 config.get("servo my_servo", {}))

    def _quick_light_state(self, now):
        led = getattr(self, "chamber_light", None)
        return None if led is None else light_state(led.get_status(now))

    def _quick_print_scope(self, now):
        if self.print_state in (PrintState.INACTIVE, PrintState.DESTROYED):
            return None
        stats = self.print_stats.get_status(now)
        state, phase, observed = self._observed_print_lifecycle(now, stats)
        if (phase != TimelapsePhase.WAITING and state in ("printing", "paused")
                and observed in (PrintState.PRINTING, PrintState.PAUSED)):
            return "yes"
        # The safety check also rules out queued SD work and jobs still stopping.
        return None if self._safety_print_active(now) else "no"

    @staticmethod
    def _quick_visible(entry, scope, status, conditions):
        if entry.during_print not in ("always", scope):
            return False
        when = entry.condition
        if when is not None and when not in conditions:
            conditions[when] = read_state(when, status) is True
        return when is None or conditions[when]

    def _quick_entry(self, path, scope, status, conditions):
        entry = None
        entries = self.quick_actions
        for index in path:
            entry = entries[index]
            if not self._quick_visible(entry, scope, status, conditions):
                return None
            entries = entry.children
        return entry

    def _quick_pending_visible(self, key, now):
        started = self.quick_pending.get(key)
        return started is not None and now - started >= PENDING_DELAY

    def _quick_user_button(self, entry, path, status, commands, now):
        label = render_label(entry, status)
        if entry.kind == "MENU":
            return _button(Key.SUBMENU, label + " ›", path)
        waiting = path in self.quick_pending
        key = {"TOGGLE": Key.TOGGLE, "NUMBER": Key.NUMBER, "PICKER": Key.PICKER}.get(entry.kind, Key.MACRO)
        if entry.kind == "PICKER":
            label += " ›"
        if self._quick_pending_visible(path, now):
            return _button(key, (label, "PENDING"), path, "busy")
        available = self._quick_registered(entry.command, commands)
        if entry.kind == "TOGGLE":
            on = read_state(entry.state_template, status)
            label += ": " + ("UNKNOWN" if on is None else "ON" if on else "OFF")
            available = available and on is not None and self._quick_registered(entry.off_command, commands)
        if entry.enabled_if is not None and read_state(entry.enabled_if, status) is not True:
            available = False
            if entry.disabled_hint:
                label = (label, entry.disabled_hint)
        return _button(key, label, path, "busy" if waiting else "enabled" if available else "disabled")

    def _quick_content(self, mode, choice=None, *, eventtime=None, page=0, anchor=None, previous=None):
        now = self.reactor.monotonic() if eventtime is None else eventtime
        scope = self._quick_print_scope(now)
        if mode in ("power", "confirm") and not self._quick_power_allowed(now):
            # A job can start while a power dialog is visible.
            mode, choice = "menu", None
        commands = self._quick_commands(now)
        if mode == "picker":
            # A user opening/paging the picker has already sampled it, too.
            self._quick_picker_due = now + PICKER_POLL_INTERVAL
            return self._quick_picker_content(choice, now, scope, commands, page, previous)
        title, lines, tone = "QUICK ACTIONS", (), "info"
        footer = (_button(Key.CLOSE, "CLOSE"),)
        items = []
        layout = ()
        page_count = 1
        if mode in ("menu", "submenu"):
            path = choice if mode == "submenu" else ()
            status = (self._quick_status(now) if any(e.condition is not None for e in self.quick_actions)
                      else None)
            conditions = {}
            menu = self._quick_entry(path, scope, status, conditions)
            while path and menu is None:
                # A scope or package condition can invalidate this submenu and its parents.
                path = path[:-1]
                page, anchor = 0, None  # The discarded submenu owned the child index.
                menu = self._quick_entry(path, scope, status, conditions)
            mode, choice = ("submenu", path) if path else ("menu", None)
            source = menu.children if menu else self.quick_actions
            air = self._quick_air_hardware() if any(e.kind == "AIR" for e in source) else None
            entries = [(i, e) for i, e in enumerate(source)
                       if self._quick_visible(e, scope, status, conditions)
                       and (e.kind != "AIR" or air is not None)
                       and (e.kind != "POWER" or self._quick_power_allowed(now))]
            # Keep the original root grid / submenu list on existing short menus.
            # Only resolve live captions and toggles for the selected page.
            wide_grid = not menu and any(e.disabled_hint for _, e in entries) and quick_ui.needs_wide_grid(entries)
            if (wide_grid or len(entries) > (MAX_SHORTCUTS if menu else MAX_ACTIONS)
                    or any(e.layout or e.kind == "SEPARATOR" for _, e in entries)
                    or len(entries) >= 4 and any(
                        e.kind != "LABEL" and (e.disabled_hint or e.label_template is not None or not e.label.isascii())
                        for _, e in entries)):
                # Geometry depends on the visible declarations, not the live
                # captions. Keep one selected page, never a provider snapshot.
                key = (tuple(i for i, _ in entries), page, anchor, bool(menu), wide_grid,
                       quick_ui.get_font_metrics().cache_key)
                plan = self._quick_menu_plan
                if plan is None or plan[0] is not source or plan[1] != key:
                    selected = quick_ui.select_page(entries, page, submenu=bool(menu),
                                                    anchor=anchor, wide_grid=wide_grid)
                    self._quick_menu_plan = plan = (source, key, selected)
                entries, layout, page, page_count = plan[2]
            else:
                page = 0
            if status is None and ((menu and menu.label_template is not None)
                                   or any(e.kind == "TOGGLE" or e.label_template is not None or e.enabled_if is not None
                                          for _, e in entries)):
                status = self._quick_status(now)
            if menu:
                title = render_label(menu, status)
                back = _button(Key.SUBMENU, "BACK", path[:-1]) if len(path) > 1 else _button(Key.MENU, "BACK")
                footer = (back,)
            for i, entry in entries:
                if entry.kind == "LIGHT":
                    on = self._quick_light_state(now)
                    available = on is not None and "LED_ON" in commands and "LED_OFF" in commands
                    pending = Key.LIGHT in self.quick_pending
                    label = ("PENDING" if self._quick_pending_visible(Key.LIGHT, now) else
                             "--" if on is None else "ON" if on else "OFF")
                    items.append(_button(Key.LIGHT, "LIGHT: " + label,
                                           state="busy" if pending else "enabled" if available else "disabled"))
                elif entry.kind == "AIR":
                    available = all(cmd in commands for cmd in AIR_COMMANDS.values())
                    label = ("PENDING" if self._quick_pending_visible(Key.SET_AIR, now) else
                             self._quick_air_state(now, air))
                    items.append(_button(Key.AIR, "AIR: " + label + " ›",
                                         state="enabled" if available else "disabled"))
                elif entry.kind == "POWER":
                    items.append(_button(Key.POWER, "POWER ›"))
                elif entry.kind == "LABEL":
                    items.append((None, render_label(entry, status), None))
                else:
                    items.append(self._quick_user_button(entry, path + (i,), status, commands, now))
            if not items:
                lines = ("NO ACTIONS AVAILABLE",)
        elif mode == "air":
            title = "AIR CIRCULATION"
            hardware = self._quick_air_hardware()
            current = None if hardware is None else self._quick_air_state(now, hardware)
            pending = Key.SET_AIR in self.quick_pending
            for value, command in AIR_COMMANDS.items():
                items.append(_button(Key.SET_AIR, value, value,
                                       "busy" if pending else "enabled" if hardware is not None
                                       and command in commands else "disabled"))
            lines = ("ACTION PENDING" if self._quick_pending_visible(Key.SET_AIR, now) else
                     "CURRENT: " + (current or "UNAVAILABLE"),)
            footer = (_button(Key.MENU, "BACK"),)
        elif mode == "power":
            title = "POWER"
            for command in ("SHUTDOWN", "REBOOT"):
                items.append(_button(Key.CONFIRM_POWER, command, command,
                                       "warning" if command in commands else "disabled"))
            footer = (_button(Key.MENU, "BACK"),)
        elif mode == "confirm":
            title, tone = choice + " PRINTER?", "warning"
            lines = ("The printer will shut down." if choice == "SHUTDOWN" else "The printer will restart.",)
            footer = (_button(Key.POWER, "CANCEL"), _button(Key.RUN_POWER, choice, choice,
                      "danger" if choice in commands else "disabled"))
        else:
            raise ValueError("Unknown Quick Actions view")
        return {"mode": mode, "choice": choice, "title": title, "lines": lines, "tone": tone,
                "items": tuple(items), "footer": footer, "layout": layout,
                "page": page, "pages": page_count}

    def _quick_show(self, mode, choice=None, *, page=0, anchor=None):
        content = self._quick_content(mode, choice, page=page, anchor=anchor)
        self._show_dialog(ScreenDialog.QUICK_ACTIONS, content=content)

    def _quick_actions_page(self, content):
        return quick_ui.create_page(content)

    def _open_quick_actions(self):
        if self._quick_enabled(self.page) and self._current_dialog() is None:
            self._quick_show("menu")

    def _retire_quick_actions(self, *, paint=True):
        editor = self._find_dialog(ScreenDialog.NUMERIC_INPUT)
        dialog = (editor if editor is not None and "quick_path" in editor.content
                  else self._find_dialog(ScreenDialog.QUICK_ACTIONS))
        if dialog is None:
            return False
        visible = dialog in self._screen_root.visible_layers
        self._close_dialog(dialog, paint=paint)
        return visible

    def _refresh_quick_actions(self, eventtime=None):
        instance = self._current_dialog_instance()
        if instance is None:
            return
        if instance.kind == ScreenDialog.NUMERIC_INPUT and "quick_path" in instance.content:
            # Do not refresh the draft from telemetry. Only its eligibility can expire.
            now = self.reactor.monotonic() if eventtime is None else eventtime
            path = instance.content["quick_path"]
            if not self._quick_enabled(self.page):
                self._retire_quick_actions()
            elif self._quick_number_entry(path, now) is None:
                self._quick_leave_number(path)
                self._toast("ACTION NO LONGER AVAILABLE")
            return
        if instance.kind != ScreenDialog.QUICK_ACTIONS:
            return
        if not self._quick_enabled(self.page):
            self._retire_quick_actions()
            return
        previous = instance.content
        # Share the normal Quick label/value refresh. Even if the screen calls
        # back early (e.g. after a lifecycle transition), don't read/copy the
        # provider again. Explicit actions (no eventtime) and dispatch guards
        # are intentionally immediate; no second timer or status cache.
        if (previous["mode"] == "picker" and eventtime is not None
                and eventtime < self._quick_picker_due):
            return
        content = self._quick_content(previous["mode"], previous["choice"],
                                      eventtime=eventtime, page=previous["page"], previous=previous)
        # The periodic screen tick observes fresh values every second. Only a
        # changed display or action state needs a new dialog tree.
        if content != instance.content:
            self._show_dialog(ScreenDialog.QUICK_ACTIONS, content=content)

    def _quick_command_selection(self, entry, now, status=None):
        if entry.kind not in ("MACRO", "TOGGLE", "NUMBER", "PICKER"):
            return None
        source, template = entry.command, entry.on_template
        commands = self._quick_commands(now)
        toggled = entry.kind == "TOGGLE"
        if status is None and (toggled or template is not None or entry.enabled_if is not None):
            status = self._quick_status(now)
        if entry.enabled_if is not None and read_state(entry.enabled_if, status) is not True:
            return None
        if toggled:
            on = read_state(entry.state_template, status)
            if (on is None or not self._quick_registered(entry.command, commands)
                    or not self._quick_registered(entry.off_command, commands)):
                return None
            if on:
                source, template = entry.off_command, entry.off_template
        if not self._quick_registered(source, commands):
            return None
        # A macro may implement both directions. Its text alone does not identify the intent.
        return (source, on if toggled else None), template, status

    def _quick_execution_allowed(self, page):
        # The touch gate applies when the action is accepted. A queued command
        # rechecks the printer and workflow state, independent of later input locks.
        return (self._quick_enabled(page)
                and self.print_state not in (PrintState.INACTIVE, PrintState.DESTROYED)
                and not self.renderer.output_frozen
                and not self._blocking_operation_active()
                and (self._current_dialog() in (None, ScreenDialog.QUICK_ACTIONS)
                     or (self._current_dialog() == ScreenDialog.NUMERIC_INPUT
                         and "quick_path" in self._current_dialog_instance().content)))

    def _quick_complete_command(self, command, *, mutex_held=False):
        self._run_script(command, show_notice=False, mutex_held=mutex_held)
        if self.renderer.output_frozen:
            return
        dialog = self._current_dialog()
        if dialog == ScreenDialog.ACTION_PROMPT:
            # A notice from the queue or its previous command must not cover the prompt.
            if self.toast_message in (QUEUED_NOTICE, "ACTION COMPLETE"):
                self._hide_toast()
        elif dialog in (None, ScreenDialog.QUICK_ACTIONS):
            self._toast("ACTION COMPLETE")

    def _quick_queued_command(self, mutex, page, pending_key, command, available):
        try:
            # Join Klipper's existing FIFO, then recheck scope and toggle state
            # while we own the dispatcher. Do not retry an obsolete intent.
            with mutex:
                if not self._quick_execution_allowed(page):
                    return
                if not available(self.reactor.monotonic()):
                    # A different Quick editor may now own the confirmation target.
                    if self._current_dialog() != ScreenDialog.NUMERIC_INPUT:
                        self._toast("ACTION NO LONGER AVAILABLE")
                else:
                    self._quick_complete_command(command, mutex_held=True)
        except Exception as exc:
            logging.exception("[feather_screen] queued Quick Action failed")
            self._show_message(str(exc), self.page)
        finally:
            self.quick_pending.pop(pending_key, None)
            self._refresh_quick_actions()

    def _quick_run_command(self, pending_key, command, available, *, close=False):
        if pending_key in self.quick_pending:
            return
        mutex = self.gcode.get_mutex()
        page = self.page
        queued = False
        started = self.reactor.monotonic()
        self.quick_pending[pending_key] = started

        def show_pending(_eventtime):
            if self.quick_pending.get(pending_key) == started:
                try:
                    self._refresh_quick_actions()
                except Exception:
                    logging.exception("[feather_screen] Quick pending indicator refresh failed")

        try:
            if mutex.test():
                # Waiting in a separate reactor callback leaves the screen's
                # touch/update loop free to paint and accept other actions.
                queued = bool(self.reactor.register_callback(
                    lambda _now: self._quick_queued_command(mutex, page, pending_key, command, available)))
                if not queued:
                    raise RuntimeError("Unable to queue Quick Action")
            if close:
                self._retire_quick_actions()
            if queued:
                self._refresh_quick_actions()
                self.reactor.register_callback(show_pending, started + PENDING_DELAY)
                self._toast(QUEUED_NOTICE)
            else:
                # The pending key already rejects repeat taps. Fast commands
                # need only their final refresh; if a macro yields, the normal
                # Quick tick can show PENDING without a per-command callback.
                self._quick_complete_command(command)
        finally:
            if not queued:
                self.quick_pending.pop(pending_key, None)
                self._refresh_quick_actions()

    def _quick_run_entry(self, path, entry, now, status=None, **arguments):
        # Only the numeric editor supplies a parsed value; a stale macro wire
        # for this path must not execute a number action.
        if path in self.quick_pending or (entry.kind == "NUMBER" and "value" not in arguments):
            return
        selection = self._quick_command_selection(entry, now, status)
        if selection is None:
            self._refresh_quick_actions()
            return
        intent, template, status = selection
        try:
            command = _command_text(intent[0], template, status, **arguments)
        except Exception as exc:
            raise ValueError("Quick %s: %s" % (entry.label, exc)) from exc

        def available(eventtime):
            status = self._quick_status(eventtime)
            current = self._quick_entry(path, self._quick_print_scope(eventtime), status, {})
            selected = self._quick_command_selection(current, eventtime, status) if current is not None else None
            return (selected is not None and selected[0] == intent and current.kind == entry.kind
                    and (current.kind != "NUMBER" or current.number.accepts(arguments["value"], status)))

        self._quick_run_command(path, command, available, close=not entry.keep_open)

    def _quick_picker_content(self, path, now, scope, commands, page, previous):
        status = self._quick_status(now)
        entry = self._quick_entry(path, scope, status, {})
        if (entry is None or entry.kind != "PICKER" or
                entry.enabled_if is not None and read_state(entry.enabled_if, status) is not True):
            return self._quick_content("submenu", path[:-1], eventtime=now, anchor=path[-1])
        rows = entry.picker.rows(status)
        count = len(rows) if rows else 0
        pages = max(1, (count + PICKER_PAGE_SIZE - 1) // PICKER_PAGE_SIZE)
        page = min(max(0, page), pages - 1)
        items = []
        registered = self._quick_registered(entry.command, commands)
        # Only the previous four visible identities are kept. Unchanged rows
        # reuse their validated command descriptors, never an old status value.
        old_actions = {row[0].payload[1]: row[0] for row in previous["items"]} if previous else {}
        visible = islice(rows.items(), page * PICKER_PAGE_SIZE, (page + 1) * PICKER_PAGE_SIZE) if rows else ()
        for key, row in visible:
            # The wire identity uses the key, never the offset in this snapshot.
            command = old_actions.get(key) or action(Key.PICK, (path, key))
            title, subtitle, icon = entry.picker.display(row, status)
            pending = (Key.PICK, path, key)
            if self._quick_pending_visible(pending, now):
                subtitle = "PENDING"
            items.append((command, (title, subtitle),
                          "busy" if pending in self.quick_pending else "enabled" if registered else "disabled", icon))
        footer = previous["footer"] if previous else (
            _button(Key.SUBMENU, "BACK", path[:-1]) if len(path) > 1 else _button(Key.MENU, "BACK"),)
        return {"mode": "picker", "choice": path, "title": render_label(entry, status),
                "lines": () if count else ("DATA UNAVAILABLE" if rows is None else "NO ITEMS",),
                "tone": "info", "items": tuple(items), "footer": footer, "layout": (),
                "page": page, "pages": pages}

    def _quick_pick(self, path, key, now):
        def find(eventtime):
            status = self._quick_status(eventtime)
            entry = self._quick_entry(path, self._quick_print_scope(eventtime), status, {})
            if entry is None or entry.kind != "PICKER":
                return None
            chosen = self._quick_command_selection(entry, eventtime, status)
            if chosen is None:
                return None
            rows = entry.picker.rows(status)
            return (entry, chosen) if rows is not None and key in rows else None

        pending = (Key.PICK, path, key)
        if pending in self.quick_pending:
            return
        found = find(now)
        if found is None:
            self._refresh_quick_actions()
            return
        entry, (intent, template, status) = found
        # Only the validated key is dispatch data; remote display strings never
        # become command arguments. Capture the user's intent before queuing.
        command = _command_text(intent[0], template, status, item={entry.picker.key: key})

        def available(eventtime):
            current = find(eventtime)
            return current is not None and current[1][0] == intent

        self._quick_run_command(pending, command, available, close=not entry.keep_open)

    def _quick_number_entry(self, path, now):
        status = self._quick_status(now)
        entry = self._quick_entry(path, self._quick_print_scope(now), status, {})
        if (entry is None or entry.kind != "NUMBER" or path in self.quick_pending
                or self._quick_command_selection(entry, now, status) is None):
            return None
        return entry, status

    def _quick_leave_number(self, path):
        # The keypad replaced QUICK. Rebuild its parent, anchoring the original button.
        self._quick_show("submenu" if len(path) > 1 else "menu", path[:-1] or None, anchor=path[-1])

    def _quick_edit_number(self, path, entry, now, status):
        from .number import edit_number
        if path in self.quick_pending or self._quick_command_selection(entry, now, status) is None:
            self._refresh_quick_actions()
            return
        try:
            spec = entry.number.resolve(status)
        except Exception:
            self._toast("LIMITS UNAVAILABLE")
            return
        try:
            draft = entry.number.start(status, spec)
        except Exception:
            self._toast("INITIAL VALUE UNAVAILABLE")
            return

        def finish(value):
            if not self._quick_enabled(self.page):
                self._retire_quick_actions()
                return
            if value is None:
                self._quick_leave_number(path)
                return
            when = self.reactor.monotonic()
            selected = self._quick_number_entry(path, when)
            if selected is None or not self._quick_execution_allowed(self.page):
                self._quick_leave_number(path)
                self._toast("ACTION NO LONGER AVAILABLE")
            else:
                current, snapshot = selected
                if not current.number.accepts(value, snapshot):
                    self._quick_leave_number(path)
                    self._toast("CHECK CURRENT LIMITS")
                    return
                if current.keep_open:
                    self._quick_leave_number(path)
                self._quick_run_entry(path, current, when, snapshot, value=value)

        # A previous action notice must not cover the keypad's confirmation target.
        if self.toast_message:
            self._hide_toast()
        edit_number(self, render_label(entry, status), spec, draft, path, finish)

    def _quick_light_command(self, now):
        on = self._quick_light_state(now)
        if on is None or not {"LED_ON", "LED_OFF"}.issubset(self._quick_commands(now)):
            return None
        return "LED_OFF" if on else "LED_ON"

    def _handle_quick_action(self, invoked):
        instance = self._current_dialog_instance()
        if (not self._quick_enabled(self.page) or self.renderer.output_frozen
                or self.print_state in (PrintState.INACTIVE, PrintState.DESTROYED)
                or instance is None or instance.kind != ScreenDialog.QUICK_ACTIONS):
            return
        key, value = invoked.key, invoked.payload
        if key == Key.CLOSE:
            self._retire_quick_actions()
            return
        if key == Key.PAGE:
            self._quick_show(instance.content["mode"], instance.content["choice"], page=value)
            return
        if key == Key.MENU:
            mode = instance.content["mode"]
            anchor = (instance.content["choice"][0] if mode in ("submenu", "picker") else
                      next((i for i, e in enumerate(self.quick_actions) if e.kind == mode.upper()), None))
            self._quick_show("menu", anchor=anchor)
            return
        if key in (Key.AIR, Key.POWER):
            self._quick_show("air" if key == Key.AIR else "power")
            return
        now = self.reactor.monotonic()
        if key == Key.PICK:
            if (instance.content["mode"] == "picker" and value[0] == instance.content["choice"]
                    and any(spec[0] == invoked for spec in instance.content["items"])):
                self._quick_pick(value[0], value[1], now)
            return
        if key in (Key.SUBMENU, Key.MACRO, Key.TOGGLE, Key.NUMBER, Key.PICKER):
            scope = self._quick_print_scope(now)
            current = instance.content["choice"] if instance.content["mode"] in ("submenu", "picker") else ()
            status, conditions = self._quick_status(now), {}
            entry = self._quick_entry(value, scope, status, conditions)
            if entry is None or (current and self._quick_entry(current, scope, status, conditions) is None):
                self._refresh_quick_actions()
                return
            if key == Key.SUBMENU:
                returning = current and value == current[:-1]
                self._quick_show("submenu", value, anchor=current[-1] if returning else None)
            elif key == Key.PICKER:
                if entry.kind == "PICKER" and self._quick_command_selection(entry, now, status) is not None:
                    self._quick_show("picker", value)
            elif key == Key.NUMBER:
                self._quick_edit_number(value, entry, now, status)
            else:
                self._quick_run_entry(value, entry, now, status)
            return
        if key in (Key.CONFIRM_POWER, Key.RUN_POWER) and not self._quick_power_allowed(now):
            self._refresh_quick_actions()
            return
        if key == Key.CONFIRM_POWER:
            self._quick_show("confirm", value)
            return
        if key == Key.LIGHT:
            command = self._quick_light_command(now)
            if command is not None:
                self._quick_run_command(Key.LIGHT, command, lambda eventtime: self._quick_light_command(eventtime) == command)
            return
        elif key == Key.SET_AIR:
            command = AIR_COMMANDS[value] if self._quick_air_hardware() is not None else None
            if command is not None and command in self._quick_commands(now):
                self._quick_run_command(Key.SET_AIR, command, lambda eventtime:
                    self._quick_air_hardware() is not None and command in self._quick_commands(eventtime))
            return
        elif key == Key.RUN_POWER:
            # Never queue power. The explicit confirmation must apply to the
            # same idle opportunity, not to an arbitrary later print state.
            if self.gcode.get_mutex().test():
                self._toast("PLEASE WAIT")
                return
            command = value
        else:
            return
        if command is not None and command in self._quick_commands(now):
            self._retire_quick_actions()
            self._run_script(command)
        self._refresh_quick_actions()
