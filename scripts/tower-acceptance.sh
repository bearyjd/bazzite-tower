#!/usr/bin/env bash
# tower-acceptance.sh — read-only, no-sudo record of the laptop's booted and
# staged images and of daemon and bridge health. See docs/RUNBOOK.md,
# "System daemon evidence checks". Run it on the host, not in a container.
#
# Writes nothing, starts nothing and prints no log or journal lines. Anything
# that cannot be read is UNKNOWN, never PASS.
#
# Exit status: 0 every automated check passed; 1 at least one FAIL; 2 no FAIL
# but at least one UNKNOWN or WARN; 64 usage. Without root the eBPF runtime
# check is UNKNOWN, and with root the GUI check is, so no single run exits 0.
#
# TOWER_ACCEPTANCE_ROOT prefixes the files and helpers read here (tests only).
set -uo pipefail

if (($#)); then
    echo "usage: tower-acceptance.sh (no arguments)" >&2
    exit 64
fi

root=${TOWER_ACCEPTANCE_ROOT:-}
fails=0 unknowns=0 warns=0

info() { printf 'INFO     %s\n' "$*"; }
pass() { printf 'PASS     %s\n' "$*"; }
fail() { printf 'FAIL     %s\n' "$*"; fails=$((fails + 1)); }
warn() { printf 'WARN     %s\n' "$*"; warns=$((warns + 1)); }
unknown() { printf 'UNKNOWN  %s\n' "$*"; unknowns=$((unknowns + 1)); }

# First line of a helper's output, printable characters only, bounded.
first_line() {
    local line=${1%%$'\n'*}
    line=${line//[^[:print:]]/?}
    printf '%s' "${line:0:240}"
}

[[ -n $root ]] && echo "TEST ROOT ${root}: this output is not evidence about any machine"

if [[ -e $root/run/.containerenv || -e $root/.dockerenv ]]; then
    unknown "running inside a container, which does not describe the laptop; run this on the host"
    exit 2
fi

echo "== Images"
digest_pattern='^sha256:[0-9a-f]{64}$'
# One line per booted/staged deployment: state, digest, version, image reference.
# shellcheck disable=SC2016 # $state is a jq variable
deployment_filter='
    if (.deployments | type) != "array" then error("no deployments") else . end
    | .deployments[]
    | (if .booted == true then "booted" elif .staged == true then "staged" else empty end) as $state
    | [$state,
       (.["container-image-reference-digest"] // .["base-commit-meta"]["ostree.manifest-digest"] // "-"),
       (.version // "-"),
       (.["container-image-reference"] // "-")]
    | @tsv'
if ! status=$(timeout 60 rpm-ostree status --json 2>/dev/null); then
    unknown "booted and staged images: rpm-ostree status failed or is unavailable"
# The status document is far larger than one argument may be: pipe it.
elif ! deployments=$(printf '%s' "$status" | jq -r "$deployment_filter" 2>/dev/null); then
    unknown "booted and staged images: rpm-ostree status output was not understood"
else
    booted=0 staged=0
    while IFS=$'\t' read -r state digest version reference; do
        case $state in
            booted) booted=$((booted + 1)) ;;
            staged) staged=$((staged + 1)) ;;
            *) continue ;;
        esac
        if [[ $digest =~ $digest_pattern ]]; then
            info "$state image $digest version $version ($reference)"
        else
            unknown "$state image digest is not reported (version $version, $reference)"
        fi
    done <<<"$deployments"
    ((booted == 1)) || unknown "expected one booted deployment, found $booted"
    case $staged in
        0) info "staged image: none" ;;
        1) info "a staged image is not running yet: everything below describes the booted one" ;;
        *) unknown "expected at most one staged deployment, found $staged" ;;
    esac
fi
info "kernel $(uname -r)"

echo "== Revisions"
profile=
if [[ -r $root/usr/share/bazzite-tower/snitchwatch-bridge-profile ]]; then
    profile=$(<"$root/usr/share/bazzite-tower/snitchwatch-bridge-profile")
fi
case $profile in
    system) pass "image Snitchwatch profile is system" ;;
    '') unknown "image Snitchwatch profile cannot be read" ;;
    *) fail "image Snitchwatch profile is '$(first_line "$profile")'; these checks apply to the system profile" ;;
esac

record() { # label, file, jq path
    local value
    if value=$(jq -er "$3 | strings" "$root$2" 2>/dev/null); then
        info "$1 $(first_line "$value")"
    else
        unknown "$1: cannot read $2"
    fi
}
bridge_manifest=/usr/share/snitchwatch/system-bridge-manifest.json
daemon_manifest=/usr/share/snitchwatch/system-daemon-manifest.json
record "bridge source commit" "$bridge_manifest" .source.commit
record "daemon source commit" "$daemon_manifest" .source.commit
record "daemon patch sha256" "$daemon_manifest" .patch.sha256

# Root's flatpak does not see the desktop user's installs.
if [[ $(id -u 2>/dev/null) == 0 ]]; then
    unknown "GUI Flatpak revisions: run without sudo to read the desktop user's installs"
elif flatpaks=$(timeout 30 flatpak list --app --columns=application,branch,active 2>/dev/null); then
    gui=0
    while read -r application branch commit; do
        [[ $application == org.snitchwatch.Snitchwatch ]] || continue
        info "GUI Flatpak installed: branch $branch commit $commit"
        gui=$((gui + 1))
    done <<<"$flatpaks"
    ((gui)) || info "GUI Flatpak installed: none"
else
    unknown "GUI Flatpak revisions: flatpak list failed or is unavailable"
fi

echo "== Installed files"
verify_installed() { # label, helper, jq condition on its JSON result
    local path=$root/usr/libexec/snitchwatch/$2 output rc
    if [[ ! -r $path ]]; then
        unknown "$1: verifier $2 is not readable"
        return
    fi
    output=$(timeout 120 python3 -I "$path" --root "${root:-/}" 2>&1)
    rc=$?
    if ((rc == 0)); then
        if printf '%s' "$output" | jq -e "$3" >/dev/null 2>&1; then
            pass "$1 matches its manifest and pins"
        else
            unknown "$1: verifier exited 0 without the expected result"
        fi
    elif ((rc >= 124)) || [[ $output == *'[Errno 13]'* ]]; then
        unknown "$1: verifier could not run or read (status $rc): $(first_line "$output")"
    else
        fail "$1: verifier refused (status $rc): $(first_line "$output")"
    fi
}
verify_installed "installed bridge" verify-system-manifest.py '.profile == "system"'
verify_installed "installed daemon" verify-system-daemon.py '.profile == "system" and .installedBinaryChecked == true'

echo "== Units"
check_unit() { # unit
    local unit=$1 output key value
    local -A prop=()
    if ! output=$(timeout 30 systemctl show "$unit" -p LoadState -p ActiveState -p SubState \
        -p Result -p NRestarts -p UnitFileState 2>/dev/null); then
        unknown "$unit: systemctl show failed or is unavailable"
        return
    fi
    while IFS='=' read -r key value; do
        [[ -n $key ]] && prop[$key]=$value
    done <<<"$output"
    local state="load=${prop[LoadState]:-?} active=${prop[ActiveState]:-?}/${prop[SubState]:-?} result=${prop[Result]:-?}"
    if [[ -z ${prop[LoadState]:-} || -z ${prop[ActiveState]:-} ]]; then
        unknown "$unit: systemctl reported no state"
    elif [[ ${prop[LoadState]} != loaded || ${prop[ActiveState]} != active ]]; then
        fail "$unit: $state"
    elif [[ -z ${prop[Result]:-} || -z ${prop[SubState]:-} ]]; then
        unknown "$unit: $state"
    elif [[ ${prop[Result]} != success ]]; then
        fail "$unit: $state"
    elif [[ $unit == *.socket ]]; then
        case ${prop[UnitFileState]:-} in
            enabled) pass "$unit: $state enabled" ;;
            '') unknown "$unit: enablement not reported" ;;
            *) fail "$unit: not persistently enabled (${prop[UnitFileState]})" ;;
        esac
    elif [[ ${prop[SubState]} != running ]]; then
        fail "$unit: $state"
    elif [[ ! ${prop[NRestarts]:-} =~ ^[0-9]+$ ]]; then
        unknown "$unit: restart count not reported"
    elif ((prop[NRestarts] != 0)); then
        fail "$unit: systemd automatic restart count is ${prop[NRestarts]}; $state"
    elif [[ $unit == opensnitch.service && -z ${prop[UnitFileState]:-} ]]; then
        unknown "$unit: enablement not reported"
    elif [[ $unit == opensnitch.service && ${prop[UnitFileState]} != enabled ]]; then
        fail "$unit: not persistently enabled (${prop[UnitFileState]})"
    else
        pass "$unit: $state restarts=0"
    fi
}
check_unit opensnitch.service
check_unit snitchwatch-system-bridge.service
check_unit snitchwatch-system-bridge-grpc.socket
check_unit snitchwatch-system-bridge-gui.socket

echo "== Daemon to bridge"
# Socket activation looks healthy with no peer; only a root process can connect here.
socket=/run/snitchwatch/opensnitchd.sock
if ! peers=$(timeout 30 ss -xH state established src "$socket" 2>/dev/null); then
    unknown "connection on $socket: ss failed or is unavailable"
elif [[ $peers == *"$socket"* ]]; then
    pass "a client is connected to $socket (does not prove the stream is healthy)"
else
    fail "no established connection on $socket"
fi

echo "== Policy"
config=$root/etc/opensnitchd/default-config.json
if policy=$(jq -er '"DefaultAction=\(.DefaultAction | strings) ProcMonitorMethod=\(.ProcMonitorMethod | strings)"' "$config" 2>/dev/null); then
    info "on-disk daemon config: $(first_line "$policy")"
else
    unknown "on-disk daemon config cannot be read"
fi

# The snapshot is display data; docs/RUNBOOK.md gives these reading rules.
snapshot=$root/run/snitchwatch/deny-status.json
boot_id=
[[ -r $root/proc/sys/kernel/random/boot_id ]] && boot_id=$(<"$root/proc/sys/kernel/random/boot_id")
if ! deny=$(jq -er 'select((.pending | type) == "boolean" and (.expired | type) == "boolean")
        | "\(.bootId | strings) \(.pending) \(.expired) \(.defaultAction)"' "$snapshot" 2>/dev/null); then
    unknown "deny status snapshot is missing or unreadable"
else
    read -r snapshot_boot pending expired action <<<"$deny"
    if [[ -z $boot_id || $snapshot_boot != "$boot_id" ]]; then
        unknown "deny status snapshot is not from this boot"
    elif [[ $expired == true ]]; then
        fail "deny trial expired but is still pending; see: ujust snitchwatch-deny off"
    elif [[ $pending == true ]]; then
        unknown "a deny trial is pending"
    else
        info "deny status: defaultAction=$(first_line "$action"), no trial pending"
    fi
fi

echo "== eBPF runtime"
ebpf=$root/usr/libexec/bazzite-tower-opensnitch-ebpf-check
if [[ $(id -u 2>/dev/null) != 0 ]]; then
    unknown "eBPF runtime needs root (manual step below)"
elif [[ ! -x $ebpf ]]; then
    unknown "eBPF runtime: $ebpf is unavailable"
else
    output=$(timeout 60 "$ebpf" --runtime 2>&1)
    rc=$?
    # Only the final RESULT line counts.
    result=${output##*$'\n'}
    case "$rc:$result" in
        "0:RESULT: PASS: "*) pass "eBPF runtime: $(first_line "${result#RESULT: PASS: }")" ;;
        "0:RESULT: WARN: "*) warn "eBPF runtime: $(first_line "${result#RESULT: WARN: }")" ;;
        "1:RESULT: FAIL: "*) fail "eBPF runtime: $(first_line "${result#RESULT: FAIL: }")" ;;
        *) unknown "eBPF runtime: no usable RESULT line (status $rc)" ;;
    esac
fi

cat <<'EOF'
== Manual steps (not checked by this script)
Root checks, run by the owner:
  sudo /usr/libexec/bazzite-tower-opensnitch-ebpf-check --runtime
  sudo /usr/libexec/bazzite-tower-snitchwatch-readiness
docs/RUNBOOK.md says to run the evidence checks below on a disposable Tower VM
with matching daemon, bridge and GUI builds, not on the laptop in daily use.
They need the daemon's negotiated evidence support, which this script does not
determine.
  [ ] Refused list update: refuse an update to a confined test list; the log and
      both Blocklists and Daemon Health show the aggregate warning.
  [ ] Rule edit, same count: change a test rule's action on disk; Rules updates
      without a bridge restart and the warning stays. Check create and remove.
  [ ] Recovery: reload valid list contents; both warnings clear. Repeat the
      refusal and disconnect; both views drop the old session's evidence.
  [ ] Reconnect: with a monitor fallback alert active, reconnect the same daemon
      after more than 3 s; the alert returns when its stream is current.
  [ ] Replacement: overlap old and new streams; the old alert does not transfer
      and the replacement's startup alert survives. Untagged alerts do not
      overwrite a tagged stream. After a diagnostics recheck, old fallback
      evidence stays cleared on reconnect.
EOF

printf '== Summary: %d FAIL, %d UNKNOWN, %d WARN\n' "$fails" "$unknowns" "$warns"
((fails)) && exit 1
((unknowns || warns)) && exit 2
exit 0
