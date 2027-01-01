"""Regression tests for replacing a downloaded Moonraker web client."""

import asyncio
import importlib.util
import json
import errno
import os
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
utils.json_wrapper = json

module_path = (pathlib.Path(__file__).parents[1] / ".root" / "moonraker" /
               "components" / "update_manager" / "zip_deploy.py")
sys.modules[PACKAGE + ".components.update_manager"].__path__ = [str(module_path.parent)]
spec = importlib.util.spec_from_file_location(
    PACKAGE + ".components.update_manager.zip_deploy", module_path)
zip_deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(zip_deploy)
zip_transaction = zip_deploy.zip_transaction


class ZipDeployExtractionTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = pathlib.Path(self.temp.name)
        self.install = root / "fluidd"
        self.install.mkdir()
        (self.install / "index.html").write_text("installed")
        self.archive = root / "release.zip"
        self.stage = root / ".fluidd.moonraker-update"
        self.old_metadata = json.dumps({
            "project_name": "fluidd", "project_owner": "fluidd-core", "version": "v1"
        })
        (self.install / "release_info.json").write_text(self.old_metadata)
        (self.install / "old.js").write_text("old asset")

    def make_archive(self, extra=None, metadata=True, index=True):
        with zipfile.ZipFile(self.archive, "w") as archive:
            if index:
                archive.writestr("index.html", "new version")
            if metadata:
                archive.writestr("release_info.json", json.dumps({
                    "project_name": "fluidd", "project_owner": "fluidd-core", "version": "v2"
                }))
            for name, value in (extra or {}).items():
                archive.writestr(name, value)

    def assert_old_installation(self):
        self.assertEqual((self.install / "index.html").read_text(), "installed")
        self.assertEqual((self.install / "release_info.json").read_text(), self.old_metadata)
        self.assertEqual((self.install / "old.js").read_text(), "old asset")
        self.assertFalse(self.stage.exists())

    def test_error_page_does_not_remove_installation(self):
        self.archive.write_text("release not found")
        with self.assertRaises(zipfile.BadZipFile):
            zip_transaction.install(self.install, self.archive, [], web=True)
        self.assert_old_installation()

    def test_corrupt_archive_does_not_remove_installation(self):
        with zipfile.ZipFile(self.archive, "w", zipfile.ZIP_STORED) as archive:
            archive.writestr("index.html", "new version")
        data = self.archive.read_bytes().replace(b"new version", b"bad version")
        self.archive.write_bytes(data)
        with self.assertRaises(zipfile.BadZipFile):
            zip_transaction.install(self.install, self.archive, [], web=True)
        self.assert_old_installation()

    def test_valid_archive_replaces_installation(self):
        self.make_archive()
        zip_transaction.install(self.install, self.archive, [], web=True)
        self.assertEqual((self.install / "index.html").read_text(), "new version")
        self.assertEqual(json.loads((self.install / "release_info.json").read_text())["version"], "v2")
        self.assertFalse((self.install / "old.js").exists())
        self.assertFalse(self.stage.exists())

    def test_invalid_metadata_or_missing_web_entry_preserves_old_installation(self):
        for extra, metadata, index in (
            ({}, False, True),
            ({"release_info.json": "not json"}, False, True),
            ({"release_info.json": '{"project_name":"fluidd"}'}, False, True),
            ({}, True, False),
        ):
            with self.subTest(extra=extra, metadata=metadata, index=index):
                self.make_archive(extra, metadata, index)
                with self.assertRaises(ValueError):
                    zip_transaction.install(self.install, self.archive, [], web=True)
                self.assert_old_installation()

    def test_persistent_files_and_directories_are_preserved(self):
        persistent = ["config", "nested/preferences.txt"]
        (self.install / "config").mkdir()
        (self.install / "config" / "user.json").write_text("original")
        (self.install / "nested").mkdir()
        (self.install / "nested" / "preferences.txt").write_text("custom")
        self.make_archive({
            "config/user.json": "default",
            "config/package-default.json": "default",
            "nested/preferences.txt": "default",
            "nested/new.txt": "new",
        })
        zip_transaction.install(self.install, self.archive, persistent, web=True)
        self.assertEqual((self.install / "config" / "user.json").read_text(), "original")
        self.assertFalse((self.install / "config" / "package-default.json").exists())
        self.assertEqual((self.install / "nested" / "preferences.txt").read_text(), "custom")
        self.assertEqual((self.install / "nested" / "new.txt").read_text(), "new")
        self.assertFalse(self.stage.exists())

    def test_copy_failure_leaves_persistent_data_in_live_directory(self):
        persistent = ["user.json"]
        (self.install / "user.json").write_text("custom")
        self.make_archive()
        with patch.object(zip_transaction.shutil, "copy2", side_effect=OSError(errno.ENOSPC, "full")):
            with self.assertRaises(OSError):
                zip_transaction.install(self.install, self.archive, persistent, web=True)
        self.assertEqual((self.install / "user.json").read_text(), "custom")
        self.assert_old_installation()

    def test_sync_failure_before_exchange_preserves_old_installation(self):
        self.make_archive()
        with patch.object(os, "fsync", side_effect=OSError(errno.ENOSPC, "full")):
            with self.assertRaises(OSError):
                zip_transaction.install(self.install, self.archive, [], web=True)
        self.assert_old_installation()

    def test_exchange_failure_preserves_old_installation(self):
        self.make_archive()
        with patch.object(zip_transaction, "_exchange",
                          side_effect=OSError(errno.ENOSYS, "unsupported")):
            with self.assertRaises(OSError):
                zip_transaction.install(self.install, self.archive, [], web=True)
        self.assert_old_installation()

    def test_parent_sync_failure_rolls_back_exchange(self):
        self.make_archive()
        sync = zip_transaction._sync_directory
        failed = False

        def fail_once(path):
            nonlocal failed
            if path == self.install.parent and not failed:
                failed = True
                raise OSError(errno.EIO, "sync failed")
            sync(path)

        with patch.object(zip_transaction, "_sync_directory", fail_once):
            with self.assertRaises(OSError):
                zip_transaction.install(self.install, self.archive, [], web=True)
        self.assertTrue(failed)
        self.assert_old_installation()

    def test_interrupted_staging_is_removed_before_retry(self):
        self.stage.mkdir()
        (self.stage / "partial.js").write_text("partial")
        self.make_archive()
        zip_transaction.install(self.install, self.archive, [], web=True)
        self.assertEqual((self.install / "index.html").read_text(), "new version")
        self.assertFalse((self.install / "partial.js").exists())
        self.assertFalse(self.stage.exists())

    def test_process_exit_on_both_sides_of_exchange_leaves_complete_live_version(self):
        for after_exchange in (False, True):
            with self.subTest(after_exchange=after_exchange):
                self.make_archive()
                exchange = zip_transaction._exchange

                def interrupted(first, second):
                    if after_exchange:
                        exchange(first, second)
                    os._exit(17)

                pid = os.fork()
                if pid == 0:
                    with patch.object(zip_transaction, "_exchange", interrupted):
                        zip_transaction.install(self.install, self.archive, [], web=True)
                    os._exit(18)
                _, status = os.waitpid(pid, 0)
                self.assertEqual(os.waitstatus_to_exitcode(status), 17)
                expected = "v2" if after_exchange else "v1"
                self.assertEqual(json.loads((self.install / "release_info.json").read_text())["version"],
                                 expected)
                self.assertEqual((self.install / "index.html").read_text(),
                                 "new version" if after_exchange else "installed")
                self.assertTrue(self.stage.is_dir())
        # A normal subsequent installation cleans the interrupted transaction.
        zip_transaction.install(self.install, self.archive, [], web=True)
        self.assertFalse(self.stage.exists())

    def test_legacy_web_manifest_is_still_supported(self):
        self.make_archive({"manifest.webmanifest": '{"name":"Fluidd"}',
                           ".version": "v2"}, metadata=False)
        zip_transaction.install(self.install, self.archive, [], web=True)
        self.assertEqual((self.install / ".version").read_text(), "v2")
        self.assertFalse(self.stage.exists())

    def test_non_web_zip_has_no_index_requirement(self):
        self.make_archive({"program": "binary"}, index=False)
        zip_transaction.install(self.install, self.archive, [], web=False)
        self.assertEqual((self.install / "program").read_text(), "binary")
        self.assertFalse(self.stage.exists())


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

        self.release_version = "v1.38.1"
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
                "version": self.release_version,
            }))

    async def test_same_release_with_different_title_is_not_downloaded(self):
        (self.install / "release_info.json").write_text(json.dumps({
            "project_name": "fluidd",
            "project_owner": "fluidd-core",
            "version": "v1.38.1",
        }))
        release = self.client.github_api_request.return_value.json()
        release.update(name="1.38.1", tag_name="v1.38.1")
        self.client.github_api_request.return_value.json = lambda: release
        await self.deployer.refresh()
        self.assertFalse(await self.deployer.update())
        self.client.download_file.assert_not_awaited()
        self.assertEqual((self.install / "index.html").read_text(), "installed")

        # A genuinely different tag still updates, regardless of the title.
        release.update(name="1.38.1", tag_name="v1.38.2")
        self.release_version = "v1.38.2"
        self.client.github_api_request.return_value.json = lambda: release
        await self.deployer.refresh()
        self.assertTrue(await self.deployer.update())
        self.client.download_file.assert_awaited_once()
        self.assertEqual((self.install / "index.html").read_text(), "recovered")
        self.assertEqual(self.deployer.version, "v1.38.2")
        self.assertFalse(await self.deployer.update())
        self.client.download_file.assert_awaited_once()

    async def test_legacy_cached_title_is_refreshed_before_update(self):
        (self.install / "release_info.json").write_text(json.dumps({
            "project_name": "fluidd",
            "project_owner": "fluidd-core",
            "version": "v1.38.1",
        }))
        release = self.client.github_api_request.return_value.json()
        release.update(name="1.38.1", tag_name="v1.38.1")
        self.client.github_api_request.return_value.json = lambda: release
        storage = {"remote_version": "1.38.1", "last_refresh_time": 123.0,
                   "dl_info": list(self.deployer.dl_info)}
        self.deployer.last_refresh_time = 123.0
        self.deployer.needs_refresh = lambda: self.deployer.last_refresh_time == 0.
        fm = types.SimpleNamespace(check_reserved_path=lambda *a, **k: False,
                                   add_reserved_path=lambda *a: None)
        self.deployer.server.lookup_component = lambda _: fm
        with patch.object(app_deploy.AppDeploy, "initialize",
                          AsyncMock(return_value=storage), create=True):
            await self.deployer.initialize()
        self.assertTrue(self.deployer.needs_refresh())
        self.assertFalse(await self.deployer.update())
        self.client.github_api_request.assert_awaited_once()
        self.client.download_file.assert_not_awaited()
        self.assertEqual((self.install / "index.html").read_text(), "installed")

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

    async def test_invalid_download_leaves_live_version_and_does_not_restart(self):
        (self.install / "release_info.json").write_text(json.dumps({
            "project_name": "fluidd", "project_owner": "fluidd-core", "version": "v1.38.1"
        }))
        await self.deployer._validate_release_info()
        self.deployer.remote_version = "v1.39.0"

        async def invalid_download(url, content_type, path, size, progress):
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("index.html", "partial")
        self.client.download_file.side_effect = invalid_download
        with self.assertRaises(ValueError):
            await self.deployer.update()
        self.assertTrue(self.deployer._is_valid)
        self.assertEqual(self.deployer.version, "v1.38.1")
        self.assertEqual((self.install / "index.html").read_text(), "installed")
        self.deployer.restart_service.assert_not_awaited()

    async def test_startup_removes_abandoned_staging_when_live_version_is_valid(self):
        (self.install / "release_info.json").write_text(json.dumps({
            "project_name": "fluidd", "project_owner": "fluidd-core", "version": "v1.38.1"
        }))
        stage = self.root / ".fluidd.moonraker-update"
        stage.mkdir()
        (stage / "index.html").write_text("abandoned")
        self.deployer.needs_refresh = lambda: True
        fm = types.SimpleNamespace(check_reserved_path=lambda *a, **k: False,
                                   add_reserved_path=lambda *a: None)
        self.deployer.server.lookup_component = lambda _: fm
        with patch.object(app_deploy.AppDeploy, "initialize",
                          AsyncMock(return_value={}), create=True):
            await self.deployer.initialize()
        self.assertTrue(self.deployer._is_valid)
        self.assertFalse(stage.exists())
        self.assertEqual((self.install / "index.html").read_text(), "installed")

    async def test_disk_full_during_update_preserves_files_and_does_not_restart(self):
        metadata = json.dumps({
            "project_name": "fluidd", "project_owner": "fluidd-core", "version": "v1.38.1"
        })
        (self.install / "release_info.json").write_text(metadata)
        (self.install / "user.json").write_text("custom")
        (self.install / "old.js").write_text("old asset")
        self.deployer.persistent_files = ["user.json"]
        await self.deployer._validate_release_info()
        self.deployer.remote_version = self.release_version = "v1.39.0"
        original = zipfile.ZipFile.extract

        def extract(archive, member, *args, **kwargs):
            if member.filename == "release_info.json":
                raise OSError(errno.ENOSPC, "No space left on device")
            return original(archive, member, *args, **kwargs)

        with patch.object(zipfile.ZipFile, "extract", extract):
            with self.assertRaises(OSError) as exc:
                await self.deployer.update()
        self.assertEqual(exc.exception.errno, errno.ENOSPC)
        self.assertEqual((self.install / "index.html").read_text(), "installed")
        self.assertEqual((self.install / "release_info.json").read_text(), metadata)
        self.assertEqual((self.install / "user.json").read_text(), "custom")
        self.assertEqual((self.install / "old.js").read_text(), "old asset")
        self.assertFalse((self.root / ".fluidd.moonraker-update").exists())
        self.deployer.restart_service.assert_not_awaited()

    async def test_cancelled_download_keeps_old_installation(self):
        (self.install / "release_info.json").write_text(json.dumps({
            "project_name": "fluidd", "project_owner": "fluidd-core", "version": "v1.38.1"
        }))
        await self.deployer._validate_release_info()
        self.deployer.remote_version = self.release_version = "v1.39.0"
        entered = asyncio.Event()

        async def blocked_download(*args):
            entered.set()
            await asyncio.Event().wait()

        self.client.download_file.side_effect = blocked_download
        task = asyncio.create_task(self.deployer.update())
        await asyncio.wait_for(entered.wait(), 5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual((self.install / "index.html").read_text(), "installed")
        self.assertEqual(self.deployer.version, "v1.38.1")
        self.deployer.restart_service.assert_not_awaited()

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
