<!-- Generated: 2026-11-26 | Files scanned: 45 | Token estimate: ~650 -->
<!-- Targeted update: 2026-10-05 | Snitchwatch deployment boundary; not a full regeneration -->
# Architecture

**Type:** bootc OS-image repo — a declarative Fedora/Bazzite derivative. There is
no app runtime, database, or frontend; the "program" is a container image that
becomes a bootable OS.

**Base:** `ghcr.io/ublue-os/bazzite-nvidia-open` (KDE + NVIDIA open kernel
modules, F44+). The published `:snitchwatch-system` base is **chosen by
`.github/workflows/base-refresh.yml`** (daily): it resolves upstream `:stable` to an
immutable digest, overrides `BASE_IMAGE` in the accepted source checkout, and rejects bases
below the floor in `.github/base-refresh-policy.json` (see README, the `stable` channel section).
The `Containerfile` `BASE_IMAGE` digest pin is the default only for builds that bypass
base-refresh: local `just build` and PR CI's `snitchwatch-system` verify
leg. It is moved by hand in a reviewed PR (no bump automation). As of 2026-11-28 the
last change (2026-11-04) was Renovate's, made before Renovate was disabled for this image;
this map does not track the pinned tag or kernel. The 2026-08-28 move to
`bazzite-nvidia-open` (then tag `44.20260825`, kernel `7.2.0-ogc6.1`) picked up the i915
Meteor Lake s2idle-resume fix (kernel 7.2): the proprietary `bazzite-nvidia` had forked
onto a kernel track (`ogc-lts`, 6.18.x) that would not receive it; see
`docs/research/i915-bug-report/UPSTREAM-FIX-STATUS-2026-08-28.md`. Pinned
rather than `:stable` for reproducibility in those builds.
`bazzite-nvidia-open:stable` is also built by `build.yml` PR CI as the `system-stable` verify leg
(`BASE_IMAGE=...:stable` build-arg) — an early-warning check, not published; the separate `latest-stable` job does the same for the `none` (no-firewall) profile. `:latest`/`:stable` are frozen and `:latest-kernel` is retired. See the `Containerfile` header comment for the
full history.
**Publishes:** `ghcr.io/bearyjd/bazzite-tower:{latest, latest.YYYYMMDD, YYYYMMDD, <sha>}`
(only `:snitchwatch-system` is refreshed, by `base-refresh.yml`; `:latest`/`:stable` are frozen and `build.yml` publishes nothing)
and the same shape under `snitchwatch-system-*` (system bridge), cosign-signed by digest.

## Lifecycle (source → running OS)

```
Containerfile ──FROM base────┐
system_files/ ──COPY /───────┤ build.sh  (dnf + systemctl + drop-in files)
build_files/build.d/ ─RUN────┘        │
                                      ▼
                            bootc container lint
                                      │   base-refresh.yml: contracts → build → smoke → boot check
                                      │   → push GHCR → cosign sign (by digest) → move tags
                                      ▼
                   ghcr.io/bearyjd/bazzite-tower:latest ──┐
                                      │                    │ installer/ payload + titanoboa
                  bootc switch /      │                    ▼
                  rebase              │          live/installer ISO  (Secure Boot OK)
                                      ▼
                          laptop OS (ThinkPad P1)
```

## Entry points

- `Containerfile` — build entry: FROM base → COPY system_files → RUN build.sh → lint
- `build_files/build.sh` — thin runner; executes `build_files/build.d/*.sh` in filename order
- `build_files/build.d/` — all image customization, one concern per script (19 scripts)
- `system_files/` — static content baked verbatim into the image (units, recipes, kargs, helpers)
- `installer/` — separate payload builder for the live/installer ISO (titanoboa input)
- `Justfile` — local build / VM / test recipes
- `.github/workflows/build.yml` — PR verify only (publishes nothing)
- `.github/workflows/base-refresh.yml` — gated push + sign of `:snitchwatch-system` (`:latest`/`:stable` frozen)

## Application firewall boundary

`build_files/build.d/95-firewall.sh` selects the firewall and the independent
`SNITCHWATCH_BRIDGE=legacy|system` profile. `system` is the default (with `IMAGE_TAG=snitchwatch-system`); `legacy` stays selectable for the
frozen `:latest`/`:stable` lineage. In legacy, OpenSnitch
1.8.0 uses TCP `127.0.0.1:50051` and the user bridge is separately installed.
Both profiles retain `proc` and fail-open `allow`; eBPF stays off. Both profiles ship BPF
objects built per kernel at image build from their daemon's own commit (Track A,
manifest-checked; runtime-unverified): system a1353848, legacy v1.8.0 b404c4c6 (the RPM daemon's release).

The opt-in system candidate consumes a pinned native build and stages units
from the same Snitchwatch source. It supplies `/usr/bin/snitchwatch-bridge-cli`,
root-only gRPC and GUI-group Unix sockets, sysusers/tmpfiles, licensing and an
immutable installed-overlay manifest. The candidate separately compiles the
OpenSnitch 1.9.0 (upstream a1353848, the bridge's `vendor/opensnitch` gitlink) with the
reviewed shutdown/NFT ownership repair and records its source,
patch, binary and licenses in a daemon manifest. OpenSnitch's relative Unix address is
resolved from `/run/snitchwatch`; readiness/migration respect mutable `/etc`.
The GUI remains per user and no account receives GUI membership implicitly.

Historical October 4–5 VM artifact tests are preserved separately from fresh
image validation. Fresh native 0.1.1 reproducibility and the clean GUI build
on supported KDE 6.11 / Qt 6.11.2 passed at reconciled source `5c2b44a`.
Actual default KDE behavior and repaired-daemon shutdown/NFT behavior remain
enforcing-SELinux VM gates. See [system bridge research](../research/snitchwatch-system-bridge.md).

## Codemap index

- [image-build.md](image-build.md) — the `build.sh` pipeline (what the build does)
- [system-files.md](system-files.md) — what ships in the image (runtime surface)
- [iso-build.md](iso-build.md) — the live/installer ISO (separate `installer/` payload)
- [ci-cd.md](ci-cd.md) — workflows, promotion gate, tests
- [dependencies.md](dependencies.md) — base image, repos, packages, actions
- [../HARDWARE.md](../HARDWARE.md) — searchable hardware facts for the target laptop (status, dependent setting, source)
