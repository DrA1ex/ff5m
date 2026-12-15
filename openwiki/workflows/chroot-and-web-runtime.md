# Chroot environment and web runtime

# Chroot environment and web runtime

Forge-X keeps the vendor root filesystem running, then mounts a second Buildroot-style root at `/data/.mod/.forge-x` and enters it with `chroot`. This is an execution boundary, not a VM or container: processes in the second root use the same kernel, devices, network stack, and host process namespace as the stock environment. The boundary supplies Forge-X’s userspace, Python/Moonraker environment, web assets, and service scripts while preserving a stock boot path.

> **Operational boundary:** the chroot has deliberately shared host mounts. A command run inside it can affect shared printer state, including `/opt/config`, `/opt/klipper`, `/data`, `/tmp`, and devices. Treat it as privileged printer administration, not an isolated sandbox.

## How the second environment is assembled

[`.shell/init-main.sh`](../../.shell/init-main.sh) initializes the normal boot path after the early guard succeeds. Its `init_buildroot` function prepares the root at `/data/.mod/.forge-x` and mounts core kernel interfaces into it:

| Chroot path | Source / purpose |
|---|---|
| `/proc`, `/sys`, `/dev`, `/run`, `/tmp` | Host mounts established by `init_chroot`; permit ordinary process/device/runtime interaction. |
| `/data` | Bind mount of the persistent data partition. |
| `/opt/config` | Bind mount of the printer configuration/mod deployment tree. |
| `/opt/klipper` | Bind mount of the stock host Klipper installation; this is why the Klipper overlay targets the stock tree. |
| `/root/printer_data` | A host-built compatibility tree bind-mounted into the chroot. It maps G-codes, logs, configuration, Moonraker database, bundled Python/scripts, and Moonraker configuration into paths expected by the web stack. |

The compatibility tree is important:

```text
/root/printer_data/gcodes    -> /data
/root/printer_data/logs      -> /data/logFiles
/root/printer_data/config    -> /opt/config
/root/printer_data/database  -> /opt/config/mod_data/database
/root/printer_data/bin       -> /opt/config/mod/.bin/exec
/root/printer_data/py        -> /opt/config/mod/.py
/root/printer_data/scripts   -> /opt/config/mod/.shell
/root/printer_data/config/moonraker.conf -> tracked moonraker.conf
```

It also links the vendored Moonraker application into the chroot Python environment and prepares `/root/www` for the UI assets. The real `/opt/klipper` bind mount means Klipper itself remains stock-side software; see [Built-in Klipper patching](klipper-patching.md) for the reversible overlay applied to it before services start.

`S99root` is the stock-side service coordinator. It skips the chroot entirely in `SKIP_MOD` modes. If the API is enabled and its database is missing or uninitialized, it starts and stops the chroot once to create the database, applies SQL migrations, restores OTA state, then starts the normal service set. Stop and restart operations call the chroot’s own `stop.sh` and wait on known PID files before starting again.

## What runs inside it

[`.root/start.sh`](../../.root/start.sh) owns the runtime sequence. It starts services in this order, subject to settings, and [`stop.sh`](../../.root/stop.sh) stops the display services, Moonraker, HTTP server, and time service in the reverse dependency direction.

| Service | Launcher | Role | Condition / notes |
|---|---|---|---|
| Interactive screen support | [`.root/S35tslib`](../../.root/S35tslib), [`.root/S80guppyscreen`](../../.root/S80guppyscreen) | Touch/input support for Feather and Guppy, plus the optional Guppy screen process. | `S35tslib` is not part of `start.sh`/`stop.sh`: `S99root` starts it through `ztouch.sh apply` before `start.sh` (by default for `FEATHER` and `GUPPY`) and stops it in `S99root stop` and `restart`. `S80guppyscreen` starts after the core services only for `GUPPY`. |
| NTP | [`.root/S45ntpd`](../../.root/S45ntpd) | BusyBox `ntpd` syncs time with `pool.ntp.org` and runs `fake-hwclock` after sync. | Always started by the runtime script. |
| Moonraker | [`.root/S65moonraker`](../../.root/S65moonraker) | Printer API, WebSocket/API bridge to Klipper, file/history/update management. | Started only in `MOONRAKER` mode; startup waits for the compatible API at `http://127.0.0.1:7125/server/info`. |
| Web server | [`.root/S70httpd`](../../.root/S70httpd) | BusyBox `httpd` serves static UI assets from `/root/www` on TCP port 80. | Skipped only when `disable_web=1`. |
| User services | `/etc/init.d/S*` inside the chroot | Extension point for user-installed runtime service scripts. | Started after the core services; stop uses reverse lexical traversal. |

The stock-side boot script selects the display/network and MCU/Klipper startup paths. Standard reloads preserve the Stock-screen connection with the [WebHooks fix](klipper-patching.md#patch-intent-is-source-local). [`.shell/restart_klipper.sh`](../../.shell/restart_klipper.sh) remains for legacy shell callers; `--hard` replaces the Klipper process.

## Available commands and tooling

The chroot is a minimal appliance environment, not a general development workstation. Repository evidence establishes these useful interfaces:

- **Shell/session environment:** `init-main.sh` bind-mounts the repository’s Oh My Zsh setup and profile into the stock root for interactive sessions. The tracked profile uses `/bin:/sbin:/usr/bin:/usr/sbin:/opt/bin:/opt/sbin`; it selects Zsh for SSH sessions. This config describes the interactive PATH, not a promise that every conventional Linux tool is installed.
- **Git:** the runtime start script explicitly sets `HOME=/root` so Git uses the chroot user’s `.gitconfig`. Forge-X version/update paths also use the repository at `/root/printer_data/config/mod/` (the bound `/opt/config/mod/`). Thus `git` is an available and intentional maintenance tool in this environment, particularly for Moonraker’s configured Forge-X updater.
- **Python:** Moonraker is executed by `/root/moonraker-env/bin/python3`. The repository’s helper Python sources are exposed at `/root/printer_data/py`, but they are not a general package installation contract.
- **BusyBox/process controls:** the tracked launchers rely on `httpd`, `ntpd`, `start-stop-daemon`, `curl`, `find`, `sed`, and standard shell utilities. Use the shipped scripts rather than assuming Debian/systemd tooling exists.
- **Forge-X controls:** run `/opt/config/mod/.root/S45ntpd`, `S65moonraker`, `S70httpd`, `S35tslib`, or `S80guppyscreen` with `start`, `stop`, or (where implemented) `restart`. The stock-side `/etc/init.d/S99root` coordinates the complete chroot environment. `zmoon.sh` sends local Moonraker requests; `restart_klipper.sh` handles shell and hard restarts.

Do not document an exhaustive binary list from these sources: the actual command set depends on the flashed Buildroot image and optional `/opt` packages. On a printer, verify a command with `command -v <name>` inside the intended environment before making operational dependencies on it.

## Moonraker, Klipper, and Fluidd topology

```text
Browser
  │ HTTP :80 (static files)
  ▼
BusyBox httpd in chroot ── serves /root/www/fluidd and /root/www/mainsail
  │                         UI configuration defaults to Moonraker port 7125
  │                         proxies /webcam/ → :8080 and /screen/ → :8081
  │
  └──────────────────────────────────────────────────────┐
                                                         ▼
Moonraker in chroot — HTTP/WebSocket API :7125 — Unix socket /tmp/uds — stock Klipper (klippy)
       │                     │
       │                     ├─ file/history/database paths under /root/printer_data
       │                     └─ machine/update scripts under /opt/config/mod/.root
       └─ does not proxy the UI files in this deployment
```

### Moonraker

The `moonraker_api` setting selects `MOONRAKER` (default), `USER_DEFINED`, or `DISABLED`. Until the next settings save, [the startup scripts](../../.shell/moonraker_api.sh) and Klipper both honor the old `disable_moonraker` flag if the new key is absent. Klipper saves `1` as `DISABLED` and `0` as `MOONRAKER`.

`DISABLED` skips API readiness, webcam synchronization and missing-database bootstrap, but preserves offline migrations for an existing database. It does not disable arbitrary user init scripts or the separately controlled static HTTP server.

[`.root/S65moonraker`](../../.root/S65moonraker) launches the vendored application using its virtual-environment Python interpreter and passes `-d /root/printer_data`. Before launch it clears `/root/printer_data/tmp`, sets `TMPDIR` there so temporary files do not consume the RAM-backed `/tmp`, and caps `MALLOC_ARENA_MAX=2` to reduce memory overhead on the constrained T113 platform. Its PID is recorded at `/run/moonraker.pid` inside the chroot.

[`moonraker.conf`](../../moonraker.conf) binds Moonraker to **all interfaces** on `0.0.0.0:7125` and connects it to Klipper at `/tmp/uds`. The socket is shared because `/tmp` is mounted into the chroot from the stock environment. Moonraker’s `simple` machine provider uses scripts under `/opt/config/mod/.root/`; file-manager exclusions protect Forge-X implementation, logs, and database from normal file browsing. The configuration includes the mutable printer-side `mod_data/user.moonraker.conf` last, allowing operator extensions without changing tracked defaults.

[`.shell/moonraker_api.sh`](../../.shell/moonraker_api.sh) selects the server, waits for readiness, runs the legacy camera migration and updates the webcam entries. Inside the chroot it uses the bundled `curl`. On the stock system, [`zmoon.sh`](../../.shell/commands/zmoon.sh) and [`timelapse_render_status.sh`](../../.shell/commands/timelapse_render_status.sh) share its firmware `curl` lookup and local API address (`127.0.0.1:7125`). These commands handle explicit restart, update recovery and render status requests independently of the automatic startup and webcam settings.

### Providing your own API server

Select `USER_DEFINED` in **Network & Services → Moonraker API**. Forge-X skips the bundled daemon and waits for `GET http://127.0.0.1:7125/server/info` after the user services start. Camera and screen updates use `GET /server/webcams/list` and `POST /server/webcams/item`. The server must use the shared Moonraker-compatible SQLite database under `/root/printer_data/database` for migrations and default webcam entries.

For example, save the following as `/data/.mod/.forge-x/etc/init.d/S90custom-api` on the host. This example assumes a foreground executable installed at `/data/my-api/server` inside the chroot; adjust the executable and command-line arguments for your server.

```sh
#!/bin/sh
DAEMON=/data/my-api/server
PID=/run/custom-api.pid

case "$1" in
    start)
        mode=$(/opt/config/mod/.shell/commands/zconf.sh /opt/config/mod_data/variables.cfg --get moonraker_api)
        [ "$mode" = USER_DEFINED ] || exit 0
        start-stop-daemon -S -b -m -p "$PID" --exec "$DAEMON" -- -d /root/printer_data
        ;;
    stop)
        if start-stop-daemon -K -t -q -p "$PID" --exec "$DAEMON"; then
            start-stop-daemon -K -q -p "$PID" --exec "$DAEMON" || exit 1
            for attempt in $(seq 1 15); do
                if ! start-stop-daemon -K -t -q -p "$PID" --exec "$DAEMON"; then
                    rm -f "$PID"
                    exit $?
                fi
                sleep 1
            done
            exit 1
        fi
        ;;
    *) exit 1 ;;
esac
```

Make the script executable with `chmod +x /data/.mod/.forge-x/etc/init.d/S90custom-api` and restart the idle printer. All user scripts run in every mode, so check the selection on start. The stop action must wait for the daemon to exit and return an error if it cannot stop it. Forge-X stops the restart or database bootstrap sequence on that error. Manage the custom server’s configuration and restarts yourself, including for timelapse changes. To switch back with this script, select `MOONRAKER` and reboot.

### Fluidd and Mainsail

Fluidd and Mainsail are **static single-page web applications** in `/root/www/fluidd` and `/root/www/mainsail`. `S70httpd` serves that parent directory on port 80. The chroot HTTP server also proxies `/webcam/` and `/screen/` to ports 8080 and 8081; `start.sh` adds missing routes without replacing existing ones. Browser JavaScript connects directly to Moonraker on port 7125 for API calls.

The tracked [`.root/config.json`](../../.root/config.json) supplies UI defaults: a Mainsail theme, Moonraker port `7125`, and Moonraker-backed instance storage. `moonraker.conf` separately registers web updaters for Fluidd and Mainsail. Startup also rewrites specific Mainsail release metadata to use the project’s configured owner/version values, so do not assume the static release metadata is upstream-default at runtime.

### Network and security implications

The HTTP server listens on port 80 and Moonraker on port 7125 (`enable_api_key: false` by default). When enabled, the camera listens on all interfaces on port 8080; the screen streamer listens on loopback port 8081. Both streams are exposed through the HTTP proxies without authentication. Keep these services on a trusted network. Review network exposure and authorization changes against [Integrations](../integrations.md), operator overrides, and the deployed configuration.

## Safe change and diagnosis path

1. **Determine the boundary first.** Is the behavior stock-side (`.shell/`, stock Klipper) or chroot-side (`.root/`, Moonraker/UI)? Shared mounts can make a path look local to both.
2. **Use the owning lifecycle script.** Change Moonraker in `S65moonraker`, static web delivery in `S70httpd`, and complete environment sequencing in `S99root`/`start.sh`; do not add a competing service manager.
3. **Preserve startup/stop symmetry.** If adding a service, define its PID/lifecycle, decide its correct position relative to Moonraker and the web UI, and ensure `stop.sh`/`S99root` can wait for it when necessary.
4. **Test setting gates and modes.** Check all `moonraker_api` modes, `disable_web`, `GUPPY`, normal stock mode, and relevant non-stock boot paths. Confirm first-run database initialization still works.
5. **Validate the full browser-to-printer path.** Confirm port 80 serves the expected UI, the UI reaches Moonraker on 7125, Moonraker reaches `/tmp/uds`, and a controlled Klipper operation succeeds. Also test clean stop/restart and reboot persistence.
6. **Protect mutable state.** Do not overwrite `/opt/config/mod_data`, the Moonraker database, or `user.moonraker.conf` merely to test source changes.

## Investigation entry points

- **Mounts and first-run lifecycle:** [`.shell/init-main.sh`](../../.shell/init-main.sh), [`.shell/common.sh`](../../.shell/common.sh), and [`.shell/S99root`](../../.shell/S99root).
- **Runtime services:** [`.root/start.sh`](../../.root/start.sh), [`.root/stop.sh`](../../.root/stop.sh), and the numbered service launchers in [`.root/`](../../.root/).
- **API/UI contract:** [`moonraker.conf`](../../moonraker.conf), [`.root/config.json`](../../.root/config.json), [`.root/S65moonraker`](../../.root/S65moonraker), and [`.root/S70httpd`](../../.root/S70httpd).
- **Klipper control:** [`.shell/restart_klipper.sh`](../../.shell/restart_klipper.sh), [`.shell/commands/zmoon.sh`](../../.shell/commands/zmoon.sh), and [Built-in Klipper patching](klipper-patching.md).
