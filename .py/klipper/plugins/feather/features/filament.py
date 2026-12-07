"""Lazy declarative filament workflow for Feather."""

import logging

from ui import Command
from feather.features.manager import FeatureHostProxy
from ff5m_ui.filament import runtime as filament_ui
from ff5m_ui.screen import ScreenPage


PAGES = frozenset((ScreenPage.FILAMENT_MATERIAL, ScreenPage.FILAMENT_ACTION))


class FilamentFeature(FeatureHostProxy):
    name = "filament"

    def __init__(self, host):
        FeatureHostProxy.__init__(self, host)
        self._last_signature = None
        self.from_pause = False
        self.original_target = 0.0
        self.return_page = ScreenPage.MAIN_MENU
        self._selected_target = None
        # Last stage commanded by this procedure, not the physical fan speed.
        self._fan_cooling = None
        self._fan_dispatching = False

    def open(self, from_pause):
        if from_pause:
            state = self._host.print_stats.get_status(
                self._host.reactor.monotonic())["state"]
            if (state != "paused" or self._host.cancel_requested
                    or self._host.page == ScreenPage.OPERATION_CANCEL):
                return False
        else:
            self._host._require_idle()
        self._leave_workflow()
        self.from_pause = from_pause
        self.return_page = self._host.page
        self.original_target = self._host.extruder.get_status(
            self._host.reactor.monotonic())["target"]
        self._host._show_page(ScreenPage.FILAMENT_MATERIAL)
        return True

    def _temperature_ready(self, temperature, target, cooling):
        minimum = float(getattr(self._host.extruder, "min_extrude_temp", 170.0))
        return (target >= minimum and temperature >= minimum
                and temperature >= target - 2.0 and not cooling)

    @staticmethod
    def _needs_cooling(temperature, target):
        return target > 0.0 and temperature > target + 5.0

    def _profiles(self):
        return tuple(
            (material, self._host._limited_preheat(material)[0])
            for material in self._host.heating_materials)

    def _values(self, eventtime):
        status = self._host.extruder.get_status(eventtime)
        temperature = float(status.get("temperature", 0.0))
        target = (float(self._selected_target)
                  if self._selected_target is not None
                  else float(status.get("target", 0.0)))
        cooling = self._needs_cooling(temperature, target)
        ready = self._temperature_ready(temperature, target, cooling)
        values = {
            filament_ui.FilamentState.TEMPERATURE: temperature,
            filament_ui.FilamentState.TARGET: target,
            filament_ui.FilamentState.MATERIAL:
                str(self._host.filament_material),
            filament_ui.FilamentState.READY: ready,
            filament_ui.FilamentState.COOLING: cooling,
        }
        signature = (
            round(values[filament_ui.FilamentState.TEMPERATURE], 1),
            round(values[filament_ui.FilamentState.TARGET]),
            values[filament_ui.FilamentState.MATERIAL], ready, cooling,
        )
        return values, signature

    def _set_cooling_fan(self, cooling):
        if (getattr(self._host, "fan", None) is None
                or getattr(self._host, "fan_speed_macro", None) is None
                or self._fan_dispatching or cooling == self._fan_cooling):
            return
        # A serialized G-code call can yield back to the reactor.
        self._fan_dispatching = True
        try:
            self._host._run_script("_SET_FAN_SPEED FAN=fanM106 SPEED=%d" % cooling)
            self._fan_cooling = cooling
        finally:
            self._fan_dispatching = False

    def _leave_workflow(self, best_effort=False):
        self._selected_target = None
        if self._fan_dispatching or self._fan_cooling is None:
            return
        self._fan_cooling = None
        # Cancel/stop already turn the fan off through the normal G-code path.
        if self.from_pause and (
                self._host.cancel_requested
                or self._host.print_stats.get_status(
                    self._host.reactor.monotonic())["state"] not in ("paused", "printing")):
            return
        try:
            requested = self._host.fan_speed_macro.variables["requested_speeds"]
            self._host._run_script("_SET_FAN_SPEED FAN=fanM106 SPEED=%s"
                                   % requested["fanM106"])
        except Exception:
            if not best_effort:
                raise
            logging.exception("[feather_screen] unable to restore filament fan")

    def _select_material(self, material):
        target = self._host._limited_preheat(material)[0]
        self._selected_target = float(target)
        self._host.filament_material = material
        try:
            values, _ = self._values(self._host.reactor.monotonic())
            self._set_cooling_fan(values[filament_ui.FilamentState.COOLING])
            self._host._run_script("SET_MATERIAL MATERIAL=%s\nM104 S%.0f"
                                   % (material, target))
            self._host._show_page(ScreenPage.FILAMENT_ACTION)
        except Exception:
            self._leave_workflow(best_effort=True)
            raise

    def _extrude(self, macro):
        status = self._host.extruder.get_status(self._host.reactor.monotonic())
        temperature = float(status.get("temperature", 0.0))
        target = float(status.get("target", 0.0))
        if not self._temperature_ready(
                temperature, target, self._needs_cooling(temperature, target)):
            raise RuntimeError("Nozzle has not reached the target temperature")
        command = ("%s MATERIAL=%s" % (macro, self._host.filament_material)
                   if macro == "LOAD_FILAMENT" else macro)
        self._host._run_blocking_gcode(command, macro.replace("_", " ") + "...")
        self._host._toast(macro.replace("_", " ").title())

    def _finish(self, resume):
        self._leave_workflow()
        if not self.from_pause:
            self._host._run_script("M104 S%.0f" % self.original_target)
            self._host._show_page(ScreenPage.IDLE_HOME)
            return
        state = self._host.print_stats.get_status(
            self._host.reactor.monotonic())["state"]
        if state not in ("printing", "paused"):
            self.from_pause = False
            self._host._show_page(ScreenPage.IDLE_HOME)
            return
        if self.original_target > 0 and (not resume or state != "paused"):
            self._host._run_script("M104 S%.0f" % self.original_target)
        if resume and state == "paused":
            self._host._run_blocking_gcode("RESUME", "RESUMING PRINT...")
        self._host._show_page(self._host.page_for_print_state())

    def _semantic_page(self, page):
        if page == ScreenPage.FILAMENT_MATERIAL:
            return filament_ui.get_material_page(self._profiles())
        if page == ScreenPage.FILAMENT_ACTION:
            return filament_ui.get_action_page(
                self.from_pause)
        return None

    def on_page_changed(self, old_page, new_page):
        # The action page shown anew gets all of its values written: it may be
        # the other page of from_pause, which holds older ones.
        if new_page != old_page:
            self._last_signature = None
        if old_page in PAGES and new_page not in PAGES:
            self._selected_target = None

    def page_content(self, page):
        if page == ScreenPage.FILAMENT_MATERIAL:
            return (filament_ui.get_material_page(self._profiles()),
                    "Select material", True)
        if page == ScreenPage.FILAMENT_ACTION:
            return (filament_ui.get_action_page(self.from_pause),
                    "Filament - %s" % self._host.filament_material, True)
        return None

    def write_page_values(self, page):
        if page != ScreenPage.FILAMENT_ACTION:
            return
        values, signature = self._values(self._host.reactor.monotonic())
        if signature == self._last_signature:
            return
        self._last_signature = signature
        filament_ui.get_action_page(self.from_pause).state.update(values)

    def allows_action(self, page, action):
        return action == "nav.back"

    def handle_action(self, page, action):
        return False

    def resolve_semantic_action(self, page, wire_id):
        semantic_page = self._semantic_page(page)
        return (None if semantic_page is None
                else semantic_page.resolve_action(wire_id))

    def handle_semantic_action(self, page, action):
        if not isinstance(action, Command):
            raise KeyError("Unsupported filament action: %s" % action)
        if self.from_pause:
            if self._host.print_stats.get_status(
                    self._host.reactor.monotonic())["state"] != "paused":
                raise RuntimeError("Filament change requires a paused print")
        else:
            self._host._require_idle()
        key = action.key
        if key == filament_ui.FilamentCommand.SELECT:
            self._select_material(action.payload)
        elif key in (filament_ui.FilamentCommand.DONE, filament_ui.FilamentCommand.RESUME):
            self._finish(key == filament_ui.FilamentCommand.RESUME)
        else:
            macro = {
                filament_ui.FilamentCommand.LOAD: "LOAD_FILAMENT",
                filament_ui.FilamentCommand.UNLOAD: "UNLOAD_FILAMENT",
                filament_ui.FilamentCommand.PURGE: "PURGE_FILAMENT",
            }.get(key)
            if macro is None:
                raise KeyError("Unsupported filament command: %s" % key)
            self._extrude(macro)
        return True

    def back(self, page):
        if page == ScreenPage.FILAMENT_ACTION:
            # Returning to material choice is presentation-only. The selected
            # target stays active until the user finishes or leaves the flow.
            self._host._show_page(ScreenPage.FILAMENT_MATERIAL)
        elif page == ScreenPage.FILAMENT_MATERIAL:
            self._leave_workflow()
            if self.from_pause:
                self._host._show_page(self._host.page_for_print_state())
            else:
                self._host._show_page(self.return_page)
        else:
            return False
        return True

    def update(self, eventtime):
        if self._host.page not in PAGES or (
                self._selected_target is not None and self.from_pause
                and (self._host.cancel_requested or
                     self._host.print_stats.get_status(eventtime)["state"] != "paused")):
            self._leave_workflow(best_effort=True)
            return
        if self._selected_target is not None:
            status = self._host.extruder.get_status(eventtime)
            temperature = float(status.get("temperature", 0.0))
            self._set_cooling_fan(self._needs_cooling(temperature, self._selected_target))
        elif self._fan_cooling is not None:
            self._leave_workflow(best_effort=True)

    def update_view(self, eventtime):
        if not self._host._page_paint_allowed(ScreenPage.FILAMENT_ACTION):
            return
        _values, signature = self._values(eventtime)
        if signature != self._last_signature:
            self._host._paint_page_values()

    def deactivate(self):
        self._leave_workflow(best_effort=True)
        self._last_signature = None
