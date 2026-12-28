## Lazy product-feature runtime contracts for Feather.

import json
import os
import pathlib
import subprocess
import sys
import types
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).parents[1]
PLUGINS = ROOT / ".py" / "klipper" / "plugins"
sys.path.insert(0, str(PLUGINS))

import feather_screen as FEATHER  # noqa: E402
from feather.features.manager import (  # noqa: E402
    FeatureHostProxy, FeatureLoadError, FeatureSpec, LazyFeatureManager,
)
from ui.lazy import LazyModule, resolve_lazy_export  # noqa: E402
from tests.feather_render_test_helper import RenderCapture  # noqa: E402


class PrintingPageImportTest(unittest.TestCase):
    def test_page_lookup_observes_replacement_in_python_module_registry(self):
        from ff5m_ui.printing import runtime

        name = runtime.__package__ + ".page"
        first = types.SimpleNamespace(PAGE=object())
        second = types.SimpleNamespace(PAGE=object())
        with mock.patch.dict(sys.modules, {name: first}):
            self.assertIs(runtime.get_page(), first.PAGE)
            sys.modules[name] = second
            self.assertIs(runtime.get_page(), second.PAGE)

    def test_initializing_page_uses_import_completion_before_access(self):
        from ff5m_ui.printing import runtime

        name = runtime.__package__ + ".page"
        partial = types.SimpleNamespace(
            PAGE=object(), __spec__=types.SimpleNamespace(_initializing=True))
        completed = types.SimpleNamespace(PAGE=object())
        with mock.patch.dict(sys.modules, {name: partial}):
            with mock.patch.object(runtime.importlib, "import_module", return_value=completed):
                self.assertIs(runtime.get_page(), completed.PAGE)

    def test_blocked_page_import_keeps_python_import_error(self):
        from ff5m_ui.printing import runtime

        with mock.patch.dict(sys.modules, {runtime.__package__ + ".page": None}):
            with self.assertRaises(ModuleNotFoundError):
                runtime.get_page()


class SharedLazyImportTest(unittest.TestCase):
    def test_module_proxy_imports_only_on_first_attribute_access(self):
        module = types.SimpleNamespace(first=1, second=2)
        with mock.patch("ui.lazy.importlib.import_module",
                        return_value=module) as importer:
            proxy = LazyModule("test.lazy_target")
            importer.assert_not_called()

            self.assertEqual(proxy.first, 1)
            self.assertEqual(proxy.second, 2)

        importer.assert_called_once_with("test.lazy_target")

    def test_module_proxy_qualifies_name_internally(self):
        module = types.SimpleNamespace(value=3)
        with mock.patch("ui.lazy.importlib.import_module",
                        return_value=module) as importer:
            proxy = LazyModule("feature.runtime", package="extras")
            self.assertEqual(proxy.value, 3)

        importer.assert_called_once_with("extras.feature.runtime")

    def test_failed_proxy_import_can_be_retried(self):
        module = types.SimpleNamespace(value="ready")
        with mock.patch(
                "ui.lazy.importlib.import_module",
                side_effect=(ImportError("not ready"), module)) as importer:
            proxy = LazyModule("test.retry_target")
            with self.assertRaises(ImportError):
                proxy.value
            self.assertEqual(proxy.value, "ready")

        self.assertEqual(importer.call_count, 2)

    def test_lazy_export_resolves_alias_and_caches_public_value(self):
        namespace = {"__name__": "test.facade"}
        module = types.SimpleNamespace(INTERNAL=object())
        exports = {"PUBLIC": ("implementation", "INTERNAL")}
        with mock.patch("ui.lazy.importlib.import_module",
                        return_value=module) as importer:
            first = resolve_lazy_export(
                namespace, "PUBLIC", exports, "test.facade")
            second = resolve_lazy_export(
                namespace, "PUBLIC", exports, "test.facade")

        self.assertIs(first, module.INTERNAL)
        self.assertIs(second, first)
        self.assertIs(namespace["PUBLIC"], first)
        importer.assert_called_once_with("test.facade.implementation")

    def test_unknown_lazy_export_uses_normal_module_attribute_contract(self):
        with self.assertRaisesRegex(
                AttributeError, "test.facade.*MISSING"):
            resolve_lazy_export(
                {"__name__": "test.facade"}, "MISSING", {})



class LazyImportContractTest(unittest.TestCase):
    def run_clean(self, source):
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(PLUGINS)
        subprocess.run([sys.executable, "-c", source], check=True,
                       env=environment)

    def test_preview_settings_load_only_when_the_settings_button_opens(self):
        self.run_clean("""
import sys
from tests.test_feather_preview_settings import PreviewSettingsTest
fixture = PreviewSettingsTest()
fixture.setUp()
try:
    cold = ('ff5m_ui.parameter_controls', 'ff5m_ui.model_preview.settings')
    assert not [name for name in cold if name in sys.modules]
    assert fixture.controller.feature_manager.peek('settings') is None
    fixture.open_settings()
    assert all(name in sys.modules for name in cold)
    assert fixture.controller.feature_manager.peek('settings') is not None
    fixture.tap('nav.back')
    assert fixture.controller._current_dialog() is None
finally:
    fixture.doCleanups()
""")

    def test_screen_import_keeps_product_features_cold(self):
        self.run_clean("""
import sys
import feather_screen
blocked = (
    'feather.features.ui_test', 'feather_ui_test',
    'feather.features.filament', 'ff5m_ui.filament',
    'feather.features.calibration', 'feather.features.z',
    'feather.features.extruder', 'feather.features.settings',
    'feather.features.benchmark', 'ff5m_ui.benchmark',
    'feather.calibration.z', 'feather.calibration.extruder',
    'feather.settings.mod',
    'feather.model_preview', 'feather.gcode_info',
    'feather.screen.pages.model_preview', 'ff5m_ui.model_preview.actions',
    'ff5m_ui.model_preview.common', 'ff5m_ui.model_preview.page',
    'ff5m_ui.model_preview.print_page',
    'ff5m_ui.model_preview.settings', 'ff5m_ui.parameter_controls',
)
assert not [name for name in blocked if name in sys.modules]
assert 'ff5m_ui.z_offset.constants' in sys.modules
assert not [name for name in sys.modules
            if name.startswith('ff5m_ui.z_offset.') and
            (name.endswith('.page') or name.endswith('.runtime') or
             name.endswith('.actions') or name.endswith('.common'))]
assert not [name for name in sys.modules
            if name.startswith('ff5m_ui.filament')]
assert 'ff5m_ui.heat.page' not in sys.modules
assert not [name for name in sys.modules
            if name.startswith('ff5m_ui.benchmark')]
assert '__getattr__' not in feather_screen.FeatherScreen.__dict__
assert not hasattr(feather_screen, 'ZCalibrationSession')
assert not hasattr(feather_screen, 'ExtruderCalibrationSession')
""")

    def test_controller_construction_keeps_product_features_cold(self):
        self.run_clean("""
import sys
import feather_screen

class Reactor:
    def monotonic(self):
        return 10.0
    def register_callback(self, callback, when=None):
        return None
    def register_async_callback(self, callback):
        return None

class GCode:
    def __init__(self):
        self.commands = {}
        self.immediate = set()
        self.output_handlers = []
    def register_output_handler(self, callback):
        self.output_handlers.append(callback)
    def respond_raw(self, message):
        for callback in self.output_handlers:
            callback(message)
    def register_command(self, name, callback, desc=None):
        self.commands[name] = callback
    def register_immediate_command(self, name):
        assert name in self.commands
        self.immediate.add(name)

class Printer:
    def __init__(self):
        self.reactor = Reactor()
        self.gcode = GCode()
    def get_reactor(self):
        return self.reactor
    def lookup_object(self, name, default=None):
        return self.gcode if name == 'gcode' else default
    def register_event_handler(self, name, callback):
        pass

class Config:
    def __init__(self, blending=None, raster_acceleration=None,
                 preview_cache_kb=None):
        self.printer = Printer()
        self.blending = blending
        self.raster_acceleration = raster_acceleration
        self.preview_cache_kb = preview_cache_kb
    def get_prefix_sections(self, prefix):
        return []
    def get_printer(self):
        return self.printer
    def getboolean(self, name, default=False):
        if name == 'blending' and self.blending is not None:
            return self.blending
        return default
    def getfloat(self, name, default=None, minval=None):
        if name == 'preview_cache_kb' and self.preview_cache_kb is not None:
            return float(self.preview_cache_kb)
        return default
    def get(self, name, default=None):
        if name == 'raster_acceleration' and self.raster_acceleration is not None:
            return self.raster_acceleration
        return default
    def error(self, message):
        return ValueError(message)

feather_screen.FeatherScreen._start_pre_ready_ui = lambda self: None
controller = feather_screen.FeatherScreen(Config())
assert controller.feature_manager.loaded() == ()
assert controller.gcode.immediate == {'FEATHER_ABORT'}
assert controller.blending is True
assert controller.renderer.blending is True
assert controller.raster_acceleration == 'scalar'
assert controller.renderer.raster_acceleration == 'scalar'
assert controller.preview_cache.budget_bytes == 256 * 1024
custom_cache = feather_screen.FeatherScreen(Config(preview_cache_kb=96))
assert custom_cache.preview_cache.budget_bytes == 96 * 1024
disabled = feather_screen.FeatherScreen(Config(False))
assert disabled.blending is False
assert disabled.renderer.blending is False
accelerated = feather_screen.FeatherScreen(Config(raster_acceleration='NeOn'))
assert accelerated.raster_acceleration == 'neon'
assert accelerated.renderer.raster_acceleration == 'neon'
try:
    feather_screen.FeatherScreen(Config(raster_acceleration='dsp'))
except ValueError as error:
    assert 'raster_acceleration must be scalar or neon' in str(error)
else:
    raise AssertionError('invalid raster acceleration was accepted')
blocked = (
    'feather.features.ui_test', 'feather_ui_test',
    'feather.features.filament', 'ff5m_ui.filament',
    'feather.features.calibration', 'feather.features.z',
    'feather.features.extruder', 'feather.features.settings',
    'feather.features.benchmark', 'ff5m_ui.benchmark',
    'feather.calibration.z', 'feather.calibration.extruder',
    'feather.settings.mod',
    'feather.model_preview', 'feather.gcode_info',
    'feather.screen.pages.model_preview', 'ff5m_ui.model_preview.actions',
    'ff5m_ui.model_preview.common', 'ff5m_ui.model_preview.page',
    'ff5m_ui.model_preview.print_page',
)
assert not [name for name in blocked if name in sys.modules]
assert 'ff5m_ui.z_offset.constants' in sys.modules
assert not [name for name in sys.modules
            if name.startswith('ff5m_ui.z_offset.') and
            (name.endswith('.page') or name.endswith('.runtime') or
             name.endswith('.actions') or name.endswith('.common'))]
assert not [name for name in sys.modules
            if name.startswith('ff5m_ui.filament')]
assert 'ff5m_ui.heat.page' not in sys.modules
assert not [name for name in sys.modules
            if name.startswith('ff5m_ui.benchmark')]
controller.gcode.respond_raw("// action:forge_x_shutting_down")
assert controller.renderer.output_frozen
""")

    def test_print_screen_leaves_model_import_to_the_worker(self):
        self.run_clean("""
import sys
from tests.test_feather_print_preview import DeferredPreviewWorker, FEATHER, PrintState, ScreenPage, _controller

worker = DeferredPreviewWorker()
controller = _controller('/data/model.gcode', worker)
controller._setting = lambda name, default=None: default
controller.print_state = PrintState.IDLE
controller.page = ScreenPage.UPDATE_NOTIFICATION
controller.debug = False
controller.toast_until, controller.toast_message = 0, ''
controller.update_notification = FEATHER.ForgeXUpdateNotification(controller, None)
controller._change_print_state(PrintState.PREPARING, 'printing')
assert controller.page == ScreenPage.PRINTING
assert 'print.cancel' in controller.renderer.shown_actions()
assert 'feather.model_preview' not in sys.modules
controller.reactor.flush_callbacks()
assert 'feather.model_preview' not in sys.modules
assert len(worker.submitted) == 1
""")

    def test_model_preview_first_open_loads_only_the_requested_layout(self):
        for mode in ("lab", "file", "print"):
            with self.subTest(mode=mode):
                self.run_clean("""
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from tests.test_feather_print_model_preview import FileController
from feather.files import FileEntry
from ff5m_ui.screen import ScreenPage

controller = FileController()
controller._close_model_preview()
controller._model_preview_render_receipt(SimpleNamespace(token='ordinary-page'))
blocked = ('feather.model_preview', 'feather.gcode_info',
           'ff5m_ui.model_preview.common', 'ff5m_ui.model_preview.page',
           'ff5m_ui.model_preview.print_page')
assert not [name for name in blocked if name in sys.modules]

with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / 'part.gcode'
    path.write_text(chr(10).join((';TIME:3600', ';LAYER_COUNT:10', 'G1 X20', '')))
    controller.selected_file = FileEntry(path.name, str(path))
    mode = %r
    if mode == 'lab':
        controller._open_model_preview(controller.selected_file)
    elif mode == 'file':
        controller._open_selected_model_preview()
    else:
        controller._open_print_model_preview()
    assert 'feather.model_preview' not in sys.modules
    assert 'ff5m_ui.model_preview.common' in sys.modules
    wanted = 'page' if mode == 'lab' else 'print_page'
    other = 'print_page' if mode == 'lab' else 'page'
    assert 'ff5m_ui.model_preview.' + wanted in sys.modules
    assert 'ff5m_ui.model_preview.' + other not in sys.modules
    assert 'ff5m_ui.model_preview.settings' not in sys.modules
    assert 'ff5m_ui.parameter_controls' not in sys.modules
    assert ('feather.gcode_info' in sys.modules) == (mode == 'file')
    state = controller.model_preview
    assert state['session'] is None
    assert state['render_timer'] is not None
    controller._show_page(ScreenPage.PRINTING)
    assert state['cancel'].is_set()
    assert 'ff5m_ui.model_preview.' + other not in sys.modules
    if mode == 'lab':
        controller._open_print_model_preview()
    else:
        controller._open_model_preview(controller.selected_file)
    assert 'ff5m_ui.model_preview.' + other in sys.modules
    controller._close_model_preview()
""" % mode)

    def test_screen_preview_entry_keeps_runtime_cold_until_open_and_owns_one_session(self):
        for mode in ("lab", "file", "print"):
            with self.subTest(mode=mode):
                self.run_clean("""
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from tests.test_feather_workflows import base_controller
from tests.test_feather_print_preview import DeferredPreviewWorker, PreviewReactor
from feather.features.manager import LazyFeatureManager
from feather.files import FileEntry
from ff5m_ui.screen import ScreenPage
from ui import FeatherRenderer
import feather_screen

class Reactor(PreviewReactor):
    def update_timer(self, timer, when):
        pass
    def unregister_timer(self, timer):
        pass

mode = %r
controller = base_controller('printing' if mode == 'print' else 'idle')
controller.feature_manager = LazyFeatureManager(controller, feather_screen.FEATURE_SPECS)
controller.reactor = Reactor()
controller.renderer = FeatherRenderer()
controller.file_worker = DeferredPreviewWorker()
controller._require_idle = lambda: None
controller._setting = lambda key, default=None: default
controller.virtual_sdcard.get_status = lambda now: {'progress': 0.25}
controller.toolhead = SimpleNamespace(get_status=lambda now: {'position': (0, 0, 2, 0)})
controller._close_model_preview()
controller._model_preview_render_receipt(SimpleNamespace(token='ordinary-page'))
assert list(controller._coalesce_model_preview_moves(['ordinary-event'])) == ['ordinary-event']
assert controller.model_preview is None
assert 'feather.screen.pages.model_preview' not in sys.modules
assert 'ff5m_ui.model_preview.actions' not in sys.modules

if mode == 'lab':
    for _ in range(4):
        controller._handle_model_preview_tap()
    assert 'feather.screen.pages.model_preview' not in sys.modules
    controller._handle_model_preview_tap()
    assert controller.model_preview_file_select
    assert controller.file_source == 'internal'
    assert controller.feature_manager.peek('model_preview') is not None
    assert controller.model_preview is None
    assert 'feather.model_preview' not in sys.modules
    assert 'ff5m_ui.model_preview.page' not in sys.modules

with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / 'part.gcode'
    path.write_text(';TIME:60\\nG1 X20\\n')
    controller.selected_file = FileEntry(path.name, str(path))
    controller.virtual_sdcard.file_path = lambda: str(path)
    if mode == 'lab':
        controller._open_model_preview(controller.selected_file)
    elif mode == 'file':
        controller._open_selected_model_preview()
    else:
        controller._open_print_model_preview()
    feature = controller.feature_manager.peek('model_preview')
    state = controller.model_preview
    assert state is feature.model_preview
    assert state['mode'] == mode
    assert state['session'] is None
    assert 'feather.screen.pages.model_preview' in sys.modules
    assert 'ff5m_ui.model_preview.actions' in sys.modules
    other = 'print_page' if mode == 'lab' else 'page'
    assert 'ff5m_ui.model_preview.' + other not in sys.modules
    controller._show_page(ScreenPage.PRINTING)
    assert state['cancel'].is_set()
    assert controller.model_preview is None
    assert controller.feature_manager.peek('model_preview') is feature
""" % mode)

    def test_preview_layout_import_failure_can_be_retried_without_starting_work(self):
        self.run_clean("""
import importlib
import sys
from unittest import mock
from tests.test_feather_print_model_preview import FileController

controller = FileController()
original_import = importlib.import_module
failed = False

def import_module(name, package=None):
    global failed
    if name == 'ff5m_ui.model_preview.print_page' and not failed:
        failed = True
        raise ImportError('preview layout unavailable')
    return original_import(name, package)

with mock.patch('ui.lazy.importlib.import_module', side_effect=import_module):
    try:
        controller._open_print_model_preview()
    except ImportError as error:
        assert str(error) == 'preview layout unavailable'
    else:
        raise AssertionError('import failure was hidden')
    assert controller.model_preview is None
    assert controller.file_worker.submitted == []
    assert 'ff5m_ui.model_preview.print_page' not in sys.modules
    controller._open_print_model_preview()
    assert controller.model_preview['mode'] == 'print'
    assert 'ff5m_ui.model_preview.print_page' in sys.modules
    assert 'ff5m_ui.model_preview.page' not in sys.modules
    controller._close_model_preview()
""")

    def test_features_load_sequentially_and_are_singletons(self):
        self.run_clean("""
import sys
sys.path.append(%r)
import feather_screen
from feather.features.manager import LazyFeatureManager
from ff5m_ui.screen import ScreenPage
from ui import FeatherRenderer
from tests.feather_render_test_helper import RenderCapture

class Host:
    pass

host = Host()
host.renderer = FeatherRenderer()
RenderCapture(host.renderer)
host._setting = lambda key, default: default
from types import SimpleNamespace
host.reactor = SimpleNamespace(monotonic=lambda: 0)
host.toolhead = SimpleNamespace(get_status=lambda eventtime: {
    "axis_minimum": (-125, -125, -10),
    "axis_maximum": (125, 125, 230),
})
host.feature_manager = LazyFeatureManager(host, feather_screen.FEATURE_SPECS)
manager = host.feature_manager
filament = manager.get('filament')
assert filament is manager.get('filament')
assert 'feather.features.filament' in sys.modules
assert 'ff5m_ui.filament.runtime' in sys.modules
assert 'ff5m_ui.filament.material.page' not in sys.modules
assert 'ff5m_ui.filament.action.page' not in sys.modules
calibration = manager.get('calibration')
calibration.render(ScreenPage.CALIBRATION_HOME)
assert calibration is manager.get('calibration')
assert 'feather.features.calibration' in sys.modules
assert 'feather.features.z' not in sys.modules
assert 'feather.features.extruder' not in sys.modules
assert 'feather.features.settings' not in sys.modules
z_feature = manager.get('z')
assert z_feature is manager.get('z')
assert 'feather.calibration.z' in sys.modules
assert not [name for name in sys.modules
            if name.startswith('ff5m_ui.z_offset') and name.endswith('.page')]
z_feature.page_content(ScreenPage.SAFE_Z_BRIEFING)
pages = [name for name in sys.modules
         if name.startswith('ff5m_ui.z_offset') and name.endswith('.page')]
assert pages == ['ff5m_ui.z_offset.safe_briefing.page'], pages
manager.get('extruder')
assert 'feather.calibration.extruder' in sys.modules
manager.get('settings')
assert 'feather.settings.mod' in sys.modules
""" % str(ROOT))

    def test_z_offset_constants_do_not_load_actions_or_pages(self):
        self.run_clean("""
import sys
from ff5m_ui.z_offset.constants import (
    PAPER_DEFAULT_STEP, PAPER_STEPS, Z_WEIGHT_DANGER,
)

assert PAPER_DEFAULT_STEP in PAPER_STEPS
assert Z_WEIGHT_DANGER > 0
assert 'ff5m_ui.z_offset.constants' in sys.modules
assert not [name for name in sys.modules
            if name.startswith('ff5m_ui.z_offset.') and
            name != 'ff5m_ui.z_offset.constants']
""")

    def test_z_offset_public_actions_remain_lazy_exports(self):
        self.run_clean("""
import sys
import ff5m_ui.z_offset as z_offset

assert 'ff5m_ui.z_offset.actions' not in sys.modules
assert z_offset.Adjustment.CLOSER.value == 'closer'
assert 'ff5m_ui.z_offset.actions' in sys.modules
assert not [name for name in sys.modules
            if name.startswith('ff5m_ui.z_offset') and name.endswith('.page')]
""")

    def test_klipper_package_feature_uses_the_product_page_keys(self):
        self.run_clean("""
import os
import pathlib
import sys
import tempfile

plugins = pathlib.Path(os.environ['PYTHONPATH']).resolve()
with tempfile.TemporaryDirectory() as directory:
    os.symlink(str(plugins), os.path.join(directory, 'extras'))
    sys.path.insert(0, directory)
    import extras.feather_screen as feather_screen

    manager = feather_screen.LazyFeatureManager(
        object(), feather_screen.FEATURE_SPECS)
    feature = manager.get('calibration')
    feature_module = sys.modules[type(feature).__module__]
    assert feature_module.ScreenPage is feather_screen.ScreenPage
""")

    def test_klipper_fallback_feature_uses_the_product_page_keys(self):
        source = """
import os
import pathlib
import sys
import tempfile

plugins = pathlib.Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory() as directory:
    os.symlink(str(plugins), os.path.join(directory, 'extras'))
    sys.path.insert(0, directory)
    import extras.feather_screen as feather_screen

    manager = feather_screen.LazyFeatureManager(
        object(), feather_screen.FEATURE_SPECS)
    feature = manager.get('calibration')
    feature_module = sys.modules[type(feature).__module__]
    assert feature_module.ScreenPage is feather_screen.ScreenPage
"""
        environment = dict(os.environ)
        environment.pop("PYTHONPATH", None)
        result = subprocess.run(
            [sys.executable, "-c", source, str(PLUGINS)],
            env=environment, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class DeclaredLazyImportTest(unittest.TestCase):
    """A lazy import fails only when it is first used (a page opening), so every one the product declares must
    resolve: each module-level LazyModule and each name a module exports in __all__."""

    def test_every_declared_lazy_import_resolves(self):
        source = """
import importlib, json, pathlib, sys
from ui.lazy import LazyModule
plugins = pathlib.Path(sys.argv[1])
failures, proxies, exports = [], 0, 0
for package in ("feather", "ff5m_ui"):
    for path in sorted((plugins / package).rglob("*.py")):
        parts = path.relative_to(plugins).with_suffix("").parts
        name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        try:
            module = importlib.import_module(name)
        except Exception as error:
            failures.append([name, None, repr(error)])
            continue
        for attribute, value in list(vars(module).items()):
            if isinstance(value, LazyModule):
                proxies += 1
                try:
                    value.__name__
                except Exception as error:
                    failures.append([name, attribute, repr(error)])
        for attribute in getattr(module, "__all__", ()):
            exports += 1
            try:
                getattr(module, attribute)
            except Exception as error:
                failures.append([name, attribute, repr(error)])
print(json.dumps({"failures": failures, "proxies": proxies, "exports": exports}))
"""
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(PLUGINS)
        result = subprocess.run([sys.executable, "-c", source, str(PLUGINS)], env=environment,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        found = json.loads(result.stdout.splitlines()[-1])
        self.assertEqual(found["failures"], [])
        self.assertTrue(found["proxies"] and found["exports"], found)  # the walk reached the product's modules

    def test_a_proxy_to_a_missing_module_fails_on_first_use(self):
        proxy = LazyModule("feather.no_such_module_for_this_test")
        with self.assertRaises(ModuleNotFoundError):
            proxy.__name__


class FeatureHostProxyTest(unittest.TestCase):
    def test_recovery_progress_reset_belongs_to_calibration_feature(self):
        from feather.features.calibration import CalibrationFeature

        host = types.SimpleNamespace(heating_materials=())
        feature = CalibrationFeature(host)
        feature.calibration_progress_key = ("mesh", ("PREP", "LEVEL"))
        feature.calibration_seen_phases = {"PREP", "LEVEL"}

        feature.begin_recovery()

        self.assertEqual(feature.calibration_kind, "recovery")
        self.assertIsNone(feature.calibration_progress_key)
        self.assertEqual(feature.calibration_seen_phases, set())
        self.assertFalse(hasattr(host, "calibration_progress_key"))

    def test_screw_result_actions_resolve_through_the_component_page(self):
        from feather.features.calibration import CalibrationFeature
        from ff5m_ui.calibration_screws import actions as calibration_screws

        host = types.SimpleNamespace(heating_materials=())
        feature = CalibrationFeature(host)
        feature.calibration_kind = "screws"
        feature.calibration_results = [
            {"name": "rear left screw", "direction": "BASE", "turns": "-"},
        ]
        handled = []
        feature._handle_calibration_action = handled.append

        action = feature.resolve_semantic_action(
            FEATHER.ScreenPage.CALIBRATION_RESULT, "cal.repeat")

        self.assertIs(action, calibration_screws.REPEAT)
        self.assertTrue(feature.handle_semantic_action(
            FEATHER.ScreenPage.CALIBRATION_RESULT, action))
        self.assertEqual(handled, ["cal.repeat"])

    def test_shared_controller_fields_are_explicit_properties(self):
        host = types.SimpleNamespace(page=1, previous_page=0)
        proxy = FeatureHostProxy(host)

        proxy.page = 2
        proxy.previous_page = 1
        proxy.local_state = "feature-only"

        self.assertEqual(host.page, 2)
        self.assertEqual(host.previous_page, 1)
        self.assertFalse(hasattr(host, "local_state"))
        self.assertEqual(proxy.local_state, "feature-only")


class FeatureManagerTest(unittest.TestCase):
    def test_update_and_deactivate_do_not_load_cold_features(self):
        manager = LazyFeatureManager(object(), (
            FeatureSpec("cold", "module_that_must_not_load", "Factory", (1,)),
        ))

        manager.update(1.0)
        manager.update_view(1.0)
        manager.notify("on_gcode_output", "message")
        self.assertEqual(manager.safety_active_reasons(1.0), ())
        self.assertEqual(manager.safety_armed_reasons(1, 1.0), ())
        manager.deactivate()

        self.assertEqual(manager.loaded(), ())

    def test_safety_hooks_only_query_loaded_feature_instances(self):
        module_name = "_feather_test_safety_feature"
        module = types.ModuleType(module_name)

        class Factory:
            def __init__(self, host):
                pass

            def safety_active_reasons(self, eventtime):
                return ("background-task",)

            def safety_armed_reasons(self, page, eventtime):
                return ("page-controls",)

        module.Factory = Factory
        sys.modules[module_name] = module
        try:
            manager = LazyFeatureManager(object(), (
                FeatureSpec("safe", module_name, "Factory", (7,)),
            ))
            self.assertEqual(manager.safety_active_reasons(1.0), ())
            self.assertEqual(manager.safety_armed_reasons(7, 1.0), ())
            manager.get("safe")
            self.assertEqual(manager.safety_active_reasons(1.0),
                             ("background-task",))
            self.assertEqual(manager.safety_armed_reasons(7, 1.0),
                             ("page-controls",))
        finally:
            sys.modules.pop(module_name, None)

    def test_failed_and_circular_factories_are_not_cached(self):
        failing_name = "_feather_test_failing_feature"
        circular_name = "_feather_test_circular_feature"
        failing = types.ModuleType(failing_name)
        circular = types.ModuleType(circular_name)

        class FailingFactory:
            def __init__(self, host):
                raise RuntimeError("factory failed")

        failing.Factory = FailingFactory
        sys.modules[failing_name] = failing
        try:
            manager = LazyFeatureManager(object(), (
                FeatureSpec("failing", failing_name, "Factory"),
            ))
            with self.assertRaisesRegex(FeatureLoadError, "factory failed"):
                manager.get("failing")
            self.assertIsNone(manager.peek("failing"))

            holder = {}

            class CircularFactory:
                def __init__(self, host):
                    holder["manager"].get("circular")

            circular.Factory = CircularFactory
            sys.modules[circular_name] = circular
            holder["manager"] = LazyFeatureManager(object(), (
                FeatureSpec("circular", circular_name, "Factory"),
            ))
            with self.assertRaisesRegex(FeatureLoadError, "Circular"):
                holder["manager"].get("circular")
            self.assertIsNone(holder["manager"].peek("circular"))
        finally:
            sys.modules.pop(failing_name, None)
            sys.modules.pop(circular_name, None)


class ControllerFeatureRoutingTest(unittest.TestCase):
    @staticmethod
    def controller():
        controller = FEATHER.FeatherScreen.__new__(FEATHER.FeatherScreen)
        controller.reactor = type("Reactor", (), {
            "monotonic": lambda self: 100.0,
            "register_callback": lambda self, callback, when=None: None,
        })()
        controller.renderer = FEATHER.FeatherRenderer()
        RenderCapture(controller.renderer)
        controller.page = FEATHER.ScreenPage.CONTROL_HOME
        controller.previous_page = FEATHER.ScreenPage.IDLE_HOME
        controller.print_state = FEATHER.PrintState.IDLE
        controller.last_action_time = -1.0
        controller.pending_action = None
        controller.command_depth = 0
        controller.busy_message = None
        controller.toast_until, controller.toast_message = 0.0, ""
        controller.boot_screen_held = False
        controller.touch_available = None
        controller.system_shutdown_active = False
        controller.filament_material = "PLA"
        controller.heating_materials = ("PLA",)
        controller.heating_profiles = {"PLA": (220, 60)}
        controller.cold_pull_materials = ()
        controller.cold_pull_profiles = {}
        controller.temperature_wait = None
        controller._setting = lambda key, default: default
        controller._cancel_delayed_tasks = lambda: None
        controller._require_idle = lambda: None
        controller.feature_manager = LazyFeatureManager(
            controller, FEATHER.FEATURE_SPECS)
        return controller

    def test_z_entry_loads_safe_z_before_the_cleaning_confirmation(self):
        controller = self.controller()
        controller.extruder = types.SimpleNamespace(heater=types.SimpleNamespace(max_temp=300))
        controller.heater_bed = types.SimpleNamespace(max_temp=130)
        manager = controller.feature_manager

        controller._show_page(FEATHER.ScreenPage.CALIBRATION_HOME)
        common = manager.peek("calibration")
        self.assertIsNotNone(common)
        self.assertIsNone(manager.peek("z"))
        self.assertNotIn("calibration_kind", controller.__dict__)

        from feather.features import z as feather_feature_z
        started = []
        def start(feature):
            started.append(feature)
            feature._show_page(FEATHER.ScreenPage.SAFE_Z_BRIEFING)
        with mock.patch.object(
                feather_feature_z.ZCalibrationFeature,
                "start_calibration", start):
            controller._dispatch_action("cal.z")
        self.assertEqual(controller.page, FEATHER.ScreenPage.SAFE_Z_BRIEFING)
        self.assertEqual(common.calibration_kind, "z")
        self.assertEqual(started, [manager.peek("z")])

        from ff5m_ui.z_offset.actions import SAFE_SKIP
        manager.get("z")._handle_z_offset_command(SAFE_SKIP)
        self.assertEqual(controller.page, FEATHER.ScreenPage.CALIBRATION_CONFIRM)
        preparing = []
        with mock.patch.object(
                feather_feature_z.ZCalibrationFeature,
                "start_preparation", lambda feature: preparing.append(feature)):
            controller.last_action_time = -1.0
            controller._dispatch_action("cal.confirm")

        self.assertEqual(preparing, [manager.peek("z")])
        self.assertIs(manager.get("z"), manager.peek("z"))

    def test_filament_pages_load_their_declarations_only_when_opened(self):
        controller = self.controller()
        controller.extruder = type("Extruder", (), {
            "heater": type("Heater", (), {
                "min_temp": 0, "max_temp": 300})(),
            "min_extrude_temp": 170.0,
            "get_status": lambda self, eventtime: {
                "temperature": 25.0, "target": 0.0},
        })()
        controller.heater_bed = type("Bed", (), {
            "min_temp": 0, "max_temp": 130,
            "get_status": lambda self, eventtime: {
                "temperature": 25.0, "target": 0.0},
        })()
        manager = controller.feature_manager

        self.assertIsNone(manager.peek("filament"))
        controller._show_page(FEATHER.ScreenPage.FILAMENT_MATERIAL)

        self.assertIsNotNone(manager.peek("filament"))
        self.assertEqual(controller.page, FEATHER.ScreenPage.FILAMENT_MATERIAL)

        controller._show_page(FEATHER.ScreenPage.FILAMENT_ACTION)
        self.assertEqual(controller.page, FEATHER.ScreenPage.FILAMENT_ACTION)

    def test_z_pages_always_arm_abort(self):
        controller = self.controller()
        status = {"homed_axes": ""}
        controller.toolhead = type("Toolhead", (), {
            "get_status": lambda self, eventtime: status,
        })()
        feature = controller.feature_manager.get("z")
        pages = (
            FEATHER.ScreenPage.CALIBRATION_Z,
            FEATHER.ScreenPage.Z_OFFSET_SUMMARY,
            FEATHER.ScreenPage.Z_OFFSET_PAPER_BRIEFING,
            FEATHER.ScreenPage.Z_OFFSET_PAPER,
            FEATHER.ScreenPage.SAFE_Z_BRIEFING,
            FEATHER.ScreenPage.SAFE_Z_CALIBRATION,
            FEATHER.ScreenPage.LIVE_Z_OFFSET,
        )

        for page in pages:
            self.assertEqual(
                feature.safety_armed_reasons(page, 1.0), ("z-controls",))

        status["homed_axes"] = "z"
        for page in pages:
            self.assertEqual(
                feature.safety_armed_reasons(page, 2.0), ("z-controls",))

    def test_settings_state_and_modal_flags_live_on_feature(self):
        controller = self.controller()
        controller.params = type("Params", (), {"variables": {}})()
        controller.chamber_light = None

        controller._show_page(FEATHER.ScreenPage.SETTINGS)
        settings = controller.feature_manager.peek("settings")

        self.assertIsNotNone(settings)
        self.assertNotIn("mod_update_pending", controller.__dict__)
        self.assertFalse(controller.feature_manager.input_blocked)
        settings.mod_update_pending = True
        self.assertTrue(controller.feature_manager.input_blocked)
        self.assertTrue(controller.feature_manager.theme_update_blocked)


if __name__ == "__main__":
    unittest.main()
