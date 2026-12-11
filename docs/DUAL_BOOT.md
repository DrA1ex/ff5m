## Dual Boot and Recovery Menu

The mod provides an early recovery menu before its normal services start. You can use it to start the stock firmware, check system files, download or flash a recovery image, or enable SSH access.

If the recovery menu itself cannot start, the printer continues into stock firmware. If recovery is interrupted by a power loss or restart, the next boot starts stock firmware once. After a completed stock boot, the next reboot returns directly to the normal Forge-X boot path.

The stock boot path temporarily restores the stock display configuration before Klipper starts. Your selected Forge-X display mode is applied again on the next normal Forge-X boot. If this restoration fails or times out, startup still continues with stock firmware.

To use this feature, you have several options:

### Using the Boot Skip Option

When you see this message during startup:   

```
REBOOT THE PRINTER NOW TO ENTER RECOVERY!
```

Reboot during this message. On the next startup, the **Forge-X Recovery** menu opens.

The menu offers:

- **BOOT OPTIONS** — start stock firmware with recovery SSH enabled or disabled (Stock + SSH / Stock Only).
- **SYSTEM / DIAGNOSTICS** — system integrity checks, storage management, diagnostics, and hardware tuning.
- **FIRMWARE / RESTORE** — download and install Forge-X, stock firmware, and recovery images; manage downloaded images.
- **BACKUP / RESET** — back up settings, reset configuration, or uninstall Forge-X.
- **NETWORK / SSH** — configure network connectivity and recovery SSH access.
- **REBOOT** — restart the printer.

See [Forge-X Recovery Menu](RECOVERY.md#forge-x-recovery-menu) for details.

The release list includes stable and beta releases. Keep the printer powered on until any firmware installation reports that it has finished.

### Using USB Drive

Format a USB drive to FAT32 and place an empty file in the root directory:  
- Name the file `SKIP_MOD` for **Stock Only**.
- Name the file `SKIP_MOD_SOFT` for **Stock + SSH**.

Insert the USB drive before turning on the printer. The mod will automatically recognize the USB drive and load in the selected mode.

### Run Macro via Fluidd/Mainsail

Run the macro in Klipper's console:  

- `SKIP_MOD` for **Stock Only**.
- `SKIP_MOD_SOFT` for **Stock + SSH**.

The mod will automatically reboot and load in the selected mode.
