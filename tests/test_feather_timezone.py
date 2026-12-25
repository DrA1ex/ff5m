## System timezone command and notification contracts.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.test_timezone import SystemTimeFixture, WINTER


class FeatherTimezoneTest(SystemTimeFixture, unittest.TestCase):
    def test_feather_clock_updates_on_the_event_without_waiting_for_a_timer(self):
        from tests.test_feather_screen import FEATHER, DeferredReactor, StatusObject
        from tests.feather_render_test_helper import RenderCapture, RenderFrame

        reactor = self.printer.reactor = DeferredReactor()
        reactor.mutex = threading.RLock
        reactor.register_async_callback = reactor.register_callback
        config = SimpleNamespace(
            get_printer=lambda: self.printer,
            get_prefix_sections=lambda prefix: [],
            get=lambda name, default=None: str(self.root / "history.json") if name == "print_history_path" else default,
            getboolean=lambda name, default: default,
            getfloat=lambda name, default, **kwargs: default)
        screen = FEATHER.FeatherScreen(config)
        self.addCleanup(screen.file_worker.stop)
        screen.print_state = FEATHER.PrintState.IDLE
        screen.extruder = StatusObject({"temperature": 20., "target": 0.})
        screen.heater_bed = StatusObject({"temperature": 21., "target": 0.})
        screen.toolhead = StatusObject({"homed_axes": ""})
        screen.network_status = {}
        screen.last_job_name = "NONE"
        screen._current_material = lambda: "PLA"
        screen._last_dashboard = None
        capture = RenderCapture(screen.renderer)
        real_strftime = time.strftime

        # Only freeze the wall clock. libc performs the real zone conversion.
        with mock.patch.object(time, "strftime", side_effect=lambda fmt, when=None: real_strftime(
                fmt, time.localtime(WINTER) if when is None else when)):
            screen._render_screen()
            self.assertEqual(screen._last_dashboard.clock, "13:00")
            self.printer.command('SET_TIMEZONE ZONE="America/Los_Angeles"')
            self.assertEqual(screen._last_dashboard.clock, "04:00")
            self.assertTrue(RenderFrame(capture.batches[-1], screen.renderer).has_text("04:00"))
            self.printer.command("SET_TIMEZONE ZONE=UTC+5:30")
            self.assertEqual(screen._last_dashboard.clock, "17:30")
            self.assertTrue(RenderFrame(capture.batches[-1], screen.renderer).has_text("17:30"))

            screen.page = FEATHER.ScreenPage.MAIN_MENU
            frame_count = len(capture.batches)
            self.printer.command("SET_TIMEZONE ZONE=Europe/Berlin")
            self.assertEqual(len(capture.batches), frame_count)

if __name__ == "__main__":
    unittest.main()
