## Temporary passive reactor monitor for on-printer A/B measurements.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import time


class ReactorMonitor:
    INTERVAL = 0.1
    MAX_BUCKET = 1000

    def __init__(self, reactor):
        self.reactor = reactor
        self.started = reactor.monotonic()
        self.cpu_start = time.thread_time()
        self.deadline = self.started + self.INTERVAL
        self.samples = self.missed = 0
        self.total_lag = self.max_lag = 0.0
        # Bounded 1 ms buckets; no allocation proportional to run duration.
        self.histogram = [0] * (self.MAX_BUCKET + 1)
        self.timer = reactor.register_timer(self._tick, self.deadline)

    def _tick(self, _eventtime):
        now = self.reactor.monotonic()
        lag = max(0.0, now - self.deadline)
        skipped = int(lag / self.INTERVAL)
        self.deadline += (skipped + 1) * self.INTERVAL
        ms = lag * 1000.0
        self.samples += 1
        self.missed += skipped
        self.total_lag += ms
        self.max_lag = max(self.max_lag, ms)
        self.histogram[min(int(ms), self.MAX_BUCKET)] += 1
        return self.deadline

    def _percentile(self, percent):
        if not self.samples:
            return "--"
        target = (self.samples * percent + 99) // 100
        count = 0
        for bucket, n in enumerate(self.histogram):
            count += n
            if count >= target:
                if bucket == self.MAX_BUCKET:
                    return ">=%d" % bucket
                return "<%d" % (bucket + 1)
        return "--"

    def summary(self):
        elapsed = self.reactor.monotonic() - self.started
        cpu = time.thread_time() - self.cpu_start
        return ("Feather reactor: %.1f s, samples=%d, missed=%d, "
                "lag ms avg=%.3f p95=%s p99=%s max=%.3f, "
                "main-thread CPU=%.3f s (%.2f%%)" %
                (elapsed, self.samples, self.missed,
                 self.total_lag / max(1, self.samples),
                 self._percentile(95), self._percentile(99), self.max_lag,
                 cpu, 100 * cpu / max(0.001, elapsed)))

    def stop(self):
        if self.timer is not None:
            self.reactor.unregister_timer(self.timer)
            self.timer = None
