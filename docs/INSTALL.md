## Installation

Forge-X can be removed at any time, and the stock firmware stays available:

- [Uninstall](/docs/UNINSTALL.md) restores the original Klipper files and printer configuration.
- [Dual Boot](/docs/DUAL_BOOT.md) starts the stock firmware without the mod.
- If the mod fails to start, the next boot falls back to the stock firmware.
- For harder cases there are recovery and uninstall images and a [recovery guide](/docs/RECOVERY.md).


> [!CAUTION]
> - Uninstall any other mod before installing Forge-X, and make a backup first. Installing over another mod can cause conflicts, so this is not supported.
> - After installing or uninstalling, run all calibrations again. The mod changes some parameters, so the previous calibration may no longer be valid. Printing without recalibration can damage the printer or the bed surface, or reduce print quality.
> - Proceed at your own risk.


> [!TIP]
> When upgrading Forge-X to a new release series (for example, 1.3.x to 1.4.x), flash the new image over the existing installation. There is no need to uninstall Forge-X first.

## Prerequisites

* Stock firmware version: **2.6.5 to 5.2.0** (the newest checked). There is no need to update or downgrade stock firmware within this range; see [Compatibility](COMPATIBILITY.md).
* A USB flash drive formatted to FAT32.
* At least 512MB free space in the `/data` partition.
* At least 128MB free space in the `/` partition.


### Flashing the firmware image

The mod uses the same installation mechanism as the stock firmware:   
1. Uninstall other mods first - if you have any.
2. Download the Forge-X image from the Release [page](https://github.com/drA1ex/ff5m/releases) onto a USB flash drive (⚠️ **Do NOT unpack it!**).  
3. Rename the file to match your printer version. For Pro, rename the file to `Adventurer5MPro-ForgeX-x.x.x.tgz`. For non-Pro, it should remain named `Adventurer5M-ForgeX-x.x.x.tgz`.  
4. Insert the USB flash drive into the printer before powering it on.  
5. The printer will automatically install the update. After the installation is finished, you will see a message at the end of the screen.  
6. Eject the USB drive and reboot the printer.  

After a fresh installation, the printer will boot into Feather. Follow the initial setup wizard and complete the required calibrations before printing.

From this point onward, you will receive OTA updates from this repository.

You can reach services using these addresses:  
- **Moonraker**: `http://<printer_ip>:7125/`  
- **Fluidd**: `http://<printer_ip>/fluidd/`  
- **Mainsail**: `http://<printer_ip>/mainsail/`  

### OTA Updates

Updates within the same release series (for example, 1.4.x) can be installed over the air. Moving to a new release series requires flashing the corresponding firmware image.

Feather automatically offers Forge-X updates when the printer is idle. You can also install updates through **Configuration → Software Update** in Fluidd or Mainsail.

Forge-X, Fluidd, and Mainsail support OTA updates. Fluidd and Mainsail can be updated independently of Forge-X releases.

A new release series is installed by flashing its image over the existing installation, as described above; settings and calibration are kept. The printer can download the image itself: insert a FAT32 USB drive, run `DOWNLOAD_FIRMWARE_UPDATE` in the console, choose the printer model, and reboot with the drive inserted when the download finishes.
