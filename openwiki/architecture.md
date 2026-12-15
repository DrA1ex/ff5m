# Architecture overview

Forge-X adapts the stock Flashforge appliance instead of replacing it with a conventional Linux installation. A stock-side boot layer prepares a persistent Buildroot chroot and then starts Klipper-adjacent services from that isolated runtime. This layout preserves a stock fallback while adding Moonraker, web clients, patches, and printer-specific macros.

## Runtime layers

```text
Vendor init
  ├─ .shell/S00init       resolve durable boot/recovery flags; publish init readiness
  │    └─ init-main.sh    prepare data, swap, chroot, links, patches, config, DB
  ├─ boot/boot_mode.sh    derive and publish the boot-local mod/stock mode
  ├─ .shell/S55boot       select display path; start netd when non-Stock; MCU + Klipper
  └─ .shell/S99root       initialize database if needed; start/stop chroot services
       └─ .root/start.sh  NTP, Moonraker, HTTP, optional Guppy, user init scripts
```

### Stock-side boot boundary

[`S00init`](../.shell/S00init) is a small installed boot guard. Its only service operation is the early `start` path. It resolves persistent recovery, skip-window, and boot-failure flags before sourcing or invoking optional mod code. `/tmp` mode flags describe only the current boot and are cleared by the stock tmpfs lifecycle on reboot. The guard arms `BOOT_FAILURE` before removing `BOOT_SKIP`, invokes [`.shell/init-main.sh`](../.shell/init-main.sh), and accepts success only when that child has published the `/tmp` initialization-ready flag at the end of its normal path. Late mod services fail closed when readiness is absent. The guard is copied atomically into `/etc/init.d/S00init` after syntax validation, so routine repository updates do not replace the last working installed guard before the new normal initializer has run successfully. An existing symlink installation is migrated through this same operation after its first successful normal boot; the OTA service restart deliberately leaves `S00init` untouched. Runtime reloads call `init-main.sh` directly and never use the installed guard as a service facade.

[`.shell/boot/boot_mode.sh`](../.shell/boot/boot_mode.sh) is the single boot-local flag interface for the remaining shell code. It derives `mod`, `stock`, `stock-soft`, `stock-hard`, or `incomplete` with a fixed restrictive-first priority and publishes mutually exclusive stock flags. Service-specific policy remains visible in each init script. `S00init` deliberately keeps its minimal literal paths and hard-fallback operation instead of sourcing this mutable helper across the early trust boundary.

[`S55boot`](../.shell/S55boot) owns the stock hand-off as well as the normal display boot. Every stock mode gives restoration of the stock display configuration 15 seconds before terminating its process group, cleaning up its chroot mounts, and continuing vendor boot. The attempt is recorded directly in `skip.log`; optional framebuffer reporting runs separately. `Stock Only` (`stock-hard`) remains restrictive, so Forge-X networking, Dropbear, and all other mod services stay disabled while vendor init continues.

`init-main.sh` owns normal initialization and reload mechanics: mounting `/data`, rotating logs, initializing swap, preparing the Buildroot environment, creating vendor-init symlinks, recording version metadata, applying Klipper patches, repairing configuration, and migrating an existing Moonraker database. It also applies optional `block_cloud` handling. When enabled it adds *marked* `/etc/hosts` entries and removes only entries it previously added when disabled. It is intentionally opt-in because it breaks stock cloud-dependent features; it is not a firewall.

[`.shell/boot/boot.sh`](../.shell/boot/boot.sh) selects the active display path and starts the long-lived netd daemon for non-Stock modes. It uses `--adopt-existing` when the mod target already exists; an older installation without `network.conf` starts once in normal fresh mode so cold bootstrap remains reachable. Feather continues immediately; Guppy/headless use the thin `netd-cli wait --timeout 180` and retain the Stock fallback when that three-minute boot wait expires. Stock starts no mod networking. Wi-Fi driver loading, DHCP, continuous reconnection, adoption and network state belong to `netd`; shell contains no second networking control path. Early system init may already have networking online before `S55boot`. The adoption flag preserves it only when the live transport and exact Wi-Fi SSID match the existing mod target, then removes the other transport without migrating configuration. A mismatch falls back to full cleanup and a fresh saved-target startup. The separate `--migrate-existing` mode is reserved for live Stock → Feather migration. `netd` periodically reconciles observed WPA/interface/IP/process state, while events trigger the same observation sooner and retain decisive one-shot WPA failures such as authentication errors. See [Screen modes and Feather](workflows/screens-and-feather.md) for configuration selection, first-party Feather rendering, and mode-specific workflow consequences.

[`.shell/S99root`](../.shell/S99root) is the service coordinator. On first use it starts/stops the chroot to create the Moonraker database, applies migrations, restores OTA state, then starts normal services. It bypasses this entirely when a skip flag is active.

## Chroot services and public surfaces

[`.root/start.sh`](../.root/start.sh) starts NTP, the built-in Moonraker only when `moonraker_api=MOONRAKER`, the HTTP server unless `disable_web=1`, Guppy dependencies when selected, and user init scripts. The chroot shares kernel resources and deliberate bind mounts with the stock root; Moonraker uses the shared `/tmp/uds` socket to reach stock Klipper, while BusyBox `httpd` serves Fluidd/Mainsail static assets and browsers call Moonraker directly. See [Chroot environment and web runtime](workflows/chroot-and-web-runtime.md) for mounts, service ownership, tooling, controls, and network boundaries.

[`moonraker.conf`](../moonraker.conf) binds Moonraker to `0.0.0.0:7125` and connects it to Klipper through `/tmp/uds`. The repository serves Fluidd and Mainsail through the HTTP runtime. The tracked Moonraker config disables API-key authentication and includes mutable operator overrides from `mod_data/user.moonraker.conf`; network exposure is therefore a deliberate high-trust boundary.

Recent low-memory work is architectural rather than cosmetic: `.root` service wrappers cap glibc allocator arenas, and [`.shell/boot/init_swap.sh`](../.shell/boot/init_swap.sh) provides ZRAM alongside eMMC/USB swap modes.

## Configuration and persistence

| Concern | Tracked source | On-device mutable state |
|---|---|---|
| Setting schema/defaults | [`mod_params.json`](../mod_params.json) | `/opt/config/mod_data/variables.cfg` |
| Display-specific Klipper entry points | [`config/`](../config/) and [`.cfg/`](../.cfg/) | selected runtime config |
| Shared motion/safety macros | [`macros/base.cfg`](../macros/base.cfg) | macro variables/config backups |
| Moonraker behavior | [`moonraker.conf`](../moonraker.conf) | `mod_data/user.moonraker.conf`, database, logs |
| UI provisioning | [`sql/`](../sql/) | Moonraker SQLite database/checkpoint |

`[mod_params]` in [`macros/base.cfg`](../macros/base.cfg) writes persistent values to `variables.cfg`, validates them against `mod_params.json`, and invokes the parameter-change hook. The hook in [`.shell/commands/zchanges.sh`](../.shell/commands/zchanges.sh) owns immediate effects such as display switching, swap initialization, camera/tunnel lifecycle, restart/reboot behavior, tuning, and recovery-state reset. Keep schema, macro use, hook behavior, and documentation aligned.

## Klipper overlay and migrations

[`.py/klipper/`](../.py/klipper/) is a patch/plugin overlay, not a complete local Klipper checkout. During normal initialization `init-main.sh` symlinks plugins into the stock `extras/` directory and replaces selected stock modules with symlinked overlay files while retaining `.bak` originals. The patched `mcu.py` and `toolhead.py` select `tune_klipper` values at Klipper startup without modifying those links. Uninstall reverses the links and restores the backups. See [Built-in Klipper patching](workflows/klipper-patching.md) for the lifecycle, ownership rules, and change procedure. [User packages](workflows/user-klipper-plugins.md) are layered afterwards from `mod_data/plugins/`; their configs are batched into `plugins.cfg`. Stock boot preparation clears that aggregate while retaining user tuning and Python links.

[`.shell/migrate_db.sh`](../.shell/migrate_db.sh) applies lexically ordered SQL migrations from [`sql/`](../sql/) to Moonraker’s SQLite state and advances its checkpoint only after success. Changes must cover a new install, normal upgrade, and failed/retried migration.

## Change checklist

1. Trace normal boot **and** requested/failure skip paths.
2. Test stock plus every affected alternative display mode; non-stock startup depends on networking.
3. Preserve ordering: swap/chroot setup, patch/config repair, database migration, then services.
4. Do not assume `/opt/config/mod_data` is versioned source; do not document or inspect private user material.
5. Before release, exercise reboot, fallback, service restart, and recovery/uninstall on supported hardware/firmware.
