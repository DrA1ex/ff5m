#!/bin/bash

## Starting forge-x services
##
## Copyright (C) 2025-2026, Alexander K <https://github.com/drA1ex>
## Copyright (C) 2025, Sergei Rozhkov <https://github.com/ghzserg>
##
## This file may be distributed under the terms of the GNU GPLv3 license

# Set HOME to /root to ensure git uses the correct .gitconfig
export HOME=/root

CFG_SCRIPT="/opt/config/mod/.shell/commands/zconf.sh"
VAR_PATH="/opt/config/mod_data/variables.cfg"
source /opt/config/mod/.shell/moonraker_api.sh

# TODO: remove in the next major release
[ -L /usr/bin/ip ] && rm -f /usr/bin/ip
[ -L /usr/bin/tc ] && rm -f /usr/bin/tc

# This script runs inside the Forge-X chroot. Replace its bundled sudo file;
# Moonraker prefixes machine actions with sudo even though it runs as root.
ln -fns /opt/config/mod/.root/sudo-shim /usr/bin/sudo

sed -i '
  /"project_owner":"mainsail-crew","version":"v2\.14\.0"/ {
    s/"project_owner":"mainsail-crew"/"project_owner":"DrA1ex"/
    s/"version":"v2\.14\.0"/"version":"v2.13.2"/
  }
' /root/www/mainsail/release_info.json

sed -i 's/\("project_owner":"\)mainsail-crew\("\)/\1DrA1ex\2/' /root/www/mainsail/release_info.json

# Temporary compatibility for older installed Buildroot images.
# Remove when those images no longer need the stream proxy rules added here.
for stream_proxy in webcam:8080 screen:8081; do
    if ! grep -q "^[[:space:]]*P:/${stream_proxy%:*}/:" /etc/httpd.conf; then
        printf '\nP:/%s/:localhost:%s/\n' "${stream_proxy%:*}" "${stream_proxy#*:}" >> /etc/httpd.conf
    fi
done

######

DISPLAY_MODE=$("$CFG_SCRIPT" "$VAR_PATH" --get "display" "FEATHER")
/opt/config/mod/.root/S45ntpd start

api_mode=$(moonraker_api_mode)
moonraker_api_start "$api_mode"

DISABLE_WEB=$("$CFG_SCRIPT" "$VAR_PATH" --get "disable_web" "0")
if [ "$DISABLE_WEB" != "1" ]; then
    /opt/config/mod/.root/S70httpd start
else
    echo "Web services disabled as per configuration."
fi

if [ "$DISPLAY_MODE" = "GUPPY" ]; then
    /opt/config/mod/.root/guppyscreen start
fi

if [ -d /etc/init.d ]; then
    echo "Starting user services..."
    
    while IFS= read -r file; do
        [ -x "$file" ] || continue
        "$file" start </dev/null || echo "Could not start user service $file (exit $?)" >&2
    done < <(find /etc/init.d/ -type f -name "S*" | LC_ALL=C sort)

    echo "Done"
fi

# A user-defined API is started by the user init scripts above.
if moonraker_api_is_user_defined "$api_mode"; then
    moonraker_api_wait
fi

echo "Services started"
