# Hardware facts (ThinkPad P1 Gen 7)

A grep-friendly index of what this repository records about the one laptop it targets.
It is compiled from the repository's own text on 2026-11-28; **nothing was measured or
re-verified for that compilation** (rows citing `docs/research/hardware-observations-*.md`
record later readings from the laptop). Where it and a source differ, read the source. It authorises no
tuning change: see "Hardware-specific tuning" in `CLAUDE.md`.

**Status** (applies to the fact in that row, not to the setting beside it):

| Status | Meaning |
|---|---|
| `observed YYYY-MM-DD` | a source records seeing this on this machine, with that date |
| `configured` | the fact is that the repository sets or states this in a file; not proof it works on the laptop |
| `claimed` | stated without dated evidence from this machine: undated, inferred, owner-reported without output, upstream, or another machine |

**Search:** every row starts with its component, so `grep '^| gpu' docs/HARDWARE.md`,
`grep DISAGREE docs/HARDWARE.md`, `grep STALE docs/HARDWARE.md`. Rows sharing a
`DISAGREE-n` tag conflict or differ in confidence, and none is resolved here. `STALE-n`
marks text that looks out of date and is still open; a tag is removed once its source is
corrected or marked superseded, and its number is not reused.

**Short paths** in the setting and source columns: `kargs.d/` =
`system_files/usr/lib/bootc/kargs.d/`, `modprobe.d/` = `system_files/usr/lib/modprobe.d/`,
`udev/` = `system_files/usr/lib/udev/rules.d/`, `libexec/` = `system_files/usr/libexec/`,
`build.d/` = `build_files/build.d/`. `none` = no repository setting depends on the fact.

## CPU, microcode, memory and RAS

| Component | Fact | Status | Depends (file) | Source (file § heading) |
|---|---|---|---|---|
| cpu | Lenovo ThinkPad P1 Gen 7 (type 21KV), Intel Core Ultra 9 185H (Meteor Lake-P) | observed 2026-06-20 | none | docs/research/i915-bug-report/REPORT.md § Hardware |
| cpu/ras | Corrected machine-check events, about 115 per boot ("an earlier observation", undated) | claimed | build.d/80-ras-microcode.sh | docs/RUNBOOK.md § CPU MCEs and memory evidence |
| cpu/ras | DISAGREE-1: the events are called "Meteor Lake CPU cache MCEs" | claimed | none | CLAUDE.md § Hardware-specific tuning — read before touching any of this |
| cpu/ras | DISAGREE-1: cache attribution needs decoded bank/status and event type; zero EDAC `igen6` counters do not exclude DRAM faults; no decode is quoted there | claimed | build.d/80-ras-microcode.sh | docs/RUNBOOK.md § CPU MCEs and memory evidence |
| cpu/ras | `rasdaemon` is enabled and `mcelog.service` is masked | configured | build.d/80-ras-microcode.sh | build.d/80-ras-microcode.sh § header comment |
| cpu/ras | The `mcelog` cache-error trigger tried to offline a CPU | claimed | build.d/80-ras-microcode.sh | build.d/80-ras-microcode.sh § header comment |
| cpu/ras | The diagnostic sweep reports `ras-mc-ctl` summary and decoded events; it no longer reads the `mcelog` journal | configured | scripts/tower-diagnostic.sh | scripts/tower-diagnostic.sh § MCE / MEMORY |
| cpu/microcode | Microcode revision 0x28 "was seen on this box" (undated; running revision not recorded since) | claimed | build.d/80-ras-microcode.sh | build.d/80-ras-microcode.sh § header comment |
| cpu/microcode | Latest Fedora `microcode_ctl` is installed at image build | configured | build.d/80-ras-microcode.sh | docs/RUNBOOK.md § CPU MCEs and memory evidence |
| cpu/microcode | New microcode early-loads only once the initramfs is regenerated (on a base bump) | claimed | build.d/80-ras-microcode.sh | docs/RUNBOOK.md § CPU MCEs and memory evidence |
| memory/ras | `rasdaemon` showed no memory errors | observed 2026-11-24 | build.d/80-ras-microcode.sh | docs/RUNBOOK.md § Known kernel log noise (observed, not faults) |
| memory/sensor | `spd5118 18-0050` (SPD hub temperature sensor) intermittently fails after s2idle resume with `-6`; system resumed normally | observed 2026-11-24 | none | docs/RUNBOOK.md § Known kernel log noise (observed, not faults) |

## GPU and display

| Component | Fact | Status | Depends (file) | Source (file § heading) |
|---|---|---|---|---|
| gpu/intel | Intel Arc iGPU `8086:7d55` rev 08, subsystem `17aa:2234`, display 14.00 stepping C0, driver `i915` (`xe` also present) | observed 2026-06-20 | kargs.d/10-i915-display.toml | docs/research/i915-bug-report/REPORT.md § Hardware |
| gpu/nvidia | dGPU reported as NVIDIA AD106M | observed 2026-11-16 | none | docs/research/iommu-groups-p1g7-2026-11-16.md § Candidates (endpoints exclude PCI bridges) |
| gpu/nvidia | dGPU reported as RTX 4070 Laptop, `10de:2820` | observed 2026-09-07 | none | docs/research/nvidia-modeset-head-flicker-2026-09-07.md § Environment |
| gpu/nvidia | dGPU described as "RTX 4070 Max-Q / Ada" (naming differs from the two rows above) | claimed | .github/base-refresh-policy.json, Containerfile | README.md § Hardware target |
| gpu/nvidia | Base is `bazzite-nvidia-open` (open kernel modules), switched 2026-08-28 to get the kernel 7.2 i915 fix | configured | .github/base-refresh-policy.json, Containerfile | docs/CODEMAPS/architecture.md § Architecture |
| gpu/nvidia | NVIDIA driver 610.57.04 | observed 2026-09-07 | none | docs/research/nvidia-modeset-head-flicker-2026-09-07.md § Environment |
| gpu/nvidia | NVIDIA driver 620.70.06 | observed 2026-11-24 | none | docs/RUNBOOK.md § Known kernel log noise (observed, not faults) |
| gpu/nvidia | The open flavor tracks NVIDIA's New Feature Branch; it was `610.x` at the 2026-08-28 switch (later driver in the rows above) | claimed | .github/base-refresh-policy.json, Containerfile | README.md § NVIDIA open kernel modules over proprietary |
| gpu/nvidia | Optimus suspend/resume behaviour of the open modules on this platform: no platform-specific report either way | claimed | .github/base-refresh-policy.json, Containerfile | README.md § NVIDIA open kernel modules over proprietary |
| gpu/nvidia | `nvAssertFailedNoLog ... PRH failed to update thermal limit` in each of three recent boots; not suspend-related; not investigated | observed 2026-11-24 | none | docs/RUNBOOK.md § Known kernel log noise (observed, not faults) |
| gpu/nvidia | dGPU drives no physical display output | observed 2026-09-07 | none | docs/research/nvidia-modeset-head-flicker-2026-09-07.md § Environment |
| gpu/nvidia | `cardwired` power-cycled the dGPU heavily (2,367 transitions in a day) | observed 2026-09-07 | none | docs/research/nvidia-modeset-head-flicker-2026-09-07.md § The wake correlation (SUPERSEDED — kept because it is instructive) |
| gpu/nvidia | `nvidia-persistenced` and `cardwired` may be fighting (marked UNVERIFIED) | claimed | none | docs/research/nvidia-modeset-head-flicker-2026-09-07.md § Likely aggravating factor: two daemons with opposing jobs |
| display/panel | Internal panel eDP-1 on pipe A, PHY A (C10), 4 lanes, HBR3 810000 | observed 2026-06-20 | kargs.d/10-i915-display.toml | docs/research/i915-bug-report/REPORT.md § Hardware |
| display/panel | Internal panel mode is 2560x1600 at 165 Hz | observed 2026-06-27 | scripts/i915-drm-debug-capture.sh | docs/research/i915-bug-report/COMMENT.md § FOLLOW-UP comment (post after the downgrade, 2026-06-27) |
| display/panel | Only the internal panel was connected during the capture | observed 2026-06-27 | scripts/i915-drm-debug-capture.sh | docs/research/i915-bug-report/COMMENT.md § FOLLOW-UP comment (post after the downgrade, 2026-06-27) |
| display/panel | VRR is `Never` on eDP-1 | observed 2026-09-07 | none | docs/research/nvidia-modeset-head-flicker-2026-09-07.md § Ruled out |
| display/panel | HDR, wide colour gamut and ICC profile are disabled | observed 2026-09-07 | none | docs/research/nvidia-modeset-head-flicker-2026-09-07.md § Ruled out |
| display/outputs | External and DisplayPort-alt outputs are driven by the Intel iGPU | claimed | modprobe.d/blacklist-unused-gpu.conf | docs/RUNBOOK.md § Module blacklists (lean boot) |
| display/outputs | There is no AMD graphics silicon | claimed | modprobe.d/blacklist-unused-gpu.conf | docs/RUNBOOK.md § Module blacklists (lean boot) |
| display/modules | `amdgpu` and `amdxcp` are blacklisted; `xe` is deliberately left loadable | configured | modprobe.d/blacklist-unused-gpu.conf | modprobe.d/blacklist-unused-gpu.conf § header comment |
| display/kargs | `i915.enable_dc=0 i915.enable_psr=0 i915.enable_psr2_sel_fetch=0` are baked in | configured | kargs.d/10-i915-display.toml | kargs.d/10-i915-display.toml § header comment |
| display/kargs | DISAGREE-2: these flags address eDP link/PLL errors, flicker and post-resume corruption (no dated capture of that quoted) | claimed | kargs.d/10-i915-display.toml | kargs.d/10-i915-display.toml § header comment |
| display/kargs | DISAGREE-2: the flags "are present for the cx0 resume regression" | claimed | kargs.d/10-i915-display.toml | docs/research/i915-guc-tlb-2026-08-29.md § What NOT to do |
| display/kargs | DISAGREE-2: with the flags on the command line the cx0 resume bug still fired (hard hang reduced to about 30 s storm) | observed 2026-06-20 | kargs.d/10-i915-display.toml | docs/research/i915-bug-report/REPORT.md § Software; docs/research/i915-bug-report/REPORT.md § Summary |
| display/kargs | A test removing these flags was staged 2026-08-31 and never booted | observed 2026-09-07 | kargs.d/10-i915-display.toml | docs/research/nvidia-modeset-head-flicker-2026-09-07.md § The PSR/DC karg test never ran — do not confuse it with this |
| display/i915-resume | Kernel 7.0.9: C10 PLL restored at parked clock on s2idle resume, about 30 s black or frozen panel | observed 2026-06-20 | .github/base-refresh-policy.json, Containerfile | docs/research/i915-bug-report/REPORT.md § Enriched capture — verify-path stack traces + zeroed PLL (`drm.debug=0x100`, 2026-06-20) |
| display/i915-resume | Kernel 7.0.9: the same failure also on a runtime-PM display re-enable, without a full suspend | observed 2026-06-20 | .github/base-refresh-policy.json, Containerfile | docs/research/i915-bug-report/REPORT.md § Enriched capture — verify-path stack traces + zeroed PLL (`drm.debug=0x100`, 2026-06-20) |
| display/i915-resume | Kernel 6.19.11: resume clean | observed 2026-06-27 | .github/base-refresh-policy.json, Containerfile | docs/research/i915-bug-report/COMMENT.md § FOLLOW-UP comment (post after the downgrade, 2026-06-27) |
| display/i915-resume | Suspected cause is the DPLL-framework series (`1a7fad2aea74`), not bisect-proven | claimed | .github/base-refresh-policy.json, Containerfile | docs/research/i915-bug-report/REPORT.md § Suspected cause (NOT bisect-proven — offered as a lead) |
| display/i915-resume | The 2026-06-20 verdict "no fix on any 7.x kernel", 6.19.x the only cure, is marked superseded in the source (note of 2026-11-28) | claimed | .github/base-refresh-policy.json, Containerfile | docs/research/i915-mtl-resume-2026-06-20.md § Executive Summary |
| display/i915-resume | Upstream fix `062499cc4813b5a3` is in kernel 7.2 (git ancestry check, not a test on this machine) | claimed | .github/base-refresh-policy.json, Containerfile | docs/research/i915-bug-report/UPSTREAM-FIX-STATUS-2026-08-28.md § What changed since the 2026-08-08 check |
| display/i915-resume | The verdict "stay pinned to `44.20260429` (6.19.11)" is marked superseded in the source (note of 2026-11-28): the base moved on 2026-08-28 | claimed | .github/base-refresh-policy.json, Containerfile | docs/research/i915-bug-report/UPSTREAM-FIX-STATUS-2026-08-28.md § Verdict |
| display/i915-resume | Kernel 7.3.4: no recurrence in one 5 s s2idle cycle; longer or lid suspend not verified | observed 2026-11-24 | .github/base-refresh-policy.json, Containerfile | docs/RUNBOOK.md § Known kernel log noise (observed, not faults) |
| display/i915-resume | Kernel 7.3.6-ogc4.1: resume works, the cx0 s2idle-resume regression is fixed (owner report; no log capture) | observed 2026-12-10 | .github/base-refresh-policy.json, Containerfile | docs/RUNBOOK.md § Known kernel log noise (observed, not faults) |
| display/i915-resume | No automated resume-regression watcher remains (removed 2026-10-10) | configured | none | README.md § Intel display & suspend stability |
| display/i915-resume | The default `Containerfile` pin is a digest, last changed 2026-11-04 as of 2026-11-28; its tag and kernel are not tracked in the codemap | configured | .github/base-refresh-policy.json, Containerfile | docs/CODEMAPS/architecture.md § Architecture |
| display/i915-resume | Published-image floor: base `45.20261105`, kernel `7.2.15-ogc1.1.fc45` | configured | .github/base-refresh-policy.json | .github/base-refresh-policy.json § minimumKernel |
| gpu/guc-stall | 8.12 s stall: `GUC: TLB invalidation response timed out` with the `i915_flip` worker blocked; recovered without GPU hang | observed 2026-08-29 | build.d/86-stall-detect.sh | docs/research/i915-guc-tlb-2026-08-29.md § Symptom on THIS machine — the mild variant |
| gpu/guc-stall | RC6 residency about 47% of uptime | observed 2026-08-29 | none | docs/research/i915-guc-tlb-2026-08-29.md § Symptom on THIS machine — the mild variant |
| gpu/guc-stall | Cause (Intel, upstream issue 14469): GuC dies waking from RC6; fix is PCODE inside CSME firmware | claimed | build.d/86-stall-detect.sh | docs/research/i915-guc-tlb-2026-08-29.md § Executive Summary |
| gpu/guc-stall | `i915.enable_guc=0` or `=2` will not boot (another owner, same model) | claimed | kargs.d/10-i915-display.toml | docs/research/i915-guc-tlb-2026-08-29.md § Why this report is high-confidence |
| gpu/guc-stall | The `xe` driver is worse for this stall (another owner, same model) | claimed | kargs.d/10-i915-display.toml | docs/research/i915-guc-tlb-2026-08-29.md § Why this report is high-confidence |
| gpu/guc-stall | `enable_dc=0` / `enable_psr=0` do not help this stall (upstream reports) | claimed | kargs.d/10-i915-display.toml | docs/RUNBOOK.md § Freezes with no kernel trace (i915 GuC / stall detector) |
| gpu/guc-stall | Browser hardware video decode is the most reported trigger (upstream reports) | claimed | libexec/bazzite-tower-power-tuning | docs/research/i915-guc-tlb-2026-08-29.md § Actionable paths, ranked |
| gpu/guc-stall | The `performance` platform profile is reported worse (another owner) | claimed | libexec/bazzite-tower-power-tuning | docs/research/i915-guc-tlb-2026-08-29.md § Actionable paths, ranked |
| gpu/guc-stall | Link between Thunderbolt config-space timeouts and the stall is not established | claimed | none | docs/research/i915-guc-tlb-2026-08-29.md § Thunderbolt correlation — NOT ESTABLISHED |
| display/flicker | Occasional sweeping horizontal line: no i915 or nvidia error logged, modeset warnings and dGPU power cycling ruled out; cause open | observed 2026-09-07 | scripts/i915-drm-debug-capture.sh | docs/research/nvidia-modeset-head-flicker-2026-09-07.md § What the flicker actually looks like, evidentially |
| display/flicker | The "ACTIVE EXPERIMENT" (dGPU pinned awake) is marked superseded in the source (note of 2026-11-28); Experiment 1 records the pin reverted | claimed | none | docs/research/nvidia-modeset-head-flicker-2026-09-07.md § ACTIVE EXPERIMENT — dGPU pinned awake (started 2026-09-07 23:08:45) |
| display/debug | `drm.debug=0x104` costs about 17 MB of journal per day | observed 2026-09-07 | scripts/i915-drm-debug-capture.sh | docs/research/nvidia-modeset-head-flicker-2026-09-07.md § ACTIVE CAPTURE — drm.debug enabled 2026-09-07 23:42 |
| display/debug | Do not add the VBL bit (`0x20`): the 165 Hz panel would emit about 165 lines per second | claimed | scripts/i915-drm-debug-capture.sh | docs/research/nvidia-modeset-head-flicker-2026-09-07.md § ACTIVE CAPTURE — drm.debug enabled 2026-09-07 23:42 |

## Suspend and resume

| Component | Fact | Status | Depends (file) | Source (file § heading) |
|---|---|---|---|---|
| suspend/mode | `/sys/power/mem_sleep` exposes only `s2idle` (no working S3) | observed 2026-06-20 | kargs.d/20-suspend.toml | docs/research/i915-bug-report/REPORT.md § Software |
| suspend/karg | DISAGREE-3: the image declares `mem_sleep_default=s2idle` | configured | kargs.d/20-suspend.toml | kargs.d/20-suspend.toml § header comment |
| suspend/karg | DISAGREE-3: the live command line carried `mem_sleep_default=deep` | observed 2026-06-20 | kargs.d/20-suspend.toml | docs/research/i915-bug-report/REPORT.md § Software |
| suspend/karg | DISAGREE-3: `rpm-ostree kargs` still showed `deep` on a much later deployment; a one-time local correction is documented, its application is not recorded | observed 2026-09-19 | kargs.d/20-suspend.toml | docs/RUNBOOK.md § Common issues |
| suspend/karg | Changing an existing `kargs.d` value across image versions is undefined behaviour in bootc | claimed | kargs.d/20-suspend.toml | docs/RUNBOOK.md § Common issues |
| suspend/karg | DISAGREE-4: defaulting to `deep` caused resume bounce and cx0 PLL corruption | claimed | kargs.d/20-suspend.toml | kargs.d/20-suspend.toml § header comment |
| suspend/karg | DISAGREE-4: `mem_sleep_default=deep` is inert; the cx0 bug is attributed to display code | claimed | kargs.d/20-suspend.toml | docs/research/i915-bug-report/REPORT.md § Software |
| suspend/karg | DISAGREE-3: on kernel 7.3.5 the live command line still carried `mem_sleep_default=deep` | observed 2026-11-29 | kargs.d/20-suspend.toml | docs/research/hardware-observations-2026-11-29.md § Sleep mode |
| suspend/karg | DISAGREE-4: on kernel 7.3.5 `/sys/power/mem_sleep` listed only `s2idle`, unbracketed | observed 2026-11-29 | kargs.d/20-suspend.toml | docs/research/hardware-observations-2026-11-29.md § Sleep mode |
| suspend/karg | DISAGREE-4: the unbracketed list suggests the selected mode is the unlisted `deep` | claimed | kargs.d/20-suspend.toml | docs/research/hardware-observations-2026-11-29.md § Sleep mode |
| suspend/karg | DISAGREE-4: all 7 logged `deep` suspend entries exited within a second; 3 (11-12/13) were followed at once by an `s2idle` entry, 4 (11-04) were not | observed 2026-11-13 | kargs.d/20-suspend.toml | docs/research/hardware-observations-2026-11-29.md § Sleep mode |
| suspend/karg | DISAGREE-4: those `deep` attempts appear to come from `mem_sleep_default=deep` (the command line of those boots is not quoted), so the argument would not be without effect | claimed | kargs.d/20-suspend.toml | docs/research/hardware-observations-2026-11-29.md § Sleep mode |
| suspend/test | `rtcwake -m mem` fails with `write error` (kernel tried `deep`) | observed 2026-11-04 | kargs.d/20-suspend.toml | docs/RUNBOOK.md § Health checks |
| suspend/test | The likely reason for that failure is the stale `deep` karg | claimed | kargs.d/20-suspend.toml | docs/RUNBOOK.md § Health checks |
| suspend/test | `rtcwake -m freeze -s 5` took 7 s from suspend entry to exit | observed 2026-11-24 | none | docs/RUNBOOK.md § Known kernel log noise (observed, not faults) |
| suspend/test | GuC firmware reloaded on both GPU tiles after that resume | observed 2026-11-24 | none | docs/RUNBOOK.md § Known kernel log noise (observed, not faults) |
| suspend/test | Longer or lid suspend, and Wi-Fi, Bluetooth, audio and GPU behaviour after wake, are not verified | claimed | none | docs/RUNBOOK.md § Known kernel log noise (observed, not faults) |
| suspend/abort | Suspend aborts after 20 s when a process is stuck in a FUSE request (`tasks refusing to freeze`) | claimed | none | docs/RUNBOOK.md § Health checks |

## Storage

| Component | Fact | Status | Depends (file) | Source (file § heading) |
|---|---|---|---|---|
| storage/layout | Two NVMe drives, one LUKS2 volume each (`aes-xts-plain64`), forming one btrfs filesystem; both unlocked at boot | observed 2026-11-24 | none | docs/RUNBOOK.md § Boot-chain baseline |
| storage/nvme | One of the drives is a Samsung 990 EVO Plus (undated) | claimed | kargs.d/40-nvme.toml | system_files/etc/smartmontools/smartd.conf § header comment |
| storage/nvme | That drive mis-reports deep power-state exit latency, causing idle I/O stalls and controller resets (no `smartctl` or journal capture quoted) | claimed | kargs.d/40-nvme.toml | kargs.d/40-nvme.toml § header comment |
| storage/karg | `nvme_core.default_ps_max_latency_us=0` disables APST | configured | kargs.d/40-nvme.toml | kargs.d/40-nvme.toml § header comment |
| storage/smart | `smartd` monitors `/dev/nvme0` and `/dev/nvme1`: weekly long test, `-W 4,45,55`, journal only | configured | system_files/etc/smartmontools/smartd.conf | system_files/etc/smartmontools/smartd.conf § header comment |
| storage/size | Filesystem is about 7.3 TiB (undated) | claimed | system_files/usr/lib/systemd/journald.conf.d/90-tower-journal-cap.conf | system_files/usr/lib/systemd/journald.conf.d/90-tower-journal-cap.conf § header comment |
| storage/journal | Journal capped at `SystemMaxUse=4G`, one month retention, daily rotation | configured | system_files/usr/lib/systemd/journald.conf.d/90-tower-journal-cap.conf | docs/RUNBOOK.md § Tuning defaults (swappiness, indexer) |
| storage/swap | `vm.swappiness=10` | configured | system_files/usr/lib/sysctl.d/99-tower-swappiness.conf | docs/RUNBOOK.md § Tuning defaults (swappiness, indexer) |
| storage/swap | About 10 GiB was pushed into zram while RAM was free (undated) | claimed | system_files/usr/lib/sysctl.d/99-tower-swappiness.conf | system_files/usr/lib/sysctl.d/99-tower-swappiness.conf § header comment |

## Audio

| Component | Fact | Status | Depends (file) | Source (file § heading) |
|---|---|---|---|---|
| audio/controller | Intel MTL-P HD Audio `8086:7e28` (undated) | claimed | kargs.d/25-audio-sof-bypass.toml | kargs.d/25-audio-sof-bypass.toml § header comment |
| audio/codec | Realtek ALC287 codec for headphones and analog/headset mic ("verified on the live box", undated) | claimed | kargs.d/25-audio-sof-bypass.toml | docs/RUNBOOK.md § Audio: SOF bypass (legacy HDA) |
| audio/codec | Intel HDMI audio codec ("verified on the live box", undated) | claimed | kargs.d/25-audio-sof-bypass.toml | docs/RUNBOOK.md § Audio: SOF bypass (legacy HDA) |
| audio/speakers | TI TAS2781 amplifier bound to the ALC287 as an HDA side-codec ("verified on the live box", undated) | claimed | kargs.d/25-audio-sof-bypass.toml | docs/RUNBOOK.md § Audio: SOF bypass (legacy HDA) |
| audio/mic | Two-mic DMIC array works only through SOF/DSP | claimed | kargs.d/25-audio-sof-bypass.toml | docs/RUNBOOK.md § Audio: SOF bypass (legacy HDA) |
| audio/sof | Kernel SOF topology ABI 3.23 cannot load `alsa-sof-firmware` 2025.12.2 (ABI 3.29, ADSPFW 2.14.1.1); 94k+ errors per boot and no audio (undated; not rechecked on newer kernels) | claimed | kargs.d/25-audio-sof-bypass.toml | docs/RUNBOOK.md § Audio: SOF bypass (legacy HDA) |
| audio/karg | `snd_intel_dspcfg.dsp_driver=1` forces legacy HDA; DMICs and SOF DSP effects are lost | configured | kargs.d/25-audio-sof-bypass.toml | kargs.d/25-audio-sof-bypass.toml § header comment |
| audio/wireplumber | SOF/HDA nodes suspend after 1 s on idle or error; dormant seatbelt while SOF is bypassed | configured | system_files/usr/share/wireplumber/wireplumber.conf.d/90-tower-sof-backoff.conf | docs/RUNBOOK.md § Audio: SOF bypass (legacy HDA) |
| audio/firmware-pin | DISAGREE-5: "the actual fix" is an `alsa-sof-firmware` pin in `build_files/build.sh` (no such pin found in `build_files/`) | claimed | system_files/usr/share/wireplumber/wireplumber.conf.d/90-tower-sof-backoff.conf | system_files/usr/share/wireplumber/wireplumber.conf.d/90-tower-sof-backoff.conf § header comment |
| audio/firmware-pin | DISAGREE-5: the firmware cannot be pinned or downgraded, hence the karg bypass | claimed | build.d/90-power-thermal.sh | docs/RUNBOOK.md § Audio: SOF bypass (legacy HDA) |

## Wi-Fi and Bluetooth

| Component | Fact | Status | Depends (file) | Source (file § heading) |
|---|---|---|---|---|
| wifi/hardware | Intel BE200 (Wi-Fi 7) is the only uplink; no Ethernet port | claimed | modprobe.d/iwlwifi-be200-stability.conf | docs/RUNBOOK.md § Wi-Fi: BE200 firmware asserts (desktop freezes) |
| wifi/firmware | BE200 asserted 4 times in 5 hours (`Device error - SW reset`), 5-15 s outage each; firmware `101.6e695a70.0`, kernel 6.19.11, `iwlmld` | observed 2026-08-28 | modprobe.d/iwlwifi-be200-stability.conf | modprobe.d/iwlwifi-be200-stability.conf § header comment |
| wifi/firmware | Power-save sleep/wake transitions are the suspected trigger | claimed | modprobe.d/iwlwifi-be200-stability.conf | docs/RUNBOOK.md § Wi-Fi: BE200 firmware asserts (desktop freezes) |
| wifi/firmware | Every assert observation so far was on a phone hotspot, not an access point | claimed | none | docs/RUNBOOK.md § Wi-Fi: BE200 firmware asserts (desktop freezes) |
| wifi/modprobe | `iwlmld power_scheme=1`; `iwlwifi disable_11be=1 power_save=0 uapsd_disable=1` (whether this stops the asserts is not recorded) | configured | modprobe.d/iwlwifi-be200-stability.conf | modprobe.d/iwlwifi-be200-stability.conf § header comment |
| wifi/driver | BE200 uses `iwlmld` on kernel 6.15+ and needs firmware v100 or later, with no `iwlmvm` fallback | claimed | modprobe.d/iwlwifi-be200-stability.conf | README.md § Wi-Fi not detected? |
| wifi/iommu | An Intel CNVi card can fail to initialise under `intel_iommu=on` (generic troubleshooting; the 2026-11-16 run saw no iwlwifi fault lines) | claimed | kargs.d/00-iommu.toml | README.md § Wi-Fi not detected? |
| wifi/backend | A stale `wifi.backend=iwd` in `/etc` is reverted before NetworkManager starts | configured | libexec/bazzite-tower-wifi-backend-guard | docs/RUNBOOK.md § Common issues |
| bluetooth/device | DISAGREE-6: USB `8087:0036` is the BE200 Bluetooth function | claimed | system_files/usr/lib/systemd/system-sleep/bazzite-tower-bluetooth-resume-guard | docs/RUNBOOK.md § Bluetooth: paired device won't reconnect after suspend |
| bluetooth/device | DISAGREE-6: `8087:0036` is "almost certainly" internal Bluetooth, marked UNVERIFIED inference | claimed | system_files/usr/lib/systemd/system-sleep/bazzite-tower-bluetooth-resume-guard | docs/research/iommu-groups-p1g7-2026-11-16.md § Update: sudo run (owner, 2026-11-16 21:50 local), same topology, kernel log now present |
| bluetooth/resume | After a 2.5-day suspend a mouse did not reconnect for 40+ minutes, until a reboot | observed 2026-09-19 | system_files/usr/lib/systemd/system-sleep/bazzite-tower-bluetooth-resume-guard | docs/RUNBOOK.md § Bluetooth: paired device won't reconnect after suspend |
| bluetooth/resume | After a 3 h suspend the adapter recovered by itself in 23 s | observed 2026-09-19 | system_files/usr/lib/systemd/system-sleep/bazzite-tower-bluetooth-resume-guard | docs/RUNBOOK.md § Bluetooth: paired device won't reconnect after suspend |
| bluetooth/resume | Resume hook restarts `bluetooth.service`, escalating to a USB unbind/rebind after 30 s (need for escalation unconfirmed) | configured | system_files/usr/lib/systemd/system-sleep/bazzite-tower-bluetooth-resume-guard | docs/RUNBOOK.md § Bluetooth: paired device won't reconnect after suspend |
| bluetooth/timeout | `bluetooth.service` start and stop capped at 10 s so resume cannot hang | configured | system_files/etc/systemd/system/bluetooth.service.d/10-fast-timeout.conf | docs/RUNBOOK.md § Bluetooth: paired device won't reconnect after suspend |
| bluetooth/autosuspend | `btusb enable_autosuspend=0` | configured | modprobe.d/btusb-no-autosuspend.conf | modprobe.d/btusb-no-autosuspend.conf § header comment |
| bluetooth/autosuspend | Autosuspend drops the Intel Bluetooth link on this laptop (undated) | claimed | modprobe.d/btusb-no-autosuspend.conf | modprobe.d/btusb-no-autosuspend.conf § header comment |
| bluetooth/ertm | STALE-8: comment says `bluetooth.disable_ertm=1` "is set separately as a karg"; no `kargs.d` fragment sets it | claimed | modprobe.d/btusb-no-autosuspend.conf | modprobe.d/btusb-no-autosuspend.conf § header comment |
| bluetooth/ertm | STALE-8: `bluetooth.disable_ertm=1` was on the live command line | observed 2026-06-20 | none | docs/research/i915-bug-report/raw-capture.txt § KERNEL CMDLINE (RAW - will be sanitized for posting); docs/research/i915-bug-report/REPORT.md § What I can provide |
| bluetooth/mouse | Arc Touch BT LE mouse (`045E:0804`) lost about half of clicks before the kernel; an M650 LE mouse worked in the same session. Arc not tested on another host | observed 2026-10-03 | none | docs/research/arc-mouse-click-loss-2026-10-03.md § Conclusion (same day) |

## Thermal and power

| Component | Fact | Status | Depends (file) | Source (file § heading) |
|---|---|---|---|---|
| power/firmware-default | Boots with cpufreq `EPP=power` and ACPI `platform_profile=low-power`, no power daemon (undated) | claimed | libexec/bazzite-tower-power-tuning | docs/RUNBOOK.md § CPU power & thermal |
| thermal/throttle | 96 throttle events per boot (undated) | claimed | build.d/90-power-thermal.sh | build.d/90-power-thermal.sh § CPU power/thermal: balanced baseline |
| power/baseline | At boot: `platform_profile=balanced`, `EPP=balance_performance` | configured | libexec/bazzite-tower-power-tuning | docs/RUNBOOK.md § CPU power & thermal |
| thermal/daemon | `thermald` is enabled | configured | build.d/90-power-thermal.sh | docs/RUNBOOK.md § CPU power & thermal |
| power/resume | EPP can reset across suspend; the image does not re-apply it on resume | claimed | libexec/bazzite-tower-power-tuning | docs/RUNBOOK.md § CPU power & thermal |

## Firmware, Secure Boot and TPM

| Component | Fact | Status | Depends (file) | Source (file § heading) |
|---|---|---|---|---|
| firmware/bios | BIOS N48ET33W (1.20) | observed 2026-06-20 | none | docs/research/i915-bug-report/REPORT.md § Hardware |
| firmware/bios | BIOS N48ET34W (1.21, dated 2026-05-11) is named as not carrying the CSME fix; whether it is installed is not recorded (the only BIOS version recorded as running is N48ET33W 1.20) | claimed | none | docs/research/i915-guc-tlb-2026-08-29.md § Executive Summary; docs/RUNBOOK.md § Freezes with no kernel trace (i915 GuC / stall detector) |
| firmware/csme | CSME/ME `18.0.5.2141`; no later re-check recorded | observed 2026-08-29 | none | docs/RUNBOOK.md § Freezes with no kernel trace (i915 GuC / stall detector) |
| firmware/csme | `fwupd` offered no ME update, even with `lvfs-testing` | observed 2026-08-29 | none | docs/research/i915-guc-tlb-2026-08-29.md § Executive Summary |
| firmware/csme | CSME `18.1.18.2644` or later is required for the GuC stall fix; `18.0.15.2515` insufficient (upstream reports) | claimed | none | docs/RUNBOOK.md § Intel CSME / ME firmware |
| firmware/gpu | DMC firmware `mtl_dmc.bin` 2.23 | observed 2026-06-20 | none | docs/research/i915-bug-report/REPORT.md § Software |
| firmware/gpu | GuC firmware `mtl_guc_70.bin` 70.53.0 | observed 2026-06-20 | none | docs/research/i915-bug-report/REPORT.md § Software |
| firmware/gpu | HuC firmware `mtl_huc_gsc.bin` 8.5.4 | observed 2026-06-20 | none | docs/research/i915-bug-report/REPORT.md § Software |
| firmware/gpu | GSC firmware `mtl_gsc_1.bin` cv1.0 r102.1.15.1926 | observed 2026-06-20 | none | docs/research/i915-bug-report/REPORT.md § Software |
| secureboot/state | Secure Boot enabled | observed 2026-11-24 | none | docs/RUNBOOK.md § Boot-chain baseline |
| secureboot/lockdown | Kernel lockdown `none`; owner decision pending | observed 2026-11-24 | none | docs/RUNBOOK.md § Boot-chain baseline |
| secureboot/mok | Image kernel is signed with the shared ublue MOK, already enrolled on ublue/Bazzite hosts | claimed | .github/base-refresh-policy.json, Containerfile | docs/RUNBOOK.md § Common issues |
| secureboot/iso | DISAGREE-7: live ISO "verified booting" to KDE under enforcing Secure Boot (commit `1962fcd`; date and machine not stated) | claimed | installer/src/titanoboa_hook_preinitramfs.sh | docs/CODEMAPS/iso-build.md § Status |
| secureboot/iso | DISAGREE-7: ISO boot gate "NOT RUN" (earlier implementation report, likely stale) | claimed | installer/src/titanoboa_hook_preinitramfs.sh | .claude/PRPs/reports/titanoboa-iso-workflow-report.md § Validation Results |
| tpm/present | DISAGREE-8: TPM2 present (`tpm0`, `/dev/tpmrm0`) | observed 2026-11-24 | none | docs/RUNBOOK.md § Boot-chain baseline |
| tpm/present | DISAGREE-8: "TPM2 availability on this laptop is UNVERIFIED" (marked superseded in the source by a note of 2026-11-28 that points to the 2026-11-24 observation) | claimed | none | docs/prp/cloison-kvm-compartments.md § 5.9 Secrets |
| tpm/keyslot | A TPM2 LUKS token bound to PCR 7 was enrolled on both volumes after the 2026-11-24 run (owner-reported) | claimed | none | docs/RUNBOOK.md § Boot-chain baseline |
| tpm/unlock | After `ujust tower-tpm-unlock reenroll`, the next reboot unlocked both volumes without a passphrase | observed 2026-12-18 | none | CHANGELOG.md § 2026-12-16 · r17.2 TPM unlock and game-software clean-up |
| firmware/boot | `/boot` is unencrypted; PCR 7 does not cover initramfs or command line | claimed | none | docs/RUNBOOK.md § Boot-chain baseline |
| firmware/boot | DISAGREE-9: whether the installed GRUB honours greenboot's boot counter is unverified (greenboot checked in the image only) | claimed | none | docs/RUNBOOK.md § Health-gated rollback (greenboot) and pinning the known-good deployment |
| firmware/boot | DISAGREE-9: greenboot "rolled the system back" twice after a black-screen boot (owner observation, no greenboot log quoted; not re-verified) | claimed | none | docs/research/kwin-screenlocker-abi-2026-07-26/REPORT.md § Symptom |

## Virtualisation, IOMMU and kernel arguments

| Component | Fact | Status | Depends (file) | Source (file § heading) |
|---|---|---|---|---|
| virt/iommu | `intel_iommu=on iommu=pt` | configured | kargs.d/00-iommu.toml | kargs.d/00-iommu.toml § header comment |
| virt/iommu | IOMMU active (`dmar0`, `dmar1`) | observed 2026-11-16 | kargs.d/00-iommu.toml | docs/research/iommu-groups-p1g7-2026-11-16.md § Platform |
| virt/iommu | No `pcie_acs_override` on the command line | observed 2026-11-16 | kargs.d/00-iommu.toml | docs/research/iommu-groups-p1g7-2026-11-16.md § Platform |
| virt/iommu | `vfio_iommu_type1.allow_unsafe_interrupts=N` | observed 2026-11-16 | kargs.d/00-iommu.toml | docs/research/iommu-groups-p1g7-2026-11-16.md § Platform |
| virt/iommu | KSM is off | observed 2026-11-16 | kargs.d/00-iommu.toml | docs/research/iommu-groups-p1g7-2026-11-16.md § Platform |
| virt/iommu | Interrupt remapping enabled in x2apic mode | observed 2026-11-16 | kargs.d/00-iommu.toml | docs/research/iommu-groups-p1g7-2026-11-16.md § Update: sudo run (owner, 2026-11-16 21:50 local), same topology, kernel log now present |
| virt/iommu | No DMAR or iwlwifi fault lines in the boot-time log | observed 2026-11-16 | kargs.d/00-iommu.toml | docs/research/iommu-groups-p1g7-2026-11-16.md § Update: sudo run (owner, 2026-11-16 21:50 local), same topology, kernel log now present |
| virt/group | BE200 Wi-Fi alone in IOMMU group 23, `reset_method` `flr bus` | observed 2026-11-16 | none | docs/research/iommu-groups-p1g7-2026-11-16.md § Candidates (endpoints exclude PCI bridges) |
| virt/group | NVIDIA dGPU alone in group 19, `flr bus` | observed 2026-11-16 | none | docs/research/iommu-groups-p1g7-2026-11-16.md § Candidates (endpoints exclude PCI bridges) |
| virt/group | Intel iGPU alone in group 0, `flr` | observed 2026-11-16 | none | docs/research/iommu-groups-p1g7-2026-11-16.md § Candidates (endpoints exclude PCI bridges) |
| virt/usb | Group 11: one xHCI (two hotplug ports) shared with Thunderbolt DMA; `reset_method` unreadable | observed 2026-11-16 | none | docs/research/iommu-groups-p1g7-2026-11-16.md § Update: sudo run (owner, 2026-11-16 21:50 local), same topology, kernel log now present |
| virt/usb | Group 12: the other xHCI (USB-A ports, camera, fingerprint, probably Bluetooth) shared with platform SRAM; `reset_method` unreadable | observed 2026-11-16 | none | docs/research/iommu-groups-p1g7-2026-11-16.md § Update: sudo run (owner, 2026-11-16 21:50 local), same topology, kernel log now present |
| virt/thunderbolt | `iommu_dma_protection=1`, `security=user` | observed 2026-11-16 | none | docs/research/iommu-groups-p1g7-2026-11-16.md § Platform |
| virt/passthrough | VFIO bind/unbind soak, suspend matrix and in-guest reset recovery not done | claimed | none | docs/research/iommu-groups-p1g7-2026-11-16.md § Provisional reading (not decisions) |
| virt/kargs | `vfio_pci.disable_vga=1 kvm.ignore_msrs=1 kvm.report_ignored_msrs=0` | configured | kargs.d/30-vfio-kvm.toml | kargs.d/30-vfio-kvm.toml § header comment |
| virt/kvmfr | DISAGREE-10: Looking Glass `kvmfr` is blocked and its boot autoload overridden (owner decision 2026-11-23) | configured | modprobe.d/disable-kvmfr.conf | docs/RUNBOOK.md § kvmfr disabled |
| virt/kvmfr | STALE-10: `kvmfr.static_size_mb=128` listed among live kargs (before the block) | observed 2026-11-16 | modprobe.d/disable-kvmfr.conf | docs/research/iommu-groups-p1g7-2026-11-16.md § Platform |
| virt/kvmfr | STALE-10: that karg may still appear from the base or a local `rpm-ostree kargs` entry (unverified) | claimed | modprobe.d/disable-kvmfr.conf | docs/RUNBOOK.md § kvmfr disabled |
| virt/kvmfr | The live command line carries no `kvmfr.static_size_mb` argument (the 2026-11-16 listing is from before the block) | observed 2026-11-29 | modprobe.d/disable-kvmfr.conf | docs/research/hardware-observations-2026-11-29.md § kvmfr |
| virt/kvmfr | DISAGREE-10: `kvmfr` was still loaded despite the block: inserted by `systemd-modules-load` in the initramfs, before the root switch, with 0 static devices and no `/dev/kvmfr` node | observed 2026-11-29 | modprobe.d/disable-kvmfr.conf | docs/research/hardware-observations-2026-11-29.md § kvmfr |
| virt/kvmfr | DISAGREE-10: the likely cause is that the initramfs keeps the base load entry without the block; initramfs contents not inspected | claimed | system_files/usr/lib/modules-load.d/kvmfr.conf | docs/research/hardware-observations-2026-11-29.md § kvmfr |
| kernel/cmdline | Live arguments that no current `kargs.d` fragment sets (boot, root and LUKS arguments aside): `bluetooth.disable_ertm=1`, `i915.enable_gsc_proxy=0`, `kvmfr.static_size_mb=128`, `split_lock_detect=off`, `rd.driver.pre=vfio-pci`; `mem_sleep_default=deep` differed from the fragment value (see DISAGREE-3) | observed 2026-06-20 | none | docs/research/i915-bug-report/raw-capture.txt § KERNEL CMDLINE (RAW - will be sanitized for posting); docs/research/i915-bug-report/REPORT.md § What I can provide |

## Input and USB devices

| Component | Fact | Status | Depends (file) | Source (file § heading) |
|---|---|---|---|---|
| input/touchpad | Sensel haptic touchpad `SNSL002D` | observed 2026-10-03 | udev/99-i2c-designware.rules | docs/research/arc-mouse-click-loss-2026-10-03.md § Conclusion (same day) |
| input/touchpad | TrackPoint present | observed 2026-10-03 | udev/99-i2c-designware.rules | docs/research/arc-mouse-click-loss-2026-10-03.md § Conclusion (same day) |
| input/i2c | Designware I2C controller and touch device pinned to `power/control=on` | configured | udev/99-i2c-designware.rules | udev/99-i2c-designware.rules § header comment |
| input/i2c | The attached i2c-HID device misses wakeups under runtime PM (undated) | claimed | udev/99-i2c-designware.rules | udev/99-i2c-designware.rules § header comment |
| input/keyboard | Internal keyboard is assumed to be i8042, not USB (marked "verify") | claimed | none | docs/prp/cloison-kvm-compartments.md § 5.6 USB VMs |
| usb/internal | Goodix fingerprint reader `27c6:6594` | observed 2026-11-16 | none | docs/research/iommu-groups-p1g7-2026-11-16.md § Update: sudo run (owner, 2026-11-16 21:50 local), same topology, kernel log now present |
| usb/internal | Integrated camera `30c9:00cd` | observed 2026-11-16 | none | docs/research/iommu-groups-p1g7-2026-11-16.md § Update: sudo run (owner, 2026-11-16 21:50 local), same topology, kernel log now present |
| usb/smartcard | Alcor smartcard reader `058f:9540` gets session-scoped access | configured | udev/99-smartcard.rules | docs/RUNBOOK.md § Device rules — triaged 2026-08-29 |
| usb/scanner | Plustek scanner `07b3:1436` gets session access for VM USB redirection | configured | udev/70-plustek-scanner.rules | udev/70-plustek-scanner.rules § header comment |
| usb/scanner | Native SANE scanning never worked with that scanner | claimed | udev/70-plustek-scanner.rules | udev/70-plustek-scanner.rules § header comment |
| usb/xr | XREAL (`3318`) and VITURE (`35ca`) glasses get session access | configured | udev/70-xreal-xr.rules, udev/70-viture-xr.rules | docs/RUNBOOK.md § Device rules — triaged 2026-08-29 |
