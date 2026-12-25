#!/bin/bash
## This file may be distributed under the terms of the GNU GPLv3 license.

source "${BASH_SOURCE[0]%/*}/../common.sh" || exit 1
source "$SCRIPTS/klipper_overlay.sh" || exit 1

log="$MOD_DATA/log/init.log"
if ! apply_klipper_patches >>"$log" 2>&1; then
    echo "!! Could not apply plugins. Klipper was not restarted. See mod_data/log/init.log." >&2
    exit 1
fi

echo "// Plugin links updated; restarting Klipper."
# Hand over without keeping the outgoing host waiting on its own replacement.
# Do not leave its console pipe open in the new host.
"$SCRIPTS/restart_klipper.sh" --hard </dev/null >>"$log" 2>&1 &
