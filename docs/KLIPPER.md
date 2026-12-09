<a id="klipper-fixes-and-ad5m-specific-hardening"></a>

# Klipper fixes and AD5M-specific improvements

Forge-X retains the original FlashForge Klipper, based on Klipper 0.11, while incorporating important fixes and features from newer upstream versions.

The goal is to improve reliability, performance, and print quality without replacing the entire software stack or requiring an MCU firmware upgrade. The changes are adapted specifically to the AD5M's limited memory, processing power, and communication bandwidth.

### Key improvements

- Fixed `Timer too close` shutdowns caused by dense G-code (Forge-X 1.4.2 and newer).
- Improved MCU communication and mitigations for E0011 / E0017 errors.
- Adaptive Pressure Advance support backported from Klipper 0.13.
- Faster startup and reduced memory, CPU, and logging overhead.
- Improved homing, probing, and calibration reliability.
- Extended Input Shaper capabilities.
- Improved G-code file handling and Power Loss Recovery support.

All patches are applied automatically. No additional configuration is required, and the original Klipper files are restored when Forge-X is uninstalled.

The `tune_klipper` setting defaults to `1`; updates preserve an existing saved value. Disabling it restores the stock FlashForge TRSYNC timeout and lookahead flush time only. Other fixes remain active. See [Configuration](CONFIGURATION.md#system-tuning).

## Approach

Forge-X uses the lightweight, hardware-compatible FlashForge host Klipper and stock MCU firmware. Selected fixes and features are backported instead of replacing the entire stack with a newer Klipper release. This is not a complete Klipper 0.13 tree.

See [Why Forge-X](../README.md#why-forge-x) and [Why doesn't Forge-X use Klipper 0.13?](FAQ.md#why-doesnt-forge-x-use-klipper-013).

## The `Timer too close` problem

The AD5M can hit `Timer too close` during demanding G-code. A reproducible example is [issue #40](https://github.com/DrA1ex/ff5m/issues/40): the supplied G-code failed at the same point on Forge-X and on the stock firmware.

The cause is host starvation. Sufficiently dense G-code can keep Klippy busy buffering motion for so long that other reactor work does not run in time. When the host falls behind far enough, the MCU receives work scheduled too close to its clock and shuts down.

Forge-X 1.4.2 fixes this in Klipper itself: `toolhead.py` periodically yields to the reactor while buffering dense motion (a backport of upstream commit [50cb362](https://github.com/Klipper3d/klipper/commit/50cb362234f277a4923f1d59d21473d1e0317f62)), together with the newer reactor event-dispatch fixes. The reproducer from issue #40 was marked fixed in Forge-X 1.4.2 Beta 3.

> [!IMPORTANT]
> `Timer too close` is a generic Klipper shutdown reason and can still be caused by unrelated hardware or system faults, such as unstable power or severe I/O stalls. The fix targets the reproducible host-starvation case caused by heavy G-code. See also the [F.A.Q.](FAQ.md#what-causes-timer-too-close-or-mcu-errors-e0011)

## All changes

The shipped host-side changes are grouped by topic below, with links to their upstream basis (where applicable) and the published Forge-X history. Upstream changes are cherry-picked or adapted to the 0.11 code; the commit messages explain the differences.

### Reliability and communication

- **`Timer too close` (dense G-code)** — `toolhead.py` yields to the reactor while buffering moves, to prevent host starvation of MCU communication and timers in the targeted dense G-code case. Extra buffering yields wait for at least 20 ms of reactor dispatch work and are suppressed during low-latency joystick submissions.

  Based on: [50cb362](https://github.com/Klipper3d/klipper/commit/50cb362234f277a4923f1d59d21473d1e0317f62) (adapted). History: [`c7adba6`](https://github.com/DrA1ex/klipper-ad5m/commit/c7adba6747aa27b83b33e54fb81fd8662a5202fe), [`14172b6`](https://github.com/DrA1ex/klipper-ad5m/commit/14172b612989e19597c83cb3c92625a937eefbfb), [`c0b26da`](https://github.com/DrA1ex/klipper-ad5m/commit/c0b26daa5a54de73fe70619e1e6294149ce2b4c4).

- **E0011 (communication timeout)** — `mcu.py`: TRSYNC reports are staggered during multi-MCU homing, the reporting margin is larger, and the timeout is set at the endstop start clock. With `tune_klipper` the TRSYNC timeout is `0.05 s` instead of `0.025 s`, which gives the two MCUs more communication margin.

  Based on: [dab39c02](https://github.com/Klipper3d/klipper/commit/dab39c02), [1ea9f3aa](https://github.com/Klipper3d/klipper/commit/1ea9f3aa), [8e6e467](https://github.com/Klipper3d/klipper/commit/8e6e467). History: [`8878676`](https://github.com/DrA1ex/klipper-ad5m/commit/887867660529247a1c9addcb17518c1d2cbdb949), [`778e927`](https://github.com/DrA1ex/klipper-ad5m/commit/778e9279f2a2b100130def2f68c9e6bd2f7cf833), [`40bba59`](https://github.com/DrA1ex/klipper-ad5m/commit/40bba594667d8934520fb1f362d1604ac997531c), [`49599c5`](https://github.com/DrA1ex/klipper-ad5m/commit/49599c57831033f9f430106fc45f4791de338445).

- **E0017 (move queue)** — `toolhead.py`: with `tune_klipper` the lookahead flush time is `0.150 s` instead of the FlashForge `0.5 s`. `buffer_time_high` defaults to 1.5 s instead of 2.0 s, a value chosen by testing on the printer.

  Based on: [16fc46fe](https://github.com/Klipper3d/klipper/commit/16fc46fe) (lookahead value). History: [`f5ef7ca`](https://github.com/DrA1ex/klipper-ad5m/commit/f5ef7ca5bb430a2b5070766319a8d5455b6783e1), [`b46e060`](https://github.com/DrA1ex/klipper-ad5m/commit/b46e06015d16b57d3439f75886cedd4a67200a24).

- **UART baud rate** — `serialhdl.py` uses the configured UART baud rate when the MCU omits `SERIAL_BAUD`, so the host accounts for the actual transmission time. Firmware-provided values take precedence; CAN keeps its own frequency handling. The fallback is logged.

  Forge-X change. History: [`4944975`](https://github.com/DrA1ex/klipper-ad5m/commit/494497507f639b29aadcc7234ad9c38d568ea284).

- **MCU receive window** — When an MCU omits `RECEIVE_WINDOW`, `serialhdl.py` supplies 192 bytes for UART sessions. This enables the existing byte-based flow control alongside the pending-block limit, keeping unacknowledged traffic within the stock MCU buffer. Firmware-provided values take precedence.

  Based on: Forge-X; verified stock AD5M mainboard and eboard buffers. History: [`4375de3`](https://github.com/DrA1ex/klipper-ad5m/commit/4375de3a2530aa5a49eb15f7ddda95528e9dbf9c).

- **Serial queue timing** — The rebuilt `c_helper.so` uses a 100 ms early-send horizon instead of 250 ms. This avoids sending many small UART message blocks while the MCU move queue is saturated. Adaptive Pressure Advance remains in the same helper.

  Based on: [2e5802370c1a](https://github.com/Klipper3d/klipper/commit/2e5802370c1a). History: [`ce2ec15`](https://github.com/DrA1ex/klipper-ad5m/commit/ce2ec150b510ec4119c09e3d7fc5b1f059d8c386).

- **Reactor events** — `reactor.py` does not deliver stale events after a file descriptor was removed or reused. Each ready batch is bound to the current registrations.

  Based on: [bb88985](https://github.com/Klipper3d/klipper/commit/bb88985) and its prerequisites 136283bd, 0d5b96a6. History: [`65060d3`](https://github.com/DrA1ex/klipper-ad5m/commit/65060d3cb1f48da081d57926db18db389d3e93d3), [`655e168`](https://github.com/DrA1ex/klipper-ad5m/commit/655e168665273ca13385a9125a4b7ba99b160ab7), [`7cb0998`](https://github.com/DrA1ex/klipper-ad5m/commit/7cb099828c231e1c30de375fe5a49391daecb799), [`e14be6f`](https://github.com/DrA1ex/klipper-ad5m/commit/e14be6fbf14f4eb89f5086f40213abf1874617b1).

- **TMC drivers** — The `stepper:set_dir_inverted` event name is fixed, so phase tracking is refreshed after direction inversion. Enable and disable are serialized with a reactor mutex. The driver error checks that the stock firmware disables are active again.

  Based on: [8dd798e](https://github.com/Klipper3d/klipper/commit/8dd798e), [8ea7be5](https://github.com/Klipper3d/klipper/commit/8ea7be5). History: [`7c44b94`](https://github.com/DrA1ex/klipper-ad5m/commit/7c44b94335a9a3f3570dbbfa3392d13417bb5e99), [`fb2d4a1`](https://github.com/DrA1ex/klipper-ad5m/commit/fb2d4a175a77b5630867df3dbc0dfb909523bed5), [`7e0f882`](https://github.com/DrA1ex/klipper-ad5m/commit/7e0f8822df6d32aa95894ab8d3d7cca95e31ed5f).

- **Low-buffer log** — `toolhead.py` logs `LOW_BUFFER_FLUSH` with the timing values when the print buffer falls below `buffer_time_low`. It shows after the fact that the host fell behind.

  Forge-X change. History: [`f8982c1`](https://github.com/DrA1ex/klipper-ad5m/commit/f8982c1d7eedfd9c7519c6ba8c635fc103d981ff).

### Performance and resource usage

- **Garbage collection and configuration copies** — Startup objects are frozen after Klipper becomes ready and unfrozen on disconnect. Static configuration snapshots are immutable and reused during macro status copying; changing warnings and pending-save items remain isolated.

  Based on: [d57fe439](https://github.com/Klipper3d/klipper/commit/d57fe4395e77b0b6f5eabccf890498049fabbcfe) (freeze); Forge-X (configuration snapshots). History: [`1c21f43`](https://github.com/DrA1ex/klipper-ad5m/commit/1c21f43b9938345b70efcbb66f6ec4b27eee3f23).

- **Macro template cache** — `gcode_macro.py` caches compiled Jinja templates across Klipper restarts in `/root/.forge-x/cache/gcode_macro`. Cache keys account for template source, Python, Jinja and the loaded module; invalid or unavailable cache entries fall back to normal compilation.

  Forge-X change. History: [`94e6700`](https://github.com/DrA1ex/klipper-ad5m/commit/94e6700d61445df3511135e267e448db1c232cf2).

- **Calibration memory** — `multiprocessing` is loaded only when exporting accelerometer samples or starting a background shaper calculation. Normal startup and offline calculations avoid that import. Calibration and CSV output keep their existing process behavior.

  Forge-X change. History: [`15957dd`](https://github.com/DrA1ex/klipper-ad5m/commit/15957dd34a675daa93630afd2dd2dc85d76108a0).

- **Parameter update overhead** — Pressure-advance changes and velocity-limit updates from SD printing avoid repetitive log output; manual queries remain available. The pressure-advance FFI function is cached.

  Forge-X change. History: [`697d954`](https://github.com/DrA1ex/klipper-ad5m/commit/697d954f00e6580f9bee5fd01ba01858dd2244c6).

### Motion and print quality

- **Adaptive Pressure Advance** — `kinematics/extruder.py`, `chelper/__init__.py`, and `kin_extruder.c` allow pressure-advance values to change at an exact print time. This needs the matching prebuilt `c_helper.so`; it is not MCU firmware.

  Based on: [c84d78f3](https://github.com/Klipper3d/klipper/commit/c84d78f3). History: [`4f41d5d`](https://github.com/DrA1ex/klipper-ad5m/commit/4f41d5df9c9fc6b4105b61633224d8f4dae95ff3).

- **Input shaper** — `square_corner_velocity` from the printer configuration is used for the `max_accel` recommendation. A large result no longer hangs `SHAPER_CALIBRATE` on the multiprocessing pipe. The calculated shapers are saved as JSON so the plot is drawn without calculating them again.

  Based on: [72b301a](https://github.com/Klipper3d/klipper/commit/72b301a) (partly); the pipe fix predates [baf188bd](https://github.com/Klipper3d/klipper/commit/baf188bd). History: [`facc955`](https://github.com/DrA1ex/klipper-ad5m/commit/facc955388c194eab7fed39f1e052668c9bb9637), [`8020a09`](https://github.com/DrA1ex/klipper-ad5m/commit/8020a0945ca213388ab7a0cb58ea4457bacdb2a4), [`7efc331`](https://github.com/DrA1ex/klipper-ad5m/commit/7efc331ad69fea19ac93f5b010d41e040a7122c3), [`2413426`](https://github.com/DrA1ex/klipper-ad5m/commit/24134266700141cafd688900f110f56f7b54fa7b).

- **G-code coordinates** — `gcode_move.py` adds `RESET_GCODE_ORIGIN`, which clears temporary `G92` shifts without moving, exposes `base_position`, and logs the coordinates after homing and in `RESTORE_GCODE_STATE`.

  Forge-X change. History: [`4674b2c`](https://github.com/DrA1ex/klipper-ad5m/commit/4674b2cfa514ca3b5346b18f2b7647ca5820955a), [`b9308e2`](https://github.com/DrA1ex/klipper-ad5m/commit/b9308e2a3b44c36441e5a8507764b738e63a93bd), [`54fe6e3`](https://github.com/DrA1ex/klipper-ad5m/commit/54fe6e3c0db01608320dee66fe45e14fe6aa1b3a).

### Calibration and safety

- **Homing diagnostics** — `homing.py` and `mcu.py` log homing moves, start/trigger/halt step positions, endstop trigger times, and TRSYNC stop reasons, without logging periodic reports. The homing calculations are unchanged.

  Forge-X change. History: [`fe27357`](https://github.com/DrA1ex/klipper-ad5m/commit/fe273577936b2fd79a74ed50e87e23d6b1d5b502), [`cdfbd0c`](https://github.com/DrA1ex/klipper-ad5m/commit/cdfbd0cb321eaf8479d9ad9a90ac52c1a75e5563).

- **Probe accuracy** — `PROBE_ACCURACY` returns to the starting XY position between attempts instead of retracting only in Z. Locally owned multi-probe sessions are closed even if sampling, tolerance checks, or retracts fail.

  Based on: [a353efa](https://github.com/Klipper3d/klipper/commit/a353efa). History: [`29a9b78`](https://github.com/DrA1ex/klipper-ad5m/commit/29a9b7847d21093a487f2d4e660465fce0720fb0), [`c0b26da`](https://github.com/DrA1ex/klipper-ad5m/commit/c0b26daa5a54de73fe70619e1e6294149ce2b4c4).

- **Probe travel height** — `ProbePointsHelper` accepts per-command `HORIZONTAL_MOVE_Z`, rejects non-finite heights and resets to the configured default for subsequent probing runs.

  Forge-X change. History: [`7cb3f34`](https://github.com/DrA1ex/klipper-ad5m/commit/7cb3f34cd5db5c258eb1e09b3765695a3db8e8c6).

- **Heaters** — `heaters.py` scales the minimum PWM change with `max_power`, so heaters configured below 0.05 power start. An internal, runtime-only cold-extrusion override (no G-code command) is used by the guided extruder calibration.

  Based on: [01f089e](https://github.com/Klipper3d/klipper/commit/01f089e). History: [`cd7d5a4`](https://github.com/DrA1ex/klipper-ad5m/commit/cd7d5a42ad0dd5f575463de0206e897ad9b45820), [`a77f0e8`](https://github.com/DrA1ex/klipper-ad5m/commit/a77f0e8b0bbd25d0684c2fee3e1a4e2324e31d62).

- **Sensor threshold actions** — `temperature_sensor.py` runs G-code when a sensor reaches a configured value. Forge-X uses it for the load-cell bed collision protection; emergency shutdowns include the measured `weightValue` load.

  Forge-X change. History: [`9db50ca`](https://github.com/DrA1ex/klipper-ad5m/commit/9db50cae7ba675b65d926ce8fbe332537cb1f804), [`c0b26da`](https://github.com/DrA1ex/klipper-ad5m/commit/c0b26daa5a54de73fe70619e1e6294149ce2b4c4).

### Printing and recovery

- **Virtual SD** — `virtual_sdcard.py` counts file positions in UTF-8 bytes (non-ASCII object names, recovery positions), hides dot-files and dot-directories from the file list, has `load_file()` for Power Loss Recovery, and reads bounded slicer header/footer metadata (estimated print time and layer geometry) using line-anchored comments.

  Based on: [600e89a](https://github.com/Klipper3d/klipper/commit/600e89a). History: [`e339689`](https://github.com/DrA1ex/klipper-ad5m/commit/e339689b2c02ffca0675298e1a9c5db619e41028), [`1498658`](https://github.com/DrA1ex/klipper-ad5m/commit/1498658d709f34c6a4198377af1f03cd0d5b8d67), [`96046e8`](https://github.com/DrA1ex/klipper-ad5m/commit/96046e8894bf6d6a9df4405f351963e0dd990d1c), [`a7c87f0`](https://github.com/DrA1ex/klipper-ad5m/commit/a7c87f03d812185b1af1ebcad0a070141202385d), [`5cfe60f`](https://github.com/DrA1ex/klipper-ad5m/commit/5cfe60f5c658990cf4a1332282abe4dd9a82240f).

- **Recovery checkpoint support** — `virtual_sdcard.py` exposes the selected file modification time and provides print-start and command-boundary events for consistent recovery checkpoints.

  Forge-X change. History: [`70816a1`](https://github.com/DrA1ex/klipper-ad5m/commit/70816a1d25427823f97cc5c000f900c5ff146339).

- **G-code parser** — Extended command names are validated, the `M112` pattern is a raw string, and the registered commands with their help are exposed in the `gcode` status (used by Moonraker and Mainsail). Errors are reported once. Immediate commands (`M108`, `TONE`, `ALARM`, `BEEP`, and commands registered by plugins) run ahead of the G-code mutex. Commands from the G-code pipe are processed without "ok" replies.

  Based on: [5493c60](https://github.com/Klipper3d/klipper/commit/5493c60), [0087f04](https://github.com/Klipper3d/klipper/commit/0087f04), [6676c1d](https://github.com/Klipper3d/klipper/commit/6676c1d). History: [`684af26`](https://github.com/DrA1ex/klipper-ad5m/commit/684af26135538c98452cb99373684443f11fa6df), [`9760550`](https://github.com/DrA1ex/klipper-ad5m/commit/97605509087d451eb2d114cc23290339ea1b9a79), [`88816aa`](https://github.com/DrA1ex/klipper-ad5m/commit/88816aaacaaf79b1b447cf70b0455d73b65549bf), [`3bc98e8`](https://github.com/DrA1ex/klipper-ad5m/commit/3bc98e8ac61fce97ebc069d17a96a481145a7207), [`be2ac69`](https://github.com/DrA1ex/klipper-ad5m/commit/be2ac69771bc28bbe63a5dd6898d6ce55ed01c6e), [`20efc39`](https://github.com/DrA1ex/klipper-ad5m/commit/20efc39196c4e60c11ccd554f02663d83936e4b6), [`48513ef`](https://github.com/DrA1ex/klipper-ad5m/commit/48513efba59b53d4a061e17862602d09c4944b63).

### Additional improvements

- **Servo PWM** — `servo.py` and `mcu.py` align servo updates to software-PWM cycle boundaries, adapted to the older direct-PWM API.

  Based on: [2b4c55f](https://github.com/Klipper3d/klipper/commit/2b4c55f). History: [`54cad6c`](https://github.com/DrA1ex/klipper-ad5m/commit/54cad6c9defa8df1bd9f0dcc226142fc357ccc68).

- **Buttons** — `buttons.py` keeps button events in order when a callback blocks. `gcode_button.py` does not queue empty rendered templates.

  Based on: [92fe8f1](https://github.com/Klipper3d/klipper/commit/92fe8f1), [b8c936f](https://github.com/Klipper3d/klipper/commit/b8c936f). History: [`c4a366d`](https://github.com/DrA1ex/klipper-ad5m/commit/c4a366d265529351e6e19df133fc20a1f1997661), [`5807bf8`](https://github.com/DrA1ex/klipper-ad5m/commit/5807bf8a15bfabd467c6ccfb6def7fac01cc5ab7).

- **Shell commands** — `gcode_shell_command.py` is added (it is not in the stock firmware). Besides synchronous commands it has background, queued, streaming, and daemon modes, timeouts, and clean shutdown. Synchronous return codes are exposed in status for the timelapse start check.

  Forge-X change. History: [`8c4aea3`](https://github.com/DrA1ex/klipper-ad5m/commit/8c4aea3614fe772a921171e2217004437ceb20ee), [`c0b26da`](https://github.com/DrA1ex/klipper-ad5m/commit/c0b26daa5a54de73fe70619e1e6294149ce2b4c4).

- **Configuration, LEDs, statistics** — `configfile.py`: `log_config` option. `led.py`: `invert` option, including startup and shutdown PWM levels so an inverted chamber light stays off when its logical brightness is zero. `statistics.py`: `disabled` option, while the stats callbacks keep running.

  Forge-X change. History: [`1f6df92`](https://github.com/DrA1ex/klipper-ad5m/commit/1f6df922e612376d28b117633d58e284e815c9ac), [`298c195`](https://github.com/DrA1ex/klipper-ad5m/commit/298c1959e24951c205edbd27452d23cab42e3f31), [`0ff264c`](https://github.com/DrA1ex/klipper-ad5m/commit/0ff264c7f5249b44e786efb364ee5d5a6ebd3fd2), [`dfd1945`](https://github.com/DrA1ex/klipper-ad5m/commit/dfd19458627b5405320343abb1422adf77b3ec20).

- **Library path** — `chelper/__init__.py` finds `c_helper.so` next to the stock module, without following the symlink to the Forge-X directory.

  Forge-X change. History: [`802d965`](https://github.com/DrA1ex/klipper-ad5m/commit/802d96588e9051bb6661db61259db2b9f3c25cce).

- **Stock screen reloads** — `webhooks.py` preserves the Stock API socket and output subscription across in-process `RESTART`, `FIRMWARE_RESTART`, and `SAVE_CONFIG`. A hard process restart still closes them.

  Forge-X change. History: [`c0b26da`](https://github.com/DrA1ex/klipper-ad5m/commit/c0b26daa5a54de73fe70619e1e6294149ce2b4c4).

## Source history of the patches

The published host-side history is maintained on [DrA1ex/klipper-ad5m/main](https://github.com/DrA1ex/klipper-ad5m/tree/main). It records the upstream Klipper `v0.11.0` base, the reconstructed FlashForge stock changes, and the Forge-X patches grouped by topic.

- [Forge-X compared with stock FlashForge Klipper](https://github.com/DrA1ex/klipper-ad5m/compare/c6e78dffa3d16a25710942a379b019debbacd5af...main)
- [Stock FlashForge compared with upstream Klipper v0.11.0](https://github.com/DrA1ex/klipper-ad5m/compare/e02b725602067a2cd098a62be9a4bb10fc74a9bd...c6e78dffa3d16a25710942a379b019debbacd5af)
- [Repository description and stock-file provenance](https://github.com/DrA1ex/klipper-ad5m/blob/main/AD5M.md)

The history was reconstructed by topic from whole-file patches. Its commit order is intended for reading, not a record of the original development sequence. The four reconstructed stock files match the stock firmware's MD5 sums; stock `virtual_sdcard.py` matches upstream v0.11.0.

The exact shipped source revision and SHA-256 checksums are recorded in [klipper-ad5m-manifest.json](klipper-ad5m-manifest.json). Verify the local inventory and, optionally, the matching published Python sources from the repository root:

```bash
python tests/verify_klipper_fork.py
python tests/verify_klipper_fork.py --fork https://github.com/DrA1ex/klipper-ad5m
```

For build details, binary verification and UART receive-window evidence, see [Patch provenance and verification](../openwiki/workflows/klipper-patching.md#patch-provenance-and-verification).

## Replaced files

Forge-X overlays selected Klipper modules from `.py/klipper/patches/`. The full replacement-file inventory is in the [manifest](klipper-ad5m-manifest.json). The nonstock `gcode_shell_command.py` is added through the same mechanism.

The prebuilt host library `c_helper.so` includes the matching native Adaptive Pressure Advance implementation and serial-queue timing fix. The fork contains its C sources, not the binary; the manifest records the binary checksum separately. The Python and native pressure-advance APIs must remain compatible.

Forge-X plugins, including Feather, Power Loss Recovery, startup garbage collection, load-cell tare, mod parameters and checksum support, are separate additions under `.py/klipper/plugins/`.

## Applying and removing the patches

During initialization, stock files replaced by Forge-X are backed up as neighboring `.bak` files and the replacements are linked in their place. Uninstall removes the managed additions and restores the original files and configuration. The stock MCU firmware is not reflashed.

The boot guard and recovery mechanisms allow returning to stock or uninstalling even if Forge-X cannot start. See [Uninstall](UNINSTALL.md), [Firmware Recovery Guide](RECOVERY.md), [Dual boot and recovery menu](DUAL_BOOT.md), and [Built-in Klipper patching](../openwiki/workflows/klipper-patching.md).
