#!/bin/sh
# Let the printer's normal lease hook own addressing, routes, search domains
# and per-interface resolver entries. Only replace this lease's DNS servers.
dns=${FORGE_NETD_DNS:?manual DNS is required}
export dns
exec /usr/share/udhcpc/default.script "$@"
