## Regression tests for pressure recovery during load-cell tare.
import unittest
from types import SimpleNamespace

from tests.test_gcode_origin import HomingHarness, load_patch


MODULE = load_patch("load_cell_tare_test", ".py/klipper/plugins/load_cell_tare.py")


class LoadCellTareTest(unittest.TestCase):
    def test_pressure_recovery_uses_machine_height(self):
        for weight, homed, z, expected_z, expected_homed in (
                (199., "xyz", 2., 2., "xyz"),
                (200., "xyz", 2., 14., "xyz"),
                (200., "xyz", 14., 14., "xyz"),
                (200., "xyz", 220., 220., "xyz"),
                (200., "xy", 2., 220., "xyz")):
            with self.subTest(weight=weight, homed=homed, z=z):
                harness = HomingHarness(homed)
                harness.toolhead.position[:] = [0., 0., z, 40.]
                harness.printer.send_event("toolhead:set_position")
                harness.toolhead.get_kinematics = lambda: SimpleNamespace(
                    get_status=lambda eventtime: {
                        "homed_axes": harness.toolhead.homed_axes})
                before = harness.shifted_state()
                tare = MODULE.LoadCellTareGcode.__new__(MODULE.LoadCellTareGcode)
                tare.weight = SimpleNamespace(last_temp=weight)
                tare.mod_params = SimpleNamespace(variables={"safe_z": 14.})
                tare.toolhead = harness.toolhead
                tare.gcode = harness.gcode

                tare._query_probe()

                self.assertEqual(harness.toolhead.position, [0., 0., expected_z, 40.])
                self.assertEqual(harness.toolhead.homed_axes, expected_homed)
                after = harness.move.get_status()
                for field in ("absolute_coordinates", "absolute_extrude",
                              "speed", "speed_factor", "extrude_factor"):
                    self.assertEqual(after[field], before[field])
                self.assertEqual(after["gcode_position"].e,
                                 before["gcode_position"].e)


if __name__ == "__main__":
    unittest.main()
