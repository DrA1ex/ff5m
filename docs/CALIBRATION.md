<a id="calibration-guide-for-flashforge-adventurer-5m-pro-with-forge-x-firmware"></a>

# Calibration Guide

This guide covers printer calibration for the Flashforge Adventurer 5M and 5M Pro running Forge-X.

Most calibrations can be performed directly from **Feather**, without manually entering G-code or editing configuration files. Manual instructions are also provided for Fluidd, Mainsail, Guppy, and Headless users.

<a id="disclaimer"></a>

> [!CAUTION]
> Incorrect calibration may damage the printer or the build plate. Perform all calibrations while the printer is idle and verify the results before printing.

## Prerequisites

- Check belt tension and the printer's mechanical condition.
- Clean the nozzle before probing the bed.
- Apply the recommended Forge-X settings before calibration.
- [Back up](/docs/CONFIGURATION.md#backup-management) your working configuration before making manual changes.

If you change `tune_klipper` or `tune_config`, perform the relevant calibrations again. Always recreate the bed mesh and verify the Z offset afterward.

<a id="configuration-overrides"></a>

For manual configuration changes, use `user.cfg` instead of modifying the base or generated configuration files.

Use `SAVE_CONFIG` to save calibration results when required. For older Forge-X versions, see [Klipper restart and saving](/docs/SCREEN.md#klipper-restart-and-saving).

## Before you start

Understanding how bed meshing works is essential for safe printing.

The bed mesh represents the printer's geometry at the time it was measured. An incorrect or outdated mesh may cause the nozzle to print in mid-air, scrape the build plate, or damage the printer.

- **Recalibration:** recreate the mesh after changing the build plate, nozzle, bed screws, or relevant motion settings.
- **Temperature:** the metal build plate changes shape as it heats. Measure the mesh at a temperature close to your intended printing temperature.
- **Saving:** creating a mesh is not enough. It must be saved under the correct profile name.
- **Temporary meshes:** KAMP and forced leveling use temporary meshes. Do not save them manually.

### Bed mesh profiles

| Screen or purpose | Profile name |
| --- | --- |
| Feather, Guppy, Headless | `auto` |
| Stock screen | `MESH_DATA` |
| Temporary mesh | `default` |

Forge-X automatically removes temporary meshes when they are no longer needed.

If a persistent mesh is missing, Forge-X may generate one before printing. Treat this as a fallback, not a replacement for proper calibration.

Always use Forge-X calibration workflows rather than generic Klipper probing commands such as `BED_MESH_CALIBRATE`. They do not perform all the preparation required by the AD5M load-cell system.

### Recommended calibration order

1. Safe Z.
2. Bed leveling screws.
3. Bed mesh.
4. Input Shaper.
5. Z offset.
6. Extruder and PID.
7. Axis dimensions and skew, if necessary.

If later adjustments affect the printer's geometry or motion parameters, recreate the bed mesh and verify the Z offset again.

## Safe Z calibration

Safe Z defines the absolute Z height used for safe lateral movements above the bed, including parking, nozzle cleaning, and calibration. It is not the same as the Z offset or the relative parking lift (`park_dz`).

The default value is 10 mm. This is a machine coordinate, not a guaranteed physical clearance between the nozzle and the build plate. The actual clearance may be smaller after adjusting the bed screws, installing a longer nozzle, or changing the build plate.

Recalibrate Safe Z after any change affecting the nozzle-to-bed geometry.

### Using Feather

**CONTROL → CALIBRATION → Z OFFSET → CALIBRATE SAFE Z**

1. Remove any plastic from the nozzle tip.
2. Start the Safe Z calibration.
3. Review the measured result and adjust it if necessary.
4. Save the selected value.

Safe Z calibration is also available through the initial Setup Wizard.

### Manual configuration

Only use a value that you have physically verified:

```gcode
SET_MOD PARAM=safe_z VALUE=10
```

After changing Safe Z, carefully verify a parking or cleaning movement and be ready to stop the printer if necessary.

## Bed Leveling Screws

Mechanical bed leveling reduces the height difference between the corners of the build plate.

### Using Feather

**CONTROL → CALIBRATION → BED SCREWS**

Follow the on-screen preparation instructions. Feather displays the required adjustments for each screw.

Adjust the nuts from underneath the bed and press **REPEAT** to measure again. Repeat until the remaining adjustments are acceptable.

### Manual calibration

Start the full preparation and measurement workflow:

```gcode
BED_LEVEL_SCREWS_TUNE EXTRUDER_TEMP=220 BED_TEMP=60
```

Adjust the bed screws as instructed.

To repeat the measurement while the printer remains homed and at the required temperatures, run:

```gcode
BED_LEVEL_SCREWS_PROBE
```

Turn off the heaters when finished:

```gcode
TURN_OFF_HEATERS
```

> [!IMPORTANT]
> If the bed-height variation exceeded approximately 1 mm, recalibrate the load-cell tare after adjusting the bed screws. See the [load-cell calibration instructions](/docs/FAQ.md#resolving-the-issue-by-calibrating-the-load-cell). If necessary, temporarily boot the stock firmware using `SKIP_MOD` to perform the official workflow.
>
> Always recreate the bed mesh after adjusting the bed screws.

## Bed Mesh Calibration

Bed meshing measures the build plate surface so Klipper can compensate for its shape during printing.

### Using Feather

**CONTROL → CALIBRATION → BED MESH**

Select the material, start the calibration, review the resulting mesh, and save it.

Feather automatically uses the `auto` profile.

### Manual calibration

```gcode
AUTO_FULL_BED_LEVEL EXTRUDER_TEMP=220 BED_TEMP=60 PROFILE=auto
SAVE_CONFIG
```

Adjust the temperatures for your material. Use `PROFILE=MESH_DATA` for the Stock screen.

Review the resulting mesh and verify the first layer with a small test print after completing the other required calibrations.

### Using different meshes for different materials

You can create separate bed mesh profiles for materials that require different bed temperatures.

For example, create a profile named `PLA_profile`:

```gcode
AUTO_FULL_BED_LEVEL EXTRUDER_TEMP=220 BED_TEMP=60 PROFILE=PLA_profile
SAVE_CONFIG
```

Select it in your slicer's start G-code:

```gcode
START_PRINT EXTRUDER_TEMP=[nozzle_temperature_initial_layer] BED_TEMP=[bed_temperature_initial_layer_single] MESH=PLA_profile
```

Alternatively, use OrcaSlicer's filament type to select the profile automatically:

```gcode
START_PRINT EXTRUDER_TEMP=[nozzle_temperature_initial_layer] BED_TEMP=[bed_temperature_initial_layer_single] MESH={filament_type[0]}_profile
```

Make sure all referenced profiles exist. See [Slicing](/docs/SLICING.md#start_print) for more information.

## Input Shaper Calibration

Input Shaper reduces ringing caused by mechanical vibrations, improving print quality at higher speeds.

Clear the build plate before starting calibration.

### Using Feather

**CONTROL → CALIBRATION → SHAPER**

Choose the vibration method:

- **STANDARD** (default) — the original Klipper 0.11 method, using short vibrations at the test point.
- **SWEEPING** — the newer Klipper 0.13 method, using sweeping movements during measurement.

Sweeping requires approximately 20 mm of free travel on each side of the test point. The test height must be at or above Safe Z.

Start the calibration and review the generated graphs. Feather automatically selects the recommended shaper settings for each axis, but you can choose alternative settings before saving the result.

Use **LAST RESULTS** to review previous measurements without repeating the calibration.

### Manual calibration

Run:

```gcode
FORGE_SHAPER
```

The macro uses Standard by default. To use Sweeping instead:

```gcode
FORGE_SHAPER SWEEP=1
```

Review the recommended settings and save them:

```gcode
SAVE_CONFIG
```

Generated graphs are available in Fluidd or Mainsail under **Configuration → mod_data → shaper → plots**.

For previous measurements, manual shaper selection, and CSV export, see the [calibration macros](/docs/MACROS.md#bed-leveling-and-calibration).

`ZSHAPER` remains available as a legacy alternative.

## Z-Offset Calibration

Z offset controls the distance between the nozzle and the build plate during printing.

- Decreasing Z offset moves the bed closer to the nozzle.
- Increasing Z offset moves the bed farther from the nozzle.

### Using Feather

**CONTROL → CALIBRATION → Z OFFSET**

1. Calibrate Safe Z, or skip it if the existing value has already been verified.
2. Follow the nozzle preparation and paper-test instructions.
3. Review and save the result.
4. Verify the first layer with a test print.

You can also adjust Z offset during printing using **Z ADJUST**. Changes take effect immediately but are not persisted until you press **SAVE**.

### Manual calibration

Print a small single-layer test and adjust Z offset in small increments using Fluidd or Mainsail.

Apply the selected value and enable automatic loading:

```gcode
SET_GCODE_OFFSET Z=-0.05
SET_MOD PARAM=load_zoffset VALUE=1
```

The value above is an example, not a universal recommendation.

Print another first-layer test to verify the result.

The Stock screen manages its own Z offset. For additional settings, see [Z-Offset](/docs/PRINTING.md#z-offset) and [Nozzle Cleaning](/docs/PRINTING.md#nozzle-cleaning).

## Extruder Calibration

Extruder calibration ensures that the printer feeds the requested length of filament.

### Using Feather

**CONTROL → CALIBRATION → EXTRUDER**

Follow the guided 100 mm extrusion measurement. Feather calculates the new `rotation_distance`, displays the proposed change, and saves the accepted value to `user.cfg`.

### Manual calibration

1. Heat the nozzle to a suitable temperature:

   ```gcode
   M83
   M109 S220
   ```

2. Mark the filament and extrude 100 mm:

   ```gcode
   G1 E100 F100
   ```

3. Measure the actual length of filament fed and turn off the heater:

   ```gcode
   M104 S0
   ```

4. Calculate the new rotation distance:

   ```text
   new_rotation_distance = old_rotation_distance × measured_distance / 100
   ```

   Example: `4.38 × 98 / 100 = 4.2924`.

5. Update `user.cfg`:

   ```ini
   [extruder]
   rotation_distance: 4.2924
   ```

6. Restart Klipper and repeat the measurement to verify the result.

Calibrate slicer flow and Pressure Advance separately afterward.

## PID Calibration

PID calibration improves temperature stability for the bed and hotend.

Use temperatures representative of your normal printing conditions.

### Using Feather

- **Bed:** CONTROL → CALIBRATION → BED PID
- **Hotend:** CONTROL → CALIBRATION → HOTEND PID

Select the material and follow the on-screen instructions. Review and save the results.

### Manual calibration

```gcode
PID_TUNE_EXTRUDER TEMPERATURE=220
PID_TUNE_BED TEMPERATURE=60
SAVE_CONFIG
```

Verify temperature stability after calibration.

## Axis Calibration Models

Axis calibration corrects systematic dimensional errors caused by incorrect motion parameters. This is a manual procedure requiring accurate measurements and configuration changes.

For advanced calibration, use a Calilantern or a similar model that measures axis dimensions and skew in one print.

For a basic dimensional check, print:

- **X/Y:** a 200 × 200 × 0.2 mm flat square.
- **Z:** a 20 × 20 × 200 mm hollow tower with one wall, no infill, and no top layers.

Scale the models down if necessary to match your measuring tools.

### Axis Calibration Steps

1. Measure the printed dimensions accurately.
2. Read the current `rotation_distance` values from `printer.base.cfg` or `user.cfg`.
3. Calculate the corrected values:

   ```text
   new_rotation_distance = current_rotation_distance × actual_size / expected_size
   ```

   Examples:

   - X/Y: `40 × 201 / 200 = 40.2`
   - Z: `8 × 199 / 200 = 7.96`

4. Add the required overrides to `user.cfg`:

   ```ini
   [stepper_x]
   rotation_distance: 40.2

   [stepper_y]
   rotation_distance: 40.2

   [stepper_z]
   rotation_distance: 7.96
   ```

5. Restart Klipper and verify the dimensions.

Do not use motion calibration to compensate for filament shrinkage, incorrect slicer flow, or other material-specific dimensional errors.

Recreate the bed mesh and verify Z offset after changing motion parameters.

### Skew Distortion

Use a Calilantern or another suitable calibration model to measure skew.

Apply the measured dimensions and save the correction as `skew_profile`:

```gcode
SET_SKEW XY=140.4,142.8,99.8 XZ=141.6,141.4,99.8 YZ=142.4,140.5,99.5
SKEW_PROFILE SAVE=skew_profile
SAVE_CONFIG
```

The dimensions above are examples. Use your own measurements.

Enable automatic loading of the saved profile:

```gcode
SET_MOD PARAM=disable_skew VALUE=0
```

Alternatively, you can define the skew correction directly in `user.cfg` using Klipper's skew correction configuration.

## Post-Calibration

- Verify the first layer with a small test print.
- Print a dimensional or print-quality test model.
- Recreate the bed mesh after changes affecting motion or bed geometry.
- Back up the confirmed working configuration.
- Check belt tension and first-layer quality periodically.
