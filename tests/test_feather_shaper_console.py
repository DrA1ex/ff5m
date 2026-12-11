# Universal shaper inspection and legacy PNG export contracts.
# Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
# This file may be distributed under the terms of the GNU GPLv3 license.

import types
import unittest

from tests.test_shaper_console import NATIVE, PLOT_PYTHON, ShaperPipelineFixture


@unittest.skipUnless(NATIVE and PLOT_PYTHON, "Set native helper and legacy plot Python for the complete workflow")
class FeatherShaperPipelineTests(ShaperPipelineFixture, unittest.TestCase):
    def attach_feather(self, miss_begin=False):
        from tests.test_feather_lazy_features import ControllerFeatureRoutingTest
        from tests.test_feather_screen import StatusObject
        from ff5m_ui.screen import ScreenPage
        from tests.feather_render_test_helper import RenderCapture
        self.host = ControllerFeatureRoutingTest.controller()
        self.host.printer = self.instance.printer
        self.host.reactor = self.instance.reactor
        self.host.operation_context = self.objects["operation_context"]
        self.objects["forge_shaper"] = self.instance
        self.host.print_stats = StatusObject({"state": "standby"})
        self.host.virtual_sdcard = types.SimpleNamespace(is_active=lambda: False)
        self.host._prompt_draft = None
        self.callbacks = []
        self.host.reactor.register_callback = self.callbacks.append
        self.host._run_script = self.run_macro
        self.capture = RenderCapture(self.host.renderer)
        self.progress_seen = []
        if not miss_begin:
            self.instance.printer.register_event_handler("operation_context:begin", self.host._handle_operation_begin)
        self.instance.printer.register_event_handler("operation_context:end", self.host._handle_operation_end)
        def observe():
            self.host._update_operation_context(self.instance.reactor.monotonic())
            self.host.feature_manager.update(self.instance.reactor.monotonic())
            self.progress_seen.append(self.host.page == ScreenPage.CALIBRATION_PROGRESS
                                      and self.capture.latest.has_action("cal.cancel"))
        self.standard.observe = observe
        return self.host.feature_manager.get("calibration") if not miss_begin else None

    def finish_feather_callbacks(self):
        callbacks, self.callbacks[:] = self.callbacks[:], []
        for callback in callbacks:
            callback(self.instance.reactor.monotonic())

    def test_console_macro_is_adopted_by_feather_and_shows_automatically_staged_settings(self):
        from ff5m_ui.screen import ScreenPage
        self.attach_feather()
        for _ in range(2):
            self.run_macro("FORGE_SHAPER SWEEP=0 AXIS=x")
            self.finish_feather_callbacks()
            self.assertEqual(self.host.page, ScreenPage.CALIBRATION_RESULT)
            feature = self.host.feature_manager.peek("calibration")
            self.assertIs(feature.shaper.view.results, self.instance.record.results)
            self.assertTrue(self.capture.latest.has_action("cal.shaper.save"))
            self.assertEqual(self.capture.latest.button("cal.shaper.apply").state, "selected")
            result = self.instance.record.results["x"]
            chosen = next(fit for fit in result["shapers"] if fit["name"] == result["recommended"])
            self.assertTrue(self.capture.latest.has_text("%s %.1fHz *" % (chosen["name"].upper(), chosen["freq"])))
        self.assertTrue(self.progress_seen)
        self.assertTrue(all(self.progress_seen))

    def test_feather_adopts_an_already_running_measurement_from_context_snapshot(self):
        from ff5m_ui.screen import ScreenPage
        self.attach_feather(miss_begin=True)
        self.run_macro("FORGE_SHAPER_CALIBRATE SWEEP=0 AXIS=y")
        self.finish_feather_callbacks()
        self.assertTrue(self.progress_seen)
        self.assertTrue(all(self.progress_seen))
        self.assertEqual(self.host.page, ScreenPage.CALIBRATION_RESULT)
        self.assertTrue(self.capture.latest.has_action("cal.shaper.apply"))
        self.assertTrue(self.host.feature_manager.peek('calibration').shaper.view.can_save)

    def test_feather_start_applies_recommendations_without_saving_or_exporting(self):
        from ff5m_ui.screen import ScreenPage
        feature = self.attach_feather()
        feature.calibration_kind = "shaper"
        feature._active_shaper().sweep = False
        feature._start_calibration()
        self.finish_feather_callbacks()
        self.assertEqual(self.host.page, ScreenPage.CALIBRATION_RESULT)
        self.assertIs(feature.shaper.view.results, self.instance.record.results)
        self.assertEqual(feature.shaper.selections, {
            'x': {'name': 'mzv', 'freq': 42.6}, 'y': {'name': 'mzv', 'freq': 42.6}})
        self.assertEqual(len(self.settings), 4)
        self.assertEqual(self.objects['input_shaper'].live, {
            'x': {'type': 'mzv', 'freq': 42.6}, 'y': {'type': 'mzv', 'freq': 42.6}})
        self.assertTrue(feature.shaper.view.can_save)
        self.assertFalse((self.directory / "plots").exists())
        self.assertFalse(self.objects["toolhead"].motors_enabled)

if __name__ == "__main__":
    unittest.main()
