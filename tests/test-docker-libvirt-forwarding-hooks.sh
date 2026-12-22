#!/usr/bin/env bash
# Static contracts for the Docker/libvirt forwarding triggers: a systemd path
# unit (not a libvirt hook, which virtnetworkd_t cannot exec under SELinux),
# a self-heal timer, the NetworkManager dispatcher, and the Docker drop-in.
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
sys="${repo_root}/system_files"
path_unit="${sys}/usr/lib/systemd/system/docker-libvirt-forwarding.path"
service="${sys}/usr/lib/systemd/system/docker-libvirt-forwarding.service"
timer="${sys}/usr/lib/systemd/system/docker-libvirt-forwarding.timer"
dispatcher="${sys}/etc/NetworkManager/dispatcher.d/90-docker-libvirt-forwarding"
dropin="${sys}/etc/systemd/system/docker.service.d/libvirt-forwarding.conf"
services_script="${repo_root}/build_files/build.d/60-libvirt-services.sh"
helper_path=/usr/local/libexec/docker-libvirt-forwarding

# expect <file> <grep-mode> <pattern> <message>: fail with a distinct message.
expect() {
    local file="$1" mode="$2" pattern="$3" msg="$4"
    grep "${mode}" -- "${pattern}" "${file}" >/dev/null 2>&1 || { echo "FAIL: ${msg}" >&2; exit 1; }
}
# expect_in <file> <section> <exact-line> <message>: systemd ignores a directive placed
# in the wrong section, so the line must be under that header.
expect_in() {
    awk -v section="[$2]" -v want="$3" '
        /^\[/ { current = $0 }
        current == section && $0 == want { found = 1 }
        END { exit !found }' "$1" || { echo "FAIL: $4 (under [$2])" >&2; exit 1; }
}
# expect_count <file> <exact-line> <n> <message>
expect_count() {
    local n
    n=$(grep -cxF -- "$2" "$1" || true)
    [[ "${n}" -eq "$3" ]] || { echo "FAIL: $4 (found ${n}, want $3)" >&2; exit 1; }
}

bash -n "${dispatcher}" || { echo "FAIL: dispatcher has a syntax error" >&2; exit 1; }
[[ ! -e "${sys}/etc/libvirt/hooks/network" ]] || { echo "FAIL: libvirt network hook must not ship" >&2; exit 1; }

expect "${path_unit}" -qx 'PathChanged=/run/libvirt/network' "path unit must watch /run/libvirt/network"
expect "${path_unit}" -qx 'Unit=docker-libvirt-forwarding.service' "path unit must activate the service"
expect "${path_unit}" -qx 'TriggerLimitIntervalSec=10s' "path unit needs TriggerLimitIntervalSec=10s"
expect "${path_unit}" -qx 'TriggerLimitBurst=1000' "path unit needs TriggerLimitBurst=1000"
expect "${path_unit}" -qx 'WantedBy=multi-user.target' "path unit must be WantedBy multi-user.target"

expect "${service}" -qx 'Type=oneshot' "service must be Type=oneshot"
expect "${service}" -qx 'StartLimitIntervalSec=0' "service must disable the start rate limit"
expect "${service}" -qx 'ExecCondition=/usr/bin/systemctl is-active --quiet docker.service' "service must be conditioned on docker.service"
expect "${service}" -qF "ExecCondition=/bin/sh -c 'case \"\$(/usr/bin/systemctl show -P ActiveState virtnetworkd.service)\" in active|activating|reloading) exit 0;; *) exit 1;; esac'" "service must be conditioned on virtnetworkd ActiveState active|activating|reloading"
expect "${service}" -qx 'ExecStartPre=/usr/bin/sleep 1' "service must settle with ExecStartPre sleep 1"
expect "${service}" -qx "ExecStart=${helper_path}" "service ExecStart must be the helper"
expect "${service}" -qx 'ExecStartPost=/usr/bin/sleep 2' "service needs ExecStartPost sleep 2"
expect "${service}" -qx "ExecStartPost=${helper_path}" "service needs a second-pass helper ExecStartPost"
expect "${service}" -qx 'UnsetEnvironment=VIRSH_BIN IP_BIN IPTABLES_BIN PYTHON_BIN DOCKER_LIBVIRT_FORWARDING_LOCK' "service must UnsetEnvironment the test overrides"

expect "${timer}" -qx 'OnBootSec=2min' "timer needs OnBootSec=2min"
expect "${timer}" -qx 'OnUnitInactiveSec=10min' "timer needs OnUnitInactiveSec=10min"
expect "${timer}" -qx 'Unit=docker-libvirt-forwarding.service' "timer must activate the service"
expect "${timer}" -qx 'WantedBy=timers.target' "timer must be WantedBy timers.target"

expect_count "${services_script}" 'systemctl enable docker-libvirt-forwarding.path' 1 "60-libvirt-services.sh must enable the path unit"
expect_count "${services_script}" 'systemctl enable docker-libvirt-forwarding.timer' 1 "60-libvirt-services.sh must enable the timer"

expect "${dropin}" -qx "ExecStartPost=-${helper_path}" "Docker drop-in must still run the helper"
expect "${dispatcher}" -Eq 'up\|down\|dhcp4-change\|dhcp6-change\|connectivity-change\|vpn-up\|vpn-down\|reapply' "dispatcher must cover route/VPN/reapply events"
expect "${dispatcher}" -qF 'systemctl is-active --quiet docker.service' "dispatcher must check docker.service"
expect "${dispatcher}" -qF "${helper_path} >/dev/null 2>&1 &" "dispatcher must run the helper asynchronously"
expect "${dispatcher}" -qx 'exit 0' "dispatcher must always exit 0"
expect_in "${path_unit}" Path 'PathChanged=/run/libvirt/network' "path watch"
expect_in "${path_unit}" Path 'Unit=docker-libvirt-forwarding.service' "path target"
expect_in "${path_unit}" Path 'TriggerLimitIntervalSec=10s' "path trigger interval"
expect_in "${path_unit}" Path 'TriggerLimitBurst=1000' "path trigger burst"
expect_in "${path_unit}" Install 'WantedBy=multi-user.target' "path install target"
expect_in "${service}" Unit 'StartLimitIntervalSec=0' "service start rate limit"
expect_in "${service}" Service 'Type=oneshot' "service type"
expect_in "${service}" Service "ExecStart=${helper_path}" "service ExecStart"
expect_in "${service}" Service "ExecStartPost=${helper_path}" "service second pass"
expect_in "${service}" Service 'UnsetEnvironment=VIRSH_BIN IP_BIN IPTABLES_BIN PYTHON_BIN DOCKER_LIBVIRT_FORWARDING_LOCK' "service UnsetEnvironment"
expect_in "${timer}" Timer 'OnBootSec=2min' "timer boot delay"
expect_in "${timer}" Timer 'OnUnitInactiveSec=10min' "timer period"
expect_in "${timer}" Timer 'Unit=docker-libvirt-forwarding.service' "timer target"
expect_in "${timer}" Install 'WantedBy=timers.target' "timer install target"
# The drop-in is exactly one best-effort hook: a second, unprefixed one would fail docker.service.
[[ "$(grep -Ev '^[[:space:]]*(#|$)' "${dropin}")" == "$(printf '[Service]\nExecStartPost=-%s' "${helper_path}")" ]] \
    || { echo "FAIL: Docker drop-in must hold only [Service] and ExecStartPost=-${helper_path}" >&2; exit 1; }

# Run the dispatcher itself, with a stub systemctl and the helper path pointed at a stub.
[[ -x "${dispatcher}" ]] || { echo "FAIL: NetworkManager only runs an executable dispatcher" >&2; exit 1; }
tmp=$(mktemp -d)
trap 'rm -rf "${tmp}"' EXIT
mkdir "${tmp}/bin"
cat > "${tmp}/bin/systemctl" <<STUB
#!/usr/bin/env bash
echo "\$*" >> "${tmp}/systemctl.log"
[ ! -e "${tmp}/docker-down" ]
STUB
cat > "${tmp}/helper" <<STUB
#!/usr/bin/env bash
touch "${tmp}/ran"
exit 1
STUB
chmod +x "${tmp}/bin/systemctl" "${tmp}/helper"
sed "s|${helper_path}|${tmp}/helper|g" "${dispatcher}" > "${tmp}/dispatcher"
dispatch() {
    rm -f "${tmp}/ran" "${tmp}/systemctl.log"
    PATH="${tmp}/bin:${PATH}" bash "${tmp}/dispatcher" eth0 "$1" \
        || { echo "FAIL: dispatcher failed network activation for '$1'" >&2; exit 1; }
}
# The helper runs in the background: poll for it, and give a wrong run time to show.
ran() { for _ in $(seq 100); do [[ -e "${tmp}/ran" ]] && return 0; sleep 0.05; done; return 1; }
for event in up down dhcp4-change dhcp6-change connectivity-change vpn-up vpn-down reapply; do
    dispatch "${event}"
    ran || { echo "FAIL: dispatcher did not run the helper on ${event}" >&2; exit 1; }
    [[ "$(cat "${tmp}/systemctl.log")" == 'is-active --quiet docker.service' ]] \
        || { echo "FAIL: dispatcher asked systemctl something else" >&2; exit 1; }
done
for event in pre-up pre-down hostname dns-change ''; do
    dispatch "${event}"
    [[ ! -e "${tmp}/systemctl.log" ]] || { echo "FAIL: dispatcher acted on '${event}'" >&2; exit 1; }
done
touch "${tmp}/docker-down"
dispatch up
sleep 0.5
[[ ! -e "${tmp}/ran" ]] || { echo "FAIL: dispatcher ran the helper with Docker stopped" >&2; exit 1; }
echo "docker/libvirt forwarding trigger contracts: pass"
