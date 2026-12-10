"""Regression tests for replacing a downloaded Moonraker web client."""

import asyncio
import importlib.util
import json
import pathlib
import sys
import tempfile
import types
import unittest
import zipfile
from unittest.mock import AsyncMock, Mock, patch


PACKAGE = "_ff5m_test_zip_deploy"
for suffix in ("", ".components", ".components.update_manager", ".utils"):
    module = types.ModuleType(PACKAGE + suffix)
    module.__path__ = []
    sys.modules[module.__name__] = module

app_deploy = types.ModuleType(PACKAGE + ".components.update_manager.app_deploy")
app_deploy.AppDeploy = type("AppDeploy", (), {})
sys.modules[app_deploy.__name__] = app_deploy
common = types.ModuleType(PACKAGE + ".components.update_manager.common")
common.Channel = type("Channel", (), {})
common.AppType = type("AppType", (), {})
sys.modules[common.__name__] = common
utils = sys.modules[PACKAGE + ".utils"]
utils.source_info = types.ModuleType(PACKAGE + ".utils.source_info")
utils.json_wrapper = types.ModuleType(PACKAGE + ".utils.json_wrapper")

module_path = (pathlib.Path(__file__).parents[1] / ".root" / "moonraker" /
               "components" / "update_manager" / "zip_deploy.py")
spec = importlib.util.spec_from_file_location(
    PACKAGE + ".components.update_manager.zip_deploy", module_path)
zip_deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(zip_deploy)


class ZipDeployExtractionTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = pathlib.Path(self.temp.name)
        self.install = root / "fluidd"
        self.install.mkdir()
        (self.install / "index.html").write_text("installed")
        self.archive = root / "release.zip"
        self.persist = root / "persistent"
        self.deployer = object.__new__(zip_deploy.ZipDeploy)
        self.deployer.path = self.install
        self.deployer.persistent_files = []

    def test_error_page_does_not_remove_installation(self):
        self.archive.write_text("release not found")
        with self.assertRaises(zipfile.BadZipFile):
            self.deployer._extract_release(self.persist, self.archive)
        self.assertEqual((self.install / "index.html").read_text(), "installed")

    def test_corrupt_archive_does_not_remove_installation(self):
        with zipfile.ZipFile(self.archive, "w", zipfile.ZIP_STORED) as archive:
            archive.writestr("index.html", "new version")
        data = self.archive.read_bytes().replace(b"new version", b"bad version")
        self.archive.write_bytes(data)
        with self.assertRaises(zipfile.BadZipFile):
            self.deployer._extract_release(self.persist, self.archive)
        self.assertEqual((self.install / "index.html").read_text(), "installed")

    def test_valid_archive_replaces_installation(self):
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr("index.html", "new version")
        self.deployer._extract_release(self.persist, self.archive)
        self.assertEqual((self.install / "index.html").read_text(), "new version")


class ZipDeployRecoveryTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = pathlib.Path(temp.name)
        self.install = self.root / "fluidd"
        self.install.mkdir()
        (self.install / "index.html").write_text("installed")

        self.deployer = object.__new__(zip_deploy.ZipDeploy)
        self.deployer.path = self.install
        self.deployer.name = "fluidd"
        self.deployer.prefix = "Web Client fluidd: "
        self.deployer.repo = "fluidd-core/fluidd"
        self.deployer._configured_repo = self.deployer.repo
        self.deployer.owner = "fluidd-core"
        self.deployer.project_name = "fluidd"
        self.deployer.type = "web"
        self.deployer.channel = "stable"
        self.deployer._path_writable = True
        self.deployer._is_valid = False
        self.deployer._is_fallback = False
        self.deployer._is_prerelease = False
        self.deployer.version = "v1.38.1"
        self.deployer.remote_version = "v1.38.1"
        self.deployer.rollback_version = "v1.38.0"
        self.deployer.rollback_repo = self.deployer.repo
        self.deployer.dl_info = ("https://example.test/old.zip", "application/zip", 0)
        self.deployer.persistent_files = []
        self.deployer.warnings = []
        self.deployer.anomalies = []
        self.deployer.log_info = Mock()
        self.deployer.notify_status = Mock()
        self.deployer._save_state = Mock()
        self.deployer.restart_service = AsyncMock()
        self.deployer.server = types.SimpleNamespace(
            error=RuntimeError,
            get_event_loop=lambda: types.SimpleNamespace(run_in_thread=asyncio.to_thread),
            is_debug_enabled=lambda: False,
        )

        self.client = types.SimpleNamespace(
            github_api_request=AsyncMock(return_value=types.SimpleNamespace(
                status_code=200,
                has_error=lambda: False,
                json=lambda: {
                    "name": "v1.38.1",
                    "assets": [{
                        "browser_download_url": "https://example.test/current.zip",
                        "content_type": "application/zip",
                        "size": 0,
                    }],
                },
            )),
            download_file=AsyncMock(side_effect=self.download_release),
        )
        self.deployer.cmd_helper = types.SimpleNamespace(
            get_http_client=lambda: self.client,
            create_tempdir=AsyncMock(side_effect=lambda *args: tempfile.TemporaryDirectory(
                dir=self.root)),
            on_download_progress=Mock(),
        )

        for obj, attr, value in (
            (common.AppType, "WEB", "web"),
            (common.AppType, "ZIP", "zip"),
            (common.Channel, "STABLE", "stable"),
            (utils.source_info, "find_git_repo", lambda path: None),
            (utils.json_wrapper, "loads", json.loads),
        ):
            patcher = patch.object(obj, attr, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def download_release(self, url, content_type, path, size, progress):
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("index.html", "recovered")
            archive.writestr("release_info.json", json.dumps({
                "project_name": "fluidd",
                "project_owner": "fluidd-core",
                "version": "v1.38.1",
            }))

    async def test_recovery_reinstalls_same_version_for_both_modes(self):
        for hard in (False, True):
            with self.subTest(hard=hard):
                (self.install / "release_info.json").unlink(missing_ok=True)
                (self.install / "index.html").write_text("installed")
                self.deployer._is_valid = False
                self.client.download_file.reset_mock()
                await self.deployer.recover(hard)
                self.assertEqual((self.install / "index.html").read_text(), "recovered")
                self.assertTrue(self.deployer._is_valid)
                self.assertEqual(self.client.download_file.await_count, 1)
                self.assertEqual(self.client.download_file.call_args.args[0],
                                 "https://example.test/current.zip")

    async def test_recovery_restores_configured_repository(self):
        (self.install / "release_info.json").write_text(json.dumps({
            "project_name": "other-client",
            "project_owner": "other-owner",
            "version": "v1.38.1",
        }))
        await self.deployer._validate_release_info()
        self.assertEqual(self.deployer.repo, "other-owner/other-client")
        self.assertTrue(self.deployer.anomalies)

        await self.deployer.recover()
        self.assertEqual(self.client.github_api_request.call_args.args[0],
                         "repos/fluidd-core/fluidd/releases/latest")
        self.assertEqual(self.deployer.repo, "fluidd-core/fluidd")
        self.assertEqual(self.deployer.owner, "fluidd-core")
        self.assertEqual(self.deployer.project_name, "fluidd")
        self.assertFalse(self.deployer.anomalies)
        self.assertTrue(self.deployer._is_valid)

    async def test_failed_release_lookup_preserves_existing_installation(self):
        original_state = (self.deployer.remote_version, self.deployer.dl_info,
                          self.deployer._is_prerelease)
        response = self.client.github_api_request.return_value
        for release in (
            {},
            {"name": None, "assets": [{"browser_download_url": "https://example.test/new.zip"}]},
            {"name": "", "assets": [{"browser_download_url": "https://example.test/new.zip"}]},
            {"name": "new", "assets": [{"browser_download_url": ""}], "prerelease": True},
            {"name": "new", "assets": [{"browser_download_url": "?"}]},
        ):
            with self.subTest(release=release):
                response.json = lambda: release
                with self.assertRaises(RuntimeError):
                    await self.deployer.recover()
                self.assertEqual((self.deployer.remote_version, self.deployer.dl_info,
                                  self.deployer._is_prerelease), original_state)

        self.client.github_api_request.return_value = types.SimpleNamespace(
            status_code=404, has_error=lambda: True, error="not found")
        with self.assertRaises(RuntimeError):
            await self.deployer.recover()
        self.client.download_file.assert_not_awaited()
        self.assertEqual((self.install / "index.html").read_text(), "installed")
        self.assertFalse(self.deployer._is_valid)


if __name__ == "__main__":
    unittest.main()
