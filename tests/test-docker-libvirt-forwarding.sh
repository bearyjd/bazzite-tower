#!/usr/bin/env bash
# Exercise Docker/libvirt forwarding discovery with mocked host commands.
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
helper="${repo_root}/system_files/usr/local/libexec/docker-libvirt-forwarding"
tmp=$(realpath -- "$(mktemp -d)")
trap 'rm -rf "${tmp}"' EXIT
install -d "${tmp}/bin"

install -m 0755 /dev/stdin "${tmp}/bin/virsh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ "$1" == net-list ]]; then
    # Active networks only: any other listing option is a different request.
    [[ "$*" == 'net-list --name' ]] || exit 64
    [[ "${MOCK_VIRSH_LIST_FAIL:-0}" != 1 ]] || exit 7
    case "${NAT_SCENARIO}" in
        default) printf 'default\n' ;;
        multi) printf 'default\nextra-nat\nnot-nat\n' ;;
        plus) printf 'plus-nat\n' ;;
    esac
    exit 0
fi
[[ "${MOCK_VIRSH_XML_FAIL:-}" != "$2" ]] || exit 8
[[ "${MOCK_VIRSH_XML_BAD:-}" != "$2" ]] || { printf '%s\n' '<network><forward'; exit 0; }
case "$2" in
    default) printf '%s\n' "<network><forward mode='nat'/><bridge name='virbr0'/></network>" ;;
    extra-nat) printf '%s\n' "<network><forward mode='nat'/><bridge name='virbr42'/></network>" ;;
    plus-nat) printf '%s\n' "<network><forward mode='nat'/><bridge name='virbr+'/></network>" ;;
    not-nat) printf '%s\n' "<network><forward mode='route'/><bridge name='virbr99'/></network>" ;;
esac
EOF

install -m 0755 /dev/stdin "${tmp}/bin/ip" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ "$*" == '-o route show default' ]]; then
    [[ "${MOCK_IP_ROUTE_FAIL:-0}" != 1 ]] || exit 9
    printf '%s\n' "default via 192.0.2.1 dev ${MOCK_IP_ROUTE_DEV:-wlp9s0f0} proto dhcp metric 600"
    exit 0
fi
case "$*" in
    *'dev virbr0 '*) [[ "${MOCK_IP_ADDRESS_FAIL:-0}" != 1 ]] || exit 10; printf '%s\n' '7: virbr0    inet 192.168.122.1/24 brd 192.168.122.255 scope global virbr0' ;;
    *'dev virbr42 '*) printf '%s\n' '8: virbr42   inet 192.168.42.1/24 brd 192.168.42.255 scope global virbr42' ;;
    *'dev virbr+ '*) printf '%s\n' '10: virbr+    inet 192.168.77.1/24 brd 192.168.77.255 scope global virbr+' ;;
    *'dev virbr99 '*) printf '%s\n' '9: virbr99   inet 10.99.0.1/24 brd 10.99.0.255 scope global virbr99' ;;
esac
EOF

install -m 0755 /dev/stdin "${tmp}/bin/iptables" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
state=${MOCK_IPTABLES_STATE:?}
log=${MOCK_IPTABLES_LOG:?}
[[ "${1:-}" == -w ]] || exit 64
shift
operation=${1:-}
shift
[[ "${1:-}" == DOCKER-USER ]] || exit 64
shift
if [[ "${operation}" == -S ]]; then
    [[ "${MOCK_DOCKER_USER_AVAILABLE:-1}" == 1 ]]
    printf '%s\n' '-N DOCKER-USER'
    while IFS= read -r rule; do
        [[ -n "${rule}" ]] || continue
        # Real iptables -S always quotes comments; mimic it on request.
        [[ "${MOCK_IPTABLES_QUOTE:-0}" != 1 ]] || rule=$(sed -E 's/--comment ([^" ]+)/--comment "\1"/' <<< "${rule}")
        printf '%s\n' "-A DOCKER-USER ${rule}"
    done < "${state}"
    exit
fi
if [[ "${operation}" == -I ]]; then
    [[ "${1:-}" == 1 ]] || exit 64
    shift
fi
rule="$*"
if [[ "${operation}" == -I ]]; then
    [[ "$(tail -n 1 "${log}" 2>/dev/null || true)" == "-C ${rule}" ]] || {
        echo "insert without an immediately preceding matching check" >&2
        exit 65
    }
fi
printf '%s %s\n' "${operation}" "${rule}" >> "${log}"
case "${operation}" in
    -C) grep -Fqx -- "${rule}" "${state}" ;;
    -I)
        [[ "${MOCK_IPTABLES_FAIL_INSERT:-0}" != 1 ]] || exit 4
        grep -Fqx -- "${rule}" "${state}" || printf '%s\n' "${rule}" >> "${state}"
        ;;
    -D)
        [[ -z "${MOCK_IPTABLES_FAIL_DELETE:-}" || "${rule}" != *"${MOCK_IPTABLES_FAIL_DELETE}"* ]] || exit 66
        grep -Fqx -- "${rule}" "${state}"
        awk -v target="${rule}" '$0 != target' "${state}" > "${state}.next"
        mv "${state}.next" "${state}"
        ;;
    *) exit 64 ;;
esac
EOF

run_helper() {
    NAT_SCENARIO="$1" \
    VIRSH_BIN="${tmp}/bin/virsh" \
    IP_BIN="${tmp}/bin/ip" \
    IPTABLES_BIN="${tmp}/bin/iptables" \
    MOCK_IPTABLES_STATE="${tmp}/rules" \
    MOCK_IPTABLES_LOG="${tmp}/iptables.log" \
    DOCKER_LIBVIRT_FORWARDING_LOCK="${tmp}/lock" \
    "${helper}"
}

default_comment='bazzite-tower-libvirt-forwarding:virbr0:192.168.122.0/24:wlp9s0f0'
rule_outbound="-i virbr0 -o wlp9s0f0 -s 192.168.122.0/24 -m conntrack --ctstate NEW,ESTABLISHED,RELATED -m comment --comment ${default_comment} -j ACCEPT"
rule_return="-i wlp9s0f0 -o virbr0 -d 192.168.122.0/24 -m conntrack --ctstate RELATED,ESTABLISHED -m comment --comment ${default_comment} -j ACCEPT"
: > "${tmp}/rules"
: > "${tmp}/iptables.log"
run_helper default
grep -Fqx -- "${rule_outbound}" "${tmp}/rules"
grep -Fqx -- "${rule_return}" "${tmp}/rules"
[[ $(wc -l < "${tmp}/rules") -eq 2 ]]
run_helper default
[[ $(wc -l < "${tmp}/rules") -eq 2 ]]
[[ $(grep -c '^-I ' "${tmp}/iptables.log") -eq 2 ]]

# Modules resolve from the standard library, not the working directory.
for module in xml ipaddress; do
    work="${tmp}/work-${module}"
    install -d "${work}"
    printf 'open(%s, "w").close()\nraise SystemExit(1)\n' "'${tmp}/loaded-${module}'" > "${work}/${module}.py"
    : > "${tmp}/rules"
    : > "${tmp}/iptables.log"
    status=0
    (cd "${work}" && run_helper default) || status=$?
    if [[ -e "${tmp}/loaded-${module}" ]]; then
        echo "helper imported ${module} from the working directory" >&2
        exit 1
    fi
    [[ ${status} -eq 0 ]]
    grep -Fqx -- "${rule_outbound}" "${tmp}/rules"
    grep -Fqx -- "${rule_return}" "${tmp}/rules"
done

# A later lifecycle trigger waits for the current reconciliation instead of
# being dropped; once the lock holder exits it applies the desired pair once.
: > "${tmp}/rules"
: > "${tmp}/iptables.log"
touch "${tmp}/lock"
# shellcheck disable=SC2016 # The child shell expands its positional argument.
flock "${tmp}/lock" bash -c 'touch "$1"; sleep 0.2' _ "${tmp}/lock-held" &
lock_holder=$!
while [[ ! -e "${tmp}/lock-held" ]]; do sleep 0.01; done
run_helper default
wait "${lock_holder}"
grep -Fqx -- "${rule_outbound}" "${tmp}/rules"
grep -Fqx -- "${rule_return}" "${tmp}/rules"
[[ $(grep -c '^-I ' "${tmp}/iptables.log") -eq 2 ]]

: > "${tmp}/rules"
: > "${tmp}/iptables.log"
run_helper multi
grep -Fqx -- '-i virbr42 -o wlp9s0f0 -s 192.168.42.0/24 -m conntrack --ctstate NEW,ESTABLISHED,RELATED -m comment --comment bazzite-tower-libvirt-forwarding:virbr42:192.168.42.0/24:wlp9s0f0 -j ACCEPT' "${tmp}/rules"
grep -Fqx -- '-i wlp9s0f0 -o virbr42 -d 192.168.42.0/24 -m conntrack --ctstate RELATED,ESTABLISHED -m comment --comment bazzite-tower-libvirt-forwarding:virbr42:192.168.42.0/24:wlp9s0f0 -j ACCEPT' "${tmp}/rules"
[[ $(wc -l < "${tmp}/rules") -eq 4 ]]
if grep -q virbr99 "${tmp}/rules"; then
    echo "non-NAT bridge unexpectedly received a forwarding rule" >&2
    exit 1
fi

# Reconciliation removes only stale rules carrying this helper's prefix: a
# stopped network, a changed bridge address, and a changed default uplink.
: > "${tmp}/rules"
: > "${tmp}/iptables.log"
printf '%s\n' \
    '-i virbr0 -o wlp9s0f0 -s 192.168.123.0/24 -m comment --comment bazzite-tower-libvirt-forwarding:virbr0:192.168.123.0/24:wlp9s0f0 -j ACCEPT' \
    '-i virbr0 -o oldwan0 -s 192.168.122.0/24 -m comment --comment bazzite-tower-libvirt-forwarding:virbr0:192.168.122.0/24:oldwan0 -j ACCEPT' \
    '-i virbr13 -o wlp9s0f0 -s 192.168.13.0/24 -m comment --comment bazzite-tower-libvirt-forwarding:virbr13:192.168.13.0/24:wlp9s0f0 -j ACCEPT' \
    '-i unrelated0 -o unrelated1 -s 10.0.0.0/8 -j ACCEPT' > "${tmp}/rules"
run_helper default
grep -Fqx -- "${rule_outbound}" "${tmp}/rules"
grep -Fqx -- '-i unrelated0 -o unrelated1 -s 10.0.0.0/8 -j ACCEPT' "${tmp}/rules"
if grep -q 'oldwan0\|virbr13\|192.168.123.0/24' "${tmp}/rules"; then
    echo "stale helper-owned forwarding rules were retained" >&2
    exit 1
fi
[[ $(grep -c '^-D ' "${tmp}/iptables.log") -eq 3 ]]

# Listing a network or a live bridge address must fail loudly rather than be
# mistaken for an empty desired state (which would otherwise prune good rules).
for failure in virsh-list virsh-xml ip-address; do
    : > "${tmp}/rules"
    : > "${tmp}/iptables.log"
    case "${failure}" in
        virsh-list) MOCK_VIRSH_LIST_FAIL=1 ;;
        virsh-xml) MOCK_VIRSH_XML_FAIL=default ;;
        ip-address) MOCK_IP_ADDRESS_FAIL=1 ;;
    esac
    if NAT_SCENARIO=default \
        VIRSH_BIN="${tmp}/bin/virsh" IP_BIN="${tmp}/bin/ip" IPTABLES_BIN="${tmp}/bin/iptables" \
        MOCK_IPTABLES_STATE="${tmp}/rules" MOCK_IPTABLES_LOG="${tmp}/iptables.log" \
        MOCK_VIRSH_LIST_FAIL="${MOCK_VIRSH_LIST_FAIL:-0}" MOCK_VIRSH_XML_FAIL="${MOCK_VIRSH_XML_FAIL:-}" \
        MOCK_IP_ADDRESS_FAIL="${MOCK_IP_ADDRESS_FAIL:-0}" \
        DOCKER_LIBVIRT_FORWARDING_LOCK="${tmp}/lock" "${helper}" >/dev/null 2>&1; then
        echo "helper must fail on ${failure} discovery error" >&2
        exit 1
    fi
    unset MOCK_VIRSH_LIST_FAIL MOCK_VIRSH_XML_FAIL MOCK_IP_ADDRESS_FAIL
done

: > "${tmp}/rules"
: > "${tmp}/iptables.log"
if NAT_SCENARIO=default MOCK_DOCKER_USER_AVAILABLE=0 \
    VIRSH_BIN="${tmp}/bin/virsh" IP_BIN="${tmp}/bin/ip" IPTABLES_BIN="${tmp}/bin/iptables" \
    MOCK_IPTABLES_STATE="${tmp}/rules" MOCK_IPTABLES_LOG="${tmp}/iptables.log" \
    DOCKER_LIBVIRT_FORWARDING_LOCK="${tmp}/lock" "${helper}"; then
    echo "helper must fail when Docker has not created DOCKER-USER" >&2
    exit 1
fi
[[ ! -s "${tmp}/rules" ]]
# Lock hardening (HP-8/F3): the lock lives in a root-only file, never on the
# world-readable helper. The override only moves the path; creation and the
# read-only fd are the same code as production.
install -m 0755 /dev/stdin "${tmp}/bin/iptables-fdprobe" <<'EOF2'
#!/usr/bin/env bash
flags=$(awk '/^flags:/ { print $2 }' /proc/self/fdinfo/9 2>/dev/null || true)
printf '%s\n' "${flags:-none}" >> "${MOCK_FD_LOG:?}"
exec "$(dirname "$0")/iptables" "$@"
EOF2
rm -f "${tmp}/lock"
: > "${tmp}/rules"
: > "${tmp}/iptables.log"
: > "${tmp}/fd.log"
NAT_SCENARIO=default VIRSH_BIN="${tmp}/bin/virsh" IP_BIN="${tmp}/bin/ip" \
    IPTABLES_BIN="${tmp}/bin/iptables-fdprobe" MOCK_FD_LOG="${tmp}/fd.log" \
    MOCK_IPTABLES_STATE="${tmp}/rules" MOCK_IPTABLES_LOG="${tmp}/iptables.log" \
    DOCKER_LIBVIRT_FORWARDING_LOCK="${tmp}/lock" "${helper}"
[[ -s "${tmp}/fd.log" ]]
[[ "$(stat -c %a "${tmp}/lock")" == 600 ]] || { echo "lock file must be created mode 0600" >&2; exit 1; }
while IFS= read -r flags; do
    [[ "${flags}" != none ]] || continue
    (( (8#${flags} & 3) == 0 )) || { echo "child inherited a writable fd 9" >&2; exit 1; }
done < "${tmp}/fd.log"
grep -qv '^none$' "${tmp}/fd.log" || { echo "fd 9 not inherited; probe is vacuous" >&2; exit 1; }

# Holding a lock on the (world-readable) helper itself must not stall it.
helper_copy="${tmp}/helper-copy"
install -m 0755 "${helper}" "${helper_copy}"
: > "${tmp}/rules"
: > "${tmp}/iptables.log"
rm -f "${tmp}/self-held"
# shellcheck disable=SC2016 # The child shell expands its positional argument.
flock "${helper_copy}" bash -c 'touch "$1"; sleep 5' _ "${tmp}/self-held" &
lock_holder=$!
while [[ ! -e "${tmp}/self-held" ]]; do sleep 0.01; done
NAT_SCENARIO=default VIRSH_BIN="${tmp}/bin/virsh" IP_BIN="${tmp}/bin/ip" \
    IPTABLES_BIN="${tmp}/bin/iptables" \
    MOCK_IPTABLES_STATE="${tmp}/rules" MOCK_IPTABLES_LOG="${tmp}/iptables.log" \
    DOCKER_LIBVIRT_FORWARDING_LOCK="${tmp}/lock" timeout 4 "${helper_copy}" \
    || { echo "a lock on the helper file must not block reconciliation" >&2; exit 1; }
kill "${lock_holder}" 2>/dev/null || true
wait "${lock_holder}" 2>/dev/null || true
grep -Fqx -- "${rule_outbound}" "${tmp}/rules" || { echo "rules missing while helper file was locked" >&2; exit 1; }

# Production default: a root-only /run path, not the helper file.
# shellcheck disable=SC2016 # Literal helper source text.
grep -qx 'lock_path=${DOCKER_LIBVIRT_FORWARDING_LOCK:-/run/docker-libvirt-forwarding.lock}' "${helper}" \
    || { echo "default lock path must be /run/docker-libvirt-forwarding.lock" >&2; exit 1; }
! grep -q 'BASH_SOURCE' "${helper}" || { echo "helper must not lock itself" >&2; exit 1; }

# Unusable lock path: fail safe (exit 1, no rules), never hang.
: > "${tmp}/rules"
if NAT_SCENARIO=default VIRSH_BIN="${tmp}/bin/virsh" IP_BIN="${tmp}/bin/ip" \
    IPTABLES_BIN="${tmp}/bin/iptables" MOCK_IPTABLES_STATE="${tmp}/rules" MOCK_IPTABLES_LOG="${tmp}/iptables.log" \
    DOCKER_LIBVIRT_FORWARDING_LOCK="${tmp}/no-such-dir/lock" timeout 4 "${helper}" 2>"${tmp}/err.log"; then
    echo "helper must fail when the lock cannot be created" >&2; exit 1
fi
grep -qF 'unable to open lock file' "${tmp}/err.log" || { echo "lock failure not reported" >&2; exit 1; }
[[ ! -s "${tmp}/rules" ]]

# A wildcard-looking bridge name must never reach iptables.
: > "${tmp}/rules"
: > "${tmp}/iptables.log"
run_helper plus 2>"${tmp}/err.log"
[[ ! -s "${tmp}/rules" ]] || { echo "wildcard bridge produced rules" >&2; exit 1; }
grep -qF 'ignoring bridge with unexpected name' "${tmp}/err.log" || { echo "wildcard bridge not reported" >&2; exit 1; }

# Stale pruning: a valid stale pair is removed; helper-prefixed rules with a
# malformed comment shape are left alone and do not stop later deletions.
stale_ok='bazzite-tower-libvirt-forwarding:virbr7:192.168.7.0/24:wlp9s0f0'
stale_space='"bazzite-tower-libvirt-forwarding:virbr8:192.168.8.0/24:wlp9s0f0 extra"'
stale_shape='bazzite-tower-libvirt-forwarding:virbr9:not-a-cidr!:wlp9s0f0'
stale_suffix='bazzite-tower-libvirt-forwarding:virbr5:192.168.5.0/24:wlp9s0f0:extra'
seed_stale() {
    {
        printf '%s\n' "-i virbr8 -o wlp9s0f0 -m comment --comment ${stale_space} -j ACCEPT"
        printf '%s\n' "-i virbr9 -o wlp9s0f0 -m comment --comment ${stale_shape} -j ACCEPT"
        printf '%s\n' "-i virbr5 -o wlp9s0f0 -m comment --comment ${stale_suffix} -j ACCEPT"
        printf '%s\n' "-i virbr7 -o wlp9s0f0 -s 192.168.7.0/24 -m comment --comment ${stale_ok} -j ACCEPT"
        printf '%s\n' "-i virbr6 -o wlp9s0f0 -s 192.168.6.0/24 -m comment --comment bazzite-tower-libvirt-forwarding:virbr6:192.168.6.0/24:wlp9s0f0 -j ACCEPT"
    } > "${tmp}/rules"
    : > "${tmp}/iptables.log"
}
seed_stale
run_helper default
grep -qF -- "${stale_space}" "${tmp}/rules" || { echo "malformed (space) comment rule was deleted" >&2; exit 1; }
grep -qF -- "${stale_shape}" "${tmp}/rules" || { echo "malformed (shape) comment rule was deleted" >&2; exit 1; }
grep -qF -- "${stale_suffix}" "${tmp}/rules" || { echo "malformed (suffix) comment rule was deleted" >&2; exit 1; }
! grep -qF -- ":virbr7:" "${tmp}/rules" || { echo "valid stale rule was not pruned" >&2; exit 1; }
! grep -qF -- ":virbr6:" "${tmp}/rules" || { echo "second valid stale rule was not pruned" >&2; exit 1; }
grep -Fqx -- "${rule_outbound}" "${tmp}/rules" || { echo "desired rule missing after pruning" >&2; exit 1; }

# One failing deletion is reported, later deletions still run, and the exit is 1.
seed_stale
rc=0
MOCK_IPTABLES_FAIL_DELETE=virbr7 run_helper default 2>"${tmp}/err.log" || rc=$?
[[ ${rc} -eq 1 ]] || { echo "failed deletion must exit 1 (got ${rc})" >&2; exit 1; }
grep -qF 'failed to delete stale rule' "${tmp}/err.log" || { echo "failed deletion not reported" >&2; exit 1; }
grep -qF -- ":virbr7:" "${tmp}/rules" || { echo "failing rule unexpectedly removed" >&2; exit 1; }
! grep -qF -- ":virbr6:" "${tmp}/rules" || { echo "deletion loop aborted after one failure" >&2; exit 1; }

# Real iptables -S quotes comments: a legitimately stale quoted rule is pruned.
printf '%s\n' "-i virbr7 -o wlp9s0f0 -s 192.168.7.0/24 -m comment --comment ${stale_ok} -j ACCEPT" > "${tmp}/rules"
: > "${tmp}/iptables.log"
MOCK_IPTABLES_QUOTE=1 run_helper default
! grep -qF -- ":virbr7:" "${tmp}/rules" || { echo "quoted stale rule was not pruned" >&2; exit 1; }
grep -Fqx -- "${rule_outbound}" "${tmp}/rules" || { echo "desired rule missing with quoted -S output" >&2; exit 1; }

# A default-route interface with a disallowed name aborts before any rule.
: > "${tmp}/rules"
: > "${tmp}/iptables.log"
rc=0
MOCK_IP_ROUTE_DEV='wan+' run_helper default 2>"${tmp}/err.log" || rc=$?
[[ ${rc} -eq 1 ]] || { echo "wildcard uplink must exit 1 (got ${rc})" >&2; exit 1; }
grep -qF 'default-route interface has an unexpected name' "${tmp}/err.log" || { echo "wildcard uplink not reported" >&2; exit 1; }
[[ ! -s "${tmp}/rules" ]] || { echo "wildcard uplink created rules" >&2; exit 1; }
# An allowed, unusual-but-valid uplink name still works.
: > "${tmp}/rules"
MOCK_IP_ROUTE_DEV='eth0.100' run_helper default
grep -qF -- 'bazzite-tower-libvirt-forwarding:virbr0:192.168.122.0/24:eth0.100' "${tmp}/rules" || { echo "valid uplink name produced no rules" >&2; exit 1; }

# A failed discovery or insert is an error, and existing good rules are left alone: a
# partial desired state must never prune them.
: > "${tmp}/rules"
: > "${tmp}/iptables.log"
run_helper multi
cp "${tmp}/rules" "${tmp}/rules.good"
for failure in MOCK_VIRSH_LIST_FAIL=1 MOCK_VIRSH_XML_FAIL=default MOCK_VIRSH_XML_BAD=default \
    MOCK_IP_ADDRESS_FAIL=1 MOCK_IP_ROUTE_FAIL=1; do
    cp "${tmp}/rules.good" "${tmp}/rules"
    : > "${tmp}/iptables.log"
    rc=0
    # shellcheck disable=SC2163 # ${failure} is NAME=value, exported as written.
    (export "${failure}"; run_helper multi) >/dev/null 2>&1 || rc=$?
    [[ ${rc} -ne 0 ]] || { echo "${failure} must be an error" >&2; exit 1; }
    cmp -s "${tmp}/rules" "${tmp}/rules.good" || { echo "${failure} changed existing rules" >&2; exit 1; }
    ! grep -q '^-D ' "${tmp}/iptables.log" || { echo "${failure} deleted rules" >&2; exit 1; }
done
: > "${tmp}/rules"
: > "${tmp}/iptables.log"
rc=0
MOCK_IPTABLES_FAIL_INSERT=1 run_helper default >/dev/null 2>&1 || rc=$?
[[ ${rc} -ne 0 ]] || { echo "a failed rule insert must be an error" >&2; exit 1; }

# A lock that cannot be taken in time stops the run before any rule is touched.
install -d "${tmp}/noflock"
install -m 0755 /dev/stdin "${tmp}/noflock/flock" <<'NOFLOCK'
#!/usr/bin/env bash
exit 1
NOFLOCK
: > "${tmp}/rules"
: > "${tmp}/iptables.log"
rc=0
PATH="${tmp}/noflock:${PATH}" run_helper default 2>"${tmp}/err.log" || rc=$?
[[ ${rc} -eq 1 ]] || { echo "lock timeout must exit 1 (got ${rc})" >&2; exit 1; }
grep -qF 'timed out acquiring reconciliation lock' "${tmp}/err.log" || { echo "lock timeout not reported" >&2; exit 1; }
[[ ! -s "${tmp}/iptables.log" && ! -s "${tmp}/rules" ]] || { echo "rules touched without the lock" >&2; exit 1; }

echo "docker/libvirt forwarding mock contracts: pass"
