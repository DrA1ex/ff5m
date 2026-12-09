## Behavioral tests for Forge-X G-code macros.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import ast
import importlib.util
from functools import lru_cache
import pathlib
import shlex
import unittest

from tests.gcode_macro_harness import (
    MacroActionError, MacroExecution, execute_macro_chain, load_macro, render_macro)


ROOT = pathlib.Path(__file__).parents[1]
BASE = ROOT / "macros" / "base.cfg"
FIRMWARE = ROOT / "macros" / "firmware.cfg"
HEADLESS = ROOT / "macros" / "headless.cfg"
CLIENT = ROOT / "macros" / "client.cfg"
STOCK = ROOT / "config" / "stock.cfg"
TIMELAPSE = ROOT / "macros" / "timelapse.cfg"
MATERIAL = ROOT / "config" / "material.cfg"
SMART_PARK = ROOT / "KAMP" / "Smart_Park.cfg"
MOTION_MACROS = (
    (BASE, "M600"),
    (BASE, "MOVE_SAFE"),
    (BASE, "_PARK_XY"),
    (TIMELAPSE, "_TIMELAPSE_FINAL_PARK"),
    (CLIENT, "PAUSE"),
    (CLIENT, "_CLIENT_PAUSE"),
    (CLIENT, "CANCEL_PRINT"),
    (CLIENT, "_TOOLHEAD_PARK_PAUSE_CANCEL"),
    (HEADLESS, "END_PRINT"),
)


def assert_order(test, commands, expected):
    positions = [commands.index(command) for command in expected]
    test.assertEqual(positions, sorted(positions))


def macro_status(path, name, **overrides):
    status = dict(load_macro(path, name).variables)
    status.update(overrides)
    return status


@lru_cache(maxsize=None)
def _client_config(screen):
    spec = importlib.util.spec_from_file_location(
        "parking_configfile", ROOT / ".py/klipper/patches/configfile.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    reader = module.PrinterConfig.__new__(module.PrinterConfig)
    reader.printer = None
    config = reader.read_config(str(ROOT / "config" / (screen + ".cfg")))
    client = config.getsection("gcode_macro _CLIENT_VARIABLE")
    return {option[len("variable_"):]: ast.literal_eval(client.get(option))
            for option in client.get_prefix_options("variable_")}


def client_status(screen="headless"):
    return dict(_client_config(screen))


def material_config():
    return macro_status(MATERIAL, "_MATERIAL_CONFIG")


def start_print_printer(display, bed_mesh, mesh="", zforce_leveling=False,
                        zskip_leveling=False, use_kamp=False,
                        print_leveling=False):
    return {
        "gcode_macro _START_PRINT": macro_status(
            BASE, "_START_PRINT", zmesh=mesh,
            zforce_leveling=zforce_leveling,
            zskip_leveling=zskip_leveling),
        "gcode_macro START_PRINT": {"preparation_done": True},
        "gcode_macro _CLIENT_VARIABLE": client_status(
            "stock" if display == 0 else "headless"),
        "gcode_macro MOVE_SAFE": macro_status(BASE, "MOVE_SAFE"),
        "mod_params": {"variables": {
            "safe_z": 10,
            "chamber_light_mode": "MANUAL",
            "display": display,
            "check_md5": 0,
            "print_leveling": print_leveling,
            "use_kamp": use_kamp,
            "bed_mesh_validation": False,
            "clear_cooldown_temp": 150,
            "midi_start": "",
            "weight_check": False,
            "disable_priming": True,
        }},
        "extruder": {"temperature": 25, "can_extrude": False},
        "bed_mesh": bed_mesh,
    }


# Sub-macros expanded while executing _START_PRINT. Deeper helpers (KAMP
# meshing, SMART_PARK, LINE_PURGE, temperature waits, context commands)
# stay terminal and are asserted as the observable handoff.
START_PRINT_EXECUTION_CHAIN = (
    (BASE, "_START_PRINT"),
    (BASE, "_PARK_XY"),
    (BASE, "_START_PRINT_PREPARE"),
    (BASE, "_CANCEL_DELAYED_COMMANDS"),
    (BASE, "_ENSURE_SERVICES_STARTED"),
    (BASE, "LOAD_GCODE_OFFSET"),
    (BASE, "_HOME_IF_NEEDED"),
    (BASE, "_CHECK_NOZZLE_CONTACT"),
    (BASE, "_PREPARE_LEVELING"),
    (BASE, "_FULL_BED_LEVEL"),
    (BASE, "KAMP"),
    (BASE, "_RAISE_WITH_PRINT_CANCEL"),
    (BASE, "_RAISE_ERROR"),
)


def start_print_state(
        *,
        display=1,
        mesh="",
        profile_name="auto",
        profiles=("auto", "PLA_profile"),
        zforce_leveling=False,
        zforce_kamp=False,
        zskip_leveling=False,
        zskip_zoffset=False,
        zzoffset=0.0,
        print_leveling=False,
        use_kamp=False,
        mesh_validation=False,
        validation_clear=False,
        disable_priming=True,
        zclear="_CLEAR1",
        extruder_temperature=25.0,
        can_extrude=False,
        chamber_light_mode="MANUAL",
        check_md5=0,
        preparation_done=True,
        midi_start="",
        weight_check=False,
        nozzle_contact_check=False,
        seal_nozzle_on_heat=False,
        weight_limit=1200,
        load_weight=0.0,
        load_zoffset=False,
        filament_switch_sensor=False,
        filament_detected=True,
        start_status=None):
    """Build the standing printer state for a _START_PRINT execution.

    SET_GCODE_VARIABLE side effects are terminal commands in this harness,
    so variables the macro sets before reading them back are pre-seeded on
    the status: print_active is set by the macro itself at the start of
    every run, and the z* variables hold the START_PRINT wrapper request
    (or the fully staged status supplied by a wrapper execution).
    """
    if start_status is None:
        start_status = macro_status(
            BASE, "_START_PRINT", zmesh=mesh, print_active=True,
            zforce_leveling=zforce_leveling, zforce_kamp=zforce_kamp,
            zskip_leveling=zskip_leveling, zskip_zoffset=zskip_zoffset,
            zzoffset=zzoffset)
    printer = {
        "gcode_macro _START_PRINT": start_status,
        "gcode_macro START_PRINT": {"preparation_done": preparation_done},
        "gcode_macro _CLIENT_VARIABLE": client_status(
            "stock" if display == 0 else "headless"),
        "gcode_macro MOVE_SAFE": macro_status(BASE, "MOVE_SAFE"),
        "gcode_macro _ENSURE_SERVICES_STARTED": {"initialized": True},
        "mod_params": {"variables": {
            "safe_z": 10,
            "chamber_light_mode": chamber_light_mode,
            "display": display,
            "check_md5": check_md5,
            "print_leveling": print_leveling,
            "use_kamp": use_kamp,
            "bed_mesh_validation": mesh_validation,
            "bed_mesh_validation_clear": validation_clear,
            "bed_mesh_validation_tolerance": 0.2,
            "clear_cooldown_temp": 150,
            "disable_cleaning": False,
            "zclear": zclear,
            "z_offset": 0.1,
            "filament_switch_sensor": filament_switch_sensor,
            "load_zoffset": load_zoffset,
            "disable_skew": True,
            "midi_start": midi_start,
            "weight_check": weight_check,
            "weight_check_max": weight_limit,
            "nozzle_contact_check": nozzle_contact_check,
            "seal_nozzle_on_heat": seal_nozzle_on_heat,
            "disable_priming": disable_priming,
        }},
        "temperature_sensor weightValue": {"temperature": load_weight},
        "extruder": {"temperature": extruder_temperature,
                     "can_extrude": can_extrude},
        "bed_mesh": {
            "profile_name": profile_name,
            "profiles": {name: {} for name in profiles},
        },
        "toolhead": {"homed_axes": "xyz"},
    }
    if filament_switch_sensor:
        printer["filament_switch_sensor e0_sensor"] = {
            "filament_detected": filament_detected}
    return printer


def run_start_print(**state):
    return execute_macro_chain(
        START_PRINT_EXECUTION_CHAIN, "_START_PRINT",
        printer=start_print_state(**state))


def run_headless_start_print(
        params, *, profiles=("auto", "PLA_profile"), profile_name="auto",
        feather_force_leveling=None, feather_mesh_name=None, display=1,
        **standing):
    """Execute the headless START_PRINT wrapper through _START_PRINT.

    The wrapper stages the slicer request with SET_GCODE_VARIABLE
    commands; the staged values are applied to the _START_PRINT status
    before the consumer executes, the way Klipper updates macro variables.
    Returns (wrapper commands, full chain commands); the full chain keeps
    the wrapper's own commands, so the default-mesh handoff stays ordered
    in a single stream.
    """
    wrapper_status = macro_status(
        HEADLESS, "START_PRINT", preparation_done=True,
        feather_force_leveling=feather_force_leveling,
        feather_mesh_name=feather_mesh_name)
    wrapper = render_macro(
        HEADLESS, "START_PRINT",
        printer={
            "gcode_macro START_PRINT": wrapper_status,
            "mod_params": {"variables": {
                "filament_switch_sensor": False, "display": display}},
            "bed_mesh": {"profiles": {name: {} for name in profiles}},
        }, params=params)

    staged = macro_status(BASE, "_START_PRINT", print_active=True)
    for command in wrapper.commands:
        arguments = shlex.split(command)
        if not arguments or arguments[0] != "SET_GCODE_VARIABLE":
            continue
        options = dict(
            argument.split("=", 1) for argument in arguments[1:])
        if options.get("MACRO") == "_START_PRINT":
            staged[options["VARIABLE"]] = ast.literal_eval(options["VALUE"])

    printer = start_print_state(
        start_status=staged, profiles=profiles, profile_name=profile_name,
        **standing)
    printer["gcode_macro START_PRINT"] = wrapper_status
    full_chain = execute_macro_chain(
        ((HEADLESS, "START_PRINT"),) + START_PRINT_EXECUTION_CHAIN,
        "START_PRINT", printer=printer, params=params)
    return wrapper.commands, full_chain


def mesh_actions(commands):
    names = ("BED_MESH_CALIBRATE", "_KAMP_BED_MESH_CALIBRATE",
             "BED_MESH_PROFILE")
    return tuple(command for command in commands
                 if command.split()[0] in names)


def mesh_generated_publish(profile):
    return ("SET_GCODE_VARIABLE MACRO=_START_PRINT "
            "VARIABLE=zmesh_generated VALUE='\"%s\"'" % profile)


class MacroMachine:
    """Execute real macros and Klipper coordinate commands with simulated hardware."""
    def __init__(self, printer=None, *, wrapper=None, homed="xyz",
                 position=(120., 130., 20., 40.)):
        from tests.test_gcode_origin import HomingHarness, GCODE

        self.motion = HomingHarness(homed)
        self.motion.toolhead.position[:] = position
        self.motion.printer.send_event("toolhead:set_position")
        self.coord = GCODE.Coord
        self.printer = printer if printer is not None else start_print_state()
        self.printer.setdefault("extruder", {"temperature": 25., "can_extrude": False})
        self.printer["extruder"].setdefault("target", 0.)
        self.printer.setdefault("heater_bed", {"temperature": 25., "target": 0.})
        self.printer.setdefault("probe", {"last_z_result": 0.})
        self.printer.setdefault("operation_context", {"context_path": (), "current_state": None})
        self.printer.setdefault("exclude_object", {"objects": []})
        settings = self.printer.setdefault("configfile", {}).setdefault("settings", {})
        settings.setdefault("bed_mesh", {"mesh_min": (-100., -100.),
                                         "mesh_max": (100., 100.), "probe_count": (7, 7)})
        settings.setdefault("screws_tilt_adjust", {"screw1": (-91.5, 93.5), "speed": 500.})
        self.printer["gcode_macro _KAMP_Settings"] = macro_status(
            ROOT / "KAMP" / "KAMP_Settings.cfg", "_KAMP_Settings",
            verbose_enable=False, probe_dock_enable=False, fuzz_amount=0.)
        self.printer.setdefault("gcode_macro _LINE_PURGE", {
            "print_area_min": None, "print_area_max": None})
        for name in ("TIMELAPSE_PRINT", "_TIMELAPSE_LAYER_CAPTURE", "_TIMELAPSE_START_GUARD"):
            self.printer.setdefault("gcode_macro " + name, {})
        self.mesh = self.printer.setdefault("bed_mesh", {"profile_name": "", "profiles": {}})
        self.mesh["profiles"] = {name: ("saved", name) for name in self.mesh["profiles"]}
        self.contexts = []
        self.pending = False
        self.fan = 0.
        self.tares = 0
        self.cleanings = 0
        self.probe_heights = []
        self.calibrations = []
        self.screw_measurements = []
        self.validations = []
        self.seals = []
        self.purges = []
        self.waits = []
        self.pid = None
        self.park_targets = None
        self.cancelled = False
        self.settled_weight = None
        self.cancel_at_temperature = None
        self.fail_at = None
        chain = list(START_PRINT_EXECUTION_CHAIN)
        chain.extend((BASE, name) for name in (
            "PID_TUNE_BED", "PID_TUNE_EXTRUDER", "BED_LEVEL_SCREWS_TUNE",
            "_BED_LEVEL_SCREWS_PROBE", "_AUTO_FULL_BED_LEVEL", "CLEAR_NOZZLE",
            "_CLEAR_NOZZLE", "_CLEAR_NOZZLE_PROBE", "_CLEAR_NOZZLE_SAVE_PROBE",
            "_CLEAR_NOZZLE_FINAL_MOVE", "_NOZZLE_SEAL_TAKE",
            "_NOZZLE_SEAL_AFTER_PROBE", "_NOZZLE_SEAL_RELEASE",
            "_CHECK_BED_MESH_AFTER_HEATING", "MOVE_SAFE"))
        chain.extend(((SMART_PARK, "SMART_PARK"),
                      (ROOT / "KAMP" / "Adaptive_Meshing.cfg", "_KAMP_BED_MESH_CALIBRATE"),
                      (MATERIAL, "_COLDPULL_LOAD_MATERIAL"), (MATERIAL, "_COLDPULL_CANCEL"),
                      (STOCK if wrapper == STOCK else BASE, "AUTO_FULL_BED_LEVEL")))
        if wrapper == HEADLESS:
            chain.append((HEADLESS, "START_PRINT"))
        self.execution = MacroExecution(
            [(path, name, "gcode_macro") for path, name in chain],
            self.printer, self.terminal, self.refresh)
        self.refresh()

    @property
    def position(self):
        return tuple(self.motion.toolhead.position)

    def refresh(self):
        self.printer["toolhead"] = {
            "position": self.coord(*self.position),
            "homed_axes": self.motion.toolhead.homed_axes,
            "axis_maximum": self.coord(110., 110., 220., 0.),
            "max_velocity": 300.,
        }
        self.printer["gcode_move"] = self.motion.move.get_status()
        self.printer["operation_context"]["context_path"] = tuple(self.contexts)

    def run(self, command):
        self.execution.run(command)
        self.refresh()

    def terminal(self, command):
        words = shlex.split(command)
        name = words[0]
        params = dict(word.split("=", 1) for word in words[1:] if "=" in word)
        if name == self.fail_at:
            raise RuntimeError("Simulated hardware failure")
        if name in ("MOVE_PHYSICAL", "G0", "G1", "G28", "G90", "G91", "M82",
                    "M83", "G92", "SAVE_GCODE_STATE", "RESTORE_GCODE_STATE",
                    "_SET_GCODE_OFFSET"):
            before = self.position
            self.motion.run(command.replace("_SET_GCODE_OFFSET", "SET_GCODE_OFFSET", 1)
                            if name == "_SET_GCODE_OFFSET" else command)
            self.pending = self.pending or self.position != before
        elif name == "M400":
            self.pending = False
        elif name in ("M104", "M140"):
            heater = "extruder" if name == "M104" else "heater_bed"
            self.printer[heater]["target"] = float(next(w[1:] for w in words[1:]
                                                       if w.startswith("S")))
        elif name in ("M106", "M107"):
            self.fan = 0. if name == "M107" else float(
                next((w[1:] for w in words[1:] if w.startswith("S")), 255))
        elif name == "_WAIT_TEMPERATURE":
            heater = "extruder" if params["CMD"] == "M104" else "heater_bed"
            target = float(params["VALUE"])
            self.printer[heater]["target"] = target
            self.waits.append((heater, target, self.position, self.pending, self.fan))
            if heater == "extruder" and target == self.cancel_at_temperature:
                raise RuntimeError("Cancelled")
            self.printer[heater]["temperature"] = target
            if heater == "extruder":
                self.printer[heater]["can_extrude"] = target >= 170.
            self.pending = False
        elif name == "WAIT":
            if self.settled_weight is not None and float(params["TIME"]) >= 1000:
                self.printer["temperature_sensor weightValue"]["temperature"] = self.settled_weight
            self.pending = False
        elif name == "_CONTEXT_BEGIN":
            self.contexts.append(params["TYPE"])
            if params["TYPE"] == "nozzle_clean":
                self.cleanings += 1
        elif name == "_CONTEXT_END":
            self.contexts.pop()
        elif name == "_CONTEXT_STATE":
            self.printer["operation_context"]["current_state"] = params.get("NAME")
            if params.get("NAME") == "PARKING":
                self.park_targets = (self.printer["extruder"]["target"],
                                     self.printer["heater_bed"]["target"])
        elif name == "BED_MESH_CLEAR":
            self.mesh["profile_name"] = ""
        elif name == "BED_MESH_PROFILE":
            if "LOAD" in params:
                self.mesh["profiles"][params["LOAD"]]  # must already exist
                self.mesh["profile_name"] = params["LOAD"]
            elif "SAVE" in params:
                self.mesh["profiles"][params["SAVE"]] = self.mesh["profiles"][self.mesh["profile_name"]]
        elif name == "BED_MESH_CALIBRATE":
            profile = params.get("PROFILE", "default")
            height = float(params.get("HORIZONTAL_MOVE_Z", 5.))
            adaptive = "MESH_MIN" in {key.upper() for key in params}
            self.calibrations.append((profile, height, adaptive, self.tares))
            self.mesh["profiles"][profile] = ("calibrated", len(self.calibrations))
            self.mesh["profile_name"] = profile
            self.motion.toolhead.manual_move([0., 0., height], 5.)
        elif name == "SCREWS_TILT_CALCULATE":
            height = float(params.get("HORIZONTAL_MOVE_Z", 5.))
            self.screw_measurements.append((height, self.position[2], self.tares))
            self.motion.toolhead.manual_move([0., 0., height], 5.)
        elif name == "LOAD_CELL_TARE":
            self.tares += 1
        elif name == "PROBE":
            self.probe_heights.append(self.position[2])
            self.printer["probe"]["last_z_result"] = -0.15
            self.motion.toolhead.position[2] = -0.15
            self.motion.printer.send_event("toolhead:set_position")
            if self.contexts and self.contexts[-1] == "nozzle_seal":
                self.seals.append((self.position[:2], len(self.validations),
                                   self.tares, self.printer["heater_bed"]["temperature"]))
        elif name == "_CHECK_BED_MESH":
            self.validations.append((self.mesh["profile_name"], int(params["RETRACT"]),
                                     self.printer["extruder"]["temperature"]))
        elif name in ("LINE_PURGE", "_CLEAR1"):
            self.purges.append((name == "LINE_PURGE", self.position[:3]))
        elif name == "PID_CALIBRATE":
            self.pid = (params["HEATER"], float(params["TARGET"]), self.position[:3],
                        self.pending, tuple(self.contexts))
        elif name == "CANCEL_PRINT":
            self.cancelled = True
        elif name == "_STOP":
            self.printer["extruder"]["target"] = self.printer["heater_bed"]["target"] = 0.

    @classmethod
    def start(cls, **state):
        machine = cls(start_print_state(**state))
        machine.run("_START_PRINT")
        return machine


class BedCollisionProtectionTest(unittest.TestCase):
    def printer(self, mode="PAUSE", **overrides):
        printer = {
            "mod_params": {"variables": {
                "weight_check": True, "weight_check_max": 1200,
                "weight_check_mode": mode}},
            "idle_timeout": {"state": "Printing"},
            "virtual_sdcard": {"is_active": True},
            "print_stats": {"state": "printing"},
            "pause_resume": {"is_paused": False},
            "operation_context": {
                "context_types": ("print",), "current_state": "PRINTING",
                "cancel_pending": False},
        }
        for key, values in overrides.items():
            printer.setdefault(key, {}).update(values)
        return printer

    def commands(self, printer, weight=1200):
        return render_macro(
            BASE, "weightValue", section="temperature_sensor",
            gcode_option="exceed_gcode", printer=printer,
            variables={"value": weight}).commands

    def test_modes_at_the_load_limit(self):
        for mode, action in (("EMERGENCY", "M112"), ("PAUSE", "PAUSE"),
                             ("WARNING", None)):
            with self.subTest(mode=mode):
                commands = self.commands(self.printer(mode))
                self.assertIn('RESPOND type="error" MSG="Bed pressure detected: 1200 g."',
                              commands)
                self.assertIn("ALARM", commands)
                self.assertEqual(tuple(command for command in commands
                                       if command in ("PAUSE", "M112")),
                                 (action,) if action else ())

    def test_disabled_and_below_limit_do_not_stop(self):
        for mode in ("EMERGENCY", "PAUSE", "WARNING"):
            with self.subTest(mode=mode):
                disabled = self.printer(mode)
                disabled["mod_params"]["variables"]["weight_check"] = False
                self.assertEqual(self.commands(disabled), ())
                commands = self.commands(self.printer(mode), weight=1100)
                self.assertEqual(len(commands), 1)
                self.assertTrue(commands[0].startswith("RESPOND "))

    def test_pause_falls_back_outside_confirmed_printing(self):
        cases = (
            {"virtual_sdcard": {"is_active": False}},
            {"print_stats": {"state": "complete"}},
            {"operation_context": {"context_types": ()}},
            {"operation_context": {"current_state": "PRIMING"}},
            {"operation_context": {"cancel_pending": True}},
            {"gcode_macro _TIMELAPSE_START_GUARD": {"waiting": True}},
            {"gcode_macro _TIMELAPSE_START_GUARD": {"sd_held": True}},
            {"gcode_macro TIMELAPSE_TAKE_FRAME": {"is_paused": True}},
        )
        cases += tuple({"operation_context": {
            "context_types": ("print", operation)}} for operation in (
                "bed_level", "kamp", "nozzle_clean", "recovery", "resume"))
        for overrides in cases:
            with self.subTest(overrides=overrides):
                for mode in ("PAUSE", "WARNING"):
                    commands = self.commands(self.printer(mode, **overrides))
                    self.assertNotIn("PAUSE", commands)
                    self.assertEqual("M112" in commands, mode == "PAUSE")

    def test_sustained_pressure_does_not_abort_normal_pause(self):
        for klipper_paused, user_pause in ((False, False), (True, False), (True, True)):
            with self.subTest(klipper_paused=klipper_paused, user_pause=user_pause):
                printer = self.printer(
                    pause_resume={"is_paused": klipper_paused},
                    virtual_sdcard={"is_active": False},
                    print_stats={"state": "paused"},
                    **{"gcode_macro TIMELAPSE_TAKE_FRAME": {
                        "user_pause_requested": user_pause}})
                commands = self.commands(printer)
                self.assertIn("ALARM", commands)
                self.assertNotIn("PAUSE", commands)
                self.assertNotIn("M112", commands)

    def test_idle_keeps_existing_warning_only_behavior(self):
        for mode in ("EMERGENCY", "PAUSE", "WARNING"):
            with self.subTest(mode=mode):
                commands = self.commands(self.printer(
                    mode, idle_timeout={"state": "Ready"}))
                self.assertIn("ALARM", commands)
                self.assertNotIn("M112", commands)
                self.assertNotIn("PAUSE", commands)

    def test_printing_stage_is_published_after_start_commands(self):
        printer = start_print_state()
        printer["mod_params"]["variables"]["timelapse"] = True
        commands = render_macro(BASE, "_START_PRINT", printer=printer).commands
        self.assertEqual(commands[-2:], (
            "TIMELAPSE_TAKE_FRAME", "_CONTEXT_STATE NAME=PRINTING"))


class WorkflowMacroTest(unittest.TestCase):
    def test_stop_mod_preserves_touch_input(self):
        commands = render_macro(BASE, "STOP_MOD").commands
        self.assertEqual(len(commands), 1)
        command, *arguments = shlex.split(commands[0])
        self.assertEqual(command, "RUN_SHELL_COMMAND")
        options = dict(argument.split("=", 1) for argument in arguments)
        self.assertEqual(options["CMD"], "S99root")
        self.assertEqual(shlex.split(options["PARAMS"]), ["stop", "--keep-touch"])

    def test_resurrect_starts_recovery(self):
        self.assertEqual(render_macro(HEADLESS, "RESURRECT").commands,
                         ("RESURRECT_BASE",))

    def test_legacy_restart_macros_only_report_the_standard_command(self):
        for path, name, replacement in (
                (BASE, "NEW_SAVE_CONFIG", "SAVE_CONFIG"),
                (STOCK, "NEW_RESTART", "RESTART")):
            with self.subTest(name=name):
                commands = render_macro(path, name).commands
                self.assertEqual(len(commands), 1)
                command, *arguments = shlex.split(commands[0])
                self.assertEqual(command, "RESPOND")
                options = dict(argument.split("=", 1) for argument in arguments)
                self.assertEqual(options["TYPE"], "error")
                self.assertIn("deprecated", options["MSG"].lower())
                self.assertIn("Use " + replacement, options["MSG"])

    def test_start_print_rejects_nonfinite_or_malformed_z_offset(self):
        for path in (STOCK, HEADLESS):
            for value in ("broken", "nan", "inf", "-inf", "1e309"):
                with self.subTest(path=path.name, value=value):
                    with self.assertRaisesRegex(MacroActionError, "Invalid Z_OFFSET"):
                        render_macro(path, "START_PRINT", params={
                            "EXTRUDER_TEMP": 230, "BED_TEMP": 65,
                            "Z_OFFSET": value})

    def test_start_print_accepts_finite_offsets_outside_two_mm(self):
        for path in (STOCK, HEADLESS):
            for value in (-5.0, 5.0):
                with self.subTest(path=path.name, value=value):
                    result = render_macro(path, "START_PRINT", params={
                        "EXTRUDER_TEMP": 230, "BED_TEMP": 65,
                        "Z_OFFSET": value}, printer={
                            "gcode_macro START_PRINT": macro_status(path, "START_PRINT"),
                            "mod_params": {"variables": {"filament_switch_sensor": False}},
                            "bed_mesh": {"profiles": {}},
                        })
                    self.assertIn("SET_GCODE_VARIABLE MACRO=_START_PRINT "
                                  "VARIABLE=zzoffset VALUE=%s" % value,
                                  result.commands)

    def test_set_gcode_offset_rejects_invalid_input_before_applying_it(self):
        printer = {
            "mod_params": {"variables": {"z_offset": 0.0}},
            "gcode_move": {"homing_origin": {"z": 0.5}},
            "gcode_macro _CHECK_BED_MESH": {"offset_before": None},
        }
        for key in ("Z", "Z_ADJUST"):
            for value in ("broken", "nan", "inf", "-inf"):
                with self.subTest(key=key, value=value):
                    with self.assertRaisesRegex(MacroActionError, "Invalid Z-offset"):
                        render_macro(BASE, "SET_GCODE_OFFSET", printer=printer,
                                     params={key: value, "MOVE": 1},
                                     rawparams="%s=%s MOVE=1" % (key, value))
        for params, expected in (({"Z": 5}, 5.0),
                                 ({"Z_ADJUST": 5}, 5.5),
                                 ({"Z": 5, "Z_ADJUST": 100}, 5.0)):
            with self.subTest(params=params):
                raw = " ".join("%s=%s" % item for item in params.items())
                result = render_macro(BASE, "SET_GCODE_OFFSET", printer=printer,
                                      params=params, rawparams=raw)
                self.assertEqual(result.commands[0], "_SET_GCODE_OFFSET " + raw)
                self.assertEqual(result.commands[1],
                                 'SET_MOD PARAM="z_offset" VALUE=\'%s\'' % expected)

    def test_system_power_macros_prepare_hardware_before_action(self):
        macros = (
            (BASE, "_PREPARE_SYSTEM_POWER"),
            (BASE, "SHUTDOWN"),
            (BASE, "REBOOT"),
        )
        preparation = (
            'RESPOND TYPE=command MSG="action:forge_x_shutting_down"',
            "BED_MESH_CLEAR",
            "M400",
            "SET_PIN PIN=clear_power_off VALUE=1",
            "WAIT TIME=500",
            "SET_PIN PIN=clear_power_off VALUE=0",
        )

        shutdown = execute_macro_chain(macros, "SHUTDOWN")
        reboot = execute_macro_chain(macros, "REBOOT")

        self.assertEqual(
            shutdown, preparation + (
                "SET_PIN PIN=power_off VALUE=0",
                "RUN_SHELL_COMMAND CMD=sync",
                "RUN_SHELL_COMMAND CMD=poweroff"))
        self.assertEqual(
            reboot, preparation + (
                "RUN_SHELL_COMMAND CMD=sync",
                "RUN_SHELL_COMMAND CMD=reboot"))

    def test_conditional_homing_publishes_state_only_when_needed(self):
        unhomed = render_macro(BASE, "_HOME_IF_NEEDED", printer={
            "toolhead": {"homed_axes": ""},
            "operation_context": {"context_path": ["print"]},
        })
        homed = render_macro(BASE, "_HOME_IF_NEEDED", printer={
            "toolhead": {"homed_axes": "xyz"},
            "operation_context": {"context_path": ["print"]},
        })
        outside_context = render_macro(BASE, "_HOME_IF_NEEDED", printer={
            "toolhead": {"homed_axes": ""},
            "operation_context": {"context_path": []},
        })

        self.assertEqual(
            unhomed.commands, ("_CONTEXT_STATE NAME=HOMING", "G28"))
        self.assertEqual(homed.commands, ())
        self.assertEqual(outside_context.commands, ("G28",))

    def test_start_print_emits_complete_context_lifecycle(self):
        start = macro_status(BASE, "_START_PRINT", zskip_leveling=True)
        result = render_macro(BASE, "_START_PRINT", printer={
            "gcode_macro _START_PRINT": start,
            "gcode_macro START_PRINT": {"preparation_done": True},
            "mod_params": {"variables": {
                "safe_z": 10,
                "chamber_light_mode": "MANUAL",
                "display": 1,
                "check_md5": 0,
                "print_leveling": False,
                "use_kamp": False,
                "bed_mesh_validation": False,
                "clear_cooldown_temp": 150,
                "midi_start": "",
                "weight_check": False,
                "disable_priming": True,
            }},
            "extruder": {"temperature": 25, "can_extrude": False},
            "bed_mesh": {"profile_name": "", "profiles": {}},
        })

        assert_order(self, result.commands, (
            "_CONTEXT_BEGIN TYPE=print",
            "_START_PRINT_PREPARE",
            "_HOME_IF_NEEDED",
            "_CONTEXT_STATE NAME=LEVELING",
            '_CONTEXT_STATE NAME="SKIPPING LEVELING"',
            "_CONTEXT_STATE NAME=PARKING",
            "_WAIT_TEMPERATURE CMD=M140 VALUE=80.0 BELOW=2 ABOVE=5",
            "_WAIT_TEMPERATURE CMD=M104 VALUE=245.0",
            "_CONTEXT_STATE NAME=PRIMING",
            "_CONTEXT_STATE NAME=PRINTING",
        ))

    def test_feather_start_options_override_leveling_for_one_print(self):
        start = macro_status(
            HEADLESS, "START_PRINT", feather_force_leveling=True,
            feather_mesh_name=None)
        temporary = render_macro(HEADLESS, "START_PRINT", printer={
            "gcode_macro START_PRINT": start,
            "mod_params": {"variables": {"filament_switch_sensor": False}},
            "bed_mesh": {"profiles": {"auto": {}}},
        }, params={"EXTRUDER_TEMP": 230, "BED_TEMP": 65,
                   "SKIP_LEVELING": 1, "MESH": "slicer"})

        self.assertIn(
            "SET_GCODE_VARIABLE MACRO=_START_PRINT "
            "VARIABLE=zforce_leveling VALUE=1", temporary.commands)
        self.assertIn(
            "SET_GCODE_VARIABLE MACRO=_START_PRINT "
            "VARIABLE=zskip_leveling VALUE=0", temporary.commands)
        self.assertIn(
            "SET_GCODE_VARIABLE MACRO=_START_PRINT "
            "VARIABLE=zmesh VALUE='\"\"'", temporary.commands)

        start["feather_mesh_name"] = "auto"
        persistent = render_macro(HEADLESS, "START_PRINT", printer={
            "gcode_macro START_PRINT": start,
            "mod_params": {"variables": {"filament_switch_sensor": False}},
            "bed_mesh": {"profiles": {"auto": {}}},
        }, params={"EXTRUDER_TEMP": 230, "BED_TEMP": 65})

        self.assertIn(
            "SET_GCODE_VARIABLE MACRO=_START_PRINT "
            "VARIABLE=zmesh VALUE='\"auto\"'", persistent.commands)

    def test_headless_start_uses_slicer_values_without_feather_override(self):
        start = macro_status(HEADLESS, "START_PRINT")
        result = render_macro(HEADLESS, "START_PRINT", printer={
            "gcode_macro START_PRINT": start,
            "mod_params": {"variables": {"filament_switch_sensor": False}},
            "bed_mesh": {"profiles": {}},
        }, params={"EXTRUDER_TEMP": 230, "BED_TEMP": 65,
                   "FORCE_LEVELING": 0, "SKIP_LEVELING": 1,
                   "MESH": "slicer"})

        self.assertIn(
            "SET_GCODE_VARIABLE MACRO=_START_PRINT "
            "VARIABLE=zforce_leveling VALUE=0", result.commands)
        self.assertIn(
            "SET_GCODE_VARIABLE MACRO=_START_PRINT "
            "VARIABLE=zskip_leveling VALUE=1", result.commands)
        self.assertIn(
            "SET_GCODE_VARIABLE MACRO=_START_PRINT "
            "VARIABLE=zmesh VALUE='\"slicer\"'", result.commands)

    def test_feather_rebuild_uses_full_mesh_even_when_kamp_is_enabled(self):
        start = macro_status(
            BASE, "_START_PRINT", zforce_leveling=True, zmesh="auto")
        result = render_macro(BASE, "_START_PRINT", printer={
            "gcode_macro _START_PRINT": start,
            "gcode_macro START_PRINT": {"preparation_done": True},
            "mod_params": {"variables": {
                "safe_z": 10,
                "chamber_light_mode": "MANUAL",
                "display": 1,
                "check_md5": 0,
                "print_leveling": False,
                "use_kamp": True,
                "bed_mesh_validation": False,
                "clear_cooldown_temp": 150,
                "midi_start": "",
                "weight_check": False,
                "disable_priming": True,
            }},
            "extruder": {"temperature": 25, "can_extrude": False},
            "bed_mesh": {"profile_name": "auto", "profiles": {"auto": {}}},
        })

        full_level = (
            "_FULL_BED_LEVEL BED_TEMP=80.0 EXTRUDER_TEMP=245.0 "
            "PROFILE=auto")
        self.assertIn(full_level, result.commands)
        self.assertNotIn(
            "KAMP BED_TEMP=80.0 EXTRUDER_TEMP=245.0", result.commands)
        self.assertIn(
            "SET_GCODE_VARIABLE MACRO=_START_PRINT "
            "VARIABLE=zmesh_generated VALUE='\"auto\"'", result.commands)

    def test_start_print_fallback_mesh_uses_display_persistent_profile(self):
        cases = (
            # A pure default start on an alternative screen recreates the
            # persistent 'auto' profile instead of a temporary mesh.
            (1, "", "auto"),
            # A requested but missing 'auto' profile is regenerated as 'auto'.
            (1, "auto", "auto"),
            # Stock keeps its temporary 'default' fallback.
            (0, "", "default"),
        )
        for display, mesh, expected in cases:
            with self.subTest(display=display, mesh=mesh):
                result = render_macro(
                    BASE, "_START_PRINT", printer=start_print_printer(
                        display, {"profile_name": "", "profiles": {}},
                        mesh=mesh))

                self.assertIn(
                    "_FULL_BED_LEVEL BED_TEMP=80.0 EXTRUDER_TEMP=245.0 "
                    "PROFILE=%s" % expected, result.commands)
                self.assertIn(
                    "SET_GCODE_VARIABLE MACRO=_START_PRINT "
                    "VARIABLE=zmesh_generated VALUE='\"%s\"'" % expected,
                    result.commands)

    def test_start_print_records_generated_mesh_profile(self):
        cases = (
            ("forced unnamed mesh", {"zforce_leveling": True}, "", "default"),
            ("kamp leveling", {"use_kamp": True}, "", "default"),
            ("loaded requested profile", {}, "PLA_profile", ""),
            ("skipped leveling", {"zskip_leveling": True}, "", ""),
            # A print_leveling policy measures the requested profile like any
            # forced run; the screen decides whether persisting makes sense.
            ("print_leveling policy with named mesh",
             {"print_leveling": True}, "auto", "auto"),
        )
        for label, overrides, mesh, expected in cases:
            with self.subTest(label=label):
                result = render_macro(
                    BASE, "_START_PRINT", printer=start_print_printer(
                        1, {"profile_name": "PLA_profile",
                            "profiles": {"PLA_profile": {}}},
                        mesh=mesh, **overrides))

                self.assertIn(
                    "SET_GCODE_VARIABLE MACRO=_START_PRINT "
                    "VARIABLE=zmesh_generated VALUE='\"%s\"'" % expected,
                    result.commands)

    def test_headless_end_clears_pending_feather_mesh_options(self):
        result = render_macro(HEADLESS, "_COMMON_END_PRINT", printer={
            "mod_params": {"variables": {"stop_motor": 0}},
            "bed_mesh": {"profile_name": "auto"},
        })

        for variable, value in (
                ("feather_force_leveling", "None"),
                ("feather_mesh_name", "None")):
            self.assertIn(
                "SET_GCODE_VARIABLE MACRO=START_PRINT "
                "VARIABLE=%s VALUE=%s" % (variable, value),
                result.commands)

    def test_motor_off_timer_respects_the_setting(self):
        for enabled, expected in (
                (0, ()), (1, ("UPDATE_DELAYED_GCODE ID=_STOP_MOTOR DURATION=90",))):
            with self.subTest(enabled=enabled):
                result = render_macro(BASE, "_SCHEDULE_MOTOR_OFF", printer={
                    "mod_params": {"variables": {"stop_motor": enabled}},
                })
                self.assertEqual(result.commands, expected)
        result = render_macro(BASE, "_STOP_MOTOR", section="delayed_gcode")
        self.assertIn("M84", result.commands)

    def test_pid_positioning_finishes_before_calibration(self):
        for macro, heater, target, operation in (
                ("PID_TUNE_BED", "heater_bed", 80., "pid_bed"),
                ("PID_TUNE_EXTRUDER", "extruder", 245., "pid_extruder")):
            for initial_z in (2., 110., 220.):
                with self.subTest(macro=macro, initial_z=initial_z):
                    machine = MacroMachine(position=(110., 110., initial_z, 40.))
                    machine.motion.run("G92 X10 Y20 Z30\nG91")
                    machine.run(macro)
                    self.assertEqual(machine.pid, (heater, target, (0., 0., 110.),
                                                   False, (operation,)))
                    self.assertFalse(machine.motion.toolhead.homes)
                    self.assertFalse(machine.contexts)
                    for position, _ in machine.motion.toolhead.moves:
                        if position[:2] != [110., 110.]:
                            self.assertEqual(position[2], 110.)

    def test_bed_screw_tune_selects_clean_or_cooldown_path(self):
        for clean in (0, 1):
            with self.subTest(clean=clean):
                machine = MacroMachine(position=(0., 0., 2., 40.))
                machine.printer["mod_params"]["variables"]["safe_z"] = 12.5
                machine.run("BED_LEVEL_SCREWS_TUNE EXTRUDER_TEMP=235 BED_TEMP=75 CLEAN=%d" % clean)
                self.assertEqual(machine.cleanings, clean)
                self.assertEqual(machine.position[:3], (-91.5, 93.5, 12.5))
                self.assertEqual(machine.screw_measurements, [(12.5, 12.5, clean + 1)])
                self.assertEqual(machine.printer["extruder"]["temperature"], 150.)
                self.assertFalse(machine.contexts)

    def test_screw_preparation_failure_stops_before_temperature_wait(self):
        for failure in ("MOVE_PHYSICAL", "M400"):
            with self.subTest(failure=failure):
                machine = MacroMachine()
                machine.fail_at = failure
                with self.assertRaises(RuntimeError):
                    machine.run("BED_LEVEL_SCREWS_TUNE CLEAN=0")
                self.assertEqual(machine.printer["extruder"]["target"], 150.)
                self.assertEqual(machine.printer["extruder"]["temperature"], 25.)
                self.assertFalse(machine.screw_measurements)
                self.assertEqual(machine.tares, 0)

        from tests.test_gcode_origin import GCODE
        machine = MacroMachine(homed="", position=(0., 0., 2., 40.))
        machine.motion.toolhead.fail_axis = "Z"
        with self.assertRaises(GCODE.CommandError):
            machine.run("BED_LEVEL_SCREWS_TUNE CLEAN=0")
        self.assertFalse(machine.screw_measurements)
        self.assertEqual(machine.tares, 0)

    def test_workflow_macros_publish_their_owned_contexts(self):
        cases = (
            (BASE, "CLEAR_NOZZLE", {
                "mod_params": {"variables": {
                    "safe_z": 10,
                    "clear_cooldown_temp": 150,
                }},
                "bed_mesh": {"profile_name": "default"},
            }, {}, "_CONTEXT_BEGIN TYPE=nozzle_clean", True),
            (BASE, "_FULL_BED_LEVEL", {
                "mod_params": {"variables": {"safe_z": 10}},
            }, {"PROFILE": "test"}, "_CONTEXT_BEGIN TYPE=bed_level", True),
            (BASE, "KAMP", {}, {}, "_CONTEXT_BEGIN TYPE=kamp", True),
            (BASE, "_AUTO_FULL_BED_LEVEL", {}, {
                "EXTRUDER_TEMP": 230, "BED_TEMP": 70, "PROFILE": "auto",
            }, "_CONTEXT_BEGIN TYPE=auto_bed_level", True),
            (MATERIAL, "LOAD_MATERIAL", {
                "gcode_macro _MATERIAL_CONFIG": material_config(),
                "extruder": {"target": 0},
            }, {}, "_CONTEXT_BEGIN TYPE=filament", False),
        )
        for path, name, printer, params, context_command, completes in cases:
            with self.subTest(name=name):
                result = render_macro(
                    path, name, printer=printer, params=params)
                self.assertIn(context_command, result.commands)
                self.assertEqual("_CONTEXT_END" in result.commands, completes)


class TemperatureMacroTest(unittest.TestCase):
    @staticmethod
    def _wait_printer(temperature, current_state=""):
        return {
            "extruder": {"temperature": temperature},
            "heater_bed": {"temperature": temperature},
            "operation_context": {
                "context_path": ["print"],
                "current_state": current_state,
            },
        }

    def test_wait_derives_heating_cooling_and_in_range_states(self):
        params = {
            "CMD": "M104", "VALUE": 200, "TIMEOUT": 1, "DELAY": 1000,
        }
        heating = render_macro(
            BASE, "_WAIT_TEMPERATURE",
            printer=self._wait_printer(150), params=params,
            rawparams="CMD=M104 VALUE=200 TIMEOUT=1 DELAY=1000")
        cooling = render_macro(
            BASE, "_WAIT_TEMPERATURE",
            printer=self._wait_printer(220), params=params,
            rawparams="CMD=M104 VALUE=200 TIMEOUT=1 DELAY=1000")
        ready = render_macro(
            BASE, "_WAIT_TEMPERATURE",
            printer=self._wait_printer(200), params=params,
            rawparams="CMD=M104 VALUE=200 TIMEOUT=1 DELAY=1000")

        self.assertIn(
            '_CONTEXT_STATE NAME="HEATING NOZZLE" TEMPORARY=1',
            heating.commands)
        self.assertIn(
            '_CONTEXT_STATE NAME="COOLING NOZZLE" TEMPORARY=1',
            cooling.commands)
        self.assertNotIn("_CONTEXT_STATE", "\n".join(ready.commands))
        self.assertIn(
            "SET_GCODE_VARIABLE MACRO=_WAIT_TEMPERATURE "
            "VARIABLE=temporary_state VALUE=False",
            ready.commands)

    def test_wait_passes_normalized_parameters_to_polling_command(self):
        for bounds, expected in (
                ({}, {"MINIMUM": "198.0", "MAXIMUM": "203.0"}),
                ({"MINIMUM": 195}, {"MINIMUM": "195.0"}),
                ({"MAXIMUM": 210}, {"MAXIMUM": "210.0"})):
            with self.subTest(bounds=bounds):
                result = render_macro(
                    BASE, "_WAIT_TEMPERATURE", printer=self._wait_printer(200),
                    params={"CMD": "M104", "VALUE": 200.5,
                            "BELOW": 2, "ABOVE": 3, **bounds})
                poll = next(command for command in result.commands
                            if command.startswith("_WAIT_TEMPERATURE_POLL "))
                actual = dict(arg.split("=", 1) for arg in shlex.split(poll)[1:])
                self.assertEqual(actual, {
                    "CMD": "M104", "VALUE": "200", "CHECKS": "300",
                    "DELAY": "3000", **expected})

    def test_cancelled_wait_restores_context_and_routes_cancellation(self):
        result = render_macro(BASE, "_WAIT_TEMPERATURE_FINAL_CHECK", printer={
            "gcode_macro _WAIT_TEMPERATURE": {
                "temperature_reached": False,
                "cancel": True,
                "temporary_state": True,
            },
            "operation_context": {
                "context_path": ["print"],
                "cancel_available": True,
            },
        })

        self.assertEqual(result.commands, (
            "_WAIT_TEMPERATURE_RESET_STATE",
            "_CONTEXT_STATE RESTORE=1",
            "_CONTEXT_CANCEL",
            "_CONTEXT_CANCEL_POINT",
            '_RAISE_WITH_PRINT_CANCEL MSG="Temperature waiting cancelled."',
        ))

    def test_wait_reset_clears_all_latches(self):
        result = render_macro(BASE, "_WAIT_TEMPERATURE_RESET_STATE")

        self.assertEqual(result.commands, (
            "SET_GCODE_VARIABLE MACRO=_WAIT_TEMPERATURE VARIABLE=active VALUE=False",
            "SET_GCODE_VARIABLE MACRO=_WAIT_TEMPERATURE VARIABLE=cancel VALUE=False",
            "SET_GCODE_VARIABLE MACRO=_WAIT_TEMPERATURE VARIABLE=temperature_reached VALUE=False",
            "SET_GCODE_VARIABLE MACRO=_WAIT_TEMPERATURE VARIABLE=temporary_state VALUE=False",
        ))


class MaterialMacroTest(unittest.TestCase):
    @staticmethod
    def _printer():
        return {
            "gcode_macro _MATERIAL_CONFIG": material_config(),
            "configfile": {"settings": {"extruder": {
                "min_temp": 0,
                "max_temp": 300,
                "min_extrude_temp": 170,
            }}},
        }

    def test_material_selection_and_preheat_emit_persistence_and_targets(self):
        printer = self._printer()
        selected = render_macro(
            MATERIAL, "SET_MATERIAL", printer=printer,
            params={"MATERIAL": "petg"})
        preheat = render_macro(
            MATERIAL, "PREHEAT_MATERIAL", printer=printer,
            params={"MATERIAL": "petg"})

        self.assertEqual(selected.commands, (
            "_VALIDATE_MATERIAL_CONFIG WORKFLOW=heating",
            'SET_MOD PARAM=current_material VALUE="PETG"',
            'RESPOND PREFIX="info" MSG="Current material: PETG"',
        ))
        self.assertEqual(preheat.commands, (
            "_VALIDATE_MATERIAL_CONFIG WORKFLOW=heating",
            'SET_MATERIAL MATERIAL="PETG"',
            "M104 S250.0",
            "M140 S70.0",
            'RESPOND PREFIX="info" MSG="Preheat PETG: 250/70 C"',
        ))

    def test_cold_pull_selector_passes_profile_to_progress_workflow(self):
        result = render_macro(
            MATERIAL, "COLDPULL", printer=self._printer())

        self.assertIn(
            'RESPOND TYPE=command MSG="action:prompt_button PETG|'
            '_COLDPULL_LOAD_MATERIAL MATERIAL=PETG TEMP=250 COLD=100 '
            'PROMPT=1|primary"',
            result.commands)

    def test_cold_pull_extrudes_from_the_current_position_after_a_cancelled_run(self):
        machine = MacroMachine(self._printer())
        command = "_COLDPULL_LOAD_MATERIAL TEMP=250 COLD=100 PROMPT=1"
        motion = machine.motion
        motion.run("G92 E500\nG90\nM82")
        before = motion.move.get_status()
        machine.cancel_at_temperature = 100.
        with self.assertRaises(RuntimeError):
            machine.run(command)
        self.assertEqual(machine.position, (0., 0., 110., 140.))
        self.assertEqual(machine.fan, 255.)
        machine.run("_COLDPULL_CANCEL")
        self.assertEqual(machine.fan, 0.)
        self.assertEqual(machine.printer["extruder"]["target"], 0.)
        self.assertFalse(machine.printer["gcode_macro _COLDPULL_LOAD_MATERIAL"]["prompt_active"])
        self.assertEqual(motion.move.get_status()["gcode_position"].e, before["gcode_position"].e)
        self.assertTrue(motion.move.get_status()["absolute_extrude"])

        machine.cancel_at_temperature = None
        machine.contexts.clear()  # cancel manager has removed the cancelled context
        for mode, absolute in (("G90", True), ("G91", False)):
            with self.subTest(mode=mode):
                motion.run(mode + "\nM82")
                before = motion.move.get_status()
                start = machine.position[3]
                motion.toolhead.moves.clear()
                machine.run(command)
                e_positions = [start] + [position[3] for position, _ in motion.toolhead.moves]
                self.assertEqual([b - a for a, b in zip(e_positions, e_positions[1:])
                                  if a != b], [100., -70.])
                self.assertEqual(machine.position[:3], (0., 0., 110.))
                self.assertEqual(machine.printer["extruder"]["target"], 0.)
                self.assertEqual(machine.fan, 0.)
                self.assertFalse(machine.contexts)
                status = motion.move.get_status()
                self.assertEqual(status["absolute_coordinates"], absolute)
                self.assertTrue(status["absolute_extrude"])
                self.assertEqual(status["gcode_position"].e, before["gcode_position"].e)
                self.assertFalse(machine.printer["gcode_macro _COLDPULL_LOAD_MATERIAL"]["prompt_active"])
                for position, _ in motion.toolhead.moves:
                    if position[:2] != [0., 0.]:
                        self.assertEqual(position[2], 110.)

class MotionAndIntegrationMacroTest(unittest.TestCase):
    @staticmethod
    def _motion_printer(current_z, *, origin=0, safe_z=10,
                        pause_z_min=50, park_dz=50, homed="xyz"):
        return {
            "resurrection": {"supports_pause_markers": False},
            "gcode_macro _CLIENT_VARIABLE": client_status(),
            "gcode_macro RESUME": {"restore_idle_timeout": 0},
            "gcode_macro MOVE_SAFE": macro_status(BASE, "MOVE_SAFE"),
            "configfile": {"settings": {
                "idle_timeout": {"timeout": 600},
                "pause_resume": {"recover_velocity": 50},
                "printer": {"kinematics": "cartesian"},
            }},
            "mod_params": {"variables": {
                "safe_z": safe_z,
                "pause_z_min": pause_z_min,
                "park_dz": park_dz,
                "midi_end": "",
            }},
            "pause_resume": {"is_paused": False},
            "gcode_move": {
                "homing_origin": {"z": origin},
                "gcode_position": {"z": current_z},
                "absolute_coordinates": True,
            },
            "toolhead": {
                "axis_maximum": {"z": 230},
                "cone_start_z": 230,
                "homed_axes": homed,
                "extruder": "",
                "position": {"x": 0, "y": 0, "z": current_z},
            },
            "extruder": {"can_extrude": False},
        }

    @staticmethod
    def _axis_targets(commands, axis):
        targets = []
        for command in commands:
            tokens = command.split()
            if not tokens or tokens[0] not in ("G1", "MOVE_PHYSICAL"):
                continue
            targets.extend(float(token[1:].lstrip("=")) for token in tokens[1:]
                           if token.startswith(axis))
        return targets

    def test_pause_and_m600_execute_to_bounded_z_motion(self):
        cases = (
            (5, 0, 10, 50, 50),
            (100, 0, 10, 50, 110),
            (215, 0, 10, 50, 220),
            (215, 2, 10, 50, 218),
            (5, 0, 10, 500, 220),
        )
        for entry in ("PAUSE", "M600"):
            for current, origin, safe_z, pause_z_min, expected in cases:
                with self.subTest(
                        entry=entry, current=current, origin=origin,
                        safe_z=safe_z, pause_z_min=pause_z_min):
                    commands = execute_macro_chain(
                        MOTION_MACROS, entry, printer=self._motion_printer(
                            current, origin=origin, safe_z=safe_z,
                            pause_z_min=pause_z_min))

                    self.assertEqual(
                        self._axis_targets(commands, "Z"), [expected])

    def test_cancel_executes_park_dz_to_bounded_z_motion(self):
        cases = (
            (0, 0, 10, 50, 50),
            (100, 0, 10, 50, 150),
            (215, 0, 10, 50, 220),
            (215, 2, 10, 50, 218),
            (100, 0, 10, 5, 110),
            (100, 0, 10, -50, 150),
            (100, 0, 10, 500, 220),
        )
        for paused in (False, True):
            for current, origin, safe_z, park_dz, expected in cases:
                with self.subTest(
                        paused=paused, current=current, origin=origin,
                        safe_z=safe_z, park_dz=park_dz):
                    printer = self._motion_printer(
                        current, origin=origin, safe_z=safe_z,
                        park_dz=park_dz)
                    printer["pause_resume"]["is_paused"] = paused
                    commands = execute_macro_chain(
                        MOTION_MACROS, "CANCEL_PRINT", printer=printer,
                        params={"REASON": "USER"})

                    self.assertEqual(
                        self._axis_targets(commands, "Z"), [expected])

    def test_pause_and_end_print_use_custom_park_and_cancel_keeps_override(self):
        for entry in ("PAUSE", "CANCEL_PRINT", "END_PRINT"):
            with self.subTest(entry=entry):
                commands = execute_macro_chain(
                    MOTION_MACROS, entry,
                    printer=self._motion_printer(100),
                    params={"REASON": "USER"} if entry == "CANCEL_PRINT"
                    else None)

                self.assertEqual(self._axis_targets(commands, "X"), [110])
                self.assertEqual(self._axis_targets(commands, "Y"), [110])

    def test_all_screen_configs_share_default_parking_coordinates(self):
        for screen in ("stock", "headless", "feather", "guppy"):
            with self.subTest(screen=screen):
                client = client_status(screen)
                self.assertEqual((client["custom_park_x"], client["custom_park_y"]),
                                 (110., 110.))
                if screen != "stock":
                    self.assertTrue(client["park_at_cancel"])
                    self.assertEqual(client["speed_move"], 300.)

    def test_physical_park_defaults_and_overrides(self):
        for client, params, expected in (
                (None, {}, (110., 110., 6000.)),
                ({}, {}, (110., 110., 6000.)),
                ({"custom_park_x": 0.}, {}, (0., 110., 6000.)),
                ({"custom_park_y": 104.}, {}, (110., 104., 6000.)),
                ({"custom_park_x": None, "custom_park_y": "invalid"}, {},
                 (110., 110., 6000.)),
                ({"custom_park_x": 103., "custom_park_y": -999.},
                 {"F": 3000}, (103., -110., 3000.))):
            with self.subTest(client=client, params=params):
                printer = {"gcode_macro MOVE_SAFE": macro_status(BASE, "MOVE_SAFE")}
                if client is not None:
                    printer["gcode_macro _CLIENT_VARIABLE"] = client
                commands = render_macro(
                    BASE, "_PARK_XY", printer=printer, params=params).commands
                self.assertEqual(len(commands), 1)
                name, *args = commands[0].split()
                self.assertEqual(name, "MOVE_PHYSICAL")
                values = dict(token.split("=", 1) for token in args)
                self.assertEqual(tuple(float(values[k]) for k in ("X", "Y", "F")),
                                 expected)

    def test_explicit_pause_coordinates_and_cancel_fallback(self):
        for entry, params, expected in (
                ("PAUSE", {"X": 101}, (101, 104)),
                ("PAUSE", {"Y": 0}, (103, 0)),
                ("M600", {"X": 0, "Y": 80}, (0, 80)),
                ("CANCEL_PRINT", {"REASON": "USER"}, (103, 104)),
                ("END_PRINT", None, (103, 104))):
            with self.subTest(entry=entry):
                printer = self._motion_printer(100)
                printer["gcode_macro _CLIENT_VARIABLE"].update(
                    custom_park_x=103, custom_park_y=104,
                    park_at_cancel_x=None, park_at_cancel_y=None)
                commands = execute_macro_chain(
                    MOTION_MACROS, entry, printer=printer, params=params)
                self.assertEqual(self._axis_targets(commands, "X"), [expected[0]])
                self.assertEqual(self._axis_targets(commands, "Y"), [expected[1]])

    def test_cancel_publishes_current_reason_before_base_cancel(self):
        printer = self._motion_printer(100)
        for params, reason in ((None, ""),
                               ({"REASON": "FILAMENT RUNOUT"},
                                "FILAMENT RUNOUT")):
            with self.subTest(reason=reason):
                result = render_macro(
                    CLIENT, "CANCEL_PRINT", printer=printer, params=params)
                publish = (
                    "SET_GCODE_VARIABLE MACRO=CANCEL_PRINT "
                    "VARIABLE=cancel_reason VALUE='\"%s\"'" % reason)

                self.assertIn(publish, result.commands)
                assert_order(self, result.commands, (
                    publish,
                    "CANCEL_PRINT_BASE",
                ))

    def test_print_failure_forwards_message_as_cancel_reason(self):
        result = render_macro(
            BASE, "_RAISE_WITH_PRINT_CANCEL",
            printer={"gcode_macro _START_PRINT": {"print_active": True}},
            params={"MSG": "Temperature waiting timed out."})

        self.assertEqual(result.commands, (
            'CANCEL_PRINT REASON="Temperature waiting timed out."',
            "M400",
            'RESPOND PREFIX="!!" MSG="Temperature waiting timed out."',
            "_RAISE_ERROR",
        ))

    def test_end_print_executes_move_safe_to_bounded_z_motion(self):
        cases = (
            (0, 50, 50),
            (100, 50, 150),
            (215, 50, 220),
            (100, 500, 220),
            (100, -500, 0),
        )
        for current, park_dz, expected in cases:
            with self.subTest(current=current, park_dz=park_dz):
                commands = execute_macro_chain(
                    MOTION_MACROS, "END_PRINT",
                    printer=self._motion_printer(
                        current, park_dz=park_dz))

                self.assertEqual(
                    self._axis_targets(commands, "Z"), [expected])

    def test_final_photo_parks_after_bounded_configured_lift(self):
        for current, expected_z in ((100, [150]), (217, [220]),
                                    (220, []), (225, [])):
            with self.subTest(current=current):
                printer = self._motion_printer(current, park_dz=50)
                printer["mod_params"]["variables"].update({
                    "timelapse": True, "timelapse_final_frame": True})
                printer["gcode_macro TIMELAPSE_PRINT"] = {"enable": True}
                printer["gcode_macro TIMELAPSE_TAKE_FRAME"] = {
                    "enable": True}
                commands = execute_macro_chain(
                    MOTION_MACROS, "END_PRINT", printer=printer)

                self.assertEqual(self._axis_targets(commands, "Z"),
                                 expected_z)
                self.assertEqual(self._axis_targets(commands, "X"), [110])
                self.assertEqual(self._axis_targets(commands, "Y"), [110])
                if expected_z:
                    z_move = next(i for i, line in enumerate(commands)
                                  if line.split()[0] == "G1"
                                  and self._axis_targets((line,), "Z"))
                    xy_move = next(i for i, line in enumerate(commands)
                                   if line.split()[0] == "G1"
                                   and self._axis_targets((line,), "X"))
                    self.assertIn("F600", commands[z_move])
                    self.assertEqual(commands[z_move + 2], "M400")
                    self.assertLess(z_move + 2, xy_move)

    def test_final_photo_keeps_headless_retract_after_z_clearance(self):
        printer = self._motion_printer(100)
        printer["gcode_move"]["gcode_position"].update({"x": 0, "y": 0})
        printer["extruder"]["can_extrude"] = True
        printer["mod_params"]["variables"].update({
            "timelapse": True, "timelapse_final_frame": True})
        printer["gcode_macro TIMELAPSE_PRINT"] = {"enable": True}
        printer["gcode_macro TIMELAPSE_TAKE_FRAME"] = {"enable": True}

        commands = execute_macro_chain(
            MOTION_MACROS, "END_PRINT", printer=printer)
        self.assertEqual(self._axis_targets(commands, "Z"), [150])
        self.assertEqual(self._axis_targets(commands, "X"), [2, 110])
        self.assertEqual(self._axis_targets(commands, "Y"), [2, 110])
        retract = next(i for i, line in enumerate(commands)
                       if "E-5" in line)
        z_move = next(i for i, line in enumerate(commands)
                      if self._axis_targets((line,), "Z"))
        park = next(i for i, line in enumerate(commands)
                    if self._axis_targets((line,), "X") == [110])
        self.assertIn("M400", commands[z_move + 1:retract])
        self.assertLess(retract, park)

    def test_final_photo_parking_is_skipped_without_capture(self):
        printer = self._motion_printer(100, park_dz=50)
        variables = printer["mod_params"]["variables"]
        variables.update({"timelapse": True,
                          "timelapse_final_frame": False})
        printer["gcode_macro TIMELAPSE_PRINT"] = {"enable": True}
        printer["gcode_macro TIMELAPSE_TAKE_FRAME"] = {"enable": True}

        for global_on, final_on, print_on, capture_on in (
                (True, False, True, True),
                (False, True, True, True),
                (True, True, False, True),
                (True, True, True, False)):
            with self.subTest(global_on=global_on, final_on=final_on,
                              print_on=print_on, capture_on=capture_on):
                variables["timelapse"] = global_on
                variables["timelapse_final_frame"] = final_on
                printer["gcode_macro TIMELAPSE_PRINT"]["enable"] = print_on
                printer["gcode_macro TIMELAPSE_TAKE_FRAME"]["enable"] = capture_on
                commands = execute_macro_chain(
                    MOTION_MACROS, "END_PRINT", printer=printer)
                self.assertEqual(self._axis_targets(commands, "Z"), [150])

    def test_final_photo_does_not_park_without_homing(self):
        printer = self._motion_printer(100, homed="")
        printer["mod_params"]["variables"].update({
            "timelapse": True, "timelapse_final_frame": True})
        printer["gcode_macro TIMELAPSE_PRINT"] = {"enable": True}
        printer["gcode_macro TIMELAPSE_TAKE_FRAME"] = {"enable": True}

        commands = execute_macro_chain(
            MOTION_MACROS, "END_PRINT", printer=printer)
        self.assertFalse(any(
            command.split()[0] == "G1" for command in commands))

    def test_stock_final_photo_uses_same_bounded_corner_park(self):
        macros = ((STOCK, "END_PRINT"), (BASE, "MOVE_SAFE"),
                  (BASE, "_PARK_XY"), (TIMELAPSE, "_TIMELAPSE_FINAL_PARK"))
        printer = self._motion_printer(217)
        printer["gcode_macro _CLIENT_VARIABLE"] = client_status("stock")
        printer["mod_params"]["variables"].update({
            "timelapse": True, "timelapse_final_frame": True,
            "stop_motor": 0})
        printer["gcode_macro TIMELAPSE_PRINT"] = {"enable": True}
        printer["gcode_macro TIMELAPSE_TAKE_FRAME"] = {"enable": True}

        parked = execute_macro_chain(macros, "END_PRINT", printer=printer)
        self.assertEqual(self._axis_targets(parked, "Z"), [220])
        self.assertEqual(self._axis_targets(parked, "X"), [110])
        self.assertEqual(self._axis_targets(parked, "Y"), [110])
        self.assertIn("G1 E-3 F3600", parked)
        self.assertFalse(any(command.startswith("MOVE_PHYSICAL X=")
                             for command in parked))

        printer["mod_params"]["variables"]["timelapse_final_frame"] = False
        normal = execute_macro_chain(macros, "END_PRINT", printer=printer)
        self.assertEqual(self._axis_targets(normal, "X"), [110])
        self.assertEqual(self._axis_targets(normal, "Y"), [110])
        self.assertFalse(self._axis_targets(normal, "Z"))

        printer["gcode_macro _CLIENT_VARIABLE"].update(
            custom_park_x=103., custom_park_y=104.)
        custom = execute_macro_chain(macros, "END_PRINT", printer=printer)
        self.assertEqual(self._axis_targets(custom, "X"), [103])
        self.assertEqual(self._axis_targets(custom, "Y"), [104])

    def test_end_print_relative_lift_uses_gcode_position_with_active_mesh(self):
        printer = self._motion_printer(60, park_dz=1)
        printer["bed_mesh"] = {"profile_name": "auto"}
        printer["toolhead"]["position"]["z"] = 60.056863

        commands = execute_macro_chain(
            MOTION_MACROS, "END_PRINT", printer=printer)

        self.assertEqual(self._axis_targets(commands, "Z"), [61])

    def test_terminal_motion_macros_clamp_requested_xy(self):
        cases = (
            ("PAUSE", {"X": 999, "Y": -999}),
            ("M600", {"X": 999, "Y": -999}),
            ("CANCEL_PRINT", {"REASON": "USER"}),
            ("END_PRINT", None),
        )
        for entry, params in cases:
            with self.subTest(entry=entry):
                printer = self._motion_printer(100)
                client = printer["gcode_macro _CLIENT_VARIABLE"]
                client["park_at_cancel_x"] = 999
                client["park_at_cancel_y"] = -999
                client["custom_park_x"] = 999
                client["custom_park_y"] = -999
                commands = execute_macro_chain(
                    MOTION_MACROS, entry, printer=printer, params=params)

                self.assertEqual(
                    self._axis_targets(commands, "X"), [110])
                self.assertEqual(
                    self._axis_targets(commands, "Y"), [-110])

    def test_terminal_motion_macros_do_not_move_unhomed_axes(self):
        for entry in ("PAUSE", "M600", "CANCEL_PRINT", "END_PRINT"):
            with self.subTest(entry=entry):
                commands = execute_macro_chain(
                    MOTION_MACROS, entry,
                    printer=self._motion_printer(100, homed=""),
                    params={"REASON": "USER"}
                    if entry == "CANCEL_PRINT" else None)

                self.assertFalse(any(
                    command.split()[0] == "G1" for command in commands))

    def test_pause_park_uses_minimum_lift_and_reachable_z_ceiling(self):
        limits = macro_status(BASE, "MOVE_SAFE")
        cases = (
            (10, 230, 0, 50),
            (35, 230, 0, 50),
            (45, 230, 0, 55),
            (150, 230, 0, 160),
            (215, 230, 0, 220),
            (195, 210, 0, 200),
            (215, 230, 2, 218),
        )
        for current, axis_max, offset, expected in cases:
            with self.subTest(current=current, axis_max=axis_max,
                              offset=offset):
                result = render_macro(
                    CLIENT, "_TOOLHEAD_PARK_PAUSE_CANCEL", printer={
                        "gcode_macro _CLIENT_VARIABLE": {},
                        "gcode_macro MOVE_SAFE": limits,
                        "configfile": {"settings": {
                            "pause_resume": {"recover_velocity": 50},
                            "printer": {"kinematics": "cartesian"},
                        }},
                        "mod_params": {"variables": {"safe_z": 10}},
                        "gcode_move": {
                            "homing_origin": {"z": offset},
                            "gcode_position": {"z": current},
                            "absolute_coordinates": True,
                        },
                        "toolhead": {
                            "axis_maximum": {"z": axis_max},
                            "cone_start_z": axis_max,
                            "homed_axes": "xyz",
                        },
                    }, params={"Z_MIN": 50})

                self.assertIn("G1 Z%.1f F900" % expected, result.commands)

    def test_z_adjust_uses_current_homing_origin(self):
        result = render_macro(
            BASE, "SET_GCODE_OFFSET",
            printer={
                "mod_params": {"variables": {"z_offset": 0.1}},
                "gcode_move": {"homing_origin": {"z": 0.25}},
                "gcode_macro _CHECK_BED_MESH": macro_status(BASE, "_CHECK_BED_MESH"),
            },
            params={"Z_ADJUST": -0.01}, rawparams="Z_ADJUST=-0.01")

        self.assertEqual(result.commands, (
            "_SET_GCODE_OFFSET Z_ADJUST=-0.01",
            'SET_MOD PARAM="z_offset" VALUE=\'0.24\'',
        ))

    def test_move_safe_clamps_absolute_targets_to_shared_limits(self):
        limits = macro_status(BASE, "MOVE_SAFE")
        result = render_macro(BASE, "MOVE_SAFE", printer={
            "gcode_macro MOVE_SAFE": limits,
            "toolhead": {
                "axis_maximum": {"z": 220},
                "position": {"x": 0, "y": 0, "z": 0},
            },
        }, params={"X": 999, "Y": -999, "Z": 999, "ABSOLUTE": 1,
                   "F": 6000})

        self.assertEqual(result.commands, (
            "SAVE_GCODE_STATE NAME=_client_movement",
            "G90",
            "G1 X110.0 Y-110.0 Z210.0  F6000",
            "RESTORE_GCODE_STATE NAME=_client_movement",
        ))

    def test_move_safe_relative_targets_ignore_bed_mesh_transform(self):
        limits = macro_status(BASE, "MOVE_SAFE")
        cases = (
            ("unloaded", "", 60.0),
            ("loaded", "auto", 60.056863),
        )
        for label, profile, physical_z in cases:
            with self.subTest(mesh=label):
                result = render_macro(BASE, "MOVE_SAFE", printer={
                    "gcode_macro MOVE_SAFE": limits,
                    "bed_mesh": {"profile_name": profile},
                    "gcode_move": {
                        "gcode_position": {"x": 10, "y": 20, "z": 60},
                    },
                    "toolhead": {
                        "axis_maximum": {"z": 230},
                        "position": {"x": 10, "y": 20, "z": physical_z},
                    },
                }, params={"X": 1, "Y": -2, "Z": -1, "F": 6000})

                self.assertEqual(self._axis_targets(result.commands, "X"), [11])
                self.assertEqual(self._axis_targets(result.commands, "Y"), [18])
                self.assertEqual(self._axis_targets(result.commands, "Z"), [59])
                assert_order(self, result.commands, (
                    "SAVE_GCODE_STATE NAME=_client_movement",
                    "G90",
                    "G1 X11.0 Y18.0 Z59.0  F6000",
                    "RESTORE_GCODE_STATE NAME=_client_movement",
                ))

    def test_move_safe_relative_clamp_never_reverses_or_extends_a_move(self):
        limits = macro_status(BASE, "MOVE_SAFE")

        def targets(position, deltas):
            commands = render_macro(BASE, "MOVE_SAFE", printer={
                "gcode_macro MOVE_SAFE": limits,
                "gcode_move": {"gcode_position": position},
                "toolhead": {"axis_maximum": {"z": 230}},
            }, params=deltas).commands
            return {axis: self._axis_targets(commands, axis)
                    for axis in "XYZ"}

        self.assertEqual(
            targets({"x": 115, "y": -115, "z": 225},
                    {"X": 5, "Y": -5, "Z": 5}),
            {"X": [], "Y": [], "Z": []})
        self.assertEqual(
            targets({"x": 109, "y": -109, "z": 217},
                    {"X": 5, "Y": -5, "Z": 5}),
            {"X": [110], "Y": [-110], "Z": [220]})
        self.assertEqual(
            targets({"x": 115, "y": 0, "z": 225},
                    {"X": -2, "Z": -1}),
            {"X": [], "Y": [], "Z": []})
        self.assertEqual(
            targets({"x": 115, "y": 0, "z": 225},
                    {"X": -10, "Z": -10}),
            {"X": [105], "Y": [], "Z": [215]})

    def test_smart_park_uses_fallback_and_rejects_unhomed_motion(self):
        machine = MacroMachine(position=(0., 0., 5., 40.))
        machine.run("SMART_PARK")
        self.assertEqual(machine.position[:3], (110., 100., 10.))
        for position, _ in machine.motion.toolhead.moves:
            if position[:2] != [0., 0.]:
                self.assertGreaterEqual(position[2], 10.)
        self.assertFalse(machine.pending)
        machine.motion.toolhead.homed_axes = "xy"
        before = machine.position
        with self.assertRaises(MacroActionError):
            machine.run("SMART_PARK")
        self.assertEqual(machine.position, before)

    def test_pause_and_resume_publish_recovery_markers_around_base_calls(self):
        pause = execute_macro_chain(((CLIENT, "PAUSE"), (CLIENT, "_CLIENT_PAUSE")), "PAUSE", printer={
            "resurrection": {"supports_pause_markers": True},
            "gcode_macro _CLIENT_VARIABLE": {},
            "toolhead": {"extruder": "extruder"},
            "extruder": {"target": 215, "can_extrude": True},
            "heater_bed": {"target": 65},
            "mod_params": {"variables": {"pause_z_min": 50}},
            "pause_resume": {"is_paused": False},
        })
        resume = render_macro(CLIENT, "RESUME", printer={
            "resurrection": {"supports_pause_markers": True},
            "gcode_macro _CLIENT_VARIABLE": {},
            "configfile": {"settings": {
                "pause_resume": {"recover_velocity": 50},
            }},
            "mod_params": {"variables": {"filament_switch_sensor": False}},
            "toolhead": {"extruder": "extruder", "homed_axes": "xyz"},
            "extruder": {"can_extrude": True},
            "idle_timeout": {"state": "READY"},
            "pause_resume": {"is_paused": True},
        })

        assert_order(self, pause, (
            "PAUSE_BASE", "_RESURRECTION_PAUSE",
            "_TOOLHEAD_PARK_PAUSE_CANCEL   Z_MIN=50.0",
        ))
        self.assertIn(
            "SET_GCODE_VARIABLE MACRO=RESUME VARIABLE=last_bed_temp "
            "VALUE=\"{'restore': True, 'temp': 65}\"", pause)
        assert_order(self, resume.commands, (
            "_CLIENT_EXTRUDE", "RESUME_BASE VELOCITY=50",
            "_RESURRECTION_RESUME",
        ))

    def test_idle_resume_restores_bed_homes_then_restores_nozzle(self):
        result = render_macro(
            CLIENT, "RESUME",
            variables={
                "last_extruder_temp": {"restore": True, "temp": 215},
                "last_bed_temp": {"restore": True, "temp": 65},
                "restore_idle_timeout": 600,
            },
            printer={
                "resurrection": {"supports_pause_markers": False},
                "gcode_macro _CLIENT_VARIABLE": {},
                "configfile": {"settings": {
                    "pause_resume": {"recover_velocity": 50},
                }},
                "mod_params": {"variables": {
                    "filament_switch_sensor": False,
                }},
                "toolhead": {"extruder": "extruder", "homed_axes": ""},
                "extruder": {"can_extrude": False},
                "idle_timeout": {"state": "IDLE"},
                "pause_resume": {"is_paused": True},
            })

        assert_order(self, result.commands, (
            "_CONTEXT_BEGIN TYPE=resume",
            "_WAIT_TEMPERATURE CMD=M140 VALUE=65 BELOW=2 ABOVE=3",
            "_CONTEXT_STATE NAME=HOMING",
            "G28",
            "_WAIT_TEMPERATURE CMD=M104 VALUE=215 BELOW=2 ABOVE=3",
            "_CONTEXT_END",
            "SET_IDLE_TIMEOUT TIMEOUT=600",
            "_CLIENT_EXTRUDE",
            "RESUME_BASE VELOCITY=50",
        ))

    def test_homed_resume_restores_cooled_bed_and_nozzle(self):
        result = render_macro(
            CLIENT, "RESUME",
            variables={
                "last_extruder_temp": {"restore": True, "temp": 230},
                "last_bed_temp": {"restore": True, "temp": 80},
            },
            printer={
                "gcode_macro _CLIENT_VARIABLE": {},
                "configfile": {"settings": {
                    "pause_resume": {"recover_velocity": 50}}},
                "mod_params": {"variables": {
                    "filament_switch_sensor": False}},
                "toolhead": {"extruder": "extruder", "homed_axes": "xyz"},
                "extruder": {"can_extrude": False},
                "pause_resume": {"is_paused": True},
            })

        assert_order(self, result.commands, (
            "_WAIT_TEMPERATURE CMD=M140 VALUE=80 BELOW=2 ABOVE=3",
            "_WAIT_TEMPERATURE CMD=M104 VALUE=230 BELOW=2 ABOVE=3",
            "RESUME_BASE VELOCITY=50",
        ))
        self.assertNotIn("G28", result.commands)

    def test_resume_without_filament_reports_error_before_recovery(self):
        result = render_macro(
            CLIENT, "RESUME",
            variables={
                "last_extruder_temp": {"restore": True, "temp": 230},
                "last_bed_temp": {"restore": True, "temp": 80},
            },
            printer={
                "gcode_macro _CLIENT_VARIABLE": {
                    "runout_sensor": "filament_switch_sensor e0_sensor"},
                "configfile": {"settings": {
                    "pause_resume": {"recover_velocity": 50}}},
                "mod_params": {"variables": {
                    "filament_switch_sensor": True}},
                "filament_switch_sensor e0_sensor": {
                    "enabled": True, "filament_detected": False},
                "toolhead": {"extruder": "extruder", "homed_axes": ""},
                "extruder": {"can_extrude": False},
                "pause_resume": {"is_paused": True},
            })

        self.assertIn(
            '_RESUME_REJECTED MSG="No filament detected. '
            'Load filament and press Resume."', result.commands)
        self.assertFalse(any(command.startswith((
            "_WAIT_TEMPERATURE", "G28", "RESUME_BASE", "SET_IDLE_TIMEOUT"))
            for command in result.commands))
        with self.assertRaisesRegex(MacroActionError,
                                    "No filament detected"):
            render_macro(CLIENT, "_RESUME_REJECTED", params={
                "MSG": "No filament detected. Load filament and press Resume."})

    def test_resume_without_saved_nozzle_target_stays_paused_when_cold(self):
        result = render_macro(
            CLIENT, "RESUME",
            variables={
                "last_extruder_temp": {"restore": False, "temp": 0},
                "last_bed_temp": {"restore": False, "temp": 0},
            },
            printer={
                "gcode_macro _CLIENT_VARIABLE": {},
                "configfile": {"settings": {
                    "pause_resume": {"recover_velocity": 50}}},
                "mod_params": {"variables": {
                    "filament_switch_sensor": False}},
                "toolhead": {"extruder": "extruder", "homed_axes": ""},
                "extruder": {"can_extrude": False},
                "pause_resume": {"is_paused": True},
            })

        self.assertIn(
            '_RESUME_REJECTED MSG="Extruder is not hot enough. '
            'Heat it and press Resume."', result.commands)
        self.assertNotIn("G28", result.commands)
        self.assertFalse(any(command.startswith("_WAIT_TEMPERATURE")
                             for command in result.commands))

    def test_m600_inherits_pause_minimum_without_overriding_it(self):
        result = render_macro(BASE, "M600", params={"X": 10, "Y": 20})

        self.assertEqual(result.commands[0], "PAUSE X=10.0 Y=20.0")

    def test_usb_prepare_blocks_printing_and_preserves_confirmed_identity(self):
        idle = render_macro(
            FIRMWARE, "PREPARE_USB",
            printer={"idle_timeout": {"state": "Ready"}})
        confirm = render_macro(
            FIRMWARE, "_PREPARE_USB_CONFIRM",
            params={"FORMAT": "fat32", "DEVICE": "sda", "ID": 42})

        self.assertEqual(
            idle.commands, ('RUN_SHELL_COMMAND CMD=zusb PARAMS="prompt"',))
        self.assertIn(
            'RESPOND TYPE=command MSG="action:prompt_footer_button Erase and '
            'format|_PREPARE_USB_EXECUTE FORMAT=FAT32 DEVICE=sda ID=42|error"',
            confirm.commands)
        with self.assertRaisesRegex(
                MacroActionError, "unavailable while printing"):
            render_macro(
                FIRMWARE, "PREPARE_USB",
                printer={"idle_timeout": {"state": "Printing"}})


class StartPrintExecutionTest(unittest.TestCase):
    """Executes the full _START_PRINT chain to fixate its mesh contract."""

    def test_leveling_branch_selects_exactly_one_mesh_result(self):
        cases = (
            ({"zskip_leveling": True}, None, "auto"),
            ({"zskip_leveling": True, "use_kamp": True}, None, "auto"),
            ({"zskip_leveling": True, "print_leveling": True}, None, "auto"),
            ({"zforce_kamp": True}, ("default", True), "default"),
            ({"use_kamp": True}, ("default", True), "default"),
            ({"use_kamp": True, "mesh": "PLA_profile"}, ("default", True), "default"),
            ({"zforce_kamp": True, "mesh": "PLA_profile"}, ("default", True), "default"),
            ({"zforce_kamp": True, "zforce_leveling": True}, ("default", False), "default"),
            ({"zforce_leveling": True}, ("default", False), "default"),
            ({"zforce_leveling": True, "mesh": "auto"}, ("auto", False), "auto"),
            ({"zforce_leveling": True, "mesh": "PLA_profile"}, ("PLA_profile", False), "PLA_profile"),
            ({"print_leveling": True, "mesh": "auto"}, ("auto", False), "auto"),
            ({"print_leveling": True}, ("default", False), "default"),
            ({"mesh": "PLA_profile"}, None, "PLA_profile"),
            ({"mesh": "missing"}, ("missing", False), "missing"),
            ({"mesh": "auto", "profiles": (), "profile_name": ""}, ("auto", False), "auto"),
            ({"profile_name": ""}, ("auto", False), "auto"),
            ({"profile_name": "", "display": 0}, ("default", False), "default"),
            ({}, None, "auto"),
        )
        for scenario, generated, loaded in cases:
            with self.subTest(scenario=scenario):
                machine = MacroMachine.start(**scenario)
                self.assertEqual(machine.mesh["profile_name"], loaded)
                actual = [(profile, adaptive) for profile, _, adaptive, _ in machine.calibrations]
                self.assertEqual(actual, [generated] if generated else [])
                self.assertEqual(machine.printer["gcode_macro _START_PRINT"]["zmesh_generated"],
                                 generated[0] if generated else "")
                for _, height, _, _ in machine.calibrations:
                    self.assertEqual(height, 10.)

    def test_bed_mesh_validation_protects_only_reused_profiles(self):
        for scenario in ({"use_kamp": True}, {"zforce_leveling": True}, {"mesh": "missing"}):
            with self.subTest(scenario=scenario):
                machine = MacroMachine.start(mesh_validation=True, **scenario)
                self.assertFalse(machine.validations)
        cleared = MacroMachine.start(mesh="PLA_profile", mesh_validation=True, validation_clear=True)
        self.assertEqual(cleared.cleanings, 1)
        self.assertEqual(cleared.validations, [("PLA_profile", 0, 150.)])
        for flags in ({}, {"use_kamp": True}, {"print_leveling": True}):
            with self.subTest(flags=flags):
                reused = MacroMachine.start(mesh_validation=True, zskip_leveling=True, **flags)
                self.assertEqual(reused.validations, [("auto", 1, 245.)])
                self.assertEqual(reused.cleanings, 0)
                self.assertFalse(reused.calibrations)

    def test_skip_leveling_without_any_profile_warns_and_skips_validation(self):
        # Nothing is generated and no profile is active: the print must
        # continue without mesh compensation, say so loudly, and skip the
        # validation preparation entirely instead of heating for a check
        # that could only discover its own absence.
        bare = run_start_print(
            zskip_leveling=True, profiles=(), profile_name="",
            mesh_validation=True, validation_clear=True)
        assert_order(self, bare, (
            '_CONTEXT_STATE NAME="SKIPPING LEVELING"',
            'RESPOND PREFIX="warn" MSG="No bed mesh profile is loaded. '
            'Printing without bed mesh compensation. Check if '
            'SKIP_LEVELING is intentional."',
            'RESPOND PREFIX="//" MSG="Bed Mesh Validation Protection is '
            'skipped because no bed mesh profile is loaded."',
            "_WAIT_TEMPERATURE CMD=M140 VALUE=80.0 BELOW=2 ABOVE=5",
            "_WAIT_TEMPERATURE CMD=M104 VALUE=245.0",
        ))
        self.assertFalse(any(
            command.startswith("_CHECK_BED_MESH") for command in bare))
        self.assertNotIn(
            "_WAIT_TEMPERATURE CMD=M104 VALUE=245.0 BELOW=5 ABOVE=5", bare)
        self.assertNotIn(
            "CLEAR_NOZZLE EXTRUDER_TEMP=245.0 BED_TEMP=80.0", bare)
        self.assertNotIn(
            'RESPOND PREFIX="//" MSG="Bed Mesh Validation Protection is '
            'enabled and will run after heating."', bare)
        self.assertIn(mesh_generated_publish(""), bare)

        # The missing-profile warning is a property of printing without a
        # mesh, not of the validation setup, and fires unconditionally.
        unguarded = run_start_print(
            zskip_leveling=True, profiles=(), profile_name="")
        self.assertTrue(any(
            command.startswith(
                'RESPOND PREFIX="warn" MSG="No bed mesh profile is loaded')
            for command in unguarded))

    def test_skip_leveling_loads_requested_profile_without_generating(self):
        # SKIP_LEVELING suppresses generation only. A requested profile is
        # still loaded over the standing one and, being loaded rather than
        # generated, stays under the validation protection.
        loaded = run_start_print(
            zskip_leveling=True, mesh="PLA_profile", mesh_validation=True)
        assert_order(self, loaded, (
            "BED_MESH_PROFILE LOAD=PLA_profile",
            "_WAIT_TEMPERATURE CMD=M104 VALUE=245.0 BELOW=5 ABOVE=5",
            "_CHECK_BED_MESH_AFTER_HEATING",
        ))
        self.assertFalse(any(
            command.startswith("BED_MESH_CALIBRATE") for command in loaded))
        self.assertIn(mesh_generated_publish(""), loaded)

        # A requested profile that does not exist cannot be generated under
        # skip; the standing profile stays in effect with an explicit warn.
        missing = run_start_print(
            zskip_leveling=True, mesh="missing", mesh_validation=True)
        self.assertIn(
            'RESPOND PREFIX="warn" MSG="Requested bed mesh \'missing\' '
            'not found. SKIP_LEVELING prevents generating a new one."',
            missing)
        self.assertEqual(mesh_actions(missing), ())
        assert_order(self, missing, (
            "_WAIT_TEMPERATURE CMD=M104 VALUE=245.0 BELOW=5 ABOVE=5",
            "_CHECK_BED_MESH_AFTER_HEATING",
        ))

        # And when nothing else is loaded either, the print runs without a
        # mesh and skips the validation preparation entirely.
        bare = run_start_print(
            zskip_leveling=True, mesh="missing", mesh_validation=True,
            profiles=(), profile_name="")
        self.assertFalse(any(
            command.startswith(("_CHECK_BED_MESH", "BED_MESH"))
            for command in bare))
        self.assertNotIn(
            "_WAIT_TEMPERATURE CMD=M104 VALUE=245.0 BELOW=5 ABOVE=5", bare)
        self.assertIn(
            'RESPOND PREFIX="//" MSG="Bed Mesh Validation Protection is '
            'skipped because no bed mesh profile is loaded."', bare)

    def test_contact_heat_runs_after_parking_and_mesh_preparation(self):
        for use_kamp in (False, True):
            with self.subTest(use_kamp=use_kamp):
                machine = MacroMachine.start(
                    seal_nozzle_on_heat=True, use_kamp=use_kamp,
                    disable_priming=False, nozzle_contact_check=True,
                    mesh_validation=True, weight_check=True)
                parked = (110., 100.) if use_kamp else (110., 110.)
                if use_kamp:
                    self.assertEqual(machine.seals[-1][0], parked)
                    self.assertEqual(machine.seals[-1][3], 80.)
                else:
                    self.assertFalse(machine.seals)
                self.assertEqual(machine.position[:2], parked)
                self.assertTrue(machine.printer["gcode_macro _START_PRINT"]["print_started"])
                self.assertEqual(machine.printer["operation_context"]["current_state"], "PRINTING")
                self.assertEqual(len(machine.validations), int(not use_kamp))

    def test_final_tare_is_only_needed_without_mesh_preparation(self):
        for scenario, expected in (
                ({}, True),
                ({"use_kamp": True}, False),
                ({"zforce_leveling": True}, False),
                ({"mesh_validation": True}, False),
                ({"mesh_validation": True, "validation_clear": True}, False),
                ({"zskip_leveling": True, "profiles": (), "profile_name": "",
                  "mesh_validation": True}, True)):
            with self.subTest(scenario=scenario):
                commands = run_start_print(weight_check=True, **scenario)
                final = commands[commands.index("M104 S245.0"):]
                self.assertEqual(final.count("LOAD_CELL_TARE"), int(expected))
                if expected:
                    assert_order(self, final, (
                        "M104 S245.0", "LOAD_CELL_TARE",
                        "_NOZZLE_SEAL_TAKE TEMP=245.0"))
        seal_only = run_start_print(seal_nozzle_on_heat=True)
        self.assertIn("LOAD_CELL_TARE", seal_only)
        contact_only = run_start_print(nozzle_contact_check=True)
        self.assertNotIn("LOAD_CELL_TARE", contact_only)

    def test_contact_heat_leaves_zero_target_and_default_parking_paths_available(self):
        _, zero = run_headless_start_print(
            {"EXTRUDER_TEMP": 0, "BED_TEMP": 80},
            use_kamp=True, seal_nozzle_on_heat=True)
        default = run_start_print(use_kamp=True)

        for commands in (zero, default):
            self.assertIn("SMART_PARK", commands)
            self.assertNotIn("PROBE", commands)
        self.assertIn("_WAIT_TEMPERATURE CMD=M104 VALUE=0.0", zero)
        self.assertIn("_WAIT_TEMPERATURE CMD=M104 VALUE=245.0", default)

    def test_parking_and_priming_follow_the_leveling_mode(self):
        for scenario, expected in (
                ({"use_kamp": True}, (True, (110., 100., 10.))),
                ({"display": 0, "use_kamp": True}, (True, (110., 110., 10.))),
                ({}, (False, (110., 110., 10.))),
                ({"zskip_leveling": True, "use_kamp": True}, (False, (110., 110., 10.)))):
            with self.subTest(scenario=scenario):
                machine = MacroMachine.start(disable_priming=False, **scenario)
                self.assertEqual(machine.purges, [expected])
        machine = MacroMachine.start(use_kamp=True, disable_priming=True)
        self.assertFalse(machine.purges)

    def test_start_print_custom_park_is_used_before_and_after_validation(self):
        for display in (0, 1, 2, 3):
            for requested, expected in (((103., 104.), (103., 104.)),
                                        ((999., -999.), (110., -110.))):
                with self.subTest(display=display, requested=requested):
                    printer = start_print_state(display=display, mesh_validation=True)
                    printer["gcode_macro _CLIENT_VARIABLE"].update(
                        custom_park_x=requested[0], custom_park_y=requested[1])
                    commands = execute_macro_chain(
                        START_PRINT_EXECUTION_CHAIN, "_START_PRINT", printer=printer)
                    positions = []
                    for command in commands:
                        if command.startswith("MOVE_PHYSICAL X="):
                            args = dict(token.split("=", 1) for token in command.split()[1:])
                            if "Y" in args and float(args["F"]) == 6000:
                                positions.append((float(args["X"]), float(args["Y"])))
                    self.assertEqual(positions, [expected, expected])

    def test_wild_bill_is_selected_for_non_kamp_priming(self):
        commands = run_start_print(
            zclear="_CLEAR5", disable_priming=False)
        self.assertIn("_CLEAR5", commands)
        self.assertNotIn("_CLEAR1", commands)

        schrader = run_start_print(
            zclear="_CLEAR4", disable_priming=False)
        self.assertIn("_CLEAR4", schrader)
        self.assertNotIn("_CLEAR5", schrader)

    def test_wild_bill_purges_with_bounded_moves_and_restores_gcode_state(self):
        printer = {
            "exclude_object": {"objects": [{"polygon": [
                [-80, -60], [-40, -60], [-40, -20], [-80, -20]]}]},
            "configfile": {"settings": {"extruder": {
                "filament_diameter": 1.75}}},
            "mod_params": {"variables": {"safe_z": 10}},
            "gcode_macro MOVE_SAFE": macro_status(BASE, "MOVE_SAFE"),
            "toolhead": {"axis_maximum": {"z": 230}},
        }
        result = render_macro(BASE, "_CLEAR5", printer=printer)
        commands = result.commands
        self.assertEqual(commands[0], "SAVE_GCODE_STATE NAME=wild_bill_state")
        self.assertEqual(commands[-1], "RESTORE_GCODE_STATE NAME=wild_bill_state")
        assert_order(self, commands, (
            "G0 Z10.0 F18000",
            "G0 X-85.0 Y-90.0 F18000",
            "G0 Z0.3 F18000",
        ))
        purges = [command for command in commands if " E15.0 " in command]
        self.assertEqual(len(purges), 2)
        self.assertTrue(purges[0].startswith("G1 X-45.0 E15.0 F"))
        self.assertTrue(purges[1].startswith("G1 X-85.0 E15.0 F"))
        self.assertAlmostEqual(float(purges[0].split(" F")[1]), 1330.4,
                               delta=1)
        self.assertIn("G1 E-0.5 F2100", commands)
        self.assertIn("G2 X-77.0 Y-89.2 I4 J0 F9000", commands)
        self.assertNotIn("M106 S255", commands)

        printer["exclude_object"]["objects"] = [{"polygon": [
            [105, 105], [110, 105], [110, 110], [105, 110]]}]
        edge = render_macro(BASE, "_CLEAR5", printer=printer).commands
        self.assertIn("G0 X70.0 Y75.0 F18000", edge)
        self.assertIn("G2 X78.0 Y75.8 I4 J0 F9000", edge)

        printer["exclude_object"]["objects"] = [{"polygon": [
            [-110, -110], [-100, -110], [-100, -100], [-110, -100]]}]
        front = render_macro(BASE, "_CLEAR5", printer=printer).commands
        self.assertIn("G0 X-110.0 Y-110.0 F18000", front)

        printer["exclude_object"]["objects"] = []
        fallback = render_macro(BASE, "_CLEAR5", printer=printer).commands
        self.assertIn("G0 X-20.0 Y-110.0 F18000", fallback)

        printer["gcode_macro MOVE_SAFE"].update(
            x_min=-60, x_max=60, y_min=-55, y_max=65,
            z_min=1, z_max_margin=15)
        printer["toolhead"]["axis_maximum"]["z"] = 25
        printer["mod_params"]["variables"]["safe_z"] = 20
        bounded = render_macro(BASE, "_CLEAR5", printer=printer).commands
        self.assertIn("G0 X-20.0 Y-55.0 F18000", bounded)
        self.assertIn("G0 Z10.0 F18000", bounded)
        self.assertIn("G0 Z1.0 F18000", bounded)

        printer["exclude_object"]["objects"] = [{"polygon": [
            [105, 105], [110, 105], [110, 110], [105, 110]]}]
        bounded_edge = render_macro(BASE, "_CLEAR5", printer=printer).commands
        self.assertIn("G0 X20.0 Y60.2 F18000", bounded_edge)
        self.assertIn("G2 X28.0 Y61.0 I4 J0 F9000", bounded_edge)

        printer["gcode_macro MOVE_SAFE"].update(x_min=0, x_max=30)
        with self.assertRaisesRegex(MacroActionError, "purge geometry"):
            render_macro(BASE, "_CLEAR5", printer=printer)

    def test_lifecycle_publishes_flags_and_sets_cooldown_target(self):
        for temperature in (25., 200., 245.):
            with self.subTest(temperature=temperature):
                machine = MacroMachine.start(extruder_temperature=temperature)
                self.assertEqual(machine.park_targets, (150., 80.))
                self.assertEqual(machine.printer["extruder"]["target"], 245.)
                self.assertEqual(machine.printer["heater_bed"]["target"], 80.)
                start = machine.printer["gcode_macro _START_PRINT"]
                self.assertTrue(start["print_active"])
                self.assertTrue(start["print_started"])
                self.assertEqual(machine.contexts, ["print"])
                self.assertEqual(machine.printer["operation_context"]["current_state"], "PRINTING")
                self.assertEqual(machine.position[:3], (110., 110., 10.))

    def test_chamber_light_is_shared_by_print_and_recovery_preparation(self):
        for mode in ("PRINT_ONLY", "AT_BOOT", "MANUAL"):
            with self.subTest(mode=mode):
                printer = start_print_state(chamber_light_mode=mode)
                prepare = render_macro(BASE, "_START_PRINT_PREPARE", printer=printer)
                recovery = render_macro(BASE, "_START_PRINT_PREPARE", printer=printer,
                                        params={"SKIP_SKEW": 1})
                normal = run_start_print(chamber_light_mode=mode)
                expected = int(mode == "PRINT_ONLY")
                self.assertEqual(prepare.commands.count("LED_ON"), expected)
                self.assertEqual(recovery.commands.count("LED_ON"), expected)
                self.assertEqual(normal.count("LED_ON"), expected)
                cancel = "UPDATE_DELAYED_GCODE ID=_RESTORE_CHAMBER_LIGHT DURATION=0"
                for commands in (prepare.commands, recovery.commands, normal):
                    self.assertEqual(commands.count(cancel), expected)
                    if expected:
                        assert_order(self, commands, (cancel, "LED_ON"))

    def test_queued_chamber_light_restore_does_not_turn_off_active_print(self):
        printer = start_print_state(chamber_light_mode="PRINT_ONLY")
        printer["gcode_macro _START_PRINT"]["print_active"] = False
        # The delayed script is rendered before it obtains the G-code mutex.
        queued = render_macro(BASE, "_RESTORE_CHAMBER_LIGHT",
                              section="delayed_gcode", printer=printer)
        self.assertEqual(tuple(queued.commands), ("_RESTORE_CHAMBER_LIGHT_STATE",))
        # The recovery finishes while that script is waiting for the mutex.
        printer["gcode_macro _START_PRINT"]["print_active"] = True
        result = render_macro(BASE, queued.commands[0], printer=printer)
        self.assertFalse(result.commands)

    def test_boot_chamber_light_restore_respects_current_mode(self):
        for mode, active, expected in (
                ("PRINT_ONLY", False, ("_SET_LED LED=chamber_light WHITE=0 SYNC=0",)),
                ("PRINT_ONLY", True, ()),
                ("AT_BOOT", False, ("_SET_LED LED=chamber_light WHITE=0.5 SYNC=0",)),
                ("AT_BOOT", True, ("_SET_LED LED=chamber_light WHITE=0.5 SYNC=0",)),
                ("MANUAL", False, ()), ("MANUAL", True, ())):
            with self.subTest(mode=mode, active=active):
                printer = start_print_state(chamber_light_mode=mode)
                printer["gcode_macro _START_PRINT"]["print_active"] = active
                printer["mod_params"]["variables"]["chamber_light"] = 50
                result = render_macro(BASE, "_RESTORE_CHAMBER_LIGHT_STATE",
                                      printer=printer)
                self.assertEqual(tuple(result.commands), expected)

    def test_environment_options_react_during_start(self):
        run = run_start_print(
            chamber_light_mode="PRINT_ONLY", midi_start="startup.mid",
            weight_check=True, load_zoffset=True)
        assert_order(self, run, (
            "LED_ON",
            "_SET_GCODE_OFFSET Z='0.1'",
            "M104 S245.0",
            "LOAD_CELL_TARE",
            "_WAIT_TEMPERATURE CMD=M104 VALUE=245.0",
            "PLAY_MIDI FILE=startup.mid",
        ))

        verified = run_start_print(check_md5=1, preparation_done=False)
        assert_order(self, verified, (
            '_CONTEXT_STATE NAME="CHECKING FILE"',
            "CHECK_MD5",
            "M140 S80.0",
        ))

    def test_prepare_aborts_when_the_filament_sensor_reports_runout(self):
        with self.assertRaises(MacroActionError):
            run_start_print(
                filament_switch_sensor=True, filament_detected=False)

        started = run_start_print(
            filament_switch_sensor=True, filament_detected=True)
        self.assertIn(
            "SET_GCODE_VARIABLE MACRO=_START_PRINT "
            "VARIABLE=print_started VALUE=True", started)

    def test_deprecated_zoffset_arguments_abort_the_print(self):
        for parameter, overrides in (
                ("SKIP_ZOFFSET", {"zskip_zoffset": True}),
                ("Z_OFFSET", {"zzoffset": 0.2})):
            with self.subTest(parameter=parameter):
                with self.assertRaises(MacroActionError):
                    run_start_print(**overrides)


class NozzleContactCheckTest(unittest.TestCase):
    """The parked nozzle must not already press on the bed at print start."""

    def test_a_loaded_parked_nozzle_cancels_the_print_before_heating_waits(self):
        for kamp in (False, True):
            with self.subTest(use_kamp=kamp):
                with self.assertRaises(MacroActionError):
                    run_start_print(
                        nozzle_contact_check=True, load_weight=1500,
                        use_kamp=kamp)

    def test_an_unloaded_nozzle_waits_for_the_load_to_settle_after_parking(self):
        for kamp in (False, True):
            with self.subTest(kamp=kamp):
                machine = MacroMachine(start_print_state(
                    nozzle_contact_check=True, load_weight=1300, use_kamp=kamp))
                machine.settled_weight = 40.
                machine.run("_START_PRINT")
                self.assertFalse(machine.cancelled)
                self.assertEqual(machine.printer["temperature_sensor weightValue"]["temperature"], 40.)
                self.assertTrue(machine.printer["gcode_macro _START_PRINT"]["print_started"])

    def test_the_check_can_be_disabled(self):
        commands = run_start_print(nozzle_contact_check=False, load_weight=2000)

        self.assertNotIn("WAIT TIME=1000", commands)

    def test_limit_is_the_shared_load_cell_threshold(self):
        def render(weight, limit=1200):
            return render_macro(
                BASE, "_CHECK_NOZZLE_CONTACT",
                printer={
                    "temperature_sensor weightValue": {"temperature": weight},
                    "mod_params": {"variables": {"weight_check_max": limit}},
                }).commands

        self.assertEqual(render(1199.0), ())
        self.assertEqual(render(2500.0, limit=3000), ())

        (command,) = render(1200.0)
        self.assertTrue(command.startswith("_RAISE_WITH_PRINT_CANCEL MSG="))
        self.assertIn("pressing on the bed (1200 g)", command)


class StartPrintDefaultMeshTest(unittest.TestCase):
    """Lifecycle of the persistent default mesh around _START_PRINT."""

    def test_boot_prepare_loads_the_persistent_auto_profile(self):
        result = render_macro(
            HEADLESS, "prepare_headless", section="delayed_gcode")

        self.assertEqual(result.commands, (
            "BED_MESH_CLEAR", "BED_MESH_PROFILE LOAD=auto"))

    def test_wrapper_preloads_auto_and_start_print_reuses_it(self):
        wrapper, full = run_headless_start_print(
            {"EXTRUDER_TEMP": 230, "BED_TEMP": 65})

        assert_order(self, wrapper, (
            "SET_FILAMENT_SENSOR SENSOR=e0_sensor ENABLE=0",
            "BED_MESH_CLEAR",
            "BED_MESH_PROFILE LOAD=auto",
            "_START_PRINT",
        ))
        self.assertNotIn("_BACKLIGHT", wrapper)
        # The pre-loaded persistent profile is the only mesh action in the
        # whole flow; _START_PRINT reuses it without calibrating.
        self.assertEqual(mesh_actions(full), ("BED_MESH_PROFILE LOAD=auto",))
        self.assertIn(mesh_generated_publish(""), full)

    def test_start_print_keeps_feather_eco_and_wakes_other_displays(self):
        params = {"EXTRUDER_TEMP": 230, "BED_TEMP": 65}
        feather, _ = run_headless_start_print(params, display=1)
        self.assertNotIn("_BACKLIGHT", feather)

        for display in (0, 2, 3):
            with self.subTest(display=display):
                wrapper, _ = run_headless_start_print(params, display=display)
                assert_order(self, wrapper, ("_BACKLIGHT", "_START_PRINT"))

    def test_first_print_without_auto_generates_the_persistent_profile(self):
        printer = start_print_state(profiles=("PLA_profile",), profile_name="")
        printer["gcode_macro START_PRINT"] = macro_status(
            HEADLESS, "START_PRINT", preparation_done=True)
        machine = MacroMachine(printer, wrapper=HEADLESS)
        machine.run("START_PRINT EXTRUDER_TEMP=230 BED_TEMP=65")
        self.assertEqual(machine.mesh["profile_name"], "auto")
        self.assertEqual(machine.calibrations[0][:3], ("auto", 10., False))
        self.assertEqual(machine.printer["gcode_macro _START_PRINT"]["zmesh_generated"], "auto")

    def test_feather_rebuild_override_drives_the_staged_request(self):
        for name, profile in ((None, "default"), ("auto", "auto")):
            with self.subTest(name=name):
                printer = start_print_state()
                printer["gcode_macro START_PRINT"] = macro_status(
                    HEADLESS, "START_PRINT", preparation_done=True,
                    feather_force_leveling=True, feather_mesh_name=name)
                machine = MacroMachine(printer, wrapper=HEADLESS)
                machine.run("START_PRINT EXTRUDER_TEMP=230 BED_TEMP=65 SKIP_LEVELING=1")
                self.assertEqual(machine.mesh["profile_name"], profile)
                self.assertEqual(machine.calibrations[0][:3], (profile, 10., False))
                self.assertEqual(len(machine.calibrations), 1)
                if name == "auto":
                    self.assertEqual(machine.mesh["profiles"]["auto_prev"], ("saved", "auto"))

    def test_skip_leveling_print_still_loads_the_requested_profile(self):
        wrapper, full = run_headless_start_print(
            {"EXTRUDER_TEMP": 230, "BED_TEMP": 65, "SKIP_LEVELING": 1,
             "MESH": "PLA_profile"})

        # The wrapper preloads the persistent default, then the explicit
        # slicer request wins without any calibration in between.
        self.assertEqual(mesh_actions(wrapper),
                         ("BED_MESH_PROFILE LOAD=auto",))
        self.assertEqual(mesh_actions(full), (
            "BED_MESH_PROFILE LOAD=auto",
            "BED_MESH_PROFILE LOAD=PLA_profile",
        ))

    def test_wrapper_preload_does_not_shadow_an_explicit_profile_request(self):
        wrapper, full = run_headless_start_print(
            {"EXTRUDER_TEMP": 230, "BED_TEMP": 65, "MESH": "PLA_profile"})

        self.assertEqual(mesh_actions(wrapper),
                         ("BED_MESH_PROFILE LOAD=auto",))
        self.assertEqual(mesh_actions(full), (
            "BED_MESH_PROFILE LOAD=auto",
            "BED_MESH_PROFILE LOAD=PLA_profile",
        ))

    def test_end_print_removes_only_the_temporary_default_profile(self):
        temporary = render_macro(HEADLESS, "_COMMON_END_PRINT", printer={
            "mod_params": {"variables": {"stop_motor": 0}},
            "bed_mesh": {"profile_name": "default"},
        })
        persistent = render_macro(HEADLESS, "_COMMON_END_PRINT", printer={
            "mod_params": {"variables": {"stop_motor": 0}},
            "bed_mesh": {"profile_name": "auto"},
        })

        assert_order(self, temporary.commands, (
            "BED_MESH_CLEAR", "BED_MESH_PROFILE REMOVE=default"))
        self.assertFalse(any(
            command.startswith("BED_MESH_PROFILE REMOVE")
            for command in persistent.commands))


class LevelingPreparationMacroTest(unittest.TestCase):
    @staticmethod
    def _printer(disable_cleaning=False):
        return {"mod_params": {"variables": {
            "safe_z": 10,
            "clear_cooldown_temp": 150.0,
            "disable_cleaning": disable_cleaning,
        }}}

    def test_uncleanable_nozzle_heats_under_managed_waits(self):
        for disabled, extruder, target in ((True, 240, 150.), (False, 140, 140.)):
            with self.subTest(disabled=disabled, extruder=extruder):
                printer = start_print_state()
                printer["mod_params"]["variables"]["disable_cleaning"] = disabled
                machine = MacroMachine(printer)
                machine.run("_PREPARE_LEVELING EXTRUDER_TEMP=%d BED_TEMP=80" % extruder)
                self.assertEqual(machine.cleanings, 0)
                self.assertEqual(machine.tares, 1)
                self.assertEqual(machine.printer["heater_bed"]["temperature"], 80.)
                self.assertEqual(machine.printer["extruder"]["temperature"], target)

    def test_mesh_calibration_tares_after_cleaning_and_before_probing(self):
        for macro, adaptive in (("_FULL_BED_LEVEL", False), ("KAMP", True)):
            for cleaning in (True, False):
                with self.subTest(macro=macro, cleaning=cleaning):
                    printer = start_print_state(profile_name="")
                    printer["mod_params"]["variables"]["disable_cleaning"] = not cleaning
                    printer["mod_params"]["variables"]["safe_z"] = 14.
                    machine = MacroMachine(printer)
                    machine.run(macro + " EXTRUDER_TEMP=240 BED_TEMP=80")
                    self.assertEqual(machine.cleanings, int(cleaning))
                    self.assertEqual(machine.calibrations, [
                        ("default", 14., adaptive, 2 if cleaning else 1)])
                    self.assertEqual(machine.printer["extruder"]["temperature"], 150.)
                    if not adaptive:
                        self.assertEqual(machine.position[:3], (100., 105., 14.))
                    if cleaning:
                        self.assertEqual(machine.probe_heights, [14., 14.])

    def test_nozzle_cleaning_restores_the_mesh_it_cleared(self):
        for profile in ("auto", ""):
            with self.subTest(profile=profile):
                machine = MacroMachine(start_print_state(profile_name=profile))
                machine.motion.run("SET_GCODE_OFFSET Z=-2\nG92 X20 Y30 Z5 E200\nG91\nM83")
                before = machine.motion.move.get_status()
                machine.run("CLEAR_NOZZLE EXTRUDER_TEMP=240 BED_TEMP=80")
                self.assertEqual(machine.mesh["profile_name"], profile)
                self.assertEqual(machine.mesh["profiles"]["auto"], ("saved", "auto"))
                self.assertEqual(machine.position[:3], (-20., 107., 10.))
                self.assertEqual(machine.probe_heights, [10., 10.])
                self.assertEqual(machine.fan, 0.)
                self.assertFalse(machine.contexts)
                status = machine.motion.move.get_status()
                for field in ("absolute_coordinates", "absolute_extrude",
                              "homing_origin", "speed_factor", "extrude_factor"):
                    self.assertEqual(status[field], before[field])
                self.assertEqual(status["gcode_position"].e, before["gcode_position"].e)

class FullBedLevelMacroTest(unittest.TestCase):
    """Preservation of the persistent auto mesh around recalibration."""

    @staticmethod
    def _printer(profiles=("auto",), display=1):
        return {
            "mod_params": {"variables": {"safe_z": 10, "display": display}},
            "bed_mesh": {"profile_name": "",
                         "profiles": {name: {} for name in profiles}},
        }

    def test_every_non_stock_display_preserves_the_previous_auto_mesh(self):
        for display in (1, 2, 3):
            with self.subTest(display=display):
                machine = MacroMachine(start_print_state(display=display))
                machine.run("_FULL_BED_LEVEL PROFILE=auto")
                self.assertEqual(machine.mesh["profiles"]["auto_prev"], ("saved", "auto"))
                self.assertNotEqual(machine.mesh["profiles"]["auto"], ("saved", "auto"))
                self.assertEqual(machine.mesh["profile_name"], "auto")

    def test_public_auto_level_commands_keep_their_display_profiles(self):
        for display, wrapper, profile in ((1, BASE, "auto"), (0, STOCK, "MESH_DATA")):
            with self.subTest(display=display):
                machine = MacroMachine(start_print_state(display=display), wrapper=wrapper)
                machine.run("AUTO_FULL_BED_LEVEL")
                self.assertEqual(machine.mesh["profile_name"], profile)
                self.assertEqual(machine.calibrations[0][:3], (profile, 10., False))
                self.assertEqual("auto_prev" in machine.mesh["profiles"], display != 0)

    def test_missing_auto_profile_does_not_touch_an_older_backup(self):
        for profiles in ((), ("auto_prev",)):
            with self.subTest(profiles=profiles):
                machine = MacroMachine(start_print_state(profiles=profiles, profile_name=""))
                machine.run("_FULL_BED_LEVEL PROFILE=auto")
                self.assertEqual(machine.mesh["profile_name"], "auto")
                self.assertEqual(machine.mesh["profiles"].get("auto_prev"),
                                 ("saved", "auto_prev") if profiles else None)

    def test_stock_display_and_other_profiles_are_not_preserved(self):
        for display, profile in ((0, "auto"), (1, "default"), (1, "PLA_profile"), (0, "MESH_DATA")):
            with self.subTest(display=display, profile=profile):
                machine = MacroMachine(start_print_state(display=display))
                machine.run("_FULL_BED_LEVEL PROFILE=" + profile)
                self.assertEqual(machine.mesh["profile_name"], profile)
                self.assertNotIn("auto_prev", machine.mesh["profiles"])
                self.assertEqual(machine.calibrations[0][:3], (profile, 10., False))

class BedMeshValidationMacroTest(unittest.TestCase):
    def test_heated_validation_retract_samples_the_extruder_at_call_time(self):
        # Rendering _START_PRINT samples the printer state once, before any
        # command executes; deferring the retract decision to this macro
        # makes it observe the extruder after the temperature wait.
        for can_extrude, retract in ((True, 1), (False, 0)):
            with self.subTest(can_extrude=can_extrude):
                result = render_macro(
                    BASE, "_CHECK_BED_MESH_AFTER_HEATING",
                    printer={"extruder": {"can_extrude": can_extrude}})

                self.assertEqual(
                    result.commands, ("_CHECK_BED_MESH RETRACT=%d" % retract,))

    MESH = (
        (0.01, 0.02, 0.03, 0.04, 0.05),
        (0.06, 0.07, 0.08, 0.09, 0.10),
        (0.11, 0.12, 0.13, 0.14, 0.15),
        (0.16, 0.17, 0.18, 0.19, 0.20),
        (0.21, 0.22, 0.23, 0.24, 0.25),
    )

    @staticmethod
    def _printer(mesh, mesh_min, mesh_max, profile="auto"):
        return {
            "mod_params": {"variables": {
                "safe_z": 10, "bed_mesh_validation_tolerance": 0.2}},
            "bed_mesh": {"profile_name": profile, "mesh_matrix": mesh,
                         "mesh_min": mesh_min, "mesh_max": mesh_max},
        }

    def test_without_loaded_profile_the_check_warns_and_probes_nothing(self):
        result = render_macro(BASE, "_CHECK_BED_MESH", printer=self._printer(
            self.MESH, [-100, -100], [100, 100], profile=""))

        assert_order(self, result.commands, (
            "_CONTEXT_BEGIN TYPE=mesh_validation",
            'RESPOND PREFIX="warn" MSG="Skipping bed mesh check; '
            'no mesh loaded."',
            "_CONTEXT_END",
        ))
        self.assertFalse(any(command.startswith((
            "_CHECK_BED_MESH_PROBE", "_CHECK_BED_MESH_VERIFY",
            "_CHECK_BED_MESH_HANDLE_FAIL")) for command in result.commands))

    def test_probes_edge_points_and_matches_them_to_mesh_cells(self):
        result = render_macro(
            BASE, "_CHECK_BED_MESH",
            printer=self._printer(self.MESH, [-100, -100], [100, 100]),
            params={"RETRACT": 1})

        # Edge points are expanded by 5mm; intermediate coordinates remain
        # on the original grid. The minimum-Y edge uses the first mesh row.
        self.assertEqual(
            tuple(command for command in result.commands
                  if command.startswith(("_CHECK_BED_MESH_PROBE",
                                         "_CHECK_BED_MESH_VERIFY"))),
            (
                "_CHECK_BED_MESH_PROBE X=-105 Y=50.0 RETRACT=1",
                "_CHECK_BED_MESH_VERIFY EXPECTED=0.16 TOLERANCE=0.2",
                "_CHECK_BED_MESH_PROBE X=-105 Y=-105 RETRACT=1",
                "_CHECK_BED_MESH_VERIFY EXPECTED=0.01 TOLERANCE=0.2",
                "_CHECK_BED_MESH_PROBE X=50.0 Y=-105 RETRACT=1",
                "_CHECK_BED_MESH_VERIFY EXPECTED=0.04 TOLERANCE=0.2",
                "_CHECK_BED_MESH_PROBE X=105 Y=-105 RETRACT=1",
                "_CHECK_BED_MESH_VERIFY EXPECTED=0.05 TOLERANCE=0.2",
                "_CHECK_BED_MESH_PROBE X=105 Y=50.0 RETRACT=1",
                "_CHECK_BED_MESH_VERIFY EXPECTED=0.2 TOLERANCE=0.2",
            ))
        assert_order(self, result.commands, (
            "SAVE_GCODE_STATE NAME=_check_bed_mesh",
            "RESTORE_GCODE_STATE NAME=_check_bed_mesh",
            "_CHECK_BED_MESH_HANDLE_FAIL COUNT=5 TOLERANCE=0.2",
        ))

    def test_probes_stay_within_the_physical_bed(self):
        result = render_macro(BASE, "_CHECK_BED_MESH", printer=self._printer(
            [[0.0] * 3 for _ in range(3)], [-120, -120], [120, 120]))

        probes = tuple(command for command in result.commands
                       if command.startswith("_CHECK_BED_MESH_PROBE"))
        self.assertEqual(len(probes), 5)
        for command in probes:
            coordinates = dict(
                token.split("=") for token in command.split()[1:3])
            for axis in ("X", "Y"):
                self.assertLessEqual(float(coordinates[axis]), 110)
                self.assertGreaterEqual(float(coordinates[axis]), -110)

    def test_verification_latches_failure_and_accumulates_deviation(self):
        def verify(diff_sum, tolerance):
            return render_macro(
                BASE, "_CHECK_BED_MESH_VERIFY",
                printer={
                    "configfile": {"config": {"probe": {"z_offset": 0.25}}},
                    "probe": {"last_z_result": 0.5},
                    "gcode_macro _CHECK_BED_MESH": macro_status(
                        BASE, "_CHECK_BED_MESH", probe_diff_sum=diff_sum),
                }, params={"EXPECTED": 0.5, "TOLERANCE": tolerance})

        # The expected height folds in the probe offset: 0.5 + 0.25 vs the
        # probed 0.5 leaves a 0.25mm deviation.
        self.assertEqual(verify(0, 0.3).commands, (
            "SET_GCODE_VARIABLE MACRO=_CHECK_BED_MESH "
            "VARIABLE='probe_diff_sum' VALUE=-0.25",
            "SET_GCODE_VARIABLE MACRO=_CHECK_BED_MESH "
            "VARIABLE='probe_abs_diff_sum' VALUE=0.25",
            "SET_GCODE_VARIABLE MACRO=_CHECK_BED_MESH VARIABLE=probe_diff_min VALUE=-0.25",
            "SET_GCODE_VARIABLE MACRO=_CHECK_BED_MESH VARIABLE=probe_diff_max VALUE=-0.25",
            'RESPOND PREFIX="//" MSG="Probe result match. '
            'Difference: 0.25 mm."',
        ))

        self.assertEqual(verify(0.5, 0.2).commands, (
            "SET_GCODE_VARIABLE MACRO=_CHECK_BED_MESH "
            "VARIABLE='probe_diff_sum' VALUE=0.25",
            "SET_GCODE_VARIABLE MACRO=_CHECK_BED_MESH "
            "VARIABLE='probe_abs_diff_sum' VALUE=0.25",
            "SET_GCODE_VARIABLE MACRO=_CHECK_BED_MESH VARIABLE=probe_diff_min VALUE=-0.25",
            "SET_GCODE_VARIABLE MACRO=_CHECK_BED_MESH VARIABLE=probe_diff_max VALUE=-0.25",
            "SET_GCODE_VARIABLE MACRO=_CHECK_BED_MESH "
            "VARIABLE='check_failed' VALUE=True",
            'RESPOND PREFIX="!!" MSG="Probe result doesn\'t match. '
            'Expected difference within 0.20 mm, but got 0.25 mm."',
        ))

    def test_handle_fail_cancels_the_print_or_reports_tolerance(self):
        failed = render_macro(BASE, "_CHECK_BED_MESH_HANDLE_FAIL", printer={
            "gcode_macro _CHECK_BED_MESH": macro_status(
                BASE, "_CHECK_BED_MESH", check_failed=True,
                probe_diff_sum=0.75, probe_abs_diff_sum=0.75),
            "mod_params": {"variables": {"bed_mesh_validation_action": 0}},
        }, params={"COUNT": 5})
        self.assertEqual(failed.commands, (
            '_RAISE_WITH_PRINT_CANCEL MSG="Bed mesh checking is failed. '
            'Avg. diff: 0.15 mm"',))

        passed = render_macro(BASE, "_CHECK_BED_MESH_HANDLE_FAIL", printer={
            "gcode_macro _CHECK_BED_MESH": macro_status(
                BASE, "_CHECK_BED_MESH", check_failed=False,
                probe_diff_sum=0.5, probe_abs_diff_sum=0.5),
            "mod_params": {"variables": {"bed_mesh_validation_action": 0}},
        }, params={"COUNT": 5})
        self.assertEqual(passed.commands, (
            'RESPOND PREFIX="//" MSG="Bed Mesh is within tolerance: '
            '0.10 mm"',))


if __name__ == "__main__":
    unittest.main()
