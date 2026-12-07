#!/usr/bin/env bash
set -euo pipefail

# Reject invalid combinations before any downloads or package transactions.
bash "$(dirname "${BASH_SOURCE[0]}")/../firewall/snitchwatch-system-mode.sh"
install -d -m 0755 /usr/share/bazzite-tower
printf '%s\n' "${SNITCHWATCH_BRIDGE:-system}" > /usr/share/bazzite-tower/snitchwatch-bridge-profile

# ── Application firewall ─────────────────────────────────────────────────────
# ── none: omit OpenSnitch and Snitchwatch, retain upstream firewalld ────────────
# `COPY system_files/` is shared by every profile, so the OpenSnitch/Snitchwatch
# files it brings in are removed here instead. Plain `rm` without -f or
# `|| true`: a path that is already gone means system_files/ drifted from this
# list, and that must fail the build rather than ship a half-stripped image.
# tests/test-firewall-none.py pins this list to a scan of system_files/.
if [[ "${FIREWALL_DAEMON:-opensnitch}" == "none" ]]; then
    rm \
        /usr/lib/systemd/system/bazzite-tower-snitchwatch-deny-guard.service \
        /usr/lib/systemd/system/bazzite-tower-snitchwatch-deny-status.service \
        /usr/lib/systemd/system/opensnitch.service.d/bazzite-tower-snitchwatch-deny-guard.conf \
        /usr/libexec/bazzite-tower-opensnitch-ebpf-check \
        /usr/libexec/bazzite-tower-opensnitch-readiness \
        /usr/libexec/bazzite-tower-snitchwatch-common.py \
        /usr/libexec/bazzite-tower-snitchwatch-deny \
        /usr/libexec/bazzite-tower-snitchwatch-migrate \
        /usr/libexec/bazzite-tower-snitchwatch-readiness \
        /usr/libexec/bazzite-tower-snitchwatch-resources \
        /usr/share/bazzite-tower/opensnitchd-default-config.json \
        /usr/share/bazzite-tower/opensnitchd-system-bridge-config.json
    rmdir /usr/lib/systemd/system/opensnitch.service.d

    # The ujust recipes for the removed helpers live in the shared 60-custom.just
    # between these markers; a missing marker means the recipes drifted, so fail.
    just_file=/usr/share/ublue-os/just/60-custom.just
    grep -qxF '# BEGIN snitchwatch' "${just_file}"
    grep -qxF '# END snitchwatch' "${just_file}"
    sed -i '/^# BEGIN snitchwatch$/,/^# END snitchwatch$/d' "${just_file}"
    if grep -qiE 'snitch|opensnitch' "${just_file}"; then
        echo "${just_file} still mentions snitchwatch/opensnitch after stripping." >&2
        exit 1
    fi

    printf '%s\n' none > /usr/share/bazzite-tower/firewall-daemon
    exit 0
fi

# ── OpenSnitch: interactive application firewall ──────────────────────────────
# The upstream v1.8.0 RPM supplies the service and ancillary files.
# Its daemon and eBPF objects are replaced by the verified system builds.
# Runtime deps must be installed explicitly: the rpm2cpio extraction below
# bypasses RPM dependency resolution entirely, so nothing pulls in what
# opensnitchd's ELF headers ask for. `libnetfilter_queue.so.1` is a hard
# DT_NEEDED of /usr/bin/opensnitchd and is NOT in the pinned base
# (verified against the pinned base's /usr/lib64) — without it the daemon
# cannot exec at all and opensnitch.service fails every boot. nftables (the
# configured Firewall backend) and libnfnetlink.so.0 are already in the base;
# naming nftables here is idempotent and pins the dependency against base drift.
# NOT installed: `info`, which the RPM requires only for its %post install-info
# scriptlet — the extraction path never runs scriptlets.
dnf install -y libnetfilter_queue nftables

opensnitch_version="1.8.0"
opensnitch_rpm="opensnitch-${opensnitch_version}-1.x86_64.rpm"
opensnitch_sha256="e06e9119daf764e56455b61c319e496274c0274bb53bb94a0ff1ab72967fea7d"
curl -fsSL -o "/tmp/${opensnitch_rpm}" \
    "https://github.com/evilsocket/opensnitch/releases/download/v${opensnitch_version}/${opensnitch_rpm}"
echo "${opensnitch_sha256}  /tmp/${opensnitch_rpm}" | sha256sum -c -
# Extract with rpm2cpio|cpio instead of `dnf install`/`rpm -i`, for two
# reasons found the hard way:
#   1. The RPM's %post calls systemctl in a way that expects a live systemd
#      bus (not just the enable-by-symlink our other dnf installs above rely
#      on), which aborts the whole transaction under a plain `podman build`
#      with no running PID 1.
#   2. On a base shipped with RPM 6's SQLite rpmdb backend (e.g. upstream
#      bazzite-nvidia:stable as of 2026-07), a `dnf`/`rpm` transaction's
#      database writes were silently lost across the buildah layer commit —
#      the installed *files* persisted but the rpmdb entries reverted, and
#      `rpm --rebuilddb` as a fixup failed outright ("failed to replace old
#      database with new database"). Extracting the files directly sidesteps
#      rpmdb entirely, so it's immune to this regardless of which rpmdb
#      backend a future base ships. Trade-off: `rpm -q opensnitch` won't
#      find it — smoke.sh checks for the binary instead.
( cd / && rpm2cpio "/tmp/${opensnitch_rpm}" | cpio -idm )
rm -f "/tmp/${opensnitch_rpm}"
# Install the per-kernel eBPF objects compiled from the same source as
# the patched system daemon. They were staged under /usr/share because cpio's overwrite of an existing
# file depends on mtime; install here, after the extraction, is the
# deterministic order. The manifest records kernel, commit, toolchain and
# per-object sha256; the check below binds it to the one /usr/lib/modules/*
# release and the bytes on disk.
# ProcMonitorMethod is "ebpf" with Ebpf.ModulesPath pinned to this directory
# (config below); these per-kernel matched objects are what it loads. Whether
# the daemon really loaded them is a runtime fact: the daemon falls back to
# /proc silently, so bazzite-tower-opensnitch-ebpf-check --runtime decides.
for object in opensnitch.o opensnitch-procs.o opensnitch-dns.o; do
    install -m 0644 "/usr/share/bazzite-tower/opensnitch-ebpf/${object}" "/usr/lib/opensnitchd/ebpf/${object}"
done
rm -r /usr/share/bazzite-tower/opensnitch-ebpf
python3 /usr/libexec/bazzite-tower-opensnitch-ebpf-check

python3 /usr/libexec/snitchwatch/verify-system-manifest.py --image-tree
# RPM payload extraction above must finish before replacing its daemon.
# The separate immutable Go receipt binds the candidate and installed
# executable to the reviewed downstream patch and reproducible build.
install -m 0755 /usr/share/snitchwatch/daemon/opensnitchd /usr/bin/opensnitchd
python3 /usr/libexec/snitchwatch/verify-system-daemon.py
# Install the system configuration into writable /etc. Keep the original
# legacy reference under /usr/share for the migration checks.
install -D -m 0644 /usr/share/bazzite-tower/opensnitchd-system-bridge-config.json \
    /etc/opensnitchd/default-config.json
# The overlay is copied before build.sh, but explicitly create these
# identities here too: 40-sysusers predates the firewall step and a later
# staging refactor must not make tmpfiles/socket startup race sysusers.
systemd-sysusers /usr/lib/sysusers.d/snitchwatch.conf
systemd-analyze verify snitchwatch-system-bridge.service \
    snitchwatch-system-bridge-grpc.socket snitchwatch-system-bridge-gui.socket opensnitch.service
systemctl enable snitchwatch-system-bridge-grpc.socket snitchwatch-system-bridge-gui.socket
systemctl enable opensnitch.service
printf '%s\n' opensnitch > /usr/share/bazzite-tower/firewall-daemon
