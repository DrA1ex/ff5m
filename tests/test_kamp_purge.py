## Behavioral tests for the KAMP purge macro.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import pathlib
import unittest

from tests.gcode_macro_harness import execute_macro_chain, load_macro


KAMP = pathlib.Path(__file__).parents[1] / "KAMP"
LINE_PURGE = KAMP / "Line_Purge.cfg"


class KampPurgeTest(unittest.TestCase):
    def test_retract_between_purge_and_travel(self):
        for axis, y in (("X", 0), ("Y", -105)):
            for firmware in (True, False):
                with self.subTest(axis=axis, firmware=firmware):
                    printer = {
                        "exclude_object": {"objects": [{"polygon": [
                            (0, y), (10, y), (10, y + 10), (0, y + 10)]}]},
                        "toolhead": {"max_velocity": 300},
                        "configfile": {"settings": {"extruder": {
                            "max_extrude_cross_section": 5}}},
                        "gcode_macro _LINE_PURGE": load_macro(
                            LINE_PURGE, "_LINE_PURGE").variables,
                        "gcode_macro _KAMP_Settings": load_macro(
                            KAMP / "KAMP_Settings.cfg", "_KAMP_Settings").variables,
                    }
                    if firmware:
                        printer["firmware_retraction"] = {"retract_length": 0.7}
                    commands = execute_macro_chain(
                        ((LINE_PURGE, "LINE_PURGE"), (LINE_PURGE, "_LINE_PURGE")),
                        "LINE_PURGE", printer=printer)
                    motions = [
                        (args[0], {arg[0]: float(arg[1:]) for arg in args[1:]})
                        for args in map(str.split, commands)
                        if args[0] in ("G0", "G1", "G10", "G11")
                    ]
                    purge_moves = [
                        i for i, (_, params) in enumerate(motions)
                        if axis in params and params.get("E", 0) > 0
                    ]
                    self.assertTrue(purge_moves, "No extruding purge move")
                    after_purge = motions[purge_moves[-1] + 1:]
                    travel = next((i for i, (_, params) in enumerate(after_purge)
                                   if "X" in params or "Y" in params), None)
                    self.assertIsNotNone(travel, "No travel after purge")

                    # Ignore service commands; check the extrusion operations
                    # that actually precede the next XY movement.
                    extrusion = [
                        opcode if opcode in ("G10", "G11") else params["E"]
                        for opcode, params in after_purge[:travel]
                        if opcode in ("G10", "G11") or "E" in params
                    ]
                    self.assertEqual(extrusion, ["G10"] if firmware else [-0.5])


if __name__ == "__main__":
    unittest.main()
