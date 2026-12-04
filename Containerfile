# BASE_IMAGE selects which published tag this Containerfile builds. Two variants
# are built in CI from this one file (see .github/workflows/build.yml):
#   default (unset)     -> the pin below, published as `:latest` (safe/default)
#   ghcr.io/ublue-os/bazzite-nvidia-open:stable
#                        -> published as `:latest-kernel` (opt-in, tracks
#                           whatever kernel/driver upstream currently ships —
#                           see the history below for what that's meant in
#                           practice)
#
# Pinned by digest (not just tag): a tag is a mutable label at the registry, a
# digest is a hash of the actual content -- see "Strategic option: pin the base
# by digest" in docs/downstream-change-tracking.md. The pin is advanced by hand,
# in its own reviewed PR (no automation): `skopeo inspect docker://ghcr.io/ublue-os/bazzite-nvidia-open:stable`
# and replace the digest below in its own PR.
ARG BASE_IMAGE=ghcr.io/ublue-os/bazzite-nvidia-open@sha256:1afdfa96a8011ae269e8a79dc550e1024fb953f19b3a0483c6522ad4d5d1f3d1
ARG FIREWALL_DAEMON=opensnitch
ARG SNITCHWATCH_BRIDGE=system
ARG VM_GATE_SSH=0
# Which published tag this build represents -- descriptive, consumed by
# 98-rebrand-motd.sh so the login MOTD names the right channel. It must match
# the bridge profile: tests/smoke.sh requires `snitchwatch-system` when the
# profile is `system`, `latest` only for `none`, and `latest`/`latest-kernel`
# only for `legacy`. The
# defaults therefore change together; CI passes both via --build-arg (see
# build.yml, base-refresh.yml). Does not affect what gets built.
ARG IMAGE_TAG=snitchwatch-system

# Allow build scripts to be referenced without being copied into the final image
FROM scratch AS ctx
COPY build_files /

# Select only the requested dependency stage. Podman skips unused stages by
# default. Legacy has no native snitchwatch build (no scanner, bridge, daemon or
# snitchwatch checkout); its only build work is the per-kernel eBPF modules, from
# the OpenSnitch v1.8.0 commit its RPM daemon is built from (see the ebpf-legacy
# stages below), delivered through the snitchwatch-legacy stage.

# System bridge (opt-in), split so that third-party build code cannot reach what
# is trusted later (H1). The FROM chain of the scanner, daemon and assembly
# stages is prep only; the bridge stage, where ~660 crates' build scripts run
# (offline, as uid 65534 since M1 step 3), is an ancestor of nothing. Stage
# outputs cross only as allowlisted /handoff/* data that the assembly stage
# re-checks. The network is off for the scanner, both bridge and the assembly
# RUNs (only prep and daemon keep network, to fetch): if a builder rejects it,
# revert this block to the previous single RUN (git revert of the H1 commit).
# The bridge build is offline (M1 step 1) and is repeated in a sibling stage
# that is also an ancestor of nothing; assembly refuses unless the two tarballs
# are byte-identical (M1 step 2). Both bridge builds and the scanner build run
# their third-party code unprivileged (M1 step 3). A deterministic hostile crate
# in Cargo.lock still builds the same bytes in both (M1 not closed).
FROM registry.fedoraproject.org/fedora:45@sha256:ea0998f4c945b85c2134793cda4fac35ee394f0d677a04c5b1fe769e13f959b8 AS snitchwatch-prep
ARG FIREWALL_DAEMON
COPY --from=ctx /firewall/snitchwatch-system* /factory/
COPY system_files/usr/share/bazzite-tower/opensnitchd-default-config.json /candidate/legacy-config.json
COPY system_files/usr/share/bazzite-tower/opensnitchd-system-bridge-config.json /candidate/system-config.json
RUN SNITCHWATCH_BRIDGE=system FIREWALL_DAEMON="${FIREWALL_DAEMON}" bash /factory/snitchwatch-system-prep.sh /work/native

FROM snitchwatch-prep AS snitchwatch-scanner
ARG FIREWALL_DAEMON
RUN --network=none SNITCHWATCH_BRIDGE=system FIREWALL_DAEMON="${FIREWALL_DAEMON}" bash /factory/snitchwatch-system-scanner-stage.sh /work/native /handoff/scanner

FROM snitchwatch-prep AS snitchwatch-bridge
ARG FIREWALL_DAEMON
RUN --network=none SNITCHWATCH_BRIDGE=system FIREWALL_DAEMON="${FIREWALL_DAEMON}" bash /factory/snitchwatch-system-bridge-build.sh /work/native /handoff/bridge

FROM snitchwatch-prep AS snitchwatch-bridge-rebuild
ARG FIREWALL_DAEMON
RUN --network=none SNITCHWATCH_BRIDGE=system FIREWALL_DAEMON="${FIREWALL_DAEMON}" bash /factory/snitchwatch-system-bridge-rebuild.sh /work/native /handoff/bridge-rebuild

FROM snitchwatch-prep AS snitchwatch-daemon
ARG FIREWALL_DAEMON
RUN SNITCHWATCH_BRIDGE=system FIREWALL_DAEMON="${FIREWALL_DAEMON}" bash /factory/snitchwatch-system-daemon-build.sh /work/daemon-out && \
    python3 /factory/snitchwatch-system-handoff.py check daemon --daemon-verifier /factory/snitchwatch-system-daemon-verify.py /work/daemon-out && \
    python3 /factory/snitchwatch-system-handoff.py export daemon --daemon-verifier /factory/snitchwatch-system-daemon-verify.py /work/daemon-out /handoff/daemon

# Per-kernel OpenSnitch eBPF objects (Track A). The objects are not CO-RE, so
# they must be compiled against the exact kernel this image ships. ebpf-kernel
# reads BASE_IMAGE's own kernel-devel headers and refuses unless kernel-core,
# kernel-devel, /usr/src/kernels/<r> and /usr/lib/modules/<r> agree (never a
# Fedora-header fallback, never the build host's running kernel). The toolchain
# (pinned Koji clang21/llvm21) is installed once with network; both compiles are
# offline siblings, ancestors of nothing, and assembly refuses unless their
# objects are byte-identical. Shared by both profiles; legacy has its own ebpf-legacy-* compile stages below.
FROM ${BASE_IMAGE} AS ebpf-kernel
COPY --from=ctx /firewall/snitchwatch-system-ebpf.py /factory/
RUN --network=none python3 -B /factory/snitchwatch-system-ebpf.py kernel-export /handoff/ebpf-kernel

FROM snitchwatch-prep AS snitchwatch-ebpf-prep
ARG FIREWALL_DAEMON
RUN SNITCHWATCH_BRIDGE=system FIREWALL_DAEMON="${FIREWALL_DAEMON}" bash /factory/snitchwatch-system-ebpf-prep.sh /work/ebpf

FROM snitchwatch-ebpf-prep AS snitchwatch-ebpf
ARG FIREWALL_DAEMON
COPY --from=ebpf-kernel /handoff/ebpf-kernel/ /handoff/ebpf-kernel/
RUN --network=none SNITCHWATCH_BRIDGE=system FIREWALL_DAEMON="${FIREWALL_DAEMON}" bash /factory/snitchwatch-system-ebpf-build.sh /work/ebpf /handoff/ebpf-kernel /handoff/ebpf ebpf

FROM snitchwatch-ebpf-prep AS snitchwatch-ebpf-rebuild
ARG FIREWALL_DAEMON
COPY --from=ebpf-kernel /handoff/ebpf-kernel/ /handoff/ebpf-kernel/
RUN --network=none SNITCHWATCH_BRIDGE=system FIREWALL_DAEMON="${FIREWALL_DAEMON}" bash /factory/snitchwatch-system-ebpf-build.sh /work/ebpf /handoff/ebpf-kernel /handoff/ebpf-rebuild ebpf-rebuild

# Legacy profile (SNITCHWATCH_BRIDGE=legacy): the same per-kernel compile, for
# the upstream v1.8.0 release RPM daemon. The modules are built from commit
# b404c4c6 (what tag v1.8.0 peels to), fetched here with network and re-hashed
# against the pin offline; 95-firewall.sh refuses unless the downloaded RPM is
# the pinned v1.8.0 one. These stages do not descend from snitchwatch-prep, so
# legacy never builds or fetches any native snitchwatch source. Assembly descends
# from the base, not the toolchain stage: no compiler in its ancestry.
FROM registry.fedoraproject.org/fedora:45@sha256:ea0998f4c945b85c2134793cda4fac35ee394f0d677a04c5b1fe769e13f959b8 AS ebpf-legacy-base
COPY --from=ctx /firewall/snitchwatch-system* /factory/
RUN SNITCHWATCH_BRIDGE=legacy bash /factory/snitchwatch-system-ebpf-legacy-base.sh

FROM ebpf-legacy-base AS ebpf-legacy-prep
RUN SNITCHWATCH_BRIDGE=legacy bash /factory/snitchwatch-system-ebpf-prep.sh /work/ebpf

FROM ebpf-legacy-prep AS ebpf-legacy
COPY --from=ebpf-kernel /handoff/ebpf-kernel/ /handoff/ebpf-kernel/
RUN --network=none SNITCHWATCH_BRIDGE=legacy bash /factory/snitchwatch-system-ebpf-build.sh /work/ebpf /handoff/ebpf-kernel /handoff/ebpf ebpf

FROM ebpf-legacy-prep AS ebpf-legacy-rebuild
COPY --from=ebpf-kernel /handoff/ebpf-kernel/ /handoff/ebpf-kernel/
RUN --network=none SNITCHWATCH_BRIDGE=legacy bash /factory/snitchwatch-system-ebpf-build.sh /work/ebpf /handoff/ebpf-kernel /handoff/ebpf-rebuild ebpf-rebuild

FROM ebpf-legacy-base AS ebpf-legacy-assembly
COPY --from=ebpf-kernel /handoff/ebpf-kernel/kernel-facts.json /handoff/ebpf-kernel/kernel-facts.json
COPY --from=ebpf-legacy /handoff/ebpf/ /handoff/ebpf/
COPY --from=ebpf-legacy-rebuild /handoff/ebpf-rebuild/ /handoff/ebpf-rebuild/
RUN --network=none SNITCHWATCH_BRIDGE=legacy bash /factory/snitchwatch-system-ebpf-legacy-assemble.sh /handoff /out

FROM scratch AS snitchwatch-legacy
COPY --from=ebpf-legacy-assembly /out/ /out/

FROM snitchwatch-prep AS snitchwatch-system
ARG FIREWALL_DAEMON
COPY --from=ctx /firewall/snitchwatch-system* /tools/
COPY --from=snitchwatch-scanner /handoff/scanner/ /handoff/scanner/
COPY --from=snitchwatch-bridge /handoff/bridge/ /handoff/bridge/
COPY --from=snitchwatch-bridge-rebuild /handoff/bridge-rebuild/ /handoff/bridge-rebuild/
COPY --from=snitchwatch-daemon /handoff/daemon/ /handoff/daemon/
COPY --from=ebpf-kernel /handoff/ebpf-kernel/kernel-facts.json /handoff/ebpf-kernel/kernel-facts.json
COPY --from=snitchwatch-ebpf /handoff/ebpf/ /handoff/ebpf/
COPY --from=snitchwatch-ebpf-rebuild /handoff/ebpf-rebuild/ /handoff/ebpf-rebuild/
RUN --network=none SNITCHWATCH_BRIDGE=system FIREWALL_DAEMON="${FIREWALL_DAEMON}" bash /tools/snitchwatch-system-assemble.sh /work/native /handoff /out

# `none` profile: no firewall, no Snitchwatch. The stage carries only the profile
# marker, so a SNITCHWATCH_BRIDGE=none build depends on none of the prep, daemon,
# bridge, scanner or eBPF stages above (95-firewall.sh removes the remaining
# OpenSnitch/Snitchwatch files that COPY system_files/ brings in).
FROM scratch AS snitchwatch-none
COPY --from=ctx /firewall/snitchwatch-none-marker /out/usr/share/bazzite-tower/snitchwatch-bridge-profile

# DL3006 is a false positive here: this names a build STAGE picked by an ARG
# (snitchwatch-legacy/-system/-none), not an untagged registry image.
# hadolint ignore=DL3006
FROM snitchwatch-${SNITCHWATCH_BRIDGE} AS snitchwatch-selected

# Base: bazzite KDE + NVIDIA **open** kernel modules, F44+, desktop variant
# (not deck-based). This was proprietary (`bazzite-nvidia`) until 2026-08-28;
# see the dated history below for the full chain of reasoning. Short version:
#
# The Meteor Lake i915 cx0 PHY-A s2idle-resume regression (root cause,
# git-verified 2026-06-20: the cx0 DPLL-framework rewrite, lead commit
# 1a7fad2aea74, landed in kernel 7.0 and was absent in 6.19 — no karg/driver
# workaround existed; PSR/DC/FBC, xe, runtime-PM were all ruled out) forced
# this repo onto a 6.19.x pin for two months while every 7.0.x/7.1.x kernel
# remained broken. The fix (commit 062499cc4813b5a3, "drm/i915/mtl+: Enable
# PPS before PLL", closes freedesktop #16042) landed in mainline 7.2 — but by
# the time 7.2 actually shipped (2026-08-20), upstream had forked the
# proprietary/`bazzite-nvidia` flavor onto its own `ogc-lts` kernel track
# (6.18.44), decoupled from the fixed 7.2.x main line, while `bazzite-nvidia-
# open` followed main to 7.2.0-ogc6.1. So the *only* upstream tag that both
# carries the i915 fix and is still actively tracked is the open-modules one.
#
# Decision (2026-08-28): move the default pin to `bazzite-nvidia-open`,
# pinned to `44.20260825` (kernel 7.2.0-ogc6.1, driver 610.57.04) rather than
# tracking `:stable`, for the same reproducibility reason as every prior pin
# here. This is a deliberate trade, not a strict upgrade:
#   - Driver `610.57.04` is NVIDIA's New Feature Branch (NFB, 11-month
#     support window), released 2026-08-03 — i.e. weeks old at pin time, not
#     the 3-year-support Long Term Support Branch (`580.x`) the proprietary
#     flavor carries. It's also what unlocks features the LTSB will not get
#     by policy (bugfix/security only) — DRM color-pipeline / HDR output,
#     newer Vulkan extensions, zero-copy NVDEC import for Wayland compositors.
#   - The hybrid GPU-switching stack changes with it: `bazzite-nvidia-open`
#     uses `cardwire` (eBPF-based, "early development" per its own README);
#     the proprietary/LTS flavor uses `supergfxctl` instead (an older,
#     previously-deprecated-then-restored tool with at least one reproduced
#     failure mode on this same Bazzite stack — ublue-os/hwe#200).
#   - No suspend/resume evidence specific to this exact hardware (Meteor Lake
#     + Ada RTX 4070 Max-Q, ThinkPad P1) was found for either flavor in either
#     direction — the field reports checked were all other platforms/GPUs.
# `bootc rollback` / re-pinning BASE_IMAGE back to a `bazzite-nvidia` tag is
# the mitigation if this regresses in practice. Full analysis:
# docs/research/i915-bug-report/UPSTREAM-FIX-STATUS-2026-08-28.md
#
# --- Prior history, while the default pin was proprietary `bazzite-nvidia` ---
# (per-date status files were deleted; the 2026-08-28 file below supersedes them)
#   :stable      = 7.1.5-ogc5.1  (still regressed as of 2026-08-08)
#   44.20260429  = 6.19.11-ogc1  (the pin used 2026-06-20 through 2026-08-28)
# 2026-07-04: fix landed in torvalds/linux master (062499cc4813b5a3) but was
#   not yet in any released 7.0.y/7.1.y stable kernel or bazzite-nvidia:stable.
# 2026-07-13: bazzite-nvidia:stable jumped to 7.1.3-ogc3.4; fix confirmed
#   absent from linux-7.1.y at 7.1.3.
# 2026-07-23: fix confirmed present in mainline v7.2-rc1+, but 7.2 had not
#   released and bazzite-nvidia:stable was still on 7.1.3-ogc5.1.
# 2026-08-08: 7.2 still unreleased; bazzite-nvidia:stable at 7.1.5-ogc5.1.
# 2026-08-28: 7.2 released with the fix — but bazzite-nvidia:stable had by
#   then moved to the unaffected-but-unfixed 6.18.44 `ogc-lts` track instead
#   of following it. Default pin moved to bazzite-nvidia-open (see above).
#   docs/research/i915-bug-report/UPSTREAM-FIX-STATUS-2026-08-28.md
FROM ${BASE_IMAGE}

# OpenSnitch is the only supported firewall daemon (the Portmaster spike was
# abandoned and removed), or `none` (paired only with SNITCHWATCH_BRIDGE=none: no
# firewall at all); build_files/build.d/95-firewall.sh rejects any other value.
ARG FIREWALL_DAEMON
ARG SNITCHWATCH_BRIDGE

# Off by default -- Bazzite does not enable sshd out of the box, and this
# leaves that alone. Only a VM-gate build run with --build-arg VM_GATE_SSH=1
# enables sshd.socket, and only a disk built from disk_config/vm-test.toml
# (not disk.toml, which is what ships and what the ThinkPad boots) has a user
# or key to log in with. `:latest` is unaffected either way. See the
# `run-vm-ssh` recipe comment in the Justfile.
ARG VM_GATE_SSH

ARG IMAGE_TAG

# OCI image labels. These are baked into the image for local `podman build`;
# CI additionally layers ArtifactHub/metadata labels via docker/metadata-action.
LABEL org.opencontainers.image.title="bazzite-tower"
LABEL org.opencontainers.image.description="Bazzite desktop + QEMU/libvirt/Docker for ThinkPad P1"
LABEL org.opencontainers.image.source="https://github.com/bearyjd/bazzite-tower"

# Fail invalid bridge/firewall combinations before the customization packages.
RUN --mount=type=bind,from=ctx,source=/,target=/ctx \
    SNITCHWATCH_BRIDGE="${SNITCHWATCH_BRIDGE}" FIREWALL_DAEMON="${FIREWALL_DAEMON}" bash /ctx/firewall/snitchwatch-system-mode.sh

### SYSTEM FILES
# Static content baked verbatim into the image: systemd units, ujust recipes,
# and bootc kernel-argument fragments. Copied before build.sh runs so it can
# enable the units that land here.
COPY system_files/ /
COPY --from=snitchwatch-selected /out/ /
# Kept with the policy source under /usr/share and installed into /etc by the
# build step, which merges rather than replacing any base policy entries.
COPY cosign.pub /usr/share/bazzite-tower/containers/bazzite-tower-cosign.pub

### MODIFICATIONS
RUN --mount=type=bind,from=ctx,source=/,target=/ctx \
    --mount=type=cache,dst=/var/cache \
    --mount=type=cache,dst=/var/log \
    --mount=type=tmpfs,dst=/tmp \
    FIREWALL_DAEMON="${FIREWALL_DAEMON}" SNITCHWATCH_BRIDGE="${SNITCHWATCH_BRIDGE}" VM_GATE_SSH="${VM_GATE_SSH}" IMAGE_TAG="${IMAGE_TAG}" /ctx/build.sh

### LINTING
RUN bootc container lint
