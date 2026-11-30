# Compatibility

- **Printers:** Flashforge Adventurer 5M and Adventurer 5M Pro.
- **Stock firmware:** versions from **2.6.5 to 5.2.0** (latest tested). No stock firmware update or downgrade is required within this range.

<a id="why-the-firmware-version-rarely-matters"></a>
<a id="what-does-depend-on-the-firmware-version"></a>
<a id="which-firmware-to-use-with-the-stock-screen"></a>

## Stock firmware compatibility

Forge-X runs on top of the original FlashForge system and uses the existing hardware platform and MCU firmware. Updating the stock firmware is generally unnecessary. If you use the legacy Stock screen, see [Stock Screen](SCREEN.md#stock-screen-legacy) for firmware-specific recommendations.

Stock firmware updates and factory images may reset printer configuration values. [Back up your configuration](CONFIGURATION.md#backup-management) and verify calibration before printing.

## Adventurer 5M and 5M Pro

The two printers share the same platform, with differences in fans, enclosure panels, and the TVOC sensor. The Forge-X default `printer.base.cfg` and `printer.cfg` are byte-identical for the 5M and the 5M Pro (`.cfg/default/printer/Adventurer5M/` and `.cfg/default/printer/Adventurer5MPro/`).

For installation, download the Forge-X image for your printer model: `Adventurer5M-ForgeX-x.x.x.tgz` for the 5M or `Adventurer5MPro-ForgeX-x.x.x.tgz` for the 5M Pro ([Installation](INSTALL.md#flashing-the-firmware-image)).

## Supported combinations

Both printer models are supported with the stock firmware versions listed above. For installation, see [Installation](INSTALL.md). For assistance, include the printer model, stock firmware version, and Forge-X version when reporting a problem.
