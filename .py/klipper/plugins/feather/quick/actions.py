## Semantic Quick Actions identities.
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license

from ui.actions import Command
from ui.identity import CommandKey


class QuickCommand(CommandKey):
    __key_namespace__ = "ui.pages.quick_actions.QuickCommand"
    CLOSE = "quick.close"
    PAGE = "quick.page"
    MENU = "quick.menu"
    SUBMENU = "quick.submenu"
    TOGGLE = "quick.toggle"
    LIGHT = "quick.light"
    AIR = "quick.air"
    SET_AIR = "quick.set_air"
    POWER = "quick.power"
    CONFIRM_POWER = "quick.confirm_power"
    RUN_POWER = "quick.run_power"
    MACRO = "quick.macro"
    NUMBER = "quick.number"
    PICKER = "quick.picker"
    PICK = "quick.pick"


def action(key, payload=None):
    return Command(key, payload)
