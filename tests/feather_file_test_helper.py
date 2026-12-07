## Tests for Feather screen workflows.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import pathlib
import sys

PLUGINS = pathlib.Path(__file__).parents[1] / ".py" / "klipper" / "plugins"
sys.path.insert(0, str(PLUGINS))

from feather import files as FILES


class UsbProcess:
    next_pid = 9000

    def __init__(self, output, returncode=0, running=False):
        self.output = output.encode("utf-8")
        self.returncode = None if running else returncode
        self.pid = UsbProcess.next_pid
        UsbProcess.next_pid += 1

    def poll(self):
        return self.returncode

    def communicate(self, timeout=None):
        return (self.output, None)


class UsbEventSocket:
    def __init__(self):
        self.messages = []
        self.closed = False
        self.bound = None

    def setsockopt(self, *args):
        pass

    def bind(self, address):
        self.bound = address

    def setblocking(self, enabled):
        pass

    def fileno(self):
        return 73

    def recv(self, size):
        if not self.messages:
            raise BlockingIOError()
        message = self.messages.pop(0)
        if isinstance(message, BaseException):
            raise message
        return message

    def close(self):
        self.closed = True
