## Printer-wide IPv4 profile, shared by Wi-Fi and Ethernet.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

from enum import Enum

from ui import Command, ThemeColor
from ui.bindings import bind, derived, state
from ui.components import Button, ButtonSurface, Frame, Text
from ui.identity import CommandKey, StateKey
from ui.layout import Cell, Column, ComponentTemplate, FLEX, Flex, Grid, PageTree, Param, param

from .keys import AppPage
from .page_layout import CONTENT, SIDE_INSET, VERTICAL_INSET
from .styles import UI_STYLES, UiStyle


class IpCommand(CommandKey):
    MODE = "ip.mode"
    DNS = "ip.dns"
    ADDRESS = "ip.address"
    MASK = "ip.mask"
    GATEWAY = "ip.gateway"
    DNS1 = "ip.dns1"
    DNS2 = "ip.dns2"
    APPLY = "ip.apply"


class IpState(StateKey):
    STATIC = state(bool, default=False)
    DNS_EDITABLE = state(bool, default=False)
    MODE = state(str, default="DHCP")
    DNS_MODE = state(str, default="AUTO")
    ADDRESS = state(str, default="—")
    MASK = state(str, default="—")
    GATEWAY = state(str, default="—")
    DNS1 = state(str, default="—")
    DNS2 = state(str, default="—")
    NOTE = state(str, default="Connect to obtain a DHCP address.")
    APPLY_ENABLED = state(bool, default=False)
    DRAFT = state(str, default="")


class IpComponent(Enum):
    FIELD = "ip.field"


LABEL = Param("label", field=Text.creation_contract.field("value"))
VALUE = Param("value", field=Text.creation_contract.field("value"))
BG = Param("background", field=Frame.creation_contract.field("background"))
LABEL_COLOR = Param("label_color", field=Text.creation_contract.field("color"))
FIELD = ComponentTemplate(IpComponent.FIELD, parameters=(LABEL, VALUE, BG, LABEL_COLOR), root=Frame(
    Grid(cells=(Cell(Text(param(LABEL), color=param(LABEL_COLOR), wrap=True).style(UiStyle.TEXT_LEFT), 0, 0),
                Cell(Text(param(VALUE), horizontal="right").style(UiStyle.TEXT), 1, 0)),
         columns=(Flex(17), Flex(33)), gap=6).padding(left=16, right=16),
    background=param(BG), border=ThemeColor.BORDER, line_width=1,
))


def _field(command, label, value, editable=True):
    # The same control stays in the same grid cell when it becomes read-only.
    value = bind(value)
    label_color = (ThemeColor.PRIMARY if editable is True else
                   derived(lambda enabled: ThemeColor.PRIMARY if enabled else ThemeColor.DIM, editable))
    return ButtonSurface(Command(command),
        FIELD(label=label, value=value, background=ThemeColor.PANEL, label_color=label_color),
        FIELD(label=label, value=value, background=ThemeColor.PRESSED_BACKGROUND, label_color=ThemeColor.BRIGHT),
        enabled=editable)


IP_PAGE = PageTree(
    Column(
        Grid(matrix=(
            (_field(IpCommand.MODE, "IP MODE", IpState.MODE),
             _field(IpCommand.DNS, "DNS MODE", IpState.DNS_MODE, derived(lambda static: not static, bind(IpState.STATIC)))),
            (_field(IpCommand.ADDRESS, "ADDRESS", IpState.ADDRESS, bind(IpState.STATIC)),
             _field(IpCommand.DNS1, "DNS 1", IpState.DNS1, bind(IpState.DNS_EDITABLE))),
            (_field(IpCommand.MASK, "MASK", IpState.MASK, bind(IpState.STATIC)),
             _field(IpCommand.DNS2, "DNS 2", IpState.DNS2, bind(IpState.DNS_EDITABLE))),
            (_field(IpCommand.GATEWAY, "GATEWAY", IpState.GATEWAY, bind(IpState.STATIC)), None),
        ), columns=(FLEX, FLEX), rows=(FLEX, FLEX, FLEX, FLEX), gap=(16, 4)).grow(),
        Grid(matrix=((
            Column(Text("SHARED BY WI-FI AND ETHERNET").style(UiStyle.DIM_LEFT),
                   Text(bind(IpState.NOTE)).style(UiStyle.TEXT_LEFT), gap=4),
            Button(Command(IpCommand.APPLY), "APPLY",
                   state=derived(lambda enabled: "selected" if enabled else "disabled", bind(IpState.APPLY_ENABLED)))
            .style(UiStyle.BUTTON_BOLD_12),
        ),), columns=(Flex(2), Flex(1)), rows=(FLEX,), gap=16).height(54),
        gap=16,
    ).padding(left=SIDE_INSET, right=SIDE_INSET, top=VERTICAL_INSET, bottom=VERTICAL_INSET),
    CONTENT, page_id=AppPage.IP_SETTINGS, styles=UI_STYLES, state_schema=tuple(IpState),
)
