# Slicing

To print with Forge-X, configure your slicer's start and end G-code, printer connection, and file format.

The examples below are for **OrcaSlicer**. If you use another slicer, adjust the placeholders accordingly.

## Start and End G-code

Open **Printer Settings → Machine G-code** and replace the default start and end G-code. Keep the entire `START_PRINT` command on a single line, including all its parameters.

### For Feather, Guppy, or Headless

**Start G-code**

```gcode
START_PRINT EXTRUDER_TEMP=[nozzle_temperature_initial_layer] BED_TEMP=[bed_temperature_initial_layer_single]
```

**End G-code**

```gcode
END_PRINT
```

<a id="for-stock-screen"></a>

### For Stock Screen (legacy)

**Start G-code**

```gcode
START_PRINT EXTRUDER_TEMP=[nozzle_temperature_initial_layer] BED_TEMP=[bed_temperature_initial_layer_single]
M190 S[bed_temperature_initial_layer_single]
M104 S[nozzle_temperature_initial_layer]
```

**End G-code**

```gcode
END_PRINT
```


## Configuring Moonraker / Klipper connection

Open the **Physical Printer** settings and configure the connection:

```text
Host type: Moonraker / Klipper
Hostname, IP or URL: http://<printer_ip>:7125
```

Depending on the slicer version, the host type may also be called **Klipper (via Moonraker)** or **Octo/Klipper**.

Click **Test** to verify the connection. You can now upload sliced files and start prints directly from the slicer.

## 3MF support (recommended)

Starting with **Forge-X 1.4.2**, OrcaSlicer 2.4.0 and newer can upload packaged `.gcode.3mf` files directly to the printer.

Open **Printer Settings → Basic information → Advanced**:

- Set **G-code flavor** to **Klipper**.
- Enable **Use 3MF instead of G-code**.

Forge-X automatically verifies the embedded MD5 checksum during import. No additional checksum scripts are required.

> [!NOTE]
> If you use Forge-X 1.4.1 or older, disable **Use 3MF instead of G-code** and configure [MD5 checksum validation](#md5-checksum-validation) for plain G-code files.

## Print preview thumbnails

Feather displays model previews in the file browser and on the print screen.

Open **Printer Settings → Basic information → Advanced** and set **G-code thumbnails** to:

```text
512x512/PNG
```

Save the profile and re-slice your models to include the new thumbnails.

## Bed coordinates

The default OrcaSlicer profiles for the AD5M and AD5M Pro already use the correct bed center origin (`0, 0`).

When creating a custom profile, use the following corners in **Printer Settings → Basic information → Printable area**:

```text
-110x-110
110x-110
110x110
-110x110
```

Do not include `G92 X0 Y0 Z0` in your start G-code. Re-slice existing files after changing the profile.

## START_PRINT

The `START_PRINT` macro controls print preparation, heating, and bed meshing.

In addition to the required `EXTRUDER_TEMP` and `BED_TEMP` parameters, you can customize the preparation process:

<a id="parameters"></a>

| Parameter | Description |
| --- | --- |
| `FORCE_KAMP=1` | Force adaptive bed meshing |
| `FORCE_LEVELING=1` | Force full-bed meshing |
| `SKIP_LEVELING=1` | Skip bed mesh generation |
| `MESH=PLA_profile` | Load a specific mesh profile |

These parameters are optional. Normally, the printer uses its configured defaults.

See [Macros](/docs/MACROS.md#feather--headless-specific-macros) for the full parameter reference and [Calibration](/docs/CALIBRATION.md#before-you-start) for details on bed meshing.

> [!CAUTION]
> Releases before **1.4.1-11** contain a Smart Park / `MOVE_SAFE` bug. Do not enable or use KAMP, or call `MOVE_SAFE`, while relative positioning (`G91`) is active. Upgrade to **1.4.1-11 or later** first.

## Layer tracking

Layer tracking enables layer-based timelapse capture and pause-at-layer functionality.

Open **Printer Settings → Machine G-code** and add the following commands if they are missing.

**Start G-code**, before `START_PRINT`:

```gcode
SET_PRINT_STATS_INFO TOTAL_LAYER=[total_layer_count]
```

**After layer change G-code**:

```gcode
SET_PRINT_STATS_INFO CURRENT_LAYER={layer_num + 1}
```

Save the profile and re-slice the model.

### Timelapse

Forge-X automatically captures photos at the configured interval. Layer mode requires the layer information above; time and progress modes do not.

Do not add `TIMELAPSE_TAKE_FRAME` to your slicer profile. Remove it if present.

See [Timelapse](/docs/CAMERA.md#timelapse) for configuration.

### Pause at Layer

Available with Feather, Guppy, and Headless.

<a id="example"></a>

For example, to pause at layer 20, run the following command during printing:

```gcode
SET_PAUSE_AT_LAYER ENABLE=1 LAYER=20 MACRO=PAUSE
```

See [Layer Pauses](/docs/MACROS.md#layer-pauses) for more options.

## MD5 Checksum Validation

MD5 validation protects against printing corrupted G-code files.

**If you use OrcaSlicer 3MF files with Forge-X 1.4.2 or newer, no additional configuration is required.** The embedded checksum is verified automatically during import.

For plain G-code, `check_md5` is enabled by default, but the slicer must add a checksum using the script below.

### Enabling MD5 Checksum Validation

<a id="downloading-the-script"></a>
<a id="configuring-the-script-in-orcaslicer"></a>

1. Download the post-processing script for your operating system:
   - **Windows:** [addMD5.bat](/addMD5.bat)
   - **Linux / macOS:** [addMD5.sh](/addMD5.sh)

2. Open **Print Profile → Other → Post-Processing Scripts** in OrcaSlicer.
3. Enter the full path to the downloaded script.
4. Save the profile and re-slice your models.

On Linux and macOS, make the script executable if necessary:

```bash
chmod +x ./addMD5.sh
```

On macOS, if the script is blocked, you may also need to remove its quarantine flag:

```bash
xattr -d com.apple.quarantine ./addMD5.sh
```

### How it works

The script adds the MD5 checksum as a comment on the first line of the G-code file.

Forge-X verifies the checksum before printing:

<a id="notes"></a>

- **Valid checksum:** printing continues normally.
- **Missing checksum:** a warning is displayed, but printing is allowed.
- **Invalid checksum:** printing is canceled and the corrupted file is deleted by default.

See [Configuration](/docs/CONFIGURATION.md) for additional mod settings.
