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

Dedicated operator guidance, limitations, UPS advice, and the controlled-pause workflow are documented in [`docs/POWER_LOSS_RECOVERY.md`](../../docs/POWER_LOSS_RECOVERY.md).

[`resurrection.py`](../../.py/klipper/plugins/resurrection.py) is configured only through `headless.cfg`, which is also included by Feather. It stores recovery state in `/opt/config/mod_data/resurrection.json`. It remains inactive unless:

```gcode
SET_MOD PARAM=power_loss_recovery VALUE=1
```

While an eligible print is running, it periodically saves the G-code path/position, machine position, temperature targets, mesh, Z offset, and object exclusions; `dump_time` in a user `[resurrection]` section controls the interval (default 3 seconds). On startup, a valid saved state makes a recovery prompt available in Fluidd/Mainsail and Guppy, and the extension exposes:

```gcode
RESURRECT
RESURRECT_ABORT
```

`RESURRECT` validates the file and saved state, loads the saved mesh and virtual-SD position, restores selected motion/fan/pressure-advance state found in the G-code, homes, tares the load cell, returns to position, and resumes. `RESURRECT_ABORT` performs cleanup instead. This procedure can move a hot printer and is explicitly emergency recovery rather than a substitute for stable power. Follow the warnings and monitoring procedure in [`docs/POWER_LOSS_RECOVERY.md`](../../docs/POWER_LOSS_RECOVERY.md); a UPS remains the reliable solution.

Pause-safe checkpoints do not require a patched `virtual_sdcard`. The shared
`PAUSE` macro calls the private `_RESURRECTION_PAUSE` marker immediately before
`PAUSE_BASE`, and `RESUME` calls `_RESURRECTION_RESUME` immediately after a
successful `RESUME_BASE`. A third-party macro set should preserve that ordering.
Both calls are guarded by the `resurrection.supports_pause_markers` status field,
so the same macros remain compatible when the extension is absent or older.

### Object-exclusion checkpoint contract and RFC gate

**Problem and desired behavior:** virtual-SD loading resets `exclude_object`, so
power-loss recovery previously forgot exclusions made through any client. Save
those identifiers and apply them before virtual-SD resume, including exclusions
made after an earlier recovery and a checkpoint inside an excluded object.

**Ownership and state:** Klipper owns live exclusion state. Resurrection observes
`excluded_objects` when writing a checkpoint and stores a sorted, deduplicated
list of canonical names. Names are stable identifiers; list indexes and hashes
cannot replace them. Empty lists are omitted. The G-code reducer reconstructs
object definitions, optional center/polygon data, and the active START/END marker
from the original file up to the checkpoint, so none of that geometry is duplicated
in the checkpoint. The existing checkpoint cache contains only the last successfully
written snapshot. Paused updates replace only the exclusion field and never the
pre-park position; an unchanged list causes no write.

**Compatibility:** `excluded_objects` is optional and defaults to no exclusions.
Existing required fields keep their meaning, and unknown fields remain accepted.
No schema version or migration is needed. Older readers ignore the additional
field; they can resume but do not gain exclusion recovery. Compact ASCII JSON
retains older readers' locale compatibility while preserving Unicode identifiers.
Checkpoint publication still uses one temporary file, fsync, and atomic replacement.

**Failure and recovery:** invalid exclusion lists or command-breaking names stop
checkpoint loading. Required exclusion support is checked before loading the job
or preparing the printer. Restoration uses the same name quoting as Feather and
the normal EXCLUDE_OBJECT protocol. A command or transform failure prevents resume
and uses the existing rollback, leaving the checkpoint available. Already restored
definitions, exclusions, and their transform are reset during rollback and again
by the next file load before a retry.

One necessary Klipper integration exception is setting `initial_extrusion_moves`
to zero after installing the exclusion transform. Upstream primes a new transform
with five extrusion moves; recovery has already restored modal E/flow state and
must immediately skip a currently excluded object. The transform must be installed
successfully before this adjustment. No transform offsets or private coordinate
buffers are serialized, and no preparation move runs through the restored exclusion
transform.

**Tests:** unittest covers compact identifier snapshots, atomic-write failure,
missing/empty and unknown fields, Unicode/quoting, object marker parsing across
chunks, pause-safe updates, repeated recovery, exclusions before resume, initial
skipped movements, absent plugin, and command failure rollback. Local supplemental
checks exercise the pre-change checkpoint reader and the actual local Klipper
ExcludeObject movement transform. Neither check contacts a printer.

**Non-goals:** physical printer access, deployment, recovering exclusions that were
never captured by an old checkpoint, immediate per-click durability beyond the
existing checkpoint interval, and exact reconstruction of every motion queued
before an abrupt outage. RFC review keeps one owner for live state, one checkpoint
publication path, the existing reducer and rollback, and no new recovery framework.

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
