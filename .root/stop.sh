#!/bin/sh

## Copyright (C) 2025-2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license.

/opt/config/mod/.root/S80guppyscreen stop

/opt/config/mod/.root/S65moonraker stop
/opt/config/mod/.root/S70httpd stop
/opt/config/mod/.root/S45ntpd stop

status=0
if [ -d /etc/init.d ]; then
    echo "Stopping user services..."

    while IFS= read -r file; do
        "$file" stop || {
            status=$?
            printf 'Could not stop user service %s (exit %s)\n' "$file" "$status" >&2
        }
    done < <(find /etc/init.d/ -type f -name "S*" | LC_ALL=C sort -r)

    [ "$status" -ne 0 ] || echo "Done"
fi

exit "$status"
