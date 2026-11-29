# Screen modes and first-party Feather

Forge-X supports four mutually exclusive display modes: **STOCK**, **FEATHER**, **GUPPY**, and **HEADLESS**. The `display` setting changes more than what appears on the 800×480 panel: it rewrites the active Klipper configuration include, chooses who starts networking and Klipper, and changes the supported control/upload workflow.

**Feather is Forge-X’s built-in display implementation.** It is developed in this repository as a Klipper extension plus the bundled `typer` renderer—not an externally managed touchscreen application. It provides a bounded local control surface while keeping file management, state validation, and printer actions inside the existing Klipper stack. For process ownership, boot/restart sequencing, FIFO protocol, temporary runtime files, and the Typer/tslib input path, see [Feather runtime, Typer, and Klipper plugin wiring](feather-runtime.md).

> **Mode change boundary:** do not change display mode during a print. Non-stock modes disable the FlashForge application and its companion services. Feather can configure DHCP networking locally, but retain a documented recovery route before switching modes.

## Mode comparison

| Mode | Active root config | Local panel behavior | Main interactive control path | Runtime implications |
|---|---|---|---|---|
| `STOCK` | [`config/stock.cfg`](../../config/stock.cfg) | Vendor FlashForge application and touch UI | Stock UI/apps, plus Forge-X/Moonraker where compatible | Vendor app starts Klipper and owns stock-screen-specific behavior. It consumes more RAM. Standard reloads work in [updated builds](../../docs/SCREEN.md#klipper-restart-and-saving). |
| `FEATHER` (default) | [`config/feather.cfg`](../../config/feather.cfg) | Forge-X interactive status/control display | Feather for essential local actions; Fluidd/Mainsail for advanced work | First-party, low-resource display. Forge-X starts touchscreen, MCU, and Klipper even while offline; vendor app is stopped. |
| `GUPPY` | [`config/guppy.cfg`](../../config/guppy.cfg) | Interactive Guppy touchscreen | Guppy plus Fluidd/Mainsail/Moonraker | Separate Guppy/tslib processes are started in the chroot. |
| `HEADLESS` | [`config/headless.cfg`](../../config/headless.cfg) | No normal local display UI | Fluidd/Mainsail/Moonraker | Lowest UI footprint; intended for remote operation or a custom display implementation. |

All alternative configs include shared `base.cfg`, `headless.cfg`, and `client.cfg` as appropriate. Thus they retain Forge-X macros and most print behavior, but they deliberately do not retain the stock application’s upload, camera, Z-offset, and mesh-management assumptions.

## Selecting and applying a mode

The supported operator interface is the persisted mod parameter:

```gcode
SET_MOD PARAM=display VALUE=FEATHER
SET_MOD PARAM=display VALUE=GUPPY
SET_MOD PARAM=display VALUE=HEADLESS
SET_MOD PARAM=display VALUE=STOCK
```

`mod_params` persists the selection, then its `parameter_changed` shell hook invokes [`.shell/commands/zdisplay.sh`](../../.shell/commands/zdisplay.sh). That script applies one of [`.cfg/init.display.*.cfg`](../../.cfg/) configuration-delta files to `/opt/config/printer.cfg`: it includes the selected `config/*.cfg` root and removes competing mode includes. This is why changing `display` is a configuration migration, not merely a process toggle.

For non-stock modes, `zdisplay.sh` stops `firmwareExe`/`ffstartup-arm`, stops Guppy if present, retains or re-establishes network state, shows the splash/backlight sequence, reloads init, and hard-restarts Klipper. Guppy then starts its own chroot services. Returning to stock restores `stock.cfg` and schedules a reboot. The direct script commands—`stock`, `feather`, `guppy`, and `headless`—are recovery/maintenance mechanisms; prefer `SET_MOD` in normal operation.

## Boot and network consequences

At boot, [`.shell/boot/boot.sh`](../../.shell/boot/boot.sh) checks whether the selected mode is non-stock.

- **Stock:** it leaves the vendor boot/application path active.
- **Feather, Guppy, Headless:** the existing boot path starts `netd --adopt-existing` when `network.conf` is already present. A live connection is kept only when it matches the mod-owned desired transport and Wi-Fi SSID; otherwise the daemon cleans both transports and starts the saved target afresh. An older installation without that file starts in normal fresh mode once so netd can bootstrap its target. Feather continues immediately while networking establishes in the background; Guppy and Headless use the thin `netd-cli wait --timeout 180` before booting the MCU with `boot_mcu` and starting Klipper. Wi-Fi driver loading and all connection policy belong to the daemon.
- **Interactive touch:** the later `S99root` stage applies the touch settings through `ztouch.sh apply` before running `.root/start.sh`; `AUTO` starts `S35tslib` for Feather and Guppy. Typer retries `/dev/input/fgx_touch` until that device appears; plain Headless does not start touch input unless explicitly requested or declared by a custom screen.
- **Network failure:** Feather remains available offline and exposes its Network page. It no longer changes the selected display back to stock merely because DHCP or Wi-Fi failed.

Saved Stock network configuration remains compatible through the one-shot bootstrap or `--migrate-existing` path, but the following interaction belongs specifically to **Feather**, not the Stock connection menu. Feather can scan for 2.4/5 GHz WPA/WPA2-PSK networks, enter a password, reconnect a saved profile without exposing its PSK to the UI, or select Ethernet DHCP locally. An explicit Wi-Fi connection publishes its current attempt and makes at most three attempts when the 4-way handshake times out; normal maintenance of the selected desired network remains continuous. Feather itself never blocks startup on network establishment and can explicitly cancel an in-progress startup/reconnect attempt to remain offline and choose another network. A terminal wrong-password dialog offers replacement of the password for that specific network; the scan list has no global password-reset action. The scan rows render band, SSID, and signal as separate columns.

`netd` stores the selected transport and active SSID under `mod_data`, owns the WPA store, and keeps credentials out of argv and logs. Network work remains outside Klipper's decision logic: `netd` periodically re-observes WPA/interface/IP state and publishes one authoritative socket snapshot, while WPA/link events trigger the same reconciliation sooner; the reactor consumes that snapshot instead of managing or polling networking processes itself. A mutable connection command is rejected with `BUSY` while another connection operation is active; scan remains a separate daemon-owned operation and client EOF never cancels it. Cancellation is explicit through `CANCEL`: Wi-Fi-to-Wi-Fi may reselect the previous network, while a cross-transport connection is intentionally break-before-make and failure/cancel may leave runtime `DISCONNECTED`. When the Network page receives `CONNECTING`, Feather opens the progress page from that authoritative snapshot; an explicit cancel stays pending until netd acknowledges it, then returns to the normal Network page without starting another operation. Static addressing, hidden SSIDs, WPA-Enterprise, and profile editing beyond password replacement are outside this UI. In non-stock modes, upload through FlashPrint/FlashForge Orca remains unavailable; use the Moonraker workflow in [`docs/SLICING.md`](../../docs/SLICING.md).

The operator-facing configuration implications also change: use an `auto` bed mesh rather than stock `MESH_DATA`, manage Z-offset through Forge-X/Klipper workflows, and use Forge-X camera controls rather than the stock screen’s camera path. See [`docs/SCREEN.md`](../../docs/SCREEN.md), [`docs/PRINTING.md`](../../docs/PRINTING.md), and [`docs/CAMERA.md`](../../docs/CAMERA.md).

## Feather: built-in Forge-X interactive display

### Design goal and boundaries

Feather deliberately limits interaction to operations that can reuse reviewed Forge-X paths: browsing/starting virtual-SD files, pause/resume/cancel, guided filament handling, idle homing and bounded movement, heater/fan control, safe Z/screws/mesh workflows, local power-loss recovery, and DHCP network setup. Guided PID and input-shaper calibration are available in Feather. File deletion, advanced networking, and unrestricted G-code remain in Fluidd/Mainsail or documented console workflows.

The feature consists of three repository-owned pieces:

```text
config/feather.cfg
  └─ [feather_screen] enables the Forge-X Klipper extension
       ├─ feather_screen.py owns pages, validation, and actions
       ├─ ff5m_ui/ owns product pages and UI state
       ├─ ui/ owns shared layout, rendering and native FrameLoop integration
       │    ├─ draw FIFO /tmp/typer → typer → framebuffer
       │    └─ event FIFO /tmp/feather-events ← tap or held-pointer actions
       ├─ feather/control/joystick.py owns touch normalization and motion ramps
       └─ /dev/input/fgx_touch ← ts_uinput ← physical touchscreen
```

1. [`config/feather.cfg`](../../config/feather.cfg) includes common/headless/client macro layers and declares `[feather_screen]`.
2. [`feather_screen.py`](../../.py/klipper/plugins/feather_screen.py) is installed as a Forge-X-added Klipper `extras` plugin. Feather starts its renderer after the reactor can accept callbacks. The renderer uses the native `FrameLoop` in `ui/engine.py` to launch Typer on its own thread; the reactor registers the frame-loop event descriptor and handles printer actions. Feather shows an animated loading modal until Klippy is ready and then redraws complete pages only on navigation/state changes.
3. The bundled `typer` executable is exposed as `/root/printer_data/bin/typer`. Its interactive module polls the draw FIFO and calibrated Linux input fd in one thread, maintains only the current page’s hitboxes, and emits opaque action IDs rather than executing printer commands.
4. `netd` owns every network decision for the non-Stock paths — desired mode, association, continuous reconnect, DHCP, explicit 4-way recovery, process supervision and the authoritative published snapshot. The plugin holds one `AF_UNIX` stream connection to `/run/netd.sock` registered with the Klipper reactor, so network state arrives as an event rather than being polled: it spawns no child process, parses no log text, and keeps no retry policy of its own. The standalone `netd-cli` is another thin socket client over the same protocol and never starts or discovers the daemon. Closing a client socket never cancels daemon-owned work; cancellation is the explicit `CANCEL` command. A clear `AUTH_FAILED` terminates an explicit Wi-Fi change immediately. Only an explicit connection operation watches for a timeout in the exact `4WAY_HANDSHAKE` state. A timeout on attempts 1 or 2 asynchronously replaces `wpa_supplicant` and creates a fresh candidate; a timeout on attempt 3 terminates the operation as `WRONG_KEY`. A `WRONG_KEY` event is diagnostic and does not itself trigger recovery. Outside an explicit operation there is no netd 4-way watchdog, so `wpa_supplicant` retains ownership of normal recovery. Transient `ASSOC_REJECT`/`NOT_FOUND` conditions remain retryable. A failed user-requested switch does not restore the previous network and may finish `DISCONNECTED`. Normal desired-network recovery has no retry quota; only external callers such as non-Feather boot may stop waiting after a timeout.

The plugin reads Klipper state for extruder/bed temperatures, homed axes, idle and pause state, virtual-SD file, print stats, layer metadata, filament sensor, resurrection state, fan and current-print `M73` progress. Progress source selection is explicit: slicer `M73 P` first, elapsed time divided by slicer total-time metadata second, and virtual-SD file position only as the final fallback. A per-print floor prevents every source, including malformed `M73` sequences, from moving the displayed percentage backwards. It presents a persistent footer, file caption, progress bar, nested operation paths such as `PRINT PREP -> MESH VALIDATION -> CHECKING MESH`, estimated/elapsed time, guided workflows and a bounded error/disconnect panel. Shared hint and dialog primitives keep text inset from their borders. MCU shutdown, communication and scheduling errors are recognized as recoverable states and present a `FIRMWARE_RESTART` button instead of leaving a stale page that appears frozen. Config errors detected during startup offer `RESTART`, while a plain disconnect displays an explicit reconnecting state. During `START_PRINT` preparation, pause and filament controls stay disabled until `_START_PRINT.print_started` confirms that regular print G-code has begun; cancel remains available. Accepted cancellation reports whether a managed temperature wait is being interrupted or the current atomic stage must finish, while the global ABORT/M112 control remains available. Filament entry is additionally guarded by a request token and a live `print_stats` recheck, so a delayed `PAUSE` completion cannot reopen the filament workflow after cancellation or route Back to an inactive print page. Full pages redraw on navigation/state changes; footer, temperatures and progress update from the existing one-second timer. The Move page can also register continuous hitboxes: `typer` supplies absolute screen coordinates starting at `0,0` plus heartbeats, while Feather queues short native toolhead segments with the configured velocity, half acceleration, a bounded queue horizon, and the runtime-reported toolhead axis limits. When the stick is released, retained transverse acceleration is discarded so inertia decays along the current motion vector instead of creating a circular fly-off path.

The print page splits its content area into a left status/control column and a right preview panel. `/opt/config/mod/.bin/exec/preview`, built and published from the private native-source repository, reads the slicer PNG thumbnail embedded in the current G-code file and emits a bounded monochrome FXI1 contour mask. Decode and color work runs off-reactor; visible browser previews and background preload have their own workers and cannot occupy the foreground queue used by scans and print previews. The reactor owns the preview state and a bounded cache keyed by path, current file size, mtime, and image dimensions. The file browser and print page share that cache in both directions, while stale callbacks cannot paint a different file and a successful parallel browser request takes precedence over another request's failure. A missing, failed, timed-out, or malformed helper result becomes `NO PREVIEW` without affecting print controls. The helper exit contract is `0` for an FXI1 mask, `2` for no usable thumbnail, and `1` for an argument or processing error.

File confirmation owns two one-print mesh choices. The rebuild choice stages nullable `feather_force_leveling` and `feather_mesh_name` inputs on the headless `START_PRINT`; that macro resolves them into the existing `_START_PRINT.zforce_leveling` and `zmesh` contract. A Feather override also clears `SKIP_LEVELING`, and shared `FORCE_LEVELING` takes priority over KAMP. The screen identifies that override when KAMP is enabled. The dependent choice to retain the new mesh for future prints changes the generated profile from temporary `default` to session profile `auto`. Feather writes both inputs only after `SDCARD_PRINT_FILE` accepts the file, while `_COMMON_END_PRINT` clears them for both normal completion and cancellation.

Every `_START_PRINT` run also rewrites `_START_PRINT.zmesh_generated` with the profile name its leveling branch calibrated (`""` when it loaded or reused a profile): KAMP, an unnamed forced rebuild, and `print_leveling` without a `MESH` argument record the temporary `default`; a named forced mesh records its name; the missing-profile fallback records `auto` on Feather/Guppy/Headless and `default` on Stock. Forced leveling, `print_leveling`, and KAMP all preempt the fallback branch, so the `auto` fallback only runs when none of them is active. After a successful print, Feather offers permanent persistence through `SAVE_CONFIG` exactly when `zmesh_generated == "auto"`, the active bed-mesh profile is still `auto`, and the standing `print_leveling` policy is off — a policy re-measures on the next print anyway, so persisting would be noise. Declining, cancellation, and failure leave the profile unpersisted.

Every full-bed recalibration of `auto` funnels through `_FULL_BED_LEVEL` — the print-start fallback, forced rebuilds, the `print_leveling` policy, and `AUTO_FULL_BED_LEVEL` from the Feather calibration screen or the console. On non-stock displays, when the requested profile is `auto` and a standing `auto` profile exists, `_FULL_BED_LEVEL` first copies it to `auto_prev` (`BED_MESH_PROFILE LOAD=auto` then `SAVE=auto_prev`) immediately before `BED_MESH_CALIBRATE PROFILE="auto"` overwrites it. Both names remain loadable for the current session and become persistent together on the next `SAVE_CONFIG`. Without that save, a restart discards the pending changes and reloads whatever profiles were already present in `printer.cfg`; normally that restores the former mesh as `auto`, without an `auto_prev`. First-generation calibration (no standing `auto`), Stock displays, and every other profile name (`MESH_DATA`, `default`, material profiles) skip the copy.

Idle Z calibration and live print adjustment are deliberately separate pages and action namespaces. The idle workflow is an idle-only state machine:

```text
Safe Z briefing -> [skip | home -> center probe -> adjust -> save]
  -> material and nozzle-cleaning choice
  -> PREP / HOME / HEAT / [CLEAN] / TARE / READY
  -> zone summary
  -> paper test
  -> accept zone -> zone summary
  -> select average or zone -> save
```

The shared heating-material selector reads the merged `_MATERIAL_CONFIG` after `klippy:ready` and uses its ordered `heating_slots` on Heat, Filament, nozzle-cleaning, mesh, Z, and PID preparation screens. Cold Pull independently uses `cold_pull_slots`. Defaults, Fluidd prompt construction, and validation live in `config/material.cfg`; Feather parsing and centered 0–5 item selector layouts live in `feather/materials.py`, so the UI and macros cannot silently diverge. Empty Heating keeps manual Heat controls and the screws/Z no-clean path while disabling material-dependent starts; empty Cold Pull preserves the extruder calibration's Filament Ready path. Safe Z is checked or skipped before either preparation path starts, so `CLEAR_NOZZLE` can use the newly verified value. The cleaning path then calls the normal `CLEAR_NOZZLE` sequence and performs a final `LOAD_CELL_TARE`; the no-clean path never sends a bed temperature command, sets the nozzle target to `clear_cooldown_temp`, homes if needed, waits for that temperature, then lifts and tares. M108 still interrupts a live temperature wait directly; confirming a normal operation cancellation during that wait dispatches the same immediate path. Pending cancellation can be withdrawn before delivery, and M112 remains the immediate emergency path.

At active-session entry, [`feather/calibration/z.py`](../../.py/klipper/plugins/feather/calibration/z.py) records `gcode_move.homing_origin.z`, the current `load_zoffset` choice, `safe_z`, the bed mesh profile identity, and the exact in-memory `bed_mesh.z_mesh` object. Feather clears skew correction, sends `_SET_GCODE_OFFSET Z=0 MOVE=0`, and clears the mesh before measuring. Holding the mesh object itself is essential: loading a profile by name cannot reproduce an unsaved temporary or adaptive mesh. Before nozzle cleaning, the optional Safe Z stage homes, moves to twice the current `safe_z`, centers the toolhead, tares the load cells, runs the configured two-sample `PROBE`, and uses `probe.last_z_result + 5.0` as its coarse candidate. The operator can move that absolute candidate by 1 mm in either direction before `SET_MOD PARAM=safe_z` persists it. Saving or skipping opens the material and cleaning choice. Confirming that choice starts preparation in the existing Z session, retaining its original offset and mesh snapshot; preparation ends at twice the active `safe_z`. Back from this choice cancels the Z session through its normal cleanup path. Every normal exit first lifts to the active session's `safe_z` height when homed, turns off both heaters, restores either the original runtime Z-offset or the saved candidate, and passes the original mesh object back to `bed_mesh.set_mesh()` while restoring its profile identity. If no mesh was active, it restores `None`. A Klipper shutdown only clears local session bookkeeping; it neither issues motion during shutdown nor replaces the global error/Firmware Restart screen.

Each zone starts with the configured two-sample `PROBE`. `probe.last_z_result` becomes the zone-local trigger zero, then Feather retracts 0.5 mm before enabling manual controls. The result matches Klipper `PROBE_CALIBRATE`:

```text
candidate_z_offset =
    paper_contact_z - probe_trigger_z + configured_probe_z_offset
```

The machine's configured probe offset is currently `-0.25`, compensating for the load-cell trigger threshold without rewriting `[probe]`. Because local height is `paper_contact_z - probe_trigger_z`, `CLOSER` decreases both local height and the candidate; `FARTHER` increases them. Reset sets local height to the negative configured probe offset, which makes the candidate exactly `0.000`, and physically moves to that position. The manual fallback starts at half of the active `safe_z`, and the selectable paper-test steps are 0.005, 0.010, 0.025, 0.100, and 0.500 mm. No UI magnitude limit is applied in this idle paper-test phase; Klipper's axis limits remain authoritative. Accepted results are keyed by zone, so a repeated measurement replaces the earlier value. One result selects itself; multiple results select their arithmetic mean rounded to 0.001 mm. A spread above 0.025 mm warns without blocking save.

The live page still reads the effective value from `gcode_move.homing_origin.z` and sends `_SET_GCODE_OFFSET Z_ADJUST=... MOVE=1`, bypassing persistence until the operator presses Save. Klipper defines a positive offset as an addition to future G-Code Z heights, but the physical compensation depends on the machine kinematics. On FF5M mechanics, a negative adjustment raises the bed, so `CLOSER` is negative and `FARTHER` is positive. The live page remains available after the first layer, warns once per print when the runtime value differs from the saved value by more than 0.3 mm, and does not restore the old runtime value when the page or print ends. `START_PRINT` loads the saved value only when `load_zoffset` is enabled.

Both Z workflows read `temperature_sensor weightValue` once per status tick. Opening either workflow snapshots the current force as the immutable start marker and seeds the displayed range from `measured_min_temp`, `measured_max_temp`, and the current reading. Later readings extend the retained minimum or maximum instead of being clamped; the current fill and start marker are then recomputed against the expanded range. The gauge uses the theme's `danger` role above 400 g. During manual paper testing, a separate 800/600 g hysteresis shows a danger dialog once above 800 g and rearms only after load falls below 600 g. Automatic `PROBE` suppresses that dialog until the 0.5 mm retract completes because the configured sensor trigger is 1000 g.

The print page can return to the dashboard without interrupting the active job.
On the dashboard, the job card reopens print details, the temperature cards open
heat controls, and the network card opens network settings. The active job card
uses the same monotonic progress and time estimates as the full print page. A
Resurrection start keeps the recovered virtual-SD position as its initial
progress instead of rebasing it to zero. Its elapsed timer follows the ordinary
Klipper `print_stats.print_duration` lifecycle: it begins with resumed extrusion
and excludes pauses, just like the former non-interactive Feather display.

The dashboard wall clock reads the printer's Linux system clock, which
[`.root/S45ntpd`](../../.root/S45ntpd) keeps synchronized through
`pool.ntp.org`. It converts that time through the timezone selected by
`/etc/localtime`, not a Klipper print-time counter or a browser timezone.
The `[system_time]` Klipper plugin owns `SET_TIMEZONE` and atomically replaces
`/etc/localtime` in one of two ways. A named zone becomes a symlink to a
validated TZif entry under `/usr/share/zoneinfo`; leap-second `right/` entries
are rejected. `UTC+H[:MM]` and `UTC-H[:MM]` become a regular fixed-offset TZif
file written directly to `/etc/localtime`, so the timezone database is never
modified and a firmware update cannot leave a dangling selection. The signs
follow ordinary UTC notation, unlike the database's POSIX-signed `Etc/GMT`
names, and fixed offsets have no seasonal changes. A zero offset selects the
database `UTC` entry. Feather reads the zone name from the database link. For a copied TZif
it also accepts the name in `/etc/timezone` when the zone data matches. The picker
uses the current abbreviation or UTC offset when a location name is unavailable. Invalid input or a failed replacement leaves
the selected zone intact; temporary files are removed on failure.

After applying a selection and at `klippy:ready`, the plugin points the
process's `TZ` at `/etc/localtime` and makes libc reload it. The printer's
Python 3.7 is built without `time.tzset`, so the plugin calls `time.mktime()`,
which POSIX requires to act as if `tzset()` were called. libc rereads zone data
only when `TZ` changes, so the plugin passes through `UTC0` first; explicit
`TZ` also overrides an inherited process setting. It then emits
`system_time:timezone_changed`. Feather subscribes to that event and updates a
visible dashboard immediately through its ordinary page-value transaction.
Other pages read the updated process time when they next render. There is no
timezone polling in the dashboard. The native renderer and shared framework
are unchanged.

`SET_TIMEZONE` without `ZONE` only reports the current zone, local date/time,
and examples; it never selects a default. User-facing formats and examples are
in [MACROS.md](../../docs/MACROS.md). This selection changes the
interpretation of wall time, not the UTC system clock maintained by NTP.

Feather stores the selected material in `mod_params` as `current_material`. Selection through Feather, the interactive `LOAD_MATERIAL` prompt, `PREHEAT_MATERIAL`, or `LOAD_FILAMENT MATERIAL=...` updates the same value, so Fluidd actions and the local dashboard remain consistent after restarts. A saved name no longer present in `heating_slots` is normalized to `n/a`; calibration selects the first active Heating slot. Touch, dim/wake, action and long-operation diagnostics use the `[feather_screen]` prefix in the normal Klipper log.

### How operation status reaches Feather

Feather reads `context_path`, `current_state`, cancellation metadata, and the snapshot revision directly from `operation_context`. Managed macros publish compact type/state transitions, so nested operations automatically render their full path without caller-provided status strings. `CANCEL_PRINT` also publishes its current optional `REASON`; Feather includes a non-empty reason in the terminal cancellation message and otherwise keeps the generic result. Continue using normal `START_PRINT`, `PAUSE`, `RESUME`, and `CANCEL_PRINT` flows.

### Extending Feather safely

For a deliberately small custom indicator or status overlay, use the shipped `typer` tool and its documented batch interface; [Feather runtime, Typer, and Klipper plugin wiring](feather-runtime.md) is the developer reference. The established Feather plugin is the canonical example of safe FIFO ownership, double-buffered drawing, and state refresh.

Do **not** start a second process that writes arbitrary concurrent data to `/tmp/typer`. New actions must be registered as hitboxes and revalidate current `print_stats`/homing state in Python. Normal actions dispatch through reviewed Klipper macros or a bounded system helper. Direct toolhead access is reserved for the joystick planner, which must retain its acceleration, queue-horizon, watchdog, homing, and boundary tests.

## Guppy versus Feather

Guppy is an optional interactive screen integration, not the implementation base for Feather. Both modes reuse the small `ts_uinput` service. Feather uses `/dev/input/fgx_touch`; Guppy uses its `/dev/input/guppy` compatibility alias. Guppy additionally launches its separate multi-threaded application; Feather reads the normalized input directly from `typer` and keeps semantics in the existing Klipper process.

Choose Guppy for its broader independent UI. Choose Feather when the priority is essential local control with the smallest additional runtime and continued operation without a network.

## Diagnosis and recovery

1. **Confirm selected mode:** run `GET_MOD PARAM=display`; check the active include in `/opt/config/printer.cfg` only when diagnosing configuration routing.
2. **Check the panel and network independently:** Feather can be healthy while offline. Inspect its Network page and `/tmp/net_ip` before diagnosing Moonraker/web access.
3. **Feather-specific checks:** inspect Klipper logs, verify `/dev/input/fgx_touch`, `/tmp/typer`, and `/tmp/feather-events`, and avoid manually killing `typer` while Klippy owns the display.
4. **Recover safely:** boot through the documented dual-boot/skip path or use the documented display-off image if access is lost. From a recovered/stock-capable context, restore `STOCK` through `SET_MOD` or `zdisplay.sh stock`; use manual `variables.cfg` editing only as the documented last-resort recovery procedure.
5. **Validate after changes:** exercise stock mode plus each affected alternative mode; verify the animated pre-ready state, offline startup, DHCP recovery, MCU/Klipper startup, `FIRMWARE_RESTART` recovery, browser control, status/error display, and a safe print lifecycle. Do not test mode changes during production prints.

## Change guidance

Feather pages use content-sized containers for text and control groups. Text
height comes from the active font metrics, group height comes from its children,
and flexible space belongs between groups. Page declarations specify padding,
margins, gaps, and alignment rather than fixed text heights or manually summed
row sizes. Fixed dimensions need a concrete reason, such as a separator stroke,
a progress-track thickness, or the shared preview raster/cache resolution.
Content-sized text that changes without changing its measured dimensions must
remain a local repaint, including background restoration; it must not trigger a
page-wide layout pass merely because its string changed. The Designer consumes
the same measurement and reflection contracts.

Joystick feedback uses local damage restoration. An opaque repaint boundary
(including a bordered panel inside an overlay) must restore its own pixels
without promoting an ordinary telemetry update to the enclosing section.
Overlapping foreground content still requires composition repaint. Hidden
conditional branches defer binding evaluation until they become visible.

Render-queue capacity eviction of a state batch invalidates later deltas. The
renderer immediately asks the screen owner for a complete current surface and
footer, replacing queued partial updates. This bounded recovery runs on the
submitting reactor thread, preserves the current touch generation, and redraws
the Move page directly so an active joystick gesture and cursor survive. Normal
page navigation and worker restart retain their existing lifecycle. Animation
and same-key state replacement do not require this recovery.

- Preserve the one-root-config invariant: every new mode must have a matching `config` root and `.cfg/init.display.*.cfg` selection delta that removes incompatible roots.
- Treat `zdisplay.sh`, `boot.sh`, active Klipper config, and documentation as one change surface. A mode is broken if any one of selection, startup, remote control, or recovery is missing.
- Feather code runs in Klippy’s process and accesses shared screen/runtime resources. Keep refresh work bounded, run network work asynchronously, avoid full redraws in the one-second status timer, and validate RSS/swap on the constrained target hardware.
- Keep first-party Feather distinct from optional external screen integrations. Its reviewed action set and idle/printing safety gates are the product boundary.

## Source entry points

- Operator behavior and recovery: [`docs/SCREEN.md`](../../docs/SCREEN.md)
- Selection/config deltas: [`.shell/commands/zdisplay.sh`](../../.shell/commands/zdisplay.sh), [`config/`](../../config/), and [`.cfg/init.display.*.cfg`](../../.cfg/)
- Non-stock boot/fallback: [`.shell/boot/boot.sh`](../../.shell/boot/boot.sh)
- Feather implementation: [`config/feather.cfg`](../../config/feather.cfg), [`.py/klipper/plugins/feather_screen.py`](../../.py/klipper/plugins/feather_screen.py), and [Feather runtime](feather-runtime.md)
- Guppy lifecycle: [`.root/guppyscreen`](../../.root/guppyscreen), [`.root/S80guppyscreen`](../../.root/S80guppyscreen)
