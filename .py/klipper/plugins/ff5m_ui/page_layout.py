## Common content bounds and spacing for FF5M pages.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

from ui import Rect
from ui.layout_helpers import CONTENT_BOTTOM, HEADER_BOTTOM, SCREEN_WIDTH


CONTENT_TOP = HEADER_BOTTOM + 1
CONTENT = Rect(0, CONTENT_TOP, SCREEN_WIDTH, CONTENT_BOTTOM - CONTENT_TOP)
SIDE_INSET = 24
VERTICAL_INSET = 18
