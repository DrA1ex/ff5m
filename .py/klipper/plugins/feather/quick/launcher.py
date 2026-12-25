## Native, upright QUICK launcher for the two Feather entry points.
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license

from ui import ThemeColor, ThemeRole
from ui.components import ButtonSurface, Frame, Text
from ui.layout import Column
from ff5m_ui.home.actions import QUICK


def _paint_label(color, border, background):
    letters = Column(*(Text(letter, color=color, font="JetBrainsMono Bold 8pt",
                            horizontal="center", vertical="middle").height("content")
                       for letter in "QUICK"), gap=0).height("content").align("center", "center")
    return Frame(letters, border=border, background=background, line_width=2)


def launcher():
    return ButtonSurface(
        QUICK,
        _paint_label(ThemeRole.BUTTON_TEXT, ThemeRole.BUTTON_BORDER, ThemeRole.BUTTON_BACKGROUND),
        _paint_label(ThemeColor.BRIGHT, ThemeColor.BRIGHT, ThemeColor.PRESSED_BACKGROUND),
    ).width(38)
