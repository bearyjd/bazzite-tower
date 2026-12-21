# Release playbook (snitchwatch-system image)

How the snitchwatch-system image reaches the laptop. **The r13 candidate and
`release.yml` (**Release Snitchwatch System**) pipeline was retired on 2026-11-27**
(owner decision): `r13-candidate.yml`, `release.yml`, `ci/r13-candidate-data.py`
and `docs/r13-publication.md` are removed. What remains live is the base-refresh
publication path (below), the pin procedure and the policy repin. Sections marked
*Retired* are kept as history only; their steps cannot be run any more. The
`ci/r13-publication.py` library and its tests remain because `ci/base-refresh.py`
imports it.

**Scope:** this applies only when the owner has explicitly authorized release
work. Otherwise the `AGENTS.md` rule stands: no push, merge or PR without an
explicit owner instruction.

## Base refresh versus feature acceptance

`base-refresh.yml` runs daily and by dispatch on `main`, without a per-base owner
approval. `.github/base-refresh-policy.json` pins accepted product source
`8d96c705b5b8b1f101a4ffaaffcb9dfb39d81693`. The system profile publishes `:snitchwatch-system` on schedule or dispatch.
The owner can publish the profile without OpenSnitch or Snitchwatch as `:latest`
by dispatching with `publish_latest=true`. No successful `publish-none` run was
recorded at this checkpoint. The default dispatch runs the system lane alone.
The [changelog](../CHANGELOG.md) records the last verified public image and
keeps publication evidence separate from policy selection. For the cutover, both the initial actor and any rerun actor must be
`bearyjd`. Both lanes use the same accepted source and resolved upstream digest.
`:stable` stays frozen.
The workflow resolves a fresh immutable Bazzite base, enforces the
`45.20261105` / `7.2.15-ogc1.1.fc45` floor and rejects stale policy, then requires
build/test/signing/SPDX/provenance/host-policy gates before publication.
Credential-free validation checks that Bazzite’s firewalld service is enabled
in the actual image for both active profiles.

Historically, the r16.1 refresh-policy transition merged only after protected
promotion, independent destination signature/SPDX checks, green CI on the exact
policy PR head and independent review. Its sole system
release-baseline exception is `sha256:3f9a0d238e69917a33a23710a53963e70b64526cc8e44f9d24787944dcca1f27`,
verified with the repository key before use. The prior r15.1 digest receives no
exception. Normal destination-bound signed refresh provenance still enforces
monotonic Bazzite/kernel versions. A missing system tag always fails closed.
Host runtime acceptance was not established; the owner
authorized that CI-based release path. This does not establish runtime or host eBPF compatibility.

The missing-`:stable` recovery is authorized only for server-assigned workflow
run 2, attempt 1, on the exact `main` workflow identity. Run 1
(`40062419690`, head `d8407c60f74ceafbcbc2e333198c9fd23ce4e260`) failed during
installed-policy collection after the legacy build, smoke and boot gates; its
publisher jobs never ran. The reviewed policy records this exact failed run/head.
Before allowing missing `:stable`, the publisher reads GitHub's run metadata and
attempt-1 jobs API and requires completed failure, run 1/attempt 1, the expected
repository/workflow/main/head, a complete job list, and both publishers skipped.
API errors or any mismatch fail closed. Other run numbers, reruns, and later
missing canonical tags fail closed; they cannot reset the signed version
baseline. If this bounded recovery fails before establishing `:stable`, another
independently reviewed recovery change is required. Do not delete the canonical
tag or widen the missing-tag exception to recover.

Installed trust validation distinguishes immutable staging intent from the active
policy merge performed by the accepted installer. The staged policy/key/registry
and active key/registry retain exact hash checks. Active policy requires reject
by default and the exact repository key and `matchRepository` rule; more-specific
tower tag/digest/child scopes are refused. Its full bytes and hash are recorded,
bound by provenance, and independently re-extracted by the credential-free
validator; unrelated upstream policy rules remain intact.

Feature acceptance is now only: merge the pin PR (below), then make the new
product source the automatic-refresh source with an independently reviewed
`.github/base-refresh-policy.json` repin. The retired candidate/promoter
sequence is no longer available. Laptop runtime testing is not required before
the repin (owner decision 2026-11-27). The candidate
`Containerfile` pin is moved by hand in a reviewed PR; merging it does not accept features.

The initial `:latest` transition accepts only the exact reviewed, key-signed legacy
digest as a baseline and checks the legacy refresh attestation and version floors.
While the reviewed bootstrap remains in policy, an owner-approved rollback to that
exact legacy digest can use the same checks on a subsequent authorized dispatch.
After a successful cutover, promptly remove the `none` bootstrap in a reviewed
follow-up so that `:latest` requires a signed `none` baseline. Scheduling
`none` refresh is a separate decision. Each publisher updates its own channel. If a
transport failure leaves `:latest` ambiguous, verify its signed digest and freshness
before the owner starts a fresh dispatch with `publish_latest=true`.

## Roles

- **Primary agent**: one orchestrator. Plans, pushes branches, merges PRs that
  pass the merge rule and dispatches workflows, each as the owner authorizes.
- **Executor sub-agents**: write each change in its own worktree and open a PR.
- **Independent reviewers**: separate read-only sub-agents (opus for release and
  security review) that
  never authored the change. Every PR gets one. First line of output is `VERDICT: PASS` or `VERDICT: FAIL`.
- **Owner**: anything on the laptop that needs sudo or a reboot. Agents never do
  it. Laptop runtime testing is not required before a policy repin (owner
  decision 2026-11-27).

Merge rule: merge only when CI is green on the exact PR head AND an independent
review reports no CRITICAL/HIGH. Use `gh pr merge --merge --match-head-commit <sha>`.
Never force-push (including `--force-with-lease`); to update a branch, merge main in.

## Testing method (cheapest first, every step evidenced)

1. Local offline gates in the worktree: `just lint`, `just check`,
   `python3 tests/test-r13-publication.py`, `tests/test-snitchwatch-system.sh`,
   `tests/test-snitchwatch-toolchain.sh`, `python3 tests/test-snitchwatch-image-build.py`,
   `python3 tests/test-snitchwatch-image-build-daemon.py`, `tests/check-supply-chain.sh`,
   `python3 tests/test-snitchwatch-system.py`, `python3 tests/test-snitchwatch-gate.py`.
   No `just build` or podman builds; CI builds the images.
2. PR CI on the exact head: Build + Verify for both variants (`snitchwatch-system`,
   `system-stable`), plus the boot test when it is not
   path-filtered. A merge commit's CI does not count; the candidate head is the PR head.
3. Independent review of the PR (see Roles). Reviewers recompute hashes themselves;
   they do not trust the author's numbers.
4. Recompute every pinned value from git bytes, never by hand:
   `git rev-parse <sha>^{tree}`, `sha256` of `git show <sha>:<path>`, and the
   Snitchwatch submodule gitlink with `git ls-tree`.
5. For a policy repin, run `git fetch origin main`, then
   `python3 ci/repin-snitchwatch.py policy --commit <main
   sha>` (dry run), then add `--write`. `<main sha>` must be an ancestor of `HEAD`
   and on the first-parent history of `refs/remotes/origin/main` (a commit of main
   itself, not a PR commit that reached main through a merge). It sets `sourceCommit`, `sourceTree`,
   `sourceCreated` and `daemonPatchSha256` (the `patchSha256` of
   `snitchwatch-system-daemon-pins.json` at that commit), and prints the old and
   new hash. It refuses, changing nothing, if either pins file there is not a
   UTF-8 JSON object, the bridge pins at that commit differ
   from `nativeSource`, the daemon pins differ from `daemonSource` (an upstream
   move is a separate reviewed change), either verifier's `EXPECTED_PINS_SHA256`
   does not hash its pins file there, `patchSha256` is not 64 lowercase hex or is
   not the hash of `snitchwatch-system-daemon-shutdown.patch` there, the commit is
   outside that history, or `refs/remotes/origin/main` is missing.
   Only its history checks (ancestor of `HEAD`, first-parent history of
   `refs/remotes/origin/main`) apply solely when the tool is used; neither CI nor
   `base-refresh` repeats them. The rest are also checked elsewhere:
   `tests/test-base-refresh.py` in CI compares `sourceTree` and `sourceCreated`
   with the commit at `sourceCommit`, and `daemonSource` and `daemonPatchSha256`
   with the daemon pins there; `ci/base-refresh.py` refuses at refresh time an
   accepted source whose bridge pins differ from `nativeSource` or whose daemon
   pins differ from `daemonSource` or `daemonPatchSha256` (it also checks the
   format of that hash); and the `snitchwatch-system` image build refuses a pins
   file that its verifier's `EXPECTED_PINS_SHA256` does not hash, or a daemon
   patch that does not hash to `patchSha256` (`snitchwatch-system-verify.py`,
   `snitchwatch-system-daemon-verify.py`, `snitchwatch-system-daemon-stage.py`).
   The tool does
   not compare the trust files (`cosign.pub`, the containers `policy.json` and
   `registries.d/bazzite-tower.yaml`) with that commit; check them, because the
   refresh refuses a difference. The tool lists every file that still mentions
   the old source commit. In those files, update only statements about the
   currently accepted source, including the hardcoded value in
   `tests/test-base-refresh.py`, which fails until it is updated. Leave
   historical records (dated entries and accounts of earlier transitions, for
   example in `.agent_native/agent_roadmap.md`) as written. Then run
   `python3 tests/test-base-refresh.py`.
6. Watch CI in the background (`gh run watch … --exit-status` or an until-loop on
   `gh run view --json status`); read only `--log-failed | grep` excerpts.
7. No laptop runtime acceptance is required before a policy repin (owner decision
   2026-11-27). CI and independent review are the gates before publication.

## Order of operations (steps 3-9 retired)

1. **Source**: Snitchwatch changes merge to its `main` with green CI + review.
2. **Pin**: tower PR updates `build_files/firewall/snitchwatch-system-pins.json`
   (`sourceCommit`, `sourceTree`; every `sourceFiles` hash re-checked) and
   `EXPECTED_PINS_SHA256` in `snitchwatch-system-verify.py`, plus doc mentions.
   Keep the existing refresh policy in place through this PR. The `pins`
   helper also calculates `nativeSource`, which belongs in the policy PR with
   the new accepted Tower commit. Gates, review, merge.
3. **Retired (2026-11-27)**: GUI candidate, candidate identity, control commit,
   arm-and-fire, record and promoter PR/dispatch (formerly `r13-candidate.yml`,
   `release.yml` and `docs/r13-publication.md`) no longer exist. After step 2,
   continue with the policy repin described under "Base refresh versus feature
   acceptance".

## Owner runtime acceptance (laptop)

Optional: not a gate before a policy repin (owner decision 2026-11-27). Use it to
confirm what base-refresh published. The `r13-candidate` registry package is
retired; the image is `ghcr.io/bearyjd/bazzite-tower:snitchwatch-system`
(bridge pin PR #347, accepted Tower source `8d96c705`).

Find the digest from the latest successful `base-refresh` run (`publish-system`
job summary) or with `skopeo inspect docker://ghcr.io/bearyjd/bazzite-tower:snitchwatch-system`.
Verify the signature with cosign, then switch by that exact digest with the
signature policy enforced (the digest binds the content to what was verified):

```
cosign verify --key /etc/pki/containers/bazzite-tower-cosign.pub \
  ghcr.io/bearyjd/bazzite-tower@<digest> >/dev/null && echo SIGNATURE OK
sudo bootc switch --enforce-container-sigpolicy ghcr.io/bearyjd/bazzite-tower@<digest>
sudo reboot
```

A plain `sudo bootc upgrade` on the tracked `:snitchwatch-system` tag pulls the
same image. The switch may already be staged (pending deployment) by the time a
session starts; check `sudo bootc status` (needs root) before asking the owner to
repeat it. Then only the reboot is left.

Checks after boot: `sudo bootc status --booted` shows the digest (it needs root);
`sudo scripts/tower-diagnostic.sh` shows no new regressions against the health
checks in `docs/RUNBOOK.md` (SOF `FW error 9` count 0, MCE/i915/SMART no worse
than before the switch); `systemctl status opensnitch.service snitchwatch-system-bridge.service`
active (the unit is `opensnitch`, not `opensnitchd`); the GUI features in the
release work (tree, rule button, `app:`/`country:` filters, side panel, map);
web, DNS and Tailscale work.
Failure: `sudo bootc rollback && sudo reboot`, then report what broke.

## Firewall defaults and owner checks

The original r15 system release used `DefaultAction deny`; r15.1 and subsequent
system products retain OpenSnitch's `DefaultAction allow` with
`ProcMonitorMethod ebpf` and the pinned `Ebpf.ModulesPath` from the eBPF-enable
release onward. The `none` profile omits OpenSnitch and retains Bazzite's firewalld. Deny
enforcement requires explicit operator opt-in. The system profile uses a root-only
`unix:opensnitchd.sock`. Owner steps when deploying an image (not a gate before a policy repin):

- Before the reboot: `sudo ostree admin config-diff | grep opensnitchd` (copy the
  `/usr/etc` version over only after reviewing local changes), and retain a console
  during any explicit deny-policy experiment.
- `sudo usermod -aG snitchwatch-ui <user>` so the GUI can reach the socket.
- After boot: `ss -xl` shows the socket root-owned `0600`, nothing listens on
  `127.0.0.1:50051`, the daemon log is clean, and OS updates still work (the always-on
  `000-snitchwatch-tower-os-update` and `-resolved-dns` rules).
- Enable the recommended rules in the GUI (e.g. chrony NTP). Tower-shipped rules use
  the reserved `000-snitchwatch-` prefix, so the bridge treats them as read-only;
  RUNBOOK has the restore command.

Cut rule: at a cut, re-pin to the Snitchwatch `main` head (also `git grep
000-snitchwatch-tower <sha>` for a name collision), review, merge, then repin the
policy. Packaging, daemon-config, unit or socket changes after the cut go to the
next round.

## Lessons from r14 (historical)

- Fixed-name publication refuses replacement: give the GUI candidate per-round names.
- `actions/attest-build-provenance` puts certificate provenance on the image, so
  `cosign verify-attestation --key` must use `--new-bundle-format` (fixed in #113);
  plain `cosign verify --key` is unaffected.
- A boot test skipped by path filters can be covered by an earlier head with the same
  image inputs; say so in the evidence.
- Set repository variables before pushing a trigger ref, every time.
- Host service UIDs differ from upstream assumptions (`systemd-resolved` 990, chrony
  994, avahi 70). A rule that pins a numeric UID can silently never match and fail
  closed; resolve the UID from the account name at run time. Treat a known
  non-matching DNS opt-in as a recorded issue, not a regression, unless the round
  was meant to fix it.
