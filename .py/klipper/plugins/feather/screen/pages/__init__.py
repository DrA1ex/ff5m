## Feather page composition.
##
## Copyright (C) 2025-2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

from feather.network.pages import FeatherNetworkPagesMixin

from .action_prompt import ActionPromptPagesMixin
from .files import FileBrowserPagesMixin
from .exclude_objects import ExcludeObjectsPagesMixin
from .home import HomePagesMixin
from feather.quick.controller import QuickActionsPagesMixin
from .mod_editor import ModEditorPagesMixin
from .mod_settings import ModSettingsPagesMixin
from .print_cancel import PrintCancelPagesMixin
from .printing import PrintingPagesMixin
from .recovery import RecoveryPagesMixin
from .settings import SettingsPagesMixin


class FeatherPagesMixin(
        HomePagesMixin,
        QuickActionsPagesMixin,
        FileBrowserPagesMixin,
        PrintingPagesMixin,
        ExcludeObjectsPagesMixin,
        PrintCancelPagesMixin,
        SettingsPagesMixin,
        ModSettingsPagesMixin,
        ModEditorPagesMixin,
        RecoveryPagesMixin,
        ActionPromptPagesMixin,
        FeatherNetworkPagesMixin):
    """Compose the concrete page groups used by the main Feather screen."""


__all__ = (
    "ActionPromptPagesMixin",
    "FeatherPagesMixin",
    "FileBrowserPagesMixin",
    "HomePagesMixin",
    "ModEditorPagesMixin",
    "ModSettingsPagesMixin",
    "PrintCancelPagesMixin",
    "PrintingPagesMixin",
    "RecoveryPagesMixin",
    "SettingsPagesMixin",
)
