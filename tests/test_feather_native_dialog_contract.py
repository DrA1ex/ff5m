## Host-side contracts for optional OpenAI-compatible UI visual checks.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).parents[1]


class NativeDialogContractTest(unittest.TestCase):
    def setUp(self):
        plugins = ROOT / ".py" / "klipper" / "plugins"
        self.enterContext(mock.patch.object(sys, "path", [str(plugins), *sys.path]))
        from ff5m_ui import dialogs
        self.dialogs = dialogs

    def render(self, kind, fixture):
        from ui import FeatherRenderer
        from feather_screen import FeatherScreen, ScreenDialog, ScreenPage
        from tests.feather_render_test_helper import RenderCapture

        renderer = FeatherRenderer()
        capture = RenderCapture(renderer)
        screen = FeatherScreen.__new__(FeatherScreen)
        screen.renderer = renderer
        screen.page = ScreenPage.IDLE_HOME
        screen._paint_page = lambda: None
        if kind == "message":
            content = {
                "message": fixture["message"], "title": fixture.get("title"),
                "actions": tuple(tuple(button) for button in fixture.get(
                    "buttons", ((self.dialogs.OK, "OK", "enabled"),))),
            }
        else:
            content = {
                "message": fixture["message"], "category": fixture.get("category", ""),
                "recovery": fixture["recovery"], "terminal": False,
            }
        instance = screen._show_dialog(ScreenDialog[kind.upper()], content=content)
        if fixture.get("page"):
            screen._ensure_screen_root().write_layer(instance, {self.dialogs.DialogState.PAGE: fixture["page"]})
        frame = capture.latest
        screen._close_dialog(instance)
        return frame

    def test_error_dialog_preserves_recovery_actions(self):
        for recovery, action, title in (
                ("restart", "error.restart", "KLIPPER ERROR"),
                ("firmware_restart", "error.firmware_restart", "MCU RESTART REQUIRED"),
                (None, None, "KLIPPER IS NOT READY")):
            with self.subTest(recovery=recovery):
                frame = self.render("error", {
                    "message": "Connection failed", "recovery": recovery,
                })
                self.assertIn(title.upper(), [item.value for item in frame.texts])
                self.assertEqual(set(frame.buttons), {action} if action else set())

    def test_shutdown_dialog_uses_product_specific_explanation(self):
        frame = self.render("error", {
            "message": "Shutdown due to webhooks request. Restart firmware.",
            "category": "shutdown", "recovery": "firmware_restart",
        })
        self.assertIn("REMOTE SHUTDOWN", [item.value for item in frame.texts])
        self.assertIn("error.firmware_restart", frame.buttons)

    def test_message_dialog_preserves_title_body_and_custom_actions(self):
        for fixture, title, actions in (
                ({"title": "Print finished", "message": ""},
                 "Print finished", {"message.ok"}),
                ({"title": "Print cancelled", "message": "FILAMENT RUNOUT"},
                 "Print cancelled", {"message.ok"}),
                ({"message": "Save the active mesh?", "buttons": [
                    [self.dialogs.SAVE_MESH, "SAVE & RESTART", "enabled"],
                    [self.dialogs.OK, "LATER", "enabled"]]},
                 "Save bed mesh?", {"mesh.save", "message.ok"})):
            with self.subTest(title=title):
                frame = self.render("message", fixture)
                self.assertIn(title.upper(), [item.value for item in frame.texts])
                self.assertEqual(set(frame.buttons), actions)
                if fixture["message"]:
                    self.assertIn(fixture["message"], [item.value for item in frame.texts])

    def test_dialog_fixtures_render_requested_page(self):
        for kind in ("message", "error"):
            with self.subTest(kind=kind):
                fixture = {
                    "message": "\n".join("Line %02d" % i for i in range(100)),
                    "recovery": "restart",
                }
                first = self.render(kind, fixture)
                second = self.render(kind, dict(fixture, page=1))
                self.assertNotEqual([item.value for item in first.texts],
                                    [item.value for item in second.texts])
                self.assertTrue(second.has_action(self.dialogs.PREVIOUS_PAGE.wire_id))

if __name__ == "__main__":
    unittest.main()
