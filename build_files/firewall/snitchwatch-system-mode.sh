#!/usr/bin/env bash
set -euo pipefail

bridge=${SNITCHWATCH_BRIDGE:-system}
firewall=${FIREWALL_DAEMON:-opensnitch}
case "${bridge}:${firewall}" in
    system:opensnitch | none:none) ;;
    *)
        printf 'Unsupported SNITCHWATCH_BRIDGE=%s and FIREWALL_DAEMON=%s. Use system/opensnitch or none/none.\n' "${bridge}" "${firewall}" >&2
        exit 1
        ;;
esac
