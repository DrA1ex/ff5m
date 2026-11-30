# Printing

Forge-X manages print preparation and completion through `START_PRINT` and `END_PRINT`. Use `PAUSE`, `RESUME`, and `CANCEL_PRINT` to control an active print.

<a id="operation-contexts-and-cancellation"></a>

`M108` interrupts Forge-X managed temperature waits, but not standard Klipper `M109` or `M190` waits. Some operations must finish their current step before cancellation. Use `M112` for an immediate emergency shutdown.

In Feather, Guppy, and Headless modes, pause saves the heater targets. Resume checks the filament sensor, restores the bed temperature, homes if needed, and restores the nozzle temperature before continuing. Missing filament leaves the print paused. The Stock screen uses its own pause/resume workflow.

Before printing, configure your [slicer](SLICING.md) and complete the [required calibrations](CALIBRATION.md).

> [!CAUTION]
> Incorrect or outdated calibration may damage the printer. Recreate the bed mesh and verify Z offset after changes affecting bed geometry or motion parameters.

Most settings described below are available in Feather under **CONTROL → SETTINGS → MOD PARAMETERS**. Alternatively, use `SET_MOD` in the Klipper console. See [Configuration](CONFIGURATION.md).

## Using stock Firmware with mod

When using the Stock screen, enable **Settings → Network → Network Mode → LAN-mode** for reliable Web UI and slicer communication.

## Calibration

In Feather, open **CONTROL → CALIBRATION**.

Always use Forge-X calibration workflows rather than generic Klipper probing commands, which lack the preparation required by the AD5M load-cell system.

See the [Calibration Guide](CALIBRATION.md) for all calibration procedures.

## Bed Mesh

Forge-X uses the following mesh profiles:

- **Stock:** `MESH_DATA`.
- **Feather, Guppy, Headless:** `auto`.
- **KAMP and forced leveling:** temporary `default` profile.

Do not save temporary meshes manually.

You can override mesh selection using the `START_PRINT` parameters or request full-bed leveling from Feather's print confirmation screen.

See [Bed Mesh Calibration](CALIBRATION.md#bed-mesh-calibration) and [START_PRINT](SLICING.md#start_print).

## KAMP

KAMP (Klipper Adaptive Meshing and Purging) measures only the area required for the current print, reducing preparation time.

> [!CAUTION]
> Releases before **1.4.1-11** contain a Smart Park / `MOVE_SAFE` bug. Do not enable or use KAMP, or call `MOVE_SAFE` while relative positioning (`G91`) is active. Upgrade to **1.4.1-11 or later** first.

**Feather:** MOD PARAMETERS → PRINTING → Use KAMP

1. Enable KAMP:

   ```gcode
   SET_MOD PARAM=use_kamp VALUE=1
   ```

   Alternatively, add `FORCE_KAMP=1` to `START_PRINT` for an individual print.

2. Enable object labels in your slicer:
   - **OrcaSlicer:** Process Profile → Other → Exclude objects.
   - **PrusaSlicer:** Print Settings → Output options → Label objects.

3. Add the area definition before `START_PRINT` to include supports, skirts, and other printed structures.

   **OrcaSlicer:**

   ```gcode
   KAMP_DEFINE_AREA MIN={first_layer_print_min[0]},{first_layer_print_min[1]} MAX={first_layer_print_max[0]},{first_layer_print_max[1]}
   ```

   **PrusaSlicer:**

   ```gcode
   KAMP_DEFINE_AREA MIN={min_x},{min_y} MAX={max_x},{max_y}
   ```

KAMP uses `LINE_PURGE` when priming is enabled. Do not add another purge algorithm to your start G-code, as it may move outside the measured bed area.

To disable priming entirely, set `disable_priming=1`.

## Bed Collision Protection

Forge-X uses the printer's load cell to detect unexpected force on the build plate.

**Feather:** MOD PARAMETERS → BED PROTECTION

- `weight_check` — enables collision protection (disabled by default, but strongly recommended).
- `weight_check_max` — maximum allowed load in grams (default: 1200).
- `weight_check_mode` — selects the protection action.

Available actions:

| Mode | Behavior |
| --- | --- |
| `EMERGENCY` (default) | Immediate shutdown during printer activity |
| `PAUSE` | Pause an active print; otherwise fall back to emergency shutdown during printer activity |
| `WARNING` | Report pressure and sound an alarm (if enabled) without stopping |

Normal pause is available during active printing after preparation, but not during other managed operations or temporary timelapse holds. It cannot immediately interrupt movements already queued on the MCU.

> [!WARNING]
> Enable protection only when the load cell reports reliable values at both cold and operating temperatures. A degraded sensor may drift by several kilograms.
>
> Setting the threshold too low may cause false triggers due to normal printing forces or the weight of the printed model.

See the related troubleshooting guides: [Bed pressure detected](FAQ.md#why-am-i-getting-a-bed-pressure-detected-error), [Sensor value exceeding the limit](FAQ.md#why-am-i-getting-shutdown-due-to-sensor-value-exceeding-the-limit), and [MCU errors](FAQ.md#why-am-i-getting-mcu-shutdown-with-unable-to-obtain-endstop_state-response-or-timer-too-close-during-start_print).

### Nozzle contact check before printing

After parking at the start of a print, Forge-X checks whether the nozzle is already pressing against the bed. The print is cancelled if the measured load reaches `weight_check_max`.

This check is independent of collision protection and is enabled by default (`nozzle_contact_check=1`).

If it triggers without actual nozzle contact, inspect and recalibrate the load cell.

## Power Loss Recovery (Resurrection)

Forge-X can attempt to resume printing after an unexpected power loss, reboot, or MCU shutdown.

**Feather:** MOD PARAMETERS → PAUSE, END & RECOVERY

```gcode
SET_MOD PARAM=power_loss_recovery VALUE=1
```

Enabled by default in new Forge-X 1.4.2 configurations. Available with Feather, Guppy, and Headless; the Stock screen uses its original recovery implementation.

> [!WARNING]
> Exact recovery is not guaranteed. The model may have moved or detached from the bed. Always monitor the recovery process.

See the dedicated [Power Loss Recovery guide](POWER_LOSS_RECOVERY.md) for setup, limitations, and recommendations.

## Bed Mesh Validation

Before printing, Forge-X can verify that the active mesh still matches the build plate by probing five points.

**Feather:** MOD PARAMETERS → BED MESH VALIDATION

- `bed_mesh_validation` — enables validation.
- `bed_mesh_validation_action` — selects the action.
- `bed_mesh_validation_tolerance` — allowed deviation (default: 0.2 mm).
- `bed_mesh_validation_clear` — cleans the nozzle before validation.

### How it works

| Action | Behavior |
| --- | --- |
| `CANCEL` (default) | Cancel printing when a point reaches the tolerance |
| `RECALIBRATE` | Generate a new mesh when a point reaches the tolerance, then continue preparation |
| `Z_OFFSET` | Compensate for a uniform height difference |

Recalibration replaces the active mesh for the current session without saving the configuration. An existing `auto` profile is backed up as `auto_prev`.

A dirty nozzle may cause incorrect validation results.

### Temporary Z-offset correction

`Z_OFFSET` applies a correction when the average signed difference (measured minus expected) exceeds 0.05 mm in magnitude, even if it is within the configured validation tolerance.

The correction is rejected if the spread between measurements reaches the tolerance or the correction or resulting offset exceeds the Live Z safety limit (normally 2 mm). The tolerance still applies to the spread even when the setting is hidden in this mode.

`bed_mesh_validation_z_offset_mode` selects how the correction is applied:

- **ADJUST** (default) — adds the correction, preserving the existing calibration offset.
- **REPLACE** — replaces the offset; use it if the old offset compensated for a previous mesh height error.

For example, with an existing offset of +0.05 mm and a measured difference of −0.20 mm, ADJUST produces −0.15 mm and REPLACE produces −0.20 mm.

```gcode
SET_MOD PARAM=bed_mesh_validation VALUE=1
SET_MOD PARAM=bed_mesh_validation_action VALUE=Z_OFFSET
SET_MOD PARAM=bed_mesh_validation_z_offset_mode VALUE=ADJUST
```

The correction is temporary. Forge-X restores the original offset after printing or cancellation, or during the next print preparation.

While compensation is active, all Z-offset changes remain temporary and Feather's Live Z **SAVE** button is disabled.

After power-loss recovery, avoid saving an offset that includes temporary compensation. Load the saved offset again with `LOAD_GCODE_OFFSET` or start the next print with automatic offset loading enabled.

> [!IMPORTANT]
> Z-offset compensation cannot correct a changed bed shape or a missing build plate. It is not a replacement for calibration.

## Z-Offset

**Feather:**

- CONTROL → CALIBRATION → Z OFFSET — calibrate the nozzle height.
- Z ADJUST — adjust the offset during printing. Press SAVE to keep the value unless temporary mesh compensation is active.

Decreasing Z offset moves the bed closer to the nozzle; increasing it moves the bed farther away.

For Fluidd and Mainsail, enable automatic loading of the saved offset:

```gcode
SET_MOD PARAM=load_zoffset VALUE=1
```

### Macros

<a id="example"></a>

```gcode
# Apply and save an offset
SET_GCODE_OFFSET Z=-0.05

# Apply without saving
_SET_GCODE_OFFSET Z=0.05

# Change the saved value without applying it
SET_MOD PARAM=z_offset VALUE=0.05

# Load the saved offset
LOAD_GCODE_OFFSET
```

The Stock screen manages its own Z offset.

See [Z-Offset Calibration](CALIBRATION.md#z-offset-calibration) and [Nozzle Cleaning](#nozzle-cleaning) for applying the saved offset during cleaning.

## Sound

**Feather:** MOD PARAMETERS → SOUND & MIDI

- `sound` — enables sound indications.
- `midi_on` — startup melody.
- `midi_start` — print-start melody.
- `midi_end` — print-completion melody.

MIDI files are stored under **Configuration → mod_data → midi**. You can upload your own files.

<a id="playing-midi-files"></a>
<a id="usage"></a>

To play a MIDI file manually:

```gcode
PLAY_MIDI FILE=For_Elise.mid
```

Sound must be enabled.

## LED light Control

**Feather:** MOD PARAMETERS → CHAMBER LIGHT

Use `LED S=75` to change the current brightness, or `LED_ON` and `LED_OFF` to toggle the light.

- `chamber_light` — configured brightness (default: 50%).
- `chamber_light_mode` — `AT_BOOT` (default), `PRINT_ONLY`, or `MANUAL`.

For inverted LED connections, override the configuration in `user.cfg`:

```ini
[led chamber_light]
invert: True
initial_WHITE: 0.2
```

Set `disable_screen_led=1` to give Forge-X exclusive LED control in Stock mode. Stock-screen LED controls will no longer work.

## Automation

**Feather:** MOD PARAMETERS → PAUSE, END & RECOVERY

- `stop_motor` — automatically disables motors 90 seconds after printing finishes.
- `auto_reboot` — automatically restarts the printer after a completed print.

Stock-screen dialog handling is configured separately through `close_dialogs`.

## Nozzle Cleaning

**Feather:** MOD PARAMETERS → PRINTING / PRINT START

- `zclear` — selects the purge-line algorithm.
- `disable_priming` — disables nozzle priming.
- `disable_cleaning` — disables nozzle cleaning before bed probing.
- `load_zoffset_cleaning` — applies the saved Z offset during cleaning.
- `clear_cooldown_temp` — sets the nozzle cooldown temperature.

Applying the saved Z offset during cleaning may help prevent bed scratches on some setups. Always ensure the nozzle is clean before probing.

### Nozzle sealing during heating

The `seal_nozzle_on_heat` option reduces filament oozing by holding the nozzle close to the build plate during the final temperature wait.

**Feather:** MOD PARAMETERS → PRINT START → Nozzle contact during final heating

Disabled by default.

> [!WARNING]
> Intended for rigid, durable PEI surfaces. A hot nozzle may leave permanent marks or dents on soft or delicate coatings. Keep this option disabled on sensitive build surfaces.

## Fixing Communication Timeout (E0011) / Move Queue Overflow (E0017) Error

Forge-X adjusts Klipper communication and move-queue parameters to reduce these errors.

The optimization is enabled by default. If previously disabled, restore it with:

```gcode
SET_MOD PARAM=tune_klipper VALUE=1
```

Changing this parameter restarts Klipper.

## Reducing Resource Usage

<a id="built-in-optimizations"></a>
<a id="switch-to-feather-screen"></a>
<a id="reduce-camera-resource-usage"></a>

For long or complex prints, reduce unnecessary system load:

- Use Feather instead of the Stock screen.
- Use the lightweight Forge-X camera implementation, reduce camera resolution or frame rate, or disable the camera.
- Avoid running unnecessary services.

Run `MEM` after boot and while reproducing the problem. As a general guideline, try to keep memory usage below 75–80%.

See the [FAQ](FAQ.md#what-causes-timer-too-close-or-mcu-errors-e0011) for troubleshooting memory-related and MCU errors.

<a id="klipper-timing-and-cpu-contention"></a>
<a id="do-not-disable-swap-to-save-resources"></a>
<a id="swap-and-compressed-memory"></a>

See [Configuration](CONFIGURATION.md#system-tuning) for system tuning and memory management.
