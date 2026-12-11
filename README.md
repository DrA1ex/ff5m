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

# Firmware Mod for Flashforge Adventurer 5M (Pro)

**Forge-X** is a free, _unofficial_ firmware mod for the **Flashforge Adventurer 5M and 5M Pro** (AD5M). It adds an adapted **Klipper**, **Moonraker**, **Fluidd**, **Mainsail**, and a lightweight **Feather** touchscreen on top of the stock firmware.

The mod includes advanced calibration, print safety, Power Loss Recovery, and recovery tools, and can be fully uninstalled.

**Stock firmware compatibility:** 2.6.5–5.2.0 (latest tested). No stock firmware update or downgrade is required within this range. See [Compatibility](/docs/COMPATIBILITY.md).

> [!CAUTION]
> *Installing this mod may void your warranty or damage your printer.*
> *After installation or uninstallation, check all printer parameters and perform a full recalibration. Skipping this step may damage your printer.*
> *Proceed at your own risk!*

## Before you install

The printer runs vendor firmware on a Linux kernel, not a general-purpose Linux distribution like Ubuntu or Debian.

**Read the documentation** before changing anything. A mistake can leave the printer unable to boot; in rare cases, recovery requires additional hardware or soldering.

- Do not flash another mod over Forge-X (or Forge-X over another mod).
- Do not install additional software unless you fully understand what you are doing.
- Keep installation, uninstallation, and recovery logs.

## TL;DR

> [!CAUTION]
> Releases before **1.4.1-11** contain a Smart Park / `MOVE_SAFE` bug. Do not enable or use KAMP, or call `MOVE_SAFE`, while relative positioning (`G91`) is active. Upgrade to **1.4.1-11 or later** first.

1. Uninstall any other installed mods (make a backup!).
2. [Install Forge-X](/docs/INSTALL.md#flashing-the-firmware-image).
3. Complete the [Setup Wizard](/docs/FEATHER.md#initial-setup) and apply the recommended settings.
4. Update slicer [Start and End G-code](/docs/SLICING.md#for-feather-guppy-or-headless).
5. Configure slicer [Host Type](/docs/SLICING.md#configuring-moonraker--klipper-connection).
6. Enable [**Use 3MF instead of G-code**](/docs/SLICING.md#3mf-support-recommended) in OrcaSlicer 2.4.0+ (includes MD5), or configure [MD5 validation](/docs/SLICING.md#enabling-md5-checksum-validation) for plain G-code.
7. **Mandatory:** Read [how bed meshing works](/docs/CALIBRATION.md#before-you-start).
8. **Mandatory:** Complete [bed leveling](/docs/CALIBRATION.md#bed-leveling-screws) and save a valid [bed mesh](/docs/CALIBRATION.md#bed-mesh-calibration) after the last screw adjustment.
9. Verify the [Z offset](/docs/CALIBRATION.md#z-offset-calibration). Input Shaper and all other [calibrations](/docs/CALIBRATION.md) are recommended.
10. Keep Forge-X up to date using [OTA updates](/docs/INSTALL.md#ota-updates).

**Optional:** [Camera](/docs/CAMERA.md#quick-start) · [Timelapse](/docs/CAMERA.md#timelapse) · [Power Loss Recovery](/docs/POWER_LOSS_RECOVERY.md) · [Bed Collision Protection](/docs/PRINTING.md#bed-collision-protection) · [Bed Mesh Validation](/docs/PRINTING.md#bed-mesh-validation) · [LED lighting](/docs/PRINTING.md#led-light-control).

**Reading next:** [Printing](/docs/PRINTING.md) · [Configuration](/docs/CONFIGURATION.md) · [Feather](/docs/FEATHER.md).

## Connecting to the printer

- **Fluidd**: `http://<printer_ip>/fluidd/`
- **Mainsail**: `http://<printer_ip>/mainsail/`
- **Moonraker**: `http://<printer_ip>:7125/`
- **SSH**: `root` / `root`

## Features

<p align="center">
<img width="250" src="https://github.com/user-attachments/assets/7837ec81-6a88-4a1b-81d1-2266a87025bf" />
<img width="250" src="https://github.com/user-attachments/assets/7767b54c-1438-4029-a345-9b46563e4bb5" />
<img width="250" src="https://github.com/user-attachments/assets/216f003c-6223-4812-b2f0-bd419211c46e" />
<img width="250" src="https://github.com/user-attachments/assets/7580aa3a-01e6-4758-98e1-c2263d18c808" />
<img width="250" src="https://github.com/user-attachments/assets/51d381fd-e98c-44c4-9518-c4a64c88bcf4" />
<img width="250" src="https://github.com/user-attachments/assets/28a0ef3f-e7cf-4648-aff8-7f273d2b055b" />
<img width="250" src="https://github.com/user-attachments/assets/8dbce423-3991-43d6-a6dd-4907ce692b4c" />
<img width="250" src="https://github.com/user-attachments/assets/18db119a-917a-4557-a859-74209ad9f77d" />
</p>

### Screen and interfaces

- **[Feather](/docs/FEATHER.md)** — lightweight touchscreen with Setup Wizard.
- **Fluidd** and **Mainsail** with Feather-styled [web themes](/web-themes/README.md), and **Moonraker**.
- Local and USB printing with model previews.
- [Remote screen mirroring and control](/docs/CAMERA.md#viewing-the-printer-screen).

### Calibration and print quality

- [Guided calibration](/docs/CALIBRATION.md) — Safe Z, Z offset, bed mesh, extruder, and PID.
- [Input Shaper](/docs/CALIBRATION.md#input-shaper-calibration) with automatic graphs.
- [Guided bed leveling screw tuning](/docs/CALIBRATION.md#bed-leveling-screws).
- **[KAMP](/docs/PRINTING.md#kamp)** adaptive meshing and Smart Park.
- Improved [nozzle cleaning and priming](/docs/PRINTING.md#nozzle-cleaning).

### Reliability and print safety

- **[Klipper fixes and backports](/docs/KLIPPER.md)** (E0017, E0011, `Timer too close`).
- **[Power Loss Recovery](/docs/POWER_LOSS_RECOVERY.md)**.
- [Bed collision protection](/docs/PRINTING.md#bed-collision-protection) and [mesh validation](/docs/PRINTING.md#bed-mesh-validation).
- [3MF support](/docs/SLICING.md#3mf-support-recommended) and [MD5 validation](/docs/SLICING.md#md5-checksum-validation).
- [Automatic fallback and recovery tools](/docs/RECOVERY.md), plus [dual boot](/docs/DUAL_BOOT.md).
- [Configuration backup and restore](/docs/CONFIGURATION.md#backup-management).

### Additional features

- [Low-memory camera streaming](/docs/CAMERA.md) with forge-x-streamer.
- Built-in [timelapse](/docs/CAMERA.md#timelapse) and [Telegram bot integration](/docs/TELEGRAM.md).
- [OTA updates](/docs/INSTALL.md#ota-updates) for Forge-X, Fluidd, and Mainsail.
- [Custom macros, modules, dialogs, and services](/docs/EXTENDING.md).
- Root access, zsh, oh-my-zsh, and Entware.
- [Buzzer and MIDI melodies](/docs/PRINTING.md#sound).

## Why Forge-X

The AD5M has capable hardware and can produce excellent prints, but its host system is severely resource-constrained, with only **128 MiB of RAM** and limited processing power.

Forge-X is built around these limitations rather than assuming the resources of a modern Klipper-based printer. Instead of replacing existing software with the latest versions, it focuses on fixing underlying problems, backporting important features and improvements, and retaining lightweight, proven software where possible.

System services, the touchscreen, camera streaming, and Klipper itself are adapted and optimized specifically for the AD5M. Memory usage, CPU load, and timing are treated as parts of the same reliability problem: even a background service consuming too many resources can compromise an otherwise successful print.

The goal is not simply to bring more features to the printer, but to make it more capable, reliable, and maintainable without exceeding the limits of its hardware.

- **Compatibility** — Klipper fixes and backports without reflashing the stock MCU firmware.
- **Performance** — lightweight and hardware-specific optimizations.
- **Reliability** — automatic fallback, reversible changes, and recovery tools.
- **Testing** — automated host and UI tests, plus validation on real hardware.
- **Extensibility** — custom integrations that survive updates.

Learn more about [Klipper fixes](/docs/KLIPPER.md), [development and testing](/docs/DEVELOPMENT.md), and [extending Forge-X](/docs/EXTENDING.md).

## Documentation

**Setup**

- [Installation](/docs/INSTALL.md) · [Compatibility](/docs/COMPATIBILITY.md) · [Slicing](/docs/SLICING.md) · [Configuration](/docs/CONFIGURATION.md)

**Using the printer**

- [Printing](/docs/PRINTING.md) · [Calibration](/docs/CALIBRATION.md) · [Macros](/docs/MACROS.md) · [Feather](/docs/FEATHER.md) · [Screens](/docs/SCREEN.md) · [Camera](/docs/CAMERA.md) · [Telegram bot](/docs/TELEGRAM.md) · [Power Loss Recovery](/docs/POWER_LOSS_RECOVERY.md)

**Maintenance and recovery**

- [Dual boot and recovery menu](/docs/DUAL_BOOT.md) · [Firmware recovery guide](/docs/RECOVERY.md) · [Uninstall](/docs/UNINSTALL.md)

**Reference**

- [F.A.Q.](/docs/FAQ.md) · [Klipper fixes and AD5M-specific hardening](/docs/KLIPPER.md) · [Customizing and extending Forge-X](/docs/EXTENDING.md)

**For contributors**

- [Development, testing, and release validation](/docs/DEVELOPMENT.md) · [Contributor guidelines](CONTRIBUTING.md) · [Typer command reference](/docs/TYPER.md)
- [OpenWiki](openwiki/quickstart.md): a code-oriented guide ([architecture](openwiki/architecture.md), [source map](openwiki/source-map.md), [testing and change guide](openwiki/testing-and-change-guide.md)). For installation, calibration, and recovery, use the guides above.

## Community and support

If you run into problems:

- Check the [F.A.Q.](/docs/FAQ.md) for known issues and solutions.
- Ask for help in the [Telegram support group](https://t.me/+ihE2Ry8kBNkwYzhi) or on [Discord](https://discord.gg/K7MH4hAfeX) (Forums → mods-and-projects → Forge-X).
- Report confirmed bugs on [GitHub Issues](https://github.com/DrA1ex/ff5m/issues). Include your Forge-X version, printer model, steps to reproduce the problem, and relevant logs.

Interested in bringing Forge-X to the **AD5X / Creator 5**? Join the [discussion](https://github.com/DrA1ex/ff5m/discussions/81).

## Support Forge-X

Forge-X is free, and it is built for the community. Developing new features, writing documentation, testing on real hardware, and answering questions all take a lot of time. If Forge-X is useful to you, you can support the project with a donation. It helps keep the mod maintained and improving.

- **[Lava (Donate)](https://app.lava.top/1535722070?tabId=donate)**
- **[Boosty (Donate)](https://boosty.to/dra1ex/donate)**
- **[Boosty (Subscribe)](https://boosty.to/dra1ex)**
- **[Cryptocurrency donations](https://telegra.ph/FORGE-X-10-24)**

## Credits

Forge-X builds on the work of many people and projects:

- Thanks to the [Klipper Mod](https://github.com/xblax/flashforge_ad5m_klipper_mod) developers for their excellent work.
- The integration with the Stock screen is based on the implementation from [ZMod](https://github.com/ghzserg/zmod) by [ghzserg](https://github.com/ghzserg).
- Thanks to the Klipper and Moonraker communities for their ongoing development.
- Thanks to everyone who helped test the Forge-X 1.4.2 beta and reported issues.
- Thanks to everyone who contributed fixes through pull requests.

Thanks to the authors of these open-source fonts:
- [Roboto Font](https://fonts.google.com/specimen/Roboto)
- [JetBrains Mono Font](https://www.jetbrains.com/lp/mono)
- [Typicons Icons Font](https://www.s-ings.com/typicons/)

### Special Thanks

Thank you to everyone who has supported this project with a donation. Your support gives the project time to grow, and every contribution, whatever its size, is appreciated.

Supporters:
**906Prints, MattArmfield, Stormage, Spud, Luigisvc, slydog43, Никита (motionpix), CHaucke, Andrew Popow, K3D // Dmitry Sorkin, D T, Kurt LaRue, jollyroger1789, Jules Woods**

#### Anonymous donations

Thank you also to everyone who supported the project anonymously with cryptocurrency.

## License

Forge-X source code is licensed under [GPL-3.0](/LICENSE), unless otherwise indicated. The listed native binary components and Feather UI engine are covered by a [separate license](/LICENSE-BINARIES.md).
