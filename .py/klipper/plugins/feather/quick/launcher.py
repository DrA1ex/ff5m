## Native, upright QUICK launcher for the two Feather entry points.
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license

from ui.components import Button
from ff5m_ui.home.actions import QUICK
from ff5m_ui.styles import UiStyle


def launcher():
    return Button(QUICK, "QUICK", layout="stacked").style(UiStyle.BUTTON_BOLD_8).width(38)
