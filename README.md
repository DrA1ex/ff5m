<p align="center">
  <picture>
    <source
      media="(prefers-color-scheme: dark)"
      srcset="https://github.com/user-attachments/assets/74920f34-bb4e-4629-8f35-1b8cf4b8a49f">
    <source
      media="(prefers-color-scheme: light)"
      srcset="https://github.com/user-attachments/assets/16a8c4cb-cd6f-4567-a90a-40401c543924">
    <img alt="Forge-X"
      src="https://github.com/user-attachments/assets/16a8c4cb-cd6f-4567-a90a-40401c543924"
      width="700">
  </picture>
</p>

# Forge-X: Firmware Mod for Flashforge Adventurer 5M / 5M Pro

**Forge-X** is a free, _unofficial_ firmware mod for the **Flashforge Adventurer 5M and 5M Pro** (AD5M) 3D printers. It adds an adapted **Klipper** with **Moonraker**, **Fluidd**, and **Mainsail** on top of the stock firmware, together with a lightweight touchscreen (**Feather**), calibration tools, print-safety features, Power Loss Recovery, and recovery tools. The mod can be fully removed.

> [!CAUTION]
> *If you install this mod on your AD5M (Pro), you risk voiding your warranty or damaging your printer.*
> *After installation or uninstallation, check all printer parameters and perform a full recalibration. Skipping this step may damage your printer.*
> *Proceed at your own risk!*

## Before you install

The printer runs vendor firmware on a Linux kernel. It is **not** a general-purpose computer and not Ubuntu, Debian, or any other desktop or server distribution.

**Read the documentation** before changing anything. A mistake can leave the printer unable to boot. It can be restored, but in rare cases that **requires additional hardware** or soldering.

- Do not flash another mod's firmware over Forge-X (or Forge-X over another mod) unless you clearly understand what you are doing.
- Do not delete installation, uninstallation, or recovery logs. They can help you restore the printer.

## Quick facts

- **Printers**: Flashforge Adventurer 5M and Adventurer 5M Pro.
- **Stock firmware**: versions 2.6.5 through 5.1.7 (the newest checked). No stock firmware update or downgrade is required; see [Compatibility](/docs/COMPATIBILITY.md).
- **What it is**: a reversible mod on top of the stock firmware, not a replacement of the whole system.
- **Klipper**: the FlashForge host Klipper (0.11 generation) with [fixes and backports from newer upstream Klipper](/docs/KLIPPER.md). The stock MCU firmware is not reflashed.
- **Web interfaces**: Fluidd (`http://<printer_ip>/fluidd/`), Mainsail (`http://<printer_ip>/mainsail/`), and the Moonraker API on port `7125`. SSH: `root` / `root`.
- **Touchscreen**: [Feather](/docs/FEATHER.md), with a first-run setup wizard, guided calibration, and printer controls.
- **Recovery**: if the mod fails to start, the next boot starts the stock firmware; plus a recovery menu, uninstaller, and recovery images ([details](/docs/RECOVERY.md#automatic-fallback-to-stock-firmware)).
- **License**: GPL-3.0 for Forge-X and its Klipper components. The native binary components have a [separate license](/LICENSE-BINARIES.md).

## Quick start

**Required**

1. Back up your printer configuration and uninstall any previously installed mod. If replacing Forge-X, see [Uninstall](/docs/UNINSTALL.md).
2. [Install Forge-X](/docs/INSTALL.md#flashing-the-firmware-image).
3. Configure your slicer:
   - Update the [Start and End G-code](/docs/SLICING.md#for-feather-guppy-or-headless).
   - Set the [Host Type](/docs/SLICING.md#configuring-moonraker--klipper-connection) to Moonraker / Klipper and test the connection.
   - Enable **Use 3MF instead of G-code** in OrcaSlicer 2.4.0 or newer. This includes an MD5 checksum, so no separate checksum script is needed. If you use plain G-code, [configure MD5 validation](/docs/SLICING.md#enabling-md5-checksum-validation) instead.
4. Follow the first-run setup wizard in [Feather](/docs/FEATHER.md) and apply the recommended settings. You can reopen it from **CONTROL → SETTINGS → SETUP WIZARD**.
5. Complete the essential calibrations in the wizard: Safe Z, Bed Mesh, and Input Shaper. Check the Z offset before printing.

> [!WARNING]
> Make sure to rebuild and save the bed mesh after installation, especially after changing the recommended configuration settings. An old or incorrect mesh can cause the nozzle to scrape the build plate and damage the printer. See [Bed Mesh Calibration](/docs/CALIBRATION.md#bed-mesh-calibration) for details.

**Optional**

- [Z-Offset](/docs/PRINTING.md#z-offset), [LED lighting](/docs/PRINTING.md#led-light-control), [Bed Collision Protection](/docs/PRINTING.md#bed-collision-protection), and [Bed Mesh Validation](/docs/PRINTING.md#bed-mesh-validation).
- [Camera](/docs/CAMERA.md#quick-start) and [Timelapse](/docs/CAMERA.md#timelapse).
- [Power Loss Recovery](/docs/POWER_LOSS_RECOVERY.md): learn how it works, how to recover a print, and what its limitations are.

**OTA updates.** Forge-X, Fluidd, and Mainsail can be updated over the air. Feather offers Forge-X updates automatically when the printer is idle. You can also update from the software update section in Fluidd or Mainsail. See [OTA Updates](/docs/INSTALL.md#ota-updates).

**Reading next.** See [Printing](/docs/PRINTING.md), [Configuration](/docs/CONFIGURATION.md), and the [Feather guide](/docs/FEATHER.md) to learn more about everyday use and customization.

## Community and support

If you run into problems:

- Check the [F.A.Q.](/docs/FAQ.md) for known issues and solutions.
- Ask for help in the [Telegram support group](https://t.me/+ihE2Ry8kBNkwYzhi) or on [Discord](https://discord.gg/K7MH4hAfeX) (Forums → mods-and-projects → Forge-X).
- Report confirmed bugs on [GitHub Issues](https://github.com/DrA1ex/ff5m/issues). Include your Forge-X version, printer model, steps to reproduce the problem, and relevant logs.

## Features

<p align="center">
<img width="400" src="https://github.com/user-attachments/assets/7837ec81-6a88-4a1b-81d1-2266a87025bf" />
<img width="400" src="https://github.com/user-attachments/assets/48b40175-1928-439c-baa6-78ae157efaf3" />
<img width="400" src="https://github.com/user-attachments/assets/51d381fd-e98c-44c4-9518-c4a64c88bcf4" />
<img width="400" src="https://github.com/user-attachments/assets/2e0fafd5-15b3-4e7e-ad26-6cf7c67613fe" />
<img width="400" src="https://github.com/user-attachments/assets/28a0ef3f-e7cf-4648-aff8-7f273d2b055b" />
</p>

### Screen and interfaces

- **[Feather](/docs/FEATHER.md)** — lightweight touchscreen with a first-run setup wizard, guided calibration, and printer and mod settings.
- **Print files and previews** — browse local and USB files, inspect G-code model previews, and start prints directly from the touchscreen.
- **Printer control** — movement, homing, heating, fans, filament loading and changing, pause, resume, cancellation, and live Z adjustment.
- **Web interfaces** — Fluidd and Mainsail, with the Moonraker API for slicers and other integrations.
- **Screen mirroring** — [view and control the touchscreen remotely](/docs/CAMERA.md#viewing-the-printer-screen) from a browser.

### Klipper and reliability

- **[Klipper fixes and backports](/docs/KLIPPER.md)** — AD5M-specific hardening, including mitigations for E0017 (move queue overflow), E0011 (communication timeout), and `Timer too close` shutdowns caused by dense G-code.
- **[Dual boot](/docs/DUAL_BOOT.md)** — boot into the original FlashForge firmware without uninstalling Forge-X.
- **[Recovery tools](/docs/RECOVERY.md)** — automatic fallback to stock firmware, a recovery menu, and recovery images.
- **[Backup and restore](/docs/CONFIGURATION.md#backup-management)** — back up and restore Forge-X and Klipper configuration.

### Calibration and print quality

- **[Guided calibration](/docs/CALIBRATION.md)** — Safe Z, bed mesh, Z offset, extruder, PID, and input shaper, with plots for shaper calibration.
- **[Bed leveling screws](/docs/CALIBRATION.md#bed-leveling-screws)** — guided mechanical bed leveling.
- **[KAMP](/docs/PRINTING.md#kamp)** — adaptive bed meshing and Smart Park.
- **[Nozzle cleaning](/docs/PRINTING.md#nozzle-cleaning)** — revised cleaning and priming workflows.

### Print safety

- **[Power Loss Recovery](/docs/POWER_LOSS_RECOVERY.md)** — resume interrupted prints after a power outage, with recovery designed for the AD5M.
- **[Bed collision protection](/docs/PRINTING.md#bed-collision-protection)** — load-cell-based protection and nozzle contact checks before printing.
- **[Bed mesh validation](/docs/PRINTING.md#bed-mesh-validation)** — detect mesh problems before printing.
- **[3MF and MD5 validation](/docs/SLICING.md#md5-checksum-validation)** — native support for OrcaSlicer’s packaged G-code, with automatic MD5 verification on upload when the package includes a checksum. For plain G-code, enable the separate checksum check and slicer script manually.

### Camera, timelapse, and extras

- **[Camera](/docs/CAMERA.md)** — forge-x-streamer provides low-memory USB camera streaming, device autodetection, automatic reconnect, and live image controls.
- **[Timelapse](/docs/CAMERA.md#timelapse)** — built-in capture during printing and automatic video generation, with layer, time, or progress intervals.
- **[Telegram bot](/docs/TELEGRAM.md)** — remote printer control and timelapse videos; runs on a separate computer or server.
- **[Customization and extensions](/docs/EXTENDING.md)** — add your own macros, dialogs, Klipper modules, shell commands, and startup services.
- **Root access** — zsh, oh-my-zsh, and the Entware package manager.
- **[Sound](/docs/PRINTING.md#sound)** — buzzer support, including melodies from MIDI files or notes.

## Why Forge-X and how it is built

The AD5M hardware can produce good prints, but its software limits it. The host has only **128 MiB of RAM**, the bundled Klipper is from the older 0.11 generation, and the stock firmware exposes only a small part of what users expect from a Klipper-based printer.

Forge-X is built around these limits instead of assuming the resources of a newer printer. Memory, CPU load, background services, the screen, the camera, and Klipper timing are treated as one reliability problem: a service that takes too much memory or CPU can stop a print just as a Klipper bug can. Newer software is adapted to fit the hardware rather than added as it is.

Other problems are not about performance: missing Klipper workflows, long-standing AD5M-specific bugs, few ways to recover a printer that fails to boot, little diagnostic information, and no clean way to extend the system. Forge-X treats testing, failure handling, recovery, and documentation as part of the work itself. The goal is a system that can be maintained over time, where every change can be undone, and where others can add integrations or ports without relying on undocumented internals.

In practice:

- **Klipper.** Fixes and features from newer upstream Klipper are backported into the FlashForge host code instead of moving to Klipper 0.13. See [Klipper fixes](/docs/KLIPPER.md) and [Why doesn't Forge-X use Klipper 0.13?](/docs/FAQ.md#why-doesnt-forge-x-use-klipper-013)
- **Failure handling.** If an update or configuration change fails, the next boot starts the stock firmware instead of repeating the failed start, and the recovery menu is available. Every patched Klipper file keeps a `.bak` original, and uninstall restores them. See [Stock firmware integration and lifecycle safety](/docs/DEVELOPMENT.md#stock-firmware-integration-and-lifecycle-safety).
- **Memory.** Feather uses roughly 1–2 MB, and the camera service is designed for the same hardware constraints. See [Reducing resource usage](/docs/PRINTING.md#reducing-resource-usage).
- **Testing.** Each release goes through automated host tests, visual UI tests, and physical tests on a printer. The tests are in [`tests/`](/tests), and the process is in [Development, testing, and release validation](/docs/DEVELOPMENT.md).
- **Extensibility.** Your own macros, dialogs, Klipper modules, shell commands, and startup services can be added without editing Forge-X files, so they survive updates. See [Customizing and extending Forge-X](/docs/EXTENDING.md).

## Documentation

**Setup**

- [Installation](/docs/INSTALL.md) · [Compatibility](/docs/COMPATIBILITY.md) · [Slicing](/docs/SLICING.md) · [Configuration](/docs/CONFIGURATION.md)

**Using the printer**

- [Printing](/docs/PRINTING.md) · [Calibration](/docs/CALIBRATION.md) · [Macros](/docs/MACROS.md) · [Feather](/docs/FEATHER.md) · [Camera](/docs/CAMERA.md) · [Telegram bot](/docs/TELEGRAM.md) · [Power Loss Recovery](/docs/POWER_LOSS_RECOVERY.md)

**Maintenance and recovery**

- [Dual boot and recovery menu](/docs/DUAL_BOOT.md) · [Firmware recovery guide](/docs/RECOVERY.md) · [Uninstall](/docs/UNINSTALL.md)

**Reference**

- [F.A.Q.](/docs/FAQ.md) · [Klipper fixes and AD5M-specific hardening](/docs/KLIPPER.md) · [Customizing and extending Forge-X](/docs/EXTENDING.md)

**For contributors**

- [Development, testing, and release validation](/docs/DEVELOPMENT.md) · [Contributor guidelines](CONTRIBUTING.md) · [Typer command reference](/docs/TYPER.md)
- [OpenWiki](openwiki/quickstart.md): a code-oriented guide ([architecture](openwiki/architecture.md), [source map](openwiki/source-map.md), [testing and change guide](openwiki/testing-and-change-guide.md)). For installation, calibration, and recovery, use the guides above.

## Support Forge-X

Forge-X is free, and it is built for the community. Developing new features, writing documentation, testing on real hardware, and answering questions all take a lot of time. If Forge-X is useful to you, you can support the project with a donation. It helps keep the mod maintained and improving.

- **[Boosty (Donate)](https://boosty.to/dra1ex/donate)**
- **[Boosty (Subscribe)](https://boosty.to/dra1ex)**
- **[Cryptocurrency donations](https://telegra.ph/FORGE-X-10-24)**

## Credits

Forge-X builds on the work of many people and projects:

- Thanks to the [Klipper Mod](https://github.com/xblax/flashforge_ad5m_klipper_mod) developers for their excellent work.
- Thanks to the Klipper and Moonraker communities for their ongoing development.
- Thanks to everyone who helped test Forge-X 1.4.2, reported issues, and verified fixes during release preparation.
- Thanks to the contributors who proposed fixes and improvements through pull requests.
- Thanks to [@Zero](https://www.youtube.com/@zerodotcmd) for the logo.

Thanks to the authors of these open-source fonts:
- [Roboto Font](https://fonts.google.com/specimen/Roboto)
- [JetBrains Mono Font](https://www.jetbrains.com/lp/mono)
- [Typicons Icons Font](https://www.s-ings.com/typicons/)

### Special Thanks

Thank you to everyone who has supported this project with a donation. Your support gives the project time to grow, and every contribution, whatever its size, is appreciated.

Supporters:
**906Prints, MattArmfield, Stormage, Spud, Luigisvc, slydog43, Никита (motionpix), CHaucke, Andrew Popow, K3D // Dmitry Sorkin, D T, Kurt LaRue, jollyroger1789**

#### Anonymous donations

Thank you also to everyone who supported the project anonymously with cryptocurrency.
