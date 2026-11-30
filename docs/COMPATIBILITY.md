# Compatibility

- **Printers:** Flashforge Adventurer 5M and Adventurer 5M Pro.
- **Stock firmware:** versions from **2.6.5 to 5.2.0** (latest tested). No stock firmware update or downgrade is required within this range.

<a id="why-the-firmware-version-rarely-matters"></a>
<a id="what-does-depend-on-the-firmware-version"></a>
<a id="which-firmware-to-use-with-the-stock-screen"></a>

## Stock firmware compatibility

Forge-X runs on top of the original FlashForge system. The underlying Linux system, kernel, and MCU firmware remain the same across supported stock firmware versions.

Stock firmware updates mainly affect the Stock screen and related FlashForge services, which Forge-X does not rely on when using Feather, Guppy, or Headless. Therefore, there is no need to update or downgrade the stock firmware.

If you use the legacy Stock screen, see [Stock Screen](SCREEN.md#stock-screen-legacy) for firmware-specific recommendations.

Stock firmware updates and factory images may reset printer configuration values. [Back up your configuration](CONFIGURATION.md#backup-management) and verify calibration before printing.

## Adventurer 5M and 5M Pro

The Adventurer 5M and 5M Pro are essentially the same printer, sharing the same core hardware, motion system, and computing platform.

The main hardware differences are:

- Enclosure panels.
- Additional fans and their corresponding power and control circuitry on the motherboard.
- A power button with a dedicated MCU.
- A TVOC sensor and an air filtration system with an adjustable airflow damper.

From Forge-X's perspective, both models use the same underlying platform and share the same functionality.

For installation, download the Forge-X image for your printer model: `Adventurer5M-ForgeX-x.x.x.tgz` for the 5M or `Adventurer5MPro-ForgeX-x.x.x.tgz` for the 5M Pro ([Installation](INSTALL.md#flashing-the-firmware-image)).

## Supported combinations

Both printer models are supported with the stock firmware versions listed above. For installation, see [Installation](INSTALL.md). For assistance, include the printer model, stock firmware version, Forge-X version, and active display mode when reporting a problem.
