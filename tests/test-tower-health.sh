#!/usr/bin/env bash
# Static contract for the image-resident reporting-only diagnostic.
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
script="${repo_root}/system_files/usr/libexec/bazzite-tower-health"

bash -n "${script}"
grep -qx 'set +e' "${script}"
grep -q 'systemctl is-enabled' "${script}"
grep -q 'systemctl is-active' "${script}"
grep -q 'fwupdmgr --version' "${script}"
grep -q 'mokutil --sb-state' "${script}"
# Executable code only: comments and pure literal echo lines (no expansion, quote,
# separator or substitution, so they cannot run anything) are text, e.g. the
# non-root hint that tells the operator which command to rerun.
if grep -Ev '^[[:space:]]*#|^[[:space:]]*echo "[^"$`;|&\\]*"$' "${script}" | grep -Eq '(^|[^[:alnum:]_-])sudo([[:space:]]|$)'; then
    echo "tower-health must not require sudo" >&2
    exit 1
fi
if grep -Ev '^[[:space:]]*#' "${script}" | grep -Eq 'systemctl([[:space:]]+-[^[:space:]]+)*[[:space:]]+(enable|disable|mask|unmask|start|stop|restart|try-restart|reload|kill|reset-failed|daemon-reload)'; then
    echo "tower-health must not change service state" >&2
    exit 1
fi
grep -q 'Boot-chain baseline' "${script}"
grep -q 'Update pipeline' "${script}"
# The default run is network-free: no registry or HTTP client may appear in executable code.
if grep -Ev '^[[:space:]]*#' "${script}" | grep -Eq '(^|[^[:alnum:]_-])(skopeo|curl|wget)([[:space:]]|$)'; then
    echo "tower-health must not use the network" >&2
    exit 1
fi
if grep -Ev '^[[:space:]]*#' "${script}" | grep -Eq 'cryptenroll|mokutil[[:space:]]+--import|cryptsetup([[:space:]]+-[^[:space:]]+)*[[:space:]]+(luksAddKey|luksFormat|open|luksOpen|luksKillSlot|luksRemoveKey|luksChangeKey|luksErase|erase|reencrypt|token)'; then
    echo "tower-health boot-chain probes must not enroll, import or open anything" >&2
    exit 1
fi
python3 "${repo_root}/tests/test-tower-health.py"
python3 "${repo_root}/tests/test-tower-health-boot-chain.py"
python3 "${repo_root}/tests/test-tower-health-update.py"
python3 "${repo_root}/tests/test-tower-health-fuse.py"
echo "tower-health reporting and targeted repair fixtures: pass"
