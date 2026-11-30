# Installation

Forge-X is designed to be fully reversible. You can switch back to the stock firmware using [Dual Boot](/docs/DUAL_BOOT.md) or completely [uninstall the mod](/docs/UNINSTALL.md). If the mod fails to start, the next boot automatically falls back to the stock firmware. For more difficult cases, recovery images and a [Recovery Guide](/docs/RECOVERY.md) are available.

> [!CAUTION]
> After installing or uninstalling Forge-X, check all printer settings and perform a full recalibration. Previous calibration results may no longer be valid. Printing without recalibration may damage the printer or the build plate.
>
> Proceed at your own risk!

## Prerequisites

- Stock firmware: **2.6.5–5.2.0** (latest tested). No stock firmware update or downgrade is required within this range. See [Compatibility](/docs/COMPATIBILITY.md).
- A USB flash drive formatted to FAT32 (for USB installation).
- At least 512 MB of free space in `/data`.
- At least 128 MB of free space in `/`.

## Flashing the firmware image

Forge-X uses the same installation mechanism as the stock firmware.

1. Uninstall any other installed mods first (make a backup!). Installing over another mod is not supported.
2. Download the Forge-X image for your printer model from [Releases](https://github.com/DrA1ex/ff5m/releases):
   - **AD5M:** `Adventurer5M-ForgeX-x.x.x.tgz`
   - **AD5M Pro:** `Adventurer5MPro-ForgeX-x.x.x.tgz`
3. Copy the image to the USB drive. **Do not unpack it!**
4. Insert the USB drive before powering on the printer.
5. Wait until the installation is complete and a completion message appears on the screen. Do not power off the printer during installation.
6. Remove the USB drive and reboot the printer.

> [!TIP]
> If you are updating an existing Forge-X installation, there is no need to uninstall it first.

## After installation

After a fresh installation, the printer boots into Feather.

1. Read [how bed meshing works](/docs/CALIBRATION.md#before-you-start) before calibration.
2. Complete the [Setup Wizard](/docs/FEATHER.md#initial-setup) and verify Safe Z before probing.
3. Configure your [slicer](/docs/SLICING.md).
4. Complete the required [calibrations](/docs/CALIBRATION.md) before printing.

**Do not start printing until you have completed bed leveling, saved a valid bed mesh after the last screw adjustment, and verified the Z offset.**

You can access the printer using the following addresses:

- **Fluidd:** `http://<printer_ip>/fluidd/`
- **Mainsail:** `http://<printer_ip>/mainsail/`
- **Moonraker:** `http://<printer_ip>:7125/`
- **SSH:** `root` / `root`

## OTA Updates

Updates within the same release series (e.g. 1.4.x) can be installed over the air.

- **Feather:** updates are offered automatically when the printer is idle.
- **Fluidd / Mainsail:** open **Configuration → Software Update**.

OTA updates are available for Forge-X, Fluidd, and Mainsail. The web interfaces can be updated independently.

## Updating to a new release series

Upgrading between release series (e.g. 1.3.x → 1.4.x) requires installing a full firmware image.

There is no need to uninstall Forge-X first. Existing Forge-X settings and calibration are preserved. Check the release notes and verify your settings and calibration before printing; recalibrate if the update changes motion, probing, or printer configuration.

### Self-update (without USB)

Starting with **Forge-X 1.4.2**, you can install full firmware images directly from the printer without a USB drive.

Run `FLASH_FIRMWARE` in the Klipper console, select the firmware type and version, and confirm. The printer automatically downloads, verifies, and installs the image.

This also supports flashing stock firmware, factory firmware, and recovery images. See [Firmware update macros](/docs/MACROS.md#usb-and-firmware-updates) for details and precautions.

### Manual update with USB drive

Follow the [flashing instructions](#flashing-the-firmware-image) above, skipping the uninstallation step.

Alternatively, you can download the Forge-X image directly to a USB drive without using a computer:

1. Insert a FAT32 USB drive.
2. Run `DOWNLOAD_FIRMWARE_UPDATE` in the Klipper console.
3. Select your printer model.
4. Once the download is complete, reboot with the USB drive inserted.

See [Firmware update macros](/docs/MACROS.md#usb-and-firmware-updates) for details.
