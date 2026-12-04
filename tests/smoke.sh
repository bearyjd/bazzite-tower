#!/usr/bin/env bash
# tests/smoke.sh — offline assertions that bazzite-tower's customizations
# survived the build, run against the built image with no VM. CI pipes it in:
#
#   podman run --rm -i <image> bash -s < tests/smoke.sh
#
# `just smoke` instead mounts a copy read-only and redirects it to `bash -s`
# inside the container.
#
# Every check encodes an *intent* from build_files/build.sh or system_files/, so
# the build going green but an upstream change quietly undoing one of our changes
# (a renamed qemu user, a vanished virt*.socket, a disabled guard) fails loudly
# here instead of silently on the laptop. Runs all checks and reports every
# failure, not just the first.
#
# Everything here must be answerable from the image filesystem alone — no running
# systemd, no network. `systemctl is-enabled`/`is-active`-at-runtime behaviour is
# left to the boot test; here we only read on-disk enablement (the symlinks
# `systemctl enable` wrote at build time), which is readable offline.
# shellcheck disable=SC2016 # the polkit-rule checks pass single-quoted bash -c bodies
set -uo pipefail

fail=0
pass() { printf '  ok   %s\n' "$1"; }
bad()  { printf '  FAIL %s\n' "$1"; fail=1; }

# check "<description>" <command...>  — passes if the command exits 0.
check() {
    local desc="$1"; shift
    if "$@" >/dev/null 2>&1; then pass "${desc}"; else bad "${desc}"; fi
}

# enablement state of a unit, read from disk (no running systemd needed).
unit_state() { systemctl is-enabled "$1" 2>/dev/null || true; }

check_enabled() {
    local unit="$1" state
    state="$(unit_state "${unit}")"
    case "${state}" in
        enabled|enabled-runtime|static|alias|indirect|generated) pass "enabled: ${unit} (${state})" ;;
        *) bad "enabled: ${unit} (got '${state:-missing}')" ;;
    esac
}

check_disabled() {
    local unit="$1" state
    state="$(unit_state "${unit}")"
    if [[ "${state}" == "disabled" || "${state}" == "disabled-runtime" ]]; then
        pass "disabled: ${unit}"
    else
        bad "disabled: ${unit} (got '${state:-missing}')"
    fi
}

check_masked() {
    local unit="$1" state
    state="$(unit_state "${unit}")"
    if [[ "${state}" == "masked" || "${state}" == "masked-runtime" ]]; then
        pass "masked: ${unit}"
    else
        bad "masked: ${unit} (got '${state:-missing}')"
    fi
}

# Immutable image profile (system | legacy | none). `none` ships no firewall and no
# Snitchwatch, so the sections below that assert their presence are gated on it
# and the `none)` branches assert their ABSENCE. The gated bodies are deliberately
# NOT re-indented, so the system/legacy assertions stay byte-identical in the diff.
image_profile="$(cat /usr/share/bazzite-tower/snitchwatch-bridge-profile 2>/dev/null || true)"

echo "== QEMU / libvirt =="
# The sysusers / orphan-shadow dance in build.sh must leave a resolvable qemu
# user+group, or virtqemud aborts at startup ("Failed to parse user 'qemu'").
check "qemu user resolvable (getent passwd qemu)" getent passwd qemu
check "qemu group resolvable (getent group qemu)" getent group qemu
check "id qemu succeeds"                          id qemu
# Modular libvirt: each per-driver socket we enabled in build.sh.
for s in virtqemud virtnetworkd virtnodedevd virtnwfilterd virtstoraged virtproxyd; do
    check_enabled "${s}.socket"
done
# Legacy monolithic daemon must stay masked so it can't race the modular ones.
check_masked "libvirtd.service"
# Default NAT network marked autostart (the symlink build.sh creates by hand).
check "default network autostart symlink" test -L /etc/libvirt/qemu/networks/autostart/default.xml
# Polkit: org.libvirt.unix.manage (read-write qemu:///system) must ASK for a
# password. INTENT CHANGE (was: "libvirt-wheel polkit rule present", i.e. wheel
# got manage+monitor = YES from /etc/polkit-1/rules.d/50-libvirt-wheel.rules).
libvirt_rule=/usr/share/polkit-1/rules.d/49-bazzite-tower-libvirt-manage.rules
check "libvirt manage polkit rule present" test -f "${libvirt_rule}"
check "libvirt manage rule returns AUTH_ADMIN_KEEP for manage" \
    grep -q 'polkit.Result.AUTH_ADMIN_KEEP' "${libvirt_rule}"
check "libvirt manage rule targets org.libvirt.unix.manage" \
    grep -q 'action.id == "org.libvirt.unix.manage"' "${libvirt_rule}"
check "libvirt manage rule covers wheel and libvirt groups" \
    bash -c 'grep -q "isInGroup(\"wheel\")" "$1" && grep -q "isInGroup(\"libvirt\")" "$1"' _ "${libvirt_rule}"
# Neither YES nor monitor may appear in an executable (non-comment) line; a
# missing rule file must fail, not pass vacuously.
check "libvirt manage rule has no YES result and does not touch monitor" \
    bash -c '[[ -f "$1" ]] && ! grep -v "^[[:space:]]*//" "$1" | grep -Eq "Result\.YES|unix\.monitor"' _ "${libvirt_rule}"
# polkit takes the first rule that returns a result, in lexical filename order
# across /etc and /usr/share, so ours must sort before libvirt's own
# (group libvirt -> manage = YES) rule or it would never run.
# Checked on the real files: of every rule file in the image that mentions
# org.libvirt.unix.manage (ours, upstream 50-libvirt.rules, libvirt-dbus if it
# ever came back), the lexically first by filename must be ours.
check "libvirt manage rule is the lexically first rule file mentioning manage" \
    bash -c 'export LC_ALL=C; f=$(grep -lE "org\.libvirt\.unix\.manage" /etc/polkit-1/rules.d/*.rules /usr/share/polkit-1/rules.d/*.rules 2>/dev/null | xargs -r -n1 basename | sort | head -1); [[ "$f" == 49-bazzite-tower-libvirt-manage.rules ]]'
check "no leftover wheel-YES libvirt rule (old 50-libvirt-wheel.rules)" \
    test ! -e /etc/polkit-1/rules.d/50-libvirt-wheel.rules
check "no other /etc polkit rule grants libvirt manage YES" \
    bash -c '! grep -rlE "unix\.manage" /etc/polkit-1/rules.d 2>/dev/null | grep -q .'
# Polkit: udisks must not mount a member of an already-mounted btrfs (incident
# 2026-12-01: a file manager mounted the system disk's other LUKS member over /).
# Generic rule, no UUID; it may only deny, never grant.
udisks_rule=/usr/share/polkit-1/rules.d/48-bazzite-tower-udisks-mounted-btrfs.rules
udisks_policy=/usr/share/polkit-1/actions/org.freedesktop.UDisks2.policy
check "udisks mounted-btrfs polkit rule present" test -f "${udisks_rule}"
for udisks_action in filesystem-mount-system filesystem-mount-other-seat filesystem-fstab; do
    check "udisks rule names ${udisks_action}" \
        grep -q "org.freedesktop.udisks2.${udisks_action}\"" "${udisks_rule}"
    check "udisks policy still defines ${udisks_action} (rename would fail open)" \
        grep -q "action id=\"org.freedesktop.udisks2.${udisks_action}\"" "${udisks_policy}"
done
# Neither a grant nor the plain (USB/removable) mount action may appear in an
# executable (non-comment) line; a missing file must fail, not pass vacuously.
check "udisks rule only denies and never names the plain filesystem-mount action" \
    bash -c '[[ -f "$1" ]] && ! grep -v "^[[:space:]]*//" "$1" | grep -Eq "Result\.(YES|AUTH_)|filesystem-mount\""' _ "${udisks_rule}"
check "udisks rule returns Result.NO" grep -q 'polkit.Result.NO' "${udisks_rule}"
check "udisks rule contains no hardcoded UUID" \
    bash -c '! grep -v "^[[:space:]]*//" "$1" | grep -Eq "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"' _ "${udisks_rule}"
check "udisks rule helper /usr/bin/test exists" test -x /usr/bin/test
# Ours must be the lexically first rule file mentioning filesystem-mount-system.
check "udisks rule is the lexically first rule file mentioning filesystem-mount-system" \
    bash -c 'export LC_ALL=C; f=$(grep -lE "udisks2\.filesystem-mount-system" /etc/polkit-1/rules.d/*.rules /usr/share/polkit-1/rules.d/*.rules 2>/dev/null | xargs -r -n1 basename | sort | head -1); [[ "$f" == 48-bazzite-tower-udisks-mounted-btrfs.rules ]]'
# The tooling we install must actually be on PATH.
check "qemu-system-x86_64 present" command -v qemu-system-x86_64
check "virsh present"              command -v virsh
check "virt-install present"       command -v virt-install
# Looking Glass kvmfr is disabled (owner decision 2026-11-23): module blocked, the
# recipe, udev rule and karg removed. Assert none of them came back.
check "looking-glass-client ujust recipe absent" \
    bash -c '! grep -q "install-looking-glass-client" /usr/share/ublue-os/just/60-custom.just'

echo "== Wi-Fi backend guard =="
check_enabled "bazzite-tower-wifi-backend-guard.service"
check "guard helper is executable" test -x /usr/libexec/bazzite-tower-wifi-backend-guard
# The guard falls back to the wpa_supplicant backend, so it must exist.
check "wpa_supplicant present" command -v wpa_supplicant

echo "== Snitchwatch deny opt-in (image ships allow; deny is operator opt-in) =="
if [[ "${image_profile}" != none ]]; then
check "deny helper is executable" test -x /usr/libexec/bazzite-tower-snitchwatch-deny
check_enabled "bazzite-tower-snitchwatch-deny-guard.service"
check_enabled "bazzite-tower-snitchwatch-deny-status.service"
check "deny status publisher waits for local filesystems (/var) before publishing" \
    grep -Eq '^After=.*local-fs\.target' /usr/lib/systemd/system/bazzite-tower-snitchwatch-deny-status.service
# shellcheck disable=SC2016 # bash -c body is intentionally single-quoted
check "deny status publisher is non-fatal and not a firewall dependency" \
    bash -c 'f=/usr/lib/systemd/system/bazzite-tower-snitchwatch-deny-status.service; grep -qx "ExecStart=-/usr/libexec/bazzite-tower-snitchwatch-deny publish-status" "$f" && ! grep -Eq "^(Requires|Before|BindsTo)=.*opensnitch" "$f"'
check "deny guard reverts before opensnitch starts" \
    bash -c 'grep -qx "Before=opensnitch.service" /usr/lib/systemd/system/bazzite-tower-snitchwatch-deny-guard.service'
# shellcheck disable=SC2016 # bash -c body is intentionally single-quoted
check "opensnitch requires+orders after the deny guard (failed guard => firewall not started)" \
    bash -c 'f=/usr/lib/systemd/system/opensnitch.service.d/bazzite-tower-snitchwatch-deny-guard.conf; grep -qx "Requires=bazzite-tower-snitchwatch-deny-guard.service" "$f" && grep -qx "After=bazzite-tower-snitchwatch-deny-guard.service" "$f"'
check "deny opt-in is not pre-enabled in the image" \
    bash -c '! test -e /etc/bazzite-tower/snitchwatch-deny-optin && ! test -e /var/lib/bazzite-tower/snitchwatch-deny/state.json'
check "snitchwatch-deny ujust recipe present" \
    grep -q '^snitchwatch-deny ' /usr/share/ublue-os/just/60-custom.just
else
check "none image has no deny helper" test ! -e /usr/libexec/bazzite-tower-snitchwatch-deny
check "none image has no deny guard unit" test ! -e /usr/lib/systemd/system/bazzite-tower-snitchwatch-deny-guard.service
check "none image has no deny status unit" test ! -e /usr/lib/systemd/system/bazzite-tower-snitchwatch-deny-status.service
check "none image has no opensnitch.service drop-in dir" test ! -e /usr/lib/systemd/system/opensnitch.service.d
check "none image has no snitchwatch-deny ujust recipe" \
    bash -c '! grep -q "^snitchwatch-deny " /usr/share/ublue-os/just/60-custom.just'
fi

echo "== Boot args / first-boot =="
check "IOMMU kargs.d fragment present" test -f /usr/lib/bootc/kargs.d/00-iommu.toml
check "i915 display kargs.d fragment present" test -f /usr/lib/bootc/kargs.d/10-i915-display.toml
check "suspend kargs.d fragment present" test -f /usr/lib/bootc/kargs.d/20-suspend.toml
check "vfio/kvm kargs.d fragment present" test -f /usr/lib/bootc/kargs.d/30-vfio-kvm.toml
check "nvme kargs.d fragment present" test -f /usr/lib/bootc/kargs.d/40-nvme.toml
# Value assertions: match the whole uncommented `kargs = [...]` line (-x), since
# the header comments in these fragments quote the same tokens.
check "IOMMU kargs value (intel_iommu=on, iommu=pt)" \
    grep -qxF 'kargs = ["intel_iommu=on", "iommu=pt"]' /usr/lib/bootc/kargs.d/00-iommu.toml
check "i915 display kargs value (dc/psr/psr2_sel_fetch off)" \
    grep -qxF 'kargs = ["i915.enable_dc=0", "i915.enable_psr=0", "i915.enable_psr2_sel_fetch=0"]' /usr/lib/bootc/kargs.d/10-i915-display.toml
check "suspend kargs value (mem_sleep_default=s2idle)" \
    grep -qxF 'kargs = ["mem_sleep_default=s2idle"]' /usr/lib/bootc/kargs.d/20-suspend.toml
check "vfio/kvm kargs value (disable_vga, ignore_msrs, report_ignored_msrs=0)" \
    grep -qxF 'kargs = ["vfio_pci.disable_vga=1", "kvm.ignore_msrs=1", "kvm.report_ignored_msrs=0"]' /usr/lib/bootc/kargs.d/30-vfio-kvm.toml
check "nvme kargs value (APST off: default_ps_max_latency_us=0)" \
    grep -qxF 'kargs = ["nvme_core.default_ps_max_latency_us=0"]' /usr/lib/bootc/kargs.d/40-nvme.toml
check_enabled "bazzite-tower-firstboot.service"
check "firstboot helper is executable" test -x /usr/libexec/bazzite-tower-firstboot

echo "== Storage health (SMART) =="
check "smartctl present"      command -v smartctl
check_enabled "smartd.service"
check "smartd.conf present"   test -f /etc/smartmontools/smartd.conf

echo "== Owner-invoked diagnostic tools (collection opt-in) =="
for package in bpftool sysstat igt-gpu-tools trace-cmd; do
    check "diagnostic package: ${package}" rpm -q "${package}"
done
for tool in bpftool iostat pidstat mpstat sar intel_gpu_top trace-cmd; do
    check "diagnostic executable: ${tool}" command -v "${tool}"
done
# Fresh-image on-disk defaults, not a claim about an existing host's /etc state.
for unit in sysstat.service sysstat-collect.timer sysstat-summary.timer sysstat-rotate.timer trace-cmd.service; do
    check_disabled "${unit}"
done

# The vendor hook otherwise writes records on every suspend despite disabled units.
check "sysstat sleep hook retained" test -f /usr/lib/systemd/system-sleep/sysstat.sleep
check "sysstat sleep hook is not executable" test ! -x /usr/lib/systemd/system-sleep/sysstat.sleep

echo "== Endpoint events (opt-in Vigie feed: packages only, everything disabled) =="
if [[ "${image_profile}" != none ]]; then
# docs/RUNBOOK.md. Nothing here may run, listen or forward by default; the
# operator-enabled separate rsyslog instance is its own unit, not these.
for package in rsyslog rsyslog-mmjsonparse rsyslog-gnutls; do
    check "endpoint-events package: ${package}" rpm -q "${package}"
done
# rpmdb entries have reverted while files persisted before (95-firewall.sh), so
# pair the rpm -q with the files the opt-in instance actually loads.
check "rsyslogd executable present" test -x /usr/sbin/rsyslogd
# shellcheck disable=SC2016 # Expanded by the inner shell.
check "rsyslog mmjsonparse module shipped on disk" \
    bash -c '[[ -n "$(rpm -ql rsyslog-mmjsonparse | grep -E "mmjsonparse\.so$" | while read -r f; do test -f "$f" && echo ok; done)" ]]'
# shellcheck disable=SC2016 # Expanded by the inner shell.
check "rsyslog gnutls stream driver shipped on disk" \
    bash -c '[[ -n "$(rpm -ql rsyslog-gnutls | grep -E "lmnsd_gtls\.so$" | while read -r f; do test -f "$f" && echo ok; done)" ]]'
check_disabled "rsyslog.service"
check "image preset pins rsyslog.service off" \
    grep -qx 'disable rsyslog.service' /usr/lib/systemd/system-preset/00-bazzite-tower-endpoint-events.preset
# Fedora's 90-default.preset enables rsyslog.*; re-applying presets (first boot,
# `systemctl preset-all`) must still leave it disabled.
# shellcheck disable=SC2016 # Expanded by the inner shell.
check "systemctl preset leaves rsyslog.service disabled" \
    bash -c 'systemctl preset rsyslog.service && [[ "$(systemctl is-enabled rsyslog.service 2>/dev/null)" == disabled ]]'
# Every unit any of the three packages ship stays off (disabled or static).
for unit in $(rpm -ql rsyslog rsyslog-mmjsonparse rsyslog-gnutls 2>/dev/null | grep -E '^/(usr/)?lib/systemd/system/[^/]+\.(service|socket|timer|path)$' | sed 's|.*/||' | sort -u); do
    case "$(unit_state "${unit}")" in
        disabled | static) pass "not enabled: ${unit}" ;;
        *) bad "not enabled: ${unit} (got '$(unit_state "${unit}")')" ;;
    esac
done
check "no rsyslog or endpoint-events unit is enabled by any .wants/.requires link" \
    bash -c '! find /etc/systemd /usr/lib/systemd -path "*.wants/*" -o -path "*.requires/*" 2>/dev/null | grep -Eq "rsyslog|syslog\.service|snitchwatch-endpoint-events"'
check "no endpoint-events unit in any unit search path" \
    bash -c '! find /etc/systemd /usr/lib/systemd -name "snitchwatch-endpoint-events*" 2>/dev/null | grep -q .'
check "no operator rsyslog config or nft table is pre-installed" \
    bash -c '! test -e /etc/snitchwatch-endpoint-events && ! test -e /etc/nftables/snitchwatch-endpoint-events.nft'
check "no opensnitchd logger snippet shipped" \
    bash -c '! find /etc /usr/share -name "opensnitchd-logger*" 2>/dev/null | grep -q .'
# Value parsed, not grepped: no Loggers key anywhere in the default daemon config.
check "default opensnitchd config has no Loggers entry" \
    jq -e '[.. | objects | select(has("Loggers"))] | length == 0' /etc/opensnitchd/default-config.json
else
check "none image has no opensnitchd config dir" test ! -e /etc/opensnitchd
check "none image has no endpoint-events files" test ! -e /usr/share/snitchwatch
check "none image has no endpoint-events config or nft table" \
    bash -c '! test -e /etc/snitchwatch-endpoint-events && ! test -e /etc/nftables/snitchwatch-endpoint-events.nft'
fi

echo "== CPU power tuning =="
check "thermald present"                command -v thermald
check_enabled "thermald.service"
check "power-tuning helper executable"  test -x /usr/libexec/bazzite-tower-power-tuning
check_enabled "bazzite-tower-power-tuning.service"

echo "== RAS / MCE =="
# rasdaemon replaces mcelog for MCE collection/decoding; mcelog is masked because
# its cache-error-trigger tried to offline a CPU on this Meteor Lake box.
check "rasdaemon present (ras-mc-ctl)" command -v ras-mc-ctl
check_enabled "rasdaemon.service"
check_masked  "mcelog.service"
check "microcode_ctl present" rpm -q microcode_ctl

echo "== Stall detector =="
# Records freezes that NO kernel watchdog reports: the soft-lockup watchdog only
# fires on a CPU spinning in kernel mode, hung_task only after 120s. An 8s stall
# from a blocked kernel worker leaves no other trace. Built for the i915 GuC TLB
# invalidation timeout (drm/i915 #14469, unfixed upstream). `ujust freeze-report`
# summarises what it has collected.
check "stall-detect helper present"    test -f /usr/libexec/bazzite-tower-stall-detect
check "stall-detect helper executable" test -x /usr/libexec/bazzite-tower-stall-detect
check_enabled "bazzite-tower-stall-detect.service"
check "freeze-report ujust recipe"     grep -q '^freeze-report' /usr/share/ublue-os/just/60-custom.just

echo "== KDE Plasma version consistency =="
# docs/research/kwin-screenlocker-abi-2026-07-26/ and -2026-08-08/: kwin dlopens a
# kscreenlocker symbol at runtime with no RPM-level dependency enforcing a matching
# build, so a version skew between them isn't a missing-package failure -- it's a
# silent undefined-symbol crash (kwin_wayland exit 127) at login, with no compositor
# and no login prompt. 05-pin-kde-packages.sh excludes the whole family from this
# build's own dnf transactions so it can't introduce the skew itself; this check
# catches a skew already present in the base image before it ships.
kwin_ver="$(rpm -q --qf '%{version}' kwin 2>/dev/null)" || kwin_ver=MISSING
kscreenlocker_ver="$(rpm -q --qf '%{version}' kscreenlocker 2>/dev/null)" || kscreenlocker_ver=MISSING
if [[ "${kwin_ver}" == "MISSING" || "${kscreenlocker_ver}" == "MISSING" ]]; then
    bad "kwin/kscreenlocker present (kwin=${kwin_ver}, kscreenlocker=${kscreenlocker_ver})"
elif [[ "${kwin_ver%.*}" == "${kscreenlocker_ver%.*}" ]]; then
    pass "kwin/kscreenlocker version-matched (${kwin_ver} / ${kscreenlocker_ver})"
else
    bad "kwin/kscreenlocker version skew (kwin=${kwin_ver}, kscreenlocker=${kscreenlocker_ver}) -- kwin_wayland will fail to link at login"
fi
# Mechanism-level check, not just the symptom above: if a future refactor of
# 05-pin-kde-packages.sh silently reverts to a path dnf5 doesn't read (as the
# first version of this fix did — see the "Correction" note in
# docs/research/kwin-screenlocker-abi-2026-08-08/REPORT.md), this fails
# immediately with a specific cause instead of waiting for the symptom above
# to reappear.
check "KDE Plasma dnf exclude present in dnf.conf" \
    grep -q '^exclude=.*kwin' /etc/dnf/dnf.conf

echo "== Python Qt (PySide6 for the system python3) =="
# build.d/22-python-qt.sh. An rpm -q alone would pass with a broken ABI match,
# so import the bindings with the system interpreter as well.
check "python3-pyside6 package" rpm -q python3-pyside6
check "PySide6 QML/Quick import" /usr/bin/python3 -c 'import PySide6.QtQml, PySide6.QtQuick, PySide6.QtWidgets'
check "Kirigami QML module present" test -d /usr/lib64/qt6/qml/org/kde/kirigami

echo "== Audio (SOF bypass) =="
# SOF/DSP is bypassed via snd_intel_dspcfg.dsp_driver=1 (legacy HDA): the kernel's
# SOF ABI (3.23) can't load stock firmware's ABI-3.29 topology, and no ABI-≤3.23
# alsa-sof-firmware exists in the repos to downgrade to. Assert the bypass karg and
# the WirePlumber backoff seatbelt (defense-in-depth if SOF is ever re-enabled).
check "SOF bypass kargs.d fragment present" test -f /usr/lib/bootc/kargs.d/25-audio-sof-bypass.toml
check "SOF bypass forces legacy HDA"        grep -q 'snd_intel_dspcfg.dsp_driver=1' /usr/lib/bootc/kargs.d/25-audio-sof-bypass.toml
check "WirePlumber SOF backoff drop-in present" test -f /usr/share/wireplumber/wireplumber.conf.d/90-tower-sof-backoff.conf

echo "== Defaults (swappiness / indexer) =="
check "swappiness sysctl present" test -f /usr/lib/sysctl.d/99-tower-swappiness.conf
check "swappiness set to 10"      grep -qE '^vm\.swappiness[[:space:]]*=[[:space:]]*10$' /usr/lib/sysctl.d/99-tower-swappiness.conf
check "baloo exclude config present" test -f /etc/xdg/baloofilerc
check "journald size cap present" test -f /usr/lib/systemd/journald.conf.d/90-tower-journal-cap.conf
# Raised 500M -> 4G on 2026-08-28: the old cap vacuumed away all prior-boot kernel
# messages within hours, hiding a recurring BE200 firmware assert. Time-based
# retention is now the primary bound; size is the backstop.
check "journald cap is 4G" grep -qE '^SystemMaxUse=4G$' /usr/lib/systemd/journald.conf.d/90-tower-journal-cap.conf
check "journald retains 1 month" grep -qE '^MaxRetentionSec=1month$' /usr/lib/systemd/journald.conf.d/90-tower-journal-cap.conf

echo "== GPU module blacklist =="
# No AMD GPU exists on this hardware; amdgpu/amdxcp are blacklisted as a lean-boot
# optimization. xe is intentionally left loaded.
check "unused-GPU blacklist present" test -f /usr/lib/modprobe.d/blacklist-unused-gpu.conf
check "amdgpu blacklisted" grep -qx 'blacklist amdgpu' /usr/lib/modprobe.d/blacklist-unused-gpu.conf

echo "== NVIDIA driver (from the base image) =="
# The kernel is the image's own (/usr/lib/modules), never `uname -r`, which in
# this container is the build host's. No driver version is pinned: it moves with
# the base. nvidia-smi is not executed, since it fails with no driver loaded.
shopt -s nullglob
nvidia_kernels=(/usr/lib/modules/*/)
shopt -u nullglob
nvidia_kernel=""
[[ ${#nvidia_kernels[@]} -eq 1 ]] && nvidia_kernel="$(basename "${nvidia_kernels[0]}")"
check "exactly one kernel to check the NVIDIA module against" test "${#nvidia_kernels[@]}" -eq 1
# shellcheck disable=SC2016 # The inner shell expands its positional argument.
check "nvidia module built for the image kernel (vermagic)" \
    bash -c '[[ -n "$1" && "$(modinfo -k "$1" -F vermagic nvidia)" == "$1 "* ]]' _ "${nvidia_kernel}"
# shellcheck disable=SC2016 # The inner shell expands its own substitution.
check "nvidia-smi on PATH with its ldd-listed libraries resolved" \
    bash -c 'f="$(command -v nvidia-smi)" && ldd "$f" >/dev/null 2>&1 && ! ldd "$f" 2>&1 | grep -q "not found"'
# nvidia-smi dlopens NVML, so ldd above never lists it. Presence only: not loaded.
check "libnvidia-ml.so.1 in /usr/lib64 resolves to a file" test -f /usr/lib64/libnvidia-ml.so.1

# check_unit_link <description> <link> <unit> — <link> must be a symlink to the
# shipped unit file. -ef compares the files reached, so a relative link or one
# through another path to the same file also passes.
check_unit_link() {
    # shellcheck disable=SC2016 # The inner shell expands its positional arguments.
    check "$1" bash -c '[[ -L "$1" && "$1" -ef "$2" ]]' _ "$2" "/usr/lib/systemd/system/$3"
}

# check_install_links <unit> — every unit named by WantedBy=/RequiredBy= in the
# shipped unit's [Install] section must have its link. They differ between releases.
check_install_links() {
    local unit="$1" dir target found=0
    while read -r dir target; do
        found=1
        check_unit_link "${unit} linked into ${target}.${dir}" "/etc/systemd/system/${target}.${dir}/${unit}" "${unit}"
    done < <(awk '
        /^[[:space:]]*\[/ { install = /^[[:space:]]*\[Install\][[:space:]]*$/; next }
        install && match($0, /^[[:space:]]*(WantedBy|RequiredBy)[[:space:]]*=/) {
            dir = /^[[:space:]]*WantedBy/ ? "wants" : "requires"
            n = split(substr($0, RLENGTH + 1), targets)
            for (i = 1; i <= n; i++) print dir, targets[i]
        }' "/usr/lib/systemd/system/${unit}")
    [[ ${found} -eq 1 ]] || bad "${unit} has no [Install] WantedBy=/RequiredBy= units"
}

echo "== Greenboot (health-gated boot rollback, from the base image) =="
# The mitigation for a kernel regression that breaks boot (docs/RUNBOOK.md); the
# base installs and enables it, this repo does not. check_enabled also accepts
# `static`, so assert the symlinks that actually pull each unit in as well.
check "greenboot packages installed" rpm -q greenboot greenboot-default-health-checks
check "greenboot executable present" test -x /usr/libexec/greenboot/greenboot
check_enabled "greenboot-healthcheck.service"
check_enabled "greenboot-set-rollback-trigger.service"
check_install_links "greenboot-healthcheck.service"
check_install_links "greenboot-set-rollback-trigger.service"
# A floor independent of [Install]: the health check must run on a normal boot.
check_unit_link "greenboot healthcheck wanted by multi-user.target" \
    /etc/systemd/system/multi-user.target.wants/greenboot-healthcheck.service greenboot-healthcheck.service

echo "== Device rules (promoted from /etc drift) =="
# All previously local-only in /etc, so a rebase lost them. Deliberately NOT
# promoted: 72-usbhp.rules (fails udevadm verify, and tags every USB device),
# and four empty files. See docs/RUNBOOK.md "/etc drift vs the image".
check "kvmfr blocked from loading"     grep -qx 'install kvmfr /bin/false' /usr/lib/modprobe.d/disable-kvmfr.conf
check "kvmfr boot autoload emptied"    bash -c 'test -f /usr/lib/modules-load.d/kvmfr.conf && ! grep -qE "^[[:space:]]*[^#[:space:]]" /usr/lib/modules-load.d/kvmfr.conf'
check "kvmfr device rule absent"       test ! -e /usr/lib/udev/rules.d/70-kvmfr.rules
check "no kvmfr.static_size_mb karg"   bash -c '! grep -rq "kvmfr.static_size_mb" /usr/lib/bootc/kargs.d'
check "smartcard rule is uaccess, not 0666" grep -qxF 'SUBSYSTEM=="usb", ATTR{idVendor}=="058f", ATTR{idProduct}=="9540", TAG+="uaccess"' /usr/lib/udev/rules.d/99-smartcard.rules
check "i2c-designware power rule"      test -f /usr/lib/udev/rules.d/99-i2c-designware.rules
check "XR glasses rules (xreal)"       test -f /usr/lib/udev/rules.d/70-xreal-xr.rules
check "XR glasses rules (viture)"      test -f /usr/lib/udev/rules.d/70-viture-xr.rules
check "plustek scanner rule"           test -f /usr/lib/udev/rules.d/70-plustek-scanner.rules
check "btusb autosuspend disabled"     grep -qE '^options btusb enable_autosuspend=0$' /usr/lib/modprobe.d/btusb-no-autosuspend.conf

echo "== Host services =="
# tailscaled has no baked auth state; remote management surfaces remain opt-in.
check_enabled "tailscaled.service"
check_disabled "waydroid-container.service"

echo "== Wi-Fi (BE200 firmware assert mitigation) =="
# The BE200 firmware asserts NMI_INTERRUPT_UNKNOWN and the driver hard-resets the
# chip; wifi is the only uplink here so that freezes the desktop for 5-15s.
# power_scheme=1 (CAM) is the key one: iwlmld has its OWN power scheme that
# iwlwifi.power_save does not cover, and it defaults to 2 (firmware sleeps).
check "BE200 stability drop-in present" test -f /usr/lib/modprobe.d/iwlwifi-be200-stability.conf
check "iwlmld power_scheme=1 (CAM)" grep -qE '^options iwlmld power_scheme=1$' /usr/lib/modprobe.d/iwlwifi-be200-stability.conf
check "iwlwifi power_save off"      grep -qE '^options iwlwifi power_save=0$' /usr/lib/modprobe.d/iwlwifi-be200-stability.conf
check "iwlwifi 11be disabled"       grep -qE '^options iwlwifi disable_11be=1$' /usr/lib/modprobe.d/iwlwifi-be200-stability.conf

echo "== Docker CE =="
check "docker present"     command -v docker
check "containerd present" command -v containerd
check "iptables explicitly present" command -v iptables
# The Docker signing key is fingerprint-pinned at build time (30-docker-ce.sh)
# and repos reference the local copy, never a remote gpgkey URL.
check "Docker CE pinned GPG key installed" test -s /etc/pki/rpm-gpg/RPM-GPG-KEY-docker-ce
check "docker repo files have no remote gpgkey (gpgkey=http)" \
    bash -c '! grep -qE "^gpgkey=http" /etc/yum.repos.d/docker*.repo'
check "docker repo files use the local gpgkey and gpgcheck=1" \
    bash -c 'grep -q "^gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-docker-ce$" /etc/yum.repos.d/docker-ce.repo && grep -qx "gpgcheck=1" /etc/yum.repos.d/docker-ce.repo && ! grep -q "^gpgcheck=0" /etc/yum.repos.d/docker-ce.repo'
check "docker repo has only the [docker-ce-stable] section, disabled" \
    bash -c '[[ "$(grep -c "^\[" /etc/yum.repos.d/docker-ce.repo)" == 1 ]] && grep -qx "\[docker-ce-stable\]" /etc/yum.repos.d/docker-ce.repo && grep -qx "enabled=0" /etc/yum.repos.d/docker-ce.repo'
check "flock present for Docker/libvirt reconciliation" command -v flock
# The 'docker' group must be baked into the image: docker.socket resolves it at
# early boot, and if it's only created late at runtime the socket fails every boot.
check "docker group exists (getent group docker)" getent group docker
# Docker remains installed but inactive until an operator runs ujust enable-docker.
check_disabled "docker.service"
check_disabled "docker.socket"
check "no Docker-specific boot module load" test ! -e /etc/modules-load.d/iptable_nat.conf
check "Docker/libvirt forwarding helper is executable" test -x /usr/local/libexec/docker-libvirt-forwarding
# shellcheck disable=SC2016 # The inner shell expands stat, not this script.
check "Docker/libvirt forwarding helper is root-owned" \
    bash -c '[[ "$(stat -c %u:%g /usr/local/libexec/docker-libvirt-forwarding)" == "0:0" ]]'
check "Docker/libvirt forwarding runs after Docker starts" \
    grep -qx 'ExecStartPost=-/usr/local/libexec/docker-libvirt-forwarding' \
        /etc/systemd/system/docker.service.d/libvirt-forwarding.conf
# shellcheck disable=SC2016 # This is the literal helper source text.
check "Docker/libvirt forwarding checks rules before insertion" \
    grep -qF '"${iptables_bin}" -w -C DOCKER-USER' /usr/local/libexec/docker-libvirt-forwarding
check "Docker/libvirt forwarding tags owned rules" \
    grep -qx 'comment_prefix=bazzite-tower-libvirt-forwarding' /usr/local/libexec/docker-libvirt-forwarding
check "Docker/libvirt forwarding uses a bounded whole-helper lock" \
    grep -qx 'if ! flock -w 30 9; then' /usr/local/libexec/docker-libvirt-forwarding
check "Docker/libvirt forwarding lock is a root-only /run file, not the helper itself" \
    bash -c "grep -qF ':-/run/docker-libvirt-forwarding.lock}' /usr/local/libexec/docker-libvirt-forwarding && ! grep -q BASH_SOURCE /usr/local/libexec/docker-libvirt-forwarding"
# Intent changed (not weakened): the libvirt network hook was replaced by a
# systemd path unit because virtnetworkd_t cannot exec hooks under SELinux.
check_enabled "docker-libvirt-forwarding.path"
check "Docker/libvirt forwarding path unit exists" test -f /usr/lib/systemd/system/docker-libvirt-forwarding.path
check "Docker/libvirt forwarding service unit exists" test -f /usr/lib/systemd/system/docker-libvirt-forwarding.service
check_enabled "docker-libvirt-forwarding.timer"
check "Docker/libvirt forwarding timer unit exists" test -f /usr/lib/systemd/system/docker-libvirt-forwarding.timer
check "libvirt network hook is absent" test ! -e /etc/libvirt/hooks/network
check "NetworkManager route reconciliation hook is executable" \
    test -x /etc/NetworkManager/dispatcher.d/90-docker-libvirt-forwarding

echo "== Image signature policy =="
# The policy is merged at compose time so it must retain the targeted sigstore
# rule in the final image, not merely exist as source material in /usr/share.
check "bazzite-tower cosign public key installed" \
    cmp -s /usr/share/bazzite-tower/containers/bazzite-tower-cosign.pub \
        /etc/pki/containers/bazzite-tower-cosign.pub
check "bazzite-tower sigstore policy targets only this repository" \
    jq -e '.transports.docker["ghcr.io/bearyjd/bazzite-tower"] | type == "array" and length == 1 and .[0].type == "sigstoreSigned" and .[0].keyPath == "/etc/pki/containers/bazzite-tower-cosign.pub" and .[0].signedIdentity == {"type":"matchRepository"}' \
        /etc/containers/policy.json
check "sigstore policy rejects by default" \
    jq -e '.default == [{"type":"reject"}]' /etc/containers/policy.json
check "Docker policy retains compatibility fallback" \
    jq -e '.transports.docker[""] == [{"type":"insecureAcceptAnything"}]' \
        /etc/containers/policy.json
check "bootc disk install enforces container signature policy" \
    grep -qx 'enforce-container-sigpolicy = true' \
        /usr/lib/bootc/install/50-signature-policy.toml
check "sigstore registry attachments enabled" \
    grep -qx '    use-sigstore-attachments: true' \
        /etc/containers/registries.d/bazzite-tower.yaml

echo "== OpenSnitch (application firewall) =="
firewall_daemon="$(cat /usr/share/bazzite-tower/firewall-daemon 2>/dev/null || true)"
case "${firewall_daemon}" in
opensnitch)
# Extracted (not rpm/dnf-installed — see build.sh) from a pinned, sha256-verified
# upstream release RPM (not Fedora/RPM Fusion). Not in the rpm database by design,
# so check the binary directly rather than `rpm -q`. Daemon only; default policy
# fails open without a GUI.
check "opensnitch binary present" test -x /usr/bin/opensnitchd
check_enabled "opensnitch.service"
# `test -x` only proves the file exists — it cannot catch a missing shared
# library, and libnetfilter_queue.so.1 (a hard DT_NEEDED of opensnitchd) is NOT
# in the base image, so the extraction must install it explicitly. Without this
# check a missing lib ships green and the daemon fails to exec on every boot.
# ldd must BOTH exit 0 (a missing binary makes it fail, and its "No such file"
# message contains no "not found" for the grep to catch) AND report no
# unresolved library — checking only the grep passes when the binary is absent.
check "opensnitch dynamic libs all resolve" \
    bash -c 'ldd /usr/bin/opensnitchd >/dev/null 2>&1 && ! ldd /usr/bin/opensnitchd 2>&1 | grep -q "not found"'
# The real proof: the binary execs (every library resolved, loader satisfied) and
# is the version build.sh pinned. Replacing `rpm -q opensnitch` with `test -x`
# for the rpm2cpio extraction dropped the only assertion on the installed
# version; this restores it. Deliberately duplicates the pin in build.sh — a
# version bump must update both, and smoke.sh exists to encode that intent.
# The version is per profile: legacy keeps the pinned upstream v1.8.0 RPM
# (95-firewall.sh); system ships the source-built, patched OpenSnitch a1353848
# (daemonVersion in snitchwatch-system-daemon-pins.json). An unknown profile
# expects nothing it can match, so it fails here as well as in the dispatch below.
case "$(cat /usr/share/bazzite-tower/snitchwatch-bridge-profile 2>/dev/null || true)" in
system) opensnitch_version="1.9.0" ;;
legacy) opensnitch_version="1.8.0" ;;
*) opensnitch_version="unknown-bridge-profile" ;;
esac
# shellcheck disable=SC2016 # the inner bash expands $1 (passed as an argument).
check "opensnitchd execs and reports pinned version ${opensnitch_version}" \
    bash -c '/usr/bin/opensnitchd -version 2>/dev/null | grep -qx "$1"' _ "${opensnitch_version}"
check "opensnitch default-config present" test -f /etc/opensnitchd/default-config.json
# Pristine image-intent copy, for diffing against a locally-edited /etc.
check "opensnitch staged config present" \
    test -f /usr/share/bazzite-tower/opensnitchd-default-config.json
# The one assertion that cannot pass by coincidence. The RPM extraction writes
# its own default-config.json to this path and build.sh installs ours over it —
# but the legacy profile's DefaultAction=allow matches the RPM's shipped default,
# so a silently skipped install would still satisfy that value check. Only a
# byte comparison proves the overwrite actually happened.
# Compare against the selected profile's reference inside the dispatch below.
# Structural validity: the value checks below read individual keys, so a trailing
# comma or unbalanced brace would leave them passing while opensnitchd fails to
# parse the file at startup.
check "opensnitch config is valid JSON" \
    jq -e . /etc/opensnitchd/default-config.json
# Values parsed, not grepped — string matching couples these to the file's
# whitespace and cannot distinguish a key from a substring elsewhere.
# Both profiles permanently default to allow; deny requires explicit operator
# opt-in. Assert the selected image policy in each dispatch branch.
# The shipped method is ebpf with the module directory pinned (intent changed from the
# former proc baseline; proc is the documented one-key local fallback).
# Check all three ELF BPF objects (image-built) independently of selected mode.
check "opensnitch eBPF objects packaged as ELF BPF" \
    python3 /usr/libexec/bazzite-tower-opensnitch-ebpf-check
check "opensnitch ProcMonitorMethod is ebpf with pinned ModulesPath" \
    jq -e '.ProcMonitorMethod == "ebpf" and .Ebpf.ModulesPath == "/usr/lib/opensnitchd/ebpf"' /etc/opensnitchd/default-config.json
# The image selector is immutable; a missing marker is not a legacy default.
bridge_profile="$(< /usr/share/bazzite-tower/snitchwatch-bridge-profile)"
case "${bridge_profile}" in
legacy)
    check "legacy staged config actually overwrote the RPM's" \
        cmp -s /usr/share/bazzite-tower/opensnitchd-default-config.json \
            /etc/opensnitchd/default-config.json
    check "legacy opensnitch DefaultAction is allow (fail-open headless)" \
        jq -e '.DefaultAction == "allow"' /etc/opensnitchd/default-config.json
    check "legacy OpenSnitch address is TCP" \
        jq -e '.Server.Address == "127.0.0.1:50051"' /etc/opensnitchd/default-config.json
    check "legacy image has no native system bridge" test ! -e /usr/bin/snitchwatch-bridge-cli
    check "legacy image has no privileged scanner" test ! -e /usr/libexec/snitchwatch-scanner-privileged
    check "legacy image has no scanner broker" test ! -e /usr/libexec/snitchwatch-scanner-broker
    check "legacy image has no scanner activation" test ! -e /usr/share/dbus-1/services/org.snitchwatch.Scanner.service
    check "legacy image has no scanner polkit action" test ! -e /usr/share/polkit-1/actions/org.snitchwatch.scanner.policy
    check "legacy image has no scanner state provisioning" test ! -e /usr/lib/tmpfiles.d/snitchwatch-scanner.conf
    # The always-on OS-update rule is system-profile only (legacy is allow).
    check "legacy image ships no tower OS-update rule" \
        test ! -e /etc/opensnitchd/rules/000-snitchwatch-tower-os-update.json
    check "legacy image ships no tower resolver DNS rule" \
        test ! -e /etc/opensnitchd/rules/000-snitchwatch-tower-resolved-dns.json
    check "legacy image has no downstream system daemon manifest" \
        test ! -e /usr/share/snitchwatch/system-daemon-manifest.json
    check "legacy image has no system bridge service" \
        test ! -e /usr/lib/systemd/system/snitchwatch-system-bridge.service
    # INTENT CHANGE (was: "legacy image has no eBPF build manifest"): legacy no
    # longer ships the RPM's fixed-header objects. Like system, its objects are
    # compiled at image build for this image's kernel, from OpenSnitch v1.8.0
    # (b404c4c6), the commit the RPM daemon is built from. Asserted with jq and
    # sha256sum, independently of the ebpf-check helper run above. The v1.8.0
    # RPM version is asserted above by the daemon itself (`opensnitchd -version`).
    ebpf_manifest=/usr/share/bazzite-tower/ebpf-manifest.json
    shopt -s nullglob
    ebpf_kernels=(/usr/lib/modules/*/)
    shopt -u nullglob
    ebpf_kernel=""
    [[ ${#ebpf_kernels[@]} -eq 1 ]] && ebpf_kernel="$(basename "${ebpf_kernels[0]}")"
    check "legacy eBPF build manifest present and valid JSON" jq -e . "${ebpf_manifest}"
    check "legacy image ships exactly one kernel" test "${#ebpf_kernels[@]}" -eq 1
    check "legacy eBPF manifest kernelRelease is the image kernel" \
        jq -e --arg k "${ebpf_kernel}" ".kernelRelease == \$k and (\$k | length > 0)" "${ebpf_manifest}"
    check "legacy eBPF manifest kernel config matches the image kernel's config" \
        jq -e --arg h "$(sha256sum < "/usr/lib/modules/${ebpf_kernel}/config" | cut -d' ' -f1)" \
            ".kernelConfigSha256 == \$h and (\$h | test(\"^[0-9a-f]{64}\$\"))" "${ebpf_manifest}"
    check "legacy eBPF manifest is for the v1.8.0 commit of the RPM daemon" \
        jq -e '.profile == "legacy" and .opensnitchCommit == "b404c4c6316760fa7bc415509d3f8d747f7dc9cc"' "${ebpf_manifest}"
    check "legacy eBPF manifest records the paired opensnitch 1.8.0 RPM" \
        jq -e '.daemonRpm.name == "opensnitch" and .daemonRpm.version == "1.8.0" and .daemonRpm.tag == "v1.8.0"
               and .daemonRpm.release == "1"
               and .daemonRpm.sha256 == "e06e9119daf764e56455b61c319e496274c0274bb53bb94a0ff1ab72967fea7d"
               and .ebpfProgTreeSha256 == "39512718023e91e3d48bdaa6f0c958a5457ebb8df560dbd53d348f55551c6fd6"' "${ebpf_manifest}"
    for ebpf_object in opensnitch.o opensnitch-procs.o opensnitch-dns.o; do
        check "legacy eBPF ${ebpf_object} sha256 matches the build manifest" \
            jq -e --arg o "${ebpf_object}" --arg h "$(sha256sum < "/usr/lib/opensnitchd/ebpf/${ebpf_object}" | cut -d' ' -f1)" \
                ".objects[\$o] == \$h and (\$h | test(\"^[0-9a-f]{64}\$\"))" "${ebpf_manifest}"
    done
    check "legacy eBPF staging copy was removed after install" \
        test ! -e /usr/share/bazzite-tower/opensnitch-ebpf
    check "legacy image has no endpoint-events files" \
        test ! -e /usr/share/snitchwatch/endpoint-events
    ;;
system)
    check "system staged config actually overwrote the RPM's" \
        cmp -s /usr/share/bazzite-tower/opensnitchd-system-bridge-config.json \
            /etc/opensnitchd/default-config.json
    check "system opensnitch DefaultAction is allow (deny requires opt-in)" \
        jq -e '.DefaultAction == "allow"' /etc/opensnitchd/default-config.json
    check "system OpenSnitch address is relative Unix" \
        jq -e '.Server.Address == "unix:opensnitchd.sock"' /etc/opensnitchd/default-config.json
    check "installed system manifest and immutable overlay verify" \
        /usr/libexec/snitchwatch/verify-system-manifest.py --root / --image-tree
    check "downstream daemon source, patch, binary and licenses verify" \
        /usr/libexec/snitchwatch/verify-system-daemon.py --root /
    # Track A: the eBPF objects were compiled at image build for this image's
    # kernel, from the daemon's own OpenSnitch commit. Asserted here with jq and
    # sha256sum, independently of the ebpf-check helper run above.
    ebpf_manifest=/usr/share/bazzite-tower/ebpf-manifest.json
    shopt -s nullglob
    ebpf_kernels=(/usr/lib/modules/*/)
    shopt -u nullglob
    ebpf_kernel=""
    [[ ${#ebpf_kernels[@]} -eq 1 ]] && ebpf_kernel="$(basename "${ebpf_kernels[0]}")"
    check "system eBPF build manifest present and valid JSON" jq -e . "${ebpf_manifest}"
    check "system image ships exactly one kernel" test "${#ebpf_kernels[@]}" -eq 1
    check "system eBPF manifest kernelRelease is the image kernel" \
        jq -e --arg k "${ebpf_kernel}" ".kernelRelease == \$k and (\$k | length > 0)" "${ebpf_manifest}"
    check "system eBPF manifest kernel config matches the image kernel's config" \
        jq -e --arg h "$(sha256sum < "/usr/lib/modules/${ebpf_kernel}/config" | cut -d' ' -f1)" \
            ".kernelConfigSha256 == \$h and (\$h | test(\"^[0-9a-f]{64}\$\"))" "${ebpf_manifest}"
    check "system eBPF manifest commit is the daemon's source commit" \
        jq -e --arg c "$(jq -r .source.commit /usr/share/snitchwatch/system-daemon-manifest.json)" \
            ".opensnitchCommit == \$c and (\$c | test(\"^[0-9a-f]{40}\$\"))" "${ebpf_manifest}"
    for ebpf_object in opensnitch.o opensnitch-procs.o opensnitch-dns.o; do
        check "system eBPF ${ebpf_object} sha256 matches the build manifest" \
            jq -e --arg o "${ebpf_object}" --arg h "$(sha256sum < "/usr/lib/opensnitchd/ebpf/${ebpf_object}" | cut -d' ' -f1)" \
                ".objects[\$o] == \$h and (\$h | test(\"^[0-9a-f]{64}\$\"))" "${ebpf_manifest}"
    done
    check "system eBPF staging copy was removed after install" \
        test ! -e /usr/share/bazzite-tower/opensnitch-ebpf
    # The one opensnitchd rule Snitchwatch ships (its hash is pinned and
    # checked by the verifier above); the RPM's own rules dir stays 0755.
    # shellcheck disable=SC2016 # Expanded by the inner shell.
    check "system ships the bridge fetch rule as a regular 0644 file" \
        bash -c 'f=/etc/opensnitchd/rules/000-snitchwatch-bridge-fetch.json; [[ -f "$f" && ! -L "$f" && "$(stat -c %a "$f")" == 644 ]]'
    # Owner decision 2026-10-17 ("always update os"): OS image updates must
    # work under DefaultAction deny with no GUI. Hash pinned by the verifier.
    # shellcheck disable=SC2016 # Expanded by the inner shell.
    check "system ships the tower OS-update rule as a regular 0644 file" \
        bash -c 'f=/etc/opensnitchd/rules/000-snitchwatch-tower-os-update.json; [[ -f "$f" && ! -L "$f" && "$(stat -c %a "$f")" == 644 ]]'
    check "tower OS-update rule is the reviewed allow, never precedence" \
        jq -e '.name == "000-snitchwatch-tower-os-update" and .action == "allow" and .precedence == false' \
            /etc/opensnitchd/rules/000-snitchwatch-tower-os-update.json
    # Updates need name resolution too: the resolver may always reach DNS.
    # shellcheck disable=SC2016 # Expanded by the inner shell.
    check "system ships the tower resolver DNS rule as a regular 0644 file" \
        bash -c 'f=/etc/opensnitchd/rules/000-snitchwatch-tower-resolved-dns.json; [[ -f "$f" && ! -L "$f" && "$(stat -c %a "$f")" == 644 ]]'
    check "tower resolver DNS rule is the reviewed allow, never precedence" \
        jq -e '.name == "000-snitchwatch-tower-resolved-dns" and .action == "allow" and .precedence == false' \
            /etc/opensnitchd/rules/000-snitchwatch-tower-resolved-dns.json
    check "the resolver path the DNS rule names exists" test -x /usr/lib/systemd/systemd-resolved
    # shellcheck disable=SC2016 # Expanded by the inner shell.
    check "opensnitchd rules dir keeps the RPM's 0755 root:root" \
        bash -c '[[ "$(stat -c %a:%U:%G /etc/opensnitchd/rules)" == 755:root:root ]]'
    check "native bridge is executable" test -x /usr/bin/snitchwatch-bridge-cli
    check "native bridge is an ELF executable" \
        bash -c 'file /usr/bin/snitchwatch-bridge-cli | grep -q "ELF 64-bit.*executable"'
    check "native bridge dynamic dependencies resolve" \
        bash -c 'ldd /usr/bin/snitchwatch-bridge-cli >/dev/null 2>&1 && ! ldd /usr/bin/snitchwatch-bridge-cli 2>&1 | grep -q "not found"'
    check "native bridge loader executes pinned version 0.1.1" \
        bash -c 'timeout 10 /usr/bin/snitchwatch-bridge-cli --version | grep -qx "snitchwatch-bridge-cli 0.1.1"'
    for scanner_binary in /usr/libexec/snitchwatch-scanner-privileged /usr/libexec/snitchwatch-scanner-broker; do
        # shellcheck disable=SC2016 # The inner shell expands its positional argument.
        check "scanner executable has resolved dynamic dependencies: ${scanner_binary}" \
            bash -c 'ldd "$1" >/dev/null 2>&1 && ! ldd "$1" 2>&1 | grep -q "not found"' _ "${scanner_binary}"
    done
    check "scanner authentication helper present" test -x /usr/bin/pkexec
    check "scanner state definition is root-private" \
        grep -qx 'd /var/lib/snitchwatch-scanner 0700 root root -' /usr/lib/tmpfiles.d/snitchwatch-scanner.conf
    check "system bridge licenses shipped" test -d /usr/share/licenses/snitchwatch-bridge
    check "system bridge account present" getent passwd snitchwatch
    check "system GUI group present" getent group snitchwatch-ui
    for unit in snitchwatch-system-bridge-grpc.socket snitchwatch-system-bridge-gui.socket; do
        check_enabled "${unit}"
    done
    # Opt-in endpoint-event files: pristine pinned copies, inert (the manifest
    # verifier above already pins their bytes and refuses any enabled link).
    for f in snitchwatch-endpoint-events.conf snitchwatch-endpoint-events.nft \
        snitchwatch-endpoint-events.service snitchwatch-endpoint-events-nft.service; do
        # shellcheck disable=SC2016 # Expanded by the inner shell.
        check "endpoint-events file ${f} is root:root 0644 regular" \
            bash -c '[[ -f "$1" && ! -L "$1" && "$(stat -c "%a %U:%G" "$1")" == "644 root:root" ]]' _ \
            "/usr/share/snitchwatch/endpoint-events/${f}"
    done
    check "system bridge units parse" \
        systemd-analyze verify --man=no --recursive-errors=no \
        /usr/lib/systemd/system/snitchwatch-system-bridge.service \
        /usr/lib/systemd/system/snitchwatch-system-bridge-grpc.socket \
        /usr/lib/systemd/system/snitchwatch-system-bridge-gui.socket
    # shellcheck disable=SC2016 # Expanded by the inner shell.
    check "system mode masks the image legacy user bridge unit" \
        bash -c '[[ "$(readlink /usr/lib/systemd/user/snitchwatch-bridge.service)" == /dev/null ]]'
    ;;
*) bad "known Snitchwatch bridge profile (got '${bridge_profile:-missing}')" ;;
esac
# The GUI is Snitchwatch; upstream's opensnitch-ui conflicts with it.
check "opensnitch-ui NOT installed (conflicts with Snitchwatch)" \
    bash -c '! test -e /usr/bin/opensnitch-ui'
check "opensnitch readiness helper is executable" \
    test -x /usr/libexec/bazzite-tower-opensnitch-readiness
check "opensnitch readiness ujust recipe present" \
    grep -q '^opensnitch-readiness:' /usr/share/ublue-os/just/60-custom.just
;;
none)
check "none image firewall marker is exactly none" \
    bash -c '[[ "$(cat /usr/share/bazzite-tower/firewall-daemon)" == none ]]'
check "none image bridge profile marker is exactly none" \
    bash -c '[[ "$(cat /usr/share/bazzite-tower/snitchwatch-bridge-profile)" == none ]]'
check "none image has no opensnitchd binary" test ! -e /usr/bin/opensnitchd
check "none image has no opensnitch.service unit" \
    bash -c '! find /usr/lib/systemd /etc/systemd -name "opensnitch*" 2>/dev/null | grep -q .'
check "none image has no opensnitch ebpf dir" test ! -e /usr/lib/opensnitchd
check "none image has no opensnitchd rules" test ! -e /etc/opensnitchd
check "none image has no staged opensnitchd configs" \
    bash -c '! ls /usr/share/bazzite-tower/opensnitchd-* 2>/dev/null | grep -q .'
check "none image has no ebpf manifest" test ! -e /usr/share/bazzite-tower/ebpf-manifest.json
check "none image has no native system bridge" test ! -e /usr/bin/snitchwatch-bridge-cli
check "none image has no privileged scanner" test ! -e /usr/libexec/snitchwatch-scanner-privileged
check "none image has no scanner broker" test ! -e /usr/libexec/snitchwatch-scanner-broker
check "none image has no system bridge service" \
    test ! -e /usr/lib/systemd/system/snitchwatch-system-bridge.service
check "none image has no snitchwatch account" bash -c '! getent passwd snitchwatch'
check "none image has no snitchwatch-ui group" bash -c '! getent group snitchwatch-ui'
check "none image has no opensnitch readiness helper" test ! -e /usr/libexec/bazzite-tower-opensnitch-readiness
check "none image has no opensnitch ebpf-check helper" test ! -e /usr/libexec/bazzite-tower-opensnitch-ebpf-check
for none_recipe in opensnitch-readiness snitchwatch-system-readiness snitchwatch-system-migrate snitchwatch-deny; do
    # shellcheck disable=SC2016 # Expanded by the inner shell.
    check "none image has no ${none_recipe} ujust recipe" \
        bash -c '! grep -q "^$1[ :]" /usr/share/ublue-os/just/60-custom.just' _ "${none_recipe}"
done
# Broad net: the only opensnitch/snitchwatch-named path left is the profile marker.
# shellcheck disable=SC2016 # Expanded by the inner shell.
check "none image has no opensnitch/snitchwatch path except the profile marker" \
    bash -c '! find /usr /etc \( -iname "*opensnitch*" -o -iname "*snitchwatch*" \) -not -path /usr/share/bazzite-tower/snitchwatch-bridge-profile 2>/dev/null | grep -q .'
;;
*)
bad "known firewall selector (got '${firewall_daemon:-missing}')"
;;
esac

echo "== Cockpit (web management) =="
# The compose can retain Cockpit Machines' files while omitting its RPM database
# record, so test the files the image actually serves rather than rpm -q.
# INTENT CHANGE (was: "Cockpit Machines UI assets present"). cockpit-machines is
# dropped because it pulls in libvirt-dbus, which lets any group-libvirt process
# do read-write qemu:///system silently over the system bus: its
# /usr/share/dbus-1/system.d/org.libvirt.conf allows group libvirt to send to
# org.libvirt, and the daemon (user libvirtdbus) is granted manage = YES by
# libvirt-dbus.rules, with no polkit check on the real caller. That would bypass
# the 49-bazzite-tower-libvirt-manage.rules password requirement.
check "Cockpit Machines UI assets absent" test ! -e /usr/share/cockpit/machines/manifest.json
check "libvirt-dbus system bus policy absent" test ! -e /usr/share/dbus-1/system.d/org.libvirt.conf
check "libvirt-dbus polkit rule absent" test ! -e /usr/share/polkit-1/rules.d/libvirt-dbus.rules
check "libvirt-dbus RPM not installed" bash -c '! rpm -q libvirt-dbus'
check_disabled "cockpit.socket"
check "Cockpit loopback socket drop-in present" test -f /etc/systemd/system/cockpit.socket.d/10-loopback.conf
check "Cockpit loopback socket drop-in resets wildcard listener" \
    grep -qx 'ListenStream=' /etc/systemd/system/cockpit.socket.d/10-loopback.conf
check "tower-health helper is executable" test -x /usr/libexec/bazzite-tower-health
check "tower-health helper has the boot-chain baseline section" grep -q 'Boot-chain baseline' /usr/libexec/bazzite-tower-health
check "tower-health helper has the update-pipeline section" grep -q 'Update pipeline' /usr/libexec/bazzite-tower-health

echo "== MOTD rebrand =="
# Guards against the upstream image-info.json (which the login MOTD reads
# image-ref/image-branch from) reverting to the base image's own identity.
# image-tag/image-branch vary by matrix leg (IMAGE_TAG build-arg: "latest" for
# safe-pin, "latest-kernel" for that leg, "snitchwatch-system" for the published
# system-bridge leg, also passed by the PR verify leg). The system-bridge tags
# (snitchwatch-system, plus the older snitchwatch-system-candidate alternative)
# are accepted only when the immutable bridge profile selects system mode, so a
# legacy image cannot claim them. Conversely, system mode REQUIRES one of them,
# so a :latest or :latest-kernel image built with the system bridge fails.
# A mismatch here let a :latest-kernel machine's MOTD wrongly claim :latest
# (see docs/RUNBOOK.md).
# shellcheck disable=SC2016 # jq interprets $bridge_profile in its own language.
check "MOTD image-info rebranded to bazzite-tower" \
    jq --arg bridge_profile "$(< /usr/share/bazzite-tower/snitchwatch-bridge-profile)" \
        -e '."image-name" == "bazzite-tower"
        and ."image-ref" == "ostree-image-signed:docker://ghcr.io/bearyjd/bazzite-tower"
        and (if $bridge_profile == "system"
            then (."image-tag" == "snitchwatch-system-candidate"
                or ."image-tag" == "snitchwatch-system")
            elif $bridge_profile == "none"
            then ."image-tag" == "latest"
            else (."image-tag" == "latest" or ."image-tag" == "latest-kernel") end)
        and ."image-tag" == ."image-branch"' \
    /usr/share/ublue-os/image-info.json

echo "== Bluetooth =="
check "bluetooth resume guard is executable" \
    test -x /usr/lib/systemd/system-sleep/bazzite-tower-bluetooth-resume-guard
check "bluetooth.service fast-timeout drop-in present" \
    test -f /etc/systemd/system/bluetooth.service.d/10-fast-timeout.conf

echo
if [[ "${fail}" -ne 0 ]]; then
    echo "SMOKE TESTS FAILED"
    exit 1
fi
echo "All smoke checks passed."
# Explicit, mirroring the failure path above. Falling off the end means the same
# 0 to CI, but a podman wrapper that allocates a pseudo-terminal (host-spawn,
# from inside a distrobox) never forwards stdin's end-of-file, so without this a
# passing run piped into `podman run -i` by hand would hang. tests/boot-check.sh
# ends with an explicit exit too.
exit 0
