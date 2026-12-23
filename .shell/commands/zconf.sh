#!/bin/bash

## Update configuration file
##
## Copyright (C) 2025-2026, Alexander K <https://github.com/drA1ex>
##
## This file may be distributed under the terms of the GNU GPLv3 license


read_param() {
    local key="$1"
    local default="$2"
    
    if [ -z "$key" ]; then
        echo "Error: Empty key in --get mode"
        exit 1
    fi

    local prefix="^${key}[[:space:]]*=[[:space:]]*" value
    if [ ! -f "$CONFIG_FILE" ] || ! grep -qE "$prefix" "$CONFIG_FILE"; then
        printf '%s\n' "$default"
        return 0
    fi

    # Trim before unquoting so spaces inside a quoted string are preserved.
    value=$(sed -n -E -e 's/[[:space:]]+$//' -e "s/$prefix//p" "$CONFIG_FILE")
    case "$value" in
        \'*\'|\"*\") value="${value:1:${#value}-2}" ;;
    esac
    printf '%s\n' "$value"
}

update_param() {
    local key=$1
    local value=$2

    local existing=$(read_param "$key" "__NOT_EXISTS")

    if [ "$existing" == "__NOT_EXISTS" ]; then
        echo "Adding \"$key\" = \"$value\""
        # Don't append to an unterminated last line (e.g. the section header).
        if [ -n "$(tail -c 1 "$CONFIG_FILE")" ]; then
            echo >> "$CONFIG_FILE"
        fi
        echo "$key=$value" >> "$CONFIG_FILE"

    elif [ "$value" != "$existing" ]; then
        echo "Setting \"$key\" = \"$value\""
        sed -i -E "s|^($key\s*=\s*).*|\1$value|" "$CONFIG_FILE"
    fi
}

update_config() {
    cp -f "$CONFIG_FILE" "$CONFIG_FILE.bak"
    
    for arg in "$@"; do
        # Check if argument matches 'KEY=VALUE' pattern using grep
        if ! echo "$arg" | grep -qE '^[A-Za-z_][A-Za-z0-9_]*='; then
            echo "Warning: Invalid parameter assignment \"$arg\""
            continue
        fi

        key="${arg%%=*}"
        value="${arg#*=}"
        
        update_param "$key" "$value"
    done
    
    sync
}

usage() {
    echo "Usage: $0 (--get <key> [default] | --set <key=value ...>)"
}

CONFIG_FILE="$1"
shift

if [ ! -f "$CONFIG_FILE" ] && [ "$1" != "--get" ]; then
    echo "Error: File \"$CONFIG_FILE\" doesn't exists"
    usage
    exit 1
fi

case "$1" in
    --get)
        read_param "$2" "$3"
    ;;
    --set)
        shift
        update_config "$@"
    ;;
    *)
        usage
        exit 1
    ;;
esac

exit $?
