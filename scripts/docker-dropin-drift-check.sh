#!/usr/bin/env bash
# docker-dropin-drift-check.sh — read-only: report when the /etc Docker
# libvirt-forwarding drop-in is missing, differs from the shipped /usr/etc one, or
# lacks the "-" ExecStartPost prefix (without it a helper failure fails
# docker.service). The image ships the file in /etc, so the fix is to copy the
# /usr/etc original back; removing the file leaves no drop-in at all.
# Exit 0 = OK/not shipped, 1 = drift. Never modifies anything.
# TOWER_ROOT prefixes every path (test seam); empty means the real root.
set -uo pipefail

root="${TOWER_ROOT:-}"
rel=etc/systemd/system/docker.service.d/libvirt-forwarding.conf
local_copy="${root}/${rel}"
shipped="${root}/usr/${rel}"
helper=/usr/local/libexec/docker-libvirt-forwarding
restore="sudo install -D -T -m 0644 ${shipped} ${local_copy} && sudo systemctl daemon-reload"

if [[ ! -e "${local_copy}" ]]; then
    if [[ -e "${shipped}" ]]; then
        echo "WARN: ${local_copy} is missing, so the shipped drop-in is not in effect"
        echo "  fix (owner): ${restore}"
        exit 1
    fi
    echo "OK: no drop-in shipped or installed"
    exit 0
fi
if [[ ! -r "${local_copy}" ]]; then
    echo "WARN: ${local_copy} exists but is not readable; rerun with sudo"
    exit 1
fi

rc=0
if ! grep -qxF "ExecStartPost=-${helper}" "${local_copy}"; then
    echo "WARN: ${local_copy} lacks the \"-\" prefix (want ExecStartPost=-${helper}); a helper failure would fail docker.service"
    rc=1
fi
if [[ -r "${shipped}" ]] && ! cmp -s "${local_copy}" "${shipped}"; then
    echo "WARN: ${local_copy} differs from shipped ${shipped} and shadows it; diff:"
    diff -u "${shipped}" "${local_copy}" | sed 's/^/    /'
    rc=1
fi
if [[ "${rc}" -ne 0 ]]; then
    if [[ -r "${shipped}" ]]; then
        echo "  fix (owner, after reviewing the file): ${restore}"
    else
        echo "  fix (owner): no shipped copy to restore; add the \"-\" by hand, then sudo systemctl daemon-reload"
    fi
    exit 1
fi
if [[ ! -r "${shipped}" ]]; then
    echo "OK (shipped copy unavailable, not compared): ${local_copy} has the \"-\" prefix; ${shipped} is missing or unreadable"
    exit 0
fi
echo "OK: ${local_copy} matches the shipped drop-in"
exit 0
