## Behavioral tests for the Moonraker service lifecycle.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license.

from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).parents[1]


class MoonrakerServiceTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.pidfile = self.root / 'moonraker.pid'
        self.running = self.root / 'running'
        self.events = self.root / 'events'
        commands = self.root / 'bin'
        commands.mkdir()
        scripts = {
            'zconf': '#!/bin/sh\nprintf "0\\n"\n',
            'python3': '#!/bin/sh\nexit 0\n',
            'sleep': '#!/bin/sh\nexit 0\n',
            'start-stop-daemon': '''#!/bin/sh
case " $* " in
    *" -t "*) test -f "$TEST_RUNNING" ;;
    *" -S "*)
        echo start >> "$TEST_EVENTS"
        touch "$TEST_RUNNING"
        echo 123 > "$TEST_PIDFILE"
        ;;
    *" -K "*)
        echo stop >> "$TEST_EVENTS"
        rm -f "$TEST_RUNNING"
        ;;
    *) exit 2 ;;
esac
''',
        }
        for name, text in scripts.items():
            path = commands / name
            path.write_text(text)
            path.chmod(0o755)
        source = (ROOT / '.root/S65moonraker').read_text()
        for original, replacement in (
                ('/root/printer_data', str(self.root / 'printer_data')),
                ('/run/moonraker.pid', str(self.pidfile)),
                ('/opt/config/mod/.shell/commands/zconf.sh', str(commands / 'zconf')),
                ('/bin/python3 ', str(commands / 'python3') + ' ')):
            source = source.replace(original, replacement)
        self.script = self.root / 'S65moonraker'
        self.script.write_text(source)
        self.environment = dict(os.environ, TEST_RUNNING=str(self.running),
                                TEST_EVENTS=str(self.events), TEST_PIDFILE=str(self.pidfile),
                                PATH=str(commands) + os.pathsep + os.environ['PATH'])

    def run_service(self, action):
        result = subprocess.run(['sh', str(self.script), action], env=self.environment,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return self.events.read_text().splitlines() if self.events.exists() else []

    def test_try_restart_does_not_start_a_stopped_service(self):
        self.assertEqual(self.run_service('try-restart'), [])
        self.assertFalse(self.running.exists())
        self.assertFalse((self.root / 'printer_data').exists())

    def test_try_restart_ignores_a_stale_pidfile(self):
        self.pidfile.write_text('123\n')
        self.assertEqual(self.run_service('try-restart'), [])
        self.assertFalse(self.running.exists())

    def test_try_restart_restarts_a_running_service(self):
        self.pidfile.write_text('123\n')
        self.running.touch()
        self.assertEqual(self.run_service('try-restart'), ['stop', 'start'])
        self.assertTrue(self.running.exists())

    def test_explicit_restart_still_starts_a_stopped_service(self):
        self.assertEqual(self.run_service('restart'), ['start'])
        self.assertTrue(self.running.exists())

    def test_control_commands_post_to_the_local_api_and_report_failures(self):
        requests = []
        status = 200

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append(urlsplit(self.path))
                if status is not None:
                    self.send_response(status)
                    self.end_headers()

            def log_message(self, *args):
                pass

        # A local HTTP proxy sees the actual request, including the original host and port.
        server = HTTPServer(('127.0.0.1', 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        commands = self.root / 'bin'
        curl = commands / 'firmware-curl'
        curl.write_text('#!/bin/sh\nexec curl -q --noproxy "" --proxy "$TEST_PROXY" "$@"\n')
        curl.chmod(0o755)
        find = commands / 'find'
        find.write_text(f'#!/bin/sh\necho "{curl}"\n')
        find.chmod(0o755)

        def run(action):
            return subprocess.run([str(ROOT / '.shell/commands/zmoon.sh'), action],
                                  env=dict(self.environment, TEST_PROXY=f'http://127.0.0.1:{server.server_port}'),
                                  capture_output=True, timeout=5)

        for action, path, query in (
                ('restart_klipper', '/printer/restart', {}),
                ('restart_firmware', '/printer/firmware_restart', {}),
                ('recover', '/machine/update/recover', {'name': ['forge-x'], 'hard': ['true']})):
            with self.subTest(action=action):
                requests.clear()
                self.assertEqual(run(action).returncode, 0)
                request, = requests
                self.assertIn(request.hostname, ('localhost', '127.0.0.1'))
                self.assertEqual((request.port, request.path), (7125, path))
                self.assertEqual(parse_qs(request.query), query)

        status = 503
        self.assertEqual(run('restart_klipper').returncode, 2)
        status = None  # Close the connection without an HTTP response.
        self.assertEqual(run('restart_klipper').returncode, 1)
        requests.clear()
        self.assertEqual(run('unknown').returncode, 1)
        self.assertFalse(requests)
