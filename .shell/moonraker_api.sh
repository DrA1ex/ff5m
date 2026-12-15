#!/bin/bash

## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license

moonraker_api_mode() {
    local mode
    mode=$("$CFG_SCRIPT" "$VAR_PATH" --get moonraker_api "") || return 1

    case "$mode" in
        MOONRAKER|USER_DEFINED|DISABLED) echo "$mode" ;;
        "")
            # Keep the old selection if the boot migration could not save it.
            if [ "$("$CFG_SCRIPT" "$VAR_PATH" --get disable_moonraker 0)" = "1" ]; then
                echo DISABLED
            else
                echo MOONRAKER
            fi
        ;;
        *) echo MOONRAKER ;;
    esac
}
