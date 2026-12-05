"""Host suite partition contracts."""

import unittest
from tests import run_host_tests as runner


class SuiteSelectionTest(unittest.TestCase):
    def setUp(self):
        self.modules = tuple(path.name for path in runner.TESTS.glob("test_*.py"))

    def test_suites_partition_every_discovered_module(self):
        core = set(runner.select_modules(self.modules, "core"))
        feather = set(runner.select_modules(self.modules, "feather"))
        self.assertTrue(core)
        self.assertTrue(feather)
        self.assertFalse(core & feather)
        self.assertEqual(core | feather, set(runner.select_modules(self.modules)))

    def test_new_unclassified_module_is_in_public_suite(self):
        new = "test_new_unclassified.py"
        modules = self.modules + (new,)
        self.assertIn(new, runner.select_modules(modules, "core"))
        self.assertNotIn(new, runner.select_modules(modules, "feather"))

    def test_missing_classified_module_is_an_error(self):
        missing = next(iter(runner.FEATHER_MODULES))
        with self.assertRaisesRegex(ValueError, "missing test modules"):
            runner.select_modules(name for name in self.modules if name != missing)

    def test_init_only_preserves_the_original_modules(self):
        self.assertEqual(runner.select_modules(self.modules, init_only=True),
                         runner.INIT_MODULES)


if __name__ == "__main__":
    unittest.main()
