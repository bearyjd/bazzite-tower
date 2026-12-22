#!/usr/bin/env bash
# Offline fixture test for scripts/docker-dropin-drift-check.sh: a local /etc copy
# of the Docker drop-in that differs from the shipped /usr/etc one, or lacks the
# "-" ExecStartPost prefix, must be reported; the check must never modify files.
set -uo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
check="${repo_root}/scripts/docker-dropin-drift-check.sh"
rel=etc/systemd/system/docker.service.d/libvirt-forwarding.conf
helper=/usr/local/libexec/docker-libvirt-forwarding
tmp=$(mktemp -d)
trap 'rm -rf "${tmp}"' EXIT
fail=0

# run_case <name> <want-rc> <want-output-regex> <etc-content|-> <usr-content|->
# "-" as content means: do not create that file.
run_case() {
    local name="$1" want_rc="$2" want_re="$3" etc="$4" usr="$5" root out rc before after
    root="${tmp}/${name}"
    mkdir -p "${root}/etc/systemd/system/docker.service.d" "${root}/usr/etc/systemd/system/docker.service.d"
    [[ "${etc}" == "-" ]] || printf '%s\n' "${etc}" >"${root}/${rel}"
    [[ "${usr}" == "-" ]] || printf '%s\n' "${usr}" >"${root}/usr/${rel}"
    before=$(find "${root}" -type f -exec sha256sum {} + | sort)
    out=$(TOWER_ROOT="${root}" bash "${check}" 2>&1)
    rc=$?
    after=$(find "${root}" -type f -exec sha256sum {} + | sort)
    if [[ "${rc}" -ne "${want_rc}" ]] || ! grep -Eq -- "${want_re}" <<<"${out}"; then
        echo "FAIL: ${name}: rc=${rc} (want ${want_rc}) output:" >&2
        echo "${out}" >&2
        fail=1
    elif [[ "${before}" != "${after}" ]]; then
        echo "FAIL: ${name}: check modified files" >&2
        fail=1
    else
        echo "ok: ${name}"
    fi
}

good=$'[Service]\n'"ExecStartPost=-${helper}"
bad=$'[Service]\n'"ExecStartPost=${helper}"

# The image ships the drop-in in /etc itself, so a removed file leaves none. The
# advice must restore it from /usr/etc, never remove it.
run_case removed-local    1 '^WARN.*missing' - "${good}"
run_case removed-fix      1 'sudo install -D -T -m 0644 [^ ]*/usr/etc/[^ ]+ [^ ]*/etc/[^ ]+ && sudo systemctl daemon-reload$' - "${good}"
# A commented-out "-" line must not stand in for the real one.
run_case commented-prefix 1 '^WARN.*lacks' "${bad}"$'\n'"# ExecStartPost=-${helper}" -
run_case shadow-fix       1 'sudo install -D -T -m 0644 [^ ]*/usr/etc/[^ ]+ [^ ]*/etc/' "${bad}" "${good}"
run_case nothing-shipped  0 '^OK: no drop-in' - -
run_case no-shipped-fix   1 'by hand' "${bad}" -
run_case identical-copy   0 '^OK' "${good}" "${good}"
run_case shadow-no-prefix 1 '^WARN.*(prefix|"-")' "${bad}" "${good}"
run_case shadow-differs   1 '^WARN.*(differs|shadow)' $'[Service]\n'"ExecStartPost=-${helper}"$'\nEnvironment=X=1' "${good}"
run_case no-shipped-ref   1 '^WARN.*(prefix|"-")' "${bad}" -
run_case no-shipped-ok    0 '^OK \(shipped copy unavailable, not compared\)' "${good}" -
run_case no-shipped-extra 0 '^OK \(shipped copy unavailable, not compared\)' $'[Service]\n'"ExecStartPost=-${helper}"$'\nEnvironment=X=1' -
run_case identical-compared 0 '^OK: .*matches the shipped drop-in' "${good}" "${good}"

# An unreadable local copy is reported, not judged (root can read anything, so skip there).
if [[ "$(id -u)" != 0 ]]; then
    root="${tmp}/unreadable"
    mkdir -p "${root}/etc/systemd/system/docker.service.d"
    printf '%s\n' "${good}" >"${root}/${rel}"
    chmod 000 "${root}/${rel}"
    out=$(TOWER_ROOT="${root}" bash "${check}" 2>&1)
    rc=$?
    if [[ "${rc}" -eq 1 ]] && grep -q 'not readable' <<<"${out}"; then
        echo "ok: unreadable"
    else
        echo "FAIL: unreadable: rc=${rc} output: ${out}" >&2
        fail=1
    fi
fi

# The unset-root default must target the real /etc without erroring.
TOWER_ROOT='' bash "${check}" >/dev/null 2>&1
case $? in 0 | 1) echo "ok: default-root runs" ;; *) echo "FAIL: default-root crashed" >&2; fail=1 ;; esac

[[ "${fail}" -eq 0 ]] && echo "docker drop-in drift check: pass"
exit "${fail}"
