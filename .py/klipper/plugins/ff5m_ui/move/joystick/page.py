## Declarative joystick movement page for Feather.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

from enum import Enum

from ui import ThemeColor, ThemeRole

from ui.actions import Navigate
from ui.bindings import bind, derived
from ui.components import (
    Button, CornerMarks, Crosshair, Dialog, DotGrid, Hitbox, Slider, SliderKnob,
    Metric, Panel, Section, Text,
)
from ui.layout import (
    Column, Equal, Flex, Grid, Overlay, PageTree as Page, Rect, Row, Spacer,
)
from ...keys import AppPage
from ..actions import (
    DISABLE_MOTORS, HOME_ALL, HOME_XY, HOME_Z, JOYSTICK_XY, JOYSTICK_Z,
)
from ..common import FONT, MOVE_CONTENT, caution_overlay, compact
from ..state import MoveState, ToolheadState


PAGE_ID = AppPage.MOVE_JOYSTICK


class JoystickRef(Enum):
    ROOT = "root"
    XY_PANEL = "xy.panel"
    XY_SECTION = "xy.section"
    XY_LAYOUT = "xy.layout"
    XY_PAD = "xy.pad"
    XY_PAD_PANEL = "xy.pad.panel"
    XY_GRID = "xy.grid"
    XY_CROSSHAIR = "xy.crosshair"
    XY_MARKS = "xy.marks"
    XY_LABEL_Y_PLUS = "xy.label.y_plus"
    XY_LABEL_Y_MINUS = "xy.label.y_minus"
    XY_LABEL_X_MINUS = "xy.label.x_minus"
    XY_LABEL_X_PLUS = "xy.label.x_plus"
    XY_KNOB = "xy.knob"
    XY_HITBOX = "xy.hitbox"
    XY_ACTIONS = "xy.actions"
    MOTORS = "motors"
    MODE = "mode"
    Z_PANEL = "z.panel"
    STATUS_PANEL = "status.panel"
    STATUS_SECTION = "status.section"
    STATUS_LAYOUT = "status.layout"
    STATUS_CARDS = "status.cards"
    STATUS_SPACER = "status.spacer"
    POSITION_CARD = "position.card"
    POSITION_PANEL = "position.panel"
    POSITION_METRICS = "position.metrics"
    POSITION_X = "position.x"
    POSITION_Y = "position.y"
    POSITION_Z = "position.z"
    INERTIA_CARD = "inertia.card"
    INERTIA_PANEL = "inertia.panel"
    INERTIA_METRIC = "inertia.metric"
    HOME_BUTTONS = "home.buttons"
    HOME_ALL = "home.all"
    HOME_XY = "home.xy"
    HOME_Z = "home.z"


def _position_border(homed_x, homed_y, homed_z):
    return ThemeColor.PRIMARY if homed_x and homed_y and homed_z else ThemeColor.WARNING


def _position_value(value):
    return "%6.1f" % value


def _inertia_value(value):
    return "%5.1f" % value


def _position_card():
    border = derived(
        _position_border,
        bind(ToolheadState.HOMED_X),
        bind(ToolheadState.HOMED_Y),
        bind(ToolheadState.HOMED_Z),
    )
    metrics = Column(
        Metric(
            "X", derived(_position_value, bind(ToolheadState.X)),
            "mm", label_color=border,
        ).ref(JoystickRef.POSITION_X),
        Metric(
            "Y", derived(_position_value, bind(ToolheadState.Y)),
            "mm", label_color=border,
        ).ref(JoystickRef.POSITION_Y),
        Metric(
            "Z", derived(_position_value, bind(ToolheadState.Z)),
            "mm", label_color=border,
        ).ref(JoystickRef.POSITION_Z),
    ).padding(left=12, top=10, right=12, bottom=10) \
     .ref(JoystickRef.POSITION_METRICS)
    return Overlay(
        Panel(border=ThemeColor.WARNING, line_width=1).ref(JoystickRef.POSITION_PANEL),
        metrics,
    ).ref(JoystickRef.POSITION_CARD).repaint_boundary()


def _inertia_card():
    return Overlay(
        Panel(border=ThemeColor.BORDER, line_width=1).ref(JoystickRef.INERTIA_PANEL),
        Metric(
            "INERTIA",
            derived(_inertia_value, bind(MoveState.INERTIA)),
        ).margin(left=12, right=12).ref(JoystickRef.INERTIA_METRIC),
    ).ref(JoystickRef.INERTIA_CARD).repaint_boundary()


def _xy_pad():
    return Overlay(
        Panel(border=ThemeColor.PRIMARY, line_width=1).ref(JoystickRef.XY_PAD_PANEL),
        DotGrid(columns=11, rows=7)
        .margin(left=40, top=24, right=40, bottom=24)
        .ref(JoystickRef.XY_GRID),
        Crosshair()
        .margin(left=40, top=24, right=40, bottom=24)
        .ref(JoystickRef.XY_CROSSHAIR),
        CornerMarks(length=11)
        .margin(left=20, top=18, right=20, bottom=18)
        .ref(JoystickRef.XY_MARKS),
        Text("+Y").size(60, 18).margin(top=1)
        .align(horizontal="center", vertical="top")
        .ref(JoystickRef.XY_LABEL_Y_PLUS),
        Text("-Y").size(60, 18).margin(bottom=1)
        .align(horizontal="center", vertical="bottom")
        .ref(JoystickRef.XY_LABEL_Y_MINUS),
        Text("-X").size(34, 24).margin(left=1)
        .align(horizontal="left", vertical="center")
        .ref(JoystickRef.XY_LABEL_X_MINUS),
        Text("+X").size(34, 24).margin(right=1)
        .align(horizontal="right", vertical="center")
        .ref(JoystickRef.XY_LABEL_X_PLUS),
        SliderKnob(
            "xy", position=bind(MoveState.CURSOR),
            active_action=JOYSTICK_XY,
            glyph="cross", track="grid",
        ).margin(left=40, top=24, right=40, bottom=24)
        .ref(JoystickRef.XY_KNOB),
        Hitbox(JOYSTICK_XY, continuous=True)
        .ref(JoystickRef.XY_HITBOX),
        caution_overlay(),
    ).ref(JoystickRef.XY_PAD)


def _xy_panel():
    xy_actions = compact(Row(
        Button(DISABLE_MOTORS, "DISABLE MOTORS")
        .width(190).ref(JoystickRef.MOTORS),
        Button(Navigate(AppPage.MOVE_STEP), "STEP MODE").ref(JoystickRef.MODE),
        gap=10,
    )).width(340).height(44).align(horizontal="left") \
     .ref(JoystickRef.XY_ACTIONS)
    xy_layout = Column(
        _xy_pad(),
        xy_actions,
        gap=12,
    ).padding(left=18, top=32, right=18, bottom=10) \
     .ref(JoystickRef.XY_LAYOUT)
    return Overlay(
        Section("XY POSITION").ref(JoystickRef.XY_SECTION),
        xy_layout,
    ).ref(JoystickRef.XY_PANEL)


def _status_panel():
    home_buttons = compact(Column(
        Button(HOME_ALL, "HOME ALL").height(44).ref(JoystickRef.HOME_ALL),
        Button(HOME_XY, "HOME XY").height(44).ref(JoystickRef.HOME_XY),
        Button(HOME_Z, "HOME Z").height(44).ref(JoystickRef.HOME_Z),
        gap=6,
    )).height(144).ref(JoystickRef.HOME_BUTTONS)
    cards = Column(
        _position_card().height(92),
        _inertia_card().height(48),
        gap=12,
    ).height(152).ref(JoystickRef.STATUS_CARDS)
    status_layout = Column(
        cards,
        Spacer().ref(JoystickRef.STATUS_SPACER),
        home_buttons,
        gap=7,
    ).padding(left=14, top=32, right=14, bottom=20) \
     .ref(JoystickRef.STATUS_LAYOUT)
    return Overlay(
        Section("POSITION").ref(JoystickRef.STATUS_SECTION),
        status_layout,
    ).ref(JoystickRef.STATUS_PANEL)


def _content():
    return Grid(
        matrix=((
            _xy_panel(),
            Slider(
                JOYSTICK_Z, "Z AXIS", "z", position=bind(MoveState.CURSOR),
                edge_padding=2, glyph="bars", track="frame", scale=True, frame=True,
                label_align="left", label_top=12, label_height=18, label_padding=18,
                track_insets=(8, 39, 27, 10), track_size=10, track_align="end",
                touch_insets=(8, 32, 8, 3),
            ).ref(JoystickRef.Z_PANEL).repaint_boundary(),
            _status_panel(),
        ),),
        columns=(Flex(57), 100, Flex(25)),
        rows=Equal(1), gap=(10, 0),
    ).padding(left=12, right=12).ref(JoystickRef.ROOT)


def create_page():
    return Page(content=_content(), bounds=MOVE_CONTENT, page_id=PAGE_ID)


PAGE = create_page()


def touch_geometry(page, axis, region):
    bounds = Rect(*region)
    if axis == "xy":
        # Preserve the travel needed for full XY speed.
        return bounds.center, 138

    slider = next(node for node in page.root.walk() if node.key == JoystickRef.Z_PANEL)
    # The touch region is inset from the arranged bounds by both padding and touch insets.
    padding = slider.layout_options.padding
    left, top, right, bottom = slider.touch_insets
    left, top = left + padding.left, top + padding.top
    right, bottom = right + padding.right, bottom + padding.bottom
    panel = Rect(bounds.x - left, bounds.y - top,
                 bounds.width + left + right, bounds.height + top + bottom)
    track = slider.track_bounds(panel)
    return track.center, max(1, (track.height - 3) // 2)
