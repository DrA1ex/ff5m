"""Public APPLY_PLUGINS entry point, with the printer service replaced on the host."""
import configparser
import os
from pathlib import Path
import select
import shlex
import shutil
import subprocess
import tempfile
import unittest

from tests.gcode_macro_harness import MacroActionError, render_macro


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "macros/base.cfg"


def render(print_state="standby", sd_active=False, paused=False, motion="Ready"):
    return render_macro(BASE, "APPLY_PLUGINS", printer={
        "print_stats": {"state": print_state},
        "virtual_sdcard": {"is_active": sd_active},
        "pause_resume": {"is_paused": paused},
        "idle_timeout": {"state": motion},
    })


class ApplyPluginsTest(unittest.TestCase):
    def test_refuses_active_print_pause_or_motion_without_running_shell(self):
        for state in ({"print_state": "printing"}, {"print_state": "paused"},
                      {"sd_active": True}, {"paused": True}, {"motion": "Printing"}):
            with self.subTest(state=state), self.assertRaisesRegex(MacroActionError, "idle"):
                render(**state)

    def test_console_entry_installs_links_before_handoff_and_rejects_failure(self):
        # Resolve the command exactly as a user would reach it from the console.
        call, = render().commands
        action, name = shlex.split(call)
        self.assertEqual(action, "RUN_SHELL_COMMAND")
        self.assertTrue(name.startswith("CMD="))
        cfg = configparser.RawConfigParser()
        cfg.read(ROOT / "macros/shell.cfg")
        command, = shlex.split(cfg[f"gcode_shell_command {name[4:]}"]["command"])
        relative = Path(command).relative_to("/root/printer_data/scripts")
        for code in (0, 17):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                script = root / relative
                script.parent.mkdir(parents=True)
                shutil.copy2(ROOT / ".shell" / relative, script)
                shutil.copy2(ROOT / ".shell/klipper_overlay.sh", root)
                (root / "log").mkdir()
                (root / "common.sh").write_text(
                    'SCRIPTS="$TEST_ROOT"; MOD_DATA="$TEST_ROOT"; VAR_PATH="$TEST_ROOT/variables.cfg"\n')
                overlay = root / "overlay"
                overlay.write_text('#!/bin/sh\n'
                                   'printf "%s\\n" "$@" >> "$TEST_ROOT/calls"\n'
                                   'exit "$TEST_RESULT"\n')
                overlay.chmod(0o755)
                restart = root / "restart_klipper.sh"
                # Return the asynchronous handoff through a private pipe, without sleeping or
                # polling and without ever signalling a real Klipper process.
                restart.write_text('#!/bin/bash\nprintf "%s\\n" "$@" >> "$TEST_ROOT/calls"\n'
                                   'printf done >&"$HANDOFF_FD"\n')
                restart.chmod(0o755)
                readfd, writefd = os.pipe()
                try:
                    result = subprocess.run(
                        [script],
                        env=dict(os.environ, TEST_ROOT=temp, TEST_RESULT=str(code),
                                 KLIPPER_OVERLAY_BIN=str(overlay), HANDOFF_FD=str(writefd)),
                        capture_output=True, timeout=5, pass_fds=(writefd,))
                    os.close(writefd)
                    writefd = None
                    self.assertTrue(select.select([readfd], [], [], 5)[0])
                    signal = os.read(readfd, 4)
                finally:
                    os.close(readfd)
                    if writefd is not None:
                        os.close(writefd)
                calls = (root / "calls").read_text().splitlines()
                if code:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual((calls, signal), (["install"], b""))
                    self.assertIn(b"not restarted", result.stderr)
                else:
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual((calls, signal), (["install", "--hard"], b"done"))
