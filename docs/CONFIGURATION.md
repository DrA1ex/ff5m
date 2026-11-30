## Mod Configuration

The mod uses its own global configuration management system. The configuration file is located in Fluidd under Configuration -> mod_data -> variables.cfg.

However, manually editing this file is not recommended. Parameters alone don't directly control behavior; special scripts handle parameter changes and perform the necessary actions. Instead, use the provided macros to modify settings.

### Configuration Macros
- `LIST_MOD_PARAMS`: Lists all available mod parameters and their current values. Use this to explore the full range of configurable settings.
- `GET_MOD PARAM=<name>`: Retrieves the current value of a specific parameter.
- `SET_MOD PARAM=<name> VALUE=<value>`: Sets a new value for a specific parameter.

### Parameters Overview
The mod supports a wide range of parameters to customize printer behavior. Below is a summary of key parameters. For a complete and up-to-date list, always use the `LIST_MOD_PARAMS` macro.

#### Key Parameters
- **`auto_reboot`**: Configures automatic restart behavior.  
  - `OFF`: Disabled  
  - `SIMPLE_90`: Restarts after 1.5 minutes  
  - `FIRMWARE_90`: Firmware restarts after 1.5 minutes  

- **`close_dialogs`**: Controls dialog timeout behavior.   
  - `OFF`: Dialogs remain open   
  - `SLOW`: Closes after 20s (GDB method, may not work in all firmware versions)     
  - `FAST`: Closes after 20s and clears the previous dialog before starting another Stock print (API method; enable LAN-mode when using the Stock screen).

- **`disable_priming`**: Disables the purge line before printing when set to `1`.

- **`disable_cleaning`**: Disables automatic nozzle cleaning before bed probing when set to `1`.  

- **`disable_screen_led`**: Gives Forge-X exclusive control of the chamber light when set to `1`, disabling light control by the Stock firmware (relevant only when using the Stock screen).  

- **`display_eco`**: Dims the display after inactivity when set to `1` (default).

- **`disable_skew`**: Disables skew correction if set to `1`.  

- **`block_cloud`**: Blocks the stock FlashForge cloud / telemetry endpoints (Flash Studio / MQTT, VoxelShare, stock OTA, NetEase IM) if set to `1`. Default `0` (off) — leave disabled if you use FlashForge cloud, video streaming or model sharing. Blocking is done at name-resolution level (`/etc/hosts`) only. Full air-gap additionally requires router-level blocking of AlibabaCloud OSS upload URLs.

- **`tune_klipper`**: Enables Forge-X timing adjustments for Communication Timeout (E0011) / Move Queue Overflow (E0017). Default `1` (on); an existing saved value is preserved on update. To use the stock FlashForge AD5M TRSYNC timeout and lookahead flush time, run:

  ```gcode
  SET_MOD PARAM=tune_klipper VALUE=0
  ```

  Restore Forge-X timing with `SET_MOD PARAM=tune_klipper VALUE=1`. Changing this setting restarts Klipper. Other Forge-X fixes remain active; this does not restore the complete stock Klipper behavior. See [Klipper fixes](KLIPPER.md#all-changes) for the timing values.

- **`klipper_rt`**: Runs Klipper with real-time scheduling (`SCHED_RR`, priority 5). Disabled by default. Can reduce CPU scheduling delays, but does not resolve memory-pressure stalls or guarantee responsiveness.

- **`use_swap`**: Selects the swap backend.  
  - `OFF`: Disables swap. Not recommended for normal use: printing may work without swap while calibration, camera use, or recovery runs out of memory.  
  - `MMC` (default): Uses a swap file on the internal eMMC. This remains the predictable option for memory-intensive or latency-sensitive Klipper operations.  
  - `USB`: Uses a swap file on a connected USB storage device. See [USB preparation](MACROS.md#usb-and-firmware-updates) for the destructive `PREPARE_USB` workflow.  
  - `ZRAM`: Uses compressed RAM-backed swap with a 64 MB logical size by default and a 64MB low-priority eMMC overflow swap. It may help with rarely used, latency-insensitive secondary software. See the [ZRAM validation report](/.shell/boot/zram/README.md) for test results.  

- **`zram_algo`**: Selects the compression algorithm used when `use_swap=ZRAM`. `zstd` provides the best compression ratio, while `lzo-rle` and `lzo` reduce compression CPU cost.  

- **`safe_z`**: Sets the absolute Z height used before lateral parking, cleaning, and calibration moves. Default: `10` mm; minimum: `1` mm.

  Feather can calculate this value from the bed position in **Control → Calibration → Z Offset**. Re-run the Safe Z step after changing the nozzle or bed setup.

- **`pause_z_min`**: Sets the minimum absolute Z position used when parking for a pause (`PAUSE`, `M600`, layer pauses). The default is `50` mm.

- **`check_md5`**: Enables print-time MD5 verification for G-code files. For plain G-code, use the [post-processing script](/docs/SLICING.md#md5-checksum-validation) in your slicer. OrcaSlicer 3MF files are verified during import and do not require this option.

- **`use_kamp`**: Enables KAMP (Klipper Adaptive Meshing and Purging) if set to `1`.

  > [!CAUTION]
  > Releases before **1.4.1-11** contain a Smart Park / `MOVE_SAFE` bug. Do **not** enable or use KAMP, or call `MOVE_SAFE`, while relative positioning (`G91`) is active. Upgrade to **1.4.1-11 or later** first.

- **`camera`**: Enables the [Forge-X camera](CAMERA.md) if set to `1`. Setting it to `0` hides **4gx_camera** in the web interface and keeps its settings.

- **`screen_stream`**: `AUTO` (default), `ON`, or `OFF`. Automatic mode streams Stock, Feather, and Guppy; Headless stays off. Use `ON` to stream a custom screen in Headless mode. Disabled streams retain their webcam settings. See [Viewing the printer screen](CAMERA.md#viewing-the-printer-screen).

- **`timelapse`**: Takes photos during printing and creates a video. Off by default; see [Camera](CAMERA.md#timelapse) for setup.

- **`filament_switch_sensor`**: Uses the filament sensor if set to `1` (default): the print pauses on runout, a print does not start without filament, and `RESUME` checks for filament first.  
  **Note**: Used with Feather, Guppy, and Headless. It is not used with the Stock screen.   

- **`weight_check`**: Enables bed collision protection if set to `1`.  

- **`weight_check_mode`**: Collision action: `EMERGENCY` (default), `PAUSE`, or `WARNING`. Pause uses the normal `PAUSE` command during an active print after preparation; otherwise it falls back to emergency shutdown during printer activity. Warning only reports pressure and sounds the alarm. Shown when `weight_check` is enabled.

- **`weight_check_max`**: Load limit in grams for bed collision protection and the nozzle contact check.  

- **`nozzle_contact_check`**: Cancels the print at start if the parked nozzle already presses on the bed. On by default; set to `0` to disable. See [Printing](PRINTING.md#nozzle-contact-check-before-printing).  

- **`seal_nozzle_on_heat`**: Reduces oozing during the final nozzle heating. The nozzle probes the bed and stays close to its surface during the final temperature wait. Disabled by default; see [Nozzle sealing](PRINTING.md#nozzle-sealing-during-heating) for coating-damage precautions.

- **`bed_mesh_validation`**: Enables bed mesh validation protection if set to `1`.  

- **`bed_mesh_validation_action`**: On a mismatch, cancel the print (`CANCEL`, default) or generate a new mesh (`RECALIBRATE`). With `Z_OFFSET`, apply a temporary height correction whenever the signed average shift exceeds 0.05 mm in magnitude, even within the validation tolerance. Height correction requires a uniform shift (spread below the validation tolerance) and an offset within the Live Z safety limit; otherwise the print is canceled. Shown when validation is enabled.

- **`bed_mesh_validation_z_offset_mode`**: `ADJUST` (default) adds the correction to the current Z-offset; `REPLACE` uses the correction as the complete offset. Shown only for the `Z_OFFSET` action. The correction is never saved, and Z-offset changes are not saved while it is active. See [Printing](PRINTING.md#bed-mesh-validation).

- **`bed_mesh_validation_tolerance`**: Allowed difference in millimetres; default `0.2`. Shown when validation is enabled and the action is `CANCEL` or `RECALIBRATE`. In `Z_OFFSET`, this value still limits the spread between probe differences; the correction threshold remains 0.05 mm.

- **`user_plugins_override_patches`** (experimental): Lets [your own Klipper packages](EXTENDING.md#your-own-klipper-packages) replace Forge-X's own Klipper patches. Default `0`. Replacing stock Klipper modules does not need it. Reboot after changing it.

- **`tune_config`**: Enables firmware parameter tuning for optimized settings (motors, extruder rotation distance, probing, Z-parking, etc.).  
  **Warning**: After enabling, recreate the bed mesh, adjust Z-offset, and optionally recalibrate flow and Pressure Advance.  
  See changed parameters here: [tuning.cfg](/tuning.cfg)

### Changing Forge-X settings from Feather

Feather Settings provides descriptions and editors for the supported Forge-X parameters. It can also change display brightness, chamber-light level, sound feedback, and the active theme. When a setting requires a Klipper or full printer restart, Feather shows that requirement before the change is applied.

Use Fluidd or Mainsail for parameters that are not exposed on the touchscreen or when you need to edit configuration files directly.

## Backup Management

The mod includes a backup and restore system for the printer's configuration (`printer.base.cfg`). This is essential because stock firmware updates can alter critical parameters, such as `rotation_distance` for steppers, which may even lead to printer damage if not corrected.
To prevent this, the mod provides a backup management system.

### Configuring Backup Parameters

You can define which parameters or sections to include in the backup by editing the file located in Fluidd under **Configuration -> mod_data -> backup.params.cfg**.  
The syntax is straightforward:

```cfg
[include /path/to/conf.cfg]        # Add an include if it's missing
[include /path/to/conf.cfg] defer  # Add an include at the end of the file if it's missing
[section name]                     # Backup the entire section with all its parameters
[section name] parameter_name      # Backup only this specific parameter within the section

-[include /path/to/conf.cfg]       # Remove an include if it's present
-[section name]                    # Remove the entire section from the config
-[section name] parameter_name     # Remove a specific parameter from the section
```

### Backup & Restore

#### Klipper configuration Backup & Restore:

##### Features
- **Automatic Restore**: The most recent backup is automatically restored during the printer's boot process.
- **Manual Backup**: Backups are not created automatically. To create a backup, you must manually run the `CONFIG_BACKUP` macro.

##### Purpose
This feature is useful if you’ve tuned parameters in `printer.base.cfg`. When updating the stock firmware, some of these parameters may revert to their defaults. By using this backup and restore system, you can ensure your custom changes are not lost and are restored during boot.

##### Macros
The following macros control this functionality:
- **`CONFIG_BACKUP`**: Creates a backup of the current Klipper configuration.
- **`CONFIG_RESTORE`**: Restores the Klipper configuration from the most recent backup.
- **`CONFIG_VERIFY`**: Checks if the Klipper configuration has changed since the last backup.

#### Mod & Klipper configuration Backup & Restore

Create a backup of selected printer and Forge-X configuration files and user plugin packages before uninstalling or changing the configuration.

> [!IMPORTANT]
> Backup archives may contain private SSH keys. Do not share them publicly.

##### Macro
- **`TAR_BACKUP`**: Creates a compressed `.tar.gz` archive containing selected printer and Forge-X configuration files, user plugin packages, and SSH configuration and keys.

##### Backup Process
1. Run the `TAR_BACKUP` macro.
2. Download the generated archive from:  
   **Fluidd → Configuration → mod_data → `backup_<YYYYMMDD_HHMMSS>.tar.gz`**

##### Restore Process
1. Unpack the `.tar.gz` archive on your computer.
2. Drag and drop all extracted files as-is into:  
   **Fluidd → Configuration**
3. Reboot the printer to apply the restored configuration.

## User-Defined Parameters

The mod allows you to customize and extend functionality by defining your own macros or overriding existing printer parameters. See also [Customizing and extending Forge-X](EXTENDING.md) for more examples, including Feather dialogs and startup services. These settings override any printer configuration, including `tuning.cfg`. Additionally, you can adjust Moonraker-specific parameters.

> [!NOTE]
> Changes to `user.cfg` and `user.moonraker.conf` are applied after a restart or configuration reload.

### Customizing Printer Parameters

To add or override printer parameters, edit the file located in Fluidd under **Configuration -> mod_data -> user.cfg**.  
This file allows you to:

- Define new macros.
- Override existing parameters (e.g., from tuning.cfg).
- Add custom configurations.

**Example:**

```cfg
[gcode_macro MY_CUSTOM_MACRO]
description: My custom macro
gcode:
  M117 Hello, World!

[stepper_x]
rotation_distance: 40  # Override the rotation_distance for the X stepper
```

### Material slots

Feather and the material macros share the presets in `config/material.cfg`. To change names, ordering, or temperatures, add an override to `/opt/config/mod_data/user.cfg`:

```cfg
[gcode_macro _MATERIAL_CONFIG]
variable_heating_slots: [1, 2, 3, 4, 5]
variable_cold_pull_slots: [1, 2, 3, 6]

variable_material_1: 'PLA'
variable_material_1_heating: {
    'nozzle': 215,
    'bed': 60
}
variable_material_1_cold_pull: {
    'hot': 220,
    'cold': 100
}
```

Run `RESTART` after changing the override (this also works with the Stock screen, see [Klipper restart and saving](SCREEN.md#klipper-restart-and-saving)).

- `heating_slots` controls the order and membership of heating, filament-loading, and calibration selectors.
- `cold_pull_slots` controls the cold-pull selector.
- Each list accepts at most five unique positive slot numbers.
- Every active slot must have a unique valid material name and the corresponding temperature profile.
- Heating profiles require numeric `nozzle` and `bed` temperatures within the printer's hardware limits.
- Cold-pull profiles require valid `hot` and `cold` values, with `hot` above `cold` and high enough to permit extrusion.
- Remove a slot from a list to hide it from that workflow; an empty list is allowed and disables the corresponding choices safely.

See [Material workflow macros](MACROS.md#filament-management) for `SET_MATERIAL`, `PREHEAT_MATERIAL`, `LOAD_FILAMENT`, `LOAD_MATERIAL`, and `COLDPULL` behavior.

### Customizing Moonraker Parameters
To modify Moonraker-specific settings, edit the file located in Fluidd under **Configuration -> mod_data -> user.moonraker.conf**.  
This file allows you to adjust Moonraker behavior, such as API settings, notifications, or plugins.

**Example:**

```cfg
[authorization]
force_logins: true  # Require login for all users

[notifier my_notifier]
url: http://example.com/notify  # Custom notification endpoint
events: complete
body: Print finished
```

See [Moonraker settings](EXTENDING.md#moonraker-settings) for more.
