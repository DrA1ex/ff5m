# Firmware Recovery Guide

This guide explains how to recover the printer and its firmware. To resume an interrupted print, see [Power Loss Recovery](POWER_LOSS_RECOVERY.md).

Always start with the least invasive recovery method. Preserve installation, boot, and recovery logs, and back up your configuration whenever possible.

## Automatic fallback to stock firmware

If Forge-X fails to start, reboot the printer. It will normally fall back to the stock firmware.

To enter the Forge-X Recovery Menu, reboot during the following startup message:

```text
REBOOT THE PRINTER NOW TO ENTER RECOVERY!
```

See [Dual Boot](DUAL_BOOT.md) for alternative ways to start the stock firmware.

If the Recovery Menu is unavailable, try [USB recovery](#recovery-using-flashing-image) before proceeding to UART or FEL recovery.

## Forge-X Recovery Menu

Recovery runs independently of the normal Forge-X services and provides several tools to diagnose and repair the printer.

### Boot Options

**BOOT OPTIONS**

- **STOCK + SSH** — start stock firmware with recovery SSH access.
- **STOCK ONLY** — start stock firmware without Forge-X services.

### System and Diagnostics

**SYSTEM / DIAGNOSTICS**

- **CHECK SYSTEM FILES** — verifies system files against the bundled MD5 checksums and offers the Full Recovery image if missing or corrupted files are detected.
- **STORAGE** — view disk usage, check filesystems, and remove large files or folders.
- **CREATE DIAGNOSTICS** — collect logs and system information for troubleshooting.
- **HARDWARE TUNING** — configure CPU speed, eMMC performance, and available RAM.

Filesystem checks are read-only and do not repair filesystem errors. Deleting files or folders through the storage cleanup tool cannot be undone.

### Firmware and Restore

**FIRMWARE / RESTORE**

- **FORGE-X RELEASES** — download and install Forge-X.
- **STOCK FIRMWARE** — install stock or factory firmware for your printer model. Factory images are marked `Factory`.
- **RECOVERY IMAGES** — download and run system recovery images.
- **DOWNLOADED IMAGES** — manage and install previously downloaded images. Images are stored in `/data/forge-x-recovery`. You can remove individual images manually or clear all downloads from Recovery.

Downloading images requires a network connection. The printer model is detected automatically. Stock and factory images are listed in the [Stock](https://github.com/DrA1ex/ff5m/releases/tag/Stock) and [factory](https://github.com/DrA1ex/ff5m/releases/tag/factory) releases.

> [!WARNING]
> Stock firmware installation may also update the MCU firmware. Factory images additionally reset the printer configuration. Do not power off the printer until installation is complete.
>
> Restore stock hardware tuning settings before changing firmware.

### Backup and Reset

**BACKUP / RESET**

- **CREATE CONFIG BACKUP** — back up Forge-X settings.
- **RESET CONFIGURATION** — restore Forge-X and printer settings to their defaults without deleting print files.
- **UNINSTALL FORGE-X** — perform a soft or complete uninstall.

Create and download a backup before resetting or uninstalling Forge-X.

See [Configuration](CONFIGURATION.md#backup-management) and [Uninstall](UNINSTALL.md).

### Network and SSH

**NETWORK / SSH**

Connect the printer using Ethernet or a saved Wi-Fi network, or start a recovery SSH server.

Connect to the displayed IP address as `root` on port 22.

Diagnostics and configuration backups can also be downloaded using the address displayed on the printer screen. Leaving the sharing screen stops the download service.

## Hardware Tuning

**SYSTEM / DIAGNOSTICS → HARDWARE TUNING**

Hardware tuning allows you to improve system performance by changing CPU speed, eMMC transfer modes, and available RAM.

These settings are optional. Higher speeds may reduce system stability.

1. Select the desired setting and press **APPLY & REBOOT**.
2. Run the suggested stability test if offered.
3. Choose **ACCEPT PROFILE** to keep the setting or **DISCARD PROFILE** to revert it.
4. Choose **BOOT FORGE-X** when finished.

Until the trial is accepted or discarded, the printer returns to Recovery on every reboot. Firmware installation, configuration reset, and normal boot remain unavailable. Install any deferred firmware image later from **FIRMWARE / RESTORE → DOWNLOADED IMAGES**.

If the printer freezes or fails a stability test, restart it and discard the trial.

Passing a stability test does not guarantee stability during printing.

**Additional options:**

- **EXTRA RAM** — frees approximately 7 MiB of RAM on compatible stock firmware. Select it again to disable it. Based on [ad5m-extra-ram](https://github.com/mlengle/ad5m-extra-ram) by [@mlengle](https://github.com/mlengle).
- **DDR52** — runs at 50 MHz with double data rate transfers, providing four times the stock theoretical eMMC transfer rate.
- **RESTORE STOCK** — restores factory hardware settings.

> [!IMPORTANT]
> Hardware tuning settings persist independently of Forge-X. Reinstalling firmware or uninstalling the mod does not reset them. Use **RESTORE STOCK** before changing firmware.

## Recovery Using Flashing Image

If the printer still accepts firmware images via USB, you can check and restore corrupted system files without using UART.

First, install the debug image to collect diagnostic information for your printer model:

- [AD5M debug image](https://github.com/DrA1ex/ff5m/releases/download/1.2.0/Adventurer5M-debug.tgz)
- [AD5M Pro debug image](https://github.com/DrA1ex/ff5m/releases/download/1.2.0/Adventurer5MPro-debug.tgz)

Then choose a recovery image:

- [Dry Run](https://github.com/DrA1ex/ff5m/releases/download/1.2.0/Adventurer5M-3.x.x-2.2.3-recovery-dry.tgz) — reports corrupted system files without restoring them.
- [Full Recovery](https://github.com/DrA1ex/ff5m/releases/download/1.2.0/Adventurer5M-3.x.x-2.2.3-recovery-full.tgz) — restores corrupted system files from a backup.

Use Dry Run first to identify the problem.

If the problem may be configuration-related, first create and download a backup through **BACKUP / RESET** in the Recovery Menu, then reset the configuration and recalibrate the printer.

Both factory firmware and system recovery images can be downloaded and installed directly from **FIRMWARE / RESTORE** in the Recovery Menu. If Recovery is unavailable, see [flashing factory firmware](UNINSTALL.md#flashing-factory-firmware).

## Recovery using UART

If the printer is stuck on the boot screen and no longer accepts USB firmware images, UART provides direct access to boot logs and the system console.

### Diagnostics

You will need a USB-UART adapter supporting **3.3V logic**. An ESP8266 development board with an onboard USB-UART adapter can also be used.

> [!WARNING]
> Incorrect wiring can permanently damage the printer motherboard.
>
> - Use 3.3V logic only. Do not connect 5V UART signals.
> - Never connect the VCC or power line.
> - Make or change connections only while the printer and adapter are completely unpowered.

Locate the UART connector near the processor, next to USB0.

For a regular USB-UART adapter, connect:

- Adapter RX → motherboard TX.
- Adapter TX → motherboard RX.
- GND → GND.

<p align="center">
<img width="400" alt="image" src="https://github.com/user-attachments/assets/458aad73-b224-43d3-aca0-e5998fccc44e" />
<p align="center">Pic 1. Connection of the printer UART</p>
</p>

**Using a NodeMCU or Wemos D1 Mini**

You can use the onboard USB-UART adapter without flashing the ESP8266. Connect EN to GND to disable the ESP8266, then connect:

- TX → TX.
- RX → RX.
- GND → GND.

TX-to-TX and RX-to-RX are intentional because the pins are labeled from the ESP8266 side.

<p align="center">
<img width="400" alt="image" src="https://github.com/user-attachments/assets/1e8ee6ff-836a-439d-a45a-613291416d3e" />
<p align="center">Pic 2. Connection of the adapter (Wemos D1 Mini) UART</p>
</p>

Alternatively, use an ESP8266 or ESP32 running a serial bridge sketch. Prefer hardware UART.

Unplug the printer from the wall and disconnect the adapter from USB before wiring. After checking the wiring, connect the adapter to your computer and then plug in and power on the printer.

Open a serial terminal at **115200 baud** using PuTTY or another terminal application.

On macOS or Linux:

```bash
screen /dev/<device> 115200
```

Observe and save the boot logs. If U-Boot and the Linux kernel still start, recovery may be possible without reflashing the entire storage.

### Recovery using UBoot

If Linux fails to boot because of corrupted or modified system files, you can start a minimal shell and repair the problem manually.

1. Connect via UART.
2. Power on the printer and press Enter when prompted:

   ```text
   Hit any key to stop autoboot
   ```

   <p align="center">
   <img width="400" alt="image" src="https://github.com/user-attachments/assets/dcfb3475-ac0d-4559-b79a-a709b3f46ea9" />
   <p align="center">Pic 3. Example of UART terminal</p>
   </p>

3. Run the following commands in U-Boot:

   ```bash
   setenv init /bin/sh
   boot
   ```

4. Once the Linux shell starts, prepare the filesystem:

   ```bash
   # Mount the virtual filesystems needed by system tools
   mount -t proc none /proc
   mount -t sysfs none /sys
   mount -t devtmpfs none /dev

   # Make / writable
   mount -o remount,rw /

   # Mount /data (check it first if filesystem corruption is suspected)
   mount /dev/mmcblk0p7 /data
   ```

5. Repair or revert the changes that prevented the printer from booting.

The system is not fully initialized, so some commands and services may be unavailable.

#### Checking the filesystem

Use `fsck` to diagnose filesystem errors. The root filesystem is on `/dev/mmcblk0p6` and the data filesystem is on `/dev/mmcblk0p7`.

Check `/data` before mounting it, or unmount it first if it is already mounted.

```bash
# Read-only check of the unmounted data partition
fsck -n /dev/mmcblk0p7
```

If errors are reported, back up important data before attempting repairs.

```bash
# Repair the unmounted data partition, reviewing the prompts
fsck -f /dev/mmcblk0p7
```

Mount `/data` again after the check or repair. To check or repair the root partition, use a separate recovery environment where `/dev/mmcblk0p6` is unmounted. Do not repair a mounted root filesystem.

#### Mounting a USB drive

```bash
# Step 1: Create a mount point
mkdir -p /mnt/usb

# Step 2: List and identify your USB device from the output (example: /dev/sda)
ls /dev/sd*

# Step 3: Print detailed information about the detected device (for example, /dev/sda)
fdisk -l /dev/sda

# Step 4: Mount the specific partition of your USB device (example: /dev/sda1)
# Make sure the filesystem type matches your USB's format (e.g., vfat for FAT32)
mount -t vfat -o codepage=437,iocharset=utf8 /dev/sda1 /mnt/usb

# Step 5: Verify that the USB device was mounted successfully:
ls /mnt/usb
```

Replace `/dev/sda1` with the actual USB partition.

#### Running the recovery image manually

With the Full Recovery image available on the USB drive:

```bash
# 1. Navigate to the USB device directory where the recovery image is stored.
cd /mnt/usb

# 2. Copy the image to a temporary folder.
# This example uses the Forge-X Full Recovery image.
mkdir -p /data/tmp
cp ./Adventurer5M-3.x.x-2.2.3-recovery-full.tgz /data/tmp/

# 3. Switch to the temporary folder.
cd /data/tmp

# 4. Unpack the recovery image.
# Note: Extraction may take some time depending on the size of the image.
tar -xvf Adventurer5M-3.x.x-2.2.3-recovery-full.tgz

# 5. Execute the recovery script to begin the recovery process.
# Note: Ensure the script is invoked using its full path.
/data/tmp/flashforge_init.sh

# 6. Wait for the recovery process to complete.
# The script will perform all necessary recovery operations.
```

Wait for the recovery process to finish.

After completing the repairs, reboot:

```bash
# Flush pending filesystem writes and restart the printer
sync
reboot -f
```

If the printer boots but SSH is unavailable, you can use the UART console with the default credentials `root` / `root`.

### Recovery using FEL

FEL is a low-level recovery method used when normal firmware recovery is no longer possible.

It requires access to USB0, soldering, and a compatible firmware dump.

- [Firmware recovery guide](https://disk.yandex.ru/d/ZBONCfNZEEiDMg)
- [Firmware dump and recovery tools](https://disk.yandex.ru/d/oie2Chx1rexkgw)

#### Steps to Restore Firmware

1. Prepare the USB0 connection using a JST PH2.0 5-pin connector.
2. If U-Boot is available, interrupt autoboot via UART and enter FEL mode. No additional button needs to be soldered in this case.

   ```text
   efex
   ```

3. Follow the linked recovery guide to connect the printer to your computer.
4. Verify that the firmware dump is compatible with your printer before flashing it:

   ```bash
   xfel_t113_ds extra sdmmc um3 sm0 write 0x00000000 dump.bin
   ```

> [!WARNING]
> Flashing a complete firmware dump overwrites the internal storage. Use FEL recovery only as a last resort.

If you are unsure how to proceed, ask for help in the [support group](https://t.me/+ihE2Ry8kBNkwYzhi) and provide the collected diagnostic logs.
