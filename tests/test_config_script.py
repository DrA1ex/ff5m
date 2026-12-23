"""Behavioral contracts for the shell configuration helper."""

## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

import pathlib
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).parents[1]
ZCONF = ROOT / ".shell" / "commands" / "zconf.sh"
DEFAULT_VARIABLES = ROOT / ".cfg" / "default" / "variables.cfg"


def run(*arguments):
    return subprocess.run(
        ["bash", str(ZCONF), *map(str, arguments)],
        text=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


class ConfigScriptTest(unittest.TestCase):
    def test_get_removes_only_matching_outer_quotes_and_unquoted_whitespace(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "variables.cfg"
            for stored, expected in (
                    ("USER_DEFINED", "USER_DEFINED"),
                    ("'USER_DEFINED'", "USER_DEFINED"),
                    ('"USER_DEFINED"', "USER_DEFINED"),
                    ('"  Bob\'s camera  "', "  Bob's camera  "),
                    ("''", ""),
                    ("'mismatched\"", "'mismatched\"")):
                with self.subTest(stored=stored):
                    path.write_text(f"[Variables]\nkey =  {stored} \t\n")
                    result = run(path, "--get", "key", "missing")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, expected + "\n")

    def test_get_uses_default_when_file_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = pathlib.Path(directory) / "variables.cfg"

            result = run(missing, "--get", "use_swap", "MMC")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "MMC")

    def test_set_appends_on_new_line_when_final_newline_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "variables.cfg"
            for original, expected in (
                    (DEFAULT_VARIABLES.read_text(), "[Variables]\ncamera=1\n"),
                    ("[Variables]", "[Variables]\ncamera=1\n"),
                    ("[Variables]\nsound = 0", "[Variables]\nsound = 0\ncamera=1\n"),
                    ("[Variables]\n", "[Variables]\ncamera=1\n"),
                    ("", "camera=1\n")):
                with self.subTest(original=original):
                    path.write_text(original)
                    result = run(path, "--set", "camera=1")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(path.read_text(), expected)

    def test_set_rejects_missing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = pathlib.Path(directory) / "variables.cfg"

            result = run(missing, "--set", "use_swap=MMC")

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("doesn't exists", result.stdout)


if __name__ == "__main__":
    unittest.main()
