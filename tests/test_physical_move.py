## Behavioral tests for the machine-coordinate command.
import unittest
from unittest import mock

from tests.test_gcode_origin import GCODE, HomingHarness


class PhysicalMoveTest(unittest.TestCase):
    def test_absolute_position_and_feedrate(self):
        harness = HomingHarness()
        harness.shifted_state()
        harness.run("MOVE_PHYSICAL X=-100 Y=105 Z=14 F=1200")
        self.assertEqual(harness.toolhead.position, [-100., 105., 14., 40.])
        self.assertEqual(harness.toolhead.moves[-1][1], 20.)

    def test_partial_axes_and_zero_are_preserved(self):
        for command, expected in (
                ("X=0", [0., 130., 20., 40.]),
                ("Y=-20", [120., -20., 20., 40.]),
                ("Z=-0.25", [120., 130., -0.25, 40.]),
                ("X=1 Z=2", [1., 130., 2., 40.])):
            with self.subTest(command=command):
                harness = HomingHarness()
                harness.run("MOVE_PHYSICAL " + command)
                self.assertEqual(harness.toolhead.position, expected)
                self.assertEqual(harness.toolhead.moves[-1][1], 50.)

    def test_invalid_requests_never_move(self):
        for params in ("", "F=1200", "Z=2 E=1", "Z=2 ABSOLUTE=0",
                       "Z=abc", "X=nan", "Y=inf", "Z=-inf",
                       "Z=2 F=0", "Z=2 F=-1", "Z=2 F=nan", "Z=2 F=inf"):
            with self.subTest(params=params):
                harness = HomingHarness()
                before = harness.toolhead.get_position()
                with self.assertRaises(GCODE.CommandError):
                    harness.run("MOVE_PHYSICAL " + params)
                self.assertEqual(harness.toolhead.position, before)
                self.assertFalse(harness.toolhead.moves)

    def test_motion_errors_propagate_without_retry(self):
        for reason in ("Must home axis first", "Move out of range"):
            with self.subTest(reason=reason):
                harness = HomingHarness()
                before = harness.toolhead.get_position()
                error = GCODE.CommandError(reason)
                with mock.patch.object(harness.toolhead, "manual_move",
                                       side_effect=error) as move:
                    with self.assertRaises(GCODE.CommandError) as raised:
                        harness.run("MOVE_PHYSICAL Z=10 F=600")
                    self.assertIs(raised.exception, error)
                    self.assertEqual(move.call_count, 1)
                self.assertEqual(harness.toolhead.position, before)


if __name__ == "__main__":
    unittest.main()
