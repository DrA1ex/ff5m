#!/bin/bash

## Bring the screen stream and the web interface entries in line with the parameters.
##
##   apply    restart the screen stream and update the entries after `display` or `screen_stream` changes
##   webcams  update the entries only; run at boot, once the services have started, and after `camera` changes
##
## screen_policy.sh decides whether to stream; S98camera and S98screen own their processes. A `camera`
## change is applied by zchanges.sh, which first checks that the stock camera is not running.
##
## The `enabled` flag of the 4gx_camera and 4gx_screen entries always follows the parameters, so every run
## checks it and the next run corrects a missed update.
##
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

source /opt/config/mod/.shell/common.sh
source /opt/config/mod/.shell/moonraker_api.sh
source "$SCRIPTS/screen_policy.sh"

command=$1
shift

case "$command" in
    apply)
        screen_policy || exit $?
        /etc/init.d/S98screen restart || echo "Screen stream failed to start. Details: /data/logFiles/streamer.log" >&2
        moonraker_update_webcams "$SCREEN_STREAM_ENABLED"
    ;;

    webcams)
        screen_policy || exit $?
        moonraker_update_webcams "$SCREEN_STREAM_ENABLED" "$@"
    ;;

    *)
        echo "Usage: $0 {apply|webcams [--wait SECONDS]}"
        exit 1
esac
