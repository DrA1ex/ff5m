#!/bin/bash

## Mod's normal initialization and reload implementation
##
## Copyright (C) 2025-2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

source /opt/config/mod/.shell/boot/boot_mode.sh || { echo "@@ Cannot load boot/boot_mode.sh."; exit 1; }
source /opt/config/mod/.shell/common.sh || { echo "@@ Cannot load common.sh."; exit 1; }
source /opt/config/mod/.shell/klipper_overlay.sh || { echo "@@ Cannot load klipper_overlay.sh."; exit 1; }

INIT_MAIN_SPECIAL_BOOT=10
SPECIAL_BOOT_SCRIPT=/opt/config/mod/.shell/boot/init_boot_flag.sh

handle_special_boot_mode() {
    local status

    "$SPECIAL_BOOT_SCRIPT" apply
    status=$?
    if [ "$status" -eq 0 ]; then
        "$SCRIPTS/screen.sh" splash_stop
    fi

    return "$status"
}

cleanup_failed_init() {
    echo "// Cleaning up failed initialization..."

    "$SCRIPTS/screen.sh" splash_stop >/dev/null 2>&1 || true
    killall splash >/dev/null 2>&1 || true

    # S99root has not run yet, so Forge-X services have not been started.
    # Only release mounts created by init-main before handing boot to stock.
    umount -lf /root/.oh-my-zsh >/dev/null 2>&1 || true
    umount -lf "$MOD/root/printer_data" >/dev/null 2>&1 || true
    umount -lf "$MOD/opt/klipper" >/dev/null 2>&1 || true
    umount -lf "$MOD/opt/config" >/dev/null 2>&1 || true
    umount -lf "$MOD/data" >/dev/null 2>&1 || true
    umount -lf "$MOD/dev/pts" >/dev/null 2>&1 || true
    dispose_chroot >/dev/null 2>&1 || true

    rm -f "$SPLASH_CONTROL_FIFO" "$FORGE_X_SCREEN_BUSY_F" "$SCREEN_FOLLOW_UP_LOG"
}

migrate_stock_config() {
    local binaries=(/opt/PROGRAM/software/*/firmwareExe)
    if (( ${#binaries[@]} != 1 )) || [[ ! -f ${binaries[0]} ]]; then
        echo "@@ Cannot find a unique stock firmwareExe; migration skipped."
        return 0
    fi

    local binary=${binaries[0]}
    local version=${binary%/firmwareExe}
    local installed_version=""
    [[ -r /root/version ]] && IFS= read -r installed_version < /root/version

    if [[ ${version##*/} == "$installed_version" ]] &&
        grep -Fq -- '# Forge-X stock config padding BEGIN' /opt/config/printer.base.cfg &&
        grep -Fq -- '# Forge-X stock config padding END' /opt/config/printer.base.cfg; then
        return 0
    fi

    echo "// Migrate stock firmware configuration..."
    if ! /usr/bin/python3 "$PY"/stock_firmware_config.py --binary "$binary"; then
        echo "@@ Stock firmware configuration migration failed."
    fi
}

initialize() {
    local special_boot_status

    # Only explicitly checked prerequisites may abort normal boot.
    # Display, diagnostics and maintenance are best effort.

    rm -f "$VERSION_PATCH_F"
    "$SCRIPTS/screen.sh" splash_start || echo "@@ Splash initialization failed; continuing boot."
    
    echo "// Initialization started"

    echo "// Checking special boot mode..."
    if handle_special_boot_mode; then
        special_boot_status=0
    else
        special_boot_status=$?
    fi
    case "$special_boot_status" in
        0) return "$INIT_MAIN_SPECIAL_BOOT" ;;
        1) : ;;
        *) echo "@@ Special boot check failed (status $special_boot_status)."; return "$special_boot_status" ;;
    esac
    
    # If we are here: mod loading not skipped

    if ! "$SCRIPTS/boot/prepare-wired-link.sh"; then
        echo "?? Ethernet carrier preparation unavailable; stock network startup will retry."
    fi

    # Perform date fix before time was loaded
    date 2025.01.01-00:00:00 > /dev/null

    echo "// Mounting partition..."
    mount_data_partition || return 1

    # Remove staging left by a previous firmware hand-off.
    "$SCRIPTS/boot/install-image.sh" cleanup

    rotate_logs "/data/logFiles/boot.log"
    rotate_logs "/data/logFiles/ssh.log"
    rotate_logs "/data/logFiles/wifi.log"
    rotate_logs "/data/logFiles/netd.log"

    sync
    
    echo "// SWAP Initialization..."
    /opt/config/mod/.shell/boot/init_swap.sh || echo "@@ Swap initialization failed; continuing boot."

    echo "// Buildroot Initialization..."
    init_buildroot || return 1

    echo "// Update links..."

    ln -fs /opt/config/mod/.shell/S55boot /etc/init.d/ \
        || { echo "@@ Cannot install S55boot."; return 1; }
    ln -fs /opt/config/mod/.shell/S60dropbear /etc/init.d/
    ln -fs /opt/config/mod/.shell/S98camera /etc/init.d/
    ln -fs /opt/config/mod/.shell/S98screen /etc/init.d/
    ln -fs /opt/config/mod/.shell/S98zssh /etc/init.d/
    ln -fs /opt/config/mod/.shell/S99root /etc/init.d/ \
        || { echo "@@ Cannot install S99root."; return 1; }
    # rcK stops S?? services directly; remove the obsolete unused kill link.
    rm -f /etc/init.d/K99root
    
    # oh-my-zsh
    mkdir -p /root/.oh-my-zsh
    mount --bind /opt/config/mod/.zsh/.oh-my-zsh /root/.oh-my-zsh
    ln -fs /opt/config/mod/.zsh/.profile /root/
    ln -fs /opt/config/mod/.zsh/.zshrc /root/

    # Runtime
    ln -fns /opt/config/mod/.bin/runtime/14.2.0 /opt/lib/ \
        || { echo "@@ Cannot link runtime libraries."; return 1; }

    sync
    echo "// Update version..."
    
    # version
    GIT_BRANCH=$(chroot "$MOD" git --git-dir=/opt/config/mod/.git rev-parse --abbrev-ref HEAD)
    GIT_COMMIT_ID=$(chroot "$MOD" git --git-dir=/opt/config/mod/.git rev-parse --short HEAD)
    FIRMWARE_VERSION=$(cat "$FIRMWARE_VERSION_F")
    MOD_VERSION=$(cat "$VERSION_F")
    PATCH_VERSION="$GIT_COMMIT_ID"

    rm -f "$VERSION_PATCH_F"
    if [ -f /opt/config/mod/patch.txt ] || [ "$GIT_BRANCH" != "main" ]; then
        echo "$GIT_COMMIT_ID" > "$VERSION_PATCH_F"
    fi
    
    chroot "$MOD" /opt/config/mod/.root/version.sh "$FIRMWARE_VERSION" "$MOD_VERSION" "$PATCH_VERSION"
    sync

    # Add the mod version to the already running splash without restarting it.
    "$SCRIPTS/screen.sh" splash_version "$MOD_VERSION"

    # Check core version and ota version compatibility
    if ! MSG=$("$CMDS"/zversion.sh test); then
        echo "@@ Current version is not compatible with flashed core version."
        echo "@@ Flash firmware via USB."
        echo "@@ $MSG"

        echo "// It's safe to power off the printer now."
        echo "// Boot will continue in 30 seconds..."

        "$PY"/tone.py 440:70 140 349:70 140 262:140

        sleep 30
    fi

    echo "// Apply klipper patches..."
    if ! apply_klipper_patches; then
        echo "@@ Failed to apply klipper patches; continuing boot."
    fi

    echo "// Restore config..."
    fix_config || return 1

    # Stock config migration is optional.
    if ! migrate_stock_config; then
        echo "@@ Stock firmware migration checks failed; continuing initialization."
    fi

    echo "// Apply database migrations..."
    
    # database
    if [ -f "/opt/config/mod_data/database/moonraker-sql.db" ]; then
        /opt/config/mod/.shell/migrate_db.sh || echo "@@ Database migration failed; continuing boot."
        sync
    fi

    echo "// Finishing initialization..."
    
    /opt/config/mod/.shell/motd.sh > /etc/motd
    /opt/config/mod/.shell/commands/zshaper.sh --clear

    ln -fns /opt/config/mod_data/log /data/logFiles/mod
    
    # (?) Restrict public unauthorized access to printer's camera (only SerialNnumber is needed)
    grep -q qvs.qiniuapi.com /etc/hosts || sed -i '2 i\127.0.0.1 qvs.qiniuapi.com' /etc/hosts
    sync

    # Optional: block stock cloud/telemetry endpoints introduced by stock fw 5.0.x/5.1.x
    # (Flash Studio / MQTT). Opt-in via the `block_cloud` mod parameter (default 0/off) —
    # some users still rely on FlashForge cloud, video streaming and model sharing, so this
    # is not applied unconditionally. Blocking is done purely at name-resolution level
    # (/etc/hosts), the same layer as a Pi-hole setup; it does not touch routing/firewall and
    # has no effect on DHCP / network init.
    # When enabled it kills the MQTT bootstrap (broker config is fetched from api.fdmcloud),
    # VoxelShare model sharing, stock OTA auto-update, and the NetEase IM (Yunxin) cloud layer
    # — the new "Flash Studio" backbone shipped as libnim.so / libnim_chatroom.so
    # (library/nim.tar). These NetEase / 127.net / 126.net hosts are SDK-internal defaults
    # reached when the stock app inits IM.
    # NOTE: model uploads also use AlibabaCloud OSS via dynamic signed URLs that cannot be
    # blocked here — block those at the router/firewall if full air-gap is required. The stock app
    # also probes www.baidu.com as a connectivity check; it is intentionally NOT blocked
    # so the app does not misjudge "no internet". Adding it here would not leak data either way.
    # Host list confirmed by string-analysis of stock 5.0.x / 5.1.x firmwareExe and nim.tar libs.
    # Stock 5.1.4 reshuffled the FlashForge cloud hosts: OTA moved from update.flashforge.com to
    # update.voxelshare.com, and the qvs/qiniu video hosts were replaced by liveplay/livepush.
    # The old hosts are kept below for back-compat with 5.0.x–5.1.2 (harmless no-ops on 5.1.4).
    # The toggle is symmetric: the host list is processed on every init, adding marked entries
    # when block_cloud=1 and removing only entries previously added by us when it is not.
    # This way turning block_cloud back off actually lifts the block (next init), without
    # touching matching entries that may have been added manually by the user.

    MARK="# block_cloud"

    if ! BLOCK_CLOUD=$("$CMDS"/zconf.sh "$VAR_PATH" --get "block_cloud" "0"); then
        echo "@@ Cannot read cloud blocking configuration; keeping existing rules."
    elif [ "$BLOCK_CLOUD" = "1" ]; then
        for host in \
            api.fdmcloud.flashforge.com \
            fdmcloud.flashforge.com \
            api.voxelshare.com \
            voxelshare.com \
            update.voxelshare.com \
            update.flashforge.com \
            cloud.flashforge.com \
            liveplay.flashforge.com \
            livepush.flashforge.com \
            cloud.sz3dp.com \
            hz.sz3dp.com \
            update.sz3dp.com \
            update.cn.sz3dp.com \
            qvs-live.qnvideo.flashforge.com \
            qvs-publish.qnvideo.flashforge.com \
            polar3d.com \
            printer2.polar3d.com \
            app.netease.im \
            apptest.netease.im \
            lbs.netease.im \
            link.netease.im \
            nos.netease.com \
            nos.netease.im \
            nosdn.127.net \
            nosup-hz1.127.net \
            wanproxy.127.net \
            statistic.live.126.net; do
    
            # Field comparison handles any number of spaces/tabs and treats the
            # hostname as a literal string, so dots have no special meaning.
            awk -v host="$host" '
                $1 == "127.0.0.1" && $2 == host { found = 1 }
                END { exit !found }
            ' /etc/hosts || printf '127.0.0.1 %s %s\n' "$host" "$MARK" >> /etc/hosts
        done
        sync
    else
        # Remove only entries previously added by this block. If there are none,
        # leave /etc/hosts untouched to avoid an unnecessary flash write.
        if grep -Fq "$MARK" /etc/hosts; then
            sed -i "\|${MARK}$|d" /etc/hosts
            sync
        fi
    fi

    echo "// Initialization step done!"
    return 0
}

init_buildroot() {
    init_chroot || return 1

    mkdir -p "$MOD"/dev/pts "$MOD"/data "$MOD"/opt/config "$MOD"/opt/klipper "$MOD"/root/printer_data \
        || { echo "@@ Cannot create chroot mount points."; return 1; }

    mount --bind /data "$MOD"/data || { echo "@@ Cannot bind /data into chroot."; return 1; }
    mount --bind /opt/config "$MOD"/opt/config || { echo "@@ Cannot bind config into chroot."; return 1; }
    mount --bind /opt/klipper "$MOD"/opt/klipper || { echo "@@ Cannot bind Klipper into chroot."; return 1; }

    mkdir -p /root/printer_data/{certs,comms,misc,tmp} \
        || { echo "@@ Cannot create printer data directories."; return 1; }
    
    # Init /root/printer_data
    ln -fns /data /root/printer_data/gcodes \
        || { echo "@@ Cannot prepare G-code directory."; return 1; }
    ln -fns /data/logFiles /root/printer_data/logs \
        || { echo "@@ Cannot prepare service log directory."; return 1; }
    ln -fns /opt/config/ /root/printer_data/config \
        || { echo "@@ Cannot prepare printer config directory."; return 1; }
    ln -fns /opt/config/mod_data/database /root/printer_data/database \
        || { echo "@@ Cannot prepare Moonraker database directory."; return 1; }
    ln -fns /opt/config/mod/.bin/exec /root/printer_data/bin \
        || { echo "@@ Cannot prepare printer binaries."; return 1; }
    ln -fns /opt/config/mod/.py /root/printer_data/py \
        || { echo "@@ Cannot prepare Python modules."; return 1; }
    ln -fns /opt/config/mod/.shell /root/printer_data/scripts \
        || { echo "@@ Cannot prepare printer scripts."; return 1; }
    
    ln -fns /opt/config/mod/moonraker.conf /root/printer_data/config/moonraker.conf \
        || { echo "@@ Cannot prepare Moonraker config."; return 1; }
    ln -fns /opt/config/mod/.root/moonraker.asvc /root/printer_data/moonraker.asvc \
        || { echo "@@ Cannot prepare Moonraker service list."; return 1; }

    sync
    
    mount --bind /root/printer_data "$MOD"/root/printer_data \
        || { echo "@@ Cannot prepare printer data mount."; return 1; }

    echo "// Finishing buildroot initialization..."

    # hwclock
    ln -fs /opt/config/mod/.root/fake-hwclock "$MOD"/usr/sbin/

    # load datetime
    echo "// Loading last saved time..."
    chroot "$MOD" fake-hwclock load
    
    # moon
    ln -fns /opt/config/mod/.root/moonraker "$MOD"/root/moonraker-env/moonraker \
        || { echo "@@ Cannot prepare Moonraker runtime."; return 1; }

    # web
    mkdir -p "$MOD"/root/www
    [ -d "$MOD"/root/fluidd ] && mv "$MOD"/root/fluidd "$MOD"/root/www/
    [ -d "$MOD"/root/mainsail ] && mv "$MOD"/root/mainsail "$MOD"/root/www/

    ln -fs /opt/config/mod/.root/config.json "$MOD"/root/www/
    
    "$CMDS"/zhttp.sh apply
    sync
    return 0
}

extract_move_section() {
    local section="$1" source="$2"
    awk -v target="$section" '
        {
            line = $0
            gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
            if (line ~ /^\[[^]]+\]$/) selected = (line == target)
            else if (selected && line ~ /^[[:alnum:]_]+[[:space:]]*[:=][[:space:]]*.+$/) print line
        }
    ' "$source"
}

prepare_init_move() {
    local actual="$1" data="$2" missing section values

    # The usual path reads each rules/config file once and creates no files.
    if ! missing=$(awk '
        FILENAME == ARGV[1] {
            section = $0
            gsub(/^[[:space:]]+|[[:space:]]+$/, "", section)
            if (section ~ /^\[[^]]+\]$/) present[section] = 1
            next
        }
        {
            section = $0
            sub(/#.*/, "", section)
            gsub(/^[[:space:]]+|[[:space:]]+$/, "", section)
            if (section == "") next
            if (section !~ /^\[[[:alnum:]_]+([[:space:]]+[[:alnum:]_]+)?\]$/) {
                print "@@ Invalid init.move.cfg section: " section > "/dev/stderr"
                next
            }
            if (!(section in present)) print section
        }
    ' /opt/config/printer.cfg /opt/config/mod/.cfg/init.move.cfg); then
        echo "@@ Cannot inspect config sections for migration; continuing initialization."
        return 1
    fi
    [ -n "$missing" ] || return 1

    : > "$actual"
    : > "$data"
    while IFS= read -r section; do
        values=$(extract_move_section "$section" /opt/config/printer.base.cfg) || values=""
        if [ -z "$values" ]; then
            values=$(extract_move_section "$section" /opt/config/mod/.cfg/data.init.move.cfg) || values=""
        fi
        if [ -z "$values" ]; then
            echo "@@ No migration source for $section; skipping it."
            continue
        fi

        printf '%s\n' "$section" >> "$actual"
        printf '%s\n%s\n' "$section" "$values" >> "$data"
    done <<< "$missing"

    [ -s "$actual" ]
}

fix_config() {
    local actual_move_cfg=/tmp/init.move.actual.cfg
    local move_data_cfg=/tmp/init.move.data.cfg
    local move_ready=0
    BATCH_FILE=/tmp/cfg_backup_batch.json

    if prepare_init_move "$actual_move_cfg" "$move_data_cfg"; then
        move_ready=1
    fi

    # Create the batch file
    echo "[" > "$BATCH_FILE" || { echo "@@ Cannot create config restore batch."; return 1; }

    # 2. Move missing sections from printer.base.cfg or defaults to printer.cfg
    if [ "$move_ready" -eq 1 ]; then
        echo "
    {
        \"mode\": \"restore\",
        \"config\": \"/opt/config/printer.cfg\",
        \"data\": \"$move_data_cfg\",
        \"params\": \"$actual_move_cfg\",
        \"avoid_writes\": true
    }," >> "$BATCH_FILE" || { echo "@@ Cannot write config restore batch."; return 1; }
    fi

    # 3. Initialize display configuration
    local screen
    screen="$("$SCRIPTS"/commands/zdisplay.sh test)" || { echo "@@ Cannot read display configuration."; return 1; }
    if [ "$screen" == "STOCK" ]; then
        # Stock screen enabled
        echo "
        {
            \"mode\": \"restore\",
            \"config\": \"/opt/config/printer.cfg\",
            \"params\": \"/opt/config/mod/.cfg/init.display.stock.cfg\",
            \"no_data\": true,
            \"avoid_writes\": true
        }," >> "$BATCH_FILE" || { echo "@@ Cannot write config restore batch."; return 1; }
    elif [ "$screen" == "FEATHER" ]; then
        # Feather screen enabled
        echo "
        {
            \"mode\": \"restore\",
            \"config\": \"/opt/config/printer.cfg\",
            \"params\": \"/opt/config/mod/.cfg/init.display.feather.cfg\",
            \"no_data\": true,
            \"avoid_writes\": true
        }," >> "$BATCH_FILE" || { echo "@@ Cannot write config restore batch."; return 1; }
    elif [ "$screen" == "HEADLESS" ]; then
        # Headless mode enabled
        echo "
        {
            \"mode\": \"restore\",
            \"config\": \"/opt/config/printer.cfg\",
            \"params\": \"/opt/config/mod/.cfg/init.display.headless.cfg\",
            \"no_data\": true,
            \"avoid_writes\": true
        }," >> "$BATCH_FILE" || { echo "@@ Cannot write config restore batch."; return 1; }
    elif [ "$screen" == "GUPPY" ]; then
        # Guppy mode enabled
        echo "
        {
            \"mode\": \"restore\",
            \"config\": \"/opt/config/printer.cfg\",
            \"params\": \"/opt/config/mod/.cfg/init.display.guppy.cfg\",
            \"no_data\": true,
            \"avoid_writes\": true
        }," >> "$BATCH_FILE" || { echo "@@ Cannot write config restore batch."; return 1; }
    else
        echo "@@ Invalid display parameter: $screen"
        return 1
    fi

    # 4. Init printer.cfg configuration
    echo "
    {
        \"mode\": \"restore\",
        \"config\": \"/opt/config/printer.cfg\",
        \"params\": \"/opt/config/mod/.cfg/init.cfg\",
        \"data\": \"/opt/config/mod/.cfg/data.init.cfg\",
        \"avoid_writes\": true
    }," >> "$BATCH_FILE" || { echo "@@ Cannot write config restore batch."; return 1; }

    # 5. Init printer.base.cfg configuration
    echo "
    {
        \"mode\": \"restore\",
        \"config\": \"/opt/config/printer.base.cfg\",
        \"params\": \"/opt/config/mod/.cfg/init.base.cfg\",
        \"data\": \"/opt/config/mod/.cfg/data.init.base.cfg\",
        \"avoid_writes\": true
    }," >> "$BATCH_FILE" || { echo "@@ Cannot write config restore batch."; return 1; }

    # 6. Apply tunning parameters
    TUNING_ENABLED=$("$CMDS"/zconf.sh "$VAR_PATH" --get "tune_config" "0") || { echo "@@ Cannot read tuning configuration."; return 1; }
    if [ "$TUNING_ENABLED" -eq 1 ]; then
        echo "
        {
            \"mode\": \"restore\",
            \"config\": \"/opt/config/printer.cfg\",
            \"params\": \"/opt/config/mod/.cfg/tuning.cfg\",
            \"no_data\": true,
            \"avoid_writes\": true
        }," >> "$BATCH_FILE" || { echo "@@ Cannot write config restore batch."; return 1; }
    else
         echo "
        {
            \"mode\": \"restore\",
            \"config\": \"/opt/config/printer.cfg\",
            \"params\": \"/opt/config/mod/.cfg/tuning.off.cfg\",
            \"no_data\": true,
            \"avoid_writes\": true
        }," >> "$BATCH_FILE" || { echo "@@ Cannot write config restore batch."; return 1; }
    fi

    # An optional plugin include must not prevent the other config repairs.
    if mkdir -p /opt/config/mod_data &&
        { [ -f "$KLIPPER_USER_CONFIG" ] || : > "$KLIPPER_USER_CONFIG"; } &&
        { [ -f /opt/config/mod_data/user.cfg ] || touch /opt/config/mod_data/user.cfg; }; then
        echo '
        {
            "mode": "restore",
            "config": "/opt/config/mod_data/user.cfg",
            "params": "/opt/config/mod/.cfg/init.plugins.cfg",
            "no_data": true,
            "avoid_writes": true
        },' >> "$BATCH_FILE" || { echo "@@ Cannot write config restore batch."; return 1; }
    else
        echo "@@ Cannot prepare user plugin config; skipping its include."
    fi

    # Finalize the batch file (remove last comma and close array)
    sed -i '$s/,$//' "$BATCH_FILE" || { echo "@@ Cannot finalize config restore batch."; return 1; }
    echo "]" >> "$BATCH_FILE" || { echo "@@ Cannot write config restore batch."; return 1; }

    # Run the batch file
    chroot "$MOD" /bin/python3 "$PY"/cfg_backup.py --batch "$BATCH_FILE" \
        || { echo "@@ Cannot restore printer configuration."; return 1; }
    sync

    # Clean up the temporary files
    rm -f "$BATCH_FILE" "$actual_move_cfg" "$move_data_cfg"

    restore_legacy_config
    return 0
}

restore_legacy_config() {
    [ -f /opt/config/printer.base.cfg.bak ] || return 0
    # Blank/comment-only rules have nothing to restore. Real or malformed
    # rules still go through the original parser and optional failure path.
    grep -q '^[[:space:]]*[^[:space:]#]' /opt/config/mod_data/backup.params.cfg || return 0

    chroot "$MOD" /bin/python3 "$PY"/cfg_backup.py \
        --mode restore \
        --avoid_writes \
        --config /opt/config/printer.base.cfg \
        --params /opt/config/mod_data/backup.params.cfg \
        --data /opt/config/printer.base.cfg.bak \
        || echo "@@ Legacy config restore failed; continuing boot."
    sync
}

rotate_logs() {
    path="$1"

    echo "// Rotating logs: $path"
    mv -f "$path.4" "$path.5" &> /dev/null
    mv -f "$path.3" "$path.4" &> /dev/null
    mv -f "$path.2" "$path.3" &> /dev/null
    mv -f "$path.1" "$path.2" &> /dev/null
    mv -f "$path" "$path.1" &> /dev/null

    echo "// Created" | logged "$path" --no-print
}

init_main() {
    case "$1" in
        start)
            mkdir -p /opt/config/mod_data/log/

            rotate_logs "/opt/config/mod_data/log/init.log"
            rotate_logs "/opt/config/mod_data/log/skip.log"
            sync

            # Keep draining the boot output even if the screen logger fails.
            initialize 2>&1 | {
                logged "/opt/config/mod_data/log/init.log" --send-to-screen || {
                    echo "@@ Screen logger failed; continuing boot." >&2
                    tee -a /opt/config/mod_data/log/init.log
                }
                cat
            }
            return "${PIPESTATUS[0]}"
        ;;

        reload)
            {
                echo "// Apply klipper patches..."
                if ! apply_klipper_patches; then
                    echo "@@ Failed to apply klipper patches."
                    exit 1
                fi

                echo "// Update configs..."
                fix_config || exit 1

                echo "// Configuration updated"
                echo "// Restart klipper process to apply changes"
            }  2>&1 | logged --no-log --send-to-screen --screen-no-followup
            return "${PIPESTATUS[0]}"
        ;;

        cleanup)
            cleanup_failed_init
        ;;

        log)
            cat /opt/config/mod_data/log/init.log
        ;;

        *)
            echo "Usage: $0 (start|reload|cleanup|log)"
            return 1
        ;;
    esac
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    init_main "$@"
    status=$?
    if [ "$1" = "start" ] && [ "$status" -eq 0 ]; then
        if ! forge_x_publish_mod_ready; then
            echo "@@ Cannot publish Forge-X boot readiness."
            status=1
        else
            sync
        fi
    fi
    exit "$status"
fi
