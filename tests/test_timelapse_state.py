## Behavioral tests for the observed timelapse contract and recovery dialogs.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import unittest
from types import SimpleNamespace

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1] / ".py/klipper/plugins"))
from timelapse_state import TimelapsePhase, TimelapseState


class StatusObject:
    def __init__(self, status):
        self.status = status

    def get_status(self, eventtime):
        return dict(self.status)


class TimelapseContractTest(unittest.TestCase):
    def status(self, waiting=False, held=False, frame=False, user=False, paused=False):
        self.objects = {
            "gcode_macro _TIMELAPSE_START_GUARD": StatusObject({
                "waiting": waiting, "sd_held": held, "wait_status": "busy"}),
            "gcode_macro TIMELAPSE_TAKE_FRAME": StatusObject({
                "is_paused": frame, "user_pause_requested": user}),
            "pause_resume": StatusObject({"is_paused": paused}),
        }
        self.adapter = TimelapseState(SimpleNamespace(lookup_object=self.objects.__getitem__))
        return self.adapter.get_status(1)

    def test_wait_preparation_capture_and_user_handoff_have_distinct_phases(self):
        cases = (
            ({}, TimelapsePhase.NONE),
            ({"waiting": True, "held": True}, TimelapsePhase.WAITING),
            ({"held": True, "paused": True}, TimelapsePhase.HELD),
            ({"held": True, "frame": True, "paused": True}, TimelapsePhase.FRAME),
            ({"held": True, "frame": True, "user": True, "paused": True}, TimelapsePhase.FRAME_USER_PAUSE),
            ({"held": True, "user": True, "paused": True}, TimelapsePhase.USER_PAUSE),
            ({"user": True}, TimelapsePhase.NONE),
            ({"paused": True}, TimelapsePhase.NONE),
        )
        for inputs, expected in cases:
            with self.subTest(inputs=inputs):
                self.assertEqual(self.status(**inputs)["phase"], expected.value)

    def test_missing_macro_or_renamed_variable_cannot_report_idle(self):
        for name, field in (("gcode_macro _TIMELAPSE_START_GUARD", "waiting"),
                            ("gcode_macro TIMELAPSE_TAKE_FRAME", "user_pause_requested")):
            with self.subTest(name=name):
                self.status()
                del self.objects[name].status[field]
                with self.assertRaisesRegex(RuntimeError, field):
                    self.adapter.get_status(1)
                del self.objects[name]
                with self.assertRaises(KeyError):
                    self.adapter.get_status(1)


if __name__ == "__main__":
    unittest.main()
