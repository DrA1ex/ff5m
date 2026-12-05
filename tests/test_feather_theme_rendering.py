## Theme resolution, schema, and catalog lifecycle tests.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import json
import pathlib
import re
import tempfile
import unittest

from tests.test_theme_catalog import ui, _base_colors, _theme, _HEX


class FeatherThemeRenderingTest(unittest.TestCase):
    def test_button_accent_changes_visual_identity_without_changing_state(self):
        renderer = ui.FeatherRenderer()
        renderer._palette = ui.resolve_theme(_base_colors(), {
            "temperature_bed": "abcdef",
        })

        enabled = "\n".join(renderer.button(
            "bed", 0, 0, 80, 40, "BED", state="enabled",
            accent=ui.ThemeRole.TEMPERATURE_BED))
        disabled = "\n".join(renderer.button(
            "bed.disabled", 0, 0, 80, 40, "BED", state="disabled",
            accent=ui.ThemeRole.TEMPERATURE_BED))

        self.assertIn("--border abcdef", enabled)
        self.assertIn("--text-color abcdef", enabled)
        self.assertIn("--id ", enabled)
        self.assertNotIn("abcdef", disabled)
        self.assertNotIn("--id ", disabled)

    def test_renderer_requires_typed_tokens_but_accepts_custom_hex(self):
        renderer = ui.FeatherRenderer()
        self.assertRegex(renderer.color(ui.ThemeColor.PRIMARY), _HEX)
        self.assertRegex(
            renderer.color(ui.ThemeRole.TEMPERATURE_BED), _HEX)
        self.assertEqual(renderer.color("35d9e6"), "35d9e6")
        with self.assertRaises(ValueError):
            renderer.color("primary")
        with self.assertRaises(ValueError):
            renderer.color("not-a-theme-token")
        with self.assertRaises(TypeError):
            renderer.color(object())

    def test_user_refresh_reuses_bundled_snapshot_and_reloads_user_theme(self):
        with tempfile.TemporaryDirectory() as root:
            root = pathlib.Path(root)
            bundled = root / "bundled"
            user = root / "user"
            bundled.mkdir()
            user.mkdir()
            (bundled / "theme.schema.json").write_text(
                pathlib.Path(ui.THEME_SCHEMA_PATH).read_text(encoding="utf-8"),
                encoding="utf-8")

            base = _theme("BASE", _base_colors(primary="111111"))
            (bundled / "base.json").write_text(
                json.dumps(base), encoding="utf-8")
            renderer = ui.FeatherRenderer(
                theme_directories=(str(bundled), str(user)))
            renderer.set_theme("BASE")
            self.assertEqual(
                renderer.color(ui.ThemeColor.PRIMARY), "111111")

            base["colors"]["primary"] = "222222"
            (bundled / "base.json").write_text(
                json.dumps(base), encoding="utf-8")
            custom = _theme(
                "CUSTOM", _base_colors(primary="abcdef"),
                roles={"temperature_bed": "fedcba"})
            (user / "custom.json").write_text(
                json.dumps(custom), encoding="utf-8")

            renderer.reload_user_themes()
            renderer.set_theme("BASE")
            self.assertEqual(
                renderer.color(ui.ThemeColor.PRIMARY), "111111")
            renderer.set_theme("CUSTOM")
            self.assertEqual(
                renderer.color(ui.ThemeColor.PRIMARY), "abcdef")
            self.assertEqual(
                renderer.color(ui.ThemeRole.TEMPERATURE_BED), "fedcba")

            custom["colors"]["primary"] = "123456"
            custom["roles"]["temperature_bed"] = "primary"
            (user / "custom.json").write_text(
                json.dumps(custom), encoding="utf-8")
            renderer.reload_user_themes()
            self.assertEqual(
                renderer.color(ui.ThemeColor.PRIMARY), "123456")
            self.assertEqual(
                renderer.color(ui.ThemeRole.TEMPERATURE_BED), "123456")

            renderer.reload_themes()
            renderer.set_theme("BASE")
            self.assertEqual(
                renderer.color(ui.ThemeColor.PRIMARY), "222222")

    def test_role_override_changes_actual_rendered_output(self):
        with tempfile.TemporaryDirectory() as root:
            root = pathlib.Path(root)
            bundled = root / "bundled"
            bundled.mkdir()
            (bundled / "theme.schema.json").write_text(
                pathlib.Path(ui.THEME_SCHEMA_PATH).read_text(encoding="utf-8"),
                encoding="utf-8")
            document = _theme(
                "CUSTOM", roles={"temperature_bed": "abcdef"})
            (bundled / "custom.json").write_text(
                json.dumps(document), encoding="utf-8")

            renderer = ui.FeatherRenderer(theme_directories=(str(bundled),))
            renderer.set_theme("CUSTOM")
            command = renderer.text(
                10, 10, "BED", ui.ThemeRole.TEMPERATURE_BED)
            self.assertIn("-c abcdef", command)

if __name__ == "__main__":
    unittest.main()
