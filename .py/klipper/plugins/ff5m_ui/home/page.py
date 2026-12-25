## Declarative Feather home dashboard.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

from enum import Enum
from functools import lru_cache

from ui import ThemeColor, ThemeRole
from ui.bindings import bind, derived
from ui.components import Button, Fill, Frame, Hitbox, Text
from ui.layout import Overlay, PageTree, Rect

from ..keys import AppPage
from ..screen import ScreenPage
from ..styles import UI_STYLES, UiStyle
from .actions import FILAMENT, HEAT, JOB, LAST_JOB, MENU, MOVE, NETWORK
from feather.quick.launcher import launcher
from .components import BOTTOM_VALUE, NETWORK_CARD, TEMPERATURE_CARD
from .state import HomeState, collect_dashboard, dashboard_values


PAGE_TITLE = "FORGE-X // FEATHER"
PAGE_BOUNDS = Rect(0, 0, 800, 442)
CLOCK_FONT = "Roboto 16pt"


class HomeRef(Enum):
    ROOT = "home.root"
    CLOCK = "home.clock"
    MENU = "home.menu"
    NOZZLE = "home.nozzle"
    BED = "home.bed"
    NETWORK = "home.network"
    JOB = "home.job"
    LAST_JOB = "home.last_job"
    MATERIAL = "home.material"
    TOOLHEAD = "home.toolhead"


def _temperature(current, target):
    return "%d / %d C" % (current, target)


def _heat_status(target):
    return "HEATING" if target > 0 else "OFF"


def _nozzle_color(target):
    return ThemeRole.TEMPERATURE_NOZZLE if target > 0 else ThemeColor.DIM


def _bed_color(target):
    return ThemeRole.TEMPERATURE_BED if target > 0 else ThemeColor.DIM


def _job_filename(active, filename):
    return filename if active else "NO ACTIVE JOB"


def _job_state(active, value):
    return value if active else "READY"


def _job_title_color(active):
    return ThemeColor.TEXT if active else ThemeColor.PRIMARY


def _job_state_color(value):
    return ThemeColor.WARNING if value == "PAUSED" else ThemeColor.PRIMARY


def _job_detail(active, value):
    return value if active else ""


def _job_progress(active, progress, elapsed, remaining):
    if not active:
        return ""
    return "%d%% // %s / %s" % (progress, elapsed, remaining)


def _homed_color(value):
    return ThemeColor.PRIMARY if value == "XYZ" else ThemeColor.WARNING


def _job_panel():
    active = bind(HomeState.JOB_ACTIVE)
    state = bind(HomeState.JOB_STATE)
    dynamic = Overlay(
        Fill(ThemeColor.PANEL),
        Text(
            derived(_job_filename, active, bind(HomeState.JOB_FILENAME)),
            color=derived(_job_title_color, active),
            font="JetBrainsMono Bold 8pt", horizontal="left",
            max_width=560, truncate=True,
        ).size(560, 24).offset(15, 6),
        Text(
            derived(_job_state, active, state),
            color=derived(_job_state_color, state),
            horizontal="right",
        ).style(UiStyle.TEXT).size(137, 24).offset(590, 6),
        Text(
            derived(_job_detail, active, bind(HomeState.JOB_DETAIL)),
            max_width=290, truncate=True,
        ).style(UiStyle.DIM_LEFT).size(290, 24).offset(15, 43),
        Text(
            derived(
                _job_progress, active, bind(HomeState.JOB_PROGRESS),
                bind(HomeState.JOB_ELAPSED), bind(HomeState.JOB_REMAINING)),
            horizontal="right",
            max_width=390, truncate=True,
        ).style(UiStyle.TEXT).size(390, 24).offset(337, 43),
    ).size(742, 76).offset(4, 32).repaint_boundary()

    return Frame(
        Overlay(
            Text("JOB STATUS").style(UiStyle.PRIMARY_LEFT).size(200, 24).offset(19, 8),
            dynamic,
        ),
        border=ThemeColor.BORDER, background=ThemeColor.PANEL, line_width=2,
    ).size(750, 112).offset(25, 220).ref(HomeRef.JOB)


def create_page(show_quick=True):
    nozzle_x, bed_x, temp_width = (75, 313, 222) if show_quick else (25, 282, 235)
    net_x, net_width, net_text = (551, 224, 202) if show_quick else (539, 236, 210)
    quick = (launcher().height(132).offset(25, 72).ref("home.quick"),) if show_quick else ()
    nozzle_target = bind(HomeState.NOZZLE_TARGET)
    bed_target = bind(HomeState.BED_TARGET)
    root = Overlay(
        Frame(
            Text(
                bind(HomeState.CLOCK), color=ThemeRole.HEADER_TEXT,
                font=CLOCK_FONT, horizontal="left", max_width=132, truncate=True,
            ).size(132, 44).offset(10, 0),
            background=ThemeRole.HEADER_BACKGROUND, line_width=0,
        ).size(142, 46).offset(18, 8).repaint_boundary().ref(HomeRef.CLOCK),
        Button(MENU, "MENU").style(UiStyle.BUTTON_BOLD_8)
        .size(132, 38).offset(650, 11).ref(HomeRef.MENU),
        *quick,
        TEMPERATURE_CARD(
            instance_key=HomeRef.NOZZLE,
            x=nozzle_x, width=temp_width, inner_width=temp_width - 6,
            title="NOZZLE", border=ThemeRole.TEMPERATURE_NOZZLE,
            value=derived(_temperature, bind(HomeState.NOZZLE), nozzle_target),
            status=derived(_heat_status, nozzle_target),
            status_color=derived(_nozzle_color, nozzle_target), ref=HomeRef.NOZZLE),
        TEMPERATURE_CARD(
            instance_key=HomeRef.BED,
            x=bed_x, width=temp_width, inner_width=temp_width - 6, title="BED", border=ThemeRole.TEMPERATURE_BED,
            value=derived(_temperature, bind(HomeState.BED), bed_target),
            status=derived(_heat_status, bed_target),
            status_color=derived(_bed_color, bed_target), ref=HomeRef.BED),
        NETWORK_CARD(
            instance_key=HomeRef.NETWORK,
            x=net_x, width=net_width, inner_width=net_width - 6, max_width=net_text,
            name=bind(HomeState.NETWORK_NAME),
            address=bind(HomeState.NETWORK_ADDRESS), ref=HomeRef.NETWORK),
        _job_panel(),
        Fill(ThemeColor.BORDER).size(750, 1).offset(25, 345),
        Text("LAST JOB").style(UiStyle.DIM_LEFT)
        .size(240, 24).offset(28, 353),
        Text("MATERIAL").style(UiStyle.DIM_LEFT)
        .size(220, 24).offset(300, 353),
        Text("TOOLHEAD").style(UiStyle.DIM_LEFT)
        .size(180, 24).offset(570, 353),
        Fill(ThemeColor.BORDER).size(1, 74).offset(282, 353),
        Fill(ThemeColor.BORDER).size(1, 74).offset(542, 353),
        BOTTOM_VALUE(
            instance_key=HomeRef.LAST_JOB,
            value=bind(HomeState.LAST_JOB), color=ThemeColor.TEXT,
            x=25, width=257, text_x=3, max_width=240, ref=HomeRef.LAST_JOB),
        BOTTOM_VALUE(
            instance_key=HomeRef.MATERIAL,
            value=bind(HomeState.MATERIAL), color=ThemeColor.TEXT,
            x=283, width=259, text_x=17, max_width=220, ref=HomeRef.MATERIAL),
        BOTTOM_VALUE(
            instance_key=HomeRef.TOOLHEAD,
            value=bind(HomeState.HOMED_AXES),
            color=derived(_homed_color, bind(HomeState.HOMED_AXES)),
            x=543, width=232, text_x=27, max_width=160, ref=HomeRef.TOOLHEAD),
        Hitbox(HEAT).size(bed_x + temp_width - nozzle_x, 132).offset(nozzle_x, 72),
        Hitbox(NETWORK).size(net_width, 132).offset(net_x, 72),
        Hitbox(JOB).size(750, 112).offset(25, 220),
        Hitbox(LAST_JOB).size(257, 97).offset(25, 345),
        Hitbox(FILAMENT).size(259, 97).offset(283, 345),
        Hitbox(MOVE).size(232, 97).offset(543, 345),
    ).ref(HomeRef.ROOT)
    page = PageTree(
        root, PAGE_BOUNDS, page_id=AppPage.HOME, styles=UI_STYLES,
        component_templates=(TEMPERATURE_CARD, NETWORK_CARD, BOTTOM_VALUE,))
    page.title = PAGE_TITLE
    page.show_back = False
    return page


PAGE = create_page()


@lru_cache(maxsize=1)
def plain_page():
    return create_page(show_quick=False)


def get_page(show_quick=True):
    return PAGE if show_quick else plain_page()


def write(host, eventtime, page=PAGE):
    """Populate the selected surface, including when its layout just changed."""
    current = collect_dashboard(host, eventtime)
    changed = current != host._last_dashboard
    host._last_dashboard = current
    page.state.update(dashboard_values(current))
    return changed


def update(host, eventtime):
    if host.page != ScreenPage.IDLE_HOME:
        return
    if collect_dashboard(host, eventtime) != host._last_dashboard:
        host._paint_page_values()
