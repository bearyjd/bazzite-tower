#!/usr/bin/env bash
set -euo pipefail
case "${SNITCHWATCH_BRIDGE:-legacy}" in
    legacy) ;;
    system)
        if [[ "${FIREWALL_DAEMON:-opensnitch}" != opensnitch ]]; then
            echo 'SNITCHWATCH_BRIDGE=system requires FIREWALL_DAEMON=opensnitch.' >&2
            exit 1
        fi
        ;;
    none)
        if [[ "${FIREWALL_DAEMON:-opensnitch}" != none ]]; then
            echo 'SNITCHWATCH_BRIDGE=none requires FIREWALL_DAEMON=none.' >&2
            exit 1
        fi
        ;;
    *) echo "Unknown SNITCHWATCH_BRIDGE='${SNITCHWATCH_BRIDGE}'." >&2; exit 1 ;;
esac
case "${FIREWALL_DAEMON:-opensnitch}" in
    opensnitch) ;;
    none)
        if [[ "${SNITCHWATCH_BRIDGE:-legacy}" != none ]]; then
            echo 'FIREWALL_DAEMON=none requires SNITCHWATCH_BRIDGE=none.' >&2
            exit 1
        fi
        ;;
    *) echo "Unknown FIREWALL_DAEMON='${FIREWALL_DAEMON}'." >&2; exit 1 ;;
esac
