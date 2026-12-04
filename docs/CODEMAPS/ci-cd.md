<!-- Generated: 2026-11-26 | Files scanned: 8 | Token estimate: ~800 -->
<!-- Targeted update: 2026-10-07 | OpenSnitch patch-test workflow; not a full regeneration -->
# CI / CD

Workflows, highlighted test scripts and the base-change diff filter. Full failure model:
[`../downstream-change-tracking.md`](../downstream-change-tracking.md).

## Workflows (`.github/workflows/`)

| Workflow | Triggers | Flow | Issue label |
|---|---|---|---|
| `build.yml` | push main (ignores README/docs/**), PR, Sun 06:00 UTC, dispatch | PR-only **verify** retains all three contexts (`safe-pin`, `latest-kernel`, `snitchwatch-system`), credential-free actual-head checkout/tree proof and local smoke/runtime checks. PR-only **source-gates** runs the source-safety step once, in parallel with the builds; the required `Verify image (...)` contexts (`verify-required`) need both it and `verify`, so none passes without the gate. Default-branch **release** publishes only opt-in `:latest-kernel` after build/test/signing/SPDX/provenance gates. A separate **notify** job reads each release leg's actual conclusion from the Actions API. source-gates and release fetch the policy `sourceCommit` (anonymous, depth 1) before the source-safety step, for `tests/test-base-refresh.py` (3 attempts, 5 s apart; the step fails if all fail) | `ci-failure-<variant>` |
| `base-refresh.yml` | daily, dispatch; `main` only | policy-pinned accepted product source + fresh immutable upstream base → read-only resolve/build/validate jobs → checkout-free publisher → verified signature, SPDX, build provenance, GitHub attestation and host signature policy → recheck current main policy hash immediately before public pointers. Legacy moves `:stable` and compatibility `:latest`; reviewed r16.1 system moves only `:snitchwatch-system`. No per-base owner approval. resolve fetches the policy `sourceCommit` (anonymous, depth 1) before `tests/test-base-refresh.py` (3 attempts, 5 s apart); if all fail the run stops. a separate `resolve` step then runs `gh attestation verify` on the upstream digest (keyless GitHub build provenance pinned to `ublue-os/bazzite` (exact), the source branch (exact), the OIDC issuer, and a `build.yml` signer workflow that `gh` matches by prefix, not exactly; constants in `ci/base-refresh.py`; policy `upstreamVerification.mode`: `observe` records only, default; `enforce` fails closed; GH_TOKEN scoped to that step; see RUNBOOK "Upstream base attestation check") | — |
| `boot-test.yml` | PR (build paths), Sun 07:00 UTC, dispatch | actual PR-head SHA checkout + head/tree proof in read-only boot job → build → `podman run --systemd=always /sbin/init` → wait running/degraded → exec `tests/boot-check.sh` | `boot-test-failure` (separate non-PR notifier only; no candidate code or checkout) |
| `base-watch.yml` | daily 05:00 UTC, dispatch | pull `bazzite-nvidia-open:stable` → `rpm -qa` manifest → `ci/base-watch-state.sh restore` reads the last-seen manifest from the orphan `base-watch-state` branch (absent branch = first run; any other git error fails) → `ci/base-diff.py` → heads-up issue → `record` commits the manifest there only if it differs (non-force push, bounded retry; never writes main; offline test `tests/test-base-watch-state.sh` via `just test-ci`) | `base-bump` |
| `base-bump.yml` | Sat 05:30 UTC, dispatch | needs `BUMP_TOKEN` secret (else no-op: GITHUB_TOKEN PRs don't trigger CI) → `ci/base-bump.sh` resolves `bazzite-nvidia-open:stable` digest, rewrites the candidate `Containerfile` pin (automatic refresh resolves its base separately) → `ci/base-bump-guard.py` (reuses `ci/base-refresh.py` version/kernel parsing + `base-refresh-policy.json` floor; kernel from the image `ostree.linux` label of old and new digest) emits `automerge=true` only if Fedora major unchanged, kernel same-or-newer, policy floor met **and the blast-radius package diff (`ci/base-blast-diff.sh`: `podman pull` + `rpm -qa` of the old and new digest one at a time, same manifest as `base-watch.yml`, filtered by `ci/base-diff.py`'s `BLAST_RADIUS`) is empty**, else `false` + reason (fail closed; non-empty diff names the first 5 packages, an uncomputable/implausible diff says "not computed"); the sanitized full diff goes in the PR body → branch `base-bump/<digest>` + PR (guard decision in body; the existing-PR lookup and the supersede sweep count only same-repo PRs, `isCrossRepository == false`, so a fork PR with the predictable branch name cannot suppress or be closed by the bump; offline test `tests/test-base-bump-workflow.py` via `just test-ci`); if `true`, `gh pr merge --auto --merge` (needs repo "Allow auto-merge"; re-armed on rerun); superseded PRs get auto-merge disabled before closing. Never builds. Renovate is disabled for this image so only this workflow bumps it | — |
| `lint.yml` | PR to main (paths: `Containerfile*`, `**.sh`, `Justfile`, itself), dispatch | **advisory** (continue-on-error): `just lint` (shellcheck) + `just lint-containerfile` (hadolint pinned by digest in the Justfile); read-only, 10 min cap |
| `ci/repin-snitchwatch.py` (tool, not a workflow) | manual: `pins --source DIR --commit SHA`, then `policy --commit TOWER_SHA`; dry-run unless `--write` | computes pins JSON commit/tree/submodule/file hashes (incl. every tracked file of the two built scanner crates)/finish-args, `EXPECTED_PINS_SHA256`, fixtures, policy `nativeSource`; policy source fields with UTC `sourceCreated` and `daemonPatchSha256` (from the daemon pins at that commit); refuses (exit 2) on pins that are not a UTF-8 JSON object, pins≠nativeSource, daemon pins≠daemonSource, a bridge or daemon verifier not hashing its pins, a malformed daemon patch hash or one the patch file does not hash to, non-ancestor, or a commit not on the first-parent history of `refs/remotes/origin/main` (or that ref missing); tested by `tests/test-repin-snitchwatch.py` | — |
| `build-disk.yml` | dispatch (platform amd64/arm64), PR (disk.toml path) | resolve `:latest` once to an immutable digest → verify it with `cosign.pub` → `sudo podman pull` that digest and run the digest-pinned bootc-image-builder container directly (no third-party action; `tests/test-build-disk-workflow.py` asserts this and runs in `build.yml`'s source-safety step; resets rootful storage + forces overlay first per BIB#446) → qcow2 disk image (rootfs=btrfs) → artifact or S3. anaconda-iso disabled: upstream BIB#1188 + bazzite#3418 | — |
| `snitchwatch-daemon-patch.yml` | PR + push main (paths: `build_files/firewall/snitchwatch-system-daemon-*`, its script, itself), dispatch | `tests/test-snitchwatch-daemon-patch.sh`: pinned Fedora builder fetches the pinned, signature-verified Koji toolchain RPMs (helper `fetch` mode) plus live dependency RPMs, applies the pinned OpenSnitch patch to upstream `b404c4c` via the factory's check-source gates, then a `--network=none` container runs gofmt (patched files), `go vet` (netfilter/nftables/statistics/netlink in full; root/ui/rule/procmon without the three analyzers upstream code trips), `go test -race` on root/netfilter/nftables/statistics/netlink/procmon/rule/ui (three upstream ui race failures, one rule timing flake and four upstream procmon `TestCacheEvents*` races skipped by name; upstream's privileged nftables tests skip) and a plain `go test` pass that also runs the skipped tests. The netlink tests use loopback sock_diag and fail rather than skip under `SNITCHWATCH_REQUIRE_CONFINED_TESTS`. Not required (path-filtered). No image build | — |
| `koji-head-check.yml` | daily 04:30 UTC, dispatch | read-only (`contents: read`, no secrets/issues): `ci/koji-head-check.py` HEADs every pinned Koji `kojiPath` (16 RPMs in the three snitchwatch pin files). Exit 1 (GONE 404/410, FORBIDDEN stable 401/403, or SIZE_MISMATCH) fails the run = the alert; exit 3 (only TRANSIENT: other responses/errors, cause printed, or the 420 s deadline) passes with a `::warning::`. Offline test `tests/test-koji-head-check.py` (both `build.yml` jobs, `just test-ci`) | — |
| `build-iso.yml` | dispatch, Sun 08:00 UTC | resolve `:latest` once to a digest and `cosign verify` it with `cosign.pub` (`ci/verify-media-source.sh`, fail closed) → `podman build installer/` payload FROM that digest only (live session + Anaconda, Fedora-signed kernel for Secure Boot) → titanoboa → bootable ISO → checksum + cosign sign-blob → artifact or S3 | `iso-failure` |

The `installer/` payload + titanoboa contract is documented in
[iso-build.md](iso-build.md). `base-watch.yml` retries the base-image pull
before failing (transient GHCR 502s). `build-iso.yml` pins rootful podman to
**native kernel overlayfs** (job-global `/etc/containers/storage.conf`) before
any podman use: the ubuntu-24.04 runner's podman bundle rework switched root
storage to fuse-overlayfs, which EINVALs the nested `podman pull`'s literal
`.wh.*` whiteout writes inside the payload build container (issue #47, PR #48).

**Shared steps** in `build.yml`: `Install just` and `Validate source safety
contracts` are defined once in `source-gates` (YAML anchors, so it precedes `release`) and aliased in `release`. `verify` no longer runs them (about 126 s plus apt/just/fetch setup was serial in front of every leg; `tests/test-ci-speed.py` pins that the gate is not dropped). A gate failure now shows on the `source-gates` check within minutes, while the required contexts report after the legs finish;
edit the test list there only. Anchors, not a local composite action: nothing new
is read from the checkout in the signing job. They cannot cross files, so
`lint.yml` keeps its own `Install just`; `base-refresh.yml` runs its own,
smaller accepted-source list.

**Gate ordering** in `build.yml`: both jobs build and run smoke/runtime-systemd
checks against their own exact local candidates. Before any candidate push, the
release job queries that immutable local tag's RPM database and creates a
deterministic SPDX 2.3 installed-RPM inventory; it does not re-pull the
candidate for SBOM generation. This is intentionally not a whole-filesystem or
language-dependency catalog. It then pushes the same local candidate, signs and
verifies the RPM-inventory SBOM against its remote digest, verifies GitHub
provenance, and only then promotes that unchanged digest to public tags. A
broken image therefore never advances a published variant (each tag stays
last-good independently). The separate `notify` job opens — and later
auto-closes — each leg's labelled tracking issue, independently of whether
`release` finished cleanly or was cancelled/killed partway through.

`base-refresh.yml` permits missing-stable initialization only through the
reviewed, API-verified run2/attempt1 recovery described below; other missing
baselines hold for independently reviewed recovery. It reads `.github/base-refresh-policy.json`: both product
profiles pin reviewed source `091795aa50871bef4f3741dc3af104ae5428b416`.
Legacy retains `IMAGE_TAG=latest`; system retains
`IMAGE_TAG=snitchwatch-system`. Source SHA/tree/cleanliness and profile contracts
are checked before the build; independent validation checks image/RPM/SPDX
identity and actual Bazzite/kernel floors (`45.20261105` /
`7.2.15-ogc1.1.fc45`). The Bazzite version grammar is `NN.NNNNNNNN` with an
optional `.N` revision (N 1-9999, since 2026-11-17: `45.20261117.1`); anything
else fails closed. The publisher fetches trusted code from the GitHub API at
the dispatched main SHA, with no source checkout. Policy staleness blocks tag
movement. New features need a merged pin PR and a reviewed policy update; owner
laptop testing is not required first (owner decision 2026-11-27).

The r16.1 transition changes only the global source identity and exact system
release-baseline digest, retaining the profile schema and all native pins. The
only direct system baseline is
`sha256:3f9a0d238e69917a33a23710a53963e70b64526cc8e44f9d24787944dcca1f27`,
and only after successful repository-key signature verification. Old/arbitrary
digests require destination-bound signed refresh provenance and monotonic version
checks; missing system tags fail closed. Regression tests cover these boundaries
and source tree/timestamp substitution. Historically, that transition merged only
after protected promotion, independent destination signature/SPDX checks,
exact-head CI and independent policy review. Host runtime acceptance was not
established; the owner authorized the CI-based release path.

All four refresh artifact consumers (legacy/system validators and publishers)
use SHA-pinned download-artifact v8.0.2, strict digest mismatch errors and explicit
extraction. Each requires the completed download-path output through a quoted
environment variable before validation/revalidation, trust setup or publication.
This carries over the candidate pipeline's proven large-artifact transport fix;
it adds no trust exception and changes no profile or job permission.

Refresh trust collection checks exact staged policy/key/registry bytes and active
key/registry copies. The active policy is an intentional merge with upstream
rules: require reject default, exact tower signing rule and no more-specific
tower scope, then bind its complete bytes/hash and independently re-extract it.
The single reviewed missing-stable recovery is server run2/attempt1 only, tied to
failed run `40062419690` at `d8407c60f74ceafbcbc2e333198c9fd23ce4e260`;
GitHub API metadata and complete attempt-1 jobs must prove both publishers were
skipped. Run3+, reruns, API failure and identity mismatches HOLD.

Historical (r16.1): the promoter bound candidate run `40118265705` to image
digest `sha256:3f9a0d238e69917a33a23710a53963e70b64526cc8e44f9d24787944dcca1f27`
with provenance source `1c01f086f58bd33a5d7651254671e57723d45561`. The promoter,
its owner `release` environment and fixed-digest promotion are retired. Automatic
base refresh uses the policy-pinned path above; fixed-digest promotion never
fabricated signed base-refresh provenance.

All stable OCI workflows share `bazzite-tower-stable-writers` with cancellation disabled. The r13 candidate/promoter pipeline (`r13-candidate.yml`, `release.yml`, `ci/r13-candidate-data.py`, `docs/r13-publication.md`) was retired on 2026-11-27; `ci/r13-publication.py` remains as the read-only gate library imported by `ci/base-refresh.py`.

## Test scripts (`tests/`)

- `test-build-workflow-job-names.py` — the `notify` lookup matches the `release` job name, and the `release` job's aliased source-safety step has no `if` or `continue-on-error`.
- `test-ci-speed.py` — the source-safety gate runs in its own PR job (every original script still listed, no `if`/`continue-on-error`, exact-head proof first, pinned actions), `verify` no longer duplicates it, and `verify-required` needs both jobs with the required context names unchanged. Runs in the `source-gates` and `release` blocks.
- `test-workflow-signing-secret.py` — the signing key reaches only cosign steps or a boolean presence flag; `cosign-installer`, `login-action` and `buildah-build` each have one full-SHA pin with a `# vX.Y.Z` comment (which Renovate needs) across all workflows. `build.yml` runs it; `base-refresh.yml` does not.
- `test-r13-publication.py` — digest, bounded-read, duplicate-JSON, output-injection and OCI tamper refusals, absence of the retired pipeline entrypoints, and the `build.yml` privilege boundaries; actual PR-head proof rejects synthetic-merge/missing identities and boot PR tokens cannot write issues. Offline fixtures only.

- `test-snitchwatch-image-stages.py` — H1 stage split: Containerfile stage names/FROM chain, no bridge build in the ancestry of scanner/daemon/assembly, the sibling `snitchwatch-bridge-rebuild` (same build lines and paths as the bridge stage, ancestor of nothing, tarball-only handoff) and assembly's byte comparison of the two tarballs before use (`handoff.py compare-bridge`, behavioural: identical/one byte/extra or missing member/links/special files), `stage.py` deriving `reproducible`, `--network=none` only and always on the scanner/bridge/bridge-rebuild/assembly RUNs (exact offline/online stage sets), the bridge stage's offline probe first, allowlisted fresh `CARGO_HOME`, exported `CARGO_NET_OFFLINE` and offline fetch preflight, exact `COPY --from` handoffs, assembly tooling only from `ctx`/the re-hashed prep checkout, no CI layer/remote cache; behavioural handoff allowlist/merge/network-probe and unprivileged bridge-execution tests. Both Validate source safety contracts blocks (`source-gates`, `release`) run it.

- `test-snitchwatch-gate.py` — offline wrapper reporting, failure propagation,
  prerequisites, network isolation and timeout contracts; both image
  validation jobs run it. `just snitchwatch-gate` snapshots exact inputs and
  retains per-check logs/hashes; offline PASS leaves runtime UNVERIFIED.

- `smoke.sh` — offline; CI pipes it in (`podman run -i <img> bash -s <`), `just smoke` redirects a read-only mounted copy to `bash -s` in the container. Asserts the virtualisation and monitoring intent plus Docker/Cockpit/Waydroid disabled by default, a baked Docker group without user membership, Cockpit's loopback drop-in, the reporting-only health helper, and two base-image contracts, both on disk only: NVIDIA — the module's vermagic names the image's one kernel, `nvidia-smi` is on PATH with every library `ldd` lists resolved, and `/usr/lib64/libnvidia-ml.so.1` (which it dlopens) resolves to a file (`nvidia-smi` is never run, NVML is never opened, no kernel module is loaded); greenboot — packages and executable present, healthcheck and rollback-trigger units enabled, a link under `/etc/systemd/system`, resolving to the shipped unit file, for each unit named by `WantedBy=`/`RequiredBy=` in each shipped unit's `[Install]` (a unit naming none fails), and the same for the healthcheck wanted by `multi-user.target`. Which units the rollback trigger names is upstream's choice and is not pinned; no rollback is exercised. It retains the existing firewall, kernel-argument, firmware, and desktop contracts; reports every failure, not just the first.
- `boot-check.sh` — runtime, inside the booted image. HARD = qemu user resolves, virtqemud/virtnetworkd active, `virsh -c qemu:///system` connects, wifi-guard active + not-failed, optional Docker/Cockpit/Waydroid services disabled, and no SOF storm in the boot journal. SOFT (container limits) = NetworkManager and firstboot.
- `test-rpm-inventory-spdx.sh` — fixture contract for `ci/rpm-inventory-spdx.py`, the standard-library SPDX 2.3 generator (installed-RPM TSV in, deterministic predicate out): deterministic ordering and valid EVRA/SPDX structure, while malformed, empty, and duplicate RPM inventories fail closed.
- `test-opensnitch-readiness.sh` — behavioral legacy readiness/dispatch tests. `test-snitchwatch-system.sh` covers read-only system preflight and transactional migration, refusal and rollback with fixtures; `test-snitchwatch-image-build.py` covers selector/refusal and immutable artifact/overlay provenance. `test-snitchwatch-image-build-daemon.py` checks the separate patched-daemon source/patch/build inventory and actual installed-binary identity. Both source-gates/release jobs run these checks. `test-snitchwatch-daemon-patch.sh` (own workflow, above) is the only place the patch's Go and C harness tests run. None of these checks exercise a GUI or prove NFQUEUE/SELinux behavior.
- `test-docker-libvirt-forwarding.sh` — hard mocked contract: exact `virbr0` `192.168.122.0/24` / `wlp9s0f0` stateful tagged rule pair, multi-NAT discovery, idempotence, discovery failures, and safe stale-rule pruning that leaves unowned rules untouched. `test-docker-libvirt-forwarding-hooks.sh` verifies the trigger contracts (libvirt path unit + service, no libvirt hook, NetworkManager dispatcher, Docker drop-in). `test-docker-libvirt-forwarding-integration.sh` is a separate privileged, opt-in host probe because nested Docker firewall support is runner-dependent.
- `test-docker-ce-gpg-pin.sh` — Docker CE key pin: static checks (comments stripped, including non-zero curl `--connect-timeout`, `--max-time` and `--retry-max-time` on the key download) plus functional cases with throwaway keys and no network (match passes; wrong, short and off-by-one pins, a two-key file, empty/garbage/missing files fail; `$HOME/.gnupg` untouched). Listed in `build.yml` (both jobs), `base-refresh.yml`
- `test-i915-drm-debug-capture.sh` — offline test for `scripts/i915-drm-debug-capture.sh` (journalctl is a PATH stub; no root): `grab` refuses a pre-planted symlink or existing file at the output name, refuses a symlinked or group/world-writable `I915_CAPTURE_DIR`, writes a 0600 file into a fresh 0700 `mktemp -d` directory by default (never the current directory), and rejects non-numeric mask/window before any bash arithmetic. Not wired into a workflow; run it by hand after touching the script
- `test-koji-head-check.py` — `ci/koji-head-check.py` vs a local `ThreadingHTTPServer`: OK, 404/410, size mismatch, 503-then-200 retry, stable 403 (FORBIDDEN), 429/mixed/slow/garbage-reply (TRANSIENT, exit 3), deadline, redirects, malformed pins (exit 2, no request), test-only flags refused without `KOJI_HEAD_CHECK_TESTING=1`, `--list` on the real pins (no network). Never contacts Koji. Listed in `build.yml` (both jobs), `just test-ci`
- `test-snitchwatch-deny.py` (deny opt-in helper, fake root, no systemd), `test-repin-snitchwatch.py` (`ci/repin-snitchwatch.py` against throwaway git repos), `test-endpoint-events-packages.py` (`build.d/64-endpoint-events-packages.sh` with PATH shims), `test-agent-token-report.py` (synthetic logs), `test-docker-dropin-drift.sh` (`scripts/docker-dropin-drift-check.sh` against fixture roots; run by hand, not yet listed in `build.yml`), `test-titanoboa-pin.sh` (Justfile `titanoboa_rev` is a pinned SHA) and `test-just-format-scope.sh` (`just format` hands a stubbed `shfmt` only files under `build_files/`, `scripts/` and `installer/`) — hermetic, no network/root. Listed in `build.yml` (`source-gates` and `release`) only; not in `just test-ci` (ci/base tests only). The `source-gates` and `release` jobs install the same pinned `just` as `lint.yml`, which `test-agent-token-report.py` and `test-just-format-scope.sh` need

## Snitchwatch VM evidence scope

The [October 4 system-bridge validation](../research/snitchwatch-system-bridge.md)
is a manual disposable-VM result, separate from these image release gates.
It proved real GUI decisions, authorization, token rotation and headless startup
with SELinux enforcing using a guest-only bridge install and repaired Flatpak.
October 5 follow-up also passed an isolated clean source build of the corrected
system manifest, bounded request cleanup and conditional rendered-GUI tests.
Default KDE startup, daemon shutdown and runtime lifecycle remain gates; these
results do not establish immutable image installation or an automated image
release gate. The opt-in system candidate adds immutable manifest,
native loader, named-account, socket/token and resolved-unit checks. The
separate patched-daemon verifier checks the installed executable even when
rootless boot containers cannot start NFQUEUE; an active daemon additionally
requires the reviewed process hash, arguments and root UID. Fresh
enforcing-SELinux image VM evidence is a separate manual check
that no workflow enforces. Default release
variants retain legacy TCP `127.0.0.1:50051`/`allow`; new system bridge/daemon features reach publication only through a
reviewed policy repin (the r13 candidate flow is retired). Automatic base
refresh uses the separately pinned accepted system product; it does not accept
features on its own.

## Diff filter (`ci/base-diff.py`)

Blast-radius regex over package NAME: `qemu* / libvirt* / edk2-ovmf / swtpm / virt-* /
NetworkManager* / iwd / wpa_supplicant / polkit* / systemd* / kernel* / bootc /
docker-ce* / containerd* / moby*`. Emits a markdown report + `GITHUB_OUTPUT` `changed`/`report`.

## Local mirror (Justfile)

`just build-snitchwatch-system` creates the local opt-in native system candidate;
`just build-snitchwatch-system-vm` additionally sets VM_GATE_SSH for the disposable
SSH gate. Neither recipe publishes an image or installs a GUI.

`just smoke` = the build.yml smoke step only (source contracts and boot check are
separate): same script and assertions, delivered by a
read-only mount rather than `podman run -i` (a pty-allocating `podman` wrapper
never forwards stdin's end-of-file). Also `just build`, `just build-qcow2`,
`just run-vm-qcow2`, `just spawn-vm`, `just build-iso-live` (payload + titanoboa
ISO), `just check`/`lint`/`format`.

## OpenSnitch resource and eBPF packaging fixtures

The source-contract gates in `build.yml` (the `source-gates` and `release` jobs) run
`python3 tests/test-snitchwatch-resources.py` alongside the daemon/image
fixtures; `base-refresh.yml` does not run it. It checks interval CPU accounting using monotonic
elapsed time, RSS/thread series, identity changes, missing/permission/timeouts,
and rejects absent/nonregular/wrong-format BPF object fixtures. It also executes
the RUNBOOK backup/trap/editor sequence with recording command doubles,
covering backup failures, editor failure, restoration retry and HUP/INT/TERM
without privileged host actions. The installed
reporting-only sampler is `bazzite-tower-snitchwatch-resources`; owner A/B tests
are documented in RUNBOOK and remain separate from CI. The built-image smoke
gate requires all three ELF BPF objects while retaining the allow/proc baseline;
no CI fixture establishes live kernel probe compatibility.
