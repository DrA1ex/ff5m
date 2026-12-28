"""Exercise the interrupted and requested stock boot paths on real printer configs."""

import configparser
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
MODELS = ("Adventurer5M", "Adventurer5MPro")
SPEC = importlib.util.spec_from_file_location(
    "emergency_test_configfile", ROOT / ".py/klipper/patches/configfile.py")
CONFIGFILE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONFIGFILE)


class EmergencyStockConfigTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = self.root / "opt/config"
        self.mod = self.cfg / "mod"
        self.runtime = self.root / "tmp"
        self.runtime.mkdir()
        self.shell = self.mod / ".shell"
        self.printer = self.cfg / "printer.cfg"
        self.base = self.cfg / "printer.base.cfg"
        self.skip_log = self.cfg / "mod_data/log/skip.log"

        def local_paths(text):
            return text.replace("/tmp/", str(self.runtime) + "/").replace("/opt/config", str(self.cfg))

        shutil.copytree(ROOT / ".cfg", self.mod / ".cfg")
        for path in (self.mod / ".cfg").glob("*.json"):
            path.write_text(local_paths(path.read_text()))
        for name in (".py", "config", "macros", "KAMP", "tuning.cfg"):
            (self.mod / name).symlink_to(ROOT / name)
        for name in ("S00init", "S55boot", "boot/boot_mode.sh", "init-main.sh",
                     "commands/zdisplay.sh", "common.sh", "klipper_overlay.sh"):
            src = ROOT / ".shell" / name
            dst = self.shell / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(local_paths(src.read_text()))
            dst.chmod(0o755)
        with (self.shell / "common.sh").open("a") as out:
            out.write("""
mount_data_partition() { :; }
mount() { :; }
umount() { :; }
init_chroot() { return "${CHROOT_FAIL:-0}"; }
dispose_chroot() { :; }
sync() { :; }
logged() { cat >/dev/null; }
chroot() { [ "$2" = /bin/python3 ] || return 1; shift 2; "$HOST_PY" "$@"; }
""")
        zconf = self.shell / "commands/zconf.sh"
        zconf.write_text('#!/bin/sh\ncase "$3" in display) echo "$SCREEN";; tune_config) echo "$TUNING";; esac\n')
        zconf.chmod(0o755)

    def sh(self, script, **env):
        result = subprocess.run(["bash", "-ec", script], cwd=self.shell, capture_output=True,
                                text=True, timeout=15, env={**os.environ, "HOST_PY": sys.executable,
                                "SCREEN": "FEATHER", "TUNING": "0", **env})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def stock(self, model):
        defaults = ROOT / ".cfg/default/printer" / model
        for path in (self.printer, self.base):
            shutil.copyfile(defaults / path.name, path)
        self.base.write_text(self.base.read_text().replace("pid_Kp: 32.79", "pid_Kp: 48.21"))

    def emergency(self, **env):
        self.sh('source ./S00init; touch "$BOOT_FAILURE_F"; sync() { :; }; boot_guard_main start')
        self.sh("./S55boot start", **env)
        return self.skip_log.read_text()

    def _read_config(self, path):
        parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#", ";"))
        with path.open() as stream:
            parser.read_file(stream)
        return {name: dict(parser[name]) for name in parser.sections()}

    def _includes(self):
        return {name for name in self._read_config(self.printer) if name.startswith("include ")}

    def _klipper_config(self):
        gcode = SimpleNamespace(register_command=lambda *args, **kwargs: None,
                                request_restart=lambda *args: None,
                                error=RuntimeError)
        printer = SimpleNamespace(lookup_object=lambda name: gcode,
                                  get_start_args=lambda: {"config_file": str(self.printer)})
        return CONFIGFILE.PrinterConfig(printer)

    def effective_config(self):
        # The deployed Klipper reader uses readfp on the printer's Python 3.8.
        # Adapt that API, not the config parsing, for newer host Python.
        with mock.patch.object(configparser.RawConfigParser, "readfp",
                               configparser.RawConfigParser.read_file, create=True):
            return self._klipper_config().read_main_config()

    def save_calibration(self):
        with mock.patch.object(configparser.RawConfigParser, "readfp",
                               configparser.RawConfigParser.read_file, create=True):
            reader = self._klipper_config()
            reader.read_main_config()
            reader.set("heater_bed", "pid_ki", 7.18)
            reader.cmd_SAVE_CONFIG(None)

    def assert_calibration(self, config, ki):
        bed = config.getsection("heater_bed")
        self.assertAlmostEqual(bed.getfloat("pid_kp"), 48.21)
        self.assertAlmostEqual(bed.getfloat("pid_ki"), ki)

    def assert_stock_hardware(self, config):
        self.assertFalse(config.has_section("led chamber_light"))
        self.assertFalse(config.has_section("controller_fan driver_fan"))
        self.assertEqual(config.getsection("led chamber_led").get("white_pin"), "PA8")
        self.assertEqual(config.getsection("fan_generic pcb_fan").get("pin"), "PB7")

    def assert_mod_hardware(self, config):
        self.assertEqual(config.getsection("led chamber_light").get("white_pin"), "PA8")
        self.assertEqual(config.getsection("controller_fan driver_fan").get("pin"), "PB7")
        # Stock screen intentionally supplies proxy objects, so the file-level
        # assertion checks that the original pin-owning sections aren't retained.
        self.assertNotIn("led chamber_led", self._read_config(self.base))
        self.assertNotIn("fan_generic pcb_fan", self._read_config(self.base))

    def test_interrupted_first_boot_keeps_both_factory_files(self):
        for model in MODELS:
            with self.subTest(model=model):
                self.stock(model)
                with self.printer.open("a") as out:
                    out.write("\n[include local.cfg]\n")
                (self.cfg / "local.cfg").touch()
                original = self.printer.read_bytes(), self.base.read_bytes()
                log = self.emergency()
                self.assertIn("configuration is ready", log)
                self.assertEqual((self.printer.read_bytes(), self.base.read_bytes()), original)

    def test_all_current_screens_round_trip_with_calibration(self):
        for model in MODELS:
            for index, screen in enumerate(("FEATHER", "STOCK", "GUPPY", "HEADLESS")):
                with self.subTest(model=model, screen=screen):
                    self.stock(model)
                    self.assert_calibration(self.effective_config(), 4.97)
                    settings = dict(SCREEN=screen, TUNING=str(index % 2))
                    self.sh("source ./init-main.sh; fix_config", **settings)
                    self.assertIn(f"include ./mod/config/{screen.lower()}.cfg", self._includes())
                    self.assert_mod_hardware(self.effective_config())
                    self.assert_calibration(self.effective_config(), 4.97)
                    self.save_calibration()
                    self.assert_calibration(self.effective_config(), 7.18)
                    self.assertIn("configuration is ready", self.emergency())
                    original = self.printer.read_bytes(), self.base.read_bytes()
                    self.assertEqual(self._includes(), {"include printer.base.cfg"})
                    self.assert_stock_hardware(self.effective_config())
                    self.assert_calibration(self.effective_config(), 7.18)
                    self.emergency()
                    self.assertEqual((self.printer.read_bytes(), self.base.read_bytes()), original)
                    self.sh("source ./init-main.sh; fix_config", **settings)
                    self.assertIn(f"include ./mod/config/{screen.lower()}.cfg", self._includes())
                    self.assert_mod_hardware(self.effective_config())
                    self.assert_calibration(self.effective_config(), 7.18)

    def test_failed_first_restore_does_not_change_base_and_can_retry(self):
        for model in MODELS:
            with self.subTest(model=model):
                self.stock(model)
                self.sh("source ./init-main.sh; fix_config", SCREEN="STOCK")
                before = self.printer.read_bytes(), self.base.read_bytes()
                rules = self.mod / ".cfg/emergency.cfg"
                saved = rules.read_bytes()
                rules.unlink()
                try:
                    log = self.emergency()
                    self.assertIn("Starting stock firmware anyway", log)
                    self.assertNotIn("configuration is ready", log)
                    self.assertEqual((self.printer.read_bytes(), self.base.read_bytes()), before)
                    self.assert_mod_hardware(self.effective_config())
                finally:
                    rules.write_bytes(saved)
                self.assertIn("configuration is ready", self.emergency())
                self.assert_stock_hardware(self.effective_config())
                self.assert_calibration(self.effective_config(), 4.97)

    def test_retry_after_second_restore_fails(self):
        self.stock(MODELS[1])
        self.sh("source ./init-main.sh; fix_config")
        defaults = self.mod / ".cfg/data.restore.base.cfg"
        saved = defaults.read_bytes()
        defaults.unlink()
        self.assertIn("Stock screen setup failed", self.emergency())
        root = self.printer.read_bytes()
        self.assertEqual(self._includes(), {"include printer.base.cfg"})
        self.assertEqual(self._read_config(self.base)["controller_fan driver_fan"]["pin"], "PB7")
        defaults.write_bytes(saved)
        self.assertIn("configuration is ready", self.emergency())
        self.assertEqual(root, self.printer.read_bytes())
        self.assert_stock_hardware(self.effective_config())

    def test_hard_skip_always_restores_stock(self):
        for model in MODELS:
            with self.subTest(model=model):
                self.stock(model)
                self.sh("source ./init-main.sh; fix_config")
                self.sh('source boot/boot_mode.sh; forge_x_publish_stock_mode stock-hard; ./S55boot start')
                self.assertEqual(self._includes(), {"include printer.base.cfg"})
                self.assert_stock_hardware(self.effective_config())
                self.assertIn("configuration is ready", self.skip_log.read_text())

    def test_formatted_managed_sections_and_includes_recover_then_restore_mod(self):
        for model in MODELS:
            with self.subTest(model=model):
                self.stock(model)
                self.sh("source ./init-main.sh; fix_config")
                self.printer.write_text(self.printer.read_text()
                    .replace("[include ./mod/config/feather.cfg]", "[include mod/config/feather.cfg] # note")
                    .replace("[include ./mod_data/user.cfg]", "[include mod_data/user.cfg] # note")
                    .replace("[led chamber_light]", "[led  chamber_light] # light"))
                self.base.write_text(self.base.read_text()
                    .replace("[controller_fan driver_fan]", "[controller_fan  driver_fan] # fan"))
                self.emergency()
                root, base = self._read_config(self.printer), self._read_config(self.base)
                self.assertEqual(self._includes(), {"include printer.base.cfg"})
                self.assertNotIn("led  chamber_light", root)
                self.assertNotIn("controller_fan  driver_fan", base)
                self.assert_stock_hardware(self.effective_config())
                self.assert_calibration(self.effective_config(), 4.97)
                self.sh("source ./init-main.sh; fix_config")
                self.assertEqual(self._includes(),
                                 {"include printer.base.cfg", "include ./mod/config/feather.cfg",
                                  "include ./mod_data/user.cfg"})
                self.assert_mod_hardware(self.effective_config())
                self.assert_calibration(self.effective_config(), 4.97)

    def test_normal_migration_preserves_bed_with_commented_section_header(self):
        for model in MODELS:
            for comment in (" # calibrated", " ; calibrated"):
                for source in ("base", "printer"):
                    with self.subTest(model=model, comment=comment, source=source):
                        self.stock(model)
                        if source == "printer":
                            self.sh("source ./init-main.sh; fix_config")
                        path = self.base if source == "base" else self.printer
                        path.write_text(path.read_text().replace(
                            "[heater_bed]", "[heater_bed]" + comment))
                        self.assert_calibration(self.effective_config(), 4.97)
                        self.sh("source ./init-main.sh; fix_config")
                        self.assert_calibration(self.effective_config(), 4.97)

    def test_normal_stock_modes_keep_the_vendor_screen_bridge(self):
        for mode in ("stock", "stock-soft"):
            with self.subTest(mode=mode):
                self.stock(MODELS[0])
                self.sh('source boot/boot_mode.sh; forge_x_publish_stock_mode "$MODE"; ./S55boot start',
                        MODE=mode)
                self.assertIn("include ./mod/config/stock.cfg", self._includes())

    def test_unavailable_chroot_cannot_add_mod_include_or_block_clean_stock(self):
        self.stock(MODELS[1])
        original = self.printer.read_bytes(), self.base.read_bytes()
        log = self.emergency(CHROOT_FAIL="7")
        self.assertIn("Starting stock firmware anyway", log)
        self.assertEqual((self.printer.read_bytes(), self.base.read_bytes()), original)
