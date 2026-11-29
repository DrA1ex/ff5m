## The page that confirms a print and its one-print mesh choices.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

from ui import Button, Column, FLEX, Flex, Grid, PageTree, Row, Spacer, StateKey, Text, ThemeColor, When, bind, state
from ui.components import ToggleSwitch
from ui.header import WireAction

from .keys import AppPage
from .page_layout import CONTENT, SIDE_INSET
from .styles import UI_STYLES, UiStyle


class ConfirmState(StateKey):
    NAME = state(str, default="")
    SIZE = state(str, default="")
    HINT = state(str, default="")
    REBUILD = state(bool, default=False)
    AUTO = state(bool, default=False)


def _option(action, label, subtitle, active):
    return Row(
        Column(
            Text(label, ThemeColor.PRIMARY, "JetBrainsMono Bold 8pt", horizontal="left").height("content"),
            Text(subtitle, wrap=True).style(UiStyle.DIM_LEFT).height("content"),
        ).height("content").align(vertical="center"),
        ToggleSwitch(WireAction(action), active).size(76, 38).align(vertical="center"),
        gap=16,
    ).height(58).padding(top=5, bottom=5)


def create_page(repeat):
    buttons = Grid(
        matrix=((Spacer(), Row(
            Button(WireAction("file.preview"), "PREVIEW").style(UiStyle.BUTTON_BOLD_12).grow(3),
            Button(WireAction("file.start"), "PRINT AGAIN" if repeat else "START PRINT", accent=ThemeColor.PRIMARY)
            .style(UiStyle.BUTTON_BOLD_12).grow(4),
            gap=12,
        ), Spacer()),), columns=(Flex(5), Flex(19), Flex(5)), rows=(FLEX,),
    ).height(72)
    return PageTree(
        Column(
            Column(
                Text(bind(ConfirmState.NAME), truncate=True).style(UiStyle.BRIGHT_BOLD_12).height("content"),
                Text(bind(ConfirmState.SIZE)).style(UiStyle.DIM).height("content"),
                gap=16,
            ).height("content"),
            _option("file.mesh.rebuild", "REBUILD BED MESH", bind(ConfirmState.HINT), bind(ConfirmState.REBUILD)),
            When(bind(ConfirmState.REBUILD), _option(
                "file.mesh.auto", "SAVE MESH FOR FUTURE PRINTS", "YOU'LL BE ASKED AFTER PRINT",
                bind(ConfirmState.AUTO),
            )).height(58),
            Spacer(),
            buttons,
            gap=12,
        ).padding(left=SIDE_INSET, right=SIDE_INSET, top=24, bottom=28),
        CONTENT, page_id=AppPage.FILE_CONFIRM, styles=UI_STYLES,
    )
