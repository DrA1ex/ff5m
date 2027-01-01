# Forge-X: install ZIP releases without removing the live application first.
# This file may be distributed under the terms of the GNU GPLv3 license.
from __future__ import annotations

import asyncio
import ctypes
import errno
import logging
import os
import shutil
import zipfile
from pathlib import Path
from typing import Any, Coroutine

from ...utils import json_wrapper as jsonw


async def finish_install(install: Coroutine[Any, Any, bool]) -> bool:
    """Finish the current install before passing cancellation to Update All."""
    task = asyncio.create_task(install)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    result = task.result()  # A real installation error takes precedence.
    if cancelled:
        raise asyncio.CancelledError
    return result


def read_release_info(path: Path, web: bool) -> tuple[str, str, str | None, bool] | None:
    rinfo = path.joinpath("release_info.json")
    if rinfo.is_file():
        try:
            data = jsonw.loads(rinfo.read_text())
            owner, project, version = (
                data["project_owner"], data["project_name"], data["version"]
            )
            if not all(isinstance(value, str) and value
                       for value in (owner, project, version)):
                raise ValueError("Invalid release metadata")
            return owner, project, version, False
        except Exception:
            logging.exception("Failed to load release_info.json.")
            return None
    if not web:
        return None

    # Legacy web packages identify themselves through their manifest.
    fallback_defs = {"mainsail": "mainsail-crew", "fluidd": "fluidd-core"}
    version_path = path.joinpath(".version")
    version = version_path.read_text().strip() if version_path.is_file() else None
    for fname in ("manifest.json", "manifest.webmanifest"):
        manifest = path.joinpath(fname)
        if not manifest.is_file():
            continue
        try:
            project = jsonw.loads(manifest.read_text())["name"].lower()
        except Exception:
            logging.exception("Failed to load json from %s", manifest)
            continue
        if project in fallback_defs:
            return fallback_defs[project], project, version, True
    return None


def staging_path(live: Path) -> Path:
    return live.with_name(f".{live.name}.moonraker-update")


def cleanup(path: Path) -> None:
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass
    except OSError:
        logging.exception("Unable to remove ZIP update staging directory %s", path)


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _sync_tree(path: Path) -> None:
    for entry in path.iterdir():
        if entry.is_symlink():
            continue
        if entry.is_dir():
            _sync_tree(entry)
        else:
            with entry.open("rb") as stream:
                os.fsync(stream.fileno())
    _sync_directory(path)


def _exchange(first: Path, second: Path) -> None:
    # Linux RENAME_EXCHANGE atomically swaps two nonempty directories.
    try:
        rename = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError as exc:
        raise OSError(errno.ENOSYS, "Atomic directory exchange unavailable") from exc
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    at_fdcwd, rename_exchange = -100, 2
    if rename(at_fdcwd, os.fsencode(first), at_fdcwd, os.fsencode(second), rename_exchange) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(second))


def _copy_persistent(live: Path, stage: Path, names: list[str]) -> None:
    for name in names:
        relative = Path(name)
        if relative.is_absolute() or not relative.parts or ".." in relative.parts:
            raise ValueError(f"Invalid persistent path: {name}")
        src, dest = live / relative, stage / relative
        if not src.exists() and not src.is_symlink():
            continue
        if (not src.parent.resolve().is_relative_to(live)
                or not dest.parent.resolve().is_relative_to(stage)):
            raise ValueError(f"Persistent path outside installation: {name}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.is_dir() and not dest.is_symlink():
            shutil.rmtree(dest)
        else:
            dest.unlink(missing_ok=True)
        if src.is_dir() and not src.is_symlink():
            shutil.copytree(src, dest, symlinks=True)
        else:
            shutil.copy2(src, dest, follow_symlinks=False)


def install(live: Path, archive: Path, persistent: list[str], web: bool) -> None:
    stage = staging_path(live)
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir()
    keep_backup = False
    try:
        with zipfile.ZipFile(archive) as zf:
            if not zf.infolist():
                raise zipfile.BadZipFile("Release archive is empty")
            for entry in zf.infolist():
                Path(zf.extract(entry, stage)).chmod((entry.external_attr >> 16) & 0o777)
        _copy_persistent(live, stage, persistent)
        if read_release_info(stage, web) is None or (web and not (stage / "index.html").is_file()):
            raise ValueError("Downloaded release failed to validate")
        _sync_tree(stage)
        _exchange(stage, live)
        try:
            _sync_directory(live.parent)
        except OSError:
            # Until the reverse exchange succeeds, staging holds the only old copy.
            keep_backup = True
            _exchange(stage, live)
            keep_backup = False
            _sync_directory(live.parent)
            raise
    finally:
        if not keep_backup:
            cleanup(stage)
