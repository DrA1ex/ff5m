## Behavioral tests for Forge-X parameter validation and persistence.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import configparser
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock


ROOT = pathlib.Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / ".py/klipper/plugins"))
SPEC = importlib.util.spec_from_file_location(
    "validated_mod_params", ROOT / ".py/klipper/plugins/mod_params.py")
MOD_PARAMS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD_PARAMS)


class ModParameterFixture:
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = pathlib.Path(directory.name) / "variables.cfg"
        self.manager = MOD_PARAMS.ModParamManagement.__new__(
            MOD_PARAMS.ModParamManagement)
        self.manager.declaration = str(ROOT / "mod_params.json")
        self.manager.printer = SimpleNamespace(command_error=RuntimeError)
        self.manager.gcode = SimpleNamespace(error=RuntimeError)
        self.manager.reactor = mock.Mock()
        self.manager._variables_lock = threading.RLock()
        self.manager.filename = str(self.path)
        self.manager._load_declaration()
        self.manager._reload()

    def reload(self, text):
        self.path.write_text("[Variables]\n" + text, encoding="utf-8")
        self.manager._reload()

class ModParameterTest(ModParameterFixture, unittest.TestCase):
    def test_screen_and_touch_modes_default_to_auto_and_round_trip(self):
        for key in ('screen_stream', 'touch_interface'):
            self.assertEqual(self.manager.variables[key], 'AUTO')
            for mode in self.manager.params_map[key].type:
                self.manager.set_value(key, mode.name)
                self.manager._reload()
                self.assertEqual(self.manager.variables[key], mode.name)

    def test_touch_override_rejects_off_and_preserves_explicit_on(self):
        with self.assertRaises(ValueError):
            self.manager.set_value('touch_interface', 'OFF')
        self.manager.set_value('touch_interface', 'ON')
        self.manager._reload()
        self.assertEqual(self.manager.variables['touch_interface'], 'ON')

    def test_screen_stream_settings_validate_and_preserve_previous_values_on_error(self):
        for key in ('screen_stream_fps', 'screen_stream_quality'):
            parameter = self.manager.params_map[key]
            for value in (parameter.minimum, parameter.default, parameter.maximum):
                self.manager.set_value(key, value)
                self.manager._reload()
                self.assertEqual(self.manager.variables[key], value)
            before = self.path.read_bytes()
            for value in (parameter.minimum - 1, parameter.maximum + 1):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    self.manager.set_value(key, value)
                self.assertEqual(self.path.read_bytes(), before)

    def test_one_corrupted_value_does_not_block_other_parameters(self):
        for broken in ("nan", "1e309", "%(broken)s", "[invalid"):
            with self.subTest(broken=broken), self.assertLogs(level="ERROR"):
                self.reload("z_offset = %s\npause_z_min = 75.0\n" % broken)
            self.assertEqual(self.manager.variables["z_offset"], 0.0)
            self.assertEqual(self.manager.variables["pause_z_min"], 75.0)

    def test_percent_text_round_trips_without_interpolation(self):
        text = "50% complete %(literal)s"
        self.manager.set_value("midi_start", text)
        self.manager._reload()
        self.assertEqual(self.manager.variables["midi_start"], text)

    def test_file_browser_defaults_to_grid_and_preserves_saved_views(self):
        key = "feather_file_view"
        self.assertEqual(self.manager.variables[key], "tiles")
        self.reload("feather_file_view = 'list'\n")
        self.assertEqual(self.manager.variables[key], "list")

        self.manager.set_value(key, "tiles")
        self.manager._reload()
        self.assertEqual(self.manager.variables[key], "tiles")

        self.manager.set_value(key, "list")
        with self.assertRaises(ValueError):
            self.manager.set_value(key, "unknown")
        self.manager._reload()
        self.assertEqual(self.manager.variables[key], "list")

    def test_quick_entrances_default_on_and_save_independently(self):
        home, printing = "feather_quick_on_home", "feather_quick_on_print"
        self.assertIs(self.manager.get_status(0)["variables"][home], True)
        self.assertIs(self.manager.get_status(0)["variables"][printing], True)
        for key, other in ((home, printing), (printing, home)):
            with self.subTest(key=key):
                self.manager.set_value(key, 0)
                self.manager._reload()
                current = self.manager.get_status(0)["variables"]
                self.assertIs(current[key], False)
                self.assertIs(current[other], True)
                self.manager.set_value(key, 1)
                self.manager._reload()

    def test_preview_back_to_files_defaults_on_and_round_trips_through_storage(self):
        self.assertTrue(self.manager.variables["feather_preview_back_to_files"])
        for enabled in (False, True):
            self.manager.set_value("feather_preview_back_to_files", int(enabled))
            self.manager._reload()
            self.assertIs(self.manager.variables["feather_preview_back_to_files"], enabled)

    def test_seal_nozzle_on_heat_defaults_off_and_round_trips_through_storage(self):
        param = self.manager.params_map["seal_nozzle_on_heat"]
        self.assertEqual(param.ui_category, "print_start")
        self.assertFalse(self.manager.variables["seal_nozzle_on_heat"])
        for enabled in (True, False):
            self.manager.set_value("seal_nozzle_on_heat", int(enabled))
            self.manager._reload()
            self.assertIs(self.manager.variables["seal_nozzle_on_heat"], enabled)

    def test_related_values_commit_once_and_notify_after_the_whole_snapshot(self):
        values = {"feather_preview_yaw": -45, "feather_preview_pitch": 20, "feather_preview_scale": 1.5}
        with mock.patch.object(self.manager, "_save_all", wraps=self.manager._save_all) as save:
            result = self.manager.set_values(values)
        save.assert_called_once()
        self.assertEqual(result, values)
        snapshots = []
        with mock.patch.object(self.manager, "_notify_committed_change",
                               side_effect=lambda param: snapshots.append(dict(self.manager.variables))):
            for call in self.manager.reactor.register_callback.call_args_list:
                call.args[0](0)
        self.assertEqual(len(snapshots), 3)
        self.assertTrue(all(all(snapshot[key] == value for key, value in values.items()) for snapshot in snapshots))
        self.manager._reload()
        self.assertTrue(all(self.manager.variables[key] == value for key, value in values.items()))

    def test_invalid_batch_and_storage_failure_preserve_every_value_and_hook(self):
        self.manager.set_value("feather_preview_yaw", 10)
        before, stored = dict(self.manager.variables), self.path.read_bytes()
        self.manager.reactor.reset_mock()
        with self.assertRaises(ValueError):
            self.manager.set_values({"feather_preview_yaw": 20, "feather_preview_pitch": 100})
        self.assertEqual(self.manager.variables, before)
        self.assertEqual(self.path.read_bytes(), stored)
        with mock.patch.object(self.manager, "_save_all", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.manager.set_values({"feather_preview_yaw": 20, "feather_preview_pitch": 25})
        self.assertEqual(self.manager.variables, before)
        self.assertEqual(self.path.read_bytes(), stored)
        self.manager.reactor.register_callback.assert_not_called()

    def test_density_ranges_and_defaults_are_style_specific(self):
        self.assertEqual(self.manager.variables["feather_preview_stacked_density"], 100)
        self.assertEqual(self.manager.variables["feather_preview_points_density"], 30)
        for key, accepted, rejected in (
                ("feather_preview_stacked_density", (100, 150, 200), (99, 201)),
                ("feather_preview_points_density", (5, 30, 100), (4, 101))):
            for value in accepted:
                self.manager.set_value(key, value)
                self.assertEqual(self.manager.variables[key], value)
            for value in rejected:
                with self.assertRaises(ValueError):
                    self.manager.set_value(key, value)

    def test_status_bar_modes_default_to_metrics_and_round_trip_through_storage(self):
        self.assertEqual(self.manager.variables['feather_status_bar'], 'METRICS')
        param = self.manager.params_map['feather_status_bar']
        self.assertEqual([option.name for option in param.type], ['METRICS', 'COLORFUL', 'VANILLA'])
        for style in ('COLORFUL', 'VANILLA', 'METRICS'):
            self.manager.set_value('feather_status_bar', style)
            self.manager._reload()
            self.assertEqual(self.manager.variables['feather_status_bar'], style)
        with self.assertRaises(ValueError):
            self.manager.set_value('feather_status_bar', 'UNKNOWN')
        self.assertEqual(self.manager.variables['feather_status_bar'], 'METRICS')

    def test_structural_ini_errors_preserve_the_previous_snapshot(self):
        previous = dict(self.manager.variables)
        self.path.write_text("[Variables\nz_offset = 0\n", encoding="utf-8")
        with self.assertLogs(level="ERROR"):
            with self.assertRaisesRegex(RuntimeError, "Unable to parse variable file"):
                self.manager._reload()
        self.assertEqual(self.manager.variables, previous)

    def test_current_key_wins_even_when_damaged(self):
        for text in ("m600_z_min = 75\npause_z_min = broken\n",
                     "pause_z_min = broken\nm600_z_min = 75\n"):
            with self.subTest(text=text), self.assertLogs(level="INFO"):
                self.reload(text)
            self.assertEqual(self.manager.variables["pause_z_min"],
                             self.manager.params_map["pause_z_min"].default)

    def test_damaged_legacy_value_does_not_block_valid_neighbors(self):
        with self.assertLogs(level="ERROR"):
            self.reload("m600_z_min = broken\nz_offset = 0.125\nunknown = 42\n")
        self.assertEqual(self.manager.variables["pause_z_min"],
                         self.manager.params_map["pause_z_min"].default)
        self.assertEqual(self.manager.variables["z_offset"], 0.125)
        self.assertNotIn("unknown", self.manager.variables)

    def test_mapped_migration_rejects_unmapped_values(self):
        with self.assertLogs(level="INFO"):
            self.reload("display_off = 1\npause_z_min = 75\n")
        self.assertEqual(self.manager.variables["display"],
                         self.manager.params_map["display"].type.FEATHER.value)
        with self.assertLogs(level="ERROR"):
            self.reload("display_off = 2\npause_z_min = 75\n")
        self.assertEqual(self.manager.variables["display"],
                         self.manager._load_param(self.manager.params_map["display"], None))
        self.assertEqual(self.manager.variables["pause_z_min"], 75)

    def test_missing_variables_section_loads_defaults(self):
        self.manager.set_value("pause_z_min", 75)
        self.path.write_text("[Other]\npause_z_min = 80\n", encoding="utf-8")
        self.manager._reload()
        self.assertEqual(self.manager.variables["pause_z_min"],
                         self.manager.params_map["pause_z_min"].default)

    def test_invalid_default_preserves_previous_snapshot(self):
        self.manager.set_value("pause_z_min", 75)
        previous = dict(self.manager.variables)
        self.manager.params_map["pause_z_min"].default = float("nan")
        self.path.write_text("[Variables]\n", encoding="utf-8")
        with self.assertLogs(level="ERROR"):
            with self.assertRaisesRegex(RuntimeError, "Unable to parse variable file"):
                self.manager._reload()
        self.assertEqual(self.manager.variables, previous)

    def test_ini_defaults_load_without_a_variables_section(self):
        self.path.write_text("[DEFAULT]\npause_z_min = 75\n", encoding="utf-8")
        self.manager._reload()
        self.assertEqual(self.manager.variables["pause_z_min"], 75)

    def test_invalid_inputs_leave_file_state_and_hooks_unchanged(self):
        self.manager.set_value("pause_z_min", 75)
        before = self.path.read_bytes()
        self.manager.reactor.reset_mock()
        for key, values in (
                ("z_offset", ("nan", "inf", "-inf", "broken")),
                ("safe_z", (0, -1, "nan", "inf")),
                ("timelapse_every_percent", (0, 100))):
            for value in values:
                with self.subTest(key=key, value=value):
                    old = dict(self.manager.variables)
                    with self.assertRaises(ValueError):
                        self.manager.set_value(key, value)
                    self.assertEqual(self.manager.variables, old)
                    self.assertEqual(self.path.read_bytes(), before)
        self.manager.reactor.register_callback.assert_not_called()

    def test_gcode_and_ui_apply_the_same_numeric_validation(self):
        command = SimpleNamespace(get=lambda key, default=None: {
            "PARAM": "timelapse_every_percent", "VALUE": "100"
        }.get(key, default), error=RuntimeError)
        with self.assertRaises(RuntimeError):
            self.manager.cmd_SET_MOD(command)
        with self.assertRaises(ValueError):
            self.manager.set_value("timelapse_every_percent", 100)

    def test_zconf_enum_values_survive_an_unrelated_klipper_save(self):
        zconf = [str(ROOT / ".shell/commands/zconf.sh"), str(self.path)]
        expected = {"moonraker_api": "USER_DEFINED", "display": "HEADLESS"}
        for stored in ("USER_DEFINED", "'USER_DEFINED'", '"USER_DEFINED"'):
            with self.subTest(stored=stored):
                self.path.write_text("[Variables]\n")
                subprocess.run([*zconf, "--set", f"moonraker_api={stored}", "display=HEADLESS"],
                               check=True, capture_output=True)
                self.manager.cmd_RELOAD_MOD_PARAMS(None)
                self.assertEqual(self.manager.snapshot(expected), expected)

                self.manager.set_value("touch_interface", "ON")
                for key, value in expected.items():
                    self.assertEqual(subprocess.check_output([*zconf, "--get", key], text=True), value + "\n")

    def test_unquoted_enum_names_still_require_a_matching_declaration(self):
        with self.assertLogs(level="ERROR"):
            self.reload("moonraker_api = HEADLESS\nmidi_start = HEADLESS\ndisplay = HEADLESS\n")
        self.assertEqual(self.manager.variables["moonraker_api"], "MOONRAKER")
        self.assertEqual(self.manager.variables["midi_start"], self.manager.params_map["midi_start"].default)
        self.assertEqual(self.manager.snapshot(["display"])["display"], "HEADLESS")

    def test_moonraker_api_defaults_and_migrates_legacy_setting(self):
        self.assertEqual(self.manager.variables["moonraker_api"], "MOONRAKER")
        for settings, mode in (("disable_moonraker = 0", "MOONRAKER"),
                               ("disable_moonraker = 1", "DISABLED"),
                               ("disable_moonraker = 1\nmoonraker_api = 'USER_DEFINED'", "USER_DEFINED")):
            with self.subTest(settings=settings):
                self.reload(settings + "\n")
                self.assertEqual(self.manager.variables["moonraker_api"], mode)
                self.manager.set_value("touch_interface", "ON")
                self.assertNotIn("disable_moonraker", self.path.read_text())
                self.manager._reload()
                self.assertEqual(self.manager.variables["moonraker_api"], mode)

    def test_moonraker_selection_warns_to_restart_for_each_mode(self):
        messages = []
        self.manager.gcode.respond_raw = messages.append
        for value in ("USER_DEFINED", "DISABLED", "MOONRAKER"):
            messages.clear()
            command = SimpleNamespace(get=lambda key, default=None: {
                "PARAM": "moonraker_api", "VALUE": value
            }.get(key, default), error=RuntimeError, respond_raw=messages.append)
            self.manager.cmd_SET_MOD(command)
            self.assertIn("Restart the printer to apply this change.", messages)
            self.manager._reload()
            self.assertEqual(self.manager.variables["moonraker_api"], value)

    def test_offsets_outside_two_mm_remain_supported(self):
        for value in (-5.0, 5.0):
            self.manager.set_value("z_offset", value)
            self.manager._reload()
            self.assertEqual(self.manager.variables["z_offset"], value)

    def test_preview_scale_round_trips_and_rejects_invalid_sizes_without_changing_storage(self):
        for value in (0.25, 1.75, 3.0):
            self.manager.set_value("feather_preview_scale", value)
            self.manager._reload()
            self.assertEqual(self.manager.variables["feather_preview_scale"], value)
        before = self.path.read_bytes()
        for value in (0, 0.24, 3.01, "nan", "inf", "broken"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.manager.set_value("feather_preview_scale", value)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(self.manager.variables["feather_preview_scale"], 3.0)

    def test_preview_camera_accepts_signed_positions_and_wraps_legacy_turns(self):
        from feather.model_preview import model_settings
        for yaw, pitch, expected_yaw in ((-180, -90, -180), (0, 30, 0), (180, 90, 180), (270, 0, -90)):
            self.manager.set_value("feather_preview_yaw", yaw)
            self.manager.set_value("feather_preview_pitch", pitch)
            self.manager._reload()
            settings = model_settings(lambda key, default: self.manager.variables.get(key, default))
            self.assertEqual(settings[2:4], (expected_yaw, pitch))
        for key, value in (("feather_preview_yaw", -181), ("feather_preview_pitch", -91),
                           ("feather_preview_pitch", 91)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.manager.set_value(key, value)

    def test_all_declared_defaults_pass_validation(self):
        for param in self.manager.params:
            with self.subTest(key=param.key):
                self.assertEqual(self.manager._load_param(param, None),
                                 self.manager._load_param(param, param.default))

    def test_bounded_values_round_trip_and_invalid_stored_values_fall_back(self):
        self.manager.set_value("timelapse_every_percent", 0.1)
        self.manager.set_value("pause_z_min", 0)
        self.manager._reload()
        self.assertEqual(self.manager.variables["timelapse_every_percent"], 0.1)
        self.assertEqual(self.manager.variables["pause_z_min"], 0)
        with self.assertLogs(level="ERROR"):
            self.reload("timelapse_every_percent = 100\npause_z_min = 75\n")
        self.assertEqual(self.manager.variables["timelapse_every_percent"],
                         self.manager.params_map["timelapse_every_percent"].default)
        self.assertEqual(self.manager.variables["pause_z_min"], 75)

    def test_successful_save_publishes_a_complete_snapshot(self):
        self.manager.set_value("pause_z_min", 75)
        before = self.path.read_bytes()
        replace = MOD_PARAMS.os.replace
        observed = []

        def publish(source, destination):
            self.assertEqual(self.path.read_bytes(), before)
            parser = configparser.ConfigParser(interpolation=None)
            parser.read(source)
            self.assertEqual(parser.getfloat("Variables", "pause_z_min"), 80)
            self.assertEqual(set(parser["Variables"]), set(self.manager.variables))
            observed.append(destination)
            replace(source, destination)

        with mock.patch.object(MOD_PARAMS.os, "replace", side_effect=publish):
            self.manager.set_value("pause_z_min", 80)
        self.assertEqual(observed, [str(self.path)])
        self.manager._reload()
        self.assertEqual(self.manager.variables["pause_z_min"], 80)

    def test_failed_write_or_replace_preserves_file_and_rolls_back_memory(self):
        self.manager.set_value("pause_z_min", 75)
        before = self.path.read_bytes()
        self.manager.reactor.reset_mock()

        def partial_write(parser, stream):
            stream.write("[Variables]\npause_z_min = ")
            raise OSError("disk full")

        failures = (
            mock.patch.object(MOD_PARAMS.configparser.ConfigParser, "write",
                              new=partial_write),
            mock.patch.object(MOD_PARAMS.os, "replace",
                              side_effect=OSError("replace failed")),
        )
        for failure in failures:
            with self.subTest(failure=failure), failure, self.assertLogs(level="ERROR"):
                with self.assertRaisesRegex(RuntimeError, "Unable to save"):
                    self.manager.set_value("pause_z_min", 80)
            self.assertEqual(self.manager.variables["pause_z_min"], 75)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.manager.reactor.register_callback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
