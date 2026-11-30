## Full-page operation cancellation choices and progress.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

from ui import Button, Column, Fill, PageTree, Row, Spacer, StateKey, Text, ThemeColor, bind, derived, state
from ui.header import WireAction
from ui.layout_helpers import DIALOG_BUTTON_COMPACT_FONT, DIALOG_BUTTON_FONT

from .keys import AppPage
from .page_layout import CONTENT, SIDE_INSET, VERTICAL_INSET
from .styles import UI_STYLES, UiStyle


LOADER_STEPS = 5


class CancelState(StateKey):
    STAGE = state(str, default="")
    PHASE = state(int, default=0)


def _button(action, label, tone="enabled", font=DIALOG_BUTTON_FONT):
    return Button(WireAction("operation.cancel." + action), label, state=tone, font=font)


def _choices(left, right):
    return Row(left, right, gap=12).size(532, 72).align(horizontal="center")


def _page(*nodes):
    return PageTree(
        Column(*nodes).padding(left=SIDE_INSET, right=SIDE_INSET, top=VERTICAL_INSET, bottom=VERTICAL_INSET),
        CONTENT, page_id=AppPage.OPERATION_CANCEL, styles=UI_STYLES,
    )


def confirm_page(interrupt):
    return _page(
        Spacer().grow(2),
        Text("The operation will stop at a safe point", wrap=True).style(UiStyle.WARNING).height("content"),
        Spacer().grow(4),
        _choices(
            _button("back", "GO BACK"),
            _button("confirm", "INTERRUPT" if interrupt else "CANCEL", "danger"),
        ),
    )


def unavailable_page():
    return _page(
        Spacer().grow(3),
        Column(
            Text("THIS OPERATION HAS NO SAFE CANCEL POINT", wrap=True).style(UiStyle.WARNING).height("content"),
            Text("ABORT STOPS THE PRINTER IMMEDIATELY (M112)", ThemeColor.DIM, "JetBrainsMono 8pt", wrap=True)
            .height("content"),
            gap=24,
        ).height("content"),
        Spacer().grow(4),
        _choices(_button("back", "CONTINUE"), _button("force", "ABORT NOW", "danger")),
    )


def _loader_step(index):
    return Fill(derived(
        lambda phase: ThemeColor.PRIMARY if index == phase else ThemeColor.MUTED,
        bind(CancelState.PHASE),
    )).width(32)


def pending_page(interrupt):
    return _page(
        Spacer().grow(3),
        Text(bind(CancelState.STAGE), vertical="bottom", wrap=True, truncate=True)
        .style(UiStyle.WARNING).height(93),
        Text("INTERRUPT REQUEST ACCEPTED" if interrupt else "CANCEL REQUEST ACCEPTED",
             ThemeColor.PRIMARY, "JetBrainsMono 12pt").height(40).margin(top=10),
        Spacer().grow(4),
        Row(
            Spacer(),
            _button("continue", "CONTINUE OPERATION", font=DIALOG_BUTTON_COMPACT_FONT).grow(6),
            Spacer().width(50),
            _button("force", "ABORT NOW (M112)", "danger", DIALOG_BUTTON_COMPACT_FONT).grow(6),
            Spacer(),
        ).height(62),
        Spacer().grow(4),
        Row(*(_loader_step(index) for index in range(LOADER_STEPS)), gap=16)
        .size(224, 12).align(horizontal="center"),
        Spacer().grow(3),
    )
