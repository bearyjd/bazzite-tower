# Runbook

Operational procedures for the `bazzite-tower` image. There is no server to deploy —
the "deployment" is a bootc image the target machine rebases onto. Day-2 operations
are install, update, **rollback**, health-check, triage, and the CI publish pipeline.

Image: `ghcr.io/bearyjd/bazzite-tower:snitchwatch-system` (the system profile) · signed with
`cosign.pub`. `:latest` and `:stable` hold the frozen legacy image; `:latest` moves only when the
owner dispatches the `none` profile.

## Install / switch

```bash
sudo ./scripts/install-signature-policy.sh
sudo bootc switch --enforce-container-sigpolicy ghcr.io/bearyjd/bazzite-tower:snitchwatch-system
sudo systemctl reboot
```

From any bootc host (Bazzite, Bluefin, Aurora, Silverblue, Fedora Atomic), run
the bootstrap helper from a trusted checkout before the first switch. It makes
the global default reject, installs this repository's more-specific sigstore
rule, and preserves unrelated explicit host rules. An empty Docker-transport
compatibility fallback still permits unrelated Docker/Podman pulls; it cannot
override this repository's specific rule. An image cannot securely enforce a
policy that is first introduced by that same image. See
[README "Installing"](../README.md#installing).

## Update

Bazzite applies image updates in the background. Force one immediately with:

```bash
sudo bootc upgrade
sudo systemctl reboot
```

`:snitchwatch-system` refreshes daily (07:17 UTC) or by dispatch through
`.github/workflows/base-refresh.yml`. The owner’s dispatch with `publish_latest=true` also runs an independent
`none` build to move `:latest`; `:stable` stays frozen. Both active profiles retain
Bazzite’s enabled firewalld service. Both builds use
one immutable upstream Bazzite digest and the floors in `.github/base-refresh-policy.json`.
`build.yml` verifies pull requests. `:latest-kernel` is retired.

**Local builds match CI:** the `Containerfile` defaults to `SNITCHWATCH_BRIDGE=system` and `IMAGE_TAG=snitchwatch-system`, so local `just build`/`just smoke`, the system PR verify legs and `boot-test.yml` exercise the system profile. The legacy profile has been retired from source.

## Rollback (do this first when a boot goes bad)

```bash
sudo bootc rollback        # stage the previous deployment
sudo systemctl reboot
```

Or pick the previous entry in the GRUB boot menu at power-on. To **freeze** on a
known-good build instead of tracking a channel tag, switch to its digest (`sudo bootc status`
shows the booted one):

```bash
sudo bootc switch --enforce-container-sigpolicy ghcr.io/bearyjd/bazzite-tower@sha256:<known-good>
```

`base-refresh.yml` publishes no date-stamped tags; the `latest.YYYYMMDD` tags still in the
registry come from the retired publisher. Channel tags: [README "Tags"](../README.md#tags). The opt-in `:latest-kernel` variant is retired (no new builds); it formerly tracked upstream `bazzite-nvidia-open:stable`'s current kernel.
The Meteor Lake cx0 DPLL s2idle-resume regression that once made this variant
risky is now fixed upstream (mainline 7.2, commit `062499cc4813b5a3`) and
`:latest` itself moved onto a kernel carrying the fix on 2026-08-28 — see
`Containerfile`'s header comment and
`docs/research/i915-bug-report/UPSTREAM-FIX-STATUS-2026-08-28.md` for the full
chain of reasoning. Any leftover `:latest-kernel` image floats independently of the accepted channels and could in principle regress
again on a future kernel bump.

## Health-gated rollback (greenboot) and pinning the known-good deployment

**What is verified (from an offline `podman run --rm --network=none` check of image `bazzite-tower` 45.20261117.1 on 2026-11-19; not re-run on the laptop).**
The base inherits `greenboot-0.16.4` and `greenboot-default-health-checks-0.16.4`;
`greenboot-healthcheck.service` and `greenboot-set-rollback-trigger.service` are `enabled` (both unit names and
their `[Install]` sections match
[greenboot-rs v0.16.4](https://github.com/fedora-iot/greenboot-rs/tree/438eb9645f08dee53c3c766126f307d94847395a/usr/lib/systemd/system), and Bazzite
enables both in
[`12-finalize.sh`](https://github.com/ublue-os/bazzite/blob/b42cdec64f91b8218ff710724099cce6245805e0/build_files/bazzite/12-finalize.sh#L177-L178));
`GREENBOOT_MAX_BOOT_ATTEMPTS=3`; the required checks are `02_watchdog.sh` and
`01_repository_dns_check.sh`, and Bazzite disables the DNS check in `/etc/greenboot/greenboot.conf`;
`/usr/lib/bootupd/grub2-static/configs.d/08_greenboot.cfg` implements the `boot_counter` fallback to
deployment 1. This repo adds no greenboot units or checks of its own. `tests/smoke.sh` asserts on disk
that both packages are installed, both units are enabled and linked into every unit that their own
`[Install]` sections name in `WantedBy=`/`RequiredBy=`, the health check is wanted by
`multi-user.target`, and each of those links resolves to the shipped unit file;
it does not prove a rollback works, and `tests/boot-check.sh` asserts nothing about greenboot.
`docs/research/kwin-screenlocker-abi-2026-07-26/REPORT.md` reports greenboot rolling this laptop
back twice after a black-screen boot; that is a past owner observation, not re-verified here.

**Unverified.** Whether the laptop's installed grub uses bootupd's
static configs (an Anaconda-installed Bazzite may have an older `grub.cfg`; bootc does not run `bootupctl update` after installation, per
[bootc bootloaders](https://bootc.dev/bootc/bootc-bootloaders.7.html): "bootloader updates must be handled separately"); whether `boot_counter` is currently set on each upgrade; how
greenboot 0.16 performs the rollback on a bootc host; whether any health-check script beyond the
base defaults is installed or meaningful. `bazzite-tower-health` always exits 0
(`system_files/usr/libexec/bazzite-tower-health`), so it is a report, not a gate.

**What it can and cannot catch.** By design (judgment, not verified on this host), greenboot gates *boot success*. It does **not** catch an s2idle
resume regression, historically the main kernel risk on this machine (fixed as of kernel 7.3.6,
owner-confirmed 2026-12-10, but a new kernel can regress)
([i915 resume](research/i915-mtl-resume-2026-06-20.md)); that only shows after a suspend. After a
new deployment boots, test resume by hand (see "Testing suspend/resume" under Health checks).

**Check it yourself (read-only; changes nothing).**

```bash
sudo grub2-editenv list                                   # boot_counter / boot_success
systemctl status greenboot-healthcheck.service greenboot-set-rollback-trigger.service
journalctl -b -u greenboot-healthcheck.service --no-pager | tail -20
ls /etc/greenboot/check/required.d /usr/lib/greenboot/check 2>/dev/null
sudo bootupctl status
bootc status
```

Healthy: units `enabled` and the journal shows the checks ran and passed on this boot, with
`boot_success=1` and no leftover `boot_counter`. Unknown: `grub2-editenv list` shows neither key,
the journal is empty, or a unit is not found; that means health-gated rollback is unproven on
this laptop. Do not infer it works from the unit being enabled.

**Not added yet, on purpose.** A log-only health check (`wanted.d`) is deliberately not shipped
until the evidence above shows the counter is live; a required check that false-positives costs
three reboots and a rollback (a required check that false-positives costs three reboots and a rollback). Send the output of the commands above.

**Pin the known-good deployment.** Pinning exempts a deployment from being garbage-collected, so
it survives later upgrades. Pin the *known-good, booted* deployment, not a pending one. Do it after you have accepted the current boot (including a suspend
test) and before `bootc upgrade` or `bootc switch`:

```bash
ostree admin status                  # note the index of the known-good deployment
sudo ostree admin pin booted         # pin the known-good (currently booted) deployment
sudo ostree admin pin --unpin <index>   # use the index from ostree admin status; release it when it is no longer needed
```

`pin` also accepts an index (index 0 is the first entry in `ostree admin status`, which is the *pending* deployment when one is staged), `booted`, `pending` or `rollback`
([man page](https://ostreedev.github.io/ostree/man/ostree-admin-pin.html)). Indexes shift as deployments come and go, so prefer `booted` and confirm with `ostree admin status`. `bootc rollback`
swaps to the *previous* deployment, which after two upgrades is not the one you pinned (Cloison §4.3 makes the same point). `ostree admin pin` is documented upstream
([ostree-admin-pin](https://ostreedev.github.io/ostree/man/ostree-admin-pin.html)) and is the
step planned in [Cloison §4.3, Operation 0](prp/cloison-kvm-compartments.md); it is
**documented upstream, not yet run on this host by the repo** (the kwin report notes no deployment
was pinned).

## Health checks

| Check | Command |
|---|---|
| Current/rollback deployment, signature | `bootc status` |
| Suspend mode actually in effect | `cat /sys/power/mem_sleep` (bracketed entry is active; expect `[s2idle]`; a bare `s2idle` was seen with the stale `deep` karg, see Common issues) |
| Audio: SOF bypass active | `journalctl -k -b 0 \| grep -i dsp_driver` and `grep -c "FW reported error: 9"` should be 0; `cat /proc/asound/cards` shows the HDA card |
| CPU MCE / RAS summary | `sudo ras-mc-ctl --summary` · `sudo ras-mc-ctl --errors` |
| Running CPU microcode revision | `grep -m1 microcode /proc/cpuinfo` (and `journalctl -k \| grep -i microcode`) |
| Tracked kernel args applied (no dupes) | `cat /proc/cmdline` — expect each tracked karg exactly once (IOMMU, `vfio_pci.disable_vga=1`, `kvm.ignore_msrs=1`, `nvme_core.default_ps_max_latency_us=0`). A base-added `kvmfr.static_size_mb=128` may also appear (see "kvmfr disabled") |
| NVMe SMART health / self-tests | `sudo smartctl -H /dev/nvme0` · `/dev/nvme1`; smartd warnings + scheduled tests: `journalctl -u smartd` |
| Swappiness in effect | `sysctl vm.swappiness` (expect `10`) |
| Indexer excludes applied | `balooctl6 config show excludeFilters` (expect `.gradle`, build/cache dirs) |
| CPU power baseline | `cat /sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference` (expect `balance_performance`); `cat /sys/firmware/acpi/platform_profile` (expect `balanced`); `systemctl is-active thermald` |
| Virt stack up | `systemctl is-active virtqemud.socket` · `virsh -c qemu:///system list --all` |
| Read-only image/host summary | `ujust tower-health` — booted/staged identity, an "Update pipeline" block (staged age, last finalize; see "Update pipeline"), running versions, failed services, RAS evidence and SELinux labels; `ujust tower-health --diagnostics` adds bounded current-boot/resume excerpts. Unprivileged runs print one `Not running as root` line naming the root-only sections (RAS summary/errors, eBPF runtime, LUKS version, TPM2 keyslot); each shows `UNKNOWN (needs root)`, which means unavailable evidence, not healthy |
| Suspend fails to freeze (`fuse_getxattr`) | `ujust tower-health` prints a "Suspend blockers" WARN with a count when a `fuse-overlayfs` daemon runs (rootless podman store with `mount_program`); silent otherwise, no root needed. Fix: stop those containers or use native overlay |
| User services crash-looping unseen | `sudo ujust tower-health` "User services" lists the invoking user's failed units, `activating/auto-restart` loops (never `failed`) and `NRestarts` > 20 (name + count only); `UNKNOWN (user manager unreachable)` is not healthy; as root it uses `--user --machine=<user>@.host` (UNVERIFIED on a real host) and lists beyond 300 units report UNKNOWN. Manual: `systemctl --user list-units --all --type=service`, `systemctl --user show -p NRestarts <unit>` |
| OpenSnitch is really using eBPF (not the silent `/proc` fallback) | `sudo /usr/libexec/bazzite-tower-opensnitch-ebpf-check --runtime [--detail]` — last line `RESULT: PASS\|WARN\|FAIL`; WARN `proc` = documented fallback; also shown by `sudo ujust tower-health` and both readiness helpers; see "Runtime check" below |
| OpenSnitch system readiness | `sudo ujust opensnitch-readiness` — read-only system readiness check; see the OpenSnitch section below |
| Cockpit web management (opt-in) | `ujust enable-cockpit`; it binds only to loopback. Review Tailnet ACLs, then separately run `tailscale serve --https=443 http://127.0.0.1:9090`; do not expose :9090 directly without explicit firewall policy. |
| Docker/libvirt NAT forwarding (opt-in Docker) | `just test-docker-libvirt-forwarding` (from a repository checkout) — restarts Docker, checks its `DOCKER-USER` NAT-bridge/uplink pair rules, then probes Docker bridge networking. Rules are only for active libvirt XML `forward mode='nat'` bridges; no broad source-RFC1918 or bridge-wildcard policy is added. A post-start reconciliation failure is non-fatal to Docker and later libvirt/NetworkManager events retry it. |
| kvmfr blocked | `sudo modprobe kvmfr` fails (`install kvmfr /bin/false`, `modprobe.d/disable-kvmfr.conf`) and `/dev/kvmfr0` is absent. `lsmod` may still list `kvmfr` with 0 users: an early initramfs load, inert (see "kvmfr disabled"). Re-enable: see "kvmfr disabled" below |
| Default NAT network | `ujust vm-net-status` |
| Wi-Fi diagnostics (offline) | `ujust wifi-debug` |

**Testing suspend/resume.** This laptop is s2idle-only (`/sys/power/mem_sleep` shows
only `s2idle`). `rtcwake -m mem` failed here with `rtcwake: write error` on
2026-11-04: the kernel logged `PM: suspend entry (deep)` and exited at once. The
likely cause is the stale `mem_sleep_default=deep` still on `/proc/cmdline` (see the
Common-issues row on that karg), which makes `mem` request a state the firmware does
not offer. Desktop suspend meets the same failure and then falls back: on
2026-12-03 the journal shows `PM: suspend entry (deep)` exiting at once, followed
by an `s2idle` entry. That day 8 of 15 such attempts slept and 7 aborted while
freezing processes (see the freeze failure below). Use `sudo rtcwake -m freeze -s N` (s2idle, the state in real use). If that also fails with `write error`, read the
kernel log for the cycle: `journalctl -k --since -3min | grep -A12 Freezing`.
`Freezing user space processes failed ... tasks refusing to freeze` with tasks in `D`
state under `fuse_*` means a process was blocked in a FUSE request (for example the
flatpak document portal at `/run/user/$UID/doc`) after the FUSE daemon was frozen.
The suspend aborts after 20 s. This is caused by what is running, not by the image:
quiet the session (stop frequent user timers/scripts) and retry before suspecting a
regression.

**Docker/libvirt forwarding on libvirt network changes (manual, real hardware).**
Reconciliation is triggered by the systemd path unit `docker-libvirt-forwarding.path`,
not a libvirt network hook: libvirt's confined `virtnetworkd_t` cannot exec hooks
under enforcing SELinux, and a failing hook aborts every network start. The path
unit fires on *any* change in libvirt's network state directory
(`/run/libvirt/network`), not only start/stop; `docker-libvirt-forwarding.timer`
also re-runs it every ~10 minutes as a self-heal. Stale rules for a stopped network
are harmless and are pruned at the next run. To verify, with Docker running:

1. `systemctl is-active docker-libvirt-forwarding.path` (expect `active`) and
   `sudo ls /etc/libvirt/hooks/` — a leftover or locally modified `network` or
   `network.disabled` hook survives the `/etc` 3-way merge and would keep breaking
   network start; delete it.
2. `sudo virsh net-list --all`; pick a NAT network `<name>`.
3. `sudo virsh net-start <name>` (or `net-destroy` then `net-start` if active), wait ~4s,
   then `sudo iptables -S DOCKER-USER | grep bazzite-tower-libvirt-forwarding:` should
   show the pair for its bridge.
4. `sudo virsh net-destroy <name>`, wait ~4s; those rules should be gone.
5. `sudo ausearch -m avc -ts recent | grep -i virt` — expect nothing about the helper.
6. `bash scripts/docker-dropin-drift-check.sh` (read-only; also a section of
   `tower-diagnostic.sh`) — expect `OK`. `WARN` means
   `/etc/systemd/system/docker.service.d/libvirt-forwarding.conf` is missing,
   differs from the shipped `/usr/etc` copy (a local change survives the `/etc`
   3-way merge), or lacks the `-` prefix on `ExecStartPost`, so a helper failure
   would fail `docker.service`. After reviewing the file, restore the shipped one:
   `sudo install -D -T -m 0644 /usr/etc/systemd/system/docker.service.d/libvirt-forwarding.conf /etc/systemd/system/docker.service.d/libvirt-forwarding.conf`
   then `sudo systemctl daemon-reload`, and confirm with
   `systemctl cat docker.service | grep ExecStartPost` (expect `-`). Do not `rm`
   the file: the image ships it in `/etc`, so removing it leaves no drop-in, and
   the removal persists across upgrades. The check never changes anything.

Logs: `journalctl -u docker-libvirt-forwarding.service -b`. An existing machine may
have a leftover `/etc/libvirt/hooks/network.disabled` from the earlier workaround.

Known limits:
- The lock is `/run/docker-libvirt-forwarding.lock` (root-only, mode 0600, opened read-only
  after creation), so an unprivileged user cannot hold it. A wedged root holder still makes a
  run wait 30s and exit 1; docker.service ignores that (`ExecStartPost=-`). SELinux
  acceptance of the read-only fd inherited by iptables is unverified on a real host.
- The service is not sandboxed; hardening directives need real-host testing
  (`NoNewPrivileges` may break SELinux transitions).
- The service shows `failed` when offline (the helper exits 1 with no default route).

**Optional diagnostic packages (added in r16.1; in the published system image, not exercised on the laptop).**
The image recipe (`build_files/build.d/70-guards-monitoring.sh`) installs `bpftool`,
`sysstat`, `igt-gpu-tools`, and `trace-cmd`. Actual GPU/BPF/tracing operation is
not verified on the laptop. These tools are not invoked by `tower-health` or CI GPU tests. Automatic
activation defaults are described below.

After installation, owner-invoked examples are `sudo bpftool prog show` (inspect
loaded BPF programs), `iostat -xz 1 10` or `pidstat -u -r 1 10` (finite samples),
`sudo timeout 10s intel_gpu_top` (Intel GPU activity), and `trace-cmd list -e`
(list trace events). Tool availability does not establish kernel support or grant
permission. GPU test runners/register writes and trace recordings require a
separately chosen owner procedure; none runs automatically.

Fresh images disable `sysstat.service`, `sysstat-collect.timer`,
`sysstat-summary.timer`, `sysstat-rotate.timer`, and `trace-cmd.service`, with an
early vendor disable preset and explicit build-time disable. Existing owner
`/etc` enablement can survive a bootc update; inspect with `systemctl is-enabled`
and `systemctl is-active` before assuming collection is off on an existing host.
The trace-cmd udev rule only reloads its already-active service and is retained.

Fedora's `sysstat.sleep` otherwise writes a data record unconditionally on suspend
and resume, regardless of the disabled services. The build retains its contents
but deliberately sets mode `0644`, so systemd-sleep skips it. This expected RPM
mode override also leaves sleep annotations disabled if the owner later opts in
to sysstat timers; manual `sar`, `iostat`, and `pidstat` still work. To explicitly
opt in to periodic collection after accepting the image, the owner can enable
`sysstat.service` plus its collect/summary/rotate timers. To turn it off again,
disable and stop all four units. The image does neither on a running host.

**One-shot sweep:** [`scripts/tower-diagnostic.sh`](../scripts/tower-diagnostic.sh)
runs all of the above (SOF/ABI, MCE/RAS, i915 resume, thermals, SMART, rpm-ostree)
in one pass. Run with `sudo` for the root-only checks:
`sudo ./scripts/tower-diagnostic.sh`.

**Display glitch that leaves no log trace:**
[`scripts/i915-drm-debug-capture.sh`](../scripts/i915-drm-debug-capture.sh) raises
`drm.debug` at runtime (no reboot) and extracts the journal around the moment a
glitch was *seen*. Some display symptoms — the 2026-09-07 flicker being the worked
example — produce zero i915/nvidia errors at default verbosity, so this is the only
way to see the pipeline at the moment it happens:

```bash
sudo ./scripts/i915-drm-debug-capture.sh on          # default mask 0x104 (KMS+DP)
# ...use the machine; note the wall-clock time when you SEE the glitch...
sudo ./scripts/i915-drm-debug-capture.sh grab 23:26  # writes a +/-60s capture, prints its path
sudo ./scripts/i915-drm-debug-capture.sh off         # always turn it back off
```

`grab` writes a 0600 file into a fresh 0700 directory it creates under
`${TMPDIR:-/var/tmp}` (not the current directory, so a planted symlink cannot
redirect a root write); set `I915_CAPTURE_DIR` to a private directory you own to
choose the location. Mask and window arguments must be plain decimal or `0x` hex.
`tests/test-i915-drm-debug-capture.sh` covers this offline.

Costs ~17 MB of journal per day at the default mask (measured), against the 4G cap
in `90-tower-journal-cap.conf` — safe to leave on for days while waiting to catch
one. Do **not** add the VBL bit (`0x20`): the panel runs at 165 Hz and would emit
~165 lines/second. See
[docs/research/nvidia-modeset-head-flicker-2026-09-07.md](./research/nvidia-modeset-head-flicker-2026-09-07.md).

CI mirrors these: `tests/smoke.sh` (offline) and `tests/boot-check.sh`
(runtime), both pre-publish gates. See [docs/CODEMAPS/ci-cd.md](./CODEMAPS/ci-cd.md).

## Intel CSME / ME firmware

Carries the PCODE fix for the i915 GuC stall (see the Wi-Fi/GuC sections above).

```bash
cat /sys/class/mei/mei0/fw_ver     # want >= 18.1.18.2644
fwupdmgr get-updates               # ME appears as "Intel Management Engine"
```

Known-bad: `18.0.5.2141` (factory), `18.0.15.2515` (insufficient).
Known-good: `18.1.18.2644` and above.

## OpenSnitch / Snitchwatch deployment status

The default image selects the system profile (`SNITCHWATCH_BRIDGE=system`, which requires
`FIREWALL_DAEMON=opensnitch`). The `none` profile (`SNITCHWATCH_BRIDGE=none FIREWALL_DAEMON=none`) omits OpenSnitch and Snitchwatch. Both profiles retain Bazzite’s enabled firewalld service.
`ujust tower-health` reports the OpenSnitch eBPF check as N/A in the `none` profile. The reviewed refresh dispatch can publish it as `:latest`. Existing legacy images use the TCP user bridge at `127.0.0.1:50051`. The system profile ships `ProcMonitorMethod: ebpf` with
`Ebpf.ModulesPath` pinned to the image's per-kernel modules; `proc` is the
documented one-key fallback (see "OpenSnitch eBPF default, the `proc` fallback"
below). The system profile permanently
ships `DefaultAction: allow`; deny enforcement always requires explicit operator
opt-in. Unanswered unruled connections use allow, while explicit rules still
apply. `DropWhileAsking` remains absent (default false); opting into it can drop
traffic while a prompt is pending even with allow. The candidate supplies native system bridge version 0.1.1,
its two socket units, named system accounts and immutable artifact provenance.
The candidate also supplies OpenSnitch 1.9.0, built from upstream a1353848
(the bridge's `vendor/opensnitch` submodule) with the reviewed shutdown/NFT repair
with its own `/usr/share/snitchwatch/system-daemon-manifest.json`;
`/usr/libexec/snitchwatch/verify-system-daemon.py --root /` checks the actual
installed `/usr/bin/opensnitchd` against the source, patch and license inventory;
OpenSnitch uses a relative Unix socket from `/run/snitchwatch`, via upstream's
drop-in `/usr/lib/systemd/system/opensnitch.service.d/snitchwatch-system-bridge.conf`
(`Wants=`/`After=` the gRPC socket, `WorkingDirectory=-/run/snitchwatch`).

Build the local candidate with `just build-snitchwatch-system`. Use
`just build-snitchwatch-system-vm` only for a disposable VM: it additionally
enables SSH socket activation. Boot that image with
`just run-vm-ssh localhost/bazzite-tower snitchwatch-system-vm <unused-port>`.
This does not install a GUI or grant any user the GUI group. Install the reviewed
system-profile Flatpak per user and inspect existing same-ID installations and
overrides before selecting it.

How the candidate is built (H1 stage split, see `docs/CODEMAPS/image-build.md`):
six Containerfile stages, `snitchwatch-prep` (network, RPM scriptlets, git and
`cargo fetch` only) → `snitchwatch-scanner` (`RUN --network=none`, cargo/tests/ldd as uid 65534) and
`snitchwatch-bridge` (the ~660-crate bridge build, `RUN --network=none`, third-party steps as uid 65534) and
its sibling `snitchwatch-bridge-rebuild` (the same build again, tarball only) and
`snitchwatch-daemon` → `snitchwatch-system` assembly (`RUN --network=none`). Both
bridge stages are ancestors of nothing; only allowlisted `/handoff/*` files reach
assembly. When a system build fails, grep the log for these distinct lines:
`handoff: probe-network: network probe` (offline stage reached the network, or
the flag was ignored), `network probe positive control failed` (prep could not
reach the network, so the offline result proves nothing), `handoff: check:`
(a stage handed over an unexpected, missing, linked, set-id or wrongly owned
file), `RPM set differs from the snitchwatch-prep inventory`, `merge overlap`,
`cannot drop to uid/gid 65534` (the builder refused the unprivileged bridge
`--version`/`--help`), `cannot set no_new_privs`, `stage.sh timed out after 300 s`, `cannot become child subreaper`,
`bridge binary descendants survived SIGKILL`, `must be root-owned and not group/other writable`, `cannot list extended attributes`,
`unexpected path in unprivileged stage.sh output`,
`handoff: compare-bridge: bridge rebuild differs from the first bridge build` followed by
`assembly: the sibling bridge rebuild is not byte-identical to the first bridge build`
(M1 step 2: the two bridge builds disagree; the line gives both sha256s, the first
differing byte offset and the differing tar members. Compare each stage's
`build-bridge: toolchain` / `SOURCE_DATE_EPOCH` lines; a member list naming only
`usr/bin/snitchwatch-bridge-cli` means the binary is not deterministic, which is a
finding to investigate, not a reason to drop the comparison),
`bridge rebuild is not a separate byte-identical tarball` (stage.py's own repeat of that check),
`bridge rebuild stage: RPM set differs`,
`bridge stage: prep cargo cache failed the Cargo.lock checksum allowlist` (a cached
`.crate` is altered or not in the lock), `bridge stage: offline cargo fetch preflight failed`
(prep's fetch is incomplete, or `cargo fetch` refuses offline: fix the fetch in prep, do
not give the bridge stage network). After the preflight passed, `failed to run custom
build command for <crate>` (connect/DNS error under `--- stderr`) means a build script
wanted network; `failed to download` / `--offline was specified` means `cargo build` needs
a crate outside prep's fetch set (fix prep's fetch). If a
builder rejects `RUN --network=none` itself, every leg fails before step 1:
revert the H1 commit (single-RUN layout) rather than removing the probes.
The bridge stage is offline (M1 step 1): its crates cannot reach the network (no
second-stage download, no exfiltration over the network; the tarball and the CI log
still leave the stage). To revert only that step, revert the whole of #154 so the
stricter tests, the code and the docs go together: `git revert -m 1 <merge>` if it
landed as a merge commit (this repo's usual style), or `git revert <commit>` if it
was squash-merged. Reverting only the fix commit leaves tests that require an
offline bridge and fails source safety.
M1 step 2: assembly compares the bridge tarball byte for byte with a sibling
stage's independent rebuild and derives `reproducible` from that (no longer a
literal); since step 3 the provenance also names that basis (`reproducibleBasis`). The bridge stages also emit
the tarball sha256 as `SHA256=` in the log, so two runs can be compared by eye.
M1 step 3: in both bridge stages every third-party step (fetch preflight,
`build-bridge.sh`, `repro-check.sh`, the binary-running `verify`) runs as uid
65534 with no capabilities, groups or new privileges. Failure lines:
`unpriv: prepare:` (`source checkout is not root-owned read-only for uid 65534`,
`paths already owned by uid/gid 65534 before the build`, `scratch directory
already exists`), `unpriv: run: refusing to exec, the drop did not take: <field>`
(the builder would not let the child drop; it never ran the step), `unpriv: run:
the privilege drop failed before exec` (a drop call itself failed, e.g. no
CAP_SETPCAP for the bounding set), `descendants of the unprivileged build survived
SIGKILL`, `unpriv: selfcheck:` (`write to a root-owned path did not fail`,
`writable or owned outside the scratch dirs`, `scratch dir is not writable`; the
`{"unpriv": "selfcheck", ...}` line above it shows uid, caps and NoNewPrivs), and
`bridge unprivileged step: refusing to run as root`. A `Permission denied` from
the build after a passing selfcheck means upstream writes somewhere other than
the scratch dirs (`OUT_DIR`, target, `CARGO_HOME`, `HOME`, `/tmp`): add the dir to
the scratch set, never run the step as root. The scanner stage uses the same helper (`prepare "$work" scanner`): its
failure lines are the same plus `scanner input tree is not root-owned read-only`
and `scanner build phase: refusing to run as root`; its scratch set is
`scanner-cargo`, `scanner`, `home`. To revert only this step, revert the
whole PR (tests, code and docs together).
Still open (M1): a deterministic hostile crate already in `Cargo.lock` produces
the same bytes in both stages (lock-bump review is the only control), both
stages could be poisoned alike (same runner, nothing checks independent hosts),
`build.log`/`repro.log` are still the first stage's own, and within a stage the
build uid can still edit other crates' unpacked sources in its cargo home.

The daemon build toolchain (Go, protoc, libnetfilter_queue) is installed from
pinned, Fedora-signed Koji RPMs (`toolchainRpms` in
`build_files/firewall/snitchwatch-system-daemon-pins.json`), not live repos, so
Fedora repo updates cannot change the Go, protoc and libnetfilter_queue RPMs (7 pinned, signed). Phase 2 also pins the bridge's rust, cargo and rust-std-static 1.100.1-1.fc45 as three signed Koji RPMs in `build_files/firewall/snitchwatch-system-pins.json`. The shared `snitchwatch-system-toolchain.sh` helper runs after the byte-identical upstream `install-deps.sh` and before the Rust version gate. Remaining live toolchain and transitive dependencies, including LLVM, gcc, binutils, libnfnetlink-devel, pkgconf, git and python3, are not fully hermetic. On the Fedora 45 builder the pinned `protobuf` 33.5 RPM is an empty metapackage: libprotobuf/libprotoc come from live `protobuf-cpp` (held to the exact `6.33.5-7.fc45` by its `Requires`, file not hashed) and live `abseil-cpp`. `just test-snitchwatch-daemon-patch` uses the same daemon RPMs (helper `fetch` mode). Koji is therefore a build-time
dependency: if `kojipkgs.fedoraproject.org` is unreachable the build fails
closed. To re-pin: download each RPM from
`https://kojipkgs.fedoraproject.org/packages/<name>/<ver>/<rel>/data/signed/f577861e/<arch>/`
(never the unsigned `/packages/.../<arch>/` copy), confirm `rpm -K` reports
`digests signatures OK` against `/usr/share/pki/rpm-gpg/RPM-GPG-KEY-fedora-45-primary`
(Fedora 45 ships the keys there; `/etc/pki/rpm-gpg` is empty in the image),
record sha256/size/NEVRA in the respective bridge or daemon pins file, update
`rustVersion` or `goVersion`/`protocVersion`/`libnetfilterQueueVersion` to match,
then update `EXPECTED_PINS_SHA256` in the corresponding
`snitchwatch-system-verify.py` or `snitchwatch-system-daemon-verify.py` and rerun
the relevant toolchain and verifier tests.

The daemon build uses the split from #317, first published in the
[December 7 system image](../CHANGELOG.md#2026-12-07--history-control-and-scanner-checks).
The daemon factory applies the 32-file runtime patch under `build_files/firewall/`.
The Go/C gate applies the separately pinned 34-file test patch under `tests/`
and rechecks both sets of post-apply hashes. A test-only edit updates only the
test patch and its pins. A runtime patch change lands in two PRs.

1. The patch PR updates `patchSha256` and every `patchedFiles` hash in the daemon
   pins, `EXPECTED_PINS_SHA256` in `snitchwatch-system-daemon-verify.py` and the
   file count in `tests/test-snitchwatch-image-build-daemon.py`. It leaves
   `.github/base-refresh-policy.json` alone. `base-refresh` keeps building the
   previously accepted source, so the new daemon is not published yet.
2. The policy repin PR runs `ci/repin-snitchwatch.py policy` for the merged commit
   (see `docs/release-playbook.md`). It moves `sourceCommit`, `sourceTree`,
   `sourceCreated` and `daemonPatchSha256` together.

`base-refresh` still refuses an accepted source whose daemon pins differ from the
policy ("accepted daemon source/patch differs from policy").
`tests/test-base-refresh.py` also compares `daemonSource` and `daemonPatchSha256`
with the daemon pins at `sourceCommit`. `build.yml` and `base-refresh.yml` fetch
that commit before running it, and under GitHub Actions a missing commit fails the
test (a local shallow clone skips it). It does not compare `nativeSource` or the
trust files with that commit; `base-refresh` refuses those differences. Use the
tool instead of editing the policy fields by hand. A refresh run already in flight
when a policy PR merges is refused too; start a new run (a GitHub re-run keeps the
old commit and is refused again).

The patched daemon lowers GOMAXPROCS to 4 when the `GOMAXPROCS` variable is
unset or empty (it never raises it; a set value is honored). `-workers` keeps
upstream's 16. Readiness refuses any extra daemon drop-in and pins `ExecStart`
to the bare binary, so on the image changing either is a patch change.

On a system image, run `sudo ujust opensnitch-readiness` or
`sudo ujust snitchwatch-system-readiness` for cross-account process inspection.
The competing-bridge scan identifies a process by its kernel-resolved
`/proc/<pid>/exe` name only; argv[0] is caller-controlled and ignored, so a
renamed decoy (`exec -a snitchwatch-bridge ...`) no longer blocks readiness or
migration. A hit names the PID; listener checks still cover sockets.
It verifies immutable provenance, service/socket ownership,
permissions, token access, resolved service hardening and the shipped
`allow` policy with `ProcMonitorMethod` `ebpf` (and the pinned `Ebpf.ModulesPath`)
or the documented `proc` fallback, then runs the read-only eBPF runtime check
(`FAIL` refuses, `WARN` is reported). An explicit local deny override, any other
method or an unpinned `ebpf` config fails this readiness contract as policy drift;
readiness does not enable enforcement.
Readiness runs its helpers (`flatpak`, `systemctl`, `ss`, `busctl`, `getent`, `python3`, `systemd-run`) by fixed `/usr/bin` path with a minimal environment, ignoring the caller's `PATH`; the root entry scripts run `python3 -I` so `PYTHONPATH`/user site are ignored. A missing helper, or unparseable, non-regular, symlinked, FIFO or over-64-KiB user-store Flatpak metadata, metadata with any line outside the canonical `key=value`/`[section]`/`#comment` grammar (indentation, `\r`, `\f` and other control characters make Python's configparser and Flatpak's GKeyFile read the file differently), a section outside Application/Build/Context/Environment/Session Bus Policy/System Bus Policy/the Debug extension, or a `[Context]` key outside `shared`/`sockets`/`devices`/`filesystems`/`persistent` (extend `CONTEXT_KEYS`/`METADATA_SECTIONS` in the same change that adds a Flatpak permission), prints `NOT READY: ...` and exits 1.
The installed GUI's `filesystems=` must hold `/run/snitchwatch:ro`, `/run/snitchwatch-auth:ro` and `xdg-config/snitchwatch:create` and may add only `xdg-config/kdeglobals:ro` plus exact `--filesystem=` entries of the image's pinned `flatpakFinishArgs` (the four read-only icon exports); anything else, including a `:rw`/`:create` variant or `home`/`host-os`, prints `NOT READY: same-ID Flatpak filesystem profile mismatch`. Compare with `grep ^filesystems= ~/.local/share/flatpak/app/org.snitchwatch.Snitchwatch/x86_64/*/active/metadata` (every installed branch is checked).
The only system bus grant accepted is `org.fedoraproject.FirewallD1=talk`, and only when the image's pinned `flatpakFinishArgs` request it. It is read-only and cannot prove a GUI answers prompts. Migration and rollback
must preserve the recorded legacy baseline and reject unexpected live `/etc`
policy/address drift or user-unit/Flatpak overrides (one exception: `rollback`
ignores per-user Flatpak override files, so they cannot block recovery; `check`,
`apply` and readiness still refuse them). SIGHUP, SIGTERM, SIGINT (Ctrl-C) or
SIGQUIT during `apply` restores the recorded baseline like any other failure, and
the restore step of `rollback` ignores them. Do not activate the system
profile while a legacy bridge process or listener remains. Use
`ujust snitchwatch-system-migrate check` to inspect the current deployment,
`ujust snitchwatch-system-migrate apply` for the explicit transaction (it
publishes the system reference config, retaining
`DefaultAction: allow` while switching the transport), and
`ujust snitchwatch-system-migrate rollback` to restore its recorded baseline.
The migration journal is protected at
`/var/lib/bazzite-tower/snitchwatch-migration/current.json`; preserve it until
rollback is no longer needed. These migration recipes request sudo explicitly.

### Opt-in deny on the system profile (`ujust snitchwatch-deny`)

The image ships `DefaultAction: allow`; deny is never the default. On the
**system profile only** (`Server.Address` = `unix:opensnitchd.sock`; the legacy
TCP profile is refused, issue #35) an operator can try deny with automatic
recovery. Helper: `/usr/libexec/bazzite-tower-snitchwatch-deny` (root).

1. `ujust snitchwatch-deny status` - confirms preconditions (`opensnitch.service`
   active, root-only bridge socket present, root-owned config with
   `allow` and `ebpf` or `proc`). Machine-readable:
   `sudo /usr/libexec/bazzite-tower-snitchwatch-deny status --json` returns
   `{"schema":1,"profile","defaultAction","optIn","pending","expiresAt","canEnable","blockers","expired"}`.
   `expired` is an additive field (schema stays 1): true when a trial is still
   pending past its deadline because the revert did not complete; `status` then
   prints `EXPIRED: still pending; run: ujust snitchwatch-deny off`, adds a blocker,
   and `on` refuses until `off` is run.
2. `ujust snitchwatch-deny on 10` - keeps an exact backup of the config under
   `/var/lib/bazzite-tower/snitchwatch-deny/`, changes only the `DefaultAction`
   value, restarts `opensnitch.service` and arms a transient timer
   (`bazzite-tower-snitchwatch-deny-revert`). Any failure after the write
   restores the config (fail-open).
3. Inside the window, verify a Snitchwatch prompt can be answered and the network
   works, then `ujust snitchwatch-deny confirm`. This writes
   `/etc/bazzite-tower/snitchwatch-deny-optin` and deny persists across reboots.
   `sudo /usr/libexec/bazzite-tower-snitchwatch-readiness` then reports
   `deny (operator opt-in)`.
4. `ujust snitchwatch-deny off` - restores `allow` (exact backup if untouched,
   otherwise only the one key), removes the marker and restarts
   `opensnitch.service`, even when the file already said `allow`. A hangup or
   SIGTERM does not stop it midway. Until a restart succeeds, `status` lists a
   blocker, `on` refuses and the revert timer is kept: run `off` again (the timer
   also retries if it has not fired yet).

GUI status snapshot (display only): after every state change (`on`, `confirm`,
`off`, every revert incl. the expiry timer, `revert-if-pending --boot` and the
corrupt-state quarantine) the helper atomically writes
`/run/snitchwatch/deny-status.json` (root-owned, 0644, temp+fsync+rename; a
symlink at that path is replaced, never followed). `/run/snitchwatch` is created
by the pinned tmpfiles rule as `root:root 0711`, so the desktop user can look up
that one name but not list or replace anything, and the Flatpak already mounts it
`:ro` (`--filesystem=/run/snitchwatch:ro` in `snitchwatch-system-pins.json`
`flatpakFinishArgs`): no new permission. Content is exactly the `status --json`
schema-1 fields plus `updatedAt` (ISO UTC, write time) and `bootId`
(`/proc/sys/kernel/random/boot_id`), e.g.
`{"schema":1,"profile":"system","defaultAction":"allow","optIn":false,"pending":false,"expiresAt":null,"canEnable":true,"blockers":[],"expired":false,"updatedAt":"2026-10-26T12:00:00Z","bootId":"..."}`.
`status` never writes. `/run` is tmpfs: `bazzite-tower-snitchwatch-deny-status.service`
(oneshot, `ExecStart=-` ... `publish-status`, 20 s timeout, ordered after the guard
and `opensnitch.service`, required by nothing) regenerates it each boot, and
`sudo /usr/libexec/bazzite-tower-snitchwatch-deny publish-status` does it on
demand (skips without waiting if a policy writer holds the lock). A failed
snapshot write only logs a warning and never fails or rolls back a change. The
snapshot is advisory display data, not authorization. Consumer rules: a missing
file means unknown/helper not installed; `bootId` differing from the current
boot means unknown (stale); `pending: false` or `expired: true` ends the trial
display; treat `updatedAt` older than `expiresAt` while `pending` as unreliable.
The snapshot is world-readable on purpose and deliberately exposes the state and
`blockers` text (which can include config paths and the `Server.Address` value)
to any local user. Consumers should compute expiry themselves from `expiresAt`
against the clock (and `updatedAt`) rather than trust the stored `expired`, which
is only as fresh as the last write. The `--boot` guard path never writes the
snapshot (its time budget gates the firewall); `deny-status.service` does it after
boot, so right after a boot-time revert the file may be missing or carry an older
`bootId` (treat as unknown).

Recovery: an unconfirmed trial reverts at its deadline, and
`bazzite-tower-snitchwatch-deny-guard.service` reverts it at boot before
`opensnitch.service` starts. The guard leaves a trial of the current boot alone
only while it is unexpired and its revert timer is active. It runs before every
start of the daemon; for a trial of the current boot it never waits for the policy
lock (the holder owns the trial). If the network is already unusable: wait out the
timer, or from a TTY run `sudo /usr/libexec/bazzite-tower-snitchwatch-deny off`
(or `revert-if-pending`), or `rpm-ostree rollback`. `opensnitch.service` `Requires=`/`After=` the guard, so if the guard fails the
firewall does not start (network open, not locked). A lock held by another policy
writer (`/run/lock/bazzite-tower-snitchwatch-migration.lock`) makes `on`/`confirm`
refuse at once, while `off`/`revert-if-pending` wait up to 30 s for it and then
fail loudly (retry-able). The timer carries both `--on-active` and a wall-clock
`--on-calendar` deadline so suspend cannot extend a trial; `confirm` after the
deadline reverts immediately. If the state file is corrupt, unsafe or unreadable at boot, the guard (boot path
only) forces `DefaultAction` to allow, moves the file to
`state.json.corrupt-<UTC time>` in the state directory, removes the opt-in
marker, stops the revert timer, logs a WARNING to the journal and exits 0 so
the firewall starts on allow; if the config itself cannot be edited safely it
fails loudly instead. Operator subcommands still refuse on a bad state file.
Readiness treats pending deny, or deny without a
valid marker, as drift. Not yet exercised on real hardware/systemd.

### Current Snitchwatch source and GUI

The [December 24 publication](../CHANGELOG.md#2026-12-24--recovery-helper-hardening-and-compressed-layers)
was built from Tower source `35031cda` with Snitchwatch `2a34dfb6`. The base-tree
and file-drift Deep Scan checks, authenticated history preview, clear and delete,
and history schema v5 arrived with the
[December 7 image](../CHANGELOG.md#2026-12-07--history-control-and-scanner-checks).
Older Snitchwatch builds refuse v5 history databases.
Install a compatible per-user system Flatpak built with the Host Firewall page
to use it. The GUI negotiates bridge capabilities separately from firewalld.

With the updated GUI, opening Host Firewall shows the live firewalld settings.
Loading Saved settings is an explicit action and may ask for administrator
authorization. Firewalld handles authorization when the operator applies a change.
With the stock polkit rules, an active local `wheel` user is not prompted for
zone or direct-rule changes, so the GUI can make them without a password.
The Host Firewall page is separate from OpenSnitch rules.

### Historical r16.2 preparation and owner acceptance

The bridge source pin at the time was Snitchwatch `5860dcdb118917daf61bb9f5ef0c999595bc0edc`
(AI cache export and the Deep Scan scanner, upstream snitchwatch #243 plus its
follow-up 9a0a222; the scanner is built unmodified from upstream; the previous pin was a047c759 with identical scanner files).
This pin move also advances the recorded GUI `sourceCommit` across about 5k lines of
kirigami changes that are not compiled into the image. This section covers the host components
for the GUI's explicit **Deep Scan** action. These require a newly built,
reviewed and booted system-profile candidate; the staged r16.1 image does not
gain them from this preparation. Legacy images omit the scanner integration.
Automatic base refresh continues using its separately accepted product source.

Deep Scan activates an unprivileged session D-Bus broker, which sends every
request through the fixed polkit/pkexec action. The upstream policy
requires active-session administrator authorization (`auth_admin`), so
every deep scan prompts again (no cached approval); inactive and other sessions are denied.
There is no scanner root service, timer or boot scan. A desktop authentication
agent must be available. Cancellation or denial must return an error without
changing firewall policy. The broker caps reports at4MiB and diagnostics at64KiB,
with a600-second deadline; the transient privileged invocation has its own
540-second process-group watchdog.

Tmpfiles must create `/var/lib/snitchwatch-scanner` as root:root0700 before the
first request. The scanner refuses missing, writable or symlink ancestry,
and unsafe existing database/WAL/SHM/journal files; it does not repair ownership
or remove state. New state uses0600 permissions. The same code limits each
system primitive's stdout to1MiB, stderr to64KiB and elapsed time to300seconds;
nonzero exit status and invalid UTF-8 fail the scan rather than produce an
apparently healthy result. A precise `rpm -qf` not-owned result is handled
separately. Scanner source/input, Cargo, dependency/license and both
executable identities have distinct build evidence from the pristine bridge.

That upstream revision scanned kernel arguments, loaded modules, Secure Boot/lockdown
and optional chkrootkit signatures. File-drift checking was skipped while
baseline-cache integration was pending. Missing optional tools are shown
as skipped checks. A scan is diagnostic evidence, not a complete integrity
assessment. CI does not establish activation,
authentication, cancellation/denial, repeat requests, visible skipped checks,
root-private state or unchanged allow policy and eBPF/proc monitor settings on
the laptop. Those laptop checks are not a gate before a policy repin (owner
decision 2026-11-27); the owner can run them on a deployed image. That decision
does not cover native build/reproducibility or image/SELinux evidence.

**Owner acceptance of the Deep Scan on the booted image (2026-11-24):** GUI Flatpak
`org.snitchwatch.Snitchwatch` branch `r16.1-candidate` (GUI 0.1.1), `opensnitchd` 1.9.0.
Verified: the **Run Deep Scan** action exists and runs after a polkit prompt; scan #12
finished in about 10 seconds or less (journal and GUI timestamps) with 0 new anomalies, 0 outstanding, 2 informational
(Secure Boot enabled; kernel lockdown `none`) and 2 skipped checks (`file_drift`,
delegated to the shared baseline cache; `rootkit_signature`, `chkrootkit` not
installed); `/var/lib/snitchwatch-scanner` stays `root:root` mode `0700`; the
OpenSnitch `default-config.json` hash was identical before and after (policy and
eBPF/proc settings untouched). **Not verified:** denial and cancellation of the prompt,
a repeat scan prompting again, and the scanner's own CPU and peak memory (a 2 s
`pidstat` sample missed the short-lived process; no figure is claimed).

### Endpoint events for Vigie (opt-in, everything off by default)

The image carries the *packages* for an optional feed of connection events to
Vigie (`opensnitchd` remote logger, JSON on TCP `127.0.0.1:514` -> a separate
rsyslog instance -> mutual TLS on port 6514 only). **Nothing is enabled, no
listener exists, and `opensnitchd` has no `Loggers` entry.** Enabling it is a
manual operator step, not automated here. Design and the exact steps live in
Snitchwatch `packaging/endpoint-events/README.md` and
`docs/superpowers/specs/2026-10-26-vigie-endpoint-events.md` at the pinned
commit (`build_files/firewall/snitchwatch-system-pins.json`).

What ships:

- `rsyslog`, `rsyslog-mmjsonparse`, `rsyslog-gnutls` (`build.d/64-endpoint-events-packages.sh`).
  The stock `rsyslog.service` and every other unit those packages ship are
  explicitly disabled at build time and pinned off by
  `system-preset/00-bazzite-tower-endpoint-events.preset` (Fedora's own preset says
  `enable rsyslog.*`, which first boot or `systemctl preset-all` would re-apply; the
  build fails if a shipped unit lacks a `disable` line). Never masked: the opt-in
  instance reuses the `rsyslogd` binary. The opt-in instance is its own unit.
- System profile only: four pristine, hash-pinned upstream files in
  `/usr/share/snitchwatch/endpoint-events/` (root:root 0644): `snitchwatch-endpoint-events.conf`
  (the instance's rsyslog config, with `@...@` placeholders), `.nft` (the table that
  lets only root reach `127.0.0.1:514`), `.service`, `-nft.service`. They sit
  in no unit search path, so nothing can enable them by accident or by preset.
  The operator copies them to the `/etc` locations upstream names (units to
  `/etc/systemd/system/`, `.nft` to `/etc/nftables/`, `.conf` edited into
  `/etc/snitchwatch-endpoint-events/rsyslog.conf`). `opensnitchd-logger.json`
  is deliberately not shipped.

Guarantee checks (all offline except the last): `snitchwatch-system-verify.py`
pins the four files' bytes and modes and refuses any enable link or unit copy
for them in the image's `/usr` tree (and, on a staged tree, `/etc`), any
`Loggers` key in either shipped daemon config, and any `opensnitchd-logger*`
file; `tests/smoke.sh` asserts the three packages, `rsyslog.service` and all
package units not enabled, no `.wants`/`.requires` link, no pre-installed
`/etc` config, and no `Loggers` in `/etc/opensnitchd/default-config.json`;
`tests/boot-check.sh` asserts nothing listens on 514 or 6514 and the units are
inactive. The verifier also runs on the booted host (no flag), where it skips the
operator-owned `/etc` checks (enable links, a saved `opensnitchd-logger*.json`
copy), so enabling the feed does not break it. The image build, staging and smoke
pass `--image-tree` and do check `/etc`.

Operating notes once the feed is enabled:

- A `Loggers` entry makes the config differ from the recorded reference, so
  `bazzite-tower-snitchwatch-migrate` and rollback refuse (fail closed, expected).
  Remove the entry first, or restore the reference deliberately.
- The deny opt-in edits only the `DefaultAction` bytes, so `Loggers` survives it.
  Under deny, add an OpenSnitch allow rule for the rsyslog instance's egress to
  Vigie on port 6514, or the forward is blocked.
- Upstream README step 1 (`rpm-ostree install rsyslog ...`) must be SKIPPED on this
  image: the packages are already present.

**Port 514 on loopback is a log-forgery and squat risk.** The daemon's remote
logger is plain TCP with no authentication. Anything that can connect to the
listener can inject daemon-shaped events that the instance would forward under
this host's client certificate. Binding 514 needs root (below
`ip_unprivileged_port_start`), so an unprivileged process cannot squat it, and
the shipped nft table rejects non-root connections and any non-`lo` source for
514. Only root can write to it, and root can always forge. That is why it is
opt-in, why the nft unit must be installed first (the listener unit is
`BindsTo=` it), and why this image never opens 514. Event loss is expected, not
an error. Disabling again: stop and disable the two units, delete the `/etc`
copies and the `Loggers` entry, reload `opensnitch.service`.

Not verified: the package/unit names against the real Fedora 44 repository, the
packages' install-time preset behavior in the real base image, a real image
build, SELinux behavior of TCP 514 on this host, and any live flow to Vigie.

### OpenSnitch eBPF default, the `proc` fallback and the resource baseline

The system profile ships `ProcMonitorMethod: ebpf` with `Ebpf.ModulesPath` pinned to
`/usr/lib/opensnitchd/ebpf` (without the pin the daemon searches
`/usr/local/lib/opensnitchd/ebpf` first, where a stale object could shadow the
image's). That directory holds the per-kernel objects built at image build from
the same OpenSnitch commit as the daemon that loads them (a1353848); `/usr/share/bazzite-tower/ebpf-manifest.json` records
kernel, commit and hashes and `bazzite-tower-opensnitch-ebpf-check` binds it to
the image kernel. The daemon falls back to `/proc` **silently** when the modules
fail to load, so the configured method is not evidence: the runtime check below
decides, and it is wired into system readiness (root) and `ujust tower-health` (one line,
`UNKNOWN` when unprivileged). A runtime `FAIL` makes readiness exit non-zero; a
`WARN` (including the documented `proc` fallback) does not.

> Loading was observed on the laptop on 2026-12-18 (readiness passed with `ebpf`,
> `bpf_link` fds and no fallback warning; see the [changelog](../CHANGELOG.md)). Not
> verified there: that connections are attributed correctly (the fd link name and the system fd floor are
> calibrated; the daemon log strings are verified at source only, see "Runtime check" below).

The system image build fails when the base image lacks a `kernel-devel` matching its `kernel-core`
(deliberate, fail-closed; no degrade path). A base repin PR is
exposed to this; do not merge a red one.

#### `proc` fallback (one key, owner-operated)

If eBPF misbehaves (runtime check `FAIL`, high CPU, missed connections), switch
to the `/proc` monitor. Exactly one key changes; every other key is preserved.
Agents do not edit host configuration, invoke sudo or restart services.

```bash
sudo sh -c 'umask 077; exec flock -n /run/lock/bazzite-tower-snitchwatch-migration.lock sh -c "$1"' sh 'f=/etc/opensnitchd/default-config.json; trap "rm -f -- \$f.new" EXIT; jq ".ProcMonitorMethod=\"proc\"" "$f" >"$f.new" && chmod 0644 "$f.new" && mv "$f.new" "$f" && if command -v restorecon >/dev/null; then restorecon -- "$f"; fi' && sudo systemctl restart opensnitch.service
sudo /usr/libexec/bazzite-tower-opensnitch-ebpf-check --runtime   # expect RESULT: WARN: ... proc fallback
```

The migration lock (`/run/lock/bazzite-tower-snitchwatch-migration.lock`, held
by the migration helper; `flock -n` refuses instead of waiting) serializes this
edit against the helper: Linux filesystem exchange cannot conditionally replace
a file against arbitrary uncoordinated root writers. `umask 077` makes a lock
created here root-owned mode 0600, which is what the helpers demand of it; the
inner shell removes a half-written `.new` file if `jq` fails and restores the
SELinux label after the move. To go back to eBPF, set the
key to `"ebpf"` the same way, restart, and run the runtime check. The pinned
`Ebpf.ModulesPath` is part of the contract for both methods (never remove it);
with `proc` the readiness contract and `migrate` still pass and readiness
reports a `WARN`: that is by design, not drift. A locally modified
`/etc/opensnitchd/default-config.json` stops tracking the image through the
bootc `/etc` 3-way merge, so a config kept at `proc` stays at `proc` after an
upgrade (readiness `WARN` until you switch it back). Compare with
`diff /usr/share/bazzite-tower/opensnitchd-default-config.json /etc/opensnitchd/default-config.json`
(system profile reference: `opensnitchd-system-bridge-config.json`). An
un-upgraded `/etc` holding the previous `proc` config (no `Ebpf.ModulesPath`)
still migrates with `bazzite-tower-snitchwatch-migrate`.

Any other `ProcMonitorMethod` (for example `audit`) is refused by readiness and
by `ujust snitchwatch-deny`.

#### Resource baseline (reporting only)

To compare the two methods use the same candidate digest, workload, GUI, power
state and observation lengths in each mode, with all other configuration fixed;
record digest, kernel, daemon identity and the runtime-check result with the
measurements. Allow two minutes of warmup, sample ten minutes idle, then ten
minutes of a repeatable normal workload. The sampler needs only Python's
standard library and reads MainPID and `/proc/PID/stat`; it collects no network
payloads, connection details, command lines, environment or tokens. Optional
`--pid gui=PID` includes a GUI process selected by the owner (reacquire after a
GUI restart). Run each window with the GUI/bridge mode held constant:

```bash
# Run as the owner. sudo permits reading cross-account proc entries only.
sudo /usr/libexec/bazzite-tower-snitchwatch-resources --duration 600 --interval 5 > ebpf-idle.json
sudo /usr/libexec/bazzite-tower-snitchwatch-resources --duration 600 --interval 5 > ebpf-workload.json
```

Repeat as `proc-idle.json` and `proc-workload.json` after the fallback above.
JSON includes each PID/start tick, monotonic sample time, interval CPU
percentage (100% = one fully busy core; can exceed 100%), RSS and threads, plus
CPU median/p95, RSS initial/final/peak and observed restart count. CPU is the
change in utime+stime divided by actual elapsed monotonic time and clock ticks,
never lifetime CPU. Compare matching windows and retain raw series;
unavailable/permission-denied samples and PID reuse/restarts invalidate an
unbroken comparison. Samples spanning a missing process or identity change have
no CPU percentage. Short-lived restarts between observations may be missed;
extra child processes are outside the sampled PID's accounting. No automatic
resource thresholds or performance claims follow from the report. During each
matching window also collect full-host CPU/memory (`vmstat -w 5 121`) and
per-process CPU/RSS (`pidstat -u -r -h -p ALL 5 120`) in parallel, keeping
GUI/bridge/scanner activity attributable. Sum-of-process RSS double-counts
shared mappings; retain the host memory figures as well. Compare DNS lookups,
new connections, reconnects and owner-operated suspend/resume. A performance
improvement alone does not establish correctness. The full
`tests/boot-check.sh` gate's whole-boot `unable to load eBPF module` assertion
stays strict: a failed eBPF interval leaves boot-journal evidence even after
switching to `proc`; report that interval separately, do not call the gate
clean or erase the evidence.

Policy writers must serialize edits with the migration helper using
`/run/lock/bazzite-tower-snitchwatch-migration.lock`. Linux filesystem exchange
cannot conditionally replace a file against arbitrary uncoordinated root
writers. The helper verifies the displaced config's bytes and security metadata
before activation. If they changed, it retains that inode under the root-owned
mode-0700 migration journal directory, records `recovery-required`, and leaves
OpenSnitch stopped. Automatic rollback refuses that retained unexpected config;
review the journal and preserved file manually before restoring service.

The [validation report](research/snitchwatch-system-bridge.md) preserves the
October 4–5 artifact tests separately from fresh target-image validation.
The clean GUI release build on supported KDE 6.11 / Qt 6.11.2 and native
bridge 0.1.1 reproducibility passed at source `5c2b44a`. The GUI crate remains
0.1.0 and ships a separate full source/license archive. On October 6–7 a fresh
enforcing-SELinux VM of the candidate built from `d96a7a5` passed 15
consecutive cold boots with no stalled queue, controlled daemon stops, the
migration/refusal checks and default KDE GUI decisions (render, inline Allow,
bridge-restart reconnect, last-GUI fallback, unenrolled-user refusal). The same
gates caught and fixed a daemon queue-reader stall in the earlier `78be87b`
candidate. Keep production deployment and deny-policy changes behind the
remaining rollout gates in that report.

Operating the system candidate:

- OpenSnitch writes its main log to `/var/log/opensnitchd.log`; the journal
  carries only its raw stderr lines.
- Blocklists are admitted in subscription order up to a 2,000,000-host total
  (bridge `AGGREGATE_MAX_HOSTS`, pinned commit). A list past the cap is not
  enforced: its rules are removed and it shows a NotEnforced status with the
  reason "Over the total blocklist size limit". Remove a list to make room.
- A blocklist rule takes effect only once the daemon has loaded it, which can
  lag the bridge's "installed" status (and follows every daemon restart).
  The shipped `LogLevel` is 2 (IMPORTANT), which drops the daemon's Info line
  `N domains loaded, D duplicated, "<file>"`, so a healthy load logs nothing.
  To confirm, set `"LogLevel": 1` in `/etc/opensnitchd/default-config.json`,
  run `sudo systemctl restart opensnitch.service`, then
  `grep -E '(domains|ips) loaded' /var/log/opensnitchd.log`; restore 2 after.
  Warning/Error lines still appear at level 2: `has no usable … entries`, and
  `blocklist "…" refused by the byte budget`, which is retried and leaves the
  rule enabled but with nothing loaded (a list already loaded keeps its old
  content).
- If a netfilter queue reader stops while its queue is still bound, the daemon
  logs `netfilter queue reader N stopped: …`, leaves through its normal
  cleanup and exits 1. systemd restarts it after `RestartSec=30`; until then
  `QueueBypass` lets traffic through unfiltered whatever the
  `DefaultAction`. Verified on the r4 VM (2026-10-08 UTC) by closing
  the queue socket: the daemon exited 1 within 0.4 s and restarted 30 s
  later; 44 of 45 test requests during the gap succeeded.
- Explicit deny rules can still leak through the primary queue's hand-off.
  The C reader gives each new-connection packet 1 ms to reach a worker; on
  timeout it accepts the packet before any rule lookup (fail-open, upstream
  behaviour), and conntrack then passes the whole connection. The host journal
  holds at least 398 such lines since 2026-11-04 (165 of them from 2026-11-25 to
  2026-11-29, no attacker), all on queue channel 1 (the primary queue; re-counted
  2026-12-04). The count is a lower bound for two reasons: journald rate
  limiting can drop lines, and journal rotation/retention drops old ones (the
  oldest line, 2026-11-04, is probably the retention boundary, not the first
  timeout ever). The daemon
  patch with `patchSha256` `41022147…` gives the worker channel a one-packet
  buffer, which removes the known cause (the dispatcher stuck behind busy
  workers). The timeout and its accept remain. Keeping fail-open or returning
  `NF_DROP` on that timeout is an **open owner decision**: fail-closed costs a
  new-connection stall per timeout, about 1 s for TCP and 1-5 s for DNS.
  - Any image: count the journal lines. This is a lower bound, because
    journald rate limiting can drop lines and journal rotation/retention
    discards old ones.
    `journalctl -u opensnitch | grep -c 'Timed out while sending packet to queue channel'`
    (channel 1 is the primary queue).
  - Images whose shipped patch carries the counter
    (`sha256sum /usr/share/snitchwatch/daemon/opensnitch-shutdown-repair.patch`
    gives `41022147…`, or a later repin that keeps it) also write
    `grep 'hand-off timeouts:' /var/log/opensnitchd.log | tail -n 3`.
    Each line is warning level, so the shipped `LogLevel` 2 writes it. It gives
    one queue's total since the daemon started, and is exact where present
    (counted in the daemon, not the journal). Only `primary` lines mean
    explicit denies may have been skipped. `repeat` lines are 1 s requeue
    timeouts for connections that matched no rule; they bypass only the
    `DefaultAction`. A line is written only when a total changed, at most once
    per queue per 10 s, so a flood cannot fill the disk. A missing line covers
    only time up to the last 10 s check: timeouts in the last stretch before
    the daemon exits are never written. Older images never write this line.
- Before the 22-file and later daemon patches, a daemon stop during reboot could log
  `Queue.destroy() idx=1, nfq_destroy_queue() not closed: -1`. The queue was
  unbound anyway; a stale verdict error confused libnfnetlink. The patch now
  drains pending replies first and logs the `errno` if destroy still fails
  ([investigation](research/opensnitch-nfq-destroy/README.md)).
- While one prompt is pending, opensnitchd applies the default action to other
  new connections without asking; the GUI banner says so. Answer pending
  prompts promptly.
- The GUI's inline Deny answers "this time" only: the daemon keeps no rule,
  so a retrying program is asked again, and while that prompt is pending
  other new connections get the default action (`allow` in both current
  profiles; deny requires explicit operator opt-in). To block, open the row and
  Deny with "Until quit" or "Forever" (verified on the r5 VM).

### System daemon evidence checks

Use a disposable Tower VM with the system daemon and matching bridge and GUI
builds. Record the image digest and all source revisions. These checks require
the daemon’s negotiated evidence support. The legacy daemon lacks it.

To record a machine’s state first, run `scripts/tower-acceptance.sh` from a
checkout on the host, without sudo. It is read-only and prints the booted and
staged image digests, source revisions, both installed-file verifiers, unit and
socket state and the daemon-to-bridge connection. Anything it cannot read is
`UNKNOWN`. Exit status is 0 when every check passes, 1 on any `FAIL` and 2 on
`UNKNOWN` or `WARN`. The eBPF runtime check needs root, so a normal run exits 2.
It only lists the checks below: they stay manual.

- Trigger a refused update to a confined test list. Check
  `/var/log/opensnitchd.log` for the refusal and confirm that Blocklists and
  Daemon Health both show the aggregate warning. “Rule installed” confirms
  rule acceptance only. Aggregate results cannot prove which list contents
  are enforced.
- While the warning is visible, change an existing test rule’s action on
  disk without changing the rule count. Confirm the daemon accepts it and
  Rules updates without a bridge restart. The warning should persist.
  Check rule creation and removal too. Reload valid list contents and verify
  both warnings clear. Repeat the refusal and disconnect to verify both
  views discard stale session evidence.
- With a monitor fallback alert active, reconnect the same daemon after more
  than three seconds. The alert should return when its stream becomes current.
  Overlap the old and replacement streams and confirm the old process’s alert
  does not transfer. A startup alert from the replacement should survive its
  handshake. Untagged alerts must not overwrite a tagged stream’s evidence.
  Run a diagnostics recheck and verify old fallback evidence stays cleared
  on reconnect.

### Runtime check: is the daemon really using eBPF?

The daemon falls back to `/proc` silently when the eBPF modules fail to load,
and the packaging check cannot see that. Read-only runtime check (root, to read
`/proc/<pid>/fd`; writes nothing, never signals the daemon):

```bash
sudo /usr/libexec/bazzite-tower-opensnitch-ebpf-check --runtime [--detail]
```

It reads `ProcMonitorMethod` from `/etc/opensnitchd/default-config.json`,
counts `anon_inode:bpf_link` fds of the `opensnitch.service` MainPID and scans
`/var/log/opensnitchd.log` from the unit's start (taken from systemd as an epoch,
so timezone-independent; log stamps are read as UTC when the config says
`"LogUTC": true`, else as local time; the daemon colours its log file, so well-formed
ANSI colour codes before a stamp are skipped). The last line is
`RESULT: PASS|WARN|FAIL: <reason>`; exit 0 for PASS/WARN, 1 for FAIL, 2 usage.
Every exit path of `--runtime` ends in such a line (an unexpected error is
`RESULT: FAIL: internal error (<type>)`). Wrappers must parse ONLY the final
anchored line `^RESULT: `; `--detail` lines (escaped, but still log-derived) are
for humans.

- PASS: method `ebpf`, at least the floor of bpf_link fds, no fallback warning,
  the log reaches back to the unit start and at least 17 bpf_link fds are present.
  `bpftool` program names of the daemon
  pid (when bpftool exists) are listed in the reason; not required yet.
- WARN: method `proc` (the documented fallback, shipped today); or
  `opensnitch-procs.o not available` (partial eBPF, no exec events); or fds
  below the floor; or the log is unreadable (not a regular file, a symlink, or
  missing); or `log does not cover the unit start (rotated?)` (the first stamp
  in the readable 8 MiB log tail is later than the unit start, or the tail has
  no parseable stamp at all (empty log, rotated or truncated, or a changed
  stamp format such as `LogMicro`): a fallback warning could be missing, so it
  never counts as PASS; re-run after the daemon logged again or inspect
  `journalctl -u opensnitch.service`).
- FAIL: `silent /proc fallback` (method `ebpf` but zero bpf_link fds, or
  `error starting ebpf monitor method` logged since start); daemon not running;
  method not `ebpf`/`proc`; config or `/proc/<pid>/fd` unreadable; the MainPID
  is not `opensnitchd` or changed during the check. When the unit start time is
  unknown, every fallback line in the log counts and the FAIL says `(start time
  unknown: log not time-bounded, may be stale; restart the daemon and re-run)`:
  fail-closed, restart `opensnitch.service` and re-run.

Deny opt-in (`bazzite-tower-snitchwatch-deny on`) under `ebpf` requires a clean
runtime `PASS`: every WARN (partial eBPF, log not covering the unit start,
unreadable log, below the fd floor) and every FAIL or timeout refuses it, since
each leaves a silent fallback unruled out. A below-floor WARN (fewer than 17
on the system profile) therefore also blocks it. The `proc` fallback may still opt in.
After a restart, a settled good verdict (one that followed a startup "no bpf_link
fd" FAIL) is confirmed by a second run 2 s later; a worse confirming run wins.

The check reads the on-disk config, not what the daemon loaded: after editing
`/etc/opensnitchd/default-config.json` restart the daemon before trusting the
result. The test-only flags `--config/--log/--proc-root/--systemctl/--bpftool`
are refused as root unless `BAZZITE_TOWER_EBPF_CHECK_TESTING=1`.

`--detail` prints the raw calibration data (fd count by link type, `bpftool`
program names for the daemon pid when bpftool exists, config value, MainPID,
unit start time, matching log lines) for owner gate A to paste back.

The link name is verified on the real kernel (7.3.4-ogc8.1, opensnitchCommit
a1353848): a healthy eBPF daemon holds 17 `anon_inode:bpf_link`, 17
`anon_inode:[perf_event]` and 10 `anon_inode:bpf-map` fds and zero
`anon_inode:bpf-prog` (the Go loader closes program fds after attaching), so
`bpf_link` is the signal; the `bpftool prog show` pids field is empty in that
state and is not used for the verdict. The system-profile fd floor is 17 (owner gate A, observed
2026-11-23; `bpftool link show` for the daemon pid: 9 kprobes (tcp_v4_connect x2,
tcp_v6_connect x2, inet_dgram_connect x2, iptunnel_xmit, udp_sendmsg,
udpv6_sendmsg), 3 uprobes on libc.so.6 (DNS module), 5 tracepoints
(sys_enter/exit_execve, sys_enter/exit_execveat, sched_process_exit); the optional
udp_tunnel6_xmit_skb kprobe is not attached, so 18 is also healthy). Upstream logs a
lost kprobe attach only at Warning, so a partial load leaves no fallback line and
the floor is the only guard. If the bridge profile file is unreadable or names an
unknown profile, the check uses the conservative floor 1 and reports `WARN` (the
system floor was not applied). Verified at source
level only: the log strings (daemon commit a1353848,
`daemon/procmon/monitor/init.go` lines 116 and 106), NOT observed in a live
failing run. Wired into system
readiness (after the config contract; `FAIL` refuses, `WARN` is reported),
`ujust tower-health` (final `RESULT` line, `UNKNOWN` unprivileged) and, as a
soft check only, `tests/boot-check.sh` (whether kprobes can load inside the podman
systemd container is unverified).

### Reserved tower rules (system profile): OS updates and DNS

**OS updates.** Owner decision 2026-10-17: OS image updates
must always work, GUI or not. The system profile therefore ships a second
reserved rule, `/etc/opensnitchd/rules/000-snitchwatch-tower-os-update.json` (allow,
`always`, `precedence: false`, so any matching deny or blocklist rule still
wins). It matches only when all four hold: process path `/usr/bin/skopeo` or
`/usr/bin/rpm-ostree`; uid 0 or 65534; destination port 443; TCP. Why those:
`bootc upgrade`/`switch` (also `uupd`, `bootc-fetch-apply-updates`) and
`rpm-ostree upgrade` pull through containers-image-proxy, which spawns
`skopeo experimental-image-proxy` — the registry connection is skopeo's, not
bootc's. bootc 1.16.9 runs it as root; rpm-ostree 2026.2's vendored ostree-ext
drops it to `nobody` (65534) via `setpriv` when `rpm-ostreed` runs under
systemd. `rpm-ostreed` itself (`ExecStart=+rpm-ostree start-daemon`, root)
fetches layered-package repo metadata in-process. No host match: ghcr.io
redirects blobs to `pkg-containers.githubusercontent.com`. Like the fetch rule,
its digest is pinned in `verify-system-manifest.py`, so editing or deleting it
fails verification.

Pulls also need name resolution, so a third reserved rule,
`/etc/opensnitchd/rules/000-snitchwatch-tower-resolved-dns.json`, lets the system resolver
always reach DNS: process path `/usr/lib/systemd/systemd-resolved`, a system
uid (0–999, regexp — `systemd-resolve` is allocated at build time: 990 on this
image, not the 193 `sysusers.d` asks for), destination port 53 or 853 (DNS,
DNS-over-TLS), UDP or TCP. A normal user (uid ≥ 1000) running the binary
themselves does not match, so it is not a DNS exfiltration channel for them;
any app can still tunnel data inside ordinary lookups through the resolver,
as with any DNS allow. Same pinning and `precedence: false`. It coexists with
a local `010-allow-systemd-resolved.json` and with Snitchwatch's opt-in
"dns-resolved" recommended rule (`snitchwatch-default-dns-resolved`): all are
allows, and the bridge only manages names under its own prefixes
(`snitchwatch-default-`, blocklist `z00-`/`900-`), so it neither flags nor
deletes the tower files.

Both tower rules are named under the bridge's reserved packaged prefix
`000-snitchwatch-`, so the bridge shows them read-only and refuses any GUI
change, toggle or delete of them (Snitchwatch 7bf3f19: `read_only_reason`,
`refuse_reserved_name`, `DaemonCommands::send`); it never rewrites or deletes
them itself. If one is edited or removed anyway (as root), the verifier and
smoke checks refuse; restore the image copy and restart the daemon:

    sudo install -m0644 -o root -g root /usr/etc/opensnitchd/rules/<name>.json /etc/opensnitchd/rules/
    sudo systemctl restart opensnitch.service

with `<name>` `000-snitchwatch-tower-os-update` or
`000-snitchwatch-tower-resolved-dns`. Accepted risk: these are
`precedence: false` allows, so a deny rule or blocklist that a GUI member adds
and that matches the same connection (for example a blocklist containing
`ghcr.io` or `pkg-containers.githubusercontent.com`, or a deny for
systemd-resolved) still wins and can block updates. That is by design: deny
always beats these allows.

## Upstream base attestation check (observe / enforce)

`base-refresh.yml`'s `resolve` job, after resolving the upstream digest and before
anything is built on it, runs `gh attestation verify
oci://ghcr.io/ublue-os/bazzite-nvidia-open@sha256:... --repo ublue-os/bazzite
--signer-workflow ublue-os/bazzite/.github/workflows/build.yml --cert-oidc-issuer
https://token.actions.githubusercontent.com --source-ref refs/heads/main
--deny-self-hosted-runners` (default predicate: SLSA `https://slsa.dev/provenance/v1`). `--repo` and `--source-ref` match exactly; `gh` turns `--signer-workflow` into a prefix match, so it narrows the signer to workflows under that path rather than pinning one file.
Upstream publishes no key-based cosign signature for current digests, only this keyless
GitHub build-provenance attestation, so the earlier pinned-key check was removed. The
identity constants live in `ci/base-refresh.py` (`UPSTREAM_*`), not in the policy. The
code also requires gh's JSON to contain a statement of that predicate type whose subject
is exactly the digest. The mode is `upstreamVerification.mode` in
`.github/base-refresh-policy.json`:

- `observe` (shipped default): the result is a `::warning::` annotation, the job summary
  ("Upstream base attestation") and the `upstream_signature` job output (`verified` /
  `unverified`). Any failure (no attestation, wrong workflow/repo/ref, gh missing, GitHub
  API or Sigstore trust root unreachable, timeout, no token, malformed or non-UTF-8 output, any unexpected runner error) is
  recorded and the refresh continues. Not part of the signed build provenance.
- `enforce`: any of the same failures fails the `Verify upstream build-provenance
  attestation` step, so nothing builds, signs or publishes; `:stable`/`:latest` stay on
  the last good image.

Reading the observe result: open the run's `resolve` job summary. `verified` with no
warning means gh accepted the attestation for the exact digest. `UNVERIFIED` shows the
first 250 characters of gh's error: "no attestations found" or a SAN/repository mismatch
means upstream changed how or where it builds (re-check the signer workflow, repo and
ref below before touching anything); timeouts/"trusted root"/"dial tcp" are transient
GitHub or Sigstore outages. The step needs only the job's `contents: read` token (public
attestation API) and has a 5 minute cap; the token is exposed to that step alone.

Owner checks before flipping to enforce, with real commands (the agent that wrote this
could not run them):

    gh attestation verify oci://ghcr.io/ublue-os/bazzite-nvidia-open@sha256:<digest> \
      --repo ublue-os/bazzite --signer-workflow ublue-os/bazzite/.github/workflows/build.yml \
      --cert-oidc-issuer https://token.actions.githubusercontent.com \
      --source-ref refs/heads/main --deny-self-hosted-runners --format json | head -c 600

Then one dispatched `base-refresh.yml` run on main must show `upstream_signature=verified`
and no warning, ideally across several days (including a digest built from a different
trigger/ref, which `--source-ref` would reject), then a reviewed PR changes only
`"mode": "observe"` to `"enforce"`. If upstream moves its build workflow or branch,
`enforce` fails closed until a reviewed PR updates the constants and tests. The PR `system-stable` verify leg in `build.yml` is not covered by this check.

## Docker without silent root

Two groups give your everyday account root without a password prompt: `docker`
and (until the polkit change in `49-bazzite-tower-libvirt-manage.rules`)
`libvirt`/`wheel` for read-write `qemu:///system`. The image now makes libvirt
manage ask for a password. This section covers the Docker half. Everything here
is run by the owner on the laptop; nothing is automated.

**1. Why.** Docker's post-install page states: "The `docker` group grants
root-level privileges to the user." (docs.docker.com/engine/install/linux-postinstall,
section "Manage Docker as a non-root user"). A member can ask the daemon to
mount `/` or start a privileged container.

**2. Move everyday use to rootless podman (host steps, in order).**
1. `docker context ls`, then `docker context use podman`. The `podman` context
   points at the rootless socket `unix:///run/user/1000/podman/podman.sock`
   (owner-verified 2026-11-19).
2. Verify with a harmless container, for example `docker run --rm hello-world`.
3. Before going further, try every compose project you rely on, especially the
   GPU ones (`gpus:` / nvidia device reservations) and any `network_mode: host`.
   UNVERIFIED: whether nvidia compose files work through podman's Docker-compatible
   API (podman prefers CDI, e.g. `--device nvidia.com/gpu=all`). Do not remove
   yourself from `docker` until these work or you have accepted `sudo docker`.
4. Only then: `sudo gpasswd -d $USER docker`, log out and in. Keep `sudo docker`
   for the rare rootful need.

**3. The trap.** `ujust enable-docker` re-adds you to `docker` every time it runs
(`system_files/usr/share/ublue-os/just/60-custom.just:110-112`, the
`usermod -aG docker` branch). Do not rerun it. If you do, remove yourself
again with `sudo gpasswd -d $USER docker`. (Splitting that recipe is deliberately
deferred.)

**4. Honest ceiling.** With both paths closed the result is "root at your next
`sudo`", not "no root": code running as your user can still wrap `sudo` and
capture the password you type next. The Cloison plan already accepts this: its
section 2 lists "KWin and the whole Plasma session" in the host TCB ("This is a
desktop host, not a Qubes dom0") and "a malicious owner" as out of scope
(`docs/prp/cloison-kvm-compartments.md`).

**5. Verify the libvirt change on the laptop** (after booting an image with the
rule; from a normal terminal in your session):

```
pkcheck --action-id org.libvirt.unix.manage  --process $$ ; echo $?   # expect 2 (challenge)
pkcheck --action-id org.libvirt.unix.monitor --process $$ ; echo $?   # expect 0 (allowed)
```

Before the change both print 0. An exit 0 for manage within about 5 minutes of
typing a password is the cached grant, not a failure of the rule. `ujust vm-list`
and `ujust vm-net-status` are read-only and stay prompt-free; `virt-manager` and
read-write `virsh` ask once, then are cached for about 5 minutes.

**libvirt-dbus is no longer installed.** `cockpit-machines` pulled it in, and it
let any `libvirt`-group process do read-write `qemu:///system` over the system
bus with no prompt: `/usr/share/dbus-1/system.d/org.libvirt.conf:15-16` allows
group `libvirt` to send to `org.libvirt`, and the daemon (user `libvirtdbus`) is
granted manage = YES by `libvirt-dbus.rules`, without a polkit check on the real
caller. So `cockpit-machines` was removed (`70-guards-monitoring.sh`) and the
Cockpit "Virtual Machines" page is gone; `virt-manager` and `virsh` are
unaffected. `ujust fix-vm-groups` adds you to `libvirt`; that is fine now, since
`libvirt`-group manage needs a password through the 49- rule. Rollback: revert
the change and rebuild, or `sudo bootc rollback` and reboot.

## Docker CE repo key pin and rotation

`build_files/build.d/30-docker-ce.sh` downloads Docker's repo signing key over https
and passes it to `verify_gpg_key` (`build_files/lib/verify-gpg-key.sh`), which
requires **exactly one** key whose full primary fingerprint equals `DOCKER_GPG_FPR`
(set at the top of `30-docker-ce.sh`). Only that verified key is installed, to
`/etc/pki/rpm-gpg/RPM-GPG-KEY-docker-ce`; the single `[docker-ce-stable]` section of `docker-ce.repo` uses
`gpgkey=file://` with `gpgcheck=1`. `tests/smoke.sh` asserts the key file exists and
that no docker repo file points at a remote key.

If Docker rotates its key, or the downloaded file ever carries a second key, the build
fails (every PR build and the daily refresh) with `Docker CE GPG key fingerprint
mismatch: got <x>, want <y>`. Recovery is a reviewed PR:

1. Take the new fingerprint from Docker's own documentation
   (https://docs.docker.com/engine/install/fedora/), **not** from the failing log: the
   log shows only what was downloaded.
2. Update `DOCKER_GPG_FPR` and anything in `tests/test-docker-ce-gpg-pin.sh` that
   repeats the value (`grep -rn <old fingerprint> .`).
3. Merge, then repin the policy `sourceCommit` so the next refresh builds it (the
   refresh builds the policy's commit, not main).

Status: the pinned value is Docker's documented release-key fingerprint as recalled by
the author; it was never fetched live from a sandbox, but CI built all three image
variants with it (PR #240).

## Disk-mount prompt for the system disk

**What happened (2026-12-01).** The system btrfs spans two LUKS devices. The mount
table names only one, so udisks showed the other member as an unmounted disk. A
password approved in Dolphin made udisks follow fstab and mount the read-only root
subvolume over `/` and `home` over `/var/home`, repeatedly. New systemd sandboxes
then saw a `/` without `/etc` ("Failed to set up mount namespacing") and the staged
update was lost until reboot.

**What the image does now.** `/usr/share/polkit-1/rules.d/48-bazzite-tower-udisks-mounted-btrfs.rules`
answers `NO` (no prompt) for udisks `filesystem-mount-system`, `filesystem-mount-other-seat`
and `filesystem-fstab` when the target is btrfs and `/sys/fs/btrfs/<fsid>` exists (the
kernel creates it only for a mounted filesystem). It names no UUID and never grants
anything: if a detail key is missing, the UUID is malformed, or the helper fails, the
rule returns nothing and polkit asks for an admin password as before. The plain
`filesystem-mount` action (USB sticks, SD cards) is not named, so those mount as before.
Offline logic test: `tests/test-udisks-mounted-btrfs-polkit-rule.sh` (mocked polkit
engine, CI). It does not prove real polkitd behaviour.

**Verify on the laptop (after the image is deployed).**

```bash
# Expect "not authorized" and NO password dialog:
pkcheck --action-id org.freedesktop.udisks2.filesystem-mount-system --process $$ \
  --detail id.type btrfs --detail id.uuid "$(findmnt -no UUID /)"; echo rc=$?
# Control, a UUID that is not mounted: expect it to still ask for authentication:
pkcheck --action-id org.freedesktop.udisks2.filesystem-mount-system --process $$ \
  --detail id.type btrfs --detail id.uuid 00000000-0000-0000-0000-000000000000 -u; echo rc=$?
journalctl -u polkit -b 0 | tail   # no spawn / sandbox errors from the rule
```

Then plug a USB stick and mount it from Dolphin: it must work as before. If the first
command still prompts, polkitd's sandbox blocked the helper or the detail keys differ:
the rule fails open to today's behaviour, so use the local mitigation below.

**Optional local hide (not in the repo, keeps the UUID off GitHub).** A file in
`/etc/udev/rules.d/` setting `ENV{UDISKS_IGNORE}="1"` for the system filesystem UUID
hides the device from file managers; confirm with `udisksctl info -b <dev>` showing
`HintIgnore: true`.

**Rollback.** Revert the change, or create an empty
`/etc/polkit-1/rules.d/48-bazzite-tower-udisks-mounted-btrfs.rules` (same name, `/etc`
wins), or `sudo bootc rollback`.

## Common issues

| Symptom | Cause | Fix |
|---|---|---|
| Wi-Fi gone after a rebase | stale `wifi.backend=iwd` with iwd not enabled | the `wifi-backend-guard` service auto-recovers on boot; inspect with `ujust wifi-debug` |
| `virtqemud` won't start | upstream change dropped the `qemu` system user | rebuilt/guarded in `build_files/build.d/40-sysusers-fixup.sh`; the smoke + boot tests catch regressions |
| Can't manage VMs as your user | user not yet in `kvm`/`libvirt` | `ujust fix-vm-groups`, then re-login (the first-boot oneshot adds the first user automatically) |
| Docker command cannot connect | Docker is intentionally disabled by default | Run `ujust enable-docker`, acknowledge that the Docker group is root-equivalent, then re-login |
| Libvirt NAT guests cannot reach the default uplink after Docker starts | Docker's `DOCKER-USER` chain was not created or the active NAT bridge lacks an IPv4 address | `sudo systemctl restart docker.service`; inspect `journalctl -u docker.service -b`; the post-start helper refuses to create a missing Docker chain but does not fail Docker itself. Changes in libvirt's network state directory (path unit) and the 10-minute self-heal timer and NetworkManager route/VPN/reapply events retry it. From a repository checkout, run `just test-docker-libvirt-forwarding` on a suitable host. |
| `docker.socket` fails at boot (`Failed to resolve group 'docker'`) | the `docker` group wasn't baked into the image (stale gshadow orphan made `systemd-sysusers` abort, so the group got created late) | `build_files/build.d/40-sysusers-fixup.sh` now strips all shadow/gshadow orphans and bakes `groupadd -r docker`; the smoke test asserts the group exists |
| Display flicker / ~30s sluggish wake | i915 PSR/DC or `deep` suspend on Meteor Lake | baked kargs disable PSR/DC and pin `s2idle`; verify `cat /sys/power/mem_sleep` |
| `cat /proc/cmdline` shows `mem_sleep_default=deep` despite `20-suspend.toml` declaring `s2idle` | [`bootc` docs](https://bootc.dev/bootc/building/kernel-arguments.html) mark it **undefined behavior** when a kargs.d value changes across versions of the same fragment (this one shipped `deep` before PR #16 corrected it to `s2idle`) — once a value like this is baked into a deployment's persisted kernelopts, later `bootc upgrade`s can keep carrying the old value forward instead of reconciling to the fragment's current content. Confirmed on this machine 2026-09-19: `rpm-ostree kargs` showed `deep` on a deployment built long after the `s2idle` fix landed. **Harmless in practice on this hardware**: `cat /sys/power/mem_sleep` reports only `s2idle` — the firmware exposes no `deep` state at all, so the stale karg has nothing to select and resume is not currently degraded by it. One observed effect: `rtcwake -m mem` asks for the stale `deep` and fails with `write error` (2026-11-04; see "Testing suspend/resume"); desktop suspend on 2026-12-03 made the same failed `deep` attempt, then fell back to `s2idle` (which slept in 8 of 15 attempts that day; see "Testing suspend/resume"). Worth fixing for hygiene (declared intent should match reality) and because a future firmware/BIOS update could theoretically add a `deep` state this karg would then actually select, not because anything is broken today | one-time local correction, which then persists correctly across future upgrades the same way the wrong value did. Run `rpm-ostree kargs` bare first to confirm the deployment actually carries `deep` — `--delete` fails if it doesn't: `sudo rpm-ostree kargs --delete=mem_sleep_default=deep --append=mem_sleep_default=s2idle`, then reboot. Re-check any OTHER kargs.d fragment you edit after its first deploy — this isn't specific to suspend, it's a general bootc kargs.d gotcha |
| No audio; journal floods with `FW reported error: 9` / `failed to create module pipeline` | SOF topology ABI (3.29) newer than the kernel's SOF driver ABI (3.23); no ABI-≤3.23 firmware in repos to downgrade to | `25-audio-sof-bypass.toml` forces the legacy HDA driver (`snd_intel_dspcfg.dsp_driver=1`), sidestepping SOF; verify `journalctl -k \| grep -i dsp_driver` |
| Frequent corrected MCEs in the journal | machine-check events need per-event bank/status decode; zero EDAC `igen6` counters alone do not exclude DRAM faults | `rasdaemon` records/decodes them; `mcelog` is masked (its trigger tried to offline a CPU). Decode with `sudo ras-mc-ctl --errors` |
| `smartd` warns of media errors / available-spare drop | NVMe wear or developing fault | `journalctl -u smartd`; confirm with `sudo smartctl -a /dev/nvmeN`; a falling available-spare or rising media-error count is an escalation/back-up signal |
| Secure Boot refuses the image | — | the image kernel is signed with the shared ublue MOK (already enrolled on ublue/Bazzite hosts); no MOK work needed when switching ublue↔bazzite-tower |
| Black screen at login, no prompt, after a deployment update | KDE Plasma package-family skew — `kwin` landed a point release ahead of `kscreenlocker` in that day's dnf transaction (`kwin_wayland: undefined symbol: ...inhibitSuspend()`, exit 127, no compositor); recurred twice, see `docs/research/kwin-screenlocker-abi-2026-07-26/` and `-2026-08-08/` | roll back to the previous deployment via the GRUB menu or `rpm-ostree rollback`; `build.d/05-pin-kde-packages.sh` now excludes the KDE Plasma/KWin family from this build's own dnf transactions, and `tests/smoke.sh` fails the build if `kwin`/`kscreenlocker` don't share a major.minor version |

## Audio: SOF bypass (legacy HDA)

**Hardware** (verified on the live box): Realtek **ALC287** HDA codec (headphones +
analog/headset mic), **TI TAS2781** smart-amp speakers bound to the ALC287 as an HDA
*side-codec* (`tas2781_hda_comp_ops`), Intel HDMI codec, and a 2-mic **DMIC** array
that is SOF/DSP-only.

The kernel's SOF IPC4 driver is at topology ABI **3.23**, but stock
`alsa-sof-firmware` (2025.12.2) ships topologies at ABI **3.29**. When playback
starts on `pcm0p` ("HDA Analog" = speakers/headphones) the kernel sends a
module-create IPC the firmware (ADSPFW 2.14.1.1) can't parse — `failed to create
module pipeline.1` / `ipc error 0x11000007` / `ASoC error (-22) at
snd_soc_pcm_component_prepare` — and PipeWire retries at ~10 Hz (**94k+** errors per
boot, dead audio). Fedora's repos no longer carry an ABI-≤3.23 `alsa-sof-firmware`,
so the firmware **cannot be downgraded** to match the kernel.

- **Fix in the image:** `kargs.d/25-audio-sof-bypass.toml` sets
  `snd_intel_dspcfg.dsp_driver=1`, forcing the **legacy `snd_hda_intel` driver**.
  Because the speakers (TAS2781 via ALC287), headphones, HDMI, and analog/headset
  mic all live on the HDA codec path, they all work on legacy HDA — this is the
  documented SOF workaround (upstream even hardcodes legacy HDA for some ThinkPads
  in `intel-dsp-config`). **Lost:** the 2 internal DMICs and SOF DSP effects. Revert
  by deleting the fragment (re-enables SOF).
- **Verify after reboot:** `journalctl -k | grep -i dsp_driver`,
  `journalctl -k | grep -c "FW reported error: 9"` (expect `0`), and
  `cat /proc/asound/cards` (one HDA card, no SOF storm).
- **Seatbelt (dormant while bypassed):** `…/wireplumber.conf.d/90-tower-sof-backoff.conf`
  shortens the audio node's idle/error suspend window. It only matters if SOF is
  re-enabled (fragment removed); harmless otherwise.
- **Alternative considered, not taken:** overlay a matched ABI-3.23 firmware +
  topology set from [thesofproject/sof-bin](https://github.com/thesofproject/sof-bin)
  or Koji to keep full SOF + the mic array — more complex, depends on an external
  source, and needs per-update version matching. Revisit if the DMIC array is needed.

## CPU MCEs and memory evidence

This Meteor Lake CPU has logged corrected machine-check events (~115/boot in an
earlier observation). Attribution to CPU cache requires the decoded bank/status
and event type. Zero EDAC `igen6` ECC counters do **not** exclude DRAM faults or
establish that the events are harmless. `rasdaemon` collects and decodes supported
events; `mcelog` is masked.

```bash
sudo ras-mc-ctl --summary    # recorded database counts; may span boots
sudo ras-mc-ctl --errors     # decoded per-event detail (bank, address, type)
```

Reading the result:

- **Corrected** means hardware reported recovery for that event. It does not
  establish the cause or that continuing events are harmless. Compare rates,
  decoded banks/status, firmware and microcode revisions across boots; correlate
  with hangs, application crashes and memory failures.
- Corrected errors **localized to a single core / cache line** that recur are a
  possible RMA signal; capture `ras-mc-ctl --errors` over several boots.
- **Any _uncorrected_ MCE is an escalation**: preserve the decode and relevant
  journal, stop workload experiments and seek hardware diagnosis. Follow owner
  recovery procedures; an OS rollback alone does not establish hardware safety.
- `/proc/meminfo` `HardwareCorrupted` is memory currently accounted as poisoned
  by the kernel, in kB. A nonzero value warrants investigation; zero does not
  exclude errors that were corrected, unreported or outside this accounting.
- Missing RAS tools, inaccessible journals or unavailable counters mean
  **unknown**, not zero errors. RAS database counts and journal excerpts have
  different lifetimes; the health helper labels its bounded current-boot window.

**This laptop, as of 2026-12-14.** `ras-mc-ctl --errors` holds at least 5,344
corrected Level-2 cache events since 2026-06-15, every one on `apicid=0x20`, bank `0x14`,
and none with the uncorrected bit set. 4,515 carry threshold status `yellow`,
which Intel defines as corrected errors past the CPU's threshold: still
operating, schedule service. This is consistent with a marginal core (a warranty
matter); whether a lower `platform_profile` changes the rate has not been tested.

Microcode: `microcode_ctl` is layered at the latest Fedora revision by `build_files/build.d/80-ras-microcode.sh`.
Early-load takes effect once the initramfs is regenerated (on a base bump); confirm
the running revision with `grep -m1 microcode /proc/cpuinfo`.

## Boot-chain baseline

`ujust tower-health` ends its report with a "Boot-chain baseline" block that
records what the boot chain actually is on this laptop. The probes only observe:
no enrollment, no `mokutil --import`, no key or kernel-argument change, no
sudo prompt. The compartment design (`docs/prp/cloison-kvm-compartments.md`)
assumes disk encryption and a trusted boot chain, so this makes that assumption
visible. Run `sudo ujust tower-health` for full output; unprivileged runs report
`UNKNOWN (needs root)` for the keyslot probe (and one `Not running as root` header line).

| Probe | Source | Meaning |
|---|---|---|
| Secure Boot | `mokutil --sb-state`, else the `SecureBoot-*` EFI variable | `PASS` enforced; `WARN` disabled, shim validation off, or a non-EFI boot |
| Kernel lockdown | `/sys/kernel/security/lockdown` | `PASS` `integrity` or `confidentiality`; `WARN` `none` |
| Root encryption | `findmnt` + `lsblk -s` to a `crypt` device, `cryptsetup status` | `PASS` LUKS2 (with cipher); `WARN` LUKS1, plain dm-crypt or unencrypted |
| TPM | `/sys/class/tpm/tpm0`, `/dev/tpmrm0` | `PASS` TPM2 with resource manager; `WARN` absent, no resource manager or TPM 1.2 |
| TPM2 LUKS keyslot | `cryptsetup luksDump` tokens (root only) | `PASS` a `systemd-tpm2` token exists; `WARN` none |

`WARN` means "not enabled", not a fault: nothing in this repo requires any of
these. `UNKNOWN` means the state could not be determined (needs root, tool
missing, unreadable) and is never a pass. A healthy result for the compartment
assumptions is Secure Boot `PASS`, lockdown `PASS`, root `PASS LUKS2`; a TPM2
keyslot is optional (it is only needed for unattended unlock). The real values
for this laptop are recorded below.

**Recorded baseline (owner-run `sudo ujust tower-health`, 2026-11-24; booted
45.20261117.1, kernel 7.3.4-ogc8.1.fc45):**

| Probe | Result |
|---|---|
| Secure Boot | `PASS` enabled |
| Kernel lockdown | `WARN` none (not enforced); the Deep Scan reports the same as informational. Owner decision pending: not changed |
| Root encryption | `PASS` LUKS2, `aes-xts-plain64`. Two LUKS2 volumes (one per NVMe) form one btrfs filesystem and are both unlocked at boot by two `rd.luks.uuid=` arguments, so any unattended unlock must cover both |
| TPM | `PASS` TPM2 (`tpm0`, `/dev/tpmrm0`) |
| TPM2 LUKS keyslot | `WARN` at the time of the run. Afterwards (owner-reported) a `systemd-tpm2` token bound to PCR 7 only was enrolled in keyslot 2 of both volumes, next to a passphrase (slot 0) and a recovery key (slot 1) |

The initramfs already carries `systemd-cryptsetup`, the `systemd-tpm2` token plugin and
`tpm2-tss`, and tries the enrolled token on every boot without an `rd.luks.options`
argument. On 2026-12-09, 12-12 and 12-14 the TPM refused it (`TPM policy does not
match current system state`), so the passphrase was asked; the likely cause is a
Secure Boot dbx update changing PCR 7. Check with `sudo ujust tower-tpm-unlock`
and repair with `sudo ujust tower-tpm-unlock reenroll`, which covers both volumes
(Bazzite's `ujust setup-luks-tpm-unlock` handles a single volume and stops on this layout). PCR 7 tracks only the Secure Boot state;
`/boot` is unencrypted and the initramfs and kernel command line are not covered, so
this protects against drive theft but not against a determined attacker with the
machine (a TPM PIN or a GRUB password narrows that). A change to Secure Boot keys or MOK
enrollment changes PCR 7 and falls back to the passphrase; re-enroll with
`sudo ujust tower-tpm-unlock reenroll`.

Offline tests: `tests/test-tower-health-boot-chain.py` (fixtures for every
state above, including the root and non-root paths).

## Update pipeline

`ujust tower-health` prints an "Update pipeline" block after the boot-chain baseline.
It makes a lost or stuck staged update visible: on 2026-12-01 `ostree-finalize-staged`
failed at shutdown (`/etc: No such file or directory`, `226/NAMESPACE`) and the only
trace was a journal line. It is network-free and changes nothing.

| Probe | Source | Meaning |
|---|---|---|
| Staged deployment | `rpm-ostree status --json` (a `staged` entry) and the mtime of `/run/ostree/staged-deployment` | `PASS` nothing staged, or staged for 3 days or less; `WARN` staged for more than 3 days (reboot or investigate); `UNKNOWN` rpm-ostree unusable or the marker unreadable |
| Last finalize | `journalctl -b -1 -u ostree-finalize-staged.service` (last 50 lines) | `WARN` failure text (`Failed to set up mount namespacing`, `Failed with result`, `226/NAMESPACE`, `No such file or directory`); `PASS` `Deactivated successfully` with no failure text; `UNKNOWN` no previous boot, no record (nothing was staged), denied or probe failure |

`UNKNOWN` is unavailable evidence, never a pass. Manual cross-check:
`rpm-ostree status` and `sudo journalctl -b -1 -u ostree-finalize-staged.service`.
The 3-day threshold is a reporting choice, not hardware tuning. A registry-staleness
check (`--check-registry`) is deliberately not implemented: it would break the
helper's no-network contract. UNVERIFIED until run on the laptop: whether the
previous-boot journal is readable without root (it is probably `UNKNOWN` unprivileged),
and that the marker mtime means "staged since".

Offline tests: `tests/test-tower-health-update.py`.

### Known kernel log noise (observed, not faults)

Seen on this laptop in `journalctl -k`, 2026-11-24. None was investigated and none
justifies a configuration change (hardware-tuning rule: evidence for this machine
first):

- `NVRM: GPU0 nvAssertFailedNoLog: Assertion failed: PRH failed to update thermal limit!`
  (NVIDIA 620.70.06). Present in every one of the three most recent boots (147, 1175
  and 453 lines), including a boot with no suspends, so it is not suspend-related.
- `spd5118 18-0050: Failed to write b = 0: -6` with `spd5118_resume returns -6`: the
  temperature sensor on the memory module's SPD hub does not answer after an s2idle
  resume. Intermittent (5 of 9 suspends in one boot, 1 of 1 on kernel 7.3.4). The system
  resumed normally and `rasdaemon` shows no memory errors; it is the sensor, not memory
  data.

**Suspend/resume check on kernel 7.3.4 (owner-run, 2026-11-24):** one
`rtcwake -m freeze -s 5` (5 s s2idle): suspend entry to exit took 7 s, GuC
firmware reloaded on both GPU tiles (HuC shown on GT1), no `cx0`/`pll` or other i915 error. The i915 MTL
resume regression (`docs/research/i915-mtl-resume-2026-06-20.md`) did not recur in this
short test. **Not verified:** a longer or real lid/power-button suspend, and Wi-Fi,
Bluetooth, audio and GPU behavior after wake.

**Resume confirmed fixed (2026-12-10):** the owner reports that resume works on kernel
7.3.6-ogc4.1.fc45 (owner report; no log excerpt captured). The i915 resume regression is treated as
resolved on this machine. The boot-time `GSC proxy ... didn't bind` and `DSB 0 poll error`
lines remain cosmetic noise, unrelated to resume.

## SELinux labels: boot.log

`ujust tower-health` shows the current and installed-policy expected labels for
`/var/log/boot.log`, failed services, and whether the logrotate drop-in path is
present. It prints no file contents. `matchpathcon` is the effective policy
expectation. Missing tools/permissions are **unknown**. The report does not change
the label.

On this machine the owner observed `boot.log` as `var_t` while the installed
policy expected `plymouthd_var_log_t`, causing normal logrotate to fail. The
image-owned `logrotate.service` drop-in runs a fixed-path helper before its
existing rotation command. It calls `restorecon` only for an existing regular,
root-owned, single-link `/var/log/boot.log`; it refuses symlinks and never creates
or recursively relabels files. The current policy determines the expected type,
so another base is not forced to use `plymouthd_var_log_t`. A refused/failed repair
leaves the service failed for investigation. Vendor timer, AC-power condition,
logrotate arguments and rotation policy remain in effect; no forced rotation.

For an existing image without the helper, the owner can inspect and correct the
single file, then retry the normal service on AC power:

```bash
ls -lZ /var/log/boot.log
sudo restorecon -nv -- /var/log/boot.log  # inspect proposed label, no change
# Proceed only if it is the expected regular file, not a symlink/hard-link alias.
sudo restorecon -v -- /var/log/boot.log
sudo systemctl start logrotate.service
systemctl status logrotate.service --no-pager
```

## kvmfr disabled

The Looking Glass `kvmfr` module (base-provided `kmod-kvmfr`) is blocked by
`/usr/lib/modprobe.d/disable-kvmfr.conf` (`install kvmfr /bin/false` +
`blacklist`); owner decision 2026-11-23. The base's boot-time autoload
(`/usr/lib/modules-load.d/kvmfr.conf`) is overridden by a comment-only copy in this
repo, otherwise `systemd-modules-load` would hit the `install` line and fail. The module files stay on disk, and the
`kvmfr.static_size_mb=128` karg, `70-kvmfr.rules` and `ujust install-looking-glass-client`
were removed. Manual load (UNVERIFIED on the host):

```bash
sudo modprobe --ignore-install kvmfr static_size_mb=128
sudo chgrp qemu /dev/kvmfr0; sudo chmod 0660 /dev/kvmfr0   # the udev rule is gone
```

Permanent re-enable: `git revert` the disabling commit.

**Early load (observed 2026-12-04, image F45.20261125):** `lsmod` can still list `kvmfr` with 0 users. The journal shows `systemd-modules-load` inserting it at ~1.7 s, before switch-root, so the initramfs copy of the base autoload runs without the `install` override. It is inert: no `/dev/kvmfr0` and no static devices. The cause is UNVERIFIED because the initramfs is root-only; check it with `lsinitrd /usr/lib/modules/$(uname -r)/initramfs.img | grep -i -E 'kvmfr|modules-load'` as root. Not fixed here; the options are a dracut omit drop-in or leaving it as is.

`kvmfr.static_size_mb=128` may also come from the base's `kargs.d` or from a local
`rpm-ostree kargs` entry (kernel arguments live in /boot, not in /usr; local ones
persist across updates), so it may still appear
on the kernel command line after this repo's karg was dropped. A local one is removed on the
host with `sudo rpm-ostree kargs --delete=kvmfr.static_size_mb=128` (UNVERIFIED). It is harmless (a
parameter of a module that never loads) but UNVERIFIED: after the first boot check
`cat /proc/cmdline` / `rpm-ostree kargs`. `/etc/udev/rules.d/70-kvmfr.rules` and the
base-shipped comment-only `/etc/modprobe.d/kvmfr.conf` are inert once kvmfr is
blocked; do not remove them on this account. The local SELinux mapping for
`/dev/kvmfr0` is owner/base-managed and not touched by the image.

## Wi-Fi: BE200 firmware asserts (desktop freezes)

Symptom: the whole desktop stops for 5–30s, then resumes. Wi-Fi is this machine's
**only** uplink (no ethernet port), so when the BE200 firmware asserts and the
driver resets the chip, every network-dependent process blocks at once and the
machine looks frozen.

```bash
journalctl -k -b 0 | grep -c "Device error - SW reset"   # the metric that matters
```

The signature:

```
iwlwifi: Error sending SYSTEM_STATISTICS_CMD: time out after 2000ms.
iwlwifi: 0x00000084 | NMI_INTERRUPT_UNKNOWN
iwlwifi: 0x20000066 | NMI_INTERRUPT_HOST
iwlwifi: Device error - SW reset
ieee80211 phy0: Hardware restart was requested
```

The host sends a routine statistics command, the firmware never answers, both its
processors take an NMI, and the driver hard-resets the device. Recovery is 5–15s.

**No kernel watchdog catches this.** The soft-lockup watchdog only fires on a CPU
spinning in kernel mode; `hung_task` only after 120s. The CPU is never stalled
here — only network I/O blocks. The iwlwifi error log is the sole reliable signal,
which is why the journal cap must retain weeks of history.

Mitigation: `…/modprobe.d/iwlwifi-be200-stability.conf` sets `iwlmld
power_scheme=1` (CAM — the radio never sleeps). `iwlmld` carries its **own** power
scheme, independent of `iwlwifi.power_save`, and it defaults to 2 (firmware
sleeps); power-save sleep/wake transitions are the suspected trigger.

```bash
cat /sys/module/iwlmld/parameters/power_scheme    # want 1

# apply without a reboot
sudo nmcli radio wifi off
sudo modprobe -r iwlmld && sudo modprobe iwlmld
sudo nmcli radio wifi on
```

Revert by deleting the file. If asserts continue with `power_scheme=1`, power save
is not the trigger — the next discriminator is a **real AP instead of a phone
hotspot** (every observation to date was on a tethered hotspot), and after that a
wired uplink, which is also the only way to stop Wi-Fi being a single point of
failure for the entire desktop.

## Bluetooth: paired device won't reconnect after suspend

Symptom: a previously-connected Bluetooth device (observed: a mouse) does not
reconnect after the system wakes from suspend. `bluetoothd` stays "active" the
whole time (no crash, nothing logged), and `journalctl -k` shows no BE200-style
firmware NMI/reset signature for `hci0` the way it does for the Wi-Fi radio
above — so the adapter's HCI/link state, not firmware, is what doesn't come
back cleanly across a suspend/resume cycle. Same underlying class of issue as
the i915 display resume regression and the BE200 Wi-Fi asserts: this platform
doesn't reinitialize every subsystem cleanly across s2idle.

Confirmed 2026-09-19: a ~2.5-day suspend left the adapter with zero reconnect
activity for 40+ minutes until a full reboot; the same day, a ~3h suspend
self-recovered on its own in 23s. So the stall is occasional, not guaranteed,
and gets more likely the longer the sleep.

Mitigation: `…/system-sleep/bazzite-tower-bluetooth-resume-guard` restarts
`bluetooth.service` on every resume (`systemd-sleep` invokes every executable
in that directory automatically; no unit/enable step). This re-opens the HCI
socket and re-initializes the adapter — the userspace-layer equivalent of what
a full reboot also does. A plain daemon restart does **not** reload the
btusb/btintel kernel driver or reset the USB device itself, and no incident
has yet confirmed whether that's actually necessary (only a full reboot was
ever tried on the aggravated case above) — so the guard escalates: if the
adapter doesn't report itself powered within 30s of the restart (the
documented 23s self-recovery above sets the floor — escalating sooner would
unbind a perfectly healthy adapter on an ordinary slow wake), it unbind/rebinds
the BE200 Bluetooth USB device (`8087:0036`, distinct from the BE200 Wi-Fi PCI
device — resetting it doesn't touch Wi-Fi) to force a closer equivalent of
what reboot provides, then restarts the daemon again. The health check itself
uses `busctl get-property`, not `bluetoothctl show` — the latter can SIGABRT
(observed, systemd-coredump) if queried before D-Bus is fully back up.
`etc/systemd/system/bluetooth.service.d/10-fast-timeout.conf` caps each
restart at 10s start / 10s stop, since this can restart the service twice in
a row and systemd-sleep blocks the whole system's resume until the script
exits — without it, a wedged restart could hold resume open for minutes.

```bash
# Confirm it ran on the last resume, and whether it had to escalate
journalctl -t bazzite-tower-bluetooth-resume-guard --no-pager
journalctl -u bluetooth --no-pager | grep -i "restart\|deactivat"

# Manual equivalents if you need them before the next suspend/resume cycle
sudo systemctl restart bluetooth.service
# `btusb` binds the device's interfaces, not the device itself -- the device
# binds to the generic `usb` driver. Use that, not `drivers/btusb`:
echo 3-10 | sudo tee /sys/bus/usb/drivers/usb/unbind   # bus path varies; see lsusb
echo 3-10 | sudo tee /sys/bus/usb/drivers/usb/bind
```

This is a separate mechanism from `…/modprobe.d/btusb-no-autosuspend.conf`
(`btusb enable_autosuspend=0`), which prevents the USB layer from
runtime-suspending the controller during active use — that guards against a
different trigger (USB autosuspend) than a full system suspend/resume cycle.

## Suspend fails with "Freezing user space processes failed" (fuse-overlayfs containers)

Observed 2026-12-04 (kernel 7.3.5, btrfs). Not an image or i915 fault.

**Symptom.** Suspend aborts. The kernel log shows `PM: suspend entry (s2idle)`, then
`Freezing user space processes failed after 20.00x seconds (N tasks refusing to freeze, wq_busy=0)`.
The blocked tasks (container-spawned `git`, `python3`, `node`, `env`) sit in `D` state with
`fuse_getxattr`, `fuse_permission` and `request_wait_answer` in their stacks. `systemd-sleep` then logs
`Failed to freeze unit user.slice: Connection timed out` and
`Failed to put system to sleep. System resumed again: Invalid argument`.

**Ruled out.** i915 (no `cx0`/`flip_done` errors); the flatpak document portal (it kept running with
the same PID, unlike the case in "Testing suspend/resume"); an image change (the same image `461790f4`
on kernel 7.3.5 suspended cleanly on an earlier boot).

**Cause.** Rootless podman used `fuse-overlayfs` (`mount_program=/usr/bin/fuse-overlayfs` in
`storage.conf`). Its daemon runs in `user.slice`. systemd freezes `user.slice`, daemon included, and any
container process that starts at that moment blocks on the frozen FUSE daemon, so the kernel cannot freeze it.

**Evidence (small samples, not a proof of a zero failure rate).** On one boot, 7 of 8 suspends failed
while a fuse-overlayfs container ran; stopping the container made suspend work. With native rootless
overlay (no `mount_program`, kernel overlay on btrfs) and a stress loop spawning `env`/`ls`/`cat` in the
container, 3 of 3 suspends passed with no `fuse-overlayfs` process.

```bash
# Before suspend: must print nothing
ps -eo pid,args | grep "[f]use-overlayfs"
# Right after a failed suspend: blocked tasks, then the freeze result
ps -eo pid,ppid,stat,wchan:32,cmd | awk '$3 ~ /^D/'
journalctl -b 0 -k -g 'task:' --since -3min
journalctl -b 0 -k -g 'Freezing user space processes (failed|completed)'
```

**Workaround.** Stop containers in the fuse-overlayfs store before suspending (`podman stop <name>`).
Quit any app holding an exec session first (for example Claude Desktop).

**Fix.** Use a separate native-overlay podman store; the old one stays untouched for rollback.
This is user config under `~/.config/containers`, not part of the image. Rootless native overlay
needs kernel >= 5.13 (`userxattr`); verified on this host (kernel 7.3.5, btrfs).

1. Note what you have (`distrobox list`, `podman ps -a`, `podman volume ls`). Save what exists only
   in a container (`podman commit`, then `podman save`) or a volume (`podman volume export`).
2. Stop the containers, and any Quadlet or user unit that starts them: left enabled, it can start
   against the empty store, creating empty volumes or pulling images again.
3. Write a `storage.conf` with `driver = "overlay"`, no `mount_program`, a new `graphroot`, and a new
   `runroot` still under `/run/user/$UID`. Point `~/.config/containers/storage.conf` (or
   `CONTAINERS_STORAGE_CONF`) at it, keeping the old file.
4. Recreate the containers and restore the data: nothing carries over between stores.
5. Check: `podman info --format '{{.Store.GraphRoot}}'` shows the new path, and with the containers
   running `pgrep -c fuse-overlayfs` prints `0`.

To go back, stop the containers and restore the old `storage.conf`.

**Evidence limit.** Only the samples above back the fix. `ujust tower-health` warns when a
`fuse-overlayfs` process is running.

## Freezes with no kernel trace (i915 GuC / stall detector)

Some stalls on this machine leave **no kernel message at all**. The soft-lockup
watchdog only fires on a CPU spinning in kernel mode; `hung_task` only after
`hung_task_timeout_secs` (120s by default). A 5-15s freeze caused by a *blocked*
kernel worker trips neither, at any threshold.

`bazzite-tower-stall-detect.service` fills that gap: it samples `CLOCK_MONOTONIC`
and, on a gap, records which workers were stuck in D state. That is what
identifies the subsystem — without it a freeze is just "the machine paused".

```bash
ujust freeze-report                  # last week
ujust freeze-report "3 days ago"
```

The known local cause is the **i915 GuC TLB invalidation timeout**:

```
i915 0000:00:02.0: [drm] *ERROR* GT0: GUC: TLB invalidation response timed out
```

with `kworker/*+i915_flip` blocked — the display flip worker waiting on the GPU
microcontroller. This is [drm/i915 issue 14469](https://gitlab.freedesktop.org/drm/i915/kernel/-/issues/14469),
**unfixed upstream**. Intel attribute it to the GuC dying while waking the
hardware from RC6. It affects both the i915 and xe drivers, so it is firmware or
silicon, not driver code.

**The fix is a CSME firmware update — and this machine does not have it.**
Intel attribute the bug to the GuC dying while waking from RC6; the fix is in
PCODE, which ships inside Intel CSME firmware, which ships inside OEM BIOS.

```bash
cat /sys/class/mei/mei0/fw_ver     # want >= 18.1.18.2644
```

As of 2026-08-29 this box reports **18.0.5.2141** — the factory original. BIOS
N48ET34W (1.21, 2026-05-11) did not bundle the update, and `fwupd` offers no ME
update even with `lvfs-testing` enabled. Lenovo publishes it under the
**Chipset** category, not BIOS. Re-check periodically; a reporter on this same
laptop model received 18.1.18.2724 through fwupd/LVFS in April 2026, so the path
exists, it is just not offered for machine type 21KV yet.

Meanwhile, verified-ineffective (do not re-try these):

- `i915.enable_psr=0`, `i915.enable_dc=0` — **already set here**, and documented
  upstream as tested-and-ineffective against *this* bug. They are present for the
  cx0 resume regression, a different problem.
- `i915.enable_guc=0` / `=2` — the machine **will not boot**; GuC is mandatory on MTL.
- the `xe` driver — **worse** on this exact laptop model: silent hard lockups and
  failed resumes instead of a recoverable stall.
- BIOS updates alone, and CSME 18.0.15.x — both insufficient.
- `i915.enable_rc6=0` works, but the parameter was removed from the kernel in
  2018 and Lenovo BIOS has no Render Standby toggle, so it needs a patched kernel.

Available mitigations that cost nothing: **disable hardware video acceleration in
browsers** (the most consistently reported trigger is browser video playback), and
stay on the `balanced` platform profile rather than `performance`.

Full investigation, including the elimination table from a reporter with this same
laptop: [`docs/research/i915-guc-tlb-2026-08-29.md`](research/i915-guc-tlb-2026-08-29.md).

Until the firmware lands: **measure, do not patch.**

## Module blacklists (lean boot)

`…/modprobe.d/blacklist-unused-gpu.conf` blacklists **amdgpu** / **amdxcp** — there
is no AMD GPU on this machine, and no display path (including DisplayPort-alt over
USB-C/Thunderbolt, which the Intel iGPU drives) depends on them. `xe` is left
loaded on purpose. Revert by deleting the file. If `lsmod | grep amdgpu` still
shows it loaded after a rebase, it's initramfs-embedded — add the kernel arg
`rd.driver.blacklist=amdgpu` (new kargs.d fragment) as the stronger lever.

## Tuning defaults (swappiness, indexer)

- `…/sysctl.d/99-tower-swappiness.conf` sets `vm.swappiness=10` (zram was filling
  while RAM was free). Override at `/etc/sysctl.d/`; verify `sysctl vm.swappiness`.
- `/etc/xdg/baloofilerc` seeds baloo's `exclude filters` with build/cache trees
  (`.gradle`, `target`, `build`, language caches; `node_modules` is already a baloo
  default). It only seeds new users — a user's `~/.config/baloofilerc` overrides it.
  Re-index after editing with `balooctl6 disable && balooctl6 enable`.
- `…/journald.conf.d/90-tower-journal-cap.conf` sets `SystemMaxUse=4G` plus
  `MaxRetentionSec=1month` / `MaxFileSec=1day` (default cap is 10% of the fs
  ≈ 730 GiB here). journald enforces it continuously — no `journalctl --vacuum`
  timer needed. Check with `journalctl --disk-usage`. Raised from 500M on
  2026-08-28: that cap vacuumed away all prior-boot kernel messages within hours
  and hid the BE200 firmware asserts below. Growth is now bounded mainly by time,
  with size as the backstop.

## /etc drift vs the image

`/etc` is writable and 3-way merged across `rpm-ostree upgrade`; local state can
also persist across bootc rebases. It silently shadows whatever the image ships,
so a previously enabled optional service may remain enabled after switching to a
newer image. Inspect with `ujust tower-health` and explicitly disable unwanted
units. Anything intended as image policy belongs in `system_files/`.
`scripts/docker-dropin-drift-check.sh` flags one known case, a local copy of the
Docker `libvirt-forwarding.conf` drop-in that is missing or differs from the shipped
one. If the shipped
`/usr/etc` copy is missing or unreadable it only checks the `-` prefix and prints
`OK (shipped copy unavailable, not compared)`.

```bash
sudo ostree admin config-diff | grep -E '^[AMD] '   # A = added locally, M = modified
```

Most of the ~300 entries are runtime state that *belongs* in `/etc` and must be
left alone: `systemd/system.control` (transient properties), `libvirt/nwfilter`
and `libvirt/storage` (libvirt regenerates these), `selinux/targeted` (policy
store), `bazzite/fixups` (ublue's own "already ran" markers), the user database,
akmods signing keys. **`NetworkManager/system-connections` holds Wi-Fi and VPN
secrets and must never be baked into the image.**

### Service enablement — triaged 2026-08-28

| Unit | Disposition |
|------|-------------|
| `tailscaled.service` | **Baked** only as an unauthenticated client daemon. No node identity, auth key, Serve/Funnel setup, or listener is included; the operator runs `tailscale up` separately. |
| `docker.service` / `docker.socket` | **Disabled by default.** `ujust enable-docker` is explicit because its group is root-equivalent. |
| `cockpit.socket` | **Disabled by default** and loopback-only when enabled with `ujust enable-cockpit`. The recipe prints, but does not run, the Tailscale Serve command. |
| `waydroid-container.service` | **Disabled by default.** `ujust enable-waydroid` starts only the service; Android image initialisation stays separate. |
| `sshd.service` | **Local only, on purpose.** The image ships sshd off so it stays safe to hand to anyone. Re-apply after a rebase with `ujust enable-ssh` |
| `plugin_loader.service` | **Never bake.** Decky Loader; runs as root with an ExecStart inside one user's home. Owned by Decky's installer |
| `libvirtd.service` | `/etc` carries an inert enable symlink. `60-libvirt-services.sh` **masks** this unit in favour of the modular `virt*` daemons and the mask wins. Delete the symlink, do not promote: `sudo rm /etc/systemd/system/multi-user.target.wants/libvirtd.service` |

### Device rules — triaged 2026-08-29

Promoted to `system_files/usr/lib/udev/rules.d/`: `70-kvmfr.rules` (later removed,
see "kvmfr disabled"), `99-smartcard.rules` (rewritten
from `MODE="0666"` to `TAG+="uaccess"` — the old rule was world read/write),
`99-i2c-designware.rules`, `70-xreal-xr.rules`, `70-viture-xr.rules`,
`70-plustek-scanner.rules`. Plus `btusb-no-autosuspend.conf` to `modprobe.d/`.

**Not promoted, delete from `/etc`:**

| File | Why |
|------|-----|
| `72-usbhp.rules` | **Fails `udevadm verify`** (missing comma after `ACTION=="add"`), so it has never worked. Even corrected it would tag *every* USB device with uaccess. Whatever printer problem it was for is still unsolved |
| `70-rokid-xr.rules`, `70-rayneo-xr.rules`, `70-uinput-xr.rules` | Empty — comments only, zero directives |
| `modprobe.d/kvmfr.conf` | Empty — comments only, zero directives (base-shipped, inert; kvmfr is now blocked, see "kvmfr disabled") |
| `modprobe.d/i915-sleep.conf` | Redundant: all three options are already kernel args from `kargs.d/10-i915-display.toml` |
| `modprobe.d/kvm.conf` | Likely redundant with `kvm.ignore_msrs=1` in `kargs.d/30-vfio-kvm.toml` — verify before deleting |
| `firewalld/zones/FedoraWorkstation.xml` | Diff vs the base file is *attribute reordering only* (`port protocol= port=` vs `port port= protocol=`). Semantically identical; firewalld rewrote it on load. `.xml.old` is cruft |
| `libvirt/hooks/qemu` + `qemu.d/` | SharkWipf per-guest hook dispatcher, left from a GPU-passthrough experiment. `qemu.d/` is empty so it dispatches nothing. Delete; it is a well-known public script if ever wanted again |

This box has a habit of fixing things twice — `i915-sleep.conf` and `kvm.conf`
both duplicate settings already applied as kernel args. Check `kargs.d/` before
adding a `modprobe.d` drop-in.

### Superseded /etc copies

Three files now duplicate what the image ships and should be removed once the
Wi-Fi mitigation is confirmed holding — keep them until then as a no-rebuild
fallback, and note they only become redundant **after** an
`rpm-ostree upgrade` + reboot onto an image that contains them:

```bash
sudo rm /etc/modprobe.d/iwlwifi-fix.conf                # -> iwlwifi-be200-stability.conf
sudo rm /etc/systemd/journald.conf.d/99-retention.conf  # -> 90-tower-journal-cap.conf
# keep /etc/sysctl.d/99-watchdog-thresh.conf — diagnostic instrumentation,
# deliberately NOT in the image
```

## CPU power & thermal

The box boots into the firmware's most conservative state — cpufreq
`EPP=power`, ACPI `platform_profile=low-power` — throttling a plugged-in homelab. The bases audited
2026-12-21 also ship `tuned`; whether it overrides the values below is unchecked. The image sets a **balanced** baseline:

- `bazzite-tower-power-tuning.service` (oneshot, runs `…/libexec/bazzite-tower-power-tuning`
  at boot) sets `platform_profile=balanced` and cpufreq `EPP=balance_performance`
  on every core. Idempotent; skips any knob that's absent/read-only.
- `thermald.service` manages Meteor Lake thermal limits.
- **Want more/less?** For max throughput edit the helper to write `performance`
  (EPP) / `performance` (profile); to revert, mask the service
  (`sudo systemctl mask bazzite-tower-power-tuning.service`). EPP can reset across
  suspend — re-run `sudo /usr/libexec/bazzite-tower-power-tuning` after resume, or
  add a `systemd-sleep` hook if that matters.

Runtime surface (units, helpers, kargs): [docs/CODEMAPS/system-files.md](./CODEMAPS/system-files.md).

## Publish pipeline (operator view)

`base-refresh.yml` is the only publisher. Each of its lanes runs source contracts → build →
**smoke gate** → **boot check** before any push, then signs **by digest** and verifies before
moving its public tag. A failed gate leaves that tag on last-good.

- `base-refresh.yml` (daily) publishes `:snitchwatch-system` from the policy-pinned source;
  the owner’s reviewed dispatch with `publish_latest=true` can publish the
  `none` profile as `:latest`. `:stable` stays frozen. Failures show in the Actions run.
- `build.yml` verifies pull requests only; it publishes nothing.
- PR checks: the source-safety gate runs in the `source-gates` job in parallel with the image builds ('Validate source safety contracts (pull request)'). The required `Verify image (...)` contexts need both it and the build legs, so a gate failure is visible on `source-gates` minutes in, while the required contexts report when the legs finish.

Guard workflows open — and later auto-close — labelled tracking issues:

<!-- AUTO-GENERATED:ci-labels (from .github/workflows/) -->
| Label | Workflow | Meaning |
|---|---|---|
| `ci-failure-<variant>` | (retired) | `build.yml` no longer has a release/notify job; existing issues carrying this label may be closed manually |
| `boot-test-failure` | `boot-test.yml` | image built but misbehaved at runtime |
| `base-bump` | `base-watch.yml` | upstream base changed a blast-radius package |
| `iso-failure` | `build-iso.yml` | titanoboa live/installer ISO build failed |
<!-- END AUTO-GENERATED:ci-labels -->

## Koji signed-RPM availability guard

`koji-head-check.yml` (daily 04:30 UTC, also manual) runs `ci/koji-head-check.py`: a read-only HEAD of every `kojiBase + kojiPath` in the three `snitchwatch-system*-pins.json` files, each retried up to 3 times (per-request timeout 8 s, total `--deadline` 420 s so the 10-minute job cap always holds; entries not reached are `TRANSIENT (deadline)`). Redirects: at most 3, https only, always re-issued as HEAD. Local dry run without network: `python3 ci/koji-head-check.py --list`.

| Exit | Meaning |
|---|---|
| 0 | all 16 present (and `Content-Length` equals the pinned `size` when Koji sends it) |
| 1 | `GONE` (404/410: Koji purged the signed copy of a superseded build), `FORBIDDEN` (401/403 on all 3 attempts: the build could not download it either) or `SIZE_MISMATCH` (file replaced) - run goes red |
| 3 | only `TRANSIENT` (any other non-404/410 response or error, e.g. timeout, DNS/connection error, 5xx, 429, a 403 that is not stable, malformed reply, deadline; the cause is printed per line): availability NOT confirmed, run passes with a warning; re-run later |
| 2 | malformed/unreadable pin or bad usage |

On `GONE`/`FORBIDDEN`: only FUTURE builds are affected (the next refresh fails with `download failed`); the already-published image is untouched. Repin the toolchain pins to the newest signed Koji build via a reviewed PR, then do the policy repin. Do not edit sha256/size by hand.

OBSERVED (owner-authorised run from the sandbox, 2026-11-26): all 16 pinned paths returned 200 (`OK=16 GONE=0 SIZE_MISMATCH=0 TRANSIENT=0`); on one URL (a rust RPM) HEAD returned 200 with `Content-Length` equal to the pinned size and no cross-host redirect. Still UNOBSERVED: `Content-Length` on each of the 16, rate limits under the daily schedule, and behaviour from the Actions network.

## CI secrets

<!-- AUTO-GENERATED:secrets (from .github/workflows/) -->
| Secret | Required | Used for |
|---|---|---|
| `GITHUB_TOKEN` | auto | GHCR push; open/close tracking issues (provided by Actions) |
| `SIGNING_SECRET` | required for default-branch image release | cosign private key used by `base-refresh.yml` to sign published image digests and attestations. Publication fails if it is absent. ISO sign-blob remains optional. |
| `S3_PROVIDER`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_REGION`, `S3_ENDPOINT`, `S3_BUCKET_NAME` | optional | rclone upload of disk/ISO artifacts (`build-disk.yml`, `build-iso.yml`). Unset → artifact-only |
<!-- END AUTO-GENERATED:secrets -->

### Signing-key rotation

Do **not** replace `SIGNING_SECRET` and `cosign.pub` in place: hosts that still
trust only the old key would reject the next image before it can deliver a new
policy. Use a staged transition instead:

1. Generate and protect the new key, while retaining the current key and its
   `SIGNING_SECRET`.
2. Publish an image signed by the **currently trusted** key that adds the new
   public key to the image/host policy alongside the old key (separate
   repository-scoped `sigstoreSigned` requirements, each with its own
   `keyPath`). Deploy that policy update to installed hosts with the bootstrap
   helper or equivalent managed configuration.
3. Configure CI to dual-sign every release during the transition, including its
   image and signed SBOM attestations, and verify both signatures. Confirm every
   installed host accepts the new key before retiring the old one.
4. Only then remove the old signing key, its public key, and its policy rule.

The current workflow intentionally supports one `SIGNING_SECRET` only. Dual
signing and dual-key policy support are prerequisites for a rotation; do not
start one by changing the existing secret or `cosign.pub` alone.

## Verify a published image

```bash
cosign verify --key cosign.pub ghcr.io/bearyjd/bazzite-tower:snitchwatch-system
```

Verify the signed SBOM attached to that image:

```bash
cosign verify-attestation --new-bundle-format --key cosign.pub --type spdxjson ghcr.io/bearyjd/bazzite-tower:snitchwatch-system
```

**Newer cosign may fail this with `no matching attestations: expected key
signature, not certificate`** (seen 2026-10-10). The image also carries a keyless
GitHub build-provenance bundle (a `sigstore.bundle.v0.3` DSSE envelope with a
Fulcio certificate, stored under the `sha256-<digest>` fallback tag because ghcr
lacks the OCI referrers API). The image signature (`.sig`) is key-signed and valid;
the likely cause is that a newer cosign also evaluates the certificate-signed
bundle and `--key` cannot match it. This is inferred from the registry contents,
not reproduced against a specific cosign version. CI verifies with the pinned
`cosign v2.6.6` (`base-refresh.yml`). If your local cosign fails, either
use that version or check what the host actually enforces: switching with
`--enforce-container-sigpolicy` (below) verifies the key signature through
`/etc/containers/policy.json` and does not use the cosign CLI at all.

The repository policy uses `matchRepository`: it proves a digest was signed by
this repository key, but it does not guarantee freshness. A registry (or a
compromised signing process) could point a channel tag at an older, still-signed
digest. The same holds for a swap between tags (`:stable`, `:latest`, `:latest-kernel`,
`:snitchwatch-system`), and `minimumBaseVersion`/`minimumKernel` gate CI
publishing only, not what the host pulls. For rollback-sensitive hosts, record a reviewed image digest and switch
to that immutable reference instead of a tag:

```bash
sudo bootc switch --enforce-container-sigpolicy ghcr.io/bearyjd/bazzite-tower@sha256:<reviewed-digest>
```

## Disk / ISO artifacts

- `build-disk.yml` (dispatch) → qcow2 via bootc-image-builder → artifact or S3.
- `build-iso.yml` (dispatch only) → titanoboa live/installer ISO,
  Secure-Boot-bootable (live boot verified 2026-06-04; install to disk not recorded
  as verified) → checksum + cosign sign-blob → artifact or S3. Both workflows first
  resolve `:snitchwatch-system` to a digest and `cosign verify` it against `cosign.pub`; a failed
  verification stops the job before any media is built or signed. Build internals:
  [docs/CODEMAPS/iso-build.md](./CODEMAPS/iso-build.md).
