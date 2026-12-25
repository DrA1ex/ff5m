## Observed stock Quick controls and validated printer identity.
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license

import math
import os
import re


def light_state(status):
    """Use actual LED output, not the saved brightness for its next turn-on."""
    data = status.get("color_data", ())
    if not data or len(data[0]) < 4:
        return None
    try:
        value = float(data[0][3])
    except (TypeError, ValueError):
        return None
    return value > 0 if math.isfinite(value) else None


def circulation_state(internal, external, servo, servo_config):
    """Identify the stock macro's fan AND damper combination, else CUSTOM.

    Klipper exposes the servo PWM duty as 'value'. Derive its 95/180 degree
    positions from its actual config rather than assuming a remembered mode.
    """
    try:
        first, second = float(internal["speed"]), float(external["speed"])
        actual = float(servo["value"])
        low = float(servo_config.get("minimum_pulse_width", .001))
        high = float(servo_config.get("maximum_pulse_width", .002))
        angle = float(servo_config.get("maximum_servo_angle", 180.))
        if angle <= 0 or high <= low or not all(math.isfinite(x) for x in (first, second, actual, low, high, angle)):
            return "CUSTOM"
        at95 = (low + (high - low) * min(95, angle) / angle) / .020
        at180 = (low + (high - low) * min(180, angle) / angle) / .020
        if abs(actual - at95) < .00001:
            if abs(first) < .0001 and abs(second) < .0001:
                return "OFF"
            if abs(first) < .0001 and abs(second - 1) < .0001:
                return "INTERNAL"
        if abs(actual - at180) < .00001 and abs(first - .8) < .0001 and abs(second - 1) < .0001:
            return "EXTERNAL"
    except (KeyError, TypeError, ValueError):
        pass
    return "CUSTOM"


def stock_model(root="/"):
    """Use the same validated MACHINE/PID pair as boot/stock_identity.sh.

    This is a read of stock metadata, never execution of the launcher. Missing
    or unrecognised identity does not advertise Pro-only hardware.
    """
    try:
        with open(os.path.join(root, "root/version")) as source:
            version = source.read(128).strip()
        if not re.fullmatch(r"[0-9A-Za-z._-]+", version):
            return None
        launcher = os.path.join(root, "opt/PROGRAM/software", version, "auto_run.sh")
        identity = {}
        with open(launcher) as source:
            for line in source:
                key, separator, value = line.rstrip("\r\n").partition("=")
                if separator and key in ("MACHINE", "PID"):
                    identity[key] = value
        model = identity.get("MACHINE")
        return model if (model, identity.get("PID")) in (
            ("Adventurer5M", "0023"), ("Adventurer5MPro", "0024")) else None
    except (OSError, UnicodeError):
        return None
