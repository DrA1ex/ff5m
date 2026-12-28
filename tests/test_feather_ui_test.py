## Host-side contracts for the lazy on-printer Feather UI runner.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import configparser
import copy
import csv
import http.server
import importlib.util
import json
import pathlib
import re
import tempfile
import threading
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).parents[1]
PLUGINS = ROOT / ".py" / "klipper" / "plugins"

import sys
sys.path.insert(0, str(PLUGINS))

from feather_ui_test import feature as UI_TEST_FEATURE  # noqa: E402
from feather_ui_test import artifacts as ARTIFACTS  # noqa: E402
from feather_ui_test import runner as UI_TEST  # noqa: E402
from feather_ui_test import scenarios as SCENARIOS  # noqa: E402
from feather_ui_test import context_fixtures as CONTEXT_FIXTURES  # noqa: E402
from feather_ui_test import resources as RESOURCES  # noqa: E402
import feather_screen as FEATHER  # noqa: E402
from feather.files import FileEntry  # noqa: E402
from feather.features.manager import LazyFeatureManager  # noqa: E402
from ff5m_ui import dialogs as dialog_ui  # noqa: E402
from ff5m_ui.home import page as HOME_PAGE  # noqa: E402
from ui.font_metrics import get_font_metrics  # noqa: E402
from tests.visual_checks import hybrid as HYBRID  # noqa: E402
from ff5m_ui import state_screens as state_ui  # noqa: E402
from tests.feather_render_test_helper import RenderCapture, prompt_wire, state_screen  # noqa: E402
from tests.test_feather_screen import blank_page  # noqa: E402
from tests.test_operation_context import FakePrinter, load_repository_context_registry  # noqa: E402


class AsyncReactor:
    def register_async_callback(self, callback):
        callback(1.0)


class GCmd:
    def __init__(self, values=None):
        self.values = values or {}
        self.responses = []

    def get(self, name, default=None):
        return self.values.get(name, default)

    def get_int(self, name, default=0):
        return int(self.values.get(name, default))

    def respond_info(self, message):
        self.responses.append(message)

    def error(self, message):
        return RuntimeError(message)


JPEG = b"\xff\xd8\xff\xe0 screen picture \xff\xd9"


class ScreenStreamer:
    """A local HTTP server in place of the screen streamer: it answers each request with the next queued
    (status, headers, body), repeating the last one, and records the paths it was asked for."""

    SNAPSHOT_HEADERS = {"Content-Type": "image/jpeg", "X-Snapshot-Read": "after-request"}

    def __init__(self, *responses):
        self.responses = list(responses)
        self.paths = []
        streamer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                streamer.paths.append(self.path)
                status, headers, body = (
                    streamer.responses.pop(0) if len(streamer.responses) > 1 else streamer.responses[0])
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = self.server.server_address
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class ArtifactWorkerTest(unittest.TestCase):
    def test_frame_capture_requires_continuous_quiet_window(self):
        worker = object.__new__(ARTIFACTS.ArtifactWorker)
        frames = [b"first", b"first", b"second", b"second",
                  b"second", b"second"]
        worker._read_frame = mock.Mock(side_effect=frames)

        with mock.patch.object(ARTIFACTS, "FRAME_SETTLE_INTERVAL", 0.15), \
                mock.patch.object(ARTIFACTS, "FRAME_SETTLE_TIMEOUT", 2.0), \
                mock.patch.object(ARTIFACTS.time, "monotonic", side_effect=(
                    0.0, 0.0, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30)), \
                mock.patch.object(ARTIFACTS.time, "sleep") as sleep:
            data, digest, observed_time = worker._stable_frame()

        self.assertEqual(data, b"second")
        self.assertIsInstance(observed_time, float)
        self.assertEqual(
            digest, ARTIFACTS.hashlib.sha256(b"second").hexdigest())
        self.assertEqual(worker._read_frame.call_count, 6)
        self.assertEqual(sleep.call_count, 5)

    def test_settling_hashes_only_the_frame_it_accepts(self):
        worker = object.__new__(ARTIFACTS.ArtifactWorker)
        frames = [b"first", b"first", b"second", b"second",
                  b"second", b"second"]
        worker._read_frame = mock.Mock(side_effect=frames)
        real_sha256 = ARTIFACTS.hashlib.sha256

        with mock.patch.object(ARTIFACTS, "FRAME_SETTLE_INTERVAL", 0.15), \
                mock.patch.object(ARTIFACTS, "FRAME_SETTLE_TIMEOUT", 2.0), \
                mock.patch.object(ARTIFACTS.time, "monotonic", side_effect=(
                    0.0, 0.0, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30)), \
                mock.patch.object(ARTIFACTS.time, "sleep"), \
                mock.patch.object(ARTIFACTS.hashlib, "sha256",
                                  side_effect=real_sha256) as sha256:
            data, digest, observed_time = worker._stable_frame()

        # Change detection must not cost a SHA-256 pass per sample: the
        # printer's Cortex-A7 shares its cores with Klipper, and the loop
        # samples every 50 ms until the screen goes quiet.
        self.assertEqual(sha256.call_count, 1)
        self.assertEqual(data, b"second")
        self.assertEqual(digest, real_sha256(b"second").hexdigest())
        self.assertIsInstance(observed_time, float)

    def test_one_shot_capture_does_not_wait_for_a_quiet_framebuffer(self):
        worker = object.__new__(ARTIFACTS.ArtifactWorker)
        worker.run_directory = "/unused"
        worker._read_frame = mock.Mock(return_value=b"current")
        worker._stable_frame = mock.Mock(
            side_effect=AssertionError("one-shot capture waited for settling"))
        worker.records = []

        with mock.patch.object(ARTIFACTS, "_atomic_json") as atomic_json, \
                mock.patch.object(ARTIFACTS.time, "time",
                                  return_value=1234.5), \
                mock.patch("builtins.open", mock.mock_open()):
            record = worker._capture(
                1, "periodic", {"time": 1000.0}, settle=False)

        self.assertEqual(
            record["sha256"],
            ARTIFACTS.hashlib.sha256(b"current").hexdigest())
        self.assertEqual(record["time"], 1234.5)
        worker._read_frame.assert_called_once_with()
        worker._stable_frame.assert_not_called()
        atomic_json.assert_not_called()

    def test_writes_streamer_jpeg_manifest_telemetry_and_log_slice(self):
        streamer = ScreenStreamer((200, ScreenStreamer.SNAPSHOT_HEADERS, JPEG))
        self.addCleanup(streamer.close)
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            run = root / "20260729-120000-ui"
            run.mkdir()
            printer_log = root / "printer.log"
            printer_log.write_text("before\n", encoding="utf-8")
            active = root / "active.json"
            active.write_text("{}\n", encoding="utf-8")

            worker = ARTIFACTS.ArtifactWorker(
                AsyncReactor(), str(run), str(printer_log), streamer.address)
            printer_log.write_text("before\nafter\n", encoding="utf-8")
            captured = []
            captured_event = threading.Event()
            worker.capture(
                1, "Main menu", {"page": "MAIN_MENU"},
                lambda value: (captured.append(value), captured_event.set()))
            self.assertTrue(captured_event.wait(3.0))
            self.assertFalse(isinstance(captured[0], Exception))
            with (run / "artifact_timing.csv").open(
                    newline="", encoding="utf-8") as stream:
                timings = list(csv.DictReader(stream))
            self.assertEqual(len(timings), 1)
            self.assertEqual(timings[0]["label"], "Main menu")
            self.assertEqual(timings[0]["capture_kind"], "semantic")
            self.assertEqual(timings[0]["success"], "True")
            self.assertGreaterEqual(float(timings[0]["queue_delay_ms"]), 0.0)
            self.assertGreater(float(timings[0]["duration_ms"]), 0.0)

            worker.telemetry(
                "positions", ("time", "x", "y", "z"),
                {"time": 1, "x": 2, "y": 3, "z": 4})
            worker.log("finished phase")
            finished = []
            finished_event = threading.Event()
            with mock.patch.object(ARTIFACTS, "ACTIVE_MARKER", str(active)):
                worker.finish(
                    {"outcome": "passed",
                     "operation_context": {
                         "passed": True, "scenario_count": 0,
                         "scenarios": []},
                     "_operation_context_artifact": {
                         "passed": True, "scenarios": []}},
                    lambda value: (finished.append(value),
                                   finished_event.set()))
                self.assertTrue(finished_event.wait(3.0))
            worker.stop()

            # The streamer's JPEG is the artifact, byte for byte; this settled
            # capture asked again until the picture stayed the same.
            self.assertGreater(len(streamer.paths), 1)
            self.assertEqual(set(streamer.paths), {"/?action=snapshot"})
            self.assertTrue(captured[0]["file"].endswith(".jpg"))
            self.assertEqual((run / captured[0]["file"]).read_bytes(), JPEG)
            self.assertEqual(captured[0]["sha256"], ARTIFACTS.hashlib.sha256(JPEG).hexdigest())
            manifest = json.loads((run / "manifest.json").read_text())
            self.assertEqual(manifest[0]["page"], "MAIN_MENU")
            self.assertTrue(manifest[0]["passed"])
            self.assertIn("time,x,y,z", (run / "positions.csv").read_text())
            self.assertIn("finished phase", (run / "run.log").read_text())
            self.assertEqual((run / "printer.log").read_text(), "after\n")
            operation = json.loads(
                (run / "operation_context.json").read_text())
            self.assertTrue(operation["passed"])
            summary = json.loads((run / "summary.json").read_text())
            self.assertNotIn("_operation_context_artifact", summary)
            self.assertTrue(summary["operation_context"]["passed"])
            self.assertFalse(active.exists())

    def _finish_with_printer_log(self, lines, outcome="passed"):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            run = root / "20260729-120000-ui"
            run.mkdir()
            printer_log = root / "printer.log"
            printer_log.write_text(
                "Traceback (most recent call last):\n"
                "  before this run started\n", encoding="utf-8")
            active = root / "active.json"
            worker = ARTIFACTS.ArtifactWorker(
                AsyncReactor(), str(run), str(printer_log))
            with printer_log.open("a", encoding="utf-8") as stream:
                stream.write("".join(line + "\n" for line in lines))
            finished = []
            finished_event = threading.Event()
            with mock.patch.object(ARTIFACTS, "ACTIVE_MARKER", str(active)):
                worker.finish(
                    {"outcome": outcome, "reason": None, "failures": []},
                    lambda value: (finished.append(value),
                                   finished_event.set()))
                self.assertTrue(finished_event.wait(3.0))
            worker.stop()
            written = json.loads((run / "summary.json").read_text())
            self.assertEqual(written, finished[0])
            return written

    def test_fatal_printer_log_line_fails_a_passed_run(self):
        summary = self._finish_with_printer_log([
            "Homing move end: endstops=['z'] error=None",
            "MCU 'mcu' shutdown: Timer too close",
            "Transition to shutdown state: MCU 'mcu' shutdown: Timer too close",
        ])

        self.assertEqual(summary["outcome"], "failed")
        self.assertEqual(summary["failures"], [{
            "step": "printer-log",
            "error": "2 fatal printer log line(s); first at line 2: "
                     "MCU 'mcu' shutdown: Timer too close"}])
        self.assertEqual(summary["reason"], summary["failures"][0]["error"])
        self.assertEqual(
            [item["line"] for item in summary["printer_log_failures"]],
            [2, 3])

    def test_traceback_of_an_already_failed_step_is_not_counted_twice(self):
        summary = self._finish_with_printer_log([
            "[feather_ui_test] step failed: print_mesh-context-verify",
            "Traceback (most recent call last):",
            "  File \"runner.py\", line 824, in _advance",
        ], outcome="failed")
        self.assertEqual(summary["printer_log_failures"], [])
        self.assertEqual(summary["failures"], [])

    def test_healthy_printer_log_and_earlier_failures_keep_the_outcome(self):
        healthy = self._finish_with_printer_log([
            "Homing move end: endstops=['z'] error=None",
            "[feather_ui_test] STEP_START index=409 kind=call "
            "label=ui-error-restart eventtime=14797.931848",
            "Probe samples exceed tolerance. Retrying...",
        ])
        self.assertEqual(healthy["outcome"], "passed")
        self.assertEqual(healthy["printer_log_failures"], [])

        aborted = self._finish_with_printer_log(
            ["Traceback (most recent call last):"], outcome="aborted")
        self.assertEqual(aborted["outcome"], "aborted")
        self.assertEqual(aborted["failures"][0]["step"], "printer-log")

    def test_capture_started_counter_brackets_frame_work(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            run = root / "20260729-120000-ui"
            run.mkdir()
            printer_log = root / "printer.log"
            printer_log.write_text("", encoding="utf-8")
            worker = ARTIFACTS.ArtifactWorker(
                AsyncReactor(), str(run), str(printer_log))
            started = threading.Event()
            release = threading.Event()
            done = threading.Event()

            def capture(*_args):
                started.set()
                release.wait(3.0)
                return {"file": "screen.jpg"}

            worker._capture = capture
            worker.capture(1, "held", {}, lambda _value: done.set())
            self.assertEqual(worker.captures_queued, 1)
            self.assertTrue(started.wait(3.0))
            self.assertEqual(worker.captures_started, 1)
            self.assertEqual(worker.captures_finished, 0)
            release.set()
            self.assertTrue(done.wait(3.0))
            worker.stop()

        self.assertEqual(worker.captures_finished, 1)

    def _failed_capture(self, streamer_address):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            run = root / "20260729-120000-ui"
            run.mkdir()
            printer_log = root / "printer.log"
            printer_log.write_text("", encoding="utf-8")
            worker = ARTIFACTS.ArtifactWorker(
                AsyncReactor(), str(run), str(printer_log), streamer_address)
            results = []
            done = threading.Event()
            worker.capture(
                1, "screen", {},
                lambda value: (results.append(value), done.set()),
                settle=False)
            self.assertTrue(done.wait(3.0))
            worker.stop()
            worker.thread.join(3.0)
            self.assertEqual([path.suffix for path in run.iterdir()], [".csv"])

        # The finished counter still has to move, otherwise a failed capture
        # and a hung one look the same.
        self.assertEqual(worker.captures_started, 1)
        self.assertEqual(worker.captures_finished, 1)
        self.assertIsInstance(results[0], Exception)
        return str(results[0])

    def test_capture_fails_without_a_current_screen_jpeg(self):
        cases = (
            ((503, {}, b"Source Offline"), "answered 503"),
            # An older streamer answers with its latest frame, which may show the screen before the change.
            ((200, {"Content-Type": "image/jpeg"}, JPEG), "restart S98screen"),
            ((200, ScreenStreamer.SNAPSHOT_HEADERS, b"<html>"), "did not return a JPEG"),
        )
        for response, error in cases:
            with self.subTest(error=error):
                streamer = ScreenStreamer(response)
                self.addCleanup(streamer.close)
                self.assertIn(error, self._failed_capture(streamer.address))

        closed = ScreenStreamer()
        address = closed.address
        closed.close()
        self.assertIn("unavailable", self._failed_capture(address))

    def test_retention_preserves_newest_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            current = root / "20260729-120004-000001-ui"
            current.mkdir()
            (current / "summary.json").write_text(
                '{"outcome":"passed"}', encoding="utf-8")
            names = []
            for index in range(4):
                name = "20260729-12000%d-000001-ui" % index
                names.append(name)
                directory = root / name
                directory.mkdir()
                outcome = "failed" if index == 3 else "passed"
                (directory / "summary.json").write_text(
                    json.dumps({"outcome": outcome}), encoding="utf-8")
            worker = ARTIFACTS.ArtifactWorker(
                AsyncReactor(), str(current), "/missing-log")

            with mock.patch.object(ARTIFACTS, "MAX_RUNS", 3), \
                    mock.patch.object(ARTIFACTS, "MAX_BYTES", 1024 * 1024):
                worker._retain()
            worker.stop()

            remaining = {path.name for path in root.iterdir() if path.is_dir()}
            self.assertEqual(len(remaining), 3)
            self.assertIn(names[-1], remaining)


class RunnerContractTest(unittest.TestCase):
    def test_disabled_captures_skip_all_framebuffer_paths_but_keep_operation_stages(self):
        host = mock.Mock()
        host._operation_context_status.return_value = {
            "revision": 1, "context_types": ["mesh"],
            "context_path": ["mesh"], "current_state": "HEATING",
        }
        run = UI_TEST.UITestRun(host)
        run.running = True
        run.capture_screenshots = False
        run.screen_capture_interval = 5.0
        run.next_periodic_capture = 1.0
        run.worker = mock.Mock()
        run._schedule = mock.Mock()
        run._screen_metadata = mock.Mock(return_value={"page": "CALIBRATION_PROGRESS"})
        run.steps = [{"kind": "capture", "label": "ui-home"}, {"kind": "assert"}]

        run.update(1.0)
        run._periodic_capture_tick(1.0)
        run._capture(run.steps[0])

        self.assertEqual(run.step_index, 1)
        self.assertEqual(run.step_runtime, {})
        self.assertEqual(run.calibration_stages[0]["current_state"], "HEATING")
        run.worker.capture.assert_not_called()
        run._screen_metadata.assert_not_called()
        host.renderer.request_presented_receipt.assert_not_called()
        host.reactor.register_callback.assert_not_called()
        run._schedule.assert_called_once()
        self.assertFalse(run.get_status()["capture_screenshots"])

    def test_initial_idle_stage_capture_has_a_review_expectation(self):
        host = type("Host", (), {
            "_operation_context_status": lambda self, eventtime: {
                "revision": 1, "context_types": (), "context_path": (),
                "current_state": None},
            "_operation_context_text": lambda self, **kwargs: "",
            "page": FEATHER.ScreenPage.IDLE_HOME,
        })()
        run = UI_TEST.UITestRun(host)
        run.running = True
        run.phase = SCENARIOS.ScenarioCatalog(run).build_steps("UI")[0]["phase"]
        run.worker = mock.Mock()
        run._screen_metadata = lambda: {"page": host.page.name}
        run.update(1.0)

        number, label, metadata, _callback = run.worker.capture.call_args.args
        with tempfile.TemporaryDirectory() as temporary:
            directory = pathlib.Path(temporary)
            filename = "%03d-frame.bmp" % number
            (directory / filename).write_bytes(b"saved frame")
            (directory / "manifest.json").write_text(json.dumps([
                dict(metadata, file=filename, label=label)]))
            records = HYBRID.load_manifest(directory)
            ready, missing = HYBRID.attach_expectations(
                records, HYBRID.load_expectations(
                    ROOT / "tests/visual_checks/expectations.json"))

        self.assertEqual(missing, [])
        self.assertEqual(len(ready), 1)
        self.assertEqual(ready[0]["path"], records[0]["path"])

    def test_stage_capture_follows_semantic_context_revisions(self):
        operation = {
            "revision": 1,
            "context_types": ("bed_level", "nozzle_clean"),
            "context_path": ("Bed Mesh", "Nozzle Cleaning"),
            "current_state": "CLEANING",
        }
        host = type("Host", (), {
            "_operation_context_status":
                lambda self, eventtime: dict(operation),
            "_operation_context_text":
                lambda self, eventtime=None, status=None:
                " -> ".join(tuple(status["context_path"]) +
                            (status["current_state"],)),
            "page": FEATHER.ScreenPage.CALIBRATION_PROGRESS,
        })()
        run = UI_TEST.UITestRun(host)
        run.running = True
        run.phase = "mesh"
        run.worker = mock.Mock()
        run._screen_metadata = lambda: {"page": "CALIBRATION_PROGRESS"}

        run.update(1.0)
        run.update(2.0)
        operation["revision"] = 2
        run.update(3.0)
        operation.update(revision=3, current_state="LEVELING",
                         context_types=("bed_level",),
                         context_path=("Bed Mesh",))
        run.update(4.0)

        # LEVELING drives the toolhead against the bed: the stage is kept on
        # the timeline, but the framebuffer is not read.
        self.assertEqual(run.worker.capture.call_count, 1)
        self.assertEqual(
            [stage["current_state"] for stage in run.calibration_stages],
            ["CLEANING", "LEVELING"])
        self.assertEqual(
            run.calibration_stages[0]["context_types"],
            ("bed_level", "nozzle_clean"))
        self.assertEqual(
            run.calibration_stages[1]["context_path"], ("Bed Mesh",))
        # Stage captures settle the framebuffer, so a post-mortem has to see
        # that one was requested and be able to tell it from a semantic one.
        logged = [str(call[0][0]) for call in run.worker.log.call_args_list]
        self.assertEqual(
            len([line for line in logged
                 if line.startswith("CAPTURE_QUEUED")]), 1)
        self.assertEqual(
            [line for line in logged if line.startswith("STAGE ")], [
                "STAGE mesh-stage-Bed Mesh -> LEVELING "
                "page=CALIBRATION_PROGRESS screenshot skipped during LEVELING"])
        self.assertEqual(
            run.worker.capture.call_args_list[0][0][2]["capture_kind"],
            "stage")

    def test_operation_stage_changes_are_not_limited_by_test_phase(self):
        operation = {
            "revision": 1,
            "context_types": ("recovery",),
            "context_path": ("Recovery",),
            "current_state": "HEATING NOZZLE",
        }
        host = type("Host", (), {
            "_operation_context_status":
                lambda self, eventtime: dict(operation),
            "_operation_context_text":
                lambda self, eventtime=None, status=None:
                " -> ".join(tuple(status["context_path"]) +
                            (status["current_state"],)),
            "page": FEATHER.ScreenPage.CALIBRATION_PROGRESS,
        })()
        run = UI_TEST.UITestRun(host)
        run.running = True
        run.phase = "recovery"
        run.worker = mock.Mock()
        run._screen_metadata = lambda: {"page": "CALIBRATION_PROGRESS"}

        run.update(1.0)
        operation.update(revision=2, current_state="HOMING")
        run.update(2.0)
        operation.update(revision=3, current_state="POSITIONING")
        run.update(3.0)
        run.phase = "future_workflow"
        operation.update(revision=4, current_state="RESTORING")
        run.update(4.0)

        labels = [call[0][1] for call in run.worker.capture.call_args_list]
        self.assertEqual(labels, [
            "recovery-stage-Recovery -> HEATING NOZZLE",
            "recovery-stage-Recovery -> POSITIONING",
            "future_workflow-stage-Recovery -> RESTORING",
        ])
        self.assertEqual(
            [stage["current_state"] for stage in run.calibration_stages],
            ["HEATING NOZZLE", "HOMING", "POSITIONING", "RESTORING"])
        self.assertTrue(all(
            call[0][2]["capture_kind"] == "stage"
            for call in run.worker.capture.call_args_list))

    def test_tap_waits_for_active_gcode_before_advancing(self):
        callbacks = []
        reactor = type("Reactor", (), {
            "register_callback": lambda self, callback, when=None:
                callbacks.append((callback, when)),
        })()
        host = type("Host", (), {
            "reactor": reactor,
            "page": FEATHER.ScreenPage.CONTROL_MOVE,
            "_current_dialog": lambda self: None,
            "command_depth": 1,
            "busy_message": "HOMING...",
        })()
        feature = UI_TEST.UITestRun(host)
        feature.running = True
        feature.step_index = 4
        events = []
        schedules = []
        feature._event = events.append
        feature._schedule = schedules.append
        step = {"kind": "tap", "label": "move.homeall"}

        feature._after_tap(10.0, step, FEATHER.ScreenPage.CONTROL_MOVE)

        self.assertEqual(feature.step_index, 4)
        self.assertEqual(feature.step_runtime["operation_deadline"],
                         10.0 + UI_TEST.TAP_OPERATION_TIMEOUT)
        self.assertTrue(feature.step_runtime["expected_page_seen"])
        self.assertEqual(callbacks[0][1], 10.1)
        host.command_depth = 0
        host.busy_message = None
        # A long operation may legitimately advance from its progress page to
        # a result page before synthetic tap completion is acknowledged.
        host.page = FEATHER.ScreenPage.CALIBRATION_RESULT
        callbacks[0][0](10.1)
        self.assertEqual(feature.step_index, 5)
        self.assertEqual(events, ["PASS move.homeall"])
        self.assertEqual(schedules, [0.02])
        self.assertEqual(step, {"kind": "tap", "label": "move.homeall"})

    def test_motion_opens_step_mode_and_restores_previous_mode(self):
        host = mock.Mock()
        host.move_mode = "joystick"
        host._show_page.side_effect = lambda page: setattr(host, "page", page)
        scenarios = UI_TEST.UITestRun(host).scenarios
        scenarios._open_motion()

        self.assertEqual(host.move_mode, "step")
        self.assertEqual(host.page, FEATHER.ScreenPage.CONTROL_MOVE)
        host._stop_joystick.assert_called_once()

        scenarios.restore_synthetic_state()
        self.assertEqual(host.move_mode, "joystick")

    def test_motion_rehome_verifies_only_xy_and_unchanged_machine_z(self):
        status = {"homed_axes": "", "position": (110., 110., 220., 0.)}
        host = mock.Mock()
        host.toolhead.get_status.side_effect = lambda _: dict(status)
        host.renderer.shown_actions.return_value = {
            SCENARIOS.move_actions.HOME_XY.wire_id}
        scenarios = UI_TEST.UITestRun(host).scenarios

        self.assertTrue(scenarios._motion_motors_released())
        scenarios._save_motion_rehome_z()
        status.update(homed_axes="xy", position=(110., 110., 220., 0.))
        scenarios._verify_motion_rehome()
        for axes, z in (("xyz", 220.), ("x", 220.), ("xy", 219.)):
            with self.subTest(axes=axes, z=z):
                status.update(homed_axes=axes, position=(110., 110., z, 0.))
                with self.assertRaises(RuntimeError):
                    scenarios._verify_motion_rehome()

    def test_motion_return_clamps_homing_overshoot_to_ui_limits(self):
        position = [110.0, 109.1, 220.0]
        dispatched = []
        toolhead = type("Toolhead", (), {
            "get_status": lambda self, eventtime: {
                "position": tuple(position), "homed_axes": "xyz",
            },
        })()

        def dispatch(_host, action):
            dispatched.append(action)
            position[1] = 110.0

        host = type("Host", (), {
            "reactor": type("Reactor", (), {
                "monotonic": lambda self: 10.0,
            })(),
            "toolhead": toolhead,
            "gcode_move": type("GcodeMove", (), {
                "get_status": lambda self, eventtime: {
                    "gcode_position": tuple(position)},
            })(),
            "_feather_move_limits": lambda self, status: (
                (-110.0, 110.0), (-110.0, 110.0), (0.0, 220.0)),
            "_start_touch_action": dispatch,
            "renderer": type("Renderer", (), {
                "shown_actions": lambda self: {SCENARIOS.move_actions.Y_PLUS.wire_id},
            })(),
        })()
        feature = UI_TEST.UITestRun(host)
        feature.scenarios.motion_origin = (110.0, 110.099675, 220.0)

        feature.scenarios._motion_step("y", -1)

        self.assertEqual(
            dispatched, [SCENARIOS.move_actions.Y_PLUS.wire_id])
        self.assertEqual(feature.scenarios.motion_expected, 110.0)

    def test_motion_step_uses_gcode_position_with_active_mesh(self):
        machine = [110.0, 110.0, 220.0]
        gcode = [110.0, 110.0, 219.943137]
        dispatched = []
        host = type("Host", (), {
            "reactor": type("Reactor", (), {
                "monotonic": lambda self: 10.0,
            })(),
            "toolhead": type("Toolhead", (), {
                "get_status": lambda self, eventtime: {
                    "position": tuple(machine), "homed_axes": "xyz",
                },
            })(),
            "gcode_move": type("GcodeMove", (), {
                "get_status": lambda self, eventtime: {
                    "gcode_position": tuple(gcode)},
            })(),
            "_feather_move_limits": lambda self, status: (
                (-110.0, 110.0), (-110.0, 110.0), (0.0, 220.0)),
            "_start_touch_action": (
                lambda self, action: dispatched.append(action)),
            "renderer": type("Renderer", (), {
                "shown_actions": lambda self: {SCENARIOS.move_actions.Z_MINUS.wire_id},
            })(),
        })()
        feature = UI_TEST.UITestRun(host)

        feature.scenarios._motion_step("z", 1)

        # The bed mesh keeps the machine Z 0.056863 above the G-code Z, so
        # the outward jog and its completion must both stay in G-code space.
        self.assertEqual(
            dispatched, [SCENARIOS.move_actions.Z_MINUS.wire_id])
        self.assertEqual(feature.scenarios.motion_expected, 218.943137)
        self.assertFalse(feature.scenarios._motion_reached("z"))
        gcode[2] = 218.943137
        machine[2] = 219.0
        self.assertTrue(feature.scenarios._motion_reached("z"))

    def test_motion_step_waits_for_delayed_toolhead_update(self):
        position = [110.006, 109.0, 220.0]
        dispatched = []
        toolhead = type("Toolhead", (), {
            "get_status": lambda self, eventtime: {
                "position": tuple(position), "homed_axes": "xyz",
            },
        })()
        host = type("Host", (), {
            "reactor": type("Reactor", (), {
                "monotonic": lambda self: 10.0,
            })(),
            "toolhead": toolhead,
            "gcode_move": type("GcodeMove", (), {
                "get_status": lambda self, eventtime: {
                    "gcode_position": tuple(position)},
            })(),
            "_feather_move_limits": lambda self, status: (
                (-110.0, 110.0), (-110.0, 110.0), (0.0, 220.0)),
            "_start_touch_action": (
                lambda self, action: dispatched.append(action)),
            "renderer": type("Renderer", (), {
                "shown_actions": lambda self: {SCENARIOS.move_actions.X_MINUS.wire_id},
            })(),
        })()
        feature = UI_TEST.UITestRun(host)
        feature.scenarios.motion_origin = tuple(position)

        feature.scenarios._motion_step("x", 1)

        self.assertEqual(
            dispatched, [SCENARIOS.move_actions.X_MINUS.wire_id])
        self.assertFalse(feature.scenarios._motion_reached("x"))
        position[0] = feature.scenarios.motion_expected
        self.assertTrue(feature.scenarios._motion_reached("x"))
        labels = [step["label"] for step in feature.scenarios.build_steps("MOTION")]
        self.assertLess(labels.index("motion-x-forward-dispatch"),
                        labels.index("motion-x-forward-complete"))
        self.assertLess(labels.index("motion-x-forward-complete"),
                        labels.index("motion-x-forward"))

    def test_mesh_restore_is_noop_before_snapshot(self):
        feature = UI_TEST.UITestRun(object())

        feature.scenarios._restore_mesh_snapshot()

        self.assertIsNone(feature.scenarios._mesh_snapshot)

    def test_render_suite_is_nonphysical_and_waits_for_recovery(self):
        status = {"worker_state": "running", "typer_restarts": 2}
        restarts = []

        def restart(renderer):
            restarts.append(True)
            status["typer_restarts"] += 1
            return True

        renderer = type("Renderer", (), {
            "get_status": lambda self: dict(status),
            "restart": restart,
            "output_frozen": True,
            "shown_actions": lambda self: {"error.firmware_restart"},
        })()
        feature = UI_TEST.UITestRun(type("Host", (), {
            "renderer": renderer,
            "_show_terminal_error": lambda self, *args: None,
        })())
        built = feature.scenarios.build_steps("RENDER")
        steps = {step["label"]: step for step in built if step["kind"] != "capture"}

        self.assertEqual([step["label"] for step in built], [
            "baseline", "render-context-start", "render-pause-timer",
            "render-restart-signal", "render-recovered", "render-recovered",
            "render-frozen-error", "render-frozen-restart-signal", "render-frozen-recovered",
            "render-frozen-close", "render-frozen-closed", "render-resume-timer",
            "render-context-verify"])
        self.assertFalse(steps["render-recovered"]["predicate"]())
        steps["render-restart-signal"]["callback"]()
        self.assertTrue(steps["render-recovered"]["predicate"]())
        frozen = steps["render-frozen-recovered"]["predicate"]
        steps["render-frozen-error"]["callback"]()
        steps["render-frozen-restart-signal"]["callback"]()
        self.assertTrue(frozen())
        self.assertEqual(len(restarts), 2)
        renderer.output_frozen = False
        self.assertFalse(frozen())

    def test_capture_waits_for_presented_receipt_before_reading_frame(self):
        submissions = []

        class Renderer:
            def request_presented_receipt(self, token):
                submissions.append(token)
                return True

        reactor = type("Reactor", (), {"monotonic": lambda self: 10.0})()
        feature = UI_TEST.UITestRun(type("Host", (), {
            "renderer": Renderer(), "reactor": reactor,
        })())
        feature.running = True
        feature.step_index = 3
        feature._schedule = mock.Mock()
        feature._screen_metadata = lambda: {"page": "IDLE_HOME"}
        captures = []
        feature.worker = type("Worker", (), {
            "capture": lambda self, *args, **kwargs: captures.append(args),
            "log": lambda self, message: None,
        })()
        step = {"kind": "capture", "label": "presented"}

        feature._capture(step)

        self.assertEqual(captures, [])
        self.assertEqual(len(submissions), 1)
        token = feature.step_runtime["capture_receipt"]
        self.assertEqual(submissions, [token])
        receipt = type("Receipt", (), {
            "token": token, "success": True,
        })()
        feature.on_render_receipt(receipt, 10.0)
        feature._capture(step)

        self.assertEqual(len(captures), 1)
        self.assertNotIn(token, feature.capture_receipts)
        self.assertEqual(step, {"kind": "capture", "label": "presented"})

    def test_step_capture_reads_the_framebuffer_without_waiting_for_a_quiet_window(self):
        host = mock.Mock()
        host.page.name = "CONTROL_HEAT"
        host.reactor.monotonic = lambda: 10.0
        run = UI_TEST.UITestRun(host)
        run.running = True
        run._schedule = mock.Mock()
        run._screen_metadata = lambda: {"page": "CONTROL_HEAT"}
        run.worker = mock.Mock()
        step = {"kind": "capture", "label": "heat-cold"}

        run._capture(step)
        run.on_render_receipt(type("Receipt", (), {
            "token": run.step_runtime["capture_receipt"], "success": True})(), 10.0)
        run._capture(step)

        args, kwargs = run.worker.capture.call_args
        self.assertEqual(args[1], "heat-cold")
        self.assertIs(kwargs["settle"], False)

    def test_capture_receipt_can_queue_while_dialog_is_visible(self):
        from ui import Dialog, Rect, ScreenLayer, ScreenRoot, Text

        renderer = FEATHER.FeatherRenderer()
        capture = RenderCapture(renderer)
        root = ScreenRoot(renderer, Text("Background"),
                          Rect(0, 0, 800, 480), FEATHER.AppPage.SCREEN_ROOT)
        root.paint()
        root.open(ScreenLayer(Dialog("Foreground", (), (), modal=True)))
        capture.submitted.clear()
        reactor = type("Reactor", (), {"monotonic": lambda self: 10.0})()
        feature = UI_TEST.UITestRun(type("Host", (), {
            "renderer": renderer, "reactor": reactor,
        })())
        feature._schedule = mock.Mock()

        feature._capture({"kind": "capture", "label": "modal"})

        # A flush alone: the barrier draws nothing over the modal frame.
        batch, = capture.submitted
        self.assertEqual((tuple(batch.commands), batch.receipt, batch.receipt_phase),
                         ((), feature.step_runtime["capture_receipt"], "presented"))
        self.assertTrue(root.visible_layers)

    def test_screen_metadata_observes_live_telemetry(self):
        telemetry = []
        logs = []

        class Status:
            def __init__(self, values):
                self.values = values

            def get_status(self, eventtime):
                return dict(self.values)

        renderer = type("Renderer", (), {
            "generation": 7,
            "_buttons": {}, "_hitboxes": {}, "_toggles": {},
            "_frame_owner": None, "hitboxes": (),
            "_visible_input": lambda self, name: {},
            "get_status": lambda self: {
                "semantic_page_id": "home", "dropped_batches": 0,
            },
        })()
        host = type("Host", (), {
            "reactor": type("Reactor", (), {
                "monotonic": lambda self: 12.5,
            })(),
            "renderer": renderer,
            "_ensure_screen_root": lambda self: type("Root", (), {
                "_screen_tree": type("Tree", (), {"walk": lambda self: ()})()})(),
            "page": FEATHER.ScreenPage.IDLE_HOME,
            "extruder": Status({"temperature": 31.5, "target": 0.0}),
            "heater_bed": Status({"temperature": 29.0, "target": 0.0}),
            "toolhead": Status({"position": (1.0, 2.0, 3.0, 4.0)}),
        })()
        feature = UI_TEST.UITestRun(host)
        feature.phase = "baseline"
        feature.worker = type("Worker", (), {
            "log": lambda self, message: logs.append(message),
            "telemetry": lambda self, name, fields, values:
                telemetry.append((name, fields, values)),
        })()

        metadata = feature._screen_metadata()

        self.assertEqual(metadata["phase"], "baseline")
        self.assertEqual(metadata["semantic_page_id"], "home")
        self.assertEqual(metadata["position"], [1.0, 2.0, 3.0])
        self.assertEqual(metadata["temperatures"]["nozzle"], 31.5)
        self.assertEqual(metadata["temperatures"]["bed"], 29.0)
        self.assertEqual(
            [(name, fields) for name, fields, values in telemetry], [
                ("temperatures", (
                    "time", "nozzle", "nozzle_target", "bed", "bed_target")),
                ("positions", ("time", "x", "y", "z")),
            ])
        self.assertEqual(telemetry[1][2]["z"], 3.0)
        self.assertTrue(logs[0].startswith("TEMPERATURE "))
        self.assertEqual(logs[1], "POSITION [1.0, 2.0, 3.0]")

    def test_label_lookup_finds_buttons_of_a_page_the_frame_loop_draws(self):
        from ff5m_ui.heat import runtime as heat

        renderer = FEATHER.FeatherRenderer()
        RenderCapture(renderer)
        root = state_screen(renderer, heat.get_page(("PLA", "PETG", "ABS")), {}, title="Heat")
        host = type("Host", (), {"renderer": renderer, "_ensure_screen_root": lambda self: root})()
        scenarios = SCENARIOS.ScenarioCatalog(type("Run", (), {"host": host})())

        tapped = {label: scenarios._action_for_label(label) for label in ("PLA", "petg", "ABS", "STOP HEATING")}

        self.assertEqual(len(set(tapped.values())), 4)
        self.assertLessEqual(set(tapped.values()), renderer.shown_actions())
        with self.assertRaisesRegex(RuntimeError, "found 0"):
            scenarios._action_for_label("NYLON")
        with self.assertRaisesRegex(RuntimeError, "found 2"):
            scenarios._action_for_label("OFF")

    def test_full_suite_order_and_z_safety_sequence(self):
        renderer = type("Renderer", (), {
            "get_status": lambda self: {"typer_restarts": 0},
        })()
        feature = UI_TEST.UITestRun(type("Host", (), {
            "renderer": renderer,
        })())
        feature.material = "PLA"
        steps = feature.scenarios.build_steps("FULL")
        labels = [step["label"] for step in steps]

        first = dict((phase, next(index for index, label in enumerate(labels)
                                  if label.startswith(phase + "-")))
                     for phase in ("ui", "render", "motion", "heat", "screws",
                                   "mesh", "z"))
        self.assertEqual(list(first), [
            "ui", "render", "motion", "heat", "screws", "mesh", "z"])
        self.assertEqual(list(first.values()), sorted(first.values()))
        actions = [step.get("action") for step in steps]
        self.assertIn(SCENARIOS.move_actions.HOME_ALL.wire_id, actions)
        self.assertNotIn("move.homeall", actions)
        self.assertEqual(
            actions.count(UI_TEST.z_actions.FARTHER.wire_id), 10)
        self.assertEqual(
            actions.count(UI_TEST.z_actions.CLOSER.wire_id), 10)
        self.assertIn(UI_TEST.z_actions.DISCARD_CONFIRM.wire_id, actions)
        self.assertNotIn(UI_TEST.z_actions.SAVE.wire_id, actions)
        self.assertFalse(any(
            "pid" in step["label"].lower()
            for step in steps if step.get("phase") != "ui"))

    def test_periodic_capture_waits_for_every_probing_operation_state(self):
        class Toolhead:
            @staticmethod
            def check_busy(_eventtime):
                # Idle toolhead: lookahead empty and no queued move time, so
                # only the operation state can block the capture here.
                return 0.0, 1.0, True

        host = type("Host", (), {"reactor": None})()
        host.toolhead = Toolhead()
        state = {"current_state": None}
        host._operation_context_status = lambda _eventtime: state
        run = UI_TEST.UITestRun(host)

        blocked = {}
        for name in ("HOMING", "PROBING", "LEVELING", "CHECKING MESH",
                     "TARING", "checking mesh"):
            state["current_state"] = name
            blocked[name] = run._periodic_capture_block_reason(1.0)
        state["current_state"] = "PREPARING"
        idle_reason = run._periodic_capture_block_reason(1.0)

        # Every state that drives the toolhead against the bed must block a
        # framebuffer capture, including the two-word one the mesh validation
        # macro publishes and the load-cell TARING state.
        for name, reason in blocked.items():
            self.assertIsNotNone(reason, name)
        self.assertIsNone(idle_reason)

    def test_reactor_probe_records_delay_and_unregisters_its_timer(self):
        telemetry = []
        unregistered = []

        class Reactor:
            NEVER = 1.0e30

            @staticmethod
            def monotonic():
                return 10.0

            @staticmethod
            def register_timer(callback, when):
                return (callback, when)

            @staticmethod
            def unregister_timer(timer):
                unregistered.append(timer)

        run = UI_TEST.UITestRun(type("Host", (), {
            "reactor": Reactor(),
        })())
        run.running = True
        run.worker = type("Worker", (), {
            "telemetry": lambda self, name, fields, values:
                telemetry.append((name, fields, values)),
            "captures_queued": 7,
            "captures_started": 7,
            "captures_finished": 6,
        })()
        run._start_reactor_probe()
        wake = run._reactor_probe_tick(11.45)
        timer = run.reactor_probe_timer
        run._stop_reactor_probe()

        self.assertGreater(wake, 11.45)
        self.assertEqual(telemetry[0][0], "reactor")
        self.assertGreaterEqual(telemetry[0][2]["missed_deadlines"], 6)
        self.assertGreater(telemetry[0][2]["max_lag_ms"], 1000.0)
        self.assertEqual(telemetry[0][2]["max_lag_eventtime"], 11.45)
        self.assertEqual(telemetry[0][2]["max_interval_eventtime"], 11.45)
        self.assertEqual(telemetry[0][2]["phase"], "idle")
        self.assertIsNone(telemetry[0][2]["step"])
        # A late reactor sample has to distinguish a queued request from frame
        # work that actually started; artifact_timing.csv only gains its row
        # once a capture returns, so an interrupted one leaves no trace there.
        self.assertEqual(telemetry[0][2]["captures_queued"], 7)
        self.assertEqual(telemetry[0][2]["captures_started"], 7)
        self.assertEqual(telemetry[0][2]["captures_finished"], 6)
        self.assertIn("captures_queued", telemetry[0][1])
        self.assertIn("captures_started", telemetry[0][1])
        self.assertIn("captures_finished", telemetry[0][1])
        self.assertEqual(unregistered, [timer])

    def test_ui_file_browser_returns_home_before_reopening_menu(self):
        feature = UI_TEST.UITestRun(object())
        steps = feature.scenarios.build_steps("UI")
        labels = [step["label"] for step in steps]
        returned = labels.index("ui-file-return")

        self.assertEqual(
            (steps[returned + 1]["action"], steps[returned + 1]["page"]),
            ("nav.back", FEATHER.ScreenPage.IDLE_HOME))
        self.assertEqual(steps[returned + 2]["label"],
                         "ui-home-last-job-prepare")

    def test_ui_suite_taps_every_home_action_and_checks_destination(self):
        steps = UI_TEST.UITestRun(object()).scenarios.build_steps("UI")
        home_actions = set(
            action.wire_id for action in HOME_PAGE.PAGE.actions.values())
        home_steps = tuple(
            step for step in steps
            if step["kind"] == "tap"
            and step["label"].startswith("ui-home-")
            and not step["label"].endswith("-back"))

        self.assertEqual(
            set(step["action"] for step in home_steps), home_actions)
        self.assertTrue(all(step["page"] is not None for step in home_steps))
        for step in home_steps:
            if step["action"] == "nav.menu":
                self.assertEqual(step["page"], FEATHER.ScreenPage.MAIN_MENU)
                continue
            index = next(
                index for index, candidate in enumerate(steps)
                if candidate is step)
            if step["action"] == "nav.quick":
                from feather.quick.actions import QuickCommand, action
                self.assertEqual(steps[index + 1]["label"], "ui-quick-actions")
                self.assertEqual(
                    (steps[index + 2]["action"], steps[index + 2]["page"]),
                    (action(QuickCommand.CLOSE).wire_id, FEATHER.ScreenPage.IDLE_HOME))
                continue
            self.assertEqual(
                (steps[index + 1]["action"], steps[index + 1]["page"]),
                ("nav.back", FEATHER.ScreenPage.IDLE_HOME))

        destinations = dict(
            (step["action"], step["page"])
            for step in home_steps)
        self.assertEqual(destinations, {
            "nav.quick": FEATHER.ScreenDialog.QUICK_ACTIONS,
            "home.last_job": FEATHER.ScreenPage.FILE_CONFIRM,
            "nav.heat": FEATHER.ScreenPage.CONTROL_HEAT,
            "nav.network": FEATHER.ScreenPage.NETWORK_HOME,
            "nav.job": FEATHER.ScreenPage.FILE_BROWSER,
            "nav.filament": FEATHER.ScreenPage.FILAMENT_MATERIAL,
            "nav.move": FEATHER.ScreenPage.CONTROL_MOVE,
            "nav.menu": FEATHER.ScreenPage.MAIN_MENU,
        })

    def test_ui_last_job_uses_browser_entry_and_restores_host_state(self):
        with tempfile.TemporaryDirectory() as root:
            path = pathlib.Path(root) / "models" / "part.gcode"
            path.parent.mkdir()
            path.write_text("G28\n", encoding="utf-8")

            class Host:
                page = FEATHER.ScreenPage.FILE_BROWSER
                file_entries = [FileEntry("part.gcode", str(path))]
                renderer = type("Renderer", (), {
                    "shown_actions": lambda self: {"file.item0"},
                })()
                virtual_sdcard = type("VirtualSD", (), {
                    "sdcard_dirname": root,
                })()

                def _clear_dialogs(self):
                    pass

                def _show_page(self, page):
                    self.page = page

            host = Host()
            host.last_job_path = "previous.gcode"
            host.last_job_name = "previous.gcode"

            def tap(action):
                self.assertEqual(action, "file.item0")
                host.selected_file = host.file_entries[0]
                host.page = FEATHER.ScreenPage.FILE_CONFIRM

            run = type("Run", (), {"host": host})()
            run._tap = tap
            scenarios = SCENARIOS.ScenarioCatalog(run)

            scenarios._open_safe_file_confirm()
            scenarios._prepare_ui_last_job()

            self.assertEqual(host.page, FEATHER.ScreenPage.IDLE_HOME)
            self.assertEqual(host.last_job_path, "models/part.gcode")
            self.assertEqual(host.last_job_name, "part.gcode")

            scenarios.restore_synthetic_state()

            self.assertEqual(host.last_job_path, "previous.gcode")
            self.assertEqual(host.last_job_name, "previous.gcode")

    def test_file_browser_snapshots_render_cached_entries_without_scanning(self):
        from tests.test_feather_setup import SetupTest

        fixture = SetupTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        host = fixture.host
        host.page = FEATHER.ScreenPage.FILE_BROWSER
        host.file_worker = mock.Mock()
        host.file_entries = [FileEntry("part.gcode", "/data/part.gcode")]
        host.file_entry_cache = {"internal": host.file_entries}
        host.file_page = 3
        original_entries = host.file_entries
        original_storage = host.usb_storage
        cache = host.file_entry_cache
        scenario = SCENARIOS.ScenarioCatalog(UI_TEST.UITestRun(host))
        steps = {step["label"]: step["callback"] for step in scenario.build_steps("UI")
                 if step["kind"] == "call" and step["label"] in ("ui-files-empty", "ui-files-usb")}

        steps["ui-files-empty"]()
        frame = fixture.capture.latest
        self.assertTrue(frame.has_text("PRINT FILES"))
        self.assertTrue(frame.has_text("No G-code files"))
        steps["ui-files-usb"]()
        frame = fixture.capture.latest
        self.assertTrue(frame.has_text("USB FILES"))
        self.assertEqual(frame.button("file.item0").label, "USB_BENCHY.gcode")
        self.assertIn("CALIBRATION", frame.button("file.item1").label)
        self.assertIs(host.file_entry_cache, cache)
        self.assertIs(host.file_entries, original_entries)
        self.assertIs(host.usb_storage, original_storage)
        self.assertEqual((host.file_page, host.file_source), (3, "internal"))
        host.file_worker.submit.assert_not_called()

    def test_file_browser_visuals_render_list_and_previews_then_restore_view(self):
        rendered = []
        host = type("Host", (), {
            "file_view": "tiles",
            "file_page": 2,
            "_render_file_entries": lambda self: rendered.append(
                (self.file_view, self.file_page)),
        })()
        scenarios = SCENARIOS.ScenarioCatalog(
            type("Run", (), {"host": host})())

        scenarios._render_file_view("list")
        scenarios._render_file_view("tiles")
        scenarios.restore_synthetic_state()

        self.assertEqual(rendered, [("list", 0), ("tiles", 0)])
        self.assertEqual(host.file_view, "tiles")

    def test_ui_suite_capture_contract_matches_hybrid_coverage(self):
        feature = UI_TEST.UITestRun(object())

        captures = {
            step["label"] for step in feature.scenarios.build_steps("UI")
            if step["kind"] == "capture"
        }

        context_captures = set(
            label for _specification, _state, label
            in CONTEXT_FIXTURES.visual_context_cases())
        self.assertEqual(
            captures - context_captures, HYBRID.UI_SUITE_LABELS)
        self.assertEqual(
            {label for label in captures if label.startswith("ui-context-")}
            - {"ui-context-coverage-complete"},
            context_captures)
        self.assertIn("ui-update-short", captures)
        self.assertIn("ui-message-ok", captures)
        self.assertIn("ui-dialog-short", captures)
        self.assertIn("ui-dialog-five-lines", captures)
        self.assertIn("ui-dialog-long-action", captures)
        self.assertIn("ui-action-prompt-footer", captures)
        self.assertIn("ui-update-long", captures)
        self.assertIn("ui-update-progress", captures)
        self.assertIn("ui-update-restart", captures)
        self.assertEqual(
            {"ui-extruder-" + phase for phase in (
                "intro", "material", "cold-pull", "cut", "cooling",
                "remove", "load", "mark-first", "mark-second",
                "measure-ready", "input", "warning", "result",
                "exit-warning", "saved")},
            {label for label in captures if label.startswith("ui-extruder-")})

    def test_dialog_capture_rejects_menu_input_even_if_the_button_was_drawn(self):
        run = UI_TEST.UITestRun(mock.Mock())
        run.reactor.monotonic.return_value = 10.0
        run.running = True
        run._schedule = mock.Mock()
        run.worker = mock.Mock()
        step = next(step for step in run.scenarios.build_steps("UI")
                    if step["kind"] == "capture" and step["label"] == "ui-dialog-five-lines")
        run._screen_metadata = lambda: {
            "buttons": {"message.ok": {"label": "CONTINUE"}},
            "hitboxes": [{"action": "global.wake"}, {"action": "nav.control"}],
        }

        run._capture(step)
        run.on_render_receipt(mock.Mock(token=run.step_runtime["capture_receipt"], success=True), 10.0)
        with self.assertRaisesRegex(RuntimeError, "message.ok"):
            run._capture(step)
        run.worker.capture.assert_not_called()

    def test_dialog_snapshots_replace_the_previous_message_and_survive_redraw(self):
        from tests.test_feather_screen_loop import home_controller

        host = home_controller()
        host.print_state = FEATHER.PrintState.IDLE
        capture = RenderCapture(host.renderer)
        scenarios = UI_TEST.UITestRun(host).scenarios

        scenarios._render_single_action_message()
        self.assertTrue(capture.latest.has_text(
            "Moonraker returned an error. Check the printer connection."))

        scenarios._render_dialog_variant("short")

        self.assertTrue(capture.latest.has_text("SHORT MESSAGE"))
        self.assertFalse(capture.latest.has_text(
            "Moonraker returned an error. Check the printer connection."))

        scenarios._render_dialog_variant("five-lines")
        host._show_page(FEATHER.ScreenPage.MAIN_MENU)
        self.assertTrue(capture.latest.has_text("MAIN MENU"))
        self.assertTrue(capture.latest.has_text("FIVE LINE MESSAGE"))
        self.assertTrue(capture.latest.has_text("FIFTH LINE MUST STAY ABOVE THE BUTTON."))
        self.assertEqual(capture.latest.button("message.ok").label, "CONTINUE")
        self.assertEqual({r[0] for r in scenarios.shown_regions()}, {"global.wake", "message.ok"})

        scenarios._render_dialog_variant("paged-second")

        self.assertTrue(capture.latest.has_text("MESSAGE LINE 9."))
        self.assertFalse(capture.latest.has_text("FIVE LINE MESSAGE"))

        scenarios._render_dialog_variant("nine-lines-second")
        self.assertTrue(capture.latest.has_text("LINE 9 REMAINS VISIBLE."))
        self.assertIn(dialog_ui.PREVIOUS_PAGE.wire_id, {r[0] for r in scenarios.shown_regions()})

        scenarios._render_print_result_snapshot("finished")
        self.assertTrue(capture.latest.has_text("PRINT FINISHED"))
        self.assertFalse(capture.latest.has_text("NINE LINE MESSAGE"))

    def test_print_result_and_long_error_snapshots_render_native_dialogs(self):
        host = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        host.renderer = FEATHER.FeatherRenderer()
        host.page = FEATHER.ScreenPage.NETWORK_PROGRESS
        host._paint_page = lambda: host.renderer.send(host.renderer.begin_page("Network"))
        host._run_script = mock.Mock(side_effect=AssertionError("visual fixture executed G-code"))
        capture = RenderCapture(host.renderer)
        scenarios = SCENARIOS.ScenarioCatalog(type("Run", (), {"host": host})())

        for kind, title in (("finished", "PRINT FINISHED"), ("cancelled", "PRINT CANCELLED"),
                            ("cancelled-reason", "PRINT CANCELLED"), ("failed", "PRINT FAILED"),
                            ("explicit-two-line-title", "EXPLICIT TITLE BREAK"),
                            ("explicit-three-line-title", "EXPLICIT TITLE BREAK")):
            with self.subTest(kind=kind):
                scenarios._render_print_result_snapshot(kind)
                self.assertTrue(capture.latest.has_text(title))
                self.assertEqual(set(capture.latest.buttons), {"message.ok"})
                if kind == "cancelled-reason":
                    self.assertTrue(capture.latest.has_text("Reason: FILAMENT RUNOUT"))
                if kind.startswith("explicit-"):
                    self.assertTrue(capture.latest.has_text("SECOND HEADING LINE"))
                    if kind == "explicit-three-line-title":
                        self.assertTrue(capture.latest.has_text("THIRD HEADING LINE"))

        scenarios._render_error_snapshot("remote-shutdown")
        self.assertTrue(capture.latest.has_text("REMOTE SHUTDOWN"))
        self.assertIn("error.firmware_restart", capture.latest.buttons)
        scenarios._render_error_snapshot("timer-too-close-long")
        self.assertTrue(any("Timer too close" in text.value for text in capture.latest.texts))
        self.assertIn("error.firmware_restart", capture.latest.buttons)
        host._run_script.assert_not_called()

    def test_prompt_snapshots_render_status_and_operation_progress(self):
        from tests.test_feather_screen import Reactor

        host = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        host.renderer = FEATHER.FeatherRenderer()
        host.print_state = FEATHER.PrintState.IDLE
        host.page = FEATHER.ScreenPage.IDLE_HOME
        host.reactor = Reactor()
        host._paint_page = lambda: host.renderer.send(host.renderer.begin_page("Home"))
        host.extruder = type("Extruder", (), {
            "heater": None,
            "get_status": lambda self, eventtime: {"temperature": 25.0, "target": 0.0},
        })()
        capture = RenderCapture(host.renderer)
        scenarios = SCENARIOS.ScenarioCatalog(type("Run", (), {"host": host})())

        scenarios._render_action_prompt_footer()
        self.assertTrue(capture.latest.has_text("Action completed."))
        self.assertEqual({button.label for button in capture.latest.buttons.values()}, {"OK"})

        scenarios._render_operation_cold_pull_snapshot({
            "context_path": ("Cold pull",), "context_types": ("cold_pull",),
            "current_state": "HEATING NOZZLE", "cancel_available": True,
            "cancel_pending": False}, "HEATING NOZZLE")
        self.assertTrue(capture.latest.has_text("HEATING NOZZLE"))
        self.assertTrue(capture.latest.has_text("NOZZLE 130 / 250 C"))
        self.assertEqual(set(capture.latest.buttons), {"coldpull.cancel"})

    def test_update_restart_snapshot_fits_loader_message(self):
        host = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        host.renderer = FEATHER.FeatherRenderer()
        host.update_notification = type("Notification", (), {"installing": False})()
        capture = RenderCapture(host.renderer)

        def show_page(page):
            host.page = page
            state_screen(host.renderer, state_ui.loader_page(),
                         state_ui.loader_values(host.busy_message, host.busy_phase), state_ui.LOADER_TITLE)

        host._show_page = show_page
        scenarios = SCENARIOS.ScenarioCatalog(
            type("Run", (), {"host": host})())

        scenarios._render_update_restart_snapshot()

        message = next(text for text in capture.latest.texts
                       if "RESTART MANUALLY" in text.value)
        self.assertEqual(message.font, "JetBrainsMono Bold 16pt")
        self.assertTrue(message.wrap)
        self.assertLessEqual(get_font_metrics().text_height(
            message.value, message.font, message.max_width, wrap=True),
            message.max_height)

    def test_operation_context_visuals_cover_registered_contract_and_states(self):
        specifications = CONTEXT_FIXTURES.VISUAL_CONTEXTS
        described = [item["type"] for item in specifications]

        self.assertEqual(set(described), set(CONTEXT_FIXTURES.CONTEXT_TYPES))
        labels = [label for specification, state, label in CONTEXT_FIXTURES.visual_context_cases()]
        self.assertEqual(len(labels), len(set(labels)))
        for item in specifications:
            self.assertEqual(item["path"][-1], item["type"])
            self.assertEqual(len(item["states"]), len(set(item["states"])))
            self.assertIn(None, item["states"])
            self.assertIn(
                item["surface"],
                ("printing", "paused", "calibration", "filament",
                 "cold_pull"))
            for type_id in item["path"]:
                self.assertIn(type_id, CONTEXT_FIXTURES.CONTEXT_TYPES)

    def test_operation_context_visual_validation_uses_runtime_registry(self):
        manager = load_repository_context_registry(FakePrinter())
        host = type("Host", (), {
            "operation_context": manager,
        })()
        scenarios = SCENARIOS.ScenarioCatalog(
            type("Run", (), {"host": host})())

        scenarios._validate_operation_context_visuals()
        del manager.context_types["bed_screws"]
        with self.assertRaisesRegex(
                RuntimeError, "without visual coverage"):
            scenarios._validate_operation_context_visuals()

    def test_operation_context_snapshot_preserves_path_and_cancel_domain(self):
        specification = next(
            item for item in CONTEXT_FIXTURES.VISUAL_CONTEXTS
            if item["type"] == "nozzle_clean")

        status = SCENARIOS.ScenarioCatalog._operation_context_snapshot(
            specification, "CLEANING")

        self.assertEqual(status["context_types"], (
            "auto_bed_level", "bed_level", "nozzle_clean"))
        self.assertEqual(status["context_path"], (
            "Bed Level", "Bed Mesh", "Nozzle Cleaning"))
        self.assertEqual(status["current_state"], "CLEANING")
        self.assertTrue(status["cancel_available"])
        self.assertEqual(status["cancel_target_type"], "auto_bed_level")

    def test_repeat_file_confirmation_snapshots_cover_both_option_states(self):
        rendered = []
        shown = []
        host = type("Host", (), {
            "page": FEATHER.ScreenPage.FILE_CONFIRM,
            "selected_file": FileEntry(
                "part.gcode", "/data/part.gcode"),
            "_render_file_confirm": lambda self: rendered.append((
                self.file_confirm_repeat,
                self.file_confirm_rebuild_mesh,
                self.file_confirm_auto_mesh)),
            "_clear_dialogs": lambda self: setattr(self, "dialogs", []),
            "_show_page": lambda self, page: shown.append(page),
        })()
        run = type("Run", (), {"host": host})()
        scenarios = SCENARIOS.ScenarioCatalog(run)

        scenarios._render_repeat_file_confirm(False)
        scenarios._render_repeat_file_confirm(True)
        scenarios._return_from_file_confirm()

        self.assertEqual(rendered, [
            (True, False, False),
            (True, True, True),
        ])
        self.assertFalse(host.file_confirm_repeat)
        self.assertFalse(host.file_confirm_rebuild_mesh)
        self.assertFalse(host.file_confirm_auto_mesh)
        self.assertEqual(shown, [FEATHER.ScreenPage.FILE_BROWSER])

    def test_every_ui_capture_has_a_visual_review_expectation(self):
        expectations = json.loads(
            (ROOT / "tests" / "visual_checks" / "expectations.json")
            .read_text(encoding="utf-8"))["cases"]

        missing = sorted(
            label for label in HYBRID.UI_SUITE_LABELS
            if "printer:" + label not in expectations)

        self.assertEqual(missing, [])

    def test_setup_capture_steps_render_without_changing_saved_setup_or_running_commands(self):
        from tests.test_feather_setup import SetupTest

        fixture = SetupTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        host, setup = fixture.host, fixture.feature
        setup.progress.write(intro="done", skipped=True, draft={"tune_config": 0})
        before = pathlib.Path(setup.progress.filename).read_bytes()
        variables = fixture.manager.variables.copy()
        scenario = SCENARIOS.ScenarioCatalog(UI_TEST.UITestRun(host))
        steps = [step for step in scenario.build_steps("UI")
                 if step["kind"] == "call" and step["label"].startswith("ui-setup-")]
        frames = {}
        for step in steps:
            with self.subTest(case=step["label"]):
                count = len(fixture.capture.frames)
                step["callback"]()
                self.assertGreater(len(fixture.capture.frames), count)
                frames[step["label"]] = fixture.capture.latest

        self.assertTrue(frames["ui-setup-welcome"].has_text("Get ready for your first print"))
        self.assertIn("ui-setup-network-connected", frames)
        self.assertIn("ui-setup-network-offline", frames)
        self.assertEqual(frames["ui-setup-theme"].button("mod.apply").label, "CONTINUE")
        self.assertTrue(frames["ui-setup-calibration-required"].has_text("REQUIRED"))
        self.assertTrue(frames["ui-setup-calibration-done"].has_text("DONE"))
        self.assertEqual(pathlib.Path(setup.progress.filename).read_bytes(), before)
        self.assertEqual(fixture.manager.variables, variables)
        self.assertTrue(setup.progress.data["skipped"])
        self.assertEqual(host.page, FEATHER.ScreenPage.SETTINGS)
        self.assertEqual(fixture.events, [])

    def test_synthetic_ui_inputs_restore_absent_and_existing_fields(self):
        target = type("Target", (), {"existing": "before"})()

        with self.assertRaisesRegex(RuntimeError, "render failed"):
            with SCENARIOS._temporary_attributes(target, {
                    "existing": "during", "temporary": 42}):
                self.assertEqual(target.existing, "during")
                self.assertEqual(target.temporary, 42)
                raise RuntimeError("render failed")

        self.assertEqual(target.existing, "before")
        self.assertNotIn("existing", vars(target))
        self.assertFalse(hasattr(target, "temporary"))

    def test_update_dialog_snapshots_render_without_starting_an_update(self):
        notification = type("Notification", (), {
            "installed_version": "installed-before",
            "available_version": "available-before",
            "changes": ("before",),
            "change_page": 0,
        })()
        host = type("Host", (), {"update_notification": notification})()
        feature = UI_TEST.UITestRun(host)
        rendered = []
        feature.scenarios._show = lambda page: rendered.append((
            page, notification.installed_version,
            notification.available_version, notification.changes,
            notification.change_page))

        feature.scenarios._render_update_snapshot(long=False)
        feature.scenarios._render_update_snapshot(long=True)

        self.assertEqual(
            [item[0] for item in rendered],
            [FEATHER.ScreenPage.UPDATE_NOTIFICATION] * 2)
        self.assertEqual(len(rendered[0][3]), 1)
        self.assertGreater(len(rendered[1][3]), 6)
        self.assertEqual(rendered[1][4], 1)
        self.assertEqual(notification.installed_version, "installed-before")
        self.assertEqual(notification.available_version, "available-before")
        self.assertEqual(notification.changes, ("before",))
        self.assertEqual(notification.change_page, 0)

    def test_update_recovery_snapshot_restores_state_after_render_failure(self):
        notification = type("Notification", (), {})()
        notification.changes = ("original",)
        notification.change_page = 0
        original = vars(notification).copy()
        host = type("Host", (), {"update_notification": notification})()
        scenarios = SCENARIOS.ScenarioCatalog(type("Run", (), {"host": host})())

        def render(page):
            self.assertEqual(page, FEATHER.ScreenPage.UPDATE_NOTIFICATION)
            self.assertEqual(notification.changes, ())
            self.assertEqual(notification.change_page, 1)
            self.assertGreater(len(notification.recovery_files), 6)

        scenarios._show = render
        scenarios._render_update_recovery_snapshot()
        self.assertEqual(vars(notification), original)

        def fail(page):
            render(page)
            raise RuntimeError("frame rejected")

        scenarios._show = fail
        with self.assertRaisesRegex(RuntimeError, "frame rejected"):
            scenarios._render_update_recovery_snapshot()
        self.assertEqual(vars(notification), original)

    def test_ui_timer_pause_suppresses_and_restores_real_update_dialog(self):
        class Notification:
            def maybe_present(self):
                return True

        notification = Notification()
        host = type("Host", (), {
            "timer": None,
            "update_notification": notification,
        })()
        feature = UI_TEST.UITestRun(host)

        feature.scenarios._pause_ui_timer()
        self.assertFalse(notification.maybe_present())

        feature.scenarios.restore_synthetic_state()
        self.assertTrue(notification.maybe_present())
        self.assertNotIn("maybe_present", vars(notification))

    def test_all_extruder_snapshots_use_disposable_sessions(self):
        original_session = object()
        extruder = type("ExtruderFeature", (), {
            "extruder_calibration": original_session,
            "_open_extruder_measurement_input": lambda self: dialogs.append(self.extruder_calibration),
        })()
        dialogs = []
        manager = type("Manager", (), {
            "get": lambda self, name: extruder,
        })()
        host = type("Host", (), {
            "feature_manager": manager,
            "cold_pull_materials": ("PLA",),
            "_operation_context_status": lambda self, eventtime=None: {},
        })()
        feature = UI_TEST.UITestRun(host)
        rendered = []
        feature.scenarios._show = lambda page: rendered.append((
            page, extruder.extruder_calibration.phase,
            extruder.extruder_calibration.active))
        phases = (
            "intro", "material", "cold_pull", "cut", "cooling",
            "remove", "load", "mark_first", "mark_second",
            "measure_ready", "input", "warning", "result",
            "exit_warning", "saved",
        )

        for phase in phases:
            feature.scenarios._render_extruder_phase(phase)

        self.assertEqual([item[1] for item in rendered],
                         ["measure_ready" if phase == "input" else phase for phase in phases])
        self.assertTrue(all(item[0] == FEATHER.ScreenPage.EXTRUDER_CALIBRATION
                            and item[2] for item in rendered))
        self.assertIs(extruder.extruder_calibration, original_session)
        self.assertEqual(len(dialogs), 1)
        self.assertEqual(dialogs[0].input_text, "98.750")

    def test_component_suite_discovers_declarative_pages_without_hardware(self):
        feature = UI_TEST.UITestRun(object())

        steps = feature.scenarios.build_steps("COMPONENT")
        labels = [step["label"] for step in steps]
        captures = [
            label for step, label in zip(steps, labels)
            if step["kind"] == "capture"]

        self.assertEqual(labels[0], "baseline")
        self.assertEqual(labels[1], "component-context-start")
        self.assertEqual(labels[2], "component-pause-timer")
        self.assertEqual(labels[-2], "component-resume-timer")
        self.assertEqual(labels[-1], "component-context-verify")
        self.assertEqual(
            len(captures), len(feature.scenarios._component_pages()) + 1)
        self.assertEqual(len(set(captures)), len(captures))
        self.assertIn("component-default-home", captures)
        self.assertIn(
            "component-default-calibration-screws-result", captures)
        self.assertIn("component-default-printing", captures)
        self.assertIn("component-default-render-benchmark", captures)
        self.assertTrue(all(
            label == "baseline" or label.startswith("component-default-")
            for label in captures))

    def test_component_preview_renders_case_state_and_restores_defaults(self):
        from tests.test_feather_screen_loop import home_controller
        from ff5m_ui.z_offset.safe_briefing.page import SafeBriefingState

        host = home_controller()
        capture = RenderCapture(host.renderer)
        host.feature_manager = FEATHER.LazyFeatureManager(host, FEATHER.FEATURE_SPECS)
        host._render_screen()
        feature = host.feature_manager.get("ui_test")
        feature.current_run = run = UI_TEST.UITestRun(host)
        page = next(page for page in run.scenarios._component_pages()
                    if page.page_id.endswith(".SAFE_Z_BRIEFING"))

        with self.assertNoLogs(level="WARNING"):
            before = len(capture.frames)
            run.scenarios._render_component_case({"page": page, "state": {SafeBriefingState.CURRENT: 12.5}})
            self.assertEqual(host.page, FEATHER.ScreenPage.UI_TEST_PREVIEW)
            self.assertTrue(any(frame.has_text("SAVED SAFE Z: 12.5 MM") for frame in capture.frames[before:]))

            before = len(capture.frames)
            run.scenarios._render_component_default(page)
            self.assertTrue(any(frame.has_text("SAVED SAFE Z: 10.0 MM") for frame in capture.frames[before:]))
            self.assertFalse(any(frame.has_text("SAVED SAFE Z: 12.5 MM") for frame in capture.frames[before:]))

    def test_component_cases_accept_only_known_mutable_typed_state(self):
        feature = UI_TEST.UITestRun(object())
        payload = [{
            "id": "move-fine",
            "page": "ui.pages.keys.AppPage.MOVE_STEP",
            "state": {
                "ui.pages.move.state.MoveState.JOG_STEP": 0.1,
            },
        }]
        encoded = SCENARIOS.base64.urlsafe_b64encode(
            json.dumps(payload).encode("utf-8")).decode("ascii")

        cases = feature.scenarios._decode_component_cases(encoded)

        self.assertEqual(len(cases), 1)
        self.assertEqual(cases[0]["id"], "move-fine")
        self.assertEqual(
            [str(key) for key in cases[0]["state"]],
            ["ui.pages.move.state.MoveState.JOG_STEP"])

        payload[0]["state"] = {
            "ui.pages.move.state.MoveState.CURSOR": [10, 20],
        }
        encoded = SCENARIOS.base64.urlsafe_b64encode(
            json.dumps(payload).encode("utf-8")).decode("ascii")
        with self.assertRaisesRegex(ValueError, "bounded declared state"):
            feature.scenarios._decode_component_cases(encoded)

        payload[0].update({
            "page": "ui.pages.keys.AppPage.Z_OFFSET_PAPER",
            "state": {
                "ui.pages.z_offset.paper.state.PaperState.PROBING": True,
            },
        })
        encoded = SCENARIOS.base64.urlsafe_b64encode(
            json.dumps(payload).encode("utf-8")).decode("ascii")
        readonly = feature.scenarios._decode_component_cases(encoded)
        self.assertEqual(
            [str(key) for key in readonly[0]["state"]],
            ["ui.pages.z_offset.paper.state.PaperState.PROBING"])

    def test_printer_and_host_use_the_same_ui_fingerprint_contract(self):
        self.assertEqual(
            UI_TEST.UITestRun._ui_fingerprint(),
            HYBRID.ui_fingerprint(ROOT))

    def test_indexed_asset_changes_invalidate_both_ui_fingerprints(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            plugins = root / ".py/klipper/plugins"
            for package in HYBRID.FINGERPRINT.UI_FINGERPRINT_PACKAGES:
                (plugins / package).mkdir(parents=True)
            resource = plugins / "ff5m_ui/icon.fxi1"
            with mock.patch.object(UI_TEST, "__file__", str(plugins / "feather_ui_test/runner.py")):
                before = HYBRID.ui_fingerprint(root)
                resource.write_bytes(b"first image")
                added = HYBRID.ui_fingerprint(root)
                self.assertNotEqual(before, added)
                self.assertEqual(UI_TEST.UITestRun._ui_fingerprint(), added)
                resource.write_bytes(b"changed image")
                changed = HYBRID.ui_fingerprint(root)
                self.assertNotEqual(added, changed)
                self.assertEqual(UI_TEST.UITestRun._ui_fingerprint(), changed)

    def test_preview_metadata_changes_invalidate_both_ui_fingerprints(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            plugins = root / ".py/klipper/plugins"
            for package in HYBRID.FINGERPRINT.UI_FINGERPRINT_PACKAGES:
                (plugins / package).mkdir(parents=True)
            reader = plugins / "feather/gcode_info.py"
            reader.parent.mkdir(exist_ok=True)
            with mock.patch.object(UI_TEST, "__file__", str(plugins / "feather_ui_test/runner.py")):
                before = HYBRID.ui_fingerprint(root)
                reader.write_text("metadata version A\n")
                added = HYBRID.ui_fingerprint(root)
                self.assertNotEqual(before, added)
                self.assertEqual(UI_TEST.UITestRun._ui_fingerprint(), added)
                reader.write_text("metadata version B\n")
                changed = HYBRID.ui_fingerprint(root)
                self.assertNotEqual(added, changed)
                self.assertEqual(UI_TEST.UITestRun._ui_fingerprint(), changed)

    def test_ui_filament_back_preserves_target_before_leaving_materials(self):
        feature = UI_TEST.UITestRun(object())
        steps = feature.scenarios.build_steps("UI")
        labels = [step["label"] for step in steps]
        action_capture = next(
            index for index, step in enumerate(steps)
            if step["label"] == "ui-filament-action"
            and step["kind"] == "capture")

        self.assertEqual(labels[action_capture + 1], "ui-filament-cooling")
        self.assertEqual(labels[action_capture + 2], "ui-filament-cooling")
        self.assertEqual(labels[action_capture + 3], "ui-filament-target")
        self.assertEqual(
            (steps[action_capture + 4]["action"],
             steps[action_capture + 4]["page"]),
            ("nav.back", FEATHER.ScreenPage.FILAMENT_MATERIAL))
        self.assertEqual(
            labels[action_capture + 5], "ui-filament-target-preserved")
        self.assertEqual(labels[action_capture + 6],
                         "ui-filament-back-materials")

    def test_safe_filament_snapshot_supports_real_extruder_shape(self):
        class Extruder:
            heater = object()

            def get_status(self, eventtime):
                return {"temperature": 31.0, "target": 0.0}

        original = Extruder()
        seen = []
        host = type("Host", (), {})()
        host.heating_materials = ("PETG",)
        host.filament_material = None
        host.extruder = original
        host.page = FEATHER.ScreenPage.FILAMENT_MATERIAL
        host.reactor = type("Reactor", (), {
            "monotonic": lambda self: 1.0,
        })()

        def show(page):
            snapshot = host.extruder.get_status(0.0)
            seen.append((snapshot, host.extruder.min_extrude_temp))
            host.page = page

        class FilamentFeature:
            def update_view(self, eventtime):
                snapshot = host.extruder.get_status(eventtime)
                seen.append((snapshot, host.extruder.min_extrude_temp))

        filament = FilamentFeature()
        host.feature_manager = type("FeatureManager", (), {
            "get": lambda self, name: filament,
        })()
        host._clear_dialogs = lambda: setattr(host, "dialogs", [])
        host._show_page = show
        feature = UI_TEST.UITestRun(host)
        feature.material = "PETG"

        feature.scenarios._render_safe_filament_action()
        feature.scenarios._render_safe_filament_cooling()

        self.assertIs(host.extruder, original)
        self.assertEqual(host.filament_material, "PETG")
        self.assertEqual(seen, [
            ({"temperature": 130.4, "target": 250.0}, 170.0),
            ({"temperature": 260.4, "target": 250.0}, 170.0),
        ])

    def test_context_material_visuals_select_pages_and_restore_inputs(self):
        class Extruder:
            heater = object()

            def get_status(self, _eventtime):
                return {"temperature": 31.0, "target": 0.0}

        original = Extruder()
        host = type("Host", (), {})()
        host.heating_materials = ("PETG",)
        host.filament_material = "before"
        host.extruder = original
        feature = UI_TEST.UITestRun(host)
        feature.material = "PETG"
        seen = []

        def show(page, content=None):
            operation = host._operation_context_status()
            seen.append((
                page, operation["current_state"],
                host.extruder.get_status(0.0),
                (content or {}).get("title"),
            ))

        feature.scenarios._show = show
        filament = next(
            item for item in CONTEXT_FIXTURES.VISUAL_CONTEXTS
            if item["type"] == "filament")
        cold_pull = next(
            item for item in CONTEXT_FIXTURES.VISUAL_CONTEXTS
            if item["type"] == "cold_pull")

        feature.scenarios._render_operation_filament(
            feature.scenarios._operation_context_snapshot(
                filament, "SELECTING MATERIAL"),
            "SELECTING MATERIAL")
        feature.scenarios._render_operation_filament(
            feature.scenarios._operation_context_snapshot(
                filament, "HEATING NOZZLE"),
            "HEATING NOZZLE")
        feature.scenarios._render_operation_cold_pull_snapshot(
            feature.scenarios._operation_context_snapshot(
                cold_pull, "PULLING"),
            "PULLING")

        self.assertEqual(
            [item[0] for item in seen], [
                FEATHER.ScreenPage.FILAMENT_MATERIAL,
                FEATHER.ScreenPage.FILAMENT_ACTION,
                FEATHER.ScreenDialog.ACTION_PROMPT,
            ])
        self.assertEqual(seen[1][2], {
            "temperature": 130.0, "target": 250.0})
        self.assertEqual(seen[2][3], "Cold Pull")
        self.assertIs(host.extruder, original)
        self.assertEqual(host.filament_material, "before")
        self.assertFalse(hasattr(host, "action_prompt"))
        self.assertFalse(hasattr(host, "_operation_context_status"))

    def test_hardware_calibration_open_resets_ui_catalog_page(self):
        calibration = type("Calibration", (), {"calibration_page": 2})()
        manager = type("Manager", (), {
            "get": lambda self, name: calibration,
        })()
        host = type("Host", (), {
            "feature_manager": manager,
            "page": FEATHER.ScreenPage.IDLE_HOME,
            "_clear_dialogs": lambda self: setattr(self, "dialogs", []),
            "_show_page": lambda self, page: setattr(self, "page", page),
        })()
        feature = UI_TEST.UITestRun(host)

        feature.scenarios._open_calibration_home()

        self.assertEqual(calibration.calibration_page, 0)
        self.assertEqual(host.page, FEATHER.ScreenPage.CALIBRATION_HOME)

    def test_test_mode_blocks_only_persistent_actions(self):
        feature = UI_TEST.UITestRun(object())
        self.assertFalse(feature.blocks_action("z.save"))
        feature.running = True
        self.assertTrue(feature.input_blocked)
        self.assertTrue(feature.blocks_action("z.save"))
        self.assertTrue(feature.blocks_action(
            UI_TEST.z_actions.SAVE.wire_id))
        self.assertTrue(feature.blocks_action(
            UI_TEST.z_actions.SAFE_SAVE.wire_id))
        self.assertTrue(feature.blocks_action("cal.mesh.save"))
        self.assertFalse(feature.blocks_action("z.farther"))
        feature.finalizing = True
        self.assertFalse(feature.input_blocked)
        self.assertFalse(feature.theme_update_blocked)
        self.assertFalse(feature.blocks_action("cal.mesh.save"))

    def test_controller_drops_persistent_action_while_runner_is_active(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.print_state = FEATHER.PrintState.IDLE
        controller.command_depth = 0
        controller.busy_message = None
        controller.feature_manager = LazyFeatureManager(
            controller, FEATHER.FEATURE_SPECS)
        feature = controller.feature_manager.get("ui_test")
        run = UI_TEST.UITestRun(controller)
        run.running = True
        feature.current_run = run

        # Returning before page routing is the contract: no save handler or
        # additional controller fixture is needed for this safety check.
        controller._dispatch_action("cal.mesh.save")

    def test_test_action_dispatches_immediately_and_reports_failure(self):
        class FailingOwner:
            name = "failing"

            def allows_action(self, page, action):
                return True

            def handle_action(self, page, action):
                raise RuntimeError("synthetic command failed")

            def page_content(self, page):
                return None

        callbacks = []
        feature = UI_TEST.UITestRun(None)
        owner = FailingOwner()

        class Manager:
            input_blocked = True

            def owner_name(self, page):
                return owner.name

            def get_for_page(self, page):
                return owner

            def resolve_semantic_action(self, page, action):
                return owner, None

            def handle_immediate_action(self, page, action):
                return False

        feedback = []
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.print_state = FEATHER.PrintState.IDLE
        controller.command_depth = 0
        controller.busy_message = None
        controller.page = FEATHER.ScreenPage.IDLE_HOME
        controller.previous_page = FEATHER.ScreenPage.IDLE_HOME
        controller.last_action_time = -1.0
        controller.pending_action = None
        controller.reactor = type("Reactor", (), {
            "monotonic": lambda self: 1.0,
            "register_callback": lambda self, callback, waketime=None:
            callbacks.append(callback),
        })()
        controller.renderer = FEATHER.FeatherRenderer()
        controller.renderer.send(controller.renderer.begin_page("Synthetic")
                                 + controller.renderer.button("synthetic.action", 50, 50, 100, 40, "RUN"))
        controller.renderer.flash_button = lambda action: feedback.append(("down", action)) or True
        controller.renderer.restore_button = lambda action: feedback.append(("up", action)) or True
        controller._paint_page = lambda: None
        controller.feature_manager = Manager()
        messages = []

        def show_message(message, page):
            messages.append((message, page))
            return FEATHER.FeatherScreen._show_message(controller, message, page)

        controller._show_message = show_message
        feature.host = controller
        feature.running = True
        completed = []
        feature._complete = lambda outcome, reason: completed.append(
            (outcome, reason))

        controller._handle_touch_action("synthetic.action")
        self.assertEqual(feedback, [])

        feature._tap("synthetic.action")
        self.assertEqual(feedback, [])
        self.assertEqual(callbacks, [])
        self.assertEqual(messages, [("synthetic command failed",
                                     FEATHER.ScreenPage.IDLE_HOME)])

        feature._after_tap(1.22, {"label": "synthetic.action"}, None)
        self.assertEqual(completed, [("failed", "synthetic command failed")])

    def test_nonphysical_cleanup_does_not_issue_hardware_gcode(self):
        shown = []
        host = type("Host", (), {
            "timer": None,
            "reactor": type("Reactor", (), {"NOW": 0.0})(),
            "filament_material": "PETG",
            "previous_page": FEATHER.ScreenPage.MAIN_MENU,
            "_run_script": lambda self, command: (_ for _ in ()).throw(
                AssertionError("UI suite issued hardware G-code: %s" % command)),
            "_clear_dialogs": lambda self: setattr(self, "dialogs", []),
            "_show_page": lambda self, page: shown.append(page),
        })()
        for suite in ("UI", "COMPONENT", "RENDER"):
            feature = UI_TEST.UITestRun(host)
            feature.suite = suite
            feature.snapshot = UI_TEST.PrinterStateSnapshot(
                FEATHER.ScreenPage.IDLE_HOME, FEATHER.ScreenPage.CONTROL_HOME,
                "PLA", 0.0, None, "", 0.0, 0.0, 0.0, False)
            feature._restore_state()

        self.assertEqual(host.filament_material, "PLA")
        self.assertEqual(shown, [FEATHER.ScreenPage.IDLE_HOME] * 3)
        self.assertEqual(host.previous_page, FEATHER.ScreenPage.CONTROL_HOME)

    def test_status_does_not_load_lazy_feature(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.feature_manager = LazyFeatureManager(
            controller, FEATHER.FEATURE_SPECS)
        gcmd = GCmd({"ACTION": "STATUS"})

        controller.cmd_FEATHER_UI_TEST(gcmd)

        self.assertIsNone(controller.feature_manager.peek("ui_test"))
        self.assertEqual(
            gcmd.responses, ["Feather UI test: idle (feature not loaded)"])

    def test_run_command_loads_feature_lazily(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.feature_manager = LazyFeatureManager(
            controller, FEATHER.FEATURE_SPECS)
        gcmd = GCmd({
            "ACTION": "RUN", "SUITE": "UI", "CONFIRM": 1,
            "CAPTURE_INTERVAL": "5",
        })
        calls = []

        with mock.patch.object(
                UI_TEST_FEATURE.UITestFeature, "run",
                lambda feature, *args: calls.append((feature, args))):
            controller.cmd_FEATHER_UI_TEST(gcmd)

        feature = controller.feature_manager.peek("ui_test")
        self.assertIsNotNone(feature)
        self.assertEqual(calls, [(
            feature, (gcmd, "UI", "", 1, "", "5", True))])

    def test_host_command_disables_captures_through_the_feature(self):
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.feature_manager = LazyFeatureManager(controller, FEATHER.FEATURE_SPECS)
        gcmd = GCmd({"ACTION": "RUN", "SUITE": "UI", "CONFIRM": 1, "CAPTURE": 0})
        with mock.patch.object(UI_TEST.UITestRun, "run") as start:
            controller.cmd_FEATHER_UI_TEST(gcmd)
        self.assertIs(start.call_args.args[-1], False)

    def test_feature_publishes_only_a_successfully_started_run(self):
        host = object()
        feature = UI_TEST_FEATURE.UITestFeature(host)
        gcmd = GCmd()
        started = []

        class Candidate:
            running = False

            def __init__(self, candidate_host, session_id, on_finished):
                self.host = candidate_host
                self.on_finished = on_finished

            def run(self, *args):
                started.append(args)
                raise RuntimeError("setup failed")

        with mock.patch.object(UI_TEST_FEATURE, "UITestRun", Candidate):
            with self.assertRaisesRegex(RuntimeError, "setup failed"):
                feature.run(gcmd, "UI", "", 1)

        self.assertIsNone(feature.current_run)
        self.assertEqual(len(started), 1)

    def test_late_finished_callback_cannot_clear_a_newer_run(self):
        feature = UI_TEST_FEATURE.UITestFeature(object())
        older = object()
        newer = object()
        feature.current_run = newer

        feature._run_finished(older)

        self.assertIs(feature.current_run, newer)

    def test_running_feature_exposes_current_test_step_for_host_telemetry(self):
        run = UI_TEST.UITestRun(object())
        run.running = True
        run.finalizing = False
        run.suite = "CONTEXT_MATERIAL"
        run.phase = "cold_pull"
        run.step_index = 2
        run.run_id = "synthetic-run"
        run.run_directory = "/data/feather-ui-tests/synthetic-run"
        run.ui_fingerprint = "deployed-ui"
        run.steps = [
            {"label": "prepare"},
            {"label": "heat"},
            {"label": "cool"},
        ]
        feature = UI_TEST_FEATURE.UITestFeature(object())
        feature.current_run = run

        status = feature.get_status()
        self.assertTrue(status["running"])
        self.assertFalse(status["finalizing"])
        self.assertEqual(status["run_id"], "synthetic-run")
        self.assertEqual(status["directory"], run.run_directory)
        self.assertEqual(status["ui_fingerprint"], "deployed-ui")
        self.assertEqual(
            (status["suite"], status["phase"], status["step"],
             status["step_index"], status["step_count"]),
            ("CONTEXT_MATERIAL", "cold_pull", "cool", 2, 3))

    def test_failed_run_setup_removes_marker_directory_and_worker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            active = root / "active.json"
            workers = []

            class Worker:
                def __init__(self, reactor, directory):
                    self.directory = directory
                    self.stopped = False
                    workers.append(self)

                def stop(self):
                    self.stopped = True

            host = type("Host", (), {
                "renderer": type("Renderer", (), {
                    "get_status": lambda self: {"dropped_batches": 0},
                })(),
                "reactor": object(),
            })()
            run = UI_TEST.UITestRun(host)
            run._preflight = lambda *args, **kwargs: None
            run._capture_original_state = lambda: None
            run._recover_stale_marker = lambda: None
            run._environment = lambda: {}
            run._build_steps = lambda suite: []
            run._attach_context_recorder = lambda: (_ for _ in ()).throw(
                RuntimeError("recorder setup failed"))

            with mock.patch.object(UI_TEST, "ARTIFACT_ROOT", str(root)), \
                    mock.patch.object(UI_TEST, "ACTIVE_MARKER", str(active)), \
                    mock.patch.object(UI_TEST, "ArtifactWorker", Worker):
                with self.assertRaisesRegex(
                        RuntimeError, "recorder setup failed"):
                    run.run(GCmd(), "UI", "", 1, screen_capture_interval=5.0,
                            capture_screenshots=False)

            self.assertEqual(len(workers), 1)
            self.assertFalse(run.capture_screenshots)
            self.assertEqual(run.screen_capture_interval, 0.0)
            self.assertTrue(workers[0].stopped)
            self.assertIsNone(run.run_directory)
            self.assertEqual(list(root.iterdir()), [])

    def test_completion_restores_once_before_artifact_finalization(self):
        calls = []

        class Snapshot:
            def restore(self, host, reactor, hardware):
                calls.append(("snapshot", hardware))

            def verify(self, host, reactor, hardware):
                calls.append(("verify", hardware))

        class Fixture:
            def restore(self, suite):
                calls.append(("fixture", suite))

        class Worker:
            def finish(self, summary, callback):
                calls.append(("finish", summary["outcome"]))

        run = UI_TEST.UITestRun(type("Host", (), {
            "reactor": object(),
        })())
        run.running = True
        run.suite = "UI"
        run.run_id = "test-run"
        run.started_at = UI_TEST.time.time()
        run.snapshot = Snapshot()
        run.context_fixture = Fixture()
        run.worker = Worker()

        run._complete("failed", "boom")
        run._complete("failed", "again")

        self.assertEqual(calls, [
            ("fixture", "UI"), ("snapshot", False), ("verify", False),
            ("finish", "failed"),
        ])
        self.assertTrue(run.finalizing)
        self.assertFalse(run.input_blocked)

    def test_resource_marker_is_serialized_by_the_artifact_worker(self):
        markers = []
        run = UI_TEST.UITestRun(type("Host", (), {
            "reactor": object(),
        })())
        run.running = True
        run.run_id = "test-run"
        run.run_directory = "/data/feather-ui-tests/test-run"
        run.suite = "CONTEXT_PRINT"
        run.phase = "context_print"
        run.worker = type("Worker", (), {
            "marker": lambda self, value: markers.append(value),
        })()

        with mock.patch.object(
                UI_TEST, "_atomic_json",
                side_effect=AssertionError("reactor wrote active marker")):
            run._persist_resource_marker()

        self.assertEqual(len(markers), 1)
        self.assertEqual(markers[0]["run_id"], "test-run")
        self.assertEqual(markers[0]["phase"], "context_print")

    def test_periodic_capture_uses_one_shot_frame_and_minimal_metadata(self):
        captures = []
        callbacks = []
        run = UI_TEST.UITestRun(type("Host", (), {
            "reactor": type("Reactor", (), {
                "register_callback": lambda self, callback, when:
                    callbacks.append((when, callback)),
            })(),
            "toolhead": type("Toolhead", (), {
                "check_busy": lambda self, eventtime:
                    (eventtime, eventtime, True),
            })(),
            "_operation_context_status": lambda self, eventtime: {
                "current_state": None,
            },
        })())
        run.running = True
        run.screen_capture_interval = 5.0
        run.next_periodic_capture = 105.0
        run.worker = type("Worker", (), {
            "capture": lambda self, number, label, metadata, callback,
            settle=True:
                captures.append((number, label, metadata, callback, settle)),
            "log": lambda self, message: None,
        })()
        run.host.page = type("Page", (), {"name": "CALIBRATION_PROGRESS"})()
        run.host.renderer = type("Renderer", (), {"generation": 12})()

        run._periodic_capture_tick(104.9)
        self.assertEqual(captures, [])

        run._periodic_capture_tick(105.0)
        self.assertEqual(len(captures), 1)
        self.assertEqual(captures[0][1], "periodic-001")
        self.assertEqual(captures[0][2]["capture_kind"], "periodic")
        self.assertEqual(captures[0][2]["page"], "CALIBRATION_PROGRESS")
        self.assertEqual(captures[0][2]["generation"], 12)
        self.assertNotIn("buttons", captures[0][2])
        self.assertFalse(captures[0][4])
        self.assertEqual(run.periodic_capture_pending, 1)
        self.assertEqual(run.next_periodic_capture, 110.0)
        self.assertEqual(callbacks[0][0], 110.0)

        captures[0][3]({"file": "001-periodic.bmp"})
        self.assertEqual(run.periodic_capture_pending, 0)

        callbacks[0][1](110.0)
        self.assertEqual(len(captures), 2)
        callbacks[1][1](115.0)
        self.assertEqual(len(captures), 2)

    def test_periodic_capture_skips_motion_and_timing_critical_contexts(self):
        callbacks = []
        events = []
        host = type("Host", (), {
            "reactor": type("Reactor", (), {
                "register_callback": lambda self, callback, when:
                    callbacks.append((when, callback)),
            })(),
            "toolhead": type("Toolhead", (), {
                "check_busy": lambda self, eventtime:
                    (eventtime + 1.0, eventtime, True),
            })(),
            "_operation_context_status": lambda self, eventtime: {
                "current_state": None,
            },
        })()
        run = UI_TEST.UITestRun(host)
        run.running = True
        run.screen_capture_interval = 5.0
        run.next_periodic_capture = 105.0
        run.worker = mock.Mock()
        run._event = events.append

        run._periodic_capture_tick(105.0)
        self.assertIn("periodic capture skipped: toolhead busy", events)
        run.worker.capture.assert_not_called()
        self.assertEqual(run.next_periodic_capture, 110.0)

        host.toolhead.check_busy = lambda eventtime: (
            eventtime, eventtime, True)
        host._operation_context_status = lambda eventtime: {
            "current_state": "LEVELING",
        }
        callbacks[0][1](110.0)

        self.assertIn(
            "periodic capture skipped: operation state LEVELING", events)
        run.worker.capture.assert_not_called()
        self.assertEqual(run.next_periodic_capture, 115.0)

    def test_interrupted_context_cleanup_removes_only_owned_resources(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            run_id = "20260811-120000-000001-context_print"
            owned = root / ("feather-context-%s-recovery.gcode" % run_id)
            unrelated = root / "keep.gcode"
            checkpoint = root / "checkpoint.json"
            owned.write_text("G4 P1\n", encoding="utf-8")
            unrelated.write_text("G4 P1\n", encoding="utf-8")
            checkpoint.write_text(json.dumps({
                "file_path": str(owned),
            }), encoding="utf-8")

            class State:
                IDLE = "idle"

            resurrection = type("Resurrection", (), {
                "file_path": str(checkpoint),
                "state": State(),
                "_change_state": lambda self, state: setattr(
                    self, "state", state),
            })()
            host = type("Host", (), {
                "virtual_sdcard": type("SD", (), {
                    "sdcard_dirname": str(root),
                })(),
                "resurrection": resurrection,
            })()
            marker = {
                "run_id": run_id,
                "resources": {
                    "files": [str(owned), str(unrelated)],
                    "checkpoint": str(checkpoint),
                },
            }

            UI_TEST.recover_interrupted_context_resources(host, marker)

            self.assertFalse(owned.exists())
            self.assertFalse(checkpoint.exists())
            self.assertTrue(unrelated.exists())

    def test_interrupted_print_run_releases_its_timelapse_hold(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            hold = root / "hold"
            hold.write_text("old-run\n")
            (root / "timelapse").mkdir()
            runner_video = root / "timelapse" / (
                "timelapse_feather-context-old-run-kamp.gcode_2026.mp4")
            user_video = root / "timelapse" / "timelapse_benchy.gcode_2026.mp4"
            runner_video.write_bytes(b"runner")
            user_video.write_bytes(b"user")
            host = type("Host", (), {
                "virtual_sdcard": type("SD", (), {
                    "sdcard_dirname": str(root)})(),
                "resurrection": None,
            })()
            marker = {"run_id": "old-run", "resources": {
                "files": [], "checkpoint": None, "timelapse_hold": True}}

            with mock.patch.object(
                    RESOURCES, "TIMELAPSE_RENDER_HOLD", str(hold)):
                UI_TEST.recover_interrupted_context_resources(host, marker)

            self.assertFalse(hold.exists())
            self.assertFalse(runner_video.exists())
            self.assertTrue(user_video.exists())

    def test_stale_same_process_run_is_cleaned_before_next_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            previous = root / "old"
            previous.mkdir()
            active = root / "active.json"
            active.write_text(json.dumps({
                "pid": 42, "runtime_z": 0.125, "mesh_profile": "auto",
                "directory": str(previous), "session": "42-test",
                "hardware": True,
            }), encoding="utf-8")
            commands = []
            host = type("Host", (), {
                "_run_script": lambda self, command: commands.append(command),
            })()
            feature = UI_TEST.UITestRun(host)
            feature.session_id = "42-test"

            with mock.patch.object(UI_TEST, "ACTIVE_MARKER", str(active)), \
                    mock.patch.object(UI_TEST.os, "getpid", return_value=42):
                feature._recover_stale_marker()

            self.assertEqual(commands, [
                "TURN_OFF_HEATERS",
                "_SET_GCODE_OFFSET Z=+0.125000 MOVE=0",
                "BED_MESH_PROFILE LOAD=auto",
                "M84",
            ])
            summary = json.loads((previous / "summary.json").read_text())
            self.assertEqual(summary["outcome"], "interrupted")
            self.assertFalse(active.exists())

    def test_stale_different_session_does_not_reapply_volatile_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            active = root / "active.json"
            active.write_text(json.dumps({
                "session": "old", "hardware": True,
                "runtime_z": 1.5, "mesh_profile": "auto",
            }), encoding="utf-8")
            commands = []
            host = type("Host", (), {
                "_run_script": lambda self, command: commands.append(command),
            })()
            feature = UI_TEST.UITestRun(host)
            feature.session_id = "new"

            with mock.patch.object(UI_TEST, "ACTIVE_MARKER", str(active)):
                feature._recover_stale_marker()

            self.assertEqual(commands, [])
            self.assertFalse(active.exists())

    def test_extended_context_suites_are_separate_and_ordered(self):
        host = type("Host", (), {
            "cold_pull_materials": ("PLA",),
            "renderer": type("Renderer", (), {
                "get_status": lambda self: {"typer_restarts": 0},
            })(),
        })()
        feature = UI_TEST.UITestRun(host)
        feature.material = "PLA"
        material = feature.scenarios.build_steps("CONTEXT_MATERIAL")
        material_labels = [step["label"] for step in material]
        self.assertLess(material_labels.index("filament-context-start"),
                        material_labels.index("prompt-PLA"))
        self.assertLess(material_labels.index("prompt-Load"),
                        material_labels.index("prompt-Purge"))
        self.assertLess(material_labels.index("prompt-Purge"),
                        material_labels.index("prompt-Unload"))
        self.assertLess(material_labels.index("prompt-Unload"),
                        material_labels.index("prompt-Done"))
        self.assertLess(material_labels.index("filament-context-verify"),
                        material_labels.index("cold_pull-context-start"))
        self.assertEqual([
            step["label"] for step in material
            if step["kind"] == "capture"
        ], [
            "baseline",
            "filament-material-prompt-screen",
            "filament-action-prompt-screen",
            "filament-loaded-screen",
            "filament-purged-screen",
            "filament-unloaded-screen",
            "filament-done-screen",
            "cold_pull-material-prompt-screen",
            "cold_pull-complete-screen",
        ])

        printing = feature.scenarios.build_steps("CONTEXT_PRINT")
        print_labels = [step["label"] for step in printing]
        expected = (
            "print_kamp-context-start", "print_kamp-file-open",
            "print_kamp-complete", "print_kamp-finished-dismiss",
            "print_kamp-context-verify",
            "print_mesh-context-start", "print_mesh-timelapse-wait",
            "print_mesh-timelapse-release", "print_mesh-started",
            "print_mesh-pause-motion-complete", "print_mesh-paused",
            "print_mesh-resumed", "print_mesh-pause-for-recovery",
            "print_mesh-recovery-pause-motion-complete",
            "print_mesh-recovery-paused", "print_mesh-idle-timeout",
            "print_mesh-checkpoint", "print_mesh-cancel",
            "print_mesh-cancelled", "print_mesh-cancelled-dismiss",
            "print_mesh-activate-recovery",
            "print_mesh-context-verify", "recovery-context-start",
            "recovery.restore", "recovery-printing", "recovery-complete",
            "recovery-finished-dismiss",
            "recovery-context-verify", "timelapse-render-idle",
            "timelapse-held-video", "context_print-cleanup",
        )
        positions = [print_labels.index(label) for label in expected]
        self.assertEqual(positions, sorted(positions))
        # The recovery scenario prints a real model and leaves it on the bed,
        # so no later scenario may touch the bed centre again.
        self.assertEqual(
            [step["label"] for step in printing
             if step["label"].endswith("-context-start")][-1],
            "recovery-context-start")
        print_phases = dict(
            (step["label"], step["phase"]) for step in printing)
        self.assertEqual(print_phases["print_mesh-paused"], "print_mesh")
        self.assertEqual(
            print_phases["print_mesh-timelapse-wait"], "print_mesh")
        self.assertEqual(print_phases["recovery-complete"], "recovery")
        self.assertEqual(
            print_phases["print_kamp-complete"], "print_kamp")
        restore = printing[print_labels.index("recovery.restore")]
        self.assertEqual(restore["page"], FEATHER.ScreenPage.CALIBRATION_PROGRESS)
        self.assertNotIn("recovery.confirm", print_labels)
        self.assertEqual([
            step["label"] for step in printing
            if step["kind"] == "capture"
        ], [
            "baseline",
            "print_kamp-confirm-screen",
            "print_kamp-printing-screen",
            "print_kamp-complete-screen",
            "print_mesh-timelapse-wait-screen",
            "print_mesh-printing-screen",
            "print_mesh-paused-screen",
            "print_mesh-resumed-screen",
            "print_mesh-recovery-paused-screen",
            "print_mesh-cancelled-screen",
            "print_mesh-recovery-prompt-screen",
            "recovery-progress-screen",
            "recovery-printing-screen",
            "recovery-complete-screen",
        ])

        full_labels = [
            step["label"] for step in feature.scenarios.build_steps("FULL")]
        self.assertFalse(any(label.startswith("context_print-")
                             for label in full_labels))
        self.assertFalse(any(label.startswith("context_material-")
                             for label in full_labels))

    def test_context_cancel_arms_recovery_and_leaves_no_pause_state(self):
        class State:
            pass

        State.PAUSED = State()
        State.RESURRECTION = State()

        checkpoint = {"present": True}
        printer = {"print_state": "paused", "paused": True}
        resurrection = type("Resurrection", (), {})()
        resurrection.state = State.PAUSED
        resurrection._pause_checkpoint_active = True
        resurrection._resume_pending = True
        resurrection._change_state = lambda state: setattr(
            resurrection, "state", state)

        def cancel():
            if resurrection.state != State.RESURRECTION:
                checkpoint["present"] = False
            # Klipper resets the file without touching the pause state.
            printer["print_state"] = "cancelled"

        def run_script(script):
            for line in script.splitlines():
                if line.strip().upper() == "CLEAR_PAUSE":
                    printer["paused"] = False

        host = type("Host", (), {})()
        host.reactor = type("Reactor", (), {
            "monotonic": lambda self: 1.0,
        })()
        host.resurrection = resurrection
        host.virtual_sdcard = type("SD", (), {
            "do_cancel": lambda self: cancel(),
        })()
        host._run_script = run_script
        fixture = UI_TEST.ContextTestFixture(
            host, host.reactor, "test-run", "PLA")
        fixture.checkpoint_ready = lambda: checkpoint["present"]
        run = type("Run", (), {})()
        run.host = host
        run.context_fixture = fixture

        SCENARIOS.ScenarioCatalog(run)._cancel_context_print()

        self.assertTrue(checkpoint["present"])
        self.assertEqual(resurrection.state, State.RESURRECTION)
        self.assertFalse(resurrection._pause_checkpoint_active)
        self.assertFalse(resurrection._resume_pending)
        self.assertEqual(printer["print_state"], "cancelled")
        # A pause state that outlives the print makes the next PAUSE a no-op
        # while the file keeps streaming, so cancelling has to clear it.
        self.assertFalse(printer["paused"])

    def test_preflight_rejects_a_pause_state_left_by_an_earlier_print(self):
        host = type("Host", (), {})()
        host.reactor = type("Reactor", (), {
            "monotonic": lambda self: 1.0,
        })()
        host.print_state = FEATHER.PrintState.IDLE
        host.print_stats = type("Stats", (), {
            "get_status": lambda self, eventtime: {"state": "standby"},
        })()
        host.virtual_sdcard = type("SD", (), {
            "is_active": lambda self: False,
        })()
        host.pause_resume = type("PauseResume", (), {
            "get_status": lambda self, eventtime: {"is_paused": True},
        })()
        host.command_depth = 0
        host.renderer = type("Renderer", (), {"active": True})()
        host.toolhead = type("Toolhead", (), {
            "get_status": lambda self, eventtime: {"velocity": 0.0},
        })()
        feature = UI_TEST.UITestRun(host)

        with self.assertRaisesRegex(RuntimeError, "paused"):
            feature._preflight("RENDER", hardware_targets=False)

    def test_action_prompt_selection_uses_exact_visible_label(self):
        host = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        host.renderer = FEATHER.FeatherRenderer()
        RenderCapture(host.renderer)
        blank_page(host)
        host._handle_gcode_output("\n".join((
            "// action:prompt_begin Prompt",
            "// action:prompt_footer_button Load",
            "// action:prompt_footer_button Unload",
            "// action:prompt_show")))
        feature = UI_TEST.UITestRun(host)

        self.assertEqual(feature.scenarios._prompt_action_for_label("load"), prompt_wire(host))
        with self.assertRaisesRegex(RuntimeError, "found 0"):
            feature.scenarios._prompt_action_for_label("Purge")

    def test_context_file_is_published_through_real_browser_entry(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = pathlib.Path(temporary) / "runner.gcode"
            path.write_text("G4 P1\n", encoding="utf-8")
            host = type("Host", (), {})()
            host.virtual_sdcard = type("SD", (), {
                "sdcard_dirname": temporary,
            })()
            host.reactor = type("Reactor", (), {
                "monotonic": lambda self: 12.0,
            })()
            host.file_entry_cache = {"internal": ["original"]}
            host.file_entry_loaded_at = {"internal": 4.0}
            host.file_entries = ["original"]
            host.file_source = "internal"
            host.file_page = 2
            host.file_scan_token = 3
            host.page = FEATHER.ScreenPage.IDLE_HOME
            host._clear_dialogs = lambda: setattr(host, "dialogs", [])
            host._show_page = lambda page: setattr(host, "page", page)
            feature = UI_TEST.UITestRun(host)
            feature.context_fixture = UI_TEST.ContextTestFixture(
                host, host.reactor, "test-run", "PLA")

            feature.scenarios._open_context_file(str(path))

            entry = host.file_entry_cache["internal"][0]
            self.assertEqual(entry.path, str(path.resolve()))
            self.assertEqual(host.file_entries, [entry])
            self.assertEqual(host.page, FEATHER.ScreenPage.FILE_BROWSER)
            self.assertEqual(host.file_scan_token, 4)
            self.assertEqual(
                feature.context_fixture.file_browser["cache"],
                ["original"])

    def test_context_print_waits_for_ui_terminal_state(self):
        host = type("Host", (), {})()
        host.reactor = type("Reactor", (), {
            "monotonic": lambda self: 1.0,
        })()
        host.print_stats = type("Stats", (), {
            "get_status": lambda self, eventtime: {"state": "complete"},
        })()
        host.virtual_sdcard = type("SD", (), {
            "is_active": lambda self: False,
        })()
        host.print_state = FEATHER.PrintState.PRINTING
        host.page = FEATHER.ScreenPage.PRINTING
        host.dialog = None
        host._current_dialog = lambda: host.dialog
        shown = set()
        host.renderer = type("Renderer", (), {"_buttons": {}, "shown_actions": lambda self: set(shown)})()
        feature = UI_TEST.UITestRun(host)

        self.assertFalse(feature.scenarios._context_print_complete())
        host.print_state = FEATHER.PrintState.IDLE
        self.assertFalse(feature.scenarios._context_print_complete())
        host.dialog = FEATHER.ScreenDialog.MESSAGE
        self.assertFalse(feature.scenarios._context_print_complete())
        shown.add("message.ok")
        self.assertTrue(feature.scenarios._context_print_complete())

    def test_context_print_waits_for_pause_control(self):
        status = {"state": "printing"}
        host = type("Host", (), {})()
        host.reactor = type("Reactor", (), {
            "monotonic": lambda self: 1.0,
        })()
        host.print_stats = type("Stats", (), {
            "get_status": lambda self, eventtime: dict(status),
        })()
        host.page = FEATHER.ScreenPage.PRINTING
        host.dialog = None
        host._current_dialog = lambda: host.dialog
        shown = set()
        host.renderer = type("Renderer", (), {"_buttons": {}, "shown_actions": lambda self: set(shown)})()
        feature = UI_TEST.UITestRun(host)

        self.assertTrue(feature.scenarios._context_printing())
        self.assertFalse(feature.scenarios._context_print_controls_ready())
        shown.add("print.pause")
        self.assertTrue(feature.scenarios._context_print_controls_ready())

        status["state"] = "paused"
        host.page = FEATHER.ScreenPage.PAUSED
        self.assertFalse(feature.scenarios._context_paused())
        shown.clear()
        shown.add("print.resume")
        self.assertTrue(feature.scenarios._context_paused())

        status["state"] = "cancelled"
        host.print_state = FEATHER.PrintState.IDLE
        host.dialog = FEATHER.ScreenDialog.MESSAGE
        host.virtual_sdcard = type("SD", (), {
            "is_active": lambda self: False,
        })()
        shown.add("message.ok")
        self.assertTrue(feature.scenarios._context_cancelled())

    def test_extended_suites_require_confirm_two(self):
        feature = UI_TEST.UITestRun(object())
        gcmd = GCmd()
        for suite in ("CONTEXT_PRINT", "CONTEXT_MATERIAL"):
            with self.subTest(suite=suite), self.assertRaisesRegex(
                    RuntimeError, "requires CONFIRM=2"):
                feature.run(gcmd, suite, "PLA", 1)

    def test_periodic_capture_interval_is_bounded_on_printer(self):
        feature = UI_TEST.UITestRun(object())
        gcmd = GCmd()
        for interval in (-1, 4.9, 301, float("nan")):
            with self.subTest(interval=interval), self.assertRaisesRegex(
                    RuntimeError, "CAPTURE_INTERVAL"):
                feature.run(
                    gcmd, "UI", "", 1,
                    screen_capture_interval=interval)

    def test_context_print_preflight_rejects_foreign_checkpoint(self):
        with tempfile.TemporaryDirectory() as temporary:
            checkpoint = pathlib.Path(temporary) / "resurrection.json"
            checkpoint.write_text("{}", encoding="utf-8")
            empty_context = type("Context", (), {
                "get_status": lambda self, eventtime: {"contexts": ()},
            })()
            host = type("Host", (), {})()
            host.reactor = type("Reactor", (), {
                "monotonic": lambda self: 1.0,
            })()
            host.print_state = FEATHER.PrintState.IDLE
            host.print_stats = type("Stats", (), {
                "get_status": lambda self, eventtime: {"state": "standby"},
            })()
            host.virtual_sdcard = type("SD", (), {
                "is_active": lambda self: False,
            })()
            host.pause_resume = type("PauseResume", (), {
                "get_status": lambda self, eventtime: {"is_paused": False},
            })()
            host.command_depth = 0
            host.renderer = type("Renderer", (), {"active": True})()
            host.toolhead = type("Toolhead", (), {
                "get_status": lambda self, eventtime: {"velocity": 0.0},
            })()
            host.operation_context = empty_context
            host.bed_mesh = type("Mesh", (), {
                "get_status": lambda self, eventtime: {
                    "profiles": ("auto",)},
            })()
            host.probe = object()
            heater = type("Heater", (), {
                "get_status": lambda self, eventtime: {"target": 0.0},
            })()
            host.extruder = heater
            host.heater_bed = heater
            host.heating_materials = ("PLA",)
            host.resurrection = type("Resurrection", (), {
                "enabled": True, "file_path": str(checkpoint),
            })()
            feature = UI_TEST.UITestRun(host)

            with self.assertRaisesRegex(
                    RuntimeError, "foreign recovery checkpoint"):
                feature._preflight("CONTEXT_PRINT", hardware_targets=True)

            # The print scenarios need a real timelapse render to hold.
            checkpoint.unlink()
            host.params = type("Params", (), {
                "variables": {"timelapse": False}})()
            with self.assertRaisesRegex(RuntimeError, "Enable timelapse"):
                feature._preflight("CONTEXT_PRINT", hardware_targets=True)
            host.params.variables["timelapse"] = True
            feature._preflight("CONTEXT_PRINT", hardware_targets=True)

    def test_context_runtime_cleanup_restores_memory_and_owned_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            gcode = root / "runner.gcode"
            checkpoint = root / "checkpoint.json"
            unrelated = root / "keep.gcode"
            for path in (gcode, checkpoint, unrelated):
                path.write_text("test", encoding="utf-8")

            class Params:
                def __init__(self):
                    self.variables = {
                        "check_md5": 0, "current_material": "PLA"}

                def _store_value(self, param, value):
                    return "product"

            params = Params()
            original_store = params._store_value
            params._store_value = lambda param, value: "guard"
            client = type("Client", (), {
                "variables": {"idle_timeout": 2},
            })()
            commands = []
            cancelled = []
            printer = {"paused": True}

            def run_script(script):
                commands.append(script)
                for line in script.splitlines():
                    if line.strip().upper() == "CLEAR_PAUSE":
                        printer["paused"] = False

            host = type("Host", (), {})()
            host.reactor = type("Reactor", (), {
                "monotonic": lambda self: 1.0,
            })()
            host.virtual_sdcard = type("SD", (), {
                "is_active": lambda self: False,
                "file_path": lambda self: str(gcode),
                "do_cancel": lambda self: cancelled.append(True),
                "sdcard_dirname": str(root),
            })()
            videos = root / "timelapse"
            videos.mkdir()
            runner_video = videos / (
                "timelapse_feather-context-old-run-kamp.gcode_2026.mp4")
            user_video = videos / "timelapse_benchy.gcode_2026.mp4"
            runner_video.write_bytes(b"runner")
            user_video.write_bytes(b"user")
            hold = root / "timelapse-hold"
            hold.write_text("test-run\n")
            host.operation_context = type("Context", (), {
                "get_status": lambda self, eventtime: {"contexts": ()},
            })()
            host.params = params
            host.idle_timeout = object()
            host.resurrection = type("Resurrection", (), {
                "file_path": str(checkpoint),
            })()
            host._run_script = run_script
            feature = UI_TEST.UITestRun(host)
            feature.suite = "CONTEXT_PRINT"
            fixture = UI_TEST.ContextTestFixture(
                host, host.reactor, "test-run", "PETG")
            fixture.files = [str(gcode)]
            fixture.checkpoint = str(checkpoint)
            fixture.saved_mod_params = {"check_md5": 1}
            fixture.saved_current_material = "PETG"
            fixture.params_store_guard = (params, True, original_store)
            fixture.client_macro = client
            fixture.client_idle_timeout = 3600
            fixture.idle_timeout = 600.0
            fixture.timelapse_hold = True
            feature.context_fixture = fixture

            with mock.patch.object(
                    RESOURCES, "TIMELAPSE_RENDER_HOLD", str(hold)):
                feature._restore_context_runtime()

            self.assertEqual(params.variables["check_md5"], 1)
            self.assertEqual(params.variables["current_material"], "PETG")
            self.assertIs(params._store_value, original_store)
            self.assertEqual(client.variables["idle_timeout"], 3600)
            self.assertIn("SET_IDLE_TIMEOUT TIMEOUT=600", commands)
            self.assertEqual(cancelled, [True])
            self.assertFalse(printer["paused"])
            self.assertFalse(gcode.exists())
            self.assertFalse(checkpoint.exists())
            self.assertTrue(unrelated.exists())
            self.assertFalse(hold.exists())
            self.assertFalse(fixture.timelapse_hold)
            self.assertFalse(runner_video.exists())
            self.assertTrue(user_video.exists())

    def test_context_print_restores_runtime_idle_timeout(self):
        idle_timeout = type("IdleTimeout", (), {"idle_timeout": 600.0})()
        client = type("Client", (), {
            "variables": {"idle_timeout": 3600},
        })()
        commands = []

        def run_script(command):
            commands.append(command)
            if command.startswith("SET_IDLE_TIMEOUT TIMEOUT="):
                idle_timeout.idle_timeout = float(command.split("=", 1)[1])

        host = type("Host", (), {})()
        host.printer = type("Printer", (), {
            "lookup_object": lambda self, name, default=None: (
                client if name == "gcode_macro _CLIENT_VARIABLE" else default),
        })()
        host.idle_timeout = idle_timeout
        host.virtual_sdcard = type("SD", (), {
            "is_active": lambda self: False,
            "file_path": lambda self: None,
            "sdcard_dirname": tempfile.gettempdir() + "/no-such-sdcard",
        })()
        host._run_script = run_script
        reactor = type("Reactor", (), {"monotonic": lambda self: 1.0})()
        fixture = UI_TEST.ContextTestFixture(
            host, reactor, "test-run", "PETG")

        with mock.patch.object(fixture, "_create_print_files"):
            fixture.prepare_print()
        self.assertEqual(client.variables["idle_timeout"], 2)
        self.assertEqual(fixture.idle_timeout, 600.0)

        idle_timeout.idle_timeout = 2.0
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(
                RESOURCES, "TIMELAPSE_RENDER_HOLD", temporary + "/hold"):
            fixture.restore("CONTEXT_PRINT")

        self.assertEqual(commands, ["SET_IDLE_TIMEOUT TIMEOUT=600"])
        self.assertEqual(idle_timeout.idle_timeout, 600.0)
        self.assertEqual(client.variables["idle_timeout"], 3600)


def _klipper_configfile():
    """Load the deployed Klipper configfile patch with a minimal printer."""
    spec = importlib.util.spec_from_file_location(
        "ff5m_patched_configfile",
        str(ROOT / ".py" / "klipper" / "patches" / "configfile.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    gcode = type("GCode", (), {
        "register_command": lambda self, *args, **kwargs: None})()
    printer = type("Printer", (), {
        "lookup_object": lambda self, name, default=None: gcode})()
    configfile = module.PrinterConfig(printer)
    configfile.autosave = module.ConfigWrapper(
        printer, configparser.RawConfigParser(), {}, "printer")
    return module, configfile


class RunHealthTest(unittest.TestCase):
    class Worker:
        def __init__(self):
            self.summaries = []
            self.logs = []

        def finish(self, summary, callback):
            self.summaries.append(summary)

        def log(self, message):
            self.logs.append(message)

    def _running(self, suite="UI", renderer_status=None):
        status = dict(renderer_status or {
            "worker_state": "running", "typer_restarts": 1,
            "worker_last_error": "", "dropped_batches": 0,
        })
        renderer = type("Renderer", (), {
            "status": status,
            "get_status": lambda self: dict(self.status),
            "restart": lambda self: True,
        })()
        host = type("Host", (), {
            "reactor": object(), "renderer": renderer,
        })()
        run = UI_TEST.UITestRun(host)
        run.running = True
        run.suite = suite
        run.run_id = "test-run"
        run.started_at = UI_TEST.time.time()
        run.worker = self.Worker()
        run.renderer_baseline = renderer.get_status()
        return run, renderer

    def test_unexpected_gcode_error_fails_an_otherwise_passed_run(self):
        run, _renderer = self._running()
        run.on_gcode_output("// probing\n!! Move out of range: 0.000 -5.000")
        run.on_gcode_output(
            "!! NOTE: Bed leveling adjustments were calculated for the "
            "nuts under the bed!")

        run._complete("passed", None)

        summary = run.worker.summaries[0]
        self.assertEqual(summary["outcome"], "failed")
        self.assertIn("Move out of range", summary["reason"])
        self.assertEqual(
            [item["error"] for item in summary["gcode_errors"]],
            ["Move out of range: 0.000 -5.000"])
        self.assertEqual(
            [item["step"] for item in summary["failures"]], ["gcode-error"])

    def test_the_summary_names_the_steps_with_the_most_blocks_and_the_largest_rise(self):
        run, _renderer = self._running()
        events = ("PASS open home", "PASS open settings", "PASS open theme", "PASS back home")
        with mock.patch.object(UI_TEST.sys, "getallocatedblocks",
                               side_effect=[1000, 41000, 61000, 1100, 1200]):
            for event in events:
                run._event(event)
            run._complete("passed", None)

        blocks = run.worker.summaries[0]["allocated_blocks"]
        self.assertEqual(blocks, {"start": 1000, "peak": [61000, events[2]],
                                  "rise": [40000, events[1]], "last": 1200})

    def test_known_note_and_output_outside_the_run_do_not_fail_it(self):
        run, _renderer = self._running()
        run.running = False
        run.on_gcode_output("!! left over from an earlier command")
        run.running = True
        run.on_gcode_output(
            "!! NOTE: Bed leveling adjustments were calculated for the "
            "nuts under the bed!")

        run._complete("passed", None)

        self.assertEqual(run.worker.summaries[0]["outcome"], "passed")
        self.assertEqual(run.worker.summaries[0]["gcode_errors"], [])

    def test_only_requested_typer_restarts_are_healthy(self):
        run, renderer = self._running(suite="RENDER")
        run.scenarios._request_renderer_restart(None)
        renderer.status["typer_restarts"] = 2
        run._complete("passed", None)
        self.assertEqual(run.worker.summaries[0]["outcome"], "passed")

        run, renderer = self._running()
        renderer.status["typer_restarts"] = 2
        run._complete("passed", None)
        summary = run.worker.summaries[0]
        self.assertEqual(summary["outcome"], "failed")
        self.assertEqual(summary["reason"],
                         "Typer restarted 1 time(s), expected 0")

    def test_new_renderer_error_or_stopped_worker_fails_the_run(self):
        run, renderer = self._running()
        renderer.status["worker_last_error"] = "broken pipe"
        renderer.status["worker_state"] = "backoff"

        run._complete("passed", None)

        summary = run.worker.summaries[0]
        self.assertEqual(summary["outcome"], "failed")
        self.assertEqual(
            [item["error"] for item in summary["failures"]], [
                "Typer reported an error: broken pipe",
                "Typer worker is backoff"])

    def test_health_problems_keep_the_original_failure_reason(self):
        run, renderer = self._running()
        renderer.status["typer_restarts"] = 3

        run._complete("failed", "Timed out: heat-stable")

        summary = run.worker.summaries[0]
        self.assertEqual(summary["reason"], "Timed out: heat-stable")
        self.assertEqual(summary["failures"][-1]["step"], "renderer")

    def test_wait_fails_as_soon_as_an_error_dialog_is_visible(self):
        host = type("Host", (), {
            "reactor": type("Reactor", (), {
                "monotonic": lambda self: 1.0})(),
            "page": FEATHER.ScreenPage.CALIBRATION_RESULT,
            "_current_dialog": lambda self: FEATHER.ScreenDialog.ERROR,
            "_find_dialog": lambda self, kind: type("Dialog", (), {
                "content": {"message": "Probing failed"}})(),
        })()
        run = UI_TEST.UITestRun(host)
        run.running = True
        run.steps = [{
            "kind": "wait", "label": "screws-result", "phase": "screws",
            "predicate": lambda: True, "timeout": 1200.0, "interval": 1.0,
        }]
        completed = []
        run._event = lambda message: None
        run._complete = lambda outcome, reason: completed.append(
            (outcome, reason))

        run._advance(1.0)

        self.assertEqual(completed, [("failed", "Probing failed")])
        self.assertEqual(run.step_index, 0)

    def test_a_wait_on_its_own_error_screen_passes(self):
        host = type("Host", (), {
            "reactor": type("Reactor", (), {
                "monotonic": lambda self: 1.0,
                "register_callback": lambda self, callback, when: None})(),
            "_current_dialog": lambda self: FEATHER.ScreenDialog.ERROR,
            "_find_dialog": lambda self, kind: type("Dialog", (), {
                "content": {"message": "UI test error"}})(),
        })()
        run = UI_TEST.UITestRun(host)
        run.running = True
        run.steps = [{
            "kind": "wait", "label": "frozen-recovered", "phase": "render",
            "predicate": lambda: True, "timeout": 15.0, "interval": 0.1,
            "shows_error": True,
        }]
        completed = []
        run._event = lambda message: None
        run._complete = lambda outcome, reason: completed.append(
            (outcome, reason))

        run._advance(1.0)

        self.assertEqual(completed, [])
        self.assertEqual(run.step_index, 1)


class TimelapseWaitScenarioTest(unittest.TestCase):
    def _run(self, returncode=1):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = pathlib.Path(self.temporary.name)
        self.hold = root / "hold"
        patcher = mock.patch.object(
            RESOURCES, "TIMELAPSE_RENDER_HOLD", str(self.hold))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.markers = []
        self.status = {"code": returncode}
        command = type("Command", (), {
            "get_status": lambda _self, eventtime: {
                "returncode": self.status["code"]}})()
        self.timelapse = {
            "phase": SCENARIOS.TimelapsePhase.WAITING, "wait_status": "busy"}
        self.sd_active = False
        host = type("Host", (), {})()
        host.reactor = type("Reactor", (), {"monotonic": lambda _self: 1.0})()
        host.printer = type("Printer", (), {
            "lookup_object": lambda _self, name: command})()
        host._run_script = lambda script: None
        host.page = FEATHER.ScreenPage.TIMELAPSE_WAIT
        host._timelapse_phase = lambda: self.timelapse["phase"]
        host._timelapse_status = lambda: {
            "wait_status": self.timelapse["wait_status"]}
        host.virtual_sdcard = type("SD", (), {
            "is_active": lambda _self: self.sd_active,
            "sdcard_dirname": str(root)})()
        run = UI_TEST.UITestRun(host)
        run.context_fixture = RESOURCES.ContextTestFixture(
            host, host.reactor, "test-run", "PLA",
            changed=lambda: self.markers.append(
                run.context_fixture.marker_state()["timelapse_hold"]))
        return run, host

    def test_render_is_held_only_from_a_confirmed_idle_status(self):
        run, _host = self._run(returncode=2)
        with self.assertRaisesRegex(RuntimeError, "must be idle, got unavailable"):
            run.context_fixture.hold_timelapse_render()
        self.assertFalse(self.hold.exists())

        run, _host = self._run(returncode=1)
        run.context_fixture.hold_timelapse_render()
        self.assertTrue(self.hold.exists())
        # Ownership reaches the run marker before the flag is created.
        self.assertEqual(self.markers, [True])

    def test_print_must_be_held_on_the_wait_page_until_release(self):
        run, host = self._run()
        run.context_fixture.hold_timelapse_render()
        self.assertTrue(run.scenarios._context_timelapse_waiting())

        run.scenarios._release_context_timelapse()
        self.assertFalse(self.hold.exists())
        self.assertEqual(self.markers, [True, False])

        run.context_fixture.hold_timelapse_render()
        self.sd_active = True
        with self.assertRaisesRegex(RuntimeError, "did not stay held"):
            run.scenarios._release_context_timelapse()
        self.assertTrue(self.hold.exists())

    def test_wait_requires_the_wait_page_and_a_busy_render(self):
        run, host = self._run()
        self.timelapse["wait_status"] = "unavailable"
        self.assertFalse(run.scenarios._context_timelapse_waiting())
        self.timelapse["wait_status"] = "busy"
        host.page = FEATHER.ScreenPage.PRINTING
        self.assertFalse(run.scenarios._context_timelapse_waiting())

    def test_held_render_must_produce_the_kamp_video(self):
        run, _host = self._run()
        root = pathlib.Path(self.temporary.name)
        kamp = root / "feather-context-test-run-kamp.gcode"
        run.context_fixture.files = [str(kamp)]
        with self.assertRaisesRegex(RuntimeError, "produced no video"):
            run.scenarios._verify_held_timelapse_video()
        (root / "timelapse").mkdir()
        (root / "timelapse" / (
            "timelapse_feather-context-test-run-kamp.gcode_20261002_0831.mp4"
        )).write_bytes(b"video")
        run.scenarios._verify_held_timelapse_video()

    def test_render_idle_is_read_through_the_guard_status_command(self):
        run, _host = self._run(returncode=0)
        self.assertFalse(run.scenarios._timelapse_render_idle())
        self.status["code"] = 1
        self.assertTrue(run.scenarios._timelapse_render_idle())


class ShutdownDeactivationTest(unittest.TestCase):
    def test_klipper_shutdown_finalizes_the_run_without_gcode(self):
        summaries = []

        def run_script(command):
            raise AssertionError("G-code during shutdown: %s" % command)

        renderer = type("Renderer", (), {"get_status": lambda self: {
            "worker_state": "running", "typer_restarts": 0,
            "worker_last_error": ""}})()
        host = type("Host", (), {
            "reactor": object(), "renderer": renderer,
            "shutdown_active": True, "_run_script": run_script,
            "_show_page": lambda self, page: None,
        })()
        run = UI_TEST.UITestRun(host)
        run.running = True
        run.suite = "CONTEXT_MATERIAL"
        run.run_id = "test-run"
        run.started_at = UI_TEST.time.time()
        run.renderer_baseline = renderer.get_status()
        run.snapshot = RESOURCES.PrinterStateSnapshot(
            FEATHER.ScreenPage.IDLE_HOME, FEATHER.ScreenPage.MAIN_MENU,
            "PLA", 0.0, None, "", 0.0, 0.0, 0.0, False)
        run.worker = type("Worker", (), {
            "finish": lambda self, summary, callback: summaries.append(
                summary),
            "log": lambda self, message: None,
        })()

        run.deactivate()

        self.assertEqual(summaries[0]["outcome"], "aborted")
        self.assertEqual(summaries[0]["reason"], "Klipper shutdown")


class StateRestoreVerificationTest(unittest.TestCase):
    def _host(self, configfile):
        shown = []
        host = type("Host", (), {})()
        host.printer = type("Printer", (), {
            "lookup_object": lambda self, name, default=None: configfile})()
        host.bed_mesh = type("Mesh", (), {})()
        host.bed_mesh.pmgr = type("Profiles", (), {})()
        host.bed_mesh.pmgr.profiles = {
            "auto": {"points": [[0.1, 0.2], [0.3, 0.4]]}}
        host.params = type("Params", (), {})()
        host.params.variables = {"z_offset": -0.1, "current_material": "PLA"}
        host.filament_material = "PLA"
        host.timer = None
        host.previous_page = FEATHER.ScreenPage.MAIN_MENU
        host._show_page = shown.append
        return host

    @staticmethod
    def _snapshot(host):
        return RESOURCES.PrinterStateSnapshot(
            FEATHER.ScreenPage.IDLE_HOME, FEATHER.ScreenPage.MAIN_MENU,
            "PLA", 0.0, None, "", 0.0, 0.0, 0.0, False,
            RESOURCES._capture_pending_config(
                host.printer.lookup_object("configfile")),
            copy.deepcopy(host.bed_mesh.pmgr.profiles),
            copy.deepcopy(host.params.variables))

    def test_mesh_calibration_leaves_nothing_for_the_next_save_config(self):
        _module, configfile = _klipper_configfile()
        configfile.set("bed_mesh auto", "points", "\n0.1, 0.2\n0.3, 0.4")
        configfile.save_config_pending = False
        configfile.status_save_pending = {}
        host = self._host(configfile)
        snapshot = self._snapshot(host)
        before = configfile._build_config_string(configfile.autosave)

        # What a mesh calibration does while the UI later says DON'T SAVE.
        configfile.set("bed_mesh auto_prev", "points", "\n0.1, 0.2\n0.3, 0.4")
        configfile.set("bed_mesh auto", "points", "\n0.9, 0.9\n0.9, 0.9")
        host.bed_mesh.pmgr.profiles = dict(
            host.bed_mesh.pmgr.profiles,
            auto={"points": [[0.9, 0.9], [0.9, 0.9]]},
            auto_prev={"points": [[0.1, 0.2], [0.3, 0.4]]})
        with self.assertRaisesRegex(
                RuntimeError,
                "pending SAVE_CONFIG changes; bed mesh profiles"):
            snapshot.verify(host, None, False)

        snapshot.restore(host, None, False)
        snapshot.verify(host, None, False)

        self.assertEqual(
            configfile._build_config_string(configfile.autosave), before)
        self.assertFalse(configfile.get_status(0.0)["save_config_pending"])
        self.assertEqual(
            configfile.get_status(0.0)["save_config_pending_items"], {})
        self.assertEqual(
            host.bed_mesh.pmgr.profiles,
            {"auto": {"points": [[0.1, 0.2], [0.3, 0.4]]}})

    def test_verification_names_a_persistent_mod_parameter_change(self):
        _module, configfile = _klipper_configfile()
        host = self._host(configfile)
        snapshot = self._snapshot(host)
        host.params.variables["z_offset"] = -0.25

        snapshot.restore(host, None, False)
        with self.assertRaisesRegex(
                RuntimeError, "Cleanup did not restore mod parameters "
                "z_offset"):
            snapshot.verify(host, None, False)

    def test_hardware_verification_reobserves_offset_mesh_and_heaters(self):
        _module, configfile = _klipper_configfile()
        host = self._host(configfile)
        snapshot = self._snapshot(host)
        status = {
            "gcode": {"homing_origin": [0.0, 0.0, 0.0]},
            "mesh": {"profile_name": ""},
            "extruder": {"target": 0.0},
            "bed": {"target": 0.0},
        }

        def reader(key):
            return type("Status", (), {
                "get_status": lambda self, eventtime: status[key]})()

        host.gcode_move = reader("gcode")
        host.bed_mesh.get_status = lambda eventtime: status["mesh"]
        host.bed_mesh.z_mesh = None
        host.extruder = reader("extruder")
        host.heater_bed = reader("bed")
        reactor = type("Reactor", (), {"monotonic": lambda self: 1.0})()
        snapshot.verify(host, reactor, True)

        status["gcode"]["homing_origin"][2] = -0.2
        status["bed"]["target"] = 60.0
        with self.assertRaisesRegex(
                RuntimeError, "runtime Z offset; heater targets"):
            snapshot.verify(host, reactor, True)


class CalibrationResultTest(unittest.TestCase):
    def _run(self, results=(), error=None, cancelled=False):
        calibration = type("Calibration", (), {})()
        calibration.calibration_results = list(results)
        calibration.calibration_error = error
        calibration.calibration_cancelled = cancelled
        calibration.calibration_mesh = [[0.1, 0.2], [0.3, 0.4]]
        settings = {"screws_tilt_adjust": {
            "screw1": [1.0, 2.0], "screw1_name": "rear left",
            "screw2": [3.0, 4.0], "screw2_name": "rear right",
            "screw3": [5.0, 6.0], "screw3_name": "front left",
            "speed": 50.0,
        }}
        configfile = type("ConfigFile", (), {
            "get_status": lambda self, eventtime: {"settings": settings}})()
        host = type("Host", (), {
            "reactor": type("Reactor", (), {
                "monotonic": lambda self: 1.0})(),
            "printer": type("Printer", (), {
                "lookup_object": lambda self, name: configfile})(),
            "feature_manager": type("Features", (), {
                "get": lambda self, name: calibration})(),
            "renderer": type("Renderer", (), {
                "_buttons": {"cal.mesh.discard": ()}})(),
        })()
        return UI_TEST.UITestRun(host)

    def test_screws_require_every_configured_screw_and_one_base(self):
        base = {"name": "rear left", "direction": "BASE", "turns": "-"}
        right = {"name": "rear right", "direction": "CW", "turns": "00:15"}
        front = {"name": "front left", "direction": "CCW", "turns": "00:05"}

        run = self._run([base, right, front])
        run.scenarios._validate_screws()
        self.assertEqual(run.test_results["screws"], [base, right, front])

        with self.assertRaisesRegex(RuntimeError, "2 of 3 screws"):
            self._run([base, right]).scenarios._validate_screws()
        with self.assertRaisesRegex(RuntimeError, "single base"):
            self._run([right, right, front]).scenarios._validate_screws()

    def test_error_or_cancel_result_page_is_not_a_calibration_result(self):
        for run, message in (
                (self._run(error="Probe triggered prior to movement"),
                 "Calibration failed: Probe triggered prior to movement"),
                (self._run(cancelled=True), "Calibration was cancelled")):
            with self.assertRaisesRegex(RuntimeError, message):
                run.scenarios._validate_screws()
            with self.assertRaisesRegex(RuntimeError, message):
                run.scenarios._validate_mesh()

    def test_a_failed_print_is_not_a_completed_print(self):
        status = {"state": "error"}
        host = type("Host", (), {})()
        host.reactor = type("Reactor", (), {
            "monotonic": lambda self: 1.0})()
        host.print_stats = type("Stats", (), {
            "get_status": lambda self, eventtime: dict(status)})()
        host.virtual_sdcard = type("SD", (), {
            "is_active": lambda self: False})()
        host.print_state = FEATHER.PrintState.IDLE
        host._current_dialog = lambda: FEATHER.ScreenDialog.MESSAGE
        host.renderer = type("Renderer", (), {
            "shown_actions": lambda self: {"message.ok"}})()
        run = UI_TEST.UITestRun(host)

        with self.assertRaisesRegex(RuntimeError, "ended with state error"):
            run.scenarios._context_print_complete()
        status["state"] = "standby"
        self.assertFalse(run.scenarios._context_print_complete())
        status["state"] = "complete"
        self.assertTrue(run.scenarios._context_print_complete())


class ContextPrintFixtureTest(unittest.TestCase):
    """The model fixture is only useful if it is fully parameterised."""

    def _profiles(self):
        path = (PLUGINS / "feather_ui_test" / "fixtures"
                / "context_print_profiles.json")
        return json.loads(path.read_text(encoding="utf-8"))

    def test_every_shipped_profile_resolves_the_whole_template(self):
        for material in self._profiles():
            gcode = RESOURCES.load_context_print_gcode(material)
            self.assertNotRegex(gcode, r"@[A-Z_]+@")
            self.assertIn("START_PRINT ", gcode)

    def test_profile_values_reach_the_commands_that_use_them(self):
        # What matters is which profile field lands in which parameter - a
        # transposed pair would print at the wrong temperature or retract by a
        # speed. Expectations are derived from the shipped profile so this
        # protects the mapping instead of restating the JSON. Flow and fan also
        # change unit on the way in: ratio -> M221 percent, ratio -> M106 PWM.
        for material, profile in self._profiles().items():
            gcode = RESOURCES.load_context_print_gcode(material)
            self.assertIn(
                "START_PRINT EXTRUDER_TEMP=%g BED_TEMP=%g" % (
                    float(profile["nozzle_initial"]),
                    float(profile["bed_initial"])), gcode)
            self.assertIn(
                "SET_RETRACTION RETRACT_LENGTH=%g RETRACT_SPEED=%g "
                "UNRETRACT_EXTRA_LENGTH=0 UNRETRACT_SPEED=%g" % (
                    float(profile["retract_length"]),
                    float(profile["retract_speed"]),
                    float(profile["unretract_speed"])), gcode)
            self.assertIn(
                "M221 S%g" % (float(profile["flow_ratio"]) * 100.0), gcode)
            self.assertIn(
                "M106 S%g" % round(float(profile["fan_speed"]) * 255.0), gcode)

    def test_recovery_checkpoint_interrupts_the_middle_of_the_model(self):
        # Resurrection is only exercised meaningfully if the interrupted print
        # has both deposited layers to restore onto and layers left to finish.
        gcode = RESOURCES.load_context_print_gcode("PLA")
        total = int(re.search(r"TOTAL_LAYER=(\d+)", gcode).group(1))
        layers = [
            (int(match.group(1)), match.start())
            for match in re.finditer(r"CURRENT_LAYER=(\d+)", gcode)]
        self.assertEqual([number for number, _ in layers],
                         list(range(1, total + 1)))
        pause = gcode.index("\nPAUSE\n")
        before = [number for number, offset in layers if offset < pause]
        self.assertGreater(len(before), 1)
        self.assertLess(max(before), total)
        # "Around the middle" keeps the restored print long enough to film.
        self.assertAlmostEqual(max(before), total / 2.0, delta=2.0)
        self.assertEqual(gcode.count("\nPAUSE\n"), 1)

    def test_unknown_material_fails_instead_of_printing_something_else(self):
        with self.assertRaises(RuntimeError) as raised:
            RESOURCES.load_context_print_gcode("UNOBTAINIUM")
        self.assertIn("UNOBTAINIUM", str(raised.exception))

    def test_incomplete_profile_names_the_missing_fields(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = pathlib.Path(temporary)
            (directory / "context_print_profiles.json").write_text(
                json.dumps({"PLA": {"nozzle": 220}}), encoding="utf-8")
            (directory / "context_recovery_open_box.gcode").write_text(
                "G4 P1\n", encoding="utf-8")
            with mock.patch.object(RESOURCES, "_FIXTURE_DIR", str(directory)):
                with self.assertRaises(RuntimeError) as raised:
                    RESOURCES.load_context_print_gcode("PLA")
        message = str(raised.exception)
        self.assertIn("bed_initial", message)
        self.assertIn("fan_speed", message)
        self.assertNotIn("nozzle,", message)

    def test_template_token_without_a_profile_field_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = pathlib.Path(temporary)
            (directory / "context_print_profiles.json").write_text(
                json.dumps({"PLA": dict(
                    (field, 1) for field in
                    RESOURCES._CONTEXT_PRINT_FIELDS)}), encoding="utf-8")
            (directory / "context_recovery_open_box.gcode").write_text(
                "START_PRINT EXTRUDER_TEMP=@NOZZLE_INITIAL@ "
                "BED_TEMP=@BED_INITIAL@\nM104 S@NOZZLE@\nM140 S@BED@\n"
                "M221 S@FLOW_PERCENT@\nM106 S@FAN_PWM@\n"
                "SET_PRESSURE_ADVANCE ADVANCE=@PRESSURE_ADVANCE@\n"
                "SET_RETRACTION RETRACT_LENGTH=@RETRACT_LENGTH@ "
                "RETRACT_SPEED=@RETRACT_SPEED@ "
                "UNRETRACT_SPEED=@UNRETRACT_SPEED@\n"
                "M104 S@CHAMBER@\n", encoding="utf-8")
            with mock.patch.object(RESOURCES, "_FIXTURE_DIR", str(directory)):
                with self.assertRaises(RuntimeError) as raised:
                    RESOURCES.load_context_print_gcode("PLA")
        self.assertIn("unresolved", str(raised.exception))

    def test_template_missing_a_parameter_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = pathlib.Path(temporary)
            (directory / "context_print_profiles.json").write_text(
                json.dumps({"PLA": dict(
                    (field, 1) for field in
                    RESOURCES._CONTEXT_PRINT_FIELDS)}), encoding="utf-8")
            (directory / "context_recovery_open_box.gcode").write_text(
                "START_PRINT EXTRUDER_TEMP=@NOZZLE_INITIAL@\n",
                encoding="utf-8")
            with mock.patch.object(RESOURCES, "_FIXTURE_DIR", str(directory)):
                with self.assertRaisesRegex(
                        RuntimeError, r"missing @[A-Z_]+@"):
                    RESOURCES.load_context_print_gcode("PLA")


class PrintTuningCaptureTest(unittest.TestCase):
    """The fixture overwrites tuning, so it must be restorable first."""

    @staticmethod
    def _host(pressure_advance=0.04, retraction=None, extrude_factor=1.0):
        host = type("Host", (), {})()
        host.commands = []
        host.extruder = type("Extruder", (), {
            "get_status": lambda self, eventtime: {
                "pressure_advance": pressure_advance},
        })()
        host.gcode_move = type("GcodeMove", (), {
            "get_status": lambda self, eventtime: {
                "extrude_factor": extrude_factor},
        })()
        host.printer = type("Printer", (), {
            "lookup_object": lambda self, name, default=None: retraction,
        })()
        host._run_script = lambda command: host.commands.append(command)
        return host

    @staticmethod
    def _retraction(**overrides):
        status = {
            "retract_length": 0.5, "retract_speed": 30,
            "unretract_extra_length": 0, "unretract_speed": 25,
        }
        status.update(overrides)
        return type("Retraction", (), {
            "get_status": lambda self, eventtime: dict(status),
        })()

    def test_capture_returns_floats_for_every_restored_setting(self):
        host = self._host(retraction=self._retraction(), extrude_factor=0.95)
        tuning = RESOURCES.capture_print_tuning(host, 1.0)
        self.assertEqual(tuning, {
            "pressure_advance": 0.04, "retract_length": 0.5,
            "retract_speed": 30.0, "unretract_extra_length": 0.0,
            "unretract_speed": 25.0, "extrude_factor": 0.95,
        })
        for value in tuning.values():
            self.assertIsInstance(value, float)

    def test_capture_refuses_a_printer_without_firmware_retraction(self):
        with self.assertRaises(RuntimeError):
            RESOURCES.capture_print_tuning(self._host(retraction=None), 1.0)

    def test_capture_refuses_values_it_could_not_restore(self):
        for overrides in ({"retract_speed": None},
                          {"unretract_speed": float("nan")},
                          {"retract_length": float("inf")}):
            host = self._host(retraction=self._retraction(**overrides))
            with self.assertRaises(RuntimeError):
                RESOURCES.capture_print_tuning(host, 1.0)
        for factor in (None, 0.0, -1.0):
            host = self._host(
                retraction=self._retraction(), extrude_factor=factor)
            with self.assertRaises(RuntimeError):
                RESOURCES.capture_print_tuning(host, 1.0)

    def test_restore_replays_the_captured_values(self):
        # The fixture G-code sets flow with M221 and only END_PRINT -> _STOP
        # brings it back, so an interrupted run depends on this restore.
        host = self._host(retraction=self._retraction(), extrude_factor=0.95)
        RESOURCES._restore_print_tuning(
            host, RESOURCES.capture_print_tuning(host, 1.0))
        self.assertEqual(host.commands, [
            "SET_PRESSURE_ADVANCE ADVANCE=0.04\n"
            "SET_RETRACTION RETRACT_LENGTH=0.5 RETRACT_SPEED=30 "
            "UNRETRACT_EXTRA_LENGTH=0 UNRETRACT_SPEED=25\n"
            "M221 S95",
        ])


class ContextManagerFixture:
    def __init__(self):
        self.status = self._raw({
            "contexts": [], "context_path": [], "current_state": None,
            "cancel_available": False, "cancel_pending": False,
            "cancel_target": {"type": None, "name": None, "mode": None},
            "cancel_blocker": {"type": None, "name": None},
        })
        self.original_calls = 0

    def _changed(self):
        self.original_calls += 1

    def get_status(self, eventtime):
        return dict(self.status)

    @staticmethod
    def _raw(snapshot):
        contexts = []
        for index, frame in enumerate(snapshot["contexts"], 100):
            value = dict(frame)
            value["id"] = index
            contexts.append(value)
        target = snapshot["cancel_target"]
        blocker = snapshot["cancel_blocker"]
        return {
            "contexts": contexts,
            "context_path": tuple(snapshot["context_path"]),
            "current_state": snapshot["current_state"],
            "cancel_available": snapshot["cancel_available"],
            "cancel_pending": snapshot["cancel_pending"],
            "cancel_request_id": 700,
            "cancel_target_id": 101 if target["type"] else None,
            "cancel_target_type": target["type"],
            "cancel_target_name": target["name"],
            "cancel_target_mode": target["mode"],
            "cancel_blocker_id": 102 if blocker["type"] else None,
            "cancel_blocker_type": blocker["type"],
            "cancel_blocker_name": blocker["name"],
            "revision": 999,
        }

    def emit(self, snapshot):
        self.status = self._raw(snapshot)
        self._changed()


class OperationContextRecorderTest(unittest.TestCase):
    def _record(self, fixture, variants):
        manager = ContextManagerFixture()
        recorder = CONTEXT_FIXTURES.OperationContextRecorder(manager)
        recorder.attach()
        recorder.start_scenario("fixture", (fixture,))
        expected = CONTEXT_FIXTURES.expand_events(
            CONTEXT_FIXTURES.FIXTURES[fixture], variants)
        for snapshot in expected:
            manager.emit(snapshot)
        result = recorder.finish_scenario()
        recorder.detach()
        return manager, recorder, result

    def test_records_nested_stack_and_ignores_dynamic_fields(self):
        manager, recorder, result = self._record(
            "mesh_clean", ("NONE", "HEATING", "COOLING"))

        self.assertTrue(result["passed"])
        self.assertEqual(result["temperature_variants"],
                         ["NONE", "HEATING", "COOLING"])
        nested = next(snapshot for snapshot in result["actual"]
                      if len(snapshot["contexts"]) == 3)
        self.assertEqual([frame["type"] for frame in nested["contexts"]],
                         ["auto_bed_level", "bed_level", "nozzle_clean"])
        self.assertEqual(manager.original_calls, len(result["actual"]))
        self.assertNotIn("_changed", manager.__dict__)
        self.assertTrue(recorder.report()["passed"])

    def test_sealing_contexts_match_actual_operation_manager_transitions(self):
        from tests.test_operation_context import FakeCommand

        for fixture, clean_sealed, final_sealed in (
                ("mesh", False, False), ("mesh", True, False),
                ("kamp", False, False), ("kamp", True, False),
                ("kamp", False, True), ("kamp", True, True),
                ("resume", False, False), ("resume", False, True)):
            with self.subTest(fixture=fixture, clean=clean_sealed,
                              final=final_sealed):
                manager = load_repository_context_registry(FakePrinter())
                recorder = CONTEXT_FIXTURES.OperationContextRecorder(manager)
                recorder.attach()
                choices = {
                    "mesh": ("mesh_clean", "mesh_clean_sealed", "mesh_skip_clean"),
                    "kamp": ("print_kamp", "print_kamp_clean_sealed",
                             "print_kamp_final_sealed", "print_kamp_both_sealed"),
                    "resume": ("print_mesh_resume", "print_mesh_resume_sealed"),
                }[fixture]
                recorder.start_scenario(fixture, choices)

                def begin(kind):
                    manager.cmd_CONTEXT_BEGIN(FakeCommand(TYPE=kind))

                def state(name):
                    manager.cmd_CONTEXT_STATE(FakeCommand(NAME=name))

                def end():
                    manager.cmd_CONTEXT_END(FakeCommand())

                def heat(sealed, direction="HEATING"):
                    if sealed:
                        begin("nozzle_seal")
                    manager.cmd_CONTEXT_STATE(FakeCommand(
                        NAME=direction + " NOZZLE", TEMPORARY=1))
                    manager.cmd_CONTEXT_STATE(FakeCommand(RESTORE=1))
                    if sealed:
                        end()

                def clean():
                    begin("nozzle_clean")
                    state("HEATING")
                    heat(clean_sealed)
                    state("PREPARING TO CLEAN")
                    state("CLEANING")
                    heat(False, "COOLING")
                    state("FINISHING")
                    end()

                if fixture == "mesh":
                    begin("auto_bed_level")
                    begin("bed_level")
                    clean()
                    state("LEVELING")
                    state("FINISHING")
                    end()
                    state("FINISHING")
                    end()
                else:
                    begin("print")
                    state("LEVELING")
                    if fixture == "kamp":
                        begin("kamp")
                        clean()
                        state("LEVELING")
                        end()
                        state("PARKING")
                    else:
                        state("USING LOADED PROFILE")
                        state("PARKING")
                        heat(False)
                        begin("mesh_validation")
                        state("CHECKING MESH")
                        end()
                        state("RESUMING HEAT")
                    heat(final_sealed)
                    state("PRIMING")
                    state("PRINTING")
                    if fixture == "resume":
                        begin("resume")
                        heat(False)
                        end()
                    manager.cmd_CONTEXT_RESET(FakeCommand())

                result = recorder.finish_scenario()
                recorder.detach()
                self.assertTrue(result["passed"])
                actual = result["actual"]
                seals = [snapshot for snapshot in actual
                         if snapshot["contexts"]
                         and snapshot["contexts"][-1]["type"] == "nozzle_seal"]
                self.assertEqual(len(seals), 3 * (
                    int(clean_sealed) + int(final_sealed)))
                for snapshot in seals:
                    self.assertTrue(snapshot["cancel_available"])
                    self.assertEqual(snapshot["cancel_target"]["type"],
                                     "auto_bed_level" if fixture == "mesh" else "print")

    def test_all_temperature_boundary_variants_are_exact(self):
        self.assertEqual(
            CONTEXT_FIXTURES.temperature_variant(199.9, 200, 205),
            "HEATING")
        self.assertEqual(
            CONTEXT_FIXTURES.temperature_variant(205.1, 200, 205),
            "COOLING")
        self.assertEqual(
            CONTEXT_FIXTURES.temperature_variant(200, 200, 205), "NONE")
        self.assertEqual(
            CONTEXT_FIXTURES.temperature_variant(205, 200, 205), "NONE")
        for variant in CONTEXT_FIXTURES.WAIT_VARIANTS:
            with self.subTest(variant=variant):
                _manager, _recorder, result = self._record(
                    "screws", (variant,))
                self.assertEqual(result["temperature_variants"], [variant])

    def test_late_print_kamp_variant_matches_exact_trace(self):
        manager = ContextManagerFixture()
        recorder = CONTEXT_FIXTURES.OperationContextRecorder(manager)
        recorder.attach()
        recorder.start_scenario("print_kamp", ("print_kamp",))
        expected = CONTEXT_FIXTURES.expand_events(
            CONTEXT_FIXTURES.PRINT_KAMP, ("NONE",) * 5,
            optional_variants=(False, False))
        for snapshot in expected:
            manager.emit(snapshot)

        result = recorder.finish_scenario()
        recorder.detach()

        self.assertTrue(result["passed"])
        self.assertEqual(result["variant"],
                         "SKIP_HOMING,SKIP_HOMING,NONE,NONE,NONE,NONE,NONE")
        self.assertEqual(result["expected"], expected)

    def test_print_mesh_resume_accepts_the_trace_recorded_on_the_printer(self):
        # Recorded on the FF5M: the UI resume opens and closes RESUME's own
        # context after printing has started.
        actual = json.loads(
            (ROOT / "tests" / "fixtures" / "print_mesh_resume_trace.json")
            .read_text(encoding="utf-8"))
        manager = ContextManagerFixture()
        recorder = CONTEXT_FIXTURES.OperationContextRecorder(manager)
        recorder.attach()
        recorder.start_scenario("print_mesh_resume", ("print_mesh_resume",))
        for snapshot in actual:
            manager.emit(snapshot)

        result = recorder.finish_scenario()
        recorder.detach()

        self.assertTrue(result["passed"], result.get("diagnostic"))
        self.assertEqual(result["expected"], actual)

    def test_late_print_kamp_mismatch_keeps_nearest_variant(self):
        manager = ContextManagerFixture()
        recorder = CONTEXT_FIXTURES.OperationContextRecorder(manager)
        recorder.attach()
        recorder.start_scenario("print_kamp", ("print_kamp",))
        expected = CONTEXT_FIXTURES.expand_events(
            CONTEXT_FIXTURES.PRINT_KAMP, ("NONE",) * 5,
            optional_variants=(False, False))
        for snapshot in expected[:-1]:
            manager.emit(snapshot)

        with self.assertRaisesRegex(
                CONTEXT_FIXTURES.FixtureMismatch,
                "final operation stack is not empty"):
            recorder.finish_scenario()
        recorder.detach()

        result = recorder.results[-1]
        self.assertEqual(result["variant"],
                         "SKIP_HOMING,SKIP_HOMING,NONE,NONE,NONE,NONE,NONE")
        self.assertEqual(result["expected"], expected)
        self.assertIn("trace length differs: expected=15 actual=14",
                      result["diagnostic"])

    def test_optional_homing_matches_both_real_helper_outcomes(self):
        candidates = dict((variant, expected)
                          for variant, expected, _choices
                          in CONTEXT_FIXTURES.exact_variants("screws"))
        self.assertIn("HOMING,NONE", candidates)
        self.assertIn("SKIP_HOMING,NONE", candidates)
        homed = candidates["HOMING,NONE"]
        skipped = candidates["SKIP_HOMING,NONE"]
        self.assertTrue(any(
            snapshot["current_state"] == "HOMING" for snapshot in homed))
        self.assertFalse(any(
            snapshot["current_state"] == "HOMING" for snapshot in skipped))
        self.assertEqual(
            [snapshot["current_state"] for snapshot in skipped],
            [None, "HEATING", "PROBING", None])

    def test_mismatch_reports_first_exact_difference_and_final_stack(self):
        manager = ContextManagerFixture()
        recorder = CONTEXT_FIXTURES.OperationContextRecorder(manager)
        recorder.attach()
        recorder.start_scenario("screws", ("screws",))
        events = CONTEXT_FIXTURES.expand_events(
            CONTEXT_FIXTURES.SCREWS, ("NONE",))
        for snapshot in events[:-1]:
            manager.emit(snapshot)

        with self.assertRaisesRegex(
                CONTEXT_FIXTURES.FixtureMismatch,
                "final operation stack is not empty"):
            recorder.finish_scenario()
        self.assertFalse(recorder.report()["passed"])
        recorder.detach()

    def test_wrapper_restores_external_instance_state_on_exception_and_abort(self):
        manager = ContextManagerFixture()
        calls = []

        def external_changed():
            calls.append("external")
            raise RuntimeError("original failed")

        manager._changed = external_changed
        recorder = CONTEXT_FIXTURES.OperationContextRecorder(manager)
        recorder.attach()
        recorder.start_scenario("none", ("none",))
        with self.assertRaisesRegex(RuntimeError, "original failed"):
            manager._changed()
        self.assertEqual(len(recorder._trace), 1)
        recorder.abort_active("aborted")
        recorder.detach()

        self.assertIs(manager._changed, external_changed)
        self.assertEqual(calls, ["external"])
        self.assertEqual(recorder.results[0]["diagnostic"], "aborted")

    def test_transition_between_scenarios_is_a_fail_closed_leak(self):
        manager = ContextManagerFixture()
        recorder = CONTEXT_FIXTURES.OperationContextRecorder(manager)
        recorder.attach()
        manager.emit(CONTEXT_FIXTURES.expand_events(
            CONTEXT_FIXTURES.SCREWS, ("NONE",))[-1])

        with self.assertRaisesRegex(
                CONTEXT_FIXTURES.FixtureMismatch,
                "transitions occurred between scenarios"):
            recorder.start_scenario("next", ("none",))

        self.assertFalse(recorder.results[0]["passed"])
        recorder.detach()

    def test_feature_deactivation_restores_changed_wrapper(self):
        manager = ContextManagerFixture()
        feature = UI_TEST.UITestRun(type("Host", (), {})())
        feature.context_recorder = CONTEXT_FIXTURES.OperationContextRecorder(
            manager)
        feature.context_recorder.attach()
        feature.context_recorder.start_scenario("none", ("none",))

        feature.deactivate()

        self.assertFalse(feature.context_recorder.attached)
        self.assertNotIn("_changed", manager.__dict__)
        self.assertEqual(
            feature.context_recorder.results[0]["diagnostic"],
            "feature deactivated")


class LeakSuiteTest(unittest.TestCase):
    """SUITE=LEAK: the UI steps twice, and the second pass must leave the UI holding no more than the first."""

    def setUp(self):
        self.run = UI_TEST.UITestRun(object())
        self.steps = self.run.scenarios.build_steps("LEAK")

    def call(self, label):
        step = next(step for step in self.steps if step["label"] == label)
        step["callback"]()

    def test_the_ui_steps_run_twice_with_the_check_between_and_after(self):
        ui = [step for step in UI_TEST.UITestRun(object()).scenarios.build_steps("UI") if step.get("phase") == "ui"]
        leak = [step for step in self.steps if step.get("phase") == "leak"]
        labels = [step["label"] for step in leak]
        baseline, verify = labels.index("leak-baseline"), labels.index("leak-verify")
        first, second = leak[1:baseline], leak[baseline + 1:verify]
        self.assertEqual(labels[0], "leak-context-start")
        self.assertEqual(labels[verify + 1:], ["leak-context-verify"])
        ui_body = ui[1:-1]  # without the ui phase's own context start and verify
        self.assertEqual([(step["kind"], step["label"]) for step in first],
                         [(step["kind"], step["label"]) for step in ui_body])
        self.assertEqual([(step["kind"], step["label"]) for step in second],
                         [(step["kind"], "again-" + step["label"]) for step in ui_body])
        self.assertEqual([step.get("action") for step in second], [step.get("action") for step in ui_body])

    def test_the_leak_suite_is_nonphysical_like_the_ui_suite(self):
        self.run.running, self.run.finalizing = True, False
        for phase, reasons in (("leak", ()), ("ui", ()), ("motion", ("ui-test",))):
            self.run.phase = phase
            self.assertEqual(self.run.safety_active_reasons(1.0), reasons, phase)

    def test_nodes_kept_after_the_baseline_fail_the_check_and_are_recorded(self):
        from ui import Text

        with tempfile.TemporaryDirectory() as directory:
            self.run.worker = mock.Mock(run_directory=directory)
            self.call("leak-baseline")
            kept = [Text("kept %d" % index) for index in range(3)]
            with self.assertRaisesRegex(RuntimeError, "nodes"):
                self.call("leak-verify")
            record = json.loads(pathlib.Path(directory, "leak.json").read_text())
        before, after = record["grown"]["nodes"]
        self.assertEqual(after - before, len(kept))
        self.assertEqual(record["first_pass"]["nodes"], before)
        self.assertEqual(record["second_pass"]["nodes"], after)

    def test_a_pass_that_releases_what_it_built_passes(self):
        from ui import Text

        with tempfile.TemporaryDirectory() as directory:
            self.run.worker = mock.Mock(run_directory=directory)
            self.call("leak-baseline")
            built = [Text("released %d" % index) for index in range(3)]
            del built
            self.call("leak-verify")
            record = json.loads(pathlib.Path(directory, "leak.json").read_text())
        self.assertEqual(record["grown"], {})


class OperationContextScreensTest(unittest.TestCase):
    """The operation-context captures put the real screen in the state the label names."""

    def setUp(self):
        from tests.test_feather_screen_loop import home_controller

        self.host = home_controller()
        self.host.extruder.heater = object()
        self.host.heating_materials = ("PLA",)
        self.scenarios = SCENARIOS.ScenarioCatalog(type("Run", (), {"host": self.host, "material": None})())

    def render(self, context_type, state, observe):
        specification = next(item for item in CONTEXT_FIXTURES.VISUAL_CONTEXTS if item["type"] == context_type)
        operation = self.scenarios._operation_context_snapshot(specification, state)
        seen = []
        self.scenarios._show = lambda page, content=None: seen.append((page, observe()))
        if context_type == "filament":
            self.scenarios._render_operation_filament(operation, state)
        else:
            self.scenarios._render_operation_print(operation, specification["surface"], state)
        return seen[0]

    def test_an_executing_filament_action_shows_the_loader_a_running_action_shows(self):
        page, covering = self.render("filament", "EXECUTING ACTION", self.host._state_screen)

        self.assertEqual(page, FEATHER.ScreenPage.FILAMENT_ACTION)
        self.assertEqual(covering.title, state_ui.LOADER_TITLE)
        self.assertEqual(covering.values[state_ui.LoaderState.MESSAGE], "LOAD FILAMENT...")
        self.assertIsNone(getattr(self.host, "busy_message", None))
        self.assertIsNone(self.render("filament", "SELECT ACTION", self.host._state_screen)[1])

    def test_the_printing_context_shows_the_progress_of_a_started_print(self):
        # On the printer the start macro of the idle printer has not started a print.
        self.host.start_print_macro = type("Macro", (), {"variables": {"print_started": False}})()

        page, (progress, (elapsed, remaining, layer, height)) = self.render(
            "print", "PRINTING", lambda: self.host._current_print_progress_values(0.0))

        self.assertEqual(page, FEATHER.ScreenPage.PRINTING)
        # Layer 12 of 80 is 15 %, and the progress agrees with it.
        self.assertEqual((progress, layer), (15, "12 / 80"))
        self.assertFalse(self.host.start_print_macro.variables["print_started"])


if __name__ == "__main__":
    unittest.main()
