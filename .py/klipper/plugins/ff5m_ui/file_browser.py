## The file browser page: a list or tiles of the current page of files.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

from dataclasses import dataclass

from ui import (
    Button, ButtonSurface, Column, Fill, Frame, Hitbox, Image, Overlay, PageTree, Panel, Rect, Row, Spacer, StateCase,
    StateKey, Text, ThemeColor, ThemeRole, bind, state,
)
from ui.actions import Action
from ui.header import BACK_BUTTON, WireAction
from ui.layout_helpers import CONTENT_BOTTOM, SCREEN_WIDTH

from .keys import AppPage
from .page_layout import CONTENT_TOP, SIDE_INSET
from .styles import UI_STYLES, UiStyle


LIST_ROWS = 5
GRID_COLUMNS = 3
TILE_GAP = 16
TILE_INSET = 14
SMALL_FONT = "JetBrainsMono 8pt"


@dataclass(frozen=True)
class FileRowAction(Action):
    index: int
    kind = "file_row"

    def __post_init__(self):
        if type(self.index) is not int or self.index < 0:
            raise ValueError("File row requires a non-negative index")

    @property
    def wire_id(self):
        return "file.item%d" % self.index

    def as_dict(self):
        return {"kind": self.kind, "index": self.index}


class FileState(StateKey):
    __key_namespace__ = "ui.pages.file_browser"
    LIST_BUTTON = state(str, default="enabled")
    GRID_BUTTON = state(str, default="selected")
    EMPTY = state(bool, default=False)
    PAGE = state(str, default="1 / 1")
    HAS_PREVIOUS = state(bool, default=False)
    HAS_NEXT = state(bool, default=False)


def _row_state(index):
    class RowState(StateKey):
        __key_namespace__ = "ui.pages.file_browser.row%d" % index
        SHOWN = state(bool, default=False)
        LABEL = state(str, default="")
    return RowState


def _tile_state(index):
    class TileState(StateKey):
        __key_namespace__ = "ui.pages.file_browser.tile%d" % index
        SHOWN = state(bool, default=False)
        # What the tile shows above its name: image, loading, folder or none.
        CONTENT = state(str, default="none")
        IMAGE = state(tuple, default=())
        LABEL = state(str, default="")
        DETAIL = state(str, default="")
    return TileState


ROWS = tuple(_row_state(index) for index in range(LIST_ROWS))
TILES = tuple(_tile_state(index) for index in range(GRID_COLUMNS))


@dataclass(frozen=True)
class TileView:
    """What one tile shows: its content (TileState.CONTENT), the raster of an image and its two lines."""
    content: str
    image: bytes
    label: str
    detail: str


def _case(keys, content, *nodes):
    return StateCase(*nodes, selector=bind(keys.CONTENT), expected=content)


def _folder():
    return Column(
        Fill(ThemeColor.PRIMARY).size(48, 12),
        Panel(ThemeColor.PRIMARY, ThemeColor.PANEL).height(60),
    ).size(112, 72).align(horizontal="center", vertical="center")


def _tile_face(keys, preview_size, pressed):
    preview = Overlay(
        _case(keys, "image", Image(bind(keys.IMAGE))),
        _case(keys, "loading", Panel(ThemeColor.BORDER, ThemeColor.PANEL, 1),
              Text("LOADING...", ThemeColor.DIM, SMALL_FONT)),
        _case(keys, "folder", _folder()),
        _case(keys, "none", Text("NO PREVIEW", ThemeColor.DIM, SMALL_FONT)),
    ).size(*preview_size).align(horizontal="center")
    return Frame(
        Column(
            preview,
            Text(bind(keys.LABEL), ThemeColor.BRIGHT, "Roboto 12pt", horizontal="left", vertical="top",
                 wrap=True, truncate=True),
            Text(bind(keys.DETAIL), truncate=True).style(UiStyle.DIM_LEFT).height("content"),
            gap=6,
        ).padding(left=TILE_INSET, right=TILE_INSET, top=10, bottom=6),
        border=ThemeColor.BRIGHT if pressed else ThemeRole.BUTTON_BORDER,
        background=ThemeColor.PRESSED_BACKGROUND if pressed else ThemeRole.BUTTON_BACKGROUND,
        line_width=3 if pressed else 2,
    )


def _tile(index, keys, preview_size):
    surface = ButtonSurface(FileRowAction(index), _tile_face(keys, preview_size, False),
                            _tile_face(keys, preview_size, True))
    return StateCase(surface, selector=bind(keys.SHOWN), expected=True).grow()


def _row(index, keys):
    # Hidden slots preserve the positions on the last page.
    return StateCase(Button(FileRowAction(index), bind(keys.LABEL), font="JetBrainsMono 12pt"),
                     selector=bind(keys.SHOWN), expected=True).grow()


def _toolbar():
    return Row(
        Hitbox(WireAction("file.model_preview.tap")),
        Button(WireAction("file.view.list"), "LIST", state=bind(FileState.LIST_BUTTON))
        .style(UiStyle.BUTTON_BOLD_8).width(76),
        Button(WireAction("file.view.tiles"), "GRID", state=bind(FileState.GRID_BUTTON))
        .style(UiStyle.BUTTON_BOLD_8).width(76),
        Button(WireAction("file.refresh"), "SCAN").style(UiStyle.BUTTON_BOLD_8).width(86),
        gap=4,
    ).height(BACK_BUTTON.height).margin(left=BACK_BUTTON.right + 10, top=BACK_BUTTON.y, right=BACK_BUTTON.x)


def _pager(height):
    return Row(
        Button(WireAction("file.prev"), "< PAGE", active=bind(FileState.HAS_PREVIOUS)).style(UiStyle.BUTTON),
        Text(bind(FileState.PAGE)).style(UiStyle.TEXT).width("content"),
        Button(WireAction("file.next"), "PAGE >", active=bind(FileState.HAS_NEXT)).style(UiStyle.BUTTON),
        gap=12,
    ).size(380, height).align(horizontal="center")


def _page(content, *, width, top, bottom, gap, pager_height):
    return PageTree(
        Column(
            Overlay(_toolbar()).height(CONTENT_TOP),
            Column(
                Overlay(
                    content,
                    StateCase(Text("No G-code files", ThemeColor.DIM, "JetBrainsMono 12pt"),
                              selector=bind(FileState.EMPTY), expected=True),
                ),
                _pager(pager_height),
                gap=gap,
            ).padding(left=SIDE_INSET, right=SIDE_INSET, top=top, bottom=bottom),
        ), Rect(0, 0, width, CONTENT_BOTTOM), page_id=AppPage.FILE_BROWSER, styles=UI_STYLES,
    )


def create_list_page(width=SCREEN_WIDTH):
    rows = Column(*(_row(index, keys) for index, keys in enumerate(ROWS)), gap=9)
    return _page(rows, width=width, top=6, bottom=8, gap=6, pager_height=50)


def tile_count(width, preview_width):
    available = width - 2 * SIDE_INSET
    tile_width = preview_width + 2 * TILE_INSET
    return max(1, min(GRID_COLUMNS, (available + TILE_GAP) // (tile_width + TILE_GAP)))


def create_tile_page(preview_size, width=SCREEN_WIDTH):
    visible = TILES[:tile_count(width, preview_size[0])]
    cards = Row(*(_tile(index, keys, preview_size) for index, keys in enumerate(visible)), gap=TILE_GAP)
    return _page(cards, width=width, top=18, bottom=18, gap=12, pager_height=48)


def _page_values(view, pagination):
    return {
        FileState.LIST_BUTTON: "selected" if view == "list" else "enabled",
        FileState.GRID_BUTTON: "selected" if view == "tiles" else "enabled",
        FileState.EMPTY: not pagination.visible,
        FileState.PAGE: "%d / %d" % (pagination.page + 1, pagination.page_count),
        FileState.HAS_PREVIOUS: pagination.has_previous,
        FileState.HAS_NEXT: pagination.has_next,
    }


def list_values(pagination):
    """The state of a page of files as rows."""
    values = _page_values("list", pagination)
    entries = pagination.visible
    for index, keys in enumerate(ROWS):
        shown = index < len(entries)
        label = "" if not shown else entries[index].name + ("  >" if entries[index].directory else "")
        values.update({keys.SHOWN: shown, keys.LABEL: label})
    return values


def tile_values(pagination, tiles):
    """The state of a page of files as tiles showing these TileViews."""
    values = _page_values("tiles", pagination)
    for index, keys in enumerate(TILES[:pagination.page_size]):
        tile = tiles[index] if index < len(tiles) else TileView("none", None, "", "")
        values.update({keys.SHOWN: index < len(tiles), keys.CONTENT: tile.content,
                       keys.IMAGE: ((0, 0, tile.image),) if tile.image else (),
                       keys.LABEL: tile.label, keys.DETAIL: tile.detail})
    return values
