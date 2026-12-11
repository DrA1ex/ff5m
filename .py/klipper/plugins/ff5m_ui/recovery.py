## Power loss recovery choices and cleanup confirmation.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

from ui import Button, ButtonSurface, Column, Frame, PageTree, Row, Spacer, StateKey, Text, ThemeColor, ThemeRole
from ui.bindings import bind, state
from ui.header import WireAction
from ui.layout_helpers import DIALOG_BUTTON_FONT

from .keys import AppPage
from .page_layout import CONTENT, SIDE_INSET, VERTICAL_INSET
from .styles import UI_STYLES, UiStyle


class RecoveryState(StateKey):
    FILE = state(str, default="")
    PROGRESS = state(str, default="")
    SETTINGS = state(str, default="")


def _restore_button():
    return ButtonSurface(
        WireAction("recovery.restore"),
        Frame(
            Text("RESTORE", ThemeRole.BUTTON_TEXT, DIALOG_BUTTON_FONT),
            background=ThemeRole.BUTTON_BACKGROUND, border=ThemeColor.SECONDARY,
        ),
        Frame(
            Text("RESTORE", ThemeColor.BRIGHT, DIALOG_BUTTON_FONT),
            background=ThemeColor.PRESSED_BACKGROUND, border=ThemeColor.BRIGHT,
        ),
    )


def prompt_page():
    return PageTree(
        Column(
            Text(bind(RecoveryState.FILE), ThemeColor.BRIGHT, "JetBrainsMono Bold 12pt", truncate=True)
            .height("content"),
            Text(bind(RecoveryState.PROGRESS), ThemeColor.PRIMARY, "JetBrainsMono 12pt").height("content"),
            Text(bind(RecoveryState.SETTINGS), ThemeColor.TEXT, "JetBrainsMono 8pt")
            .height("content").margin(top=12),
            Spacer(),
            Row(
                _restore_button(),
                Button(WireAction("recovery.later"), "LATER", font=DIALOG_BUTTON_FONT),
                Button(WireAction("recovery.cleanup"), "CLEANUP", state="danger", font=DIALOG_BUTTON_FONT),
                gap=12,
            ).height(72),
            gap=6,
        ).padding(left=SIDE_INSET, right=SIDE_INSET, top=30, bottom=VERTICAL_INSET),
        CONTENT, page_id=AppPage.RECOVERY_PROMPT,
    )


def cleanup_page():
    return PageTree(
        Column(
            Spacer(),
            Text("Cleanup will heat and home, then permanently remove recovery data.", wrap=True, max_width=640)
            .style(UiStyle.WARNING).height("content"),
            Spacer().grow(3),
            Button(WireAction("recovery.confirm"), "CLEANUP", state="danger", font=DIALOG_BUTTON_FONT)
            .size(360, 72).align(horizontal="center"),
        ).padding(left=SIDE_INSET, right=SIDE_INSET, top=VERTICAL_INSET, bottom=VERTICAL_INSET),
        CONTENT, page_id=AppPage.RECOVERY_CONFIRM, styles=UI_STYLES,
    )
