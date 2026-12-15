#!/bin/bash

## Sending Moonraker API request
##
## Copyright (C) 2025-2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license

source "$(dirname "$0")/../moonraker_api.sh" || exit 1

case "$1" in
    restart_klipper) endpoint=printer/restart ;;
    restart_firmware) endpoint=printer/firmware_restart ;;
    recover) endpoint='machine/update/recover?name=forge-x&hard=true' ;;
    *) echo "Unknown command \"$1\""; exit 1 ;;
esac

echo "Sending..."
if ! http_code=$(moonraker_api_curl "$endpoint" -s -w "%{http_code}" -o /dev/null -X POST); then
    echo "Query failed \"$MOONRAKER_API_URL/$endpoint\". curl errored"
    exit 1
fi

if [ "$http_code" != 200 ]; then
    echo "Query failed \"$MOONRAKER_API_URL/$endpoint\". Moonraker respond: $http_code"
    exit 2
fi

echo "Done!"
