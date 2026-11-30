# Power Loss Recovery

Forge-X includes its own **Power Loss Recovery** system (Resurrection), allowing interrupted prints to be resumed after a power outage, unexpected reboot, Klipper crash, or MCU shutdown.

Available with Feather, Guppy, and Headless. The Stock screen uses the original Flashforge recovery system.

> [!IMPORTANT]
> Power Loss Recovery is intended to salvage long prints that would otherwise be lost. Expect possible artifacts, dimensional errors, or weaker layer adhesion at the recovery point.
>
> For important or mechanically loaded parts, reprinting may be preferable. A UPS is a more reliable solution.

## Quick start

Power Loss Recovery is **enabled by default** in new Forge-X 1.4.2 configurations. If you upgraded from an older version and had not enabled it, check the setting: updates preserve its previous value.

**Feather:** MOD PARAMETERS → PAUSE, END & RECOVERY

Alternatively, enable or disable it from the Klipper console:

```gcode
SET_MOD PARAM=power_loss_recovery VALUE=1
```

Use `VALUE=0` to disable it.

Changing this setting clears the saved recovery state and restarts Klipper.

<a id="validation-before-forge-x-moves-the-printer"></a>

## Recovering a print

When a recoverable print is detected after startup, Forge-X offers a recovery dialog in supported interfaces.

- **Restore** — resume the interrupted print.
- **Cleanup** — abandon the interrupted print and discard its saved state.

The equivalent console commands are `RESURRECT` and `RESURRECT_ABORT`.

Before accepting recovery:

1. Check that the model is still firmly attached to the build plate.
2. Check that the model and build plate have not shifted.
3. Inspect the nozzle and ensure that nothing obstructs printer movement.

Keep the original G-code file unchanged until recovery is complete.

<a id="recovery-sequence"></a>

Forge-X validates the saved state, restores the bed mesh and temperatures, homes the printer if necessary, returns to the saved position, and resumes printing.

The bed is heated before the nozzle to improve adhesion and reduce the risk of damaging the print during recovery.

> [!CAUTION]
> Always monitor recovery and be ready to stop the printer immediately. If the model has moved, lifted, or detached, do not attempt to restore the print.
>
> Cleanup can also heat and home the printer. Make sure the model and any loose material cannot obstruct these movements before starting it.

<a id="best-option-when-you-know-power-will-be-removed"></a>

## Planned shutdown

If you know that power will be removed, use the following procedure:

1. **PAUSE** the print.
2. Wait until the printer has completely stopped and the toolhead has finished parking.
3. Power off the printer.
4. Restore the print after powering it on again.

Forge-X saves the print position before parking and freezes position updates while paused. This prevents the parked toolhead position from overwriting the actual print position.

This method is considerably more predictable than cutting power during printing because the queued print movements have been completed before shutdown.

However, homing repeatability, thermal contraction, and loss of bed adhesion can still affect recovery accuracy.

<a id="why-an-unexpected-outage-cannot-be-restored-with-perfect-precision"></a>

## Recovery accuracy and limitations

Perfect recovery after an unexpected power loss is not guaranteed for two reasons:

<a id="checkpoints-are-periodic"></a>
<a id="klipper-queues-motion-ahead-of-the-physical-printer"></a>

- **Checkpoint interval:** the print state is saved every 3 seconds by default. Some movements may have occurred since the last checkpoint.
- **Klipper motion queue:** Klipper processes and queues movements ahead of their physical execution. The last saved position may therefore differ from the actual position when power is lost.

Recovery may replay or skip a small portion of the print, resulting in a visible seam, blob, gap, or weaker layer bonding.

<a id="what-forge-x-saves"></a>

Forge-X restores the saved print settings, including temperatures, bed mesh, motion and extrusion settings, fans, Pressure Advance, and excluded objects.

<a id="adhesion-matters-after-a-power-loss"></a>

### Adhesion after power loss

As the bed cools, the build plate and model contract. PEI surfaces may release the model completely, even if it appears to remain in place.

- Keep the build plate clean and use appropriate printing temperatures.
- Use an adhesion aid when appropriate for your material and build surface.
- Do not touch the model or remove or flex the build plate after an outage.
- Inspect the entire base of the model before recovery.

Reheating the bed may help stabilize adhesion, but it cannot reliably restore a model that has already detached or shifted.

## Advanced configuration

The checkpoint interval can be changed in `mod_data/user.cfg`:

```ini
[resurrection]
dump_time: 3.0
```

The default is 3 seconds; the minimum is 1 second.

A shorter interval increases the checkpoint write frequency but does not eliminate recovery inaccuracies caused by Klipper's motion queue.

If recovery fails, Forge-X reports the error and attempts to safely stop the recovery operation. Do not retry until you understand the cause.

## UPS recommendation

A UPS (Uninterruptible Power Supply) is the preferred solution for reliable long prints.

Both the AD5M and AD5M Pro have a rated power supply of **350 W** (see [AD5M specifications](https://www.flashforge.com/products/adventurer-5m-3d-printer)).

When choosing a UPS:

- Check its output power in **watts**, not just VA.
- Choose sufficient output power to cover 350 W with reasonable margin.
- For brief outages, a modest battery capacity may be sufficient.
- Actual battery runtime depends on heater activity and power consumption.

For longer outages, use a UPS with sufficient battery capacity or follow the [planned shutdown procedure](#planned-shutdown) above.

## Related documentation

- [Printing](PRINTING.md)
- [Configuration](CONFIGURATION.md)
- [Firmware Recovery Guide](RECOVERY.md)
- [Resurrection implementation notes](../openwiki/workflows/klipper-extensions.md#resurrection-optional-power-loss-recovery)
