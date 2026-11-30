# Forge-X Klipper extensions

Forge-X deploys **added Klipper `extras` modules** from [`.py/klipper/plugins/`](../../.py/klipper/plugins/) into stock Klipper’s `extras/` directory at boot. They are extensions—not the replacement stock-module patches described in [Built-in Klipper patching](klipper-patching.md). A plugin runs only when its matching configuration section is included by the active Klipper configuration.

The normal shared configuration, [`macros/base.cfg`](../../macros/base.cfg), includes [`macros/operation_context.cfg`](../../macros/operation_context.cfg) and loads `load_cell_tare`, `md5_check`, `tone_player`, and `mod_params`. The dedicated context file loads `operation_context` and defines its type registry. The alternative-display configuration [`macros/headless.cfg`](../../macros/headless.cfg) loads `resurrection`; Feather additionally loads `feather_screen` through [`config/feather.cfg`](../../config/feather.cfg). Its runtime ownership, FIFO protocol, and Typer lifecycle are documented in [Feather runtime, Typer, and Klipper plugin wiring](feather-runtime.md).

> **Usage boundary:** use the documented top-level macros and settings for normal operation. Some plugin commands are internal plumbing called by Forge-X macros; invoking them directly can bypass preparation or safety checks. Settings are persisted in printer-side `mod_data`, so do not edit that state as a substitute for its G-code interface.

## At a glance

| Extension | Loaded by | Main public interface | Purpose |
|---|---|---|---|
| `mod_params` | `base.cfg` | `LIST_MOD_PARAMS`, `GET_MOD`, `SET_MOD` | Validated persistent Forge-X settings and their change hooks. |
| `operation_context` + type registry | `operation_context.cfg` | Internal `_CONTEXT_*` commands | Tracks nested operations, current states, cancellation domains, and safe-point delivery. |
| `load_cell_tare` | `base.cfg` | `LOAD_CELL_TARE` | Safely zeroes the AD5M load cell before probing/print operations that depend on it. |
| `md5_check` | `base.cfg` | `CHECK_MD5` | Checks a slicer-written G-code checksum before a print and cancels corrupt jobs. |
| `tone_player` | `base.cfg` | `TONE`; macro wrappers `M300`, `BEEP`, `ALARM` | Plays PWM audio sequences through the printer’s audio hardware. |
| `resurrection` | `headless.cfg` | `RESURRECT`, `RESURRECT_ABORT` | Optional power-loss state capture and assisted print resume. |
| `feather_screen` | `feather.cfg` | `FEATHER_ABORT` | Drives the minimal Feather display/status UI. |

`operation_context` keeps the context path and current state separate in Klipper status. Metadata and cleanup are registered once per context type. Nested operations suspend and restore their caller automatically; managed waits temporarily replace only the current state. Each type has a `cancel_mode`: ordinary `interruptible` work stops at the next managed boundary, `cancelable` also defines an explicit cleanup domain, and `non_interruptible` work permits only the emergency `M112` path. Command errors, restart, shutdown, and disconnect clear the stack synchronously. Invalid manual operations report `!!` warnings without stopping G-code.

## `mod_params`: persistent Forge-X settings

[`mod_params.py`](../../.py/klipper/plugins/mod_params.py) reads the declared parameter schema from [`mod_params.json`](../../mod_params.json), loads/saves values in `/opt/config/mod_data/variables.cfg`, applies defaults and deprecation migrations, and exposes values as `printer.mod_params.variables` to Jinja macros. It validates types, enum values, finite numbers, and declared numeric bounds for both saved settings and incoming G-code/UI changes.

A damaged individual value falls back to its declared default without discarding valid neighboring settings. Explicit current keys take precedence over deprecated keys, even when the current value needs that fallback. INI interpolation is disabled so percent characters remain literal. A structurally invalid INI file still reports a load error.

The parameter store writes a complete adjacent temporary file before replacing the variables file. Failed writes or replacements preserve the previous file; the existing serialized change path also rolls back the in-memory value and schedules change hooks only after success. This protects against partial file writes; it does not promise durability through a power loss.

A `deprecated` block names the retired key and translates its stored values through `mapping`; a value the mapping does not list is refused. `carry_over: true` relaxes that for a pure rename, keeping any other stored value as it was — the mapping then only translates the values that must change, such as a retired default. A value already stored under the current key always wins over the deprecated leftover.

Every UI-visible label and description shares one settings row on the local screen and is truncated to fit it, so both must stay within the row width measured from the shared font metrics.

Use these commands from the Klipper console:

```gcode
LIST_MOD_PARAMS
GET_MOD PARAM=tune_klipper
SET_MOD PARAM=tune_klipper VALUE=1
```

`GET_MOD_PARAM`/`SET_MOD_PARAM` are equivalent longer command names; `RELOAD_MOD_PARAMS` reloads the persisted values. On a successful change, the configured `changes_gcode` invokes the shell `parameter_changed` hook. That hook owns immediate effects such as restarting Klipper after `tune_klipper`, restarting services, selecting a display, or enabling peripherals. Therefore, edit settings through `SET_MOD`, not by hand-editing `variables.cfg`.

Use [`docs/CONFIGURATION.md`](../../docs/CONFIGURATION.md) for operator-facing parameter guidance. `LIST_MOD_PARAMS` is the authoritative live inventory because the schema evolves.

## `load_cell_tare`: prepare the load-cell probe

[`load_cell_tare.py`](../../.py/klipper/plugins/load_cell_tare.py) provides:

```gcode
LOAD_CELL_TARE
```

The extension checks the current `temperature_sensor weightValue` reading against `cell_weight`. When a tare is needed, it verifies/reset-confirmation state, rejects bed pressure that would make zeroing unsafe, toggles the printer’s level-control pins to request tare, waits for confirmation, and checks the resulting reading. If it cannot complete safely, it raises a Klipper error; when a Forge-X print is active, the error path cancels that print.

Forge-X macros already call it before workflows that depend on accurate load-cell readings, including screw leveling, bed-mesh validation, start/print preparation, and resurrection recovery. Normal users should use those higher-level workflows. Run `LOAD_CELL_TARE` manually only to diagnose or prepare the sensor when the bed/nozzle state is known safe: remove pressure from the bed and be prepared for Z homing or a Z move if the plugin detects contact.

The `cell_weight` mod parameter governs the threshold. This is physical-printer safety logic—not a generic sensor reset—so test any change with a clean bed and conservative motion conditions.

## `md5_check`: reject corrupt G-code

[`md5_check.py`](../../.py/klipper/plugins/md5_check.py) registers:

```gcode
CHECK_MD5
CHECK_MD5 FILENAME="/path/to/file.gcode"
CHECK_MD5 DELETE=False
```

Without `FILENAME`, it checks the current virtual-SD file. The expected checksum is the first line in the format `; MD5:<digest>`; the plugin hashes the rest of the file. A file with no MD5 header is allowed with a warning. On a mismatch, the default behavior deletes the G-code and same-basename `.bmp`, cancels the current print, and raises an error. `DELETE=False` is useful for diagnosis when preserving the invalid file is intentional.

The shared `START_PRINT` flow invokes `CHECK_MD5` before preparation when the `check_md5` parameter is enabled (default enabled) and preparation has not already completed. For plain G-code, it is effective only when a checksum was added by the slicer post-processing helper. Supported OrcaSlicer 3MF files are verified during import and do not require this integration. For plain G-code, configure `addMD5.sh` or `addMD5.bat` as documented in [`docs/SLICING.md`](../../docs/SLICING.md#md5-checksum-validation); see [`docs/CONFIGURATION.md`](../../docs/CONFIGURATION.md) for the setting.

## `tone_player`: PWM sound

[`tone_player.py`](../../.py/klipper/plugins/tone_player.py) registers `TONE`, which accepts a space-separated `NOTES` sequence. Each token is `frequency:duration-ms`; a token containing only a duration is a silent pause:

```gcode
TONE NOTES="1000:100 50 1500:200"
M300 S1000 P100
```

The extension drives the printer PWM audio output while yielding through Klipper’s reactor between notes. Forge-X’s `TONE` macro wraps the extension command and honors the persistent `sound` setting; macro wrappers also provide `M300`, `BEEP`, `ALARM`, and a fixed `M356` melody. Prefer the wrappers for user-visible notifications so the sound preference is respected. [`docs/MACROS.md`](../../docs/MACROS.md) lists their user-facing forms.

## `resurrection`: optional power-loss recovery

Dedicated operator guidance, limitations, UPS advice, and the controlled-pause workflow are documented in [Power Loss Recovery](../../docs/POWER_LOSS_RECOVERY.md).

[`resurrection.py`](../../.py/klipper/plugins/resurrection.py) is configured through `headless.cfg`, which is also included by Feather. It stores recovery state in `/opt/config/mod_data/resurrection.json`. The `power_loss_recovery` mod parameter is enabled by default in new 1.4.2 configurations; changing it requires a Klipper restart.

### Checkpoint and recovery lifecycle

- During an eligible print, the timer requests a completed virtual-SD command boundary at the configured interval (`[resurrection] dump_time`, default 3 seconds, minimum 1). The checkpoint describes host-owned state, not the last physically executed MCU step.
- [`snapshot.py`](../../.py/klipper/plugins/recovery/snapshot.py) captures version-2 runtime state, including coordinate modes and offsets, temperatures (recorded by the caller), motion limits, extrusion, fans, Pressure Advance, retraction, progress and exclusions. File path, position, size and modification time identify the original G-code.
- [`companion.py`](../../.py/klipper/plugins/recovery/companion.py) stores mesh geometry, offsets, skew and object definitions separately. The immutable companion is published before its checkpoint reference; unchanged data can be reused. The main JSON is written to a temporary file, flushed and atomically replaced. Old companions are pruned only after successful publication.
- Recovery validates the file, checkpoint and companion, then restores the captured state directly. Only unversioned legacy checkpoints use [`legacy.py`](../../.py/klipper/plugins/recovery/legacy.py) to parse G-code up to the saved offset. The next regular checkpoint after successful legacy recovery upgrades it to version 2.
- A new print clears the old checkpoint; saving begins only after print preparation has completed and the SD job is running. An interrupted recovery retains its saved state where possible.

`RESURRECT` loads the original job and mesh, heats the bed before the nozzle, homes if needed, tares the load cell, restores coordinate and physical position separately, restores print state, and resumes virtual-SD printing. Failed recovery reports the original error and attempts cleanup, including canceling the loaded job and turning off heaters. `RESURRECT_ABORT` abandons recovery through a separate cleanup path that can heat and home before deleting the checkpoint. See the [operator instructions](../../docs/POWER_LOSS_RECOVERY.md#recovering-a-print).

The shared [PAUSE and RESUME macros](../../macros/client.cfg) call `_RESURRECTION_PAUSE` after `PAUSE_BASE` but before parking, and `_RESURRECTION_RESUME` after normal resume. Both calls are guarded by `supports_pause_markers`. Position checkpoint updates remain frozen while parked; subsequent object-exclusion changes may update the saved exclusions without replacing the pre-park position. The next completed SD command can produce a new position checkpoint after resume.

### Object-exclusion checkpoint contract and RFC gate

Klipper owns live exclusion state. Loading a virtual-SD job resets it, so recovery must restore definitions, active object, canonical excluded names and relevant extrusion-transform state before resuming. Version-2 snapshots store the live exclusion state and reference the companion object definitions; legacy checkpoints reconstruct definitions and markers from G-code. Missing exclusions in a legacy checkpoint mean none were saved.

Malformed names, missing required exclusion support, or restoration failures prevent resume. Restore names through the same quoting rules used by Feather. If a new transform is installed for a legacy checkpoint, set its initial extrusion-move count to zero so a currently excluded object is skipped immediately; version-2 recovery restores the saved transform state. Preparation movements must not pass through the recovered exclusion transform.

Rollback clears loaded exclusion state where possible, and a subsequent job load resets it again. The checkpoint remains available for retry where possible. No per-click durability beyond the checkpoint interval or exact reconstruction of physical motion on an abrupt power cut is promised.

Relevant regression tests:

```sh
.venv/bin/python -m unittest tests.test_resurrection tests.test_resurrection_exclusions tests.test_feather_exclude_objects
```

The [`sdcard_cancel` plugin](../../.py/klipper/plugins/sdcard_cancel.py) exposes
`SDCARD_CANCEL_FILE` for a file held by the timelapse start wait. Klipper's
`CANCEL_PRINT_BASE` does not close that file because the virtual SD is inactive
and `pause_resume` did not initiate its pause. The command calls the existing
virtual SD cancellation method without resuming the file first.

## `feather_screen`: alternative display integration

[`feather_screen.py`](../../.py/klipper/plugins/feather_screen.py) is loaded only in the Feather configuration (`SET_MOD PARAM=display VALUE=FEATHER`). It starts the bundled `typer` renderer, sends drawing commands through `/tmp/typer`, and receives named touch actions through `/tmp/feather-events`. The plugin owns the UI state machine and validates printer state before starting files, invoking pause/resume/cancel macros, moving homed axes, controlling heaters/fan, or starting an asynchronous network operation.

Its operator-facing registered command is:

```gcode
FEATHER_ABORT
```

Managed workflows publish `_CONTEXT_BEGIN TYPE=...` and `_CONTEXT_STATE`; Feather observes the structured snapshot and its revision during the normal update cycle. Interactive controls use the normal print and movement paths, and generic cancellation requests are resolved by `operation_context`. See [Screen modes and Feather](screens-and-feather.md) for the architecture and safety gates.

## Change and validation guidance

1. **Add configuration with the plugin.** A file under `plugins/` does nothing until an active config includes its `[module_name]` section; decide which display modes should load it.
2. **Keep public contracts explicit.** If a new command is meant for operators/slicers, document syntax, state dependencies, and failure behavior. Keep private status or lifecycle commands out of public examples.
3. **Preserve hardware safety.** Load-cell, recovery, and audio plugins reach shared device/MCU resources. Exercise their actual feature on supported hardware, not merely import/startup.
4. **Check mode and setting gates.** Validate stock, headless/Feather as applicable; test disabled settings as well as enabled behavior. `resurrection` in particular is absent from stock-only config paths.
5. **Use the deployment lifecycle.** Plugins are symlinked into stock `klippy/extras/` at boot and removed by uninstall. Follow [Built-in Klipper patching](klipper-patching.md) for compatibility and rollback requirements.

## Source entry points

- Plugin sources: [`.py/klipper/plugins/`](../../.py/klipper/plugins/)
- Shared extension declarations and callers: [`macros/base.cfg`](../../macros/base.cfg)
- Alternative-screen declarations: [`macros/headless.cfg`](../../macros/headless.cfg), [`config/feather.cfg`](../../config/feather.cfg)
- Parameter schema and shell reactions: [`mod_params.json`](../../mod_params.json), [`.shell/commands/zchanges.sh`](../../.shell/commands/zchanges.sh)
- Deployment/reversal: [Built-in Klipper patching](klipper-patching.md)
