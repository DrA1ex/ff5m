"""Boot continues when optional maintenance operations fail."""

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class OptionalBootFailuresTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = self.root / "opt/config"
        self.mod = self.config / "mod"
        self.scripts = self.mod / ".shell"
        self.bins = self.mod / ".bin/exec"
        self.attempted = self.root / "attempted"
        self.attempted.mkdir()
        self.running = self.root / "services-running"
        self.ready = self.root / "tmp/init_finished_f"
        for path in ("tmp", "etc/init.d", "opt/lib", "root", "data/logFiles",
                     "data/.mod/.forge-x/usr/sbin", "data/.mod/.forge-x/root/moonraker-env",
                     "opt/config/mod_data/database", "opt/config/mod/.cfg"):
            (self.root / path).mkdir(parents=True, exist_ok=True)
        for path, content in (("root/version", "3.1.5\n"), ("etc/hosts", "127.0.0.1 localhost\n"),
                              ("opt/config/mod/version.txt", "1.4.2\n"),
                              ("opt/config/printer.cfg", "[heater_bed]\n"),
                              ("opt/config/mod/.cfg/init.move.cfg", "[heater_bed]\n")):
            (self.root / path).write_text(content)
        # Rebase absolute device filesystem paths, not paths relative to $MOD.
        for name in ("init-main.sh", "S55boot", "S99root", "common.sh", "moonraker_api.sh",
                     "klipper_overlay.sh", "boot/boot_mode.sh", "commands/zdisplay.sh"):
            source = (ROOT / ".shell" / name).read_text()
            source = re.sub(
                r'(?<!\$MOD")(?<![\w$])(/opt/config|/opt/PROGRAM/software|/opt/lib|/usr/bin/python3|/etc|/data|/root|/tmp)'
                r'(?=/|["\s;]|$)', lambda match: str(self.root) + match[0], source)
            path = self.scripts / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source)
            path.chmod(0o755)
        for name in ("boot/boot.sh", "boot/prepare-wired-link.sh", "boot/install-image.sh",
                     "commands/zversion.sh", "commands/ztouch.sh", "commands/zstreams.sh",
                     "motd.sh"):
            self.script(self.scripts / name, "exit 0")
        self.script(self.scripts / "screen.sh", 'touch "$ATTEMPTED/splash"; exit "$SPLASH_STATUS"')
        self.script(self.scripts / "boot/init_boot_flag.sh", "exit 1")
        self.script(self.scripts / "boot/init_swap.sh", 'touch "$ATTEMPTED/swap"; exit "$SWAP_STATUS"')
        self.script(self.bins / "overlay", 'touch "$ATTEMPTED/overlay"; exit "$OVERLAY_STATUS"')
        self.script(self.scripts / "migrate_db.sh", '''
if [ "$1" = --check ]; then exit "$DB_CHECK_STATUS"; fi
touch "$ATTEMPTED/migrate"
exit "$DB_STATUS"''')
        self.script(self.scripts / "commands/zhttp.sh", 'touch "$ATTEMPTED/http"; exit "$HTTP_STATUS"')
        self.script(self.scripts / "commands/zshaper.sh", 'touch "$ATTEMPTED/shaper"; exit "$SHAPER_STATUS"')
        self.script(self.scripts / "commands/zconf.sh", '''
if [ "$3" = display ]; then
    printf '%s\\n' "$DISPLAY_VALUE"
    exit "$DISPLAY_STATUS"
fi
echo 0''')
        self.script(self.bins / "logged", r'''
record=$(mktemp "$ATTEMPTED/logger-args.XXXXXX") || exit 1
printf '%s\n' "$@" > "$record"
[ "$LOGGER_STATUS" = 0 ] || exit "$LOGGER_STATUS"
cat''')
        self.script(self.bins / "fstrim", "exit 0")
        self.script(self.bins / "mount", '''
if [ "$#" = 0 ]; then
    [ "$DATA_MOUNT_STATUS" = 0 ] && echo '/dev/mmcblk0p7 mounted'
    exit 0
fi
if [ "$1" = /dev/mmcblk0p7 ]; then exit "$DATA_MOUNT_STATUS"; fi
if [ "$1" = -t ]; then exit "$MOUNT_STATUS"; fi
if [ "$1" = --bind ] && [ "$2" = "$DATA_ROOT" ]; then exit "$DATA_BIND_STATUS"; fi
if [ "$1" = --bind ] && [ "$2" = "$CONFIG_ROOT" ]; then touch "$ATTEMPTED/config-mount"; fi
exit 0''')
        self.script(self.bins / "fsck", "exit 0")
        self.script(self.bins / "date", "exit 0")
        self.script(self.bins / "sync", "exit 0")
        # BSD sed requires an explicit backup suffix for in-place edits.
        self.script(self.bins / "sed", '''
if [ "$1" = -i ] && ! /usr/bin/sed --version > /dev/null 2>&1; then
    shift
    exec /usr/bin/sed -i '' "$@"
fi
exec /usr/bin/sed "$@"''')
        self.script(self.bins / "chroot", '''
case "$2" in
    git) [ "$GIT_STATUS" = 0 ] || exit "$GIT_STATUS"; echo main ;;
    */version.sh) touch "$ATTEMPTED/version"; exit "$VERSION_STATUS" ;;
    */python3)
        touch "$ATTEMPTED/config"
        if [ "$4" = --batch ]; then cp "$5" "$ATTEMPTED/batch.json"; fi
        exit "$CONFIG_STATUS" ;;
    */start.sh) touch "$SERVICES_RUNNING" ;;
    */stop.sh) rm -f "$SERVICES_RUNNING" ;;
    */restore_ota.sh) touch "$ATTEMPTED/restore"; exit "$RESTORE_STATUS" ;;
esac''')

    @staticmethod
    def script(path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def run_boot(self, name, **statuses):
        env = dict(os.environ, ATTEMPTED=str(self.attempted), SERVICES_RUNNING=str(self.running),
                   SWAP_STATUS="0", OVERLAY_STATUS="0", DB_STATUS="0", DB_CHECK_STATUS="0",
                   RESTORE_STATUS="0", MOUNT_STATUS="0", CONFIG_STATUS="0",
                   SPLASH_STATUS="0", SHAPER_STATUS="0", LOGGER_STATUS="0", HTTP_STATUS="0",
                   DATA_ROOT=str(self.root / "data"), CONFIG_ROOT=str(self.config),
                   DATA_MOUNT_STATUS="0", DATA_BIND_STATUS="0", DISPLAY_VALUE="FEATHER",
                   DISPLAY_STATUS="0", GIT_STATUS="0", VERSION_STATUS="0")
        env.update({key: str(value) for key, value in statuses.items()})
        return subprocess.run(["bash", str(self.scripts / name), "start"], env=env,
                              text=True, capture_output=True, timeout=20)

    def test_boot_screen_uses_eight_rows_until_services_are_running(self):
        for script, log_path, show_on_screen in (
                ("init-main.sh", "opt/config/mod_data/log/init.log", True),
                ("S55boot", "data/logFiles/boot.log", True),
                ("S99root", "data/logFiles/boot.log", True),
                ("S99root", "data/logFiles/boot.log", False)):
            with self.subTest(script=script, show_on_screen=show_on_screen):
                result = self.run_boot(script)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                calls = []
                for record in self.attempted.glob("logger-args.*"):
                    args = record.read_text().splitlines()
                    if str(self.root / log_path) in args:
                        calls.append(args)
                    record.unlink()

                self.assertEqual(len(calls), 1, calls)
                args = calls[0]
                self.assertEqual("--send-to-screen" in args, show_on_screen)
                if show_on_screen:
                    self.assertIn("--screen-queue", args)
                    self.assertEqual(args[args.index("--screen-queue") + 1], "8")
                else:
                    self.assertNotIn("--screen-queue", args)
                self.assertEqual("--screen-no-followup" in args, script == "S99root")

    def test_normal_boot_continues_after_optional_failures(self):
        (self.config / "mod_data/database/moonraker-sql.db").touch()
        result = self.run_boot("init-main.sh", SWAP_STATUS=7, OVERLAY_STATUS=8, DB_STATUS=9,
                               SPLASH_STATUS=7, SHAPER_STATUS=8, LOGGER_STATUS=9, HTTP_STATUS=7,
                               CONFIG_STATUS=7)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.ready.exists())
        for operation in ("splash", "swap", "http", "overlay", "config", "migrate", "shaper"):
            self.assertTrue((self.attempted / operation).exists(), operation)

    def test_legacy_api_selection_is_migrated_before_services_start(self):
        cfg_script = self.scripts / "commands/zconf.sh"
        cfg_script.write_text((ROOT / ".shell/commands/zconf.sh").read_text())
        variables = self.config / "mod_data/variables.cfg"
        for settings, expected in (
                ("disable_moonraker=0\n", "MOONRAKER"),
                ("disable_moonraker=1\n", "DISABLED"),
                ("disable_moonraker=1\nmoonraker_api='USER_DEFINED'\n", "USER_DEFINED"),
                ("disable_moonraker=1\nmoonraker_api='MOONRAKER'\n", "MOONRAKER"),
                ("disable_moonraker=0\nmoonraker_api='DISABLED'\n", "DISABLED")):
            with self.subTest(settings=settings):
                self.ready.unlink(missing_ok=True)
                variables.write_text("[Variables]\n" + settings)
                result = self.run_boot("init-main.sh")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                result = subprocess.run(
                    [str(cfg_script), str(variables), "--get", "moonraker_api"],
                    text=True, capture_output=True, check=True)
                self.assertEqual(result.stdout.strip(), expected)
        before = variables.read_bytes()
        self.ready.unlink(missing_ok=True)
        result = self.run_boot("init-main.sh")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(variables.read_bytes(), before)

    def test_api_migration_failure_does_not_prevent_boot(self):
        variables = self.config / "mod_data/variables.cfg"
        variables.write_text("[Variables]\ndisable_moonraker=1\n")
        self.script(self.scripts / "commands/zconf.sh", f'''
if [ "$2" = --set ]; then exit 17; fi
exec "{ROOT / '.shell/commands/zconf.sh'}" "$@"''')

        result = self.run_boot("init-main.sh")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.ready.exists())
        self.assertIn("Optional operation failed (17): migrate_moonraker_api",
                      result.stdout + result.stderr)
        self.assertNotIn("moonraker_api", variables.read_text())

        result = self.run_boot("S99root", DB_CHECK_STATUS=1)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.running.exists())
        self.assertFalse((self.attempted / "migrate").exists())

    def test_display_defaults_and_preserves_valid_modes(self):
        for value, expected in (
                ("", "feather"), ("INVALID", "feather"),
                ("FEATHER", "feather"), ("STOCK", "stock"),
                ("HEADLESS", "headless"), ("GUPPY", "guppy")):
            with self.subTest(value=value):
                self.ready.unlink(missing_ok=True)
                result = self.run_boot("init-main.sh", DISPLAY_VALUE=value)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertTrue(self.ready.exists())
                batch = json.loads((self.attempted / "batch.json").read_text())
                params = [Path(entry["params"]).name for entry in batch
                          if "params" in entry and Path(entry["params"]).name.startswith("init.display.")]
                self.assertEqual(params, [f"init.display.{expected}.cfg"])

    def test_version_failure_is_logged_and_does_not_prevent_ready(self):
        for git_status, version_status, expected, version_attempted in (
                (37, 0, 37, False), (0, 43, 43, True)):
            with self.subTest(git_status=git_status, version_status=version_status):
                self.ready.unlink(missing_ok=True)
                (self.attempted / "version").unlink(missing_ok=True)
                result = self.run_boot("init-main.sh", GIT_STATUS=git_status,
                                       VERSION_STATUS=version_status)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertTrue(self.ready.exists())
                self.assertEqual((self.attempted / "version").exists(), version_attempted)
                self.assertRegex(result.stdout + result.stderr, rf"\b{expected}\b")

    def test_stock_migration_failure_does_not_prevent_ready(self):
        firmware = self.root / "opt/PROGRAM/software/5.1.9/firmwareExe"
        firmware.parent.mkdir(parents=True)
        firmware.write_bytes(b"firmware")
        self.script(self.root / "usr/bin/python3",
                    'touch "$ATTEMPTED/stock-migrate"; exit 17')

        result = self.run_boot("init-main.sh")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.attempted / "stock-migrate").exists())
        self.assertTrue((self.attempted / "config").exists())
        self.assertTrue(self.ready.exists())

    def test_required_mount_failure_still_prevents_ready(self):
        for failure in ("DATA_MOUNT_STATUS", "MOUNT_STATUS", "DATA_BIND_STATUS"):
            with self.subTest(failure=failure):
                result = self.run_boot("init-main.sh", **{failure: 7})
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse(self.ready.exists())
                self.assertFalse((self.attempted / "config").exists())
                self.assertFalse((self.attempted / "config-mount").exists())

    def test_logger_failure_does_not_prevent_late_boot(self):
        self.ready.touch()
        failure = self.mod / "BOOT_FLAG_FAILURE"
        failure.touch()
        self.script(self.scripts / "boot/boot.sh", r'''
printf '%262144s\n' x
touch "$ATTEMPTED/boot"
echo done''')

        result = self.run_boot("S55boot", LOGGER_STATUS=17)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.attempted / "boot").exists())

        result = self.run_boot("S99root", LOGGER_STATUS=17)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.running.exists())
        self.assertFalse(failure.exists())

    def test_database_bootstrap_failure_does_not_prevent_services(self):
        self.ready.touch()
        failure = self.mod / "BOOT_FLAG_FAILURE"
        failure.touch()
        result = self.run_boot("S99root", DB_CHECK_STATUS=1, DB_STATUS=9, RESTORE_STATUS=8)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.running.exists())
        self.assertTrue((self.attempted / "migrate").exists())
        self.assertTrue((self.attempted / "restore").exists())
        self.assertFalse(failure.exists())
