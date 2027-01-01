"""Call Moonraker's registered update endpoints with real configuration, files and ZIPs."""
import asyncio
import importlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch
import zipfile


ROOT = Path(__file__).parents[1]
SOURCE = ROOT / ".root/moonraker"
PKG = "_ff5m_full_update"
UM = PKG + ".components.update_manager"


def module(name, path=None, **data):
    mod = types.ModuleType(name)
    mod.__dict__.update(data)
    if path:
        mod.__path__ = [str(path)]
    sys.modules[name] = mod


# Load the shipped modules, isolating only the optional system/Git dependencies.
module(PKG, SOURCE)
module(PKG + ".components", SOURCE / "components")
module(UM, SOURCE / "components/update_manager")
module(PKG + ".utils", SOURCE / "utils", Sentinel=types.SimpleNamespace(MISSING=object()),
       ServerError=RuntimeError, json_wrapper=json, pip_utils=Mock(), pretty_print_time=str,
       source_info=types.SimpleNamespace(source_path=lambda: SOURCE, find_git_repo=lambda p: None,
                                         is_git_repo=lambda *a: False, is_vitualenv_project=lambda: False))
module(PKG + ".utils.filelock", AsyncExclusiveFileLock=object, LockTimeout=TimeoutError)
for name, cls in (("git_deploy", "GitDeploy"), ("system_deploy", "PackageDeploy"),
                  ("python_deploy", "PythonDeploy")):
    module(UM + "." + name, **{cls: object})
with patch.dict(sys.modules, {"distro": types.SimpleNamespace(id=lambda: "", like=lambda: "")}):
    manager = importlib.import_module(UM + ".update_manager")
    zip_deploy = importlib.import_module(UM + ".zip_deploy")
confighelper = importlib.import_module(PKG + ".confighelper")


class ServiceUpdate(manager.AppDeploy):
    """External Git installer boundary; deliberately use the real service dispatcher."""
    def __init__(self, config, helper):
        manager.BaseDeploy.__init__(self, config, helper)
        self.managed_services = config.getlist("managed_services", [])

    async def update(self):
        self.server.update_calls.append(self.name)
        await self.restart_service()
        return True


class FullUpdateTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.live = self.path / "fluidd"
        self.live.mkdir()
        self.old = {"project_owner": "fluidd-core", "project_name": "fluidd", "version": "v1"}
        self.new = dict(self.old, version="v2")
        (self.live / "release_info.json").write_text(json.dumps(self.old))
        (self.live / "index.html").write_text("old")
        self.machine = Mock()
        self.machine.do_service_action = AsyncMock(side_effect=self.service_action)
        self.states_at_reboot = []
        self.database = {}
        self.endpoints = {}
        self.server = Mock(error=RuntimeError, update_calls=[])
        self.server.is_debug_enabled.return_value = False
        self.server.register_endpoint.side_effect = (
            lambda path, method, cb: self.endpoints.update({path: cb}))
        self.server.get_event_loop.return_value.run_in_thread = asyncio.to_thread
        self.database_component = Mock()
        self.database_component.wrap_namespace.return_value = self.database
        self.http = Mock(download_file=AsyncMock(side_effect=self.download))
        self.klippy = Mock(path=self.path / "no-klipper", executable=self.path / "no-python")
        self.klippy.is_printing.return_value = False
        self.server.lookup_component.side_effect = {
            "machine": self.machine, "http_client": self.http, "database": self.database_component,
            "klippy_connection": self.klippy,
        }.__getitem__

    async def download(self, url, content_type, path, size, progress):
        self.server.update_calls.append("fluidd")
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("release_info.json", json.dumps(self.new))
            archive.writestr("index.html", "new")
            archive.writestr("assets/runtime.js", "runtime")

    async def service_action(self, action, name):
        if name == "forge-x":
            self.states_at_reboot.append((
                self.web.version, self.database.get("fluidd", {}).get("version"),
                {p.relative_to(self.live).as_posix(): p.read_text()
                 for p in self.live.rglob("*") if p.is_file()},
            ))

    async def start(self, priorities=None, core=False):
        source = confighelper.DictSourceWrapper()
        source.config.read(ROOT / "moonraker.conf")
        source.set_option("update_manager fluidd", "path", str(self.live))
        # Mainsail and Guppy are simulated installers; Fluidd uses actual ZipDeploy.
        for name in ("mainsail", "guppyscreen"):
            source.set_option("update_manager " + name, "type", "git_repo")
        if priorities is not None:
            for name, value in priorities.items():
                section = "update_manager " + name
                if not source.config.has_section(section):
                    source.read_dict({section: {"type": "git_repo"}})
                if value is None:
                    source.remove_option(section, "update_priority")
                else:
                    source.set_option(section, "update_priority", str(value))
        cfg = confighelper.ConfigHelper(self.server, source, "update_manager", {})
        with patch.object(manager, "GitDeploy", ServiceUpdate):
            self.um = manager.UpdateManager(cfg)
        self.web = self.um.updaters["fluidd"]
        self.web._path_writable = True
        await self.web._validate_release_info()
        self.web.remote_version = "v2"
        self.web.dl_info = ("https://example.test/fluidd.zip", "application/zip", 0)
        if core:
            # Exercise the unchanged core phases without running a real system update.
            for name in ("system", "klipper", "moonraker"):
                updater = Mock(spec=manager.AppDeploy)
                updater.update = AsyncMock(side_effect=lambda n=name: self.server.update_calls.append(n))
                self.um.updaters[name] = updater

    async def full(self):
        await self.endpoints["/machine/update/full"](object())
        self.assertFalse(self.um.cmd_helper.is_update_busy())
        return self.server.send_event.call_args.args[1]["message"]

    async def test_real_zip_install_is_complete_before_reboot(self):
        await self.start()
        self.assertEqual(await self.full(), "Full Update Complete")
        self.assertEqual(len(self.states_at_reboot), 1)
        version, persisted, files = self.states_at_reboot[0]
        self.assertEqual(version, "v2")
        self.assertEqual(persisted, version)
        self.assertEqual(json.loads(files["release_info.json"]), self.new)
        self.assertEqual(files["index.html"], "new")
        self.assertEqual(files["assets/runtime.js"], "runtime")

    async def test_priority_uses_stable_client_order_and_keeps_core_phases(self):
        await self.start({"early": -2, "a": 5, "b": 5, "later": 101}, core=True)
        self.assertEqual(await self.full(), "Full Update Complete")
        self.assertEqual(self.server.update_calls, ["system", "early", "fluidd", "mainsail",
                         "guppyscreen", "a", "b", "forge-x", "later", "klipper", "moonraker"])

    async def test_custom_system_updater_runs_only_in_system_phase(self):
        await self.start({"system": 50})
        self.assertEqual(await self.full(), "Full Update Complete")
        self.assertEqual(self.server.update_calls,
                         ["system", "fluidd", "mainsail", "guppyscreen", "forge-x"])

    async def test_no_priority_uses_config_order(self):
        await self.start({"forge-x": None})
        self.assertEqual(await self.full(), "Full Update Complete")
        self.assertEqual(self.server.update_calls, ["forge-x", "fluidd", "mainsail", "guppyscreen"])

    async def test_invalid_priority_skips_only_that_client(self):
        await self.start({"invalid": "last"})
        self.assertEqual(await self.full(), "Full Update Complete")
        self.assertEqual(self.server.update_calls, ["fluidd", "mainsail", "guppyscreen", "forge-x"])
        self.assertNotIn("invalid", self.um.updaters)
        self.assertTrue(self.server.add_warning.called)

    async def test_download_failure_stops_before_firmware(self):
        await self.start()
        self.http.download_file.side_effect = OSError("download failed")
        self.assertIn("Error updating fluidd", await self.full())
        self.assertFalse(self.states_at_reboot)
        self.assertEqual((self.live / "index.html").read_text(), "old")

    async def test_cancelled_download_stops_before_firmware(self):
        await self.start()
        entered = asyncio.Event()

        async def block(*args):
            entered.set()
            await asyncio.Event().wait()
        self.http.download_file.side_effect = block
        task = asyncio.create_task(self.full())
        await asyncio.wait_for(entered.wait(), 5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(self.um.cmd_helper.is_update_busy())
        self.assertFalse(self.states_at_reboot)

    async def test_repeat_cancel_keeps_update_locked_until_installed(self):
        for after in (False, True):
            with self.subTest(after_exchange=after):
                (self.live / "release_info.json").write_text(json.dumps(self.old))
                (self.live / "index.html").write_text("old")
                await self.start()
                self.database.clear()
                local = zip_deploy.zip_transaction
                exchange = local._exchange
                entered, release = threading.Event(), threading.Event()

                def block(first, second):
                    if after:
                        exchange(first, second)
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError("test did not release worker")
                    if not after:
                        exchange(first, second)

                with patch.object(local, "_exchange", block):
                    task = asyncio.create_task(self.full())
                    try:
                        self.assertTrue(await asyncio.to_thread(entered.wait, 5))
                        for _ in range(3):
                            task.cancel()
                            await asyncio.sleep(0)
                            self.assertTrue(self.um.cmd_request_lock.locked())
                            self.assertTrue(self.um.cmd_helper.is_update_busy())
                    finally:
                        release.set()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                self.assertFalse(self.um.cmd_request_lock.locked())
                self.assertFalse(self.um.cmd_helper.is_update_busy())
                self.assertFalse(self.states_at_reboot)
                self.assertEqual(self.web.version, "v2")
                self.assertEqual(self.database["fluidd"]["version"], "v2")
                self.assertEqual(json.loads((self.live / "release_info.json").read_text()), self.new)
                self.assertEqual((self.live / "index.html").read_text(), "new")
                self.assertFalse((self.path / ".fluidd.moonraker-update").exists())

    async def test_single_update_ignores_priority(self):
        await self.start()
        req = Mock()
        req.get_endpoint.return_value = "/machine/update/client"
        req.get_str.return_value = "forge-x"
        await self.endpoints["/machine/update/client"](req)
        self.assertEqual(self.server.update_calls, ["forge-x"])
        self.assertEqual(len(self.states_at_reboot), 1)
