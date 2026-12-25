# Source map

Use this map to start at the behavior boundary, then follow includes/calls rather than scanning the full repository.

## Primary areas

| Area | Start here | Follow next | Why it matters |
|---|---|---|---|
| Project/product entry | [`README.md`](../README.md) | `docs/INSTALL.md`, `docs/PRINTING.md` | Scope, supported devices, safety posture, endpoints. |
| Early boot and recovery guard | [`.shell/S00init`](../.shell/S00init) | `.shell/boot/recovery.sh`, `.shell/init-main.sh`, `.shell/boot/boot_mode.sh` | Durable recovery decisions, hard stock fallback, and confirmed normal-init readiness. Runtime reload is not part of this boundary. |
| Early recovery | [`.shell/boot/recovery.sh`](../.shell/boot/recovery.sh) | `.py/recovery.py`, `.shell/boot/stock_identity.sh`, `.shell/boot/install-image.sh`, `.shell/commands/zcheck.sh` | Fail-open boot gate, temporary recovery resources, touch UI actions, image downloads, verification, and canonical firmware hand-off. |
| Chroot runtime and service lifecycle | [Chroot environment and web runtime](workflows/chroot-and-web-runtime.md) | `.shell/init-main.sh`, `.shell/S99root`, `.root/start.sh`, `.root/S65moonraker`, `.root/S70httpd` | Shared mounts, service ownership, command/tool boundary, and Moonraker/UI topology. |
| API and OTA defaults | [`moonraker.conf`](../moonraker.conf) | `.root/config.json`, `docs/INSTALL.md` | Moonraker listener, machine scripts, web clients, updater sources, user include. |
| Display modes and first-party Feather | [Screen modes and Feather](workflows/screens-and-feather.md) | [Feather runtime and Typer wiring](workflows/feather-runtime.md), [on-printer testing](testing-and-change-guide.md#feather-on-printer-regression-runner), `config/*.cfg`, `.cfg/init.display.*.cfg`, `.shell/commands/zdisplay.sh`, `.py/klipper/plugins/feather_screen.py`, `.py/klipper/plugins/feather/features/ui_test.py`, `.py/klipper/plugins/feather_ui_test/` | Selects configuration/boot path; explains Feather’s renderer/status implementation, recovery constraints, and opt-in hardware regression harness. |
| Shared G-code behavior | [`macros/base.cfg`](../macros/base.cfg) | [`config/material.cfg`](../config/material.cfg), `macros/shell.cfg`, `KAMP/KAMP_Settings.cfg`, included macro files | Parameters, safety/motion macros, material slots/workflows, MD5, KAMP, shell-command bridge. |
| Material profiles and UI | [`config/material.cfg`](../config/material.cfg) | `.py/klipper/plugins/feather/materials.py`, `feather/screen/controls.py`, `feather/calibration/extruder.py`, `docs/CONFIGURATION.md` | Merged slot defaults/overrides, validation, Fluidd prompts, Feather selectors, and empty workflow behavior. |
| Parameter schema and reactions | [`mod_params.json`](../mod_params.json) | `.shell/commands/zchanges.sh`, `docs/CONFIGURATION.md` | Defaults/options and side effects of supported settings. |
| Klipper patch/plugin overlay | [`.py/klipper/`](../.py/klipper/) | [Built-in Klipper patching](workflows/klipper-patching.md), [Forge-X Klipper extensions](workflows/klipper-extensions.md), `.shell/init-main.sh`, `.shell/uninstall.sh` | Symlinked stock-module replacements with `.bak` rollback plus configured extra plugins; not a full source fork. |
| Feather Quick Actions | [Feather Quick Actions](workflows/feather-quick.md) | `.py/klipper/plugins/feather/quick/`, `.py/klipper/plugins/feather_quick.py`, `config/feather.cfg` | Menu grammar, status, queued G-code, plugin contributions and keypad/layout contracts. |
| User Klipper packages | [User Klipper plugins](workflows/user-klipper-plugins.md) | `.shell/klipper_overlay.sh`, `.shell/init-main.sh`, `.shell/S55boot`, `.shell/uninstall.sh` | Optional config/code packages, batched includes, protected patch priority, config clearing on stock boot and deletion/uninstall rollback. |
| Persistence/backup | [`.py/cfg_backup.py`](../.py/cfg_backup.py) | `.shell/commands/zbackup.sh`, `zchanges.sh` | Managed configuration backup/restore and tuning application. |
| Camera streamer | [`.shell/S98camera`](../.shell/S98camera) | [forge-x-streamer](https://github.com/DrA1ex/forge-x-streamer), `docs/CAMERA.md` | Low-memory bounded camera service, V4L2 autodetection/controls, reconnect/recovery, and HTTP MJPEG serving. |
| Touch input | [`.shell/commands/ztouch.sh`](../.shell/commands/ztouch.sh) | `.shell/S99root`, `.root/S35tslib` | Shared calibrated input for Feather and Guppy. |
| Screen stream and web interface entries | [`.shell/commands/zstreams.sh`](../.shell/commands/zstreams.sh) | `.shell/screen_policy.sh`, `.shell/S98screen`, `.py/set_webcams.py`, `sql/00022-forge-x-webcams.sql` | Framebuffer stream and the `4gx_camera` / `4gx_screen` entries in Fluidd and Mainsail. |
| USB storage and memory | [`.shell/boot/usb_storage.sh`](../.shell/boot/usb_storage.sh) | `.shell/boot/init_swap.sh`, `.shell/boot/init_boot_flag.sh`, `.shell/commands/zusb.sh`, `.shell/commands/zusb_mount.sh`, `.py/klipper/plugins/feather/files.py`, `.shell/boot/zram/` | Early USB discovery, boot media, drive preparation, Feather file browsing, and swap fallback. |
| Network peripherals | [`.shell/S98camera`](../.shell/S98camera) | `.shell/S98zssh`, `.shell/commands/zchanges.sh` | Camera and remote access. |
| Packaging/maintenance helpers | `sync.sh`, `sync_remote.sh`, `addMD5.sh`, `addMD5.bat` | release/docs references | Synchronization and slicer checksum tooling. |

## Documentation map

`docs/` is organized by operator task, not internal layer:

- **Getting running:** `INSTALL.md`, `SLICING.md`, `PRINTING.md`, `CONFIGURATION.md`.
- **Safety/calibration:** `CALIBRATION.md`, `MACROS.md`, `FAQ.md`.
- **UI/peripherals:** `SCREEN.md`, `CAMERA.md`, `TELEGRAM.md`, `TYPER.md`.
- **Lifecycle/recovery:** `DUAL_BOOT.md`, `UNINSTALL.md`, `RECOVERY.md`.
- **Support/compatibility:** `INSTALL.md`.

When code and a doc disagree, prefer current source for implemented behavior and flag the documentation gap. For calibration and macro behavior specifically, verify claims in the active config/macro chain before recommending hardware operations.

## High-risk boundaries

- **`macros/shell.cfg` → `.shell/commands/*`:** privileged command execution from G-code. Inspect parameter handling and caller macros together.
- **USB sysfs discovery → destructive preparation:** `PREPARE_USB` must accept only external direct-access USB disks and revalidate the device fingerprint immediately before erasure.
- **Display config → boot path:** non-stock display modes need their own network/bootstrap behavior; Feather is the default, while Stock remains an explicit choice and recovery fallback.
- **`mod_params.json` → mutable `variables.cfg`:** schema/default change may affect existing printers, not merely fresh installs.
- **`.py/klipper/patches` → stock `/opt/klipper`:** compatibility depends on the supported firmware range documented in `docs/INSTALL.md` and must be validated against each stock layout.
- **`moonraker.conf` → network:** default listener is all interfaces and API-key auth is disabled; changes have deployment/security consequences.

## What is not a product test suite

The GitHub workflow at [`.github/workflows/stale.yml`](../.github/workflows/stale.yml) only marks inactive issues; it is not CI. Vendored `.zsh` test files do not provide Forge-X application coverage. See [Testing and change guide](testing-and-change-guide.md) for the actual validation posture.
