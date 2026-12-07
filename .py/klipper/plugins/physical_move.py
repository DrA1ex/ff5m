## Absolute machine-coordinate movements.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license.

import math


class PhysicalMove:
    def __init__(self, config):
        self.printer = config.get_printer()
        gcode = self.printer.lookup_object("gcode")
        gcode.register_command("MOVE_PHYSICAL", self.cmd_MOVE_PHYSICAL,
                               desc="Move to absolute machine coordinates")

    def cmd_MOVE_PHYSICAL(self, gcmd):
        if set(gcmd.get_command_parameters()) - set("XYZF"):
            raise gcmd.error("MOVE_PHYSICAL accepts only X, Y, Z and F")
        position = [gcmd.get_float(axis, None) for axis in "XYZ"]
        if all(value is None for value in position):
            raise gcmd.error("MOVE_PHYSICAL requires at least one axis")
        feedrate = gcmd.get_float("F", 3000., above=0.)
        if not math.isfinite(feedrate) or feedrate <= 0. or any(
                value is not None and not math.isfinite(value)
                for value in position):
            raise gcmd.error("MOVE_PHYSICAL requires finite coordinates and positive feedrate")
        toolhead = self.printer.lookup_object("toolhead")
        toolhead.manual_move(position, feedrate / 60.)


def load_config(config):
    return PhysicalMove(config)
