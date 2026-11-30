# Screens

<a id="which-screen-to-use"></a>

Forge-X uses **Feather** as its default and recommended touchscreen interface. Alternative display modes are available for users who prefer a different interface, remote control, or their own screen implementation.

<a id="why-feather-is-the-default"></a>

## Feather Screen

Feather is the native touchscreen interface of Forge-X, designed specifically for the resource-constrained hardware of the AD5M and AD5M Pro.

Unlike conventional touchscreen applications, Feather runs as a Klipper extension and uses the lightweight [Typer](TYPER.md) renderer. It does not need a separate UI application, FlashForge services, or a duplicate copy of the printer state.

Feather uses approximately **1–2 MiB of RAM**, compared to 10–20 MiB for the Stock screen. With only 128 MiB of RAM available on the printer, this leaves more resources for Klipper, camera streaming, and other services.

Feather is directly integrated with Forge-X and supports:

- Local and USB printing with model previews.
- Printer controls and filament management.
- Guided calibrations and material presets.
- Network configuration and initial Setup Wizard.
- Power Loss Recovery and print safety features.
- Mod parameters, color themes, and OTA updates.

See the [Feather guide](FEATHER.md) for usage instructions.

## Alternative Screens

### Guppy Screen

Guppy provides an alternative interactive touchscreen with lower resource usage than the Stock screen. Its interface and feature coverage differ from Feather.

### Headless mode

Headless mode disables the local touchscreen interface. Use it if you control the printer exclusively through Fluidd or Mainsail, or want to run your own screen implementation.

Switching to Headless solely to save memory is generally unnecessary when using Feather.

### HelixScreen

[HelixScreen](https://github.com/prestonbrown/helixscreen) is a third-party touchscreen interface supporting the AD5M and AD5M Pro.

The project provides a ready-made firmware image based on Forge-X, as well as [installation instructions](https://github.com/prestonbrown/helixscreen/blob/main/docs/user/INSTALL.md) for existing Forge-X installations.

HelixScreen is not a built-in Forge-X display mode.

<a id="stock-screen"></a>

### Stock Screen (legacy)

The Stock screen is retained for compatibility with the original FlashForge workflows. It requires the vendor services, consumes more resources, and may be affected by stock firmware-specific bugs.

**Feather is recommended instead.**

If you need the original FlashForge interface, stock firmware 3.1.x is recommended; newer stock firmware may be needed for FlashForge cloud services. See [Compatibility](COMPATIBILITY.md#stock-firmware-compatibility).

Enable **Settings → Network → Network Mode → LAN-mode** when using Fluidd, Mainsail, slicer uploads, or Forge-X features that communicate with the vendor API.

### Klipper restart and saving

Standard Klipper commands (`SAVE_CONFIG`, `RESTART`, and `FIRMWARE_RESTART`) work with all display modes.

Stock screen compatibility with these commands requires Forge-X **1.4.1-29+ / 1.4.2-beta-3-101+**. On older releases, update Forge-X instead of using the deprecated `NEW_SAVE_CONFIG` and `NEW_RESTART` commands.

<a id="quick-start"></a>
<a id="switching-to-alternative-screens--headless"></a>

## Switching display modes

> [!WARNING]
> Do not change the display mode during printing. Make sure network access works before switching to Guppy or Headless, or that you can recover access through [Dual Boot](DUAL_BOOT.md).

### Switching commands

Run the corresponding command in the Fluidd or Mainsail console:

```gcode
SET_MOD PARAM=display VALUE=FEATHER
SET_MOD PARAM=display VALUE=GUPPY
SET_MOD PARAM=display VALUE=HEADLESS
SET_MOD PARAM=display VALUE=STOCK
```

### Differences between display modes

Feather, Guppy, and Headless operate without the FlashForge companion services:

- Use [Moonraker-compatible slicer uploads](SLICING.md).
- Use the `auto` bed mesh profile instead of `MESH_DATA`.
- Use Forge-X [Z-offset calibration](CALIBRATION.md#z-offset-calibration).
- Use Forge-X [camera controls](CAMERA.md) and [Power Loss Recovery](POWER_LOSS_RECOVERY.md).

The Stock screen uses the vendor Z-offset and Power Loss Recovery workflows. FlashPrint and FlashForge Orca vendor upload and control paths are unavailable in non-Stock modes.

Feather supports DHCP Ethernet and WPA/WPA2-PSK Wi-Fi configuration directly from the touchscreen. Static IP addresses and enterprise Wi-Fi require manual configuration.

### Recovering access

If switching the display mode leaves the printer inaccessible, use [Dual Boot](DUAL_BOOT.md) and select **Stock + SSH** to temporarily boot into the stock firmware with SSH access.

From SSH or a recovery shell, run the appropriate command:

```sh
# Enable Feather
/opt/config/mod/.shell/commands/zdisplay.sh feather

# Enable Guppy
/opt/config/mod/.shell/commands/zdisplay.sh guppy

# Enable Headless
/opt/config/mod/.shell/commands/zdisplay.sh headless

# Enable Stock
/opt/config/mod/.shell/commands/zdisplay.sh stock
```

Alternatively, change the stored display parameter directly and reboot:

```sh
/opt/config/mod/.shell/commands/zconf.sh /opt/config/mod_data/variables.cfg --set "display='FEATHER'"
```

## Extending Screen Functionality

You can create your own Feather dialogs using Klipper `action:prompt_*` messages. See [Your own dialogs on the Feather screen](EXTENDING.md#your-own-dialogs-on-the-feather-screen).

For custom drawing and touch controls, use the [Typer renderer](TYPER.md), available at `/root/printer_data/bin/typer`.

Switch to Headless before running your own full-screen application. Do not run a separate Typer process alongside Feather, as concurrent access may interfere with the touchscreen. Test your implementation while the printer is idle.
