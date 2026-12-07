#!/bin/bash

## Mod's common variables and functions
##
## Copyright (C) 2025-2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license


MOD=/data/.mod/.forge-x
SCRIPTS=/opt/config/mod/.shell
PY=/opt/config/mod/.py
CMDS=$SCRIPTS/commands
BINS=/opt/config/mod/.bin/exec
MOD_DATA=/opt/config/mod_data

NOT_FIRST_LAUNCH_F="/tmp/not_first_launch_f"
CUSTOM_BOOT_F="/tmp/custom_boot_f"
WIFI_CONNECTED_F="/tmp/wifi_connected_f"
CAMERA_PID_F="/run/camera.pid"
NET_IP_F="/tmp/net_ip"

SCREEN_FOLLOW_UP_LOG="/tmp/logged_message_queue"
FORGE_X_SCREEN_BUSY_F="/tmp/forge_x_screen_busy"
BOOT_SCREEN_LOG_ARGS=(--send-to-screen --screen-queue 8)

CFG_SCRIPT="$CMDS/zconf.sh"
VAR_PATH="$MOD_DATA/variables.cfg"

FLASHED_VERSION_F="$MOD"/version.txt
VERSION_F=/opt/config/mod/version.txt
FIRMWARE_VERSION_F=/root/version
VERSION_PATCH_F=/tmp/version_patch

SCREEN_THEME_BUILTIN_DIR="/opt/config/mod/.bin/themes"
SCREEN_THEME_USER_DIR="/opt/config/mod_data/themes/splash"
SPLASH_CONTROL_FIFO="/tmp/forge_x_splash_control"


PATH="$BINS:$PATH"

# Call required directly, never in an if/!/|| condition: Bash disables
# errexit in those contexts, including inside the called functions.
# Required stages run in an isolated shell and must not publish shell variables.
required() {
    local status

    (
        set -Ee
        trap 'printf "@@ Command failed (%s): %s\n" "$?" "$BASH_COMMAND" >&2' ERR
        "$@"
    )
    status=$?

    if [ "$status" -ne 0 ]; then
        printf "@@ Required operation failed (%s): %s\n" "$status" "$*" >&2
        exit 1
    fi
}

optional() {
    "$@" || printf "?? Optional operation failed (%s): %s\n" "$?" "$*" >&2
    return 0
}

screen_theme_name() {
    if [ -f "$VAR_PATH" ]; then
        "$CFG_SCRIPT" "$VAR_PATH" --get "feather_theme" "DEFAULT"
    else
        echo "DEFAULT"
    fi
}

screen_theme_args() {
    local theme
    theme="$(screen_theme_name)"
    [ -n "$theme" ] || theme="DEFAULT"

    SCREEN_THEME_ARGS=(
        --themes-path "$SCREEN_THEME_BUILTIN_DIR"
        --themes-path "$SCREEN_THEME_USER_DIR"
        --theme "$theme"
    )
}

# All shell callers get the same theme lookup and override semantics without
# repeating screen theme paths at every logging callsite.
logged() {
    local status=0 arg silent=0 warning
    screen_theme_args || status=$?
    if [ "$status" -eq 0 ]; then
        "$BINS/logged" "${SCREEN_THEME_ARGS[@]}" "$@" || status=$?
    fi

    if [ "$status" -ne 0 ]; then
        warning="?? Logger failed ($status); continuing without screen logging."
        printf '%s\n' "$warning" >&2

        for arg in "$@"; do
            if [ "$arg" = --no-print ]; then
                silent=1
            fi
        done

        if [ -n "${1:-}" ] && [[ "$1" != -* ]]; then
            printf '%s\n' "$warning" >> "$1" || true
            if [ "$silent" -eq 1 ]; then
                tee -a "$1" >/dev/null || true
            else
                tee -a "$1" || true
            fi
        elif [ "$silent" -eq 0 ]; then
            cat || true
        fi
    fi

    # Keep the pipe open until its producer finishes, even if logging fails
    # or the logger returns success without consuming all of its input.
    cat >/dev/null || true
    return 0
}

firmware_download_prompt() {
    local percent=$1 message=$2
    local filled=$((percent / 5)) bar empty
    printf -v bar '%*s' "$filled" ''; bar=${bar// /#}
    printf -v empty '%*s' "$((20 - filled))" ''; empty=${empty// /-}
    echo "// action:prompt_begin Downloading firmware"
    echo "// action:prompt_text $message"
    echo "// action:prompt_text [$bar$empty] $percent%"
    echo "// action:prompt_show"
}

# One-shot shell screen rendering can run while another process (notably logged)
# is mapped to a specific framebuffer page. Keep Typer double-buffered to avoid
# visible intermediate drawing, but publish by copying to the currently visible
# page only. A short-lived Typer must never leave FBIOPAN_DISPLAY on another page.
screen_typer() {
    "$BINS/typer" -db --framebuffer-copy-only "$@"
}

unset LD_PRELOAD
unset LD_LIBRARY_PATH

# Whether the process named in a pid file is alive.
process_running() {
    local pid_file=$1

    if [ ! -f "$pid_file" ]; then
        return 1
    fi

    kill -0 "$(cat "$pid_file")" 2> /dev/null
}

# Waits until the process named in a pid file is gone; fails when it is still alive after $2 seconds (default 5).
wait_process_exit() {
    local pid_file=$1 attempts=$(( ${2:-5} * 10 ))

    while process_running "$pid_file"; do
        if [ "$attempts" -le 0 ]; then
            return 1
        fi

        attempts=$((attempts - 1))
        sleep 0.1
    done
}

mount_data_partition() {
    # mount data - this would otherwise be mounted later by Flashforge's firmware
    if ! mount | grep -q /dev/mmcblk0p7; then
        echo "// Mounting /data partition..."
        fsck -y /dev/mmcblk0p7 || true
        mount /dev/mmcblk0p7 /data;
    fi
    
    # local timeout=60
    # while ! mount | grep -q /dev/mmcblk0p7 && [ $timeout -gt 0 ]; do
    #     echo "Waiting /data..."; sleep 1;
    #     timeout=$(( timeout - 1 ))
    # done
    
    if ! mount | grep -q /dev/mmcblk0p7; then
        echo "@@ Mounting /data failed."
        exit 1
    fi
}

init_chroot() {
    mount -t proc /proc "$MOD"/proc || { echo "@@ Cannot mount /proc in chroot."; return 1; }
    mount --rbind /sys "$MOD"/sys || { echo "@@ Cannot mount /sys in chroot."; return 1; }
    mount --rbind /dev "$MOD"/dev || { echo "@@ Cannot mount /dev in chroot."; return 1; }
    mount --bind /run "$MOD"/run || { echo "@@ Cannot mount /run in chroot."; return 1; }
    mount --bind /tmp "$MOD"/tmp || { echo "@@ Cannot mount /tmp in chroot."; return 1; }
}

dispose_chroot() {
    umount -lf "$MOD"/proc
    umount -lf "$MOD"/sys
    umount -lf "$MOD"/dev
    umount -lf "$MOD"/run
    umount -lf "$MOD"/tmp
}

message() {
    local text="$1"
    local prefix="${2:-"info"}"
    
    echo "RESPOND PREFIX='$prefix' MSG='$text'" > /tmp/printer
}

printer_command() {
    local value="$1"
    
    echo "RESPOND TYPE=command MSG='$value'" > /tmp/printer
}
