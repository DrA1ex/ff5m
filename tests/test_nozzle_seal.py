## Behavioral tests for the shared nozzle sealing macros.
import unittest

from tests.gcode_macro_harness import MacroExecution
from tests.test_gcode_macros import BASE, start_print_state
from tests.test_gcode_origin import HomingHarness
from tests.test_operation_context import FakeCommand, FakePrinter, load_repository_context_registry


class NozzleSealTest(unittest.TestCase):
    def harness(self, current=120., enabled=True, probe_z=-0.2, parked_z=10.4,
                gcode_probe_z=-0.6, parents=("print",)):
        printer = start_print_state(seal_nozzle_on_heat=enabled,
                                    extruder_temperature=current)
        printer["toolhead"]["position"] = {"z": parked_z}
        printer["gcode_move"] = {"gcode_position": {"z": 10.}}
        printer["probe"] = {"last_z_result": 99.}
        motion = HomingHarness()
        printer["extruder"]["target"] = 220.
        effects = {"probes": 0, "lifts": 0, "rejected": False,
                   "cleanup_height": None, "cancelled": False, "fail_lift": False}

        context_printer = FakePrinter()
        manager = load_repository_context_registry(context_printer)
        for parent in parents:
            manager.cmd_CONTEXT_BEGIN(FakeCommand(TYPE=parent))

        def terminal(command):
            if command.startswith("_CONTEXT_BEGIN TYPE="):
                manager.cmd_CONTEXT_BEGIN(FakeCommand(TYPE=command.split("=", 1)[1]))
            elif command == "_CONTEXT_END":
                manager.cmd_CONTEXT_END(FakeCommand())
            elif command == "PROBE":
                effects["probes"] += 1
                printer["probe"]["last_z_result"] = probe_z
                printer["toolhead"]["position"]["z"] = probe_z
                printer["gcode_move"]["gcode_position"]["z"] = gcode_probe_z
            elif command.split()[0] in ("G90", "G91", "MOVE_PHYSICAL", "G1", "G0"):
                name = command.split()[0]
                before = printer["toolhead"]["position"]["z"]
                if effects["fail_lift"] and name not in ("G90", "G91"):
                    context_printer.send_event("gcode:command_error")
                    raise RuntimeError("Move failed")
                motion.toolhead.position[2] = before
                motion.printer.send_event("toolhead:set_position")
                motion.move.base_position[2] = (
                    before - printer["gcode_move"]["gcode_position"]["z"])
                motion.run(command)
                after = motion.toolhead.position[2]
                printer["toolhead"]["position"]["z"] = after
                printer["gcode_move"]["gcode_position"]["z"] = motion.move.get_status()["gcode_position"].z
                if before != after:
                    effects["lifts"] += 1
            elif command.startswith("M104 "):
                printer["extruder"]["target"] = float(command.split()[1][1:])
            elif command.startswith("_RAISE_WITH_PRINT_CANCEL"):
                effects["rejected"] = True
            elif command.split()[0] in ("CANCEL_PRINT", "_STOP"):
                effects["cleanup_height"] = printer["toolhead"]["position"]["z"]
                effects["cancelled"] = True

        names = ("_NOZZLE_SEAL_TAKE", "_NOZZLE_SEAL_AFTER_PROBE",
                 "_NOZZLE_SEAL_RELEASE")
        execution = MacroExecution([(BASE, name, "gcode_macro") for name in names],
                                   printer, terminal)
        execution.effects = effects
        context_printer.gcode.script_hook = execution.run
        return execution, manager

    def test_temperature_boundary_and_cooling(self):
        for current, target, enabled, expected in (
                (120, 220, True, True), (170, 220, True, True),
                (171, 220, True, False), (220, 220, True, False),
                (221, 220, True, False), (222, 220, True, True),
                (240, 220, True, True), (120, 0, True, False),
                (120, 220, False, False)):
            with self.subTest(current=current, target=target, enabled=enabled):
                h, manager = self.harness(current, enabled)
                h.run("_NOZZLE_SEAL_TAKE TEMP=%s" % target)
                self.assertEqual(h.effects["probes"], int(expected))
                self.assertAlmostEqual(h.printer["toolhead"]["position"]["z"],
                                       -0.05 if expected else 10.4)
                self.assertEqual(manager.get_status(0)["context_types"],
                                 ("print", "nozzle_seal") if expected else ("print",))
                h.run("_NOZZLE_SEAL_RELEASE")
                self.assertEqual(h.printer["toolhead"]["position"]["z"],
                                 10. if expected else 10.4)
                self.assertEqual(h.effects["lifts"], 2 * int(expected))
                self.assertEqual(manager.get_status(0)["context_types"], ("print",))

    def test_probe_is_observed_after_command_and_release_is_idempotent(self):
        h, manager = self.harness()
        h.run("_NOZZLE_SEAL_TAKE TEMP=220")
        self.assertEqual(h.printer["gcode_macro _NOZZLE_SEAL_TAKE"]["probe_z"], -0.2)
        self.assertAlmostEqual(h.printer["toolhead"]["position"]["z"], -0.05)
        h.run("_NOZZLE_SEAL_RELEASE")
        self.assertEqual(h.printer["toolhead"]["position"]["z"], 10.)
        self.assertIsNone(h.printer["gcode_macro _NOZZLE_SEAL_TAKE"]["probe_z"])
        before = dict(h.effects)
        h.run("_NOZZLE_SEAL_RELEASE")
        self.assertEqual(h.effects, before)
        self.assertEqual(manager.get_status(0)["context_types"], ("print",))

    def test_probe_is_saved_and_insufficient_clearance_rejected_on_release(self):
        h, _ = self.harness(probe_z=10.1, gcode_probe_z=9.7)
        h.run("_NOZZLE_SEAL_TAKE TEMP=220")
        self.assertEqual(h.printer["gcode_macro _NOZZLE_SEAL_TAKE"]["probe_z"], 10.1)
        self.assertEqual(h.printer["extruder"]["target"], 220.)
        self.assertFalse(h.effects["rejected"])

        h.run("_NOZZLE_SEAL_RELEASE")
        self.assertEqual(h.effects["lifts"], 1)
        self.assertEqual(h.printer["extruder"]["target"], 0.)
        self.assertTrue(h.effects["rejected"])
        self.assertIsNone(h.printer["gcode_macro _NOZZLE_SEAL_TAKE"]["probe_z"])

    def test_unsafe_release_does_not_move_toward_bed(self):
        h, _ = self.harness()
        h.run("_NOZZLE_SEAL_TAKE TEMP=220")
        h.printer["toolhead"]["position"]["z"] = 10.
        h.run("_NOZZLE_SEAL_RELEASE")
        self.assertEqual(h.effects["lifts"], 1)
        self.assertEqual(h.printer["extruder"]["target"], 0.)
        self.assertTrue(h.effects["rejected"])
        self.assertIsNone(h.printer["gcode_macro _NOZZLE_SEAL_TAKE"]["probe_z"])

    def test_release_uses_machine_clearance_not_gcode_position(self):
        for physical, logical, should_lift in (
                (8.5, 12., True), (8.9, 0., False), (9.5, 0., False)):
            with self.subTest(physical=physical, logical=logical):
                h, _ = self.harness(probe_z=physical, gcode_probe_z=logical)
                h.run("_NOZZLE_SEAL_TAKE TEMP=220")
                self.assertAlmostEqual(h.printer["toolhead"]["position"]["z"],
                                       physical + 0.15)
                h.run("_NOZZLE_SEAL_RELEASE")
                self.assertEqual(h.effects["lifts"],
                                 1 + int(should_lift))
                self.assertAlmostEqual(h.printer["toolhead"]["position"]["z"],
                                       10. if should_lift else physical + 0.15)

    def test_new_take_discards_state_left_by_interrupted_operation(self):
        for enabled, target in ((False, 220), (True, 0), (True, 150), (True, 220)):
            with self.subTest(enabled=enabled, target=target):
                h, manager = self.harness()
                h.run("_NOZZLE_SEAL_TAKE TEMP=220")
                # A G-code error discards operation contexts, not macro variables.
                manager.printer.send_event("gcode:command_error")
                manager.cmd_CONTEXT_BEGIN(FakeCommand(TYPE="print"))
                h.printer["mod_params"]["variables"]["seal_nozzle_on_heat"] = enabled
                h.effects["probes"] = h.effects["lifts"] = 0
                h.run("_NOZZLE_SEAL_TAKE TEMP=%s" % target)
                h.run("_NOZZLE_SEAL_RELEASE")
                expected = enabled and target == 220
                self.assertEqual(h.effects["probes"], int(expected))
                self.assertEqual(h.effects["lifts"], 2 * int(expected))
                self.assertIsNone(h.printer["gcode_macro _NOZZLE_SEAL_TAKE"]["probe_z"])
                self.assertEqual(manager.get_status(0)["context_types"], ("print",))

    def test_release_without_z_homing_rejects_motion(self):
        h, _ = self.harness()
        h.run("_NOZZLE_SEAL_TAKE TEMP=220")
        h.printer["toolhead"]["homed_axes"] = "xy"
        h.run("_NOZZLE_SEAL_RELEASE")
        self.assertEqual(h.effects["lifts"], 1)
        self.assertEqual(h.printer["extruder"]["target"], 0.)
        self.assertTrue(h.effects["rejected"])
        self.assertIsNone(h.printer["gcode_macro _NOZZLE_SEAL_TAKE"]["probe_z"])

    def test_cancel_without_safe_lift_still_runs_parent_cleanup(self):
        for homed, z in (("xy", -0.6), ("xyz", 9.7)):
            with self.subTest(homed=homed, z=z):
                h, manager = self.harness()
                h.run("_NOZZLE_SEAL_TAKE TEMP=220")
                h.printer["toolhead"]["homed_axes"] = homed
                h.printer["toolhead"]["position"]["z"] = z
                manager.request_cancel()
                with self.assertRaises(RuntimeError):
                    manager.cmd_CONTEXT_CANCEL_POINT(FakeCommand())
                self.assertEqual(h.effects["lifts"], 1)
                self.assertTrue(h.effects["cancelled"])
                self.assertIsNone(h.printer["gcode_macro _NOZZLE_SEAL_TAKE"]["probe_z"])
                self.assertEqual(manager.get_status(0)["context_types"], ())

    def test_failed_release_does_not_leave_stale_seal(self):
        h, manager = self.harness()
        h.run("_NOZZLE_SEAL_TAKE TEMP=220")
        h.effects["fail_lift"] = True
        with self.assertRaises(RuntimeError):
            h.run("_NOZZLE_SEAL_RELEASE")
        self.assertEqual(manager.get_status(0)["context_types"], ())
        self.assertIsNone(h.printer["gcode_macro _NOZZLE_SEAL_TAKE"]["probe_z"])
        before = dict(h.effects)
        h.run("_NOZZLE_SEAL_RELEASE")
        self.assertEqual(h.effects, before)

    def test_disabled_sealing_is_silent_and_does_not_move(self):
        h, manager = self.harness(enabled=False)
        h.run("_NOZZLE_SEAL_TAKE TEMP=220")
        h.run("_NOZZLE_SEAL_RELEASE")
        h.run("_NOZZLE_SEAL_RELEASE ABORT=1")
        self.assertEqual(h.effects["probes"], 0)
        self.assertEqual(h.effects["lifts"], 0)
        self.assertEqual(h.printer["toolhead"]["position"]["z"], 10.4)
        self.assertFalse(h.effects["rejected"])
        self.assertEqual(manager.get_status(0)["context_types"], ("print",))

    def test_cancel_releases_seal_before_parent_cleanup(self):
        for parents, cleanup in (
                (("print",), "CANCEL_PRINT"),
                (("print", "nozzle_clean"), "CANCEL_PRINT"),
                (("auto_bed_level", "bed_level", "nozzle_clean"), "_STOP"),
                (("bed_screws", "nozzle_clean"), "_STOP"),
                (("nozzle_clean",), None)):
            with self.subTest(parents=parents):
                h, manager = self.harness(parents=parents)
                h.run("_NOZZLE_SEAL_TAKE TEMP=220")
                self.assertEqual(manager.get_status(0)["context_types"],
                                 parents + ("nozzle_seal",))
                request = manager.request_cancel()
                self.assertEqual(request["target_type"], parents[0])
                with self.assertRaises(RuntimeError):
                    manager.cmd_CONTEXT_CANCEL_POINT(FakeCommand())
                self.assertEqual(h.effects["lifts"], 2)
                if cleanup:
                    self.assertEqual(h.effects["cleanup_height"], 10.)
                self.assertEqual(h.printer["extruder"]["target"], 220.)
                self.assertIsNone(h.printer["gcode_macro _NOZZLE_SEAL_TAKE"]["probe_z"])
                self.assertEqual(manager.get_status(0)["context_types"], ())

    def test_cancel_before_probe_does_not_take_seal(self):
        h, manager = self.harness()
        manager.request_cancel()
        with self.assertRaises(RuntimeError):
            h.run("_NOZZLE_SEAL_TAKE TEMP=220")
        self.assertEqual(h.effects["probes"], 0)
        self.assertTrue(h.effects["cancelled"])
        self.assertEqual(manager.get_status(0)["context_types"], ())
