#!/bin/bash

## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license

moonraker_api_mode() {
    local mode disabled
    mode=$("$CFG_SCRIPT" "$VAR_PATH" --get moonraker_api) || return 1

    # Klipper replaces the old key on the next settings save.
    if [ -z "$mode" ]; then
        disabled=$("$CFG_SCRIPT" "$VAR_PATH" --get disable_moonraker 0) || return 1
        [ "$disabled" = 1 ] && mode=DISABLED
    fi

    case "$mode" in
        USER_DEFINED|DISABLED) echo "$mode" ;;
        *) echo MOONRAKER ;;
    esac
}

moonraker_api_enabled() {
    local mode
    mode=$(moonraker_api_mode) && [ "$mode" != DISABLED ]
}
