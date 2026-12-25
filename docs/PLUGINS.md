# Plugins

| Plugin | What it does | Download |
| --- | --- | --- |
| Chamber Quick | See the chamber temperature in Feather’s Quick menu, even with a sensor alone. With a chamber heater, you can also see the target, set it manually or from a material preset, adjust it in 5 °C steps, or turn heating off. | [Chamber-Quick-v3.zip](https://github.com/user-attachments/files/36842435/Chamber-Quick-v3.zip) |
| Spoolman Quick | View the active filament spool, choose a different spool, or clear the selection in Feather’s Quick menu. Requires Spoolman configured in Moonraker. | [Spoolman_Quick_1.1.zip](https://github.com/user-attachments/files/36842445/Spoolman_Quick_1.1.zip) |

## Install a plugin

1. Download the ZIP and unzip it on your computer.
2. In Fluidd or Mainsail, open **Configuration → mod_data → plugins** and copy the extracted plugin folder there.
3. Follow the setup instructions in the plugin’s README, then run `APPLY_PLUGINS` in the console while the printer is idle.

`APPLY_PLUGINS` updates plugin links and configuration and restarts Klipper. If the plugin requires changes to Moonraker, reboot the printer instead.

See [Quick Actions](QUICK.md) to customize a menu or [Extending Forge-X](EXTENDING.md#your-own-klipper-packages) to disable or remove a plugin.
