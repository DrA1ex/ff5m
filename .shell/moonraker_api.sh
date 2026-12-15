#!/bin/bash

## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license

MOONRAKER_API_URL=http://127.0.0.1:7125

moonraker_api_mode() {
    local mode disabled
    mode=$("$CFG_SCRIPT" "$VAR_PATH" --get moonraker_api __NOT_EXISTS) || return 1

    # Klipper replaces the old key on the next settings save.
    if [ "$mode" = __NOT_EXISTS ]; then
        disabled=$("$CFG_SCRIPT" "$VAR_PATH" --get disable_moonraker 0) || return 1
        [ "$disabled" = 1 ] && mode=DISABLED
    fi

    case "$mode" in
        USER_DEFINED|DISABLED) echo "$mode" ;;
        *) echo MOONRAKER ;;
    esac
}

moonraker_api_is_builtin() {
    [ "$1" = MOONRAKER ]
}

moonraker_api_is_user_defined() {
    [ "$1" = USER_DEFINED ]
}

moonraker_api_is_disabled() {
    [ "$1" = DISABLED ]
}

moonraker_api_enabled() {
    local mode
    mode=$(moonraker_api_mode) && ! moonraker_api_is_disabled "$mode"
}

# Inside the chroot, curl and the bundled service are available directly.
moonraker_api_wait() {
    echo "Waiting for the API server to start..."
    for _ in $(seq 1 30); do
        if curl -fs --max-time 1 "$MOONRAKER_API_URL/server/info" > /dev/null 2>&1; then
            echo "OK"
            return 0
        fi
        sleep 1
    done

    echo "FAIL"
    return 1
}

moonraker_api_start() {
    if moonraker_api_is_builtin "$1"; then
        /opt/config/mod/.root/S65moonraker start
        moonraker_api_wait || return 0
    elif moonraker_api_is_disabled "$1"; then
        echo "API integration disabled as per configuration."
    else
        return 0
    fi

    moonraker_migrate_legacy_camera "$1"
}

# TODO: remove the read-only [webcam cam] migration in the next major release.
moonraker_comment_legacy_camera() {
    sed -i '/^[[:space:]]*\[webcam cam\]/,/^[[:space:]]*\[[^]]*\]/ {
        /^[[:space:]]*\[webcam cam\]/! { /^[[:space:]]*\[/ b
        }
        /^[[:space:]]*$/ b
        /^[[:space:]]*#/ b
        s/^/# /
    }' "$1"
}

moonraker_migrate_legacy_camera() {
    local conf=/opt/config/mod_data/user.moonraker.conf
    grep -q '^[[:space:]]*\[webcam cam\]' "$conf" 2>/dev/null || return 0
    if moonraker_api_is_disabled "$1"; then
        # Avoid a duplicate entry when Moonraker is enabled again.
        moonraker_comment_legacy_camera "$conf"
        return
    fi

    # Copy the settings Moonraker parsed before removing the old section.
    if /bin/python3 -B - 2>/dev/null <<'EOF'
import sys
sys.path.insert(0, '/opt/config/mod/.py')
from set_webcams import api_request

webcams = {cam['name']: cam for cam in api_request('GET', '/server/webcams/list')['webcams']}
old, new = webcams['cam'], webcams['4gx_camera']
api_request('POST', '/server/webcams/item', {**old, 'uid': new['uid'], 'name': new['name'], 'enabled': new['enabled']})
EOF
    then
        moonraker_comment_legacy_camera "$conf"
        echo "Restarting moonraker to drop the old camera..."
        /opt/config/mod/.root/S65moonraker restart
        moonraker_api_wait
    else
        echo "Old camera settings were not copied; the next boot tries again."
    fi
}

# Stock-side commands use the firmware's curl or run the client inside the chroot.
moonraker_api_curl() {
    local endpoint=$1 curl
    shift
    curl=$(find /opt/cloud/curl-*/bin/curl 2>/dev/null)
    [ -n "$curl" ] || { echo "curl not found!" >&2; return 1; }

    "$curl" "$@" "$MOONRAKER_API_URL/$endpoint"
}

moonraker_try_restart() {
    if moonraker_api_is_builtin "$(moonraker_api_mode)"; then
        chroot "$MOD" /opt/config/mod/.root/S65moonraker try-restart
    fi
}

moonraker_update_webcams() {
    moonraker_api_enabled || return 0

    local screen=$1 camera
    shift
    camera=$("$CFG_SCRIPT" "$VAR_PATH" --get camera 0)
    chroot "$MOD" /bin/python3 "$PY/set_webcams.py" --camera "$camera" --screen "$screen" "$@" \
        || echo "Camera entries were not updated; they are corrected by the next change or reboot."
}
