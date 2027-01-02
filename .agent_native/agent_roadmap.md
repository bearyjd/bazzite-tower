# Agent-Native Roadmap — bazzite-tower

Audit date: 2026-07-07; open items reviewed 2026-12-21. This repo has CODEMAPS,
a RUNBOOK, a CONTRIBUTING guide, a documented CI failure model
(`docs/downstream-change-tracking.md`), an offline smoke gate (`tests/smoke.sh`)
and a runtime boot test (`tests/boot-check.sh`). This file tracks what is left.
[`ROADMAP.md`](../ROADMAP.md) is the short public list of the same open items.

Open items come first, ordered by priority. Item numbers are stable and are cited
elsewhere in the repo, so they are not in order. Append new work with the next
free number and move finished items to the history section.

Two lessons from the completed items still apply:

- **Specs in this file went stale faster than the code.** Items 4 and 5 both
  described a repo that no longer existed by the time they ran (item 4 said 265
  lines / 7 concerns against an actual 380 / 18; item 5 prescribed a `hadolint`
  invocation that hangs). Two codemaps carried two further wrong line counts.
  **Re-measure before implementing an entry here; do not trust its numbers.**
- **Prefer filenames to line numbers in docs.** The line ranges in
  `docs/downstream-change-tracking.md` were already drifting before item 4
  touched anything. They are now `build.d/` filenames, which cannot.

| Priority | Item | State |
|---|---|---|
| 1 | 13 Accept the current system image on the laptop | open |
| 2 | 14 Decide pull request #346 (#345 merged) | open |
| 3 | 10 Publish the `none` profile to `:latest` | open (source merged) |
| 4 | 15 Test on the laptop before the followed tag moves | candidate |
| 5 | 16 Compress the published layers | candidate |
| 6 | 17 Backup and restore drill | candidate |
| 7 | 12 Follow up the base audit | open (audit done) |
| 8 | 18 Suspend and discrete-GPU checklist | candidate |
| 9 | 19 Lint the workflows with zizmor and actionlint | candidate |
| - | 20 Docker-forwarding trigger cleanup | on hold |

"Candidate" means proposed and not yet accepted by the owner.

---

# Open items

## 13. Accept the current system image on the laptop — OPEN

**Evidence:**

- `CHANGELOG.md` records the December 21 publication with "Laptop runtime
  acceptance is pending".
- The last recorded laptop check (2026-12-18) was on the r17.2 image. It did not
  exercise the graphical prompt and decision round trip or suspend/resume.
- `docs/HARDWARE.md` lists longer or lid suspend, and Wi-Fi, Bluetooth, audio and
  GPU behaviour after wake, as not verified.
- The diagnostic packages have not been exercised on the laptop.

**Done when:** after a reboot into the current published image, `CHANGELOG.md` and
`docs/HARDWARE.md` record the results of:

- `sudo ujust tower-health` and `ujust tower-tpm-unlock status`, plus whether the
  volumes unlocked without a passphrase;
- `sudo /usr/libexec/bazzite-tower-snitchwatch-readiness`;
- one Snitchwatch prompt and decision round trip in the graphical client;
- one suspend and resume cycle;
- the [system daemon evidence checks](../docs/RUNBOOK.md#system-daemon-evidence-checks),
  run where the owner decides.

**Needed from the owner:** the reboot and every command on the laptop (agents do
not reboot the host or use sudo). The RUNBOOK puts the daemon evidence checks on a
disposable VM; say whether a laptop run is also wanted.

---

## 14. Decide pull request #346 — OPEN

**2026-12-23:** #345 merged after `build-disk.yml` run 51388238544 passed. Only
#346 is left.

**Evidence** (read 2026-12-21; both mergeable):

- [#345](https://github.com/bearyjd/bazzite-tower/pull/345) moves the
  `bootc-image-builder` digest. Its checks passed, but the disk-image job is
  skipped on pull requests, so the new builder has not run. A third-party report,
  not verified here, says newer image builders reject the
  `customizations.filesystem` block that `disk_config/disk.toml` uses.
- [#346](https://github.com/bearyjd/bazzite-tower/pull/346) moves workflow runners
  from Ubuntu 24.04 to 26.04. The pull-request checks do not exercise
  `base-refresh.yml`, which publishes the daily image, or `build-iso.yml`.
  `build-disk.yml` picks its runner with an expression that the change leaves on
  24.04.

**Done when:** each is merged or closed. For #345, a `build-disk.yml` run on the
branch passes first, or the owner accepts it untested. For #346, the first
scheduled refresh after the merge is checked, or the publisher's runner change is
split into its own pull request.

**Needed from the owner:** authorization for the `build-disk.yml` dispatch and the
two merge decisions.

---

## 10. Retire the legacy profile: publish `none` to `:latest` — OPEN (source merged)

PRs [#305](https://github.com/bearyjd/bazzite-tower/pull/305) and
[#309](https://github.com/bearyjd/bazzite-tower/pull/309) removed the retired CI
lanes and inert legacy source. PRs
[#311](https://github.com/bearyjd/bazzite-tower/pull/311) through
[#314](https://github.com/bearyjd/bazzite-tower/pull/314) added and verified the
`none` profile, wired the owner-dispatched `:latest` publication, and removed
the remaining legacy build support. Both current profiles retain firewalld.
`:stable` stays frozen and `:latest-kernel` is retired. No successful
`publish-none` run was recorded at this checkpoint. The owner must dispatch the
cutover with `publish_latest=true` and verify the result before reviewing
removal of the transition baseline.

**Evidence** (2026-12-21): the `publish-none` jobs were skipped in the dispatched
runs that were checked, and `:latest` and `:stable` still resolve to the same
frozen legacy image (base `45.20261125`). That image gets no updates.

**Done when:**

1. A `base-refresh.yml` run dispatched by the repository owner with
   `publish_latest=true` reports `REFRESH_PASS profile=none`.
2. `:latest` resolves to the reported digest and its signature and attestations
   verify; `:stable` has not moved.
3. A reviewed follow-up removes the transition baseline (`bootstrap.none`) from
   the policy and the code that reads it.

**Needed from the owner:** the dispatch; whether any machine follows `:latest`;
and whether `:latest` should later refresh on a schedule.

---

## 15. Test on the laptop before the followed tag moves — CANDIDATE

**Evidence:**

- `base-refresh.yml` runs daily and moves `:snitchwatch-system` after container
  gates (build, smoke, boot check). No step runs on the target hardware, and a
  repin does not require laptop testing (owner decision 2026-11-27,
  `docs/release-playbook.md`).
- No workflow moves a tag back.
- `docs/RUNBOOK.md` describes rollback and pinning a known-good deployment, and
  records that greenboot's boot counter is unverified on the installed GRUB.

**Done when:** a reviewed design states how a new image is tried before the laptop
depends on it (for example a candidate tag promoted after a check, or a documented
hold on a pinned known-good deployment), and one rollback has been rehearsed on the
laptop and recorded.

**Needed from the owner:** hold or candidate channel, and the rehearsal.

---

## 16. Compress the published layers — CANDIDATE

**Evidence** (registry manifests, 2026-12-21): the published
`:snitchwatch-system` image had 257 uncompressed layers, 13.88 GB. Upstream
`bazzite-nvidia-open:stable` had 256 zstd layers, 4.91 GB. The likely cause, not
reproduced, is that `ci/base-refresh.py` hands the built image to the publish job
through an `oci-archive` copy with `--preserve-digests`.

**Done when:** published layers are compressed; a layer whose content did not
change keeps the same compressed digest across two runs; signature and attestation
checks still pass; and `bootc upgrade` to such an image works on the laptop.

**Needed from the owner:** the merge (it changes the publisher from the next run)
and the laptop upgrade.

---

## 17. Backup and restore drill — CANDIDATE

**Evidence:** the image ships `restic` and `rclone`, and `docs/RUNBOOK.md` has no
backup or restore procedure.

**Done when:** the RUNBOOK has a recipe for an off-device restic repository, and a
restore into an empty directory has been run, compared with the source and
recorded.

**Needed from the owner:** the backup target, the repository password (never in
this repo) and running the drill.

---

## 12. Compare local build code and files with what the base provides — AUDIT DONE, FOLLOW-UPS OPEN

**Audit result** (2026-12-21, reviewed; the full report is a local, untracked
file). Reference bases: the `Containerfile` pin (`45.20261104`) and the base of
that day's refresh (`45.20261221`). All 20 `build.d/` scripts and all 71 tracked
`system_files/` paths were assessed. Nothing was changed.

- The possible reduction is small: no build script or shared `system_files/` group
  can be dropped as a whole, apart from
  `usr/lib/bootc/install/50-signature-policy.toml`, which is kept as a guard even
  though the base has the same setting.
- `ujust enable-ssh` duplicates the base's `ujust ssh enable`. Removing it loses
  the local recipe's `set -e` and its real status output.
- Comments in `30-docker-ce.sh`, `70-guards-monitoring.sh` and
  `90-power-thermal.sh` that the bases contradicted are corrected. The
  `80-ras-microcode.sh` comment already says the install is a no-op when the base
  is current, so it is unchanged.
- Unchecked on the laptop: whether `tuned` overrides the balanced EPP and
  platform profile (`tuned-adm active` and the two `/sys` values).
- By configuration the base excludes all of `$HOME` from file indexing, so the
  local `baloofilerc` exclude filters likely do nothing. The indexer was not run.
- In the built image the base's `ujust cockpit` recipe does not behave as written,
  because the installed `cockpit.service` is static.
- Unverified on hardware: whether the SOF back-off WirePlumber rule still matches
  any node, and whether `ujust enable-waydroid` starts too early.

**Decided:** keep `ujust enable-ssh`. The status reporting fix was offered
upstream as ublue-os/bazzite#6713.

**Done when:** each remaining point is checked, fixed or declined. Hardware tuning
is not removed without the evidence `CLAUDE.md` requires. Any removal keeps the
intent of `tests/smoke.sh` and `tests/boot-check.sh` and passes a build and
`just smoke` for the affected profiles.

**Needed from the owner:** the laptop readings for the hardware points.

---

## 18. Suspend and discrete-GPU checklist — CANDIDATE

**Evidence:** `docs/HARDWARE.md` marks longer or lid suspend and post-wake device
behaviour as not verified. `scripts/tower-diagnostic.sh` looks at display resume;
it does not record the discrete GPU's power state.

**Done when:** a checklist, or a diagnostic section with its output documented,
records resume time, post-wake devices and discrete GPU power state, and has been
run once on the laptop.

**Needed from the owner:** running it on the laptop.

---

## 19. Lint the workflows with zizmor and actionlint — ADVISORY

**Evidence:** `lint.yml` runs actionlint and zizmor at checksum-pinned versions
beside shellcheck and hadolint, advisory. Findings from the first run were triaged
on 2026-12-23.

**Done when:** `lint.yml` runs both tools at pinned versions, advisory at first,
and their findings are triaged. Report security findings privately, not in this
file.

**Needed from the owner:** the merge.

---

## 20. Docker-forwarding trigger cleanup — ON HOLD (carried from item 9)

No commit on `main` dated 2026-11-27 or later touches these triggers. The cleanup
waits on **journal evidence from a Docker-enabled host** showing which triggers
actually act. No tracked file records the exact change intended, so **confirm it with
the owner before editing.** Docker stays.

- Current callers of `docker-libvirt-forwarding`, read from the code: the
  `docker.service` drop-in `libvirt-forwarding.conf`; the `.service` unit (which runs
  the helper twice), activated by the `.path` and `.timer` units; and the
  NetworkManager dispatcher `90-docker-libvirt-forwarding`.
- The drop-in and dispatcher call the helper directly, skipping the service's
  `virtnetworkd` condition. Since the helper calls `virsh`, they may wake
  `virtnetworkd` (inferred from code, not observed).
- Possibly related, also unconfirmed: `docs/RUNBOOK.md` describes a leftover
  `/etc/libvirt/hooks/network` or `network.disabled` hook from the earlier trigger
  that can survive the `/etc` merge.
- `tests/test-docker-libvirt-forwarding-hooks.sh` and `tests/smoke.sh` assert these
  hooks, and `tests/boot-check.sh` soft-checks the path and timer. Changing intent
  means updating assertions explicitly, never silently dropping them.
- Done when that journal evidence is recorded and the intended change is written
  down and either implemented, with updated assertions and the `docs/RUNBOOK.md`
  manual check run on hardware, or declined.

**Needed from the owner:** journal output from a Docker-enabled host, and
confirmation of the intended change.

---

# History

Closed items, kept as written at the time.

---

## 1. Reconcile the dangling `i915-resume-fix-check.timer` reference — DONE (2026-07-07), later superseded by item 8

`Containerfile` cited a host watcher timer that did not exist. Implemented it as
`i915-resume-fix-check.{service,timer}` + a libexec helper, enabled in
`build.sh`, with `tests/smoke.sh` assertions. Item 8 removed all of it
(2026-10-10), so the files named here are gone. Lesson that still applies: do not
leave a comment that claims a safety net exists unless the repo can show it.

---

## 2. Write a bug-report triage protocol into `CLAUDE.md` — DONE (shipped earlier; verified 2026-08-06)

`CLAUDE.md` already has "Triaging a bug report" (build/CI-reproducible vs
hardware-log-dependent) and "Hardware-specific tuning" (no hardware value changes
without evidence or an explicit instruction). It points at the RUNBOOK
health-check table and `scripts/tower-diagnostic.sh` rather than copying them, on
purpose: a second copy would drift. `docs/research/i915-bug-report/` is the
write-up template.

---

## 3. Give `ci/base-diff.py` a fixture-based unit test — DONE (2026-07-07)

Added `tests/test-base-diff.sh` with fixture manifest pairs under
`tests/fixtures/base-diff/` (7 scenarios, 12 assertions), run by `just test-ci`.
Plain bash was chosen over pytest because the repo has no Python dependency
manifest. The recipe is in the `AUTO-GENERATED:commands` block of
`docs/CONTRIBUTING.md` and the README.

---

## 4. Split `build_files/build.sh` into per-concern scripts — DONE (2026-08-07)

`build.sh` is now a thin runner that `bash`-executes `build_files/build.d/*.sh` in
filename order (12 scripts at the time; the set has grown since). Plan:
`.claude/PRPs/plans/build-sh-split.plan.md` (since deleted). The extraction was proven lossless
(concatenated bodies matched the old file byte for byte), and contiguous ranges
were used because order is load-bearing (`40-sysusers-fixup.sh` after
`30-docker-ce.sh`, before `60-libvirt-services.sh`). Docs now cite `build.d/`
filenames, not line ranges. Lesson: the spec here was stale (265 lines / 7
concerns vs an actual 380 / 18); re-measure before implementing.

---

## 5. Add a fast, buildless Containerfile lint — DONE (2026-08-07)

Shipped as `just lint-containerfile`: hadolint 2.14.0 from a digest-pinned
container, run in seconds, not a CI gate. The `Containerfile` is copied to a temp
dir and linted by path. hadolint's stdin form (`podman run -i ... < Containerfile`)
hangs and looks like it printed output, which gives a false pass, so do not use it.
Verified both ways: clean input exits 0, known-bad input exits 1. Also: a long
comment directly above a `just` recipe becomes its `--list` doc string, so keep a
blank line between the rationale and a one-line summary.

---

## 6. Reconcile `just format` with the repo's actual style — RESOLVED (2026-08-06)

Do not reformat the tree. Indentation is pinned to 4 spaces in `.editorconfig`;
that is the only place shfmt tuning works, because any printer flag on the command
line disables `.editorconfig` lookup. Of ~807 residual shfmt diff lines, 615 (76%)
are `tests/*.sh`, where one-line helpers (`bad()`, `hard()`, `soft()`, `skip()`)
are deliberate; the other 192 are undecided opinions. `build_files/build.sh`'s
column-0 `if` body was a real defect and was indented directly. `just format` is
not a required gate. See `docs/CONTRIBUTING.md` "Code style".

---

## 7. Run the downstream OpenSnitch patch's tests somewhere automatic — DONE (2026-10-07)

`just test-snitchwatch-daemon-patch` (`tests/test-snitchwatch-daemon-patch.sh`)
applies the runtime patch and the separately pinned test patch to upstream
`a1353848`, then runs the Go (`-race`, then plain) and C harness tests, offline in a
`--network=none` container. CI runs it as
`.github/workflows/snitchwatch-daemon-patch.yml` on path-filtered PRs; it is not a
required check. Three known upstream `ui` race tests are skipped by name in the
`-race` pass only. Reintroducing the r2 `nfq_handle_packet` bug makes the gate
exit 1; a drifted Go toolchain exits 3 as `TOOLCHAIN DRIFT`. Background:
`docs/research/snitchwatch-system-bridge.md`.

---

## 8. Retire the i915 resume-regression watcher (item 1) — DONE (2026-10-10)

Removed `i915-resume-fix-check.{service,timer}`, its helper,
`build.d/85-i915-watcher.sh`, the smoke assertions, the `bazzite-tower-health` line
and the codemap rows. Its premise ended when the kernel moved to 7.2, which carries
the fix (`bc7ba80`, 2026-08-28; `docs/research/i915-bug-report/UPSTREAM-FIX-STATUS-2026-08-28.md`),
and it never ran: `OnBootSec=5min` had elapsed before the timer started, so
`OnUnitActiveSec=1d` never began. If resume trouble is suspected on 7.2:
`journalctl -k -b | grep -iE 'flip_done|dpll'`; `bootc rollback` is the mitigation.
**Lesson:** an "is it enabled" assertion cannot catch a timer that never fires.

---

## 9. Simplify the image codebase while preserving ThinkPad capabilities — CLOSED (2026-11-28)

**Status:** closed on 2026-11-28. Items 10–12 carried the remaining work, and
the then-pending policy repin is resolved (below). The ranked proposal (five read-only analyses plus a capability
inventory) was delivered on 2026-11-27 and executed in reviewed waves: safety-net
tests first, then low-risk cuts, each as its own branch/PR with an independent
review. Hardware-fact tuning is untouched. The proposal's full text is the local,
untracked `.omc/results/item9-proposal-2026-11-27.md`.

**Done** (all merged 2026-11-28 UTC per `gh pr view`):

| PRs | Change |
|---|---|
| #246 | karg value assertions in `tests/smoke.sh` |
| #247 | orphaned hermetic tests wired into `build.yml` |
| #248 | broken raw/ISO bootc-image-builder recipes dropped |
| #249 | finished roadmap items collapsed |
| #250 | dead PR 107 immutable-r13 verification path removed |
| #251 | r13 candidate and release pipeline retired |
| #252 | Cloison scaffold copy removed |
| #253 | stale docs deleted |
| #254 | Docker repo trimmed to `docker-ce-stable` |
| #255 | Portmaster spike removed |
| #257 | policy `sourceCommit` repin |
| #258 | follow-ups |
| #259 | `/proc/PID/stat` parsing fix in `snitchwatch-system-stage.py` and an offline test tying the legacy daemon version in `tests/smoke.sh` to the RPM pin |
| #260 | shared `build.yml` steps defined once with YAML anchors |
| #261 | NVIDIA driver and greenboot checks in the smoke gate |

**Deliberately not done:**

- Deduplicating the helpers and single-sourcing the legacy RPM pin: investigated in
  #259 and left as they are.
- Hardware-fact tuning: not touched.
- Removing Docker: it stays.
- A local composite action for workflow boilerplate: #260 used YAML anchors inside
  `build.yml` instead (`docs/CODEMAPS/ci-cd.md`, "Anchors, not a local composite
  action").
- At closure, retiring the legacy profile and splitting the daemon patch still
  needed implementation. See items 10 and 11 for their current status.

**Left unfinished, carried forward:**

- The comparison of local code with what the pinned base provides: item 12.
- The Docker-forwarding trigger cleanup, not started: the note under item 12.
  (Since 2026-12-21 it is item 20.)
- **Policy repin (resolved).** At closure, `f400b40f` omitted the #259 scanner
  stage fix, #260 stage tests and #261 NVIDIA driver and greenboot assertions.
  [PR #269](https://github.com/bearyjd/bazzite-tower/pull/269) selected
  `a132fd8e`, which contains those changes. The
  [November 30 refresh](https://github.com/bearyjd/bazzite-tower/actions/runs/46505002033)
  passed both publisher jobs.

- **Scope (original spec):** inventory the image's capabilities and ThinkPad P1
  customizations (graphics, suspend/resume, hardware tuning, Snitchwatch, update and
  rollback) and trace each to its build steps, files and checks; look for duplicate
  logic, obsolete compatibility paths and local code upstream Bazzite/Fedora now
  covers (verify against the pinned base, both image profiles); deliver a ranked
  proposal with estimated reduction, affected capabilities, regression risks and a
  verification plan (offline / built image / ThinkPad), and bring it back for review
  before editing implementation code.
- **Owner decisions, 2026-11-27:** the Portmaster spike is abandoned; the r13
  candidate/release pipeline is retired; Docker stays (used sometimes); the ISO path
  is verified (on record: the live ISO booted to the KDE desktop under enforcing
  Secure Boot on 2026-06-04, PR #15; installing to disk is not recorded as
  verified); stale docs are deleted, not archived.

---

## 11. Split the daemon patch into runtime and test-only patches — PUBLISHED

[#317](https://github.com/bearyjd/bazzite-tower/pull/317) merged the split. The
production patch covered 31 files and the test patch 32 at merge (32 and 34 as
of 2026-12-21). The PR passed
the OpenSnitch Go/C race gate and image verification, including boot. The
reviewed policy accepted the split runtime patch, and the signed system image
was published in the [December 7 refresh](https://github.com/bearyjd/bazzite-tower/actions/runs/47762732285).

### Original item 11 plan and source verification (historical)

**Source split verification:** The shipped patch has 31 runtime files and the
test-only patch under `tests/` has 32 Go/C test files. Applying both to the
pinned upstream commit `a1353848` reproduces the original patch's Git tree
`fdd48a34400122d2b611694f661bf28c414f8da4`, with all 63 post-apply file hashes
preserved. The Go/C gate, installed binary comparison and later policy repin
remain to be verified.

**Problem:** `build_files/firewall/snitchwatch-system-daemon-shutdown.patch` previously mixed
runtime and test code. Shipping the hash-pinned combined file made a
test-only edit cost a daemon pin and policy repin. **Do not simply strip the
tests:** that undoes item 7, whose reason is a stall that shipped in a reviewed patch
and was caught only by a VM cold-boot gate.

**Evidence** (measured on 2026-11-28; size counts remeasured on 2026-12-01):

- 9,088 lines, 63 files, 41 of them new. Runtime (non-test Go and `queue.h`): 31
  files, 3,784 lines. Go tests: 29 files, 5,151 lines. C harness
  (`netfilter/testdata/*.c`): 3 files, 153 lines. A split would shrink the shipped
  patch by about 58%.
- It covers more than shutdown repair (for example `policy_journal.go`,
  `requeue.go`, `operator_lists_confined.go`, `notification_policy.go`).
- The `netfilter_test.go` hunk changes an upstream test file: it sets `verdictOnce`
  in `TestSetRequeueVerdict` and `TestSetVerdictWithPacket`, which the gate does not
  skip. It belongs in the test patch; that they fail without it is inferred.
- The pins name upstream `a1353848` (item 7's `b404c4c` is history). That was
  upstream `master` HEAD on 2026-11-28 (`gh api`). Whether upstream tests overlap the
  modified runtime behaviour is unverified.
- Consumers: `snitchwatch-system-daemon-build.sh` applies the patch and runs no
  tests. `-daemon-stage.py` checks its hash, requires the changed files to equal
  `patchedFiles` plus generated files, and ships the patch and provenance.
  `-daemon-verify.py` pins the pins file (`EXPECTED_PINS_SHA256`).
  `bazzite-tower-snitchwatch-common.py` readiness hashes the shipped patch.
  `tests/test-snitchwatch-daemon-patch.sh` derives its gofmt and netfilter test lists
  from `patchedFiles`; its workflow is path-filtered and not required.
  `tests/test-snitchwatch-image-build-daemon.py` asserts the hash and 63 files.
  `ci/base-refresh.py` compares the accepted source's patch hash with the policy's
  `daemonPatchSha256`.

**Repin order (owner chose this on 2026-12-01):** a PR may change the daemon patch
and pins while the policy stays put, then one policy repin moves `sourceCommit`,
`sourceTree`, `sourceCreated` and `daemonPatchSha256` together. Before that choice,
`tests/test-base-refresh.py` copied the working tree's daemon pins into its
accepted-source fixture, so a patch-only change failed with `accepted daemon
source/patch differs from policy` (reproduced 2026-11-28). The fixture now takes the
daemon source and patch hash from the policy, as it already did for the bridge pins,
and a test covers the refusal for each of the three fields. `ci/repin-snitchwatch.py
policy` sets `daemonPatchSha256` and refuses a `daemonSource` mismatch, a daemon
verifier that does not hash those pins, a malformed patch hash or one the patch
file does not hash to, or a commit outside the first-parent history of
`origin/main`. `tests/test-base-refresh.py` compares the policy's daemon fields with
the pins at `sourceCommit`, so a hand-edited mismatch there fails that test;
`nativeSource` and trust-file differences are refused by `base-refresh`.
`docs/RUNBOOK.md` describes the order; it has not yet been exercised in production.

**A split is not a no-op**, even if the binary is identical: the shipped patch,
manifest and provenance change, so there is a new image digest and readiness hashes
new values. **Unverified:** whether the built binary is byte-identical.

**Acceptance criteria:**

1. A written, reviewed repin order that keeps every PR green and states any refresh
   refusal window (see "Repin order" above).
2. The split is produced by a tool or script, with no hand-edited hunks. Applying the
   runtime then the test patch to the pinned commit gives the same `git write-tree`
   as the combined patch. Keep the `snitchwatch-system-daemon-` name prefix, or
   update the workflow path filter.
3. Runtime pins: new `patchSha256`; `patchedFiles` goes from 63 to 31 with those 31
   hashes unchanged; `EXPECTED_PINS_SHA256` in `-daemon-verify.py` is edited by hand
   (`ci/repin-snitchwatch.py` updates only the bridge verifier); the test's count
   becomes 31; `daemonPatchSha256` moves only in the later policy repin
   (`ci/repin-snitchwatch.py policy`).
4. Test patch pins live in a separate file, not in the shipped daemon pins, so a
   test-only edit needs no daemon pin or policy repin. The gate
   copies both new files (`FACTORY_FILES`), applies the test patch after both
   `check-source --patched` calls, checks its file hashes, and builds its lists from
   both file sets. It reports the same netfilter PASS count as before, and
   reintroducing the item 7 `nfq_handle_packet` bug still exits 1. PR #205, still
   open on 2026-11-28, edits the same script to require a PASS line from each upstream
   `ui` config test: take the baseline from the `main` the work starts on, and if #205
   has merged by then, keep that check.
5. The system-profile CI build passes its double-build `cmp`, and the staged
   `opensnitchd` sha256 equals the current image's.
6. `docs/RUNBOOK.md`, `docs/CODEMAPS/image-build.md`, item 7 and `AGENTS.md` are
   updated; `just lint` and `just check` pass; the next `base-refresh` after the
   repin accepts. Rollback: revert, and repin to the revert commit with the old
   `daemonPatchSha256`.

**Needed from the owner:**

- Timing. The recommendation is to bundle this with the next functional daemon patch
  change; keeping one patch until then is acceptable.
- Where the test patch lives: `build_files/firewall/` (matches the path filter) or
  `tests/` (needs a filter change). Either way `build.yml` still runs: it ignores
  neither path.

---

## 10. Original plan (2026-11-28, historical)

> Note (2026-12-21): the `tests/fixtures/base-bump/` fixture named below was
> removed with the bump automation (`865a4c8`, 2026-12-04).

**Problem:** the image has two profiles, `legacy` and `system`
(`SNITCHWATCH_BRIDGE`), and both are built, tested and published. The proposal is to
retire `legacy` in phases and to **freeze `:stable` and `:latest`, never delete
them**. Nothing here is implemented.

**Evidence** (read in the repo on 2026-11-28):

- `Containerfile` defaults to `SNITCHWATCH_BRIDGE=legacy` and `IMAGE_TAG=latest` and
  has its own `ebpf-legacy-*` and `snitchwatch-legacy` stages.
- `.github/workflows/base-refresh.yml`: `build` is one matrix job over
  `[legacy, system]`, and `validate-system` needs it. **Publishing the system image
  is therefore not independent of legacy:** a failing legacy leg already blocks
  `:snitchwatch-system`. `publish-legacy` moves `stable` and `latest`.
- `.github/workflows/build.yml`: the PR legs `safe-pin` (pinned base) and
  `latest-kernel` (upstream `:stable`) build the legacy profile; only
  `snitchwatch-system` builds the system profile, on the pin. The `release` job
  publishes only the `latest-kernel*` tags, also legacy, and `notify` tracks only
  that leg.
- Branch protection on `main` (`gh api`, 2026-11-28) requires exactly
  `Verify image (safe-pin)` and `Verify image (latest-kernel)`.
  `Verify image (snitchwatch-system)` is already emitted and gates on the whole
  verify matrix, but is not required.
- `ci/base-refresh.py` `policy()` requires the policy's `profiles` and `bootstrap`
  to equal literal two-profile values. `--profile` accepts both. `bootstrap.legacy`
  serves the missing-tag recovery in `baseline()` and `bootstrap_failure()`, which
  expects both publish jobs.
- `build-iso.yml`, `build-disk.yml`, `installer/Containerfile`,
  `installer/src/build.sh`, the `Justfile` `default_tag` and the README install and
  go-back instructions all use `latest`. The README offers it to any bootc-based
  system.

**Source inventory** for the removal phase:

- Build: the `Containerfile` stages and defaults, `build.d/95-firewall.sh`, and under
  `build_files/firewall/`: `snitchwatch-system-mode.sh`, the two
  `snitchwatch-system-ebpf-legacy-*.sh` scripts, `snitchwatch-system-legacy-marker`,
  the legacy parts of `snitchwatch-system-ebpf.py`, `-ebpf-pins.json`,
  `-ebpf-prep.sh` and `-ebpf-build.sh`, and every `:-legacy` default (including
  `snitchwatch-system-assemble.sh`).
- Image: the legacy arms of `bazzite-tower-opensnitch-ebpf-check` and
  `bazzite-tower-opensnitch-readiness`.
- Tests: `tests/smoke.sh` (profile branch and MOTD tag mapping), the `legacy)` arm in
  `tests/boot-check.sh`, `test-snitchwatch-ebpf-legacy.py`,
  `test-snitchwatch-ebpf.py`, `test-opensnitch-ebpf-runtime.py`, the readiness
  tests, `test-smoke-motd-tag.py`, `test-snitchwatch-image-stages.py` and
  `test-snitchwatch-system.py`. Confirm the list with a fresh `git grep -i legacy`.
- **Must stay** (system-side code that handles legacy state):
  `bazzite-tower-snitchwatch-migrate`, `bazzite-tower-snitchwatch-common.py`
  (`legacy_absent`, `LEGACY_REFERENCE`), the legacy-address refusal in
  `bazzite-tower-snitchwatch-deny`, and `opensnitchd-default-config.json`, which the
  system build uses as its `--legacy-config` base.
- Size: unmeasured. A 900–1,300 line guess exists, but only 480 lines are in files
  named for legacy. Count it on the PR diff.

**Constraints and risks:**

- `base-refresh` runs control code from `main` and builds the policy's accepted
  `sourceCommit`. `source()` does not check profiles, so control can drop legacy
  while the source still contains it. The reverse order fails the legacy leg, which
  blocks system publication too.
- `base-refresh`'s `build` job also runs a hard-coded test list inside the accepted
  source checkout (step `Validate accepted source safety contracts`,
  `working-directory: source`). The list comes from `main`, the files from
  `sourceCommit`, so at every `main` commit it may name only files that exist in the
  source that commit's policy accepts; a missing one fails each profile's build leg.
  It includes `tests/test-opensnitch-readiness.sh`,
  `tests/test-snitchwatch-system.sh` (runs `test-snitchwatch-system.py`) and
  `tests/test-snitchwatch-image-stages.py`, all in or behind the source inventory.
  Drop the entry for a removed file no later than the repin. Add a renamed file's new
  name only in the repin PR or later, dropping the old name no later than that PR.
  `tests/test-base-refresh.py` asserts that the list contains
  `test-snitchwatch-image-stages.py`, so change both together.
- Changing `policy()` also requires editing the frozen policy copy
  `tests/fixtures/base-bump/.github/base-refresh-policy.json`, or `just test-ci`
  fails.
- Once a PR stops emitting the `safe-pin` and `latest-kernel` contexts, they are
  never reported while still required, so that PR cannot merge normally. Before it,
  either the owner removes the old required contexts, or plans an admin-bypass
  merge, or the PR keeps emitting the old names as aliases.
- **Hosts left on a frozen `:stable` or `:latest` silently stop receiving all base
  and security updates.** Announce it, and consider an on-host notice published
  before the freeze.
- ISO, disk and installer media default to `:latest`, so media built after the
  freeze installs a channel that never updates.
- Do not delete the frozen tags: the README go-back path needs `:latest` to resolve
  and verify, and with `:stable` missing `baseline()` refuses a re-enable.

**Acceptance criteria**, one reviewed PR per step:

1. Required contexts follow one of the three routes above, and
   `Verify image (snitchwatch-system)` is required before the others are removed.
2. Control only: `base-refresh.yml` drops legacy from the matrix, the legacy
   validate and publish jobs and the legacy `case` arms; the policy drops
   `profiles.legacy` and `bootstrap.legacy` in the same PR as the matching
   `ci/base-refresh.py` changes (`policy()`, `--profile`, `baseline()`,
   `bootstrap_failure()`); `bootstrap.system` is unchanged; the base-bump fixture is
   updated; `tests/test-base-refresh.py` is moved to the system profile, which has
   extra native-manifest checks. That test also asserts the legacy workflow job names
   and reads `publish-legacy`'s steps, so name each changed assertion in the PR. Docs
   state the frozen digest, including `README.md`, `docs/RUNBOOK.md`, the affected
   codemaps, and the two places that say legacy publishes `:stable`/`:latest`:
   `docs/release-playbook.md` and the "Know which base a build uses" rule in
   `CLAUDE.md`. `just test-ci`, `just lint`, `just check` and CI pass. Merge with no
   `base-refresh` or `build.yml` writer run in flight
   (`bazzite-tower-stable-writers`).
3. The next scheduled refresh runs only system jobs and reports
   `REFRESH_PASS profile=system`; the `:stable` and `:latest` digests are identical
   before and after.
4. `build.yml` and consumers, per the owner's answers: remove or convert the legacy
   verify legs, `release` and `notify`, repoint the media and `Justfile` defaults,
   update `tests/test-build-workflow-job-names.py`.
5. After the deprecation window: remove the inventoried source, make the profile
   default `system` or require it, keep the must-stay code, weaken no system
   assertion and name each removed check. Update the offline test list in
   `AGENTS.md` (it names `test-snitchwatch-ebpf-legacy.py`) and `base-refresh`'s
   source test list as the constraint above requires. `just lint`,
   `just lint-containerfile`, a system-profile build with `just smoke`, and CI pass.
6. Repin `sourceCommit`, `sourceTree` and `sourceCreated` (and the hardcoded commit
   in `tests/test-base-refresh.py`) to a commit containing step 5, after checking
   that every file on `base-refresh`'s source test list, as the repin PR leaves it,
   exists in that commit; the next refresh publishes `:snitchwatch-system`. Claim
   nothing about the laptop without the owner's `bootc` output.

Rejected: one large PR (no deprecation window), and pointing `:stable`/`:latest` at
the system digest (moves legacy hosts without `migrate apply`, which is untested).
Fallback if no freeze is wanted: retire only `:latest-kernel`. Rollback: revert the
control PR while the frozen tags still exist; for later steps also revert the source
removal, repin through a policy PR and restore the required contexts.

**Needed from the owner:**

- Go or no-go, and the branch-protection changes (admin only).
- `bootc status` on the laptop (booted, staged and rollback images), and whether any
  other machine follows `:stable` or `:latest`. Both are unverified.
- `:latest-kernel`: retire it, or make it a system-profile channel on upstream
  `:stable`?
- ISO, disk and installer: repoint to `:snitchwatch-system` (does a fresh install
  need `migrate apply`? unverified) or pause them?
- Decided: the frozen `:latest`/`:stable` tags are never deleted and no cleanup job exists.
- Should PRs gain a system-profile leg on upstream `:stable`? `base-refresh` builds
  system on `:stable`, but PRs test it only on the pin.

---

# Standing notes

## 12. Original entry (2026-11-28, historical)

**Problem:** item 9's scope included finding local code that upstream Bazzite or
Fedora now covers, verified against the pinned base for both profiles. This file
records no such verification, so redundant build steps or files may remain.

**Evidence** (counted on 2026-11-28):

- `build_files/build.d/` has 19 scripts and `system_files/` 67 tracked files.
- Some comments make claims about the base: `95-firewall.sh`
  (`libnetfilter_queue` absent; `nftables` and `libnfnetlink` present),
  `70-guards-monitoring.sh` (most of Cockpit present, `cockpit-machines` absent) and
  `05-pin-kde-packages.sh` (keeps the base's KDE package set). **All unverified**
  against the current pin: no image was pulled for this entry.
- `.github/workflows/base-watch.yml` lists packages of upstream `:stable`, not of the
  pinned digest, and no docs/manifests baseline is present in this checkout.
- The `Containerfile` pin is not the base of published images: `base-refresh`
  resolves upstream `:stable` itself.

**Acceptance criteria:**

- The report names each reference base by digest.
- Every `build.d/` script and `system_files/` group has a row: purpose, command and
  result on that digest, verdict (keep, redundant or unverified) and affected
  profiles (`system` and `none`).
- A package being present is not enough to call code redundant: version,
  configuration and enablement must be covered too.
- Hardware-specific tuning is not removed without the evidence `CLAUDE.md` requires.
- The report is reviewed before implementation code changes. Each removal then keeps
  `tests/smoke.sh` and `tests/boot-check.sh` intent and passes a build and
  `just smoke` for the affected profiles.

**Needed from the owner:** permission to pull the base image (and later build), the
reference base (the pin, the latest accepted refresh base, or both).

---

## Items considered and deliberately not ranked above

- **Base-image digest pinning:** no longer pending. The `Containerfile` default
  `BASE_IMAGE` is pinned by digest and moved by a hand-written, reviewed PR; the
  weekly `base-bump.yml` automation was removed (`3ca543e`, 2026-12-04).
  `renovate.json` disables that package. The pin does not decide every build:
  `base-refresh.yml` and the upstream-`:stable` PR legs in `build.yml` pass their
  own `BASE_IMAGE`.
- **Splitting `docs/RUNBOOK.md`'s hardware facts into a machine-readable
  ledger:** genuinely nice-to-have (a single grep-able source for "what CPU/
  NVMe/codec is this box" instead of scattered prose), but it's information
  that's already documented, just not in the ideal shape — lower leverage
  than the five items above, which are either bugs (item 1), missing
  guardrails (item 2), missing tests (item 3), or a structural entanglement
  (item 4). Worth doing after the above.

---

## Security note (as requested)

`cosign.key` is not tracked (`git ls-files` shows only `cosign.pub`) and is listed
in `.gitignore`. On 2026-11-28 `git log --all --full-history -- cosign.key`
returned no commits. That covers local refs only (local branches and
remote-tracking refs as last fetched), not other refs or objects on GitHub, and it
searches by path, not by key content. The signing secret CI uses is the
`SIGNING_SECRET` repository secret (see `docs/RUNBOOK.md`'s rotation
instructions), not this file. **Agents must never add, force-add, or otherwise
stage `cosign.key`, and must never remove it from `.gitignore`.**
