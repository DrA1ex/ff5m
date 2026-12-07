## Tests for the smart homing G-code origin safeguard.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license.

import contextlib
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest

from tests.gcode_macro_harness import render_macro


ROOT = Path(__file__).parents[1]


def load_patch(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GCODE = load_patch("origin_test_gcode", ".py/klipper/patches/gcode.py")
MOVE = load_patch("origin_test_move", ".py/klipper/patches/extras/gcode_move.py")
PHYSICAL = load_patch("physical_move", ".py/klipper/plugins/physical_move.py")


class Printer:
    config_error = ValueError

    def __init__(self):
        self.handlers = {}
        self.objects = {}

    def register_event_handler(self, event, callback):
        self.handlers.setdefault(event, []).append(callback)

    def send_event(self, event, *args):
        for callback in self.handlers.get(event, ()):
            callback(*args)

    def lookup_object(self, name, default=None):
        return self.objects.get(name, default)

    def get_start_args(self):
        return {}

    def get_reactor(self):
        return SimpleNamespace(mutex=contextlib.nullcontext)

    def invoke_shutdown(self, message):
        raise AssertionError(message)


class Toolhead:
    def __init__(self, printer, homed_axes):
        self.printer = printer
        self.position = [120., 130., 20., 40.]
        self.homed_axes = homed_axes
        self.moves = []
        self.homes = []
        self.home_positions = {}
        self.fail_axis = None

    def get_position(self):
        return list(self.position)

    def move(self, position, speed):
        self.position = list(position)
        self.moves.append((list(position), speed))

    def manual_move(self, coordinates, speed):
        target = self.get_position()
        for index, value in enumerate(coordinates):
            if value is not None:
                target[index] = value
        self.move(target, speed)
        self.printer.send_event("toolhead:manual_move")

    def motor_off(self, gcmd):
        self.homed_axes = ""

    def home(self, gcmd):
        axes = [axis for axis in "XYZ" if axis in gcmd.get_command_parameters()]
        for axis in axes or "XYZ":
            if axis == self.fail_axis:
                raise gcmd.error("Homing failed on " + axis)
            self.home_positions[axis] = tuple(self.position)
            index = "XYZ".index(axis)
            self.position[index] = [110., 110., 220.][index]
            self.homes.append(axis)
            self.homed_axes = "".join(sorted(set(self.homed_axes + axis.lower())))
            self.printer.send_event("toolhead:set_position")
            state = SimpleNamespace(get_axes=lambda: [index])
            self.printer.send_event("homing:home_rails_end", state, [])


class HomingHarness:
    """Run the real parser, coordinate commands and rendered G28 macro."""

    def __init__(self, homed_axes="xyz"):
        printer = self.printer = Printer()
        self.toolhead = Toolhead(printer, homed_axes)
        printer.objects["toolhead"] = self.toolhead
        self.gcode = GCODE.GCodeDispatch(printer)
        printer.objects["gcode"] = self.gcode
        self.move = MOVE.GCodeMove(SimpleNamespace(get_printer=lambda: printer))
        PHYSICAL.load_config(SimpleNamespace(get_printer=lambda: printer))
        self.gcode.register_command("G28.1", self.toolhead.home)
        self.gcode.register_command("G28", self.smart_home)
        self.gcode.register_command("M84", self.toolhead.motor_off)
        for command in ("_CANCEL_DELAYED_COMMANDS", "M400", "RESPOND"):
            self.gcode.register_command(command, lambda gcmd: None)
        printer.send_event("klippy:ready")

    def run(self, commands):
        self.gcode.run_script_from_command(commands)

    def smart_home(self, gcmd):
        rendered = render_macro(
            ROOT / "macros/base.cfg", "G28",
            params=gcmd.get_command_parameters(),
            printer={
                "mod_params": {"variables": {"safe_z": 10}},
                "toolhead": {
                    "homed_axes": self.toolhead.homed_axes,
                    "position": GCODE.Coord(*self.toolhead.position),
                },
            })
        self.run(rendered.text)

    def shifted_state(self):
        self.run("SET_GCODE_OFFSET X=1 Y=2 Z=3\n"
                 "G92 X10 Y20 Z30 E7\nM220 S80\nM221 S90\n"
                 "G1 F1234\nG91\nM83")
        self.toolhead.moves.clear()
        return self.move.get_status()


class GcodeOriginTest(unittest.TestCase):
    def assert_preserved(self, before, after):
        for field in ("homing_origin", "absolute_coordinates", "absolute_extrude",
                      "speed", "speed_factor", "extrude_factor"):
            self.assertEqual(after[field], before[field])
        self.assertEqual(after["gcode_position"].e, before["gcode_position"].e)

    def test_reset_clears_xyz_g92_without_motion_and_preserves_modal_state(self):
        cases = ["RESET_GCODE_ORIGIN", "G28", "G28 X Y Z"]
        for command in cases:
            with self.subTest(command=command):
                harness = HomingHarness()
                before = harness.shifted_state()
                harness.run(command)
                after = harness.move.get_status()
                self.assertEqual(after["gcode_position"][:3], (119., 128., 17.))
                self.assert_preserved(before, after)
                self.assertEqual(harness.toolhead.moves, [])
                self.assertEqual(harness.toolhead.homes, [])
                harness.run(command)
                self.assertEqual(harness.move.get_status(), after)

    def test_partial_reset_preserves_unselected_axis_shifts(self):
        cases = [
            ("RESET_GCODE_ORIGIN AXES=xz", (119., 20., 17.)),
            ("G28 X", (119., 20., 30.)),
            ("G28 Y", (10., 128., 30.)),
            ("G28 Z", (10., 20., 17.)),
        ]
        for command, expected in cases:
            with self.subTest(command=command, expected=expected):
                harness = HomingHarness()
                before = harness.shifted_state()
                harness.run(command)
                after = harness.move.get_status()
                self.assertEqual(after["gcode_position"][:3], expected)
                self.assert_preserved(before, after)
                self.assertEqual(harness.toolhead.homes, harness.toolhead.moves)
                self.assertEqual(harness.toolhead.moves, [])

    def test_invalid_axis_selection_fails_without_changing_coordinates(self):
        cases = ['""', "E", "XYZE", "XX", "X,Y", '"X Y"']
        for axes in cases:
            with self.subTest(axes=axes):
                harness = HomingHarness()
                before = harness.shifted_state()
                with self.assertRaisesRegex(GCODE.CommandError, "AXES must"):
                    harness.run("RESET_GCODE_ORIGIN AXES=" + axes)
                self.assertEqual(harness.move.get_status(), before)
                self.assertEqual(harness.toolhead.homes, harness.toolhead.moves)
                self.assertEqual(harness.toolhead.moves, [])

    def test_actual_homing_and_skipped_homing_have_the_same_origin_semantics(self):
        harness = HomingHarness("")
        before = harness.shifted_state()
        harness.run("G28")
        after = harness.move.get_status()
        self.assertEqual(harness.toolhead.homes, ["Z", "X", "Y"])
        self.assertEqual(after["gcode_position"][:3], (109., 108., 217.))
        self.assert_preserved(before, after)
        self.assertEqual(harness.toolhead.homed_axes, "xyz")
        harness.run("G28")
        self.assertEqual(harness.move.get_status(), after)
        self.assertEqual(harness.toolhead.homes, ["Z", "X", "Y"])

    def test_force_rehomes_only_requested_axes_and_resets_their_origins(self):
        cases = (
            ("G28 FORCE=1", ["Z", "X", "Y"], (109., 108., 217.)),
            ("G28 X Y FORCE=1", ["X", "Y"], (109., 108., 30.)),
            ("G28 Z FORCE=1", ["Z"], (10., 20., 217.)),
            ("G28 X FORCE=1", ["X"], (109., 20., 30.)),
            ("G28 Y FORCE=1", ["Y"], (10., 108., 30.)),
        )
        for command, homes, expected in cases:
            with self.subTest(command=command):
                harness = HomingHarness()
                before = harness.shifted_state()
                harness.run(command)
                after = harness.move.get_status()
                self.assertEqual(harness.toolhead.homes, homes)
                self.assertEqual(after["gcode_position"][:3], expected)
                self.assert_preserved(before, after)
                harness.run(command)
                self.assertEqual(harness.toolhead.homes, homes * 2)

    def test_force_zero_preserves_smart_homing(self):
        harness = HomingHarness()
        before = harness.shifted_state()
        harness.run("G28 X Y FORCE=0")
        self.assertEqual(harness.toolhead.homes, [])
        self.assertEqual(harness.toolhead.moves, [])
        after = harness.move.get_status()
        self.assertEqual(after["gcode_position"][:3], (119., 128., 30.))
        self.assert_preserved(before, after)

    def test_physical_move_and_g1_share_transformed_position(self):
        harness = HomingHarness()
        before = harness.shifted_state()
        # A non-flat mesh plus a skew-like XY transform, with a matching inverse.
        def transform(position):
            x, y, z, e = position
            return [x + 0.1 * y, y, z + 0.01 * x, e]

        def inverse():
            x, y, z, e = harness.toolhead.get_position()
            x -= 0.1 * y
            return [x, y, z - 0.01 * x, e]

        harness.move.set_move_transform(SimpleNamespace(
            get_position=inverse,
            move=lambda position, speed: harness.toolhead.move(transform(position), speed)))
        harness.move.reset_last_position()
        harness.run("MOVE_PHYSICAL X=20 Y=30 Z=14 F=1200")
        self.assertEqual(harness.toolhead.position, [20., 30., 14., 40.])
        self.assertEqual(harness.toolhead.moves[-1][1], 20.)
        self.assert_preserved(before, harness.move.get_status())
        harness.run("G1 X10")
        self.assertEqual(harness.toolhead.position[:2], [30., 30.])
        self.assertAlmostEqual(harness.toolhead.position[2], 14.1)
        harness.run("MOVE_PHYSICAL Z=12")
        self.assertEqual(harness.toolhead.position, [30., 30., 12., 40.])
        harness.run("G1 Z1")
        self.assertAlmostEqual(harness.toolhead.position[2], 13.)
        self.assert_preserved(before, harness.move.get_status())

    def test_forced_xy_uses_physical_clearance_despite_g92(self):
        harness = HomingHarness()
        harness.toolhead.position[:3] = [20., 30., 2.]
        harness.printer.send_event("toolhead:set_position")
        before = harness.shifted_state()
        harness.run("G28 X Y FORCE=1")
        self.assertEqual(harness.toolhead.homes, ["X", "Y"])
        for axis in ("X", "Y"):
            self.assertGreaterEqual(harness.toolhead.home_positions[axis][2], 10.)
        self.assertEqual(harness.toolhead.home_positions["Y"][0], 110.)
        self.assert_preserved(before, harness.move.get_status())

    def test_forced_y_positions_x_without_rehoming_it(self):
        harness = HomingHarness()
        harness.toolhead.position[0] = 20.
        harness.printer.send_event("toolhead:set_position")
        before = harness.shifted_state()
        harness.run("G28 Y FORCE=1")
        self.assertEqual(harness.toolhead.homes, ["Y"])
        self.assertEqual(harness.toolhead.home_positions["Y"][0], 110.)
        self.assert_preserved(before, harness.move.get_status())

    def test_forced_xy_preserves_known_safe_z_after_motor_release(self):
        harness = HomingHarness("")
        harness.run("G28")
        harness.run("M84")
        before = harness.shifted_state()
        z = harness.toolhead.position[2]
        harness.run("G28 X Y FORCE=1")

        self.assertEqual(harness.toolhead.homes, ["Z", "X", "Y", "X", "Y"])
        self.assertEqual(harness.toolhead.homed_axes, "xy")
        self.assertEqual(harness.toolhead.position[2], z)
        self.assertEqual(harness.toolhead.moves, [])
        self.assertEqual(harness.move.get_status()["gcode_position"][:3],
                         (109., 108., 30.))
        self.assert_preserved(before, harness.move.get_status())

    def test_forced_xy_homes_z_only_when_clearance_is_insufficient(self):
        harness = HomingHarness("xy")
        harness.toolhead.position[2] = 2.
        harness.printer.send_event("toolhead:set_position")
        before = harness.shifted_state()
        harness.run("G28 X Y FORCE=1")

        self.assertEqual(harness.toolhead.homes, ["Z", "X", "Y"])
        for axis in ("X", "Y"):
            self.assertGreaterEqual(harness.toolhead.home_positions[axis][2], 10.)
        self.assertEqual(harness.move.get_status()["gcode_position"][:3],
                         (109., 108., 217.))
        self.assert_preserved(before, harness.move.get_status())

    def test_failed_forced_homing_does_not_reset_origin(self):
        harness = HomingHarness()
        before = harness.shifted_state()
        harness.toolhead.fail_axis = "X"
        with self.assertRaises(GCODE.CommandError):
            harness.run("G28 X FORCE=1")
        self.assertEqual(harness.move.get_status(), before)
        self.assertEqual(harness.toolhead.homes, [])

    def test_partial_homing_also_resets_axes_homed_for_clearance(self):
        cases = [
            ("G28 Y", 0., ["Z", "X", "Y"], (109., 108., 217.)),
            ("G28 X", 0., ["Z", "X"], (109., 20., 217.)),
            ("G28 Y", 20., ["X", "Y"], (109., 108., 30.)),
        ]
        for command, z, homes, expected in cases:
            with self.subTest(command=command, z=z, homes=homes, expected=expected):
                harness = HomingHarness("")
                harness.toolhead.position[2] = z
                harness.printer.send_event("toolhead:set_position")
                before = harness.shifted_state()
                harness.run(command)
                after = harness.move.get_status()
                self.assertEqual(harness.toolhead.homes, homes)
                self.assertEqual(after["gcode_position"][:3], expected)
                self.assert_preserved(before, after)

    def test_partial_homing_preserves_shifts_on_other_already_homed_axes(self):
        harness = HomingHarness("xz")
        before = harness.shifted_state()
        harness.run("G28 Y")
        after = harness.move.get_status()
        self.assertEqual(harness.toolhead.homes, ["Y"])
        self.assertEqual(after["gcode_position"][:3], (10., 108., 30.))
        self.assert_preserved(before, after)

    def test_reset_uses_current_transform_position_without_claiming_axes_homed(self):
        harness = HomingHarness("")
        harness.shifted_state()
        harness.move.set_move_transform(SimpleNamespace(
            get_position=lambda: [125., 135., 25., 40.],
            move=lambda *args: self.fail("origin reset must not move")))
        harness.run("RESET_GCODE_ORIGIN")
        self.assertEqual(harness.move.get_status()["gcode_position"][:3], (124., 133., 22.))
        self.assertEqual(harness.toolhead.homed_axes, "")

    def test_failed_homing_does_not_run_the_final_origin_reset(self):
        harness = HomingHarness("xz")
        before = harness.shifted_state()
        harness.toolhead.fail_axis = "Y"
        with self.assertRaisesRegex(GCODE.CommandError, "Homing failed on Y"):
            harness.run("G28 Y")
        self.assertEqual(harness.move.get_status(), before)
        self.assertEqual(harness.toolhead.homed_axes, "xz")
        self.assertEqual(harness.toolhead.homes, [])


if __name__ == "__main__":
    unittest.main()
