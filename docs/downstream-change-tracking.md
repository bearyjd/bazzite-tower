# Staying in sync with upstream Bazzite without silently breaking

**Status:** Layers 1–5 implemented (digest-pinned default + smoke and exact
candidate runtime gates + upstream package-diff early warning + issue
notifications). The `safe-pin` and `latest-kernel` lanes are retired; the floating
early-warning role moved to the PR verify legs on upstream `:stable`
(`system-stable`, system profile; `latest-stable`, `none` profile). The
`snitchwatch-system` PR leg builds on the Containerfile pin.
**Goal:** keep `bazzite-tower` riding the cutting edge of upstream Bazzite
(`ghcr.io/ublue-os/bazzite-nvidia-open:stable`) while guaranteeing that an upstream
change can never silently land a broken image on the laptop — and that we get a
GitHub-issue notification the moment something does break.

---

## 1. The problem, stated precisely

The image is a Bazzite base plus
[`build_files/build.sh`](../build_files/build.sh). The `Containerfile` pins the
default base by digest; the daily publisher resolves upstream `:stable` itself.
Pull-request and pre-publication builds are checked for four things:

1. the container **builds**, and
2. `bootc container lint` passes, and
3. `tests/smoke.sh` passes against the built image, and
4. the image boots its systemd and passes `tests/boot-check.sh`.

[`build.yml`](../.github/workflows/build.yml) does this on pull requests,
[`base-refresh.yml`](../.github/workflows/base-refresh.yml) daily (07:17 UTC)
before it publishes (with `tests/smoke.sh` and `tests/boot-check.sh` from the policy-pinned
source commit, so a new assertion applies there only after a repin). [`boot-test.yml`](../.github/workflows/boot-test.yml) runs
the build and boot check (no smoke step) weekly and on image-affecting PRs.

`build.yml` publishes nothing; `:snitchwatch-system` is published by `base-refresh.yml` (daily), and the laptop follows it. `:stable` stays frozen. The owner can dispatch the reviewed `none` profile to `:latest`; its first publication is pending. **"Build is green" is not the same as "image works."**
The highest-risk areas fail in different ways:

| Area | Dominant failure mode | Caught by CI today? |
|------|----------------------|---------------------|
| **QEMU / libvirt** — the `qemu` sysusers/orphan-shadow dance, the six modular `virt*.socket` enables, `libvirtd.service` masking, default-network autostart symlink | Mostly **build-time** (a renamed package or a unit that no longer exists makes `systemctl enable` error) **but also silent runtime** (the qemu-user logic stops creating the user → `virtqemud` crash-loops on boot, yet the build was green) | Build-time: **yes**. Runtime: **partly**. `boot-check.sh` fails if the `qemu` user, the `virtqemud`/`virtnetworkd` sockets or the `qemu:///system` connect break; the other sockets, the `libvirtd.service` mask and the autostart symlink are checked on disk only (`smoke.sh`) |
| **Wi-Fi backend guard** | Almost entirely **silent runtime** — depends on NetworkManager's `wifi.backend` config semantics, the presence of `iwd`/`wpa_supplicant`, and unit ordering. None of that is exercised by a `dnf install` | **Partly**. `smoke.sh` checks the unit, helper and `wpa_supplicant` are present; `boot-check.sh` fails if the guard does not run cleanly. No step in either sets up "`iwd` selected but not enabled", so the fallback is not tested; NetworkManager being active is informational only |
| **Docker CE / `$releasever`** | **Build-time** — Fedora bumps (e.g. F44 → F45) before Docker CE publishes that `baseurl`, so the repo 404s | **Yes** when the base CI builds on has moved: PR legs on `:stable` and the daily refresh. The weekly boot test builds the pinned default, so it does not see a new upstream release |

The blind spot was **silent runtime** behaviour: the QEMU sysusers hack and the
Wi-Fi guard are the kind of logic that keeps compiling while quietly doing nothing
after an upstream change. The boot check now covers the main QEMU path (the table
above lists what it does not); the guard's fallback behaviour is still uncovered.

The specific upstream changes that can trigger each failure:

- **QEMU user (`build.d/40-sysusers-fixup.sh`):** the base image moves from shipping
  orphan `qemu:` shadow/gshadow lines to something else; `systemd-sysusers`
  behavior changes; a packaging change ships (or stops shipping) the qemu
  sysusers snippet. Our guarded `groupadd`/`useradd` fallback covers a lot, but
  a *rename* of the user or a libvirt change in how it resolves the user would
  slip through.
- **Modular libvirt unit names (`build.d/60-libvirt-services.sh`):** upstream renames
  or consolidates `virtqemud.socket` / `virtproxyd.socket` / etc., or flips back
  toward monolithic `libvirtd`. `systemctl enable <missing-unit>` errors at
  build (caught), but a *semantic* change — e.g. `libvirtd.service` no longer
  existing to mask — could change behavior silently.
- **Wi-Fi guard (`system_files/usr/libexec/bazzite-tower-wifi-backend-guard`):**
  NetworkManager changes the `wifi.backend` config key, the conf.d precedence,
  or the default supplicant; `iwd`/`wpa_supplicant` packaging changes. The guard
  greps real paths (`/etc/NetworkManager`, `/usr/lib/NetworkManager`) and calls
  `systemctl is-enabled iwd` — any of those assumptions can drift.
- **Polkit rule (`system_files/usr/share/polkit-1/rules.d/49-bazzite-tower-libvirt-manage.rules`):** a polkit major bump changes the
  JS rules API, so the libvirt manage password requirement could stop applying (manage would fall back to libvirt's own group-`libvirt` YES rule).
- **kargs (`system_files/usr/lib/bootc/kargs.d/00-iommu.toml`):** bootc changes
  how `kargs.d` is read, so IOMMU silently stops being applied.

---

## 2. Design principles

1. **Tests should encode *intent*, not just existence.** Assert the things
   `build.sh` is *trying* to achieve (qemu user resolvable, virt sockets
   enabled, guard active) so they break loudly when an upstream change undoes
   them.
2. **The laptop must only ever pull a tested image.** Decouple "we built an
   image" from "we promoted it to the tag the laptop tracks."
3. **Prevention over rollback.** `bootc rollback` exists, but never rebasing
   into a broken state in the first place is strictly better.
4. **Notify through GitHub issues** (chosen channel): tracked, deduplicated,
   free, and GitHub already emails on scheduled-workflow failure by default.

---

## 3. The plan (layered, in priority order)

> **Implemented (Layers 1–5).** `base-refresh.yml` (publishes `:snitchwatch-system`) and
> the `build.yml` PR verify legs run `tests/smoke.sh` and
> `tests/boot-check.sh` against the freshly built image *before* publishing, so a
> failing assertion leaves that channel's tags on the last-good image. `build.yml` only
> verifies pull requests (its release and `notify` jobs were deleted, so it no
> longer opens `ci-failure-<variant>` issues; any old ones are closed by hand).
> Failures show as red PR checks, and `base-refresh.yml` failures show in the
> Actions run. Run the smoke checks locally
> with `just smoke`. The layer text below is the original plan, written when
> `build.yml` published `:latest`.

### Layer 1 — Promotion gating (highest value)

**Today:** every green build pushes `:latest`; the laptop rebases onto it. A bad
upstream bump can reach the laptop before we know.

**Change to:**

1. Build → push a **candidate** tag (by-SHA, e.g. `:sha-<short>`, and/or
   `:testing`), always.
2. Run the test layers below against that candidate.
3. **Only retag/promote the candidate to `:latest`** (and the dated tags) **if
   the tests pass.**

The laptop keeps tracking `:latest`. A broken upstream bump now fails the gate,
`:latest` stays pinned to the last-good image, and an issue is opened — the
laptop never rebases into a broken state. This is the single most valuable
change and is what makes "cutting edge" and "stable" compatible.

Mechanically in `build.yml`: split into `build` (push candidate) → `test` →
`promote` jobs, where `promote` runs `skopeo copy`/`podman tag` from the
candidate digest to `:latest` and the dated tags, gated on `needs: test`.

### Layer 2 — Cheap container smoke tests (seconds, no VM)

Run `podman run --rm <candidate> <cmd>` assertions. Proposed checks, each tied
to a script in `build.d/` or a `system_files/` artifact:

**QEMU / libvirt**
- `getent passwd qemu` and `id qemu` succeed → guards the sysusers/orphan-shadow
  dance.
- `systemctl is-enabled virtqemud.socket virtnetworkd.socket virtnodedevd.socket
  virtnwfilterd.socket virtstoraged.socket virtproxyd.socket` → all `enabled`.
- `systemctl is-enabled libvirtd.service` → `masked`.
- `test -L /etc/libvirt/qemu/networks/autostart/default.xml` → autostart symlink
  present.
- `command -v qemu-system-x86_64 virsh virt-install` → all resolve.
- polkit rule file `/usr/share/polkit-1/rules.d/49-bazzite-tower-libvirt-manage.rules` present, returns `AUTH_ADMIN_KEEP` for manage, sorts before `50-libvirt.rules`; no `/etc/polkit-1/rules.d/50-libvirt-wheel.rules`.

**Wi-Fi**
- `systemctl is-enabled bazzite-tower-wifi-backend-guard.service` → `enabled`.
- `test -x /usr/libexec/bazzite-tower-wifi-backend-guard`.
- `command -v wpa_supplicant` → present (the backend the guard falls back to).

**Boot args / first-boot**
- `test -f /usr/lib/bootc/kargs.d/00-iommu.toml`.
- `systemctl is-enabled bazzite-tower-firstboot.service` → `enabled`.

**Docker**
- `command -v docker` and `docker --version`; `containerd --version`.

Implement as a small `tests/smoke.sh` that loops over assertions and exits
non-zero on the first failure, called from the `test` job. Near-zero cost,
catches a large fraction of regressions.

### Layer 3 — Boot test (the only thing that proves *runtime* behavior)

> **Implemented as a publication gate (with a hosted-runner-friendly twist).** GitHub-hosted runners
> have no `/dev/kvm`, so instead of a TCG VM boot,
> `base-refresh.yml` (before publishing) and the `build.yml` PR verify legs boot each
> built image's own systemd as PID 1 with
> `podman run --systemd=always` (a path these ublue/Bazzite images are built to
> support) and runs `tests/boot-check.sh` inside it via `podman exec`. That
> reliably exercises socket activation, the oneshots and the guard, and — the key
> check — **connects to `qemu:///system`**, the end-to-end proof the qemu user
> resolves and `virtqemud` initializes (regression #8). Checks the container cannot
> answer reliably (such as NetworkManager and OpenSnitch being active) are SOFT
> (reported, non-fatal). Kargs application is not checked; the smoke test covers
> the `kargs.d` files. `boot-test.yml` runs the same script on image-affecting PRs,
> weekly (Sun 07:00 UTC) and on demand; its scheduled and manual failures open a
> `boot-test-failure` issue. The original VM-based sketch below is kept for
> reference.

Reuse the existing [`build-disk.yml`](../.github/workflows/build-disk.yml) qcow2
output. Boot it (TCG is acceptable if the runner has no `/dev/kvm`; we only need
to reach `multi-user.target`) and run in-guest:

- `systemctl is-active virtqemud` (socket-activate it first via
  `virsh -c qemu:///system list`).
- `virsh -c qemu:///system list` exits 0 → the qemu user + modular daemons
  actually work end-to-end.
- `nmcli -f WIFI g` / `nmcli radio wifi` and confirm the active backend is
  `wpa_supplicant` (not stranded on a non-running `iwd`) → the *only* real proof
  the Wi-Fi guard behaves.
- `bootc status` shows the kargs applied (IOMMU).

The hosted-runner systemd check now runs before publication and on PRs;
the separate scheduled workflow remains a diagnostic signal. This closes the
virtqemud silent-runtime gap that Layer 2 can only approximate. For Wi-Fi it
proves only that the guard runs, not that its fallback works.

### Layer 4 — Upstream "what changed" early warning

> **Implemented.** `.github/workflows/base-watch.yml` runs daily (05:00 UTC,
> ahead of the daily base-refresh): it pulls `bazzite-nvidia-open:stable`, builds a package
> manifest, and `ci/base-diff.py` diffs it against the last-seen manifest,
> filtered to the blast-radius regex. On a blast-radius change it opens/comments
> on a deduplicated `base-bump` issue with a `name old → new` summary, then
> records the refreshed manifest. The manifest lives only on the orphan
> `base-watch-state` branch (that one file, no repo source), because `main`
> requires pull requests; `ci/base-watch-state.sh` restores and records it with
> non-force pushes (tested offline by `tests/test-base-watch-state.sh`). A missing
> branch is a first run, which just records the baseline; any other git failure
> fails the job. Recording follows the issue step, so a failed issue step leaves
> the old baseline and the next run reports the change again.

**Automated bump PRs (removed).** The weekly `base-bump.yml` workflow (and its `BUMP_TOKEN` secret, `ci/base-bump.sh`, guard and blast-diff scripts) was removed by owner decision; the pin is now bumped by hand in a reviewed PR.

On each scheduled run, before/after pulling the base:

1. `podman run --rm ghcr.io/ublue-os/bazzite-nvidia-open:stable rpm -qa | sort` →
   current manifest.
2. Diff against the last-seen manifest (kept on the `base-watch-state`
   branch).
3. Filter the diff to our blast radius: `qemu*`, `libvirt*`, `NetworkManager`,
   `iwd`, `wpa_supplicant`, `polkit`, `systemd`, `kernel`, `bootc`,
   `docker-ce` / `$releasever`.
4. If anything in that set changed, open/update a tracking issue:
   *"Base bumped: qemu 9.1→9.2, NetworkManager 1.50→1.52."*

This is the heads-up **even when tests still pass**, so a risky bump gets human
eyes before it has a chance to bite.

### Layer 5 — Notifications (GitHub issues)

- On any failure in the `test`/`promote`/boot jobs, **auto-open a deduplicated
  GitHub issue** (search for an open issue with a fixed marker label/title; if
  found, comment instead of opening a duplicate; auto-close when a later run
  goes green). A small `actions/github-script` step or the `gh` API covers this.
- GitHub additionally emails the cron's last editor on scheduled-workflow
  failure by default, so no extra wiring is needed for email.
- Phone push (ntfy.sh / Discord) is intentionally **out of scope** per the
  chosen channel; can be added later as one `curl` in the failure step.

---

## 4. Strategic option: pin the base by digest (adopted)

> **Decided and implemented.** The `Containerfile` default `BASE_IMAGE` is pinned
> by digest. Bumps are made by hand in a reviewed PR (the weekly bump automation was
> removed); `renovate.json` disables that package. The
> pin does not decide every build: `base-refresh.yml` resolves its own base and
> the `system-stable` and `latest-stable` PR legs track the floating `:stable` tag. The original sketch,
> written before the decision, is kept below for reference.

The then-current approach floats the `:stable` tag and relies on the promotion
gate to stay safe. A cleaner-attribution variant:

- **Pin the base to a digest** in the `Containerfile` and let
  [Renovate](../renovate.json) open a PR for each digest bump.
- Every upstream movement becomes its own PR that runs the full test gate,
  **automerges when green**, and is **flagged when red**.

Tradeoff: a PR per bump (automergeable), in exchange for never being more than
one *tested* PR behind and knowing exactly which bump broke things. The
floating-tag + promotion-gate approach also works; the digest pin just gives
finer-grained attribution. The recommendation at the time was to decide this once
Layers 1–2 landed.

---

## 5. Suggested rollout order

1. **Layer 1 + Layer 2** together (`tests/smoke.sh` + split build/test/promote
   jobs + issue-on-failure). Highest value, lowest complexity, no VM.
2. **Layer 5** issue automation (folded into step 1's `test`/`promote` jobs).
3. **Layer 4** package-diff early warning (independent, low risk).
4. **Layer 3** boot test (nightly), once the cheaper layers are trusted.
5. Revisit **Section 4** (digest pin) as a deliberate call. Done: adopted.

---

## 6. Concrete file touch-list (for when we implement)

> Original plan, not the as-built layout: for example, `build.yml` has no `promote`
> job, and `boot-test.yml` runs weekly and builds a container image, not a qcow2.

- `.github/workflows/build.yml` — split into `build` → `test` → `promote`;
  candidate tag on build; promote gated on `needs: test`; issue-on-failure step.
- `tests/smoke.sh` *(new)* — Layer 2 assertions.
- `tests/boot-check.sh` *(new)* — in-guest Layer 3 assertions.
- `.github/workflows/boot-test.yml` *(new, nightly)* — build qcow2 + run
  `boot-check.sh`.
- `.github/workflows/base-watch.yml` *(new, scheduled)* — Layer 4 manifest diff
  + issue.
- `ci/base-watch-state.sh` *(new)* — keeps the last-seen base package manifest
  (`bazzite-nvidia-open-stable.txt`) on the bot-updated `base-watch-state` branch.
- `Containerfile` / `renovate.json` — digest pin (done) and its update
  automation (removed: no bump automation; Renovate disabled for it).
