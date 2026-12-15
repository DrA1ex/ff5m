#!/bin/bash

## Mod's parameters change handle
##
## Copyright (C) 2025-2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license


source /opt/config/mod/.shell/common.sh

key=$1
value=$2
apply_only=0
[ "$3" = "--apply-only" ] && apply_only=1

if [ -z "$key" ]; then
    echo "Usage: $0 <key> <value>"
    exit 1
fi

case "$key" in
    display)
        if [ "$value" = "STOCK" ]; then
            "$SCRIPTS"/commands/zdisplay.sh "stock"
        else
            message "Critical Notice." "!!"
            message "Do not disable the Stock Screen unless you fully understand:"  "!!"
            message " - Bed mesh calibration"  "!!"
            message " - Z-offset configuration"  "!!"
            message " - START_PRINT/END_PRINT macro behavior"  "!!"
            message " " " "
            message "Improper handling may cause printer damage. Review the documentation first:" "!!"
            message "https://github.com/DrA1ex/ff5m/blob/main/docs/SCREEN.md" "->"

            sleep 1
            
            if [ "$value" = "FEATHER" ]; then
                "$SCRIPTS"/commands/zdisplay.sh "feather"
            elif [ "$value" = "GUPPY" ]; then
                "$SCRIPTS"/commands/zdisplay.sh "guppy"
            else
                "$SCRIPTS"/commands/zdisplay.sh "headless"
            fi
        fi
    ;;
    
    use_swap)
        "$SCRIPTS"/boot/init_swap.sh
    ;;
    
    camera)
        if [ "$value" -eq 1 ]; then
            message "You can change camera parameters here: Configuration -> mod_data -> camera.conf"

            # Something other than our camera already serves the port: the stock camera.
            if ss -tuln | grep -q ":8080 " && ! process_running "$CAMERA_PID_F"; then
                printer_command "action:prompt_begin Camera"
                printer_command 'action:prompt_text The camera is currently in use! Disable it in the Stock Screen settings and try again.'
                printer_command "action:prompt_end"
                printer_command "action:prompt_show"

                exit 1
            fi

            if ! /etc/init.d/S98camera start; then
                message "Camera failed to start. Details: /data/logFiles/streamer.log" "!!"
            fi
        else
            /etc/init.d/S98camera stop
        fi
        "$CMDS/zstreams.sh" webcams
    ;;

    screen_stream)
        "$CMDS/zstreams.sh" apply
    ;;

    touch_interface)
        "$CMDS/ztouch.sh" apply
    ;;

    screen_stream_fps|screen_stream_quality)
        /etc/init.d/S98screen restart
    ;;

    timelapse)
        api_mode=$("$CFG_SCRIPT" "$VAR_PATH" --get moonraker_api MOONRAKER)
        case "$api_mode" in
            MOONRAKER)
                chroot "$MOD" /opt/config/mod/.root/S65moonraker try-restart
            ;;
            USER_DEFINED)
                message "Apply timelapse settings to your API server manually."
            ;;
        esac
    ;;
    
    user_plugins_override_patches)
        message "Reboot the printer to apply user plugin patch priority."
    ;;

    tune_klipper)
        [ "$apply_only" -eq 1 ] && exit 0
        message "Klipper will be restarted to apply tuning."
        "$SCRIPTS"/restart_klipper.sh --hard
    ;;

    klipper_rt)
        "$SCRIPTS"/restart_klipper.sh --hard
        if [ "$value" -eq 1 ]; then
            message "Klipper real-time scheduling enabled (SCHED_RR)."
        else
            message "Klipper real-time scheduling disabled."
        fi
    ;;
    
    zssh)
        if [ "$value" -eq 1 ]; then
            SSH_PUB=$( cat /opt/config/mod_data/ssh.pub.txt )
            
            message "You can change SSH parameters here: Configuration -> mod_data -> ssh.conf"
            message "Place the text one line below in ~/.ssh/authorized_keys for the specified user on the ssh server"
            message "${SSH_PUB}"
            message "In the authorized_keys file, remove the first 2 characters '# ' - this is a comment"
            
            /etc/init.d/S98zssh start
        else
            /etc/init.d/S98zssh stop
        fi
    ;;
    tune_config)
        if [ "$value" -eq 1 ]; then
            chroot "$MOD" /bin/python3 "$PY"/cfg_backup.py \
                --mode restore --avoid_writes --no_data                  \
                --config /opt/config/printer.cfg                         \
                --params /opt/config/mod/.cfg/tuning.cfg
        else
            chroot "$MOD" /bin/python3 "$PY"/cfg_backup.py \
                --mode restore --avoid_writes --no_data                  \
                --config /opt/config/printer.cfg                         \
                --params /opt/config/mod/.cfg/tuning.off.cfg
        fi

        status=$?
        [ "$status" -eq 0 ] || exit "$status"
        [ "$apply_only" -eq 1 ] && exit 0

        message "Klipper will be restarted to apply changes."
        "$SCRIPTS"/restart_klipper.sh
    ;;
    power_loss_recovery)
        rm -f /opt/config/mod_data/resurrection.json || exit $?
        [ "$apply_only" -eq 1 ] && exit 0

        screen=$("$CMDS"/zdisplay.sh test)
        if [ "$screen" != "STOCK" ]; then
            message "Klipper will be restarted to apply changes."
            "$SCRIPTS"/restart_klipper.sh
        fi
    ;;
esac
