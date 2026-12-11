## Tests for the temporary passive reactor monitor.

import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / ".py" / "klipper" / "plugins"))

from feather.reactor_monitor import ReactorMonitor


class ReactorMonitorTest(unittest.TestCase):
    def test_schedule_is_absolute_and_records_missed_deadlines(self):
        reactor = mock.Mock()
        reactor.monotonic.return_value = 10.0
        monitor = ReactorMonitor(reactor)
        callback, deadline = reactor.register_timer.call_args[0]
        self.assertAlmostEqual(deadline, 10.1)
        for now, expected in ((10.102, 10.2), (10.452, 10.5), (10.503, 10.6)):
            reactor.monotonic.return_value = now
            self.assertAlmostEqual(callback(0), expected)
        self.assertEqual(monitor.samples, 3)
        self.assertEqual(monitor.missed, 2)
        self.assertAlmostEqual(monitor.max_lag, 252.0)
        self.assertIn("missed=2", monitor.summary())
        self.assertEqual(len(monitor.histogram), 1001)
        monitor.stop()
        monitor.stop()
        reactor.unregister_timer.assert_called_once_with(reactor.register_timer.return_value)

    def test_overflow_bucket_keeps_exact_max_without_growing_memory(self):
        reactor = mock.Mock()
        reactor.monotonic.return_value = 0.0
        monitor = ReactorMonitor(reactor)
        self.assertEqual(monitor._percentile(99), "--")
        reactor.monotonic.return_value = 2.35
        monitor._tick(0)
        self.assertEqual(monitor._percentile(99), ">=1000")
        self.assertAlmostEqual(monitor.max_lag, 2250.0)
        self.assertEqual(len(monitor.histogram), 1001)


if __name__ == "__main__":
    unittest.main()
