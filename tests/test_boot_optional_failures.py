"""Boot continues when optional maintenance operations fail."""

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
        for name in ("init-main.sh", "S99root", "common.sh", "klipper_overlay.sh", "boot/boot_mode.sh"):
            source = (ROOT / ".shell" / name).read_text()
            source = re.sub(
                r'(?<!\$MOD")(?<![\w$])(/opt/config|/opt/PROGRAM/software|/opt/lib|/etc|/data|/root|/tmp)'
                r'(?=/|["\s;]|$)', lambda match: str(self.root) + match[0], source)
            path = self.scripts / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source)
        for name in ("boot/prepare-wired-link.sh", "boot/install-image.sh",
                     "commands/zhttp.sh", "commands/zversion.sh", "commands/ztouch.sh", "commands/zstreams.sh",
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
        self.script(self.scripts / "commands/zshaper.sh", 'touch "$ATTEMPTED/shaper"; exit "$SHAPER_STATUS"')
        self.script(self.scripts / "commands/zconf.sh", "echo 0")
        self.script(self.scripts / "commands/zdisplay.sh", "echo FEATHER")
        self.script(self.bins / "logged", '[ "$LOGGER_STATUS" = 0 ] || exit "$LOGGER_STATUS"; cat')
        self.script(self.bins / "mount", '''
if [ "$#" = 0 ]; then
    [ "$DATA_MOUNT_STATUS" = 0 ] && echo '/dev/mmcblk0p7 mounted'
    exit 0
fi
if [ "$1" = /dev/mmcblk0p7 ]; then exit "$DATA_MOUNT_STATUS"; fi
if [ "$1" = -t ]; then exit "$MOUNT_STATUS"; fi
if [ "$1" = --bind ] && [ "$2" = "$DATA_ROOT" ]; then exit "$DATA_BIND_STATUS"; fi
exit 0''')
        self.script(self.bins / "fsck", "exit 0")
        self.script(self.bins / "date", "exit 0")
        self.script(self.bins / "sync", "exit 0")
        self.script(self.bins / "chroot", '''
case "$2" in
    git) echo main ;;
    */python3) touch "$ATTEMPTED/config"; exit "$CONFIG_STATUS" ;;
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
                   SPLASH_STATUS="0", SHAPER_STATUS="0", LOGGER_STATUS="0",
                   DATA_ROOT=str(self.root / "data"), DATA_MOUNT_STATUS="0", DATA_BIND_STATUS="0")
        env.update({key: str(value) for key, value in statuses.items()})
        return subprocess.run(["bash", str(self.scripts / name), "start"], env=env,
                              text=True, capture_output=True, timeout=20)

    def test_normal_boot_continues_after_optional_failures(self):
        (self.config / "mod_data/database/moonraker-sql.db").touch()
        result = self.run_boot("init-main.sh", SWAP_STATUS=7, OVERLAY_STATUS=8, DB_STATUS=9,
                               SPLASH_STATUS=7, SHAPER_STATUS=8, LOGGER_STATUS=9)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.ready.exists())
        for operation in ("splash", "swap", "overlay", "config", "migrate", "shaper"):
            self.assertTrue((self.attempted / operation).exists(), operation)

    def test_required_mount_failure_still_prevents_ready(self):
        for failure in ("DATA_MOUNT_STATUS", "MOUNT_STATUS", "DATA_BIND_STATUS"):
            with self.subTest(failure=failure):
                result = self.run_boot("init-main.sh", **{failure: 7})
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse(self.ready.exists())
                self.assertFalse((self.attempted / "config").exists())

    def test_required_config_failure_still_prevents_ready(self):
        result = self.run_boot("init-main.sh", CONFIG_STATUS=7, LOGGER_STATUS=9)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.attempted / "config").exists())
        self.assertFalse(self.ready.exists())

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
