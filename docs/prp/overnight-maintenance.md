# Overnight maintenance workflow

**Status:** run on 2026-12-21 and 2026-12-22. Written as a proposal. Base: `origin/main` `5034ffb`.

## Goal

One unattended run that leaves reviewed local branches and one morning report.
It improves verification and docs. It does not change the image.

## Why the scope excludes image changes

`podman build` is denied in unattended sessions, and `just build` calls it. A
`build_files/` or `system_files/` edit could not be verified, so none is made.

## Lanes

| Lane | Work | Output | Agents |
|---|---|---|---|
| 0. Preflight | On a clean worktree: the `build.yml` offline test list, `just lint`, `just check`, `just test-ci` | Baseline of existing failures, before launch | main session |
| A. Unrun tests | Wire tests no workflow runs | Branch | implement + review |
| B. Docs drift | Fix statements the tree contradicts | Branch | implement + review |
| C. Base audit (roadmap item 12) | Compare `build.d/` and `system_files/` with the base image | Report only, no removals | audit + review |
| D. Test strength | Break guarded code in a scratch copy and see whether its test fails | Report, plus a branch of test-only fixes | implement + review |
| E. Open items | Evidence on #345, #346, #310 | Notes and draft comments, nothing posted | main session |

Eight agents, lanes A to D. Sonnet at medium or high effort; no opus. The main
session runs preflight and lane E and writes the morning report.

### A. Tests that no workflow runs

Found by searching `.github/`, `Justfile` and wrapper scripts:

- `tests/test-base-diff.sh` and `tests/test-base-watch-state.sh`: only in `just test-ci`, which no workflow calls.
- `tests/test-i915-drm-debug-capture.sh`: no caller.
- `tests/test-cloison-isolation.sh` and `-mutations.sh`: only the second calls the first; nothing calls the second.

Add the ones that pass offline to `build.yml`'s source-contract step, and update
the list in `tests/test-ci-speed.py`. Leave `base-refresh.yml` alone: its list
runs against the policy's accepted `sourceCommit`. A test that fails in preflight
is reported, not wired.

### B. Docs drift

- Roadmap closing section still describes the base-bump workflow, which is gone.
- Roadmap item 10 cites a base-bump fixture directory, also gone. It is historical text: annotate it.
- `docs/downstream-change-tracking.md`: the "Caught by CI today?" table and weekly-cron text should be checked against `build.yml` and `boot-check.sh`.
- Roadmap item 12 counts 19 `build.d` scripts; there are 20.

`docs/**` changes start no image build, so the reviewer checks each claim against
code. The roadmap is in `.agent_native/`, so a PR that touches it does build.

### C. Base audit

Acceptance criteria are those in roadmap item 12: name each base by digest, one
row per script and file group, with command, result and verdict for `system` and
`none`. A present package alone does not make code redundant. Reference bases:
the `Containerfile` pin and the latest accepted refresh base. Without pull
permission, base-dependent rows say "unverified" and the lane stops there.

### D. Test strength

Start with the guards whose failure reaches the laptop: signature policy, deny
guard, repin and base-refresh refusals, polkit rules. Each result records the
mutation and whether the test failed. Fixes add assertions; none is weakened.

Work in a dedicated worktree under `_worktrees/`. Save each mutation as a patch,
apply it with `git apply`, revert it with `git apply -R`, and confirm `git diff`
is empty before the next one. Leave `tests/smoke.sh` and `tests/boot-check.sh`
unedited: changes to them cannot be verified without a built image.

### E. Open items

- #345: green CI skipped the disk-image job, so the new builder digest is untested. It needs an owner-authorized `build-disk.yml` run.
- #346: edits `base-refresh.yml` and `build-iso.yml`, which its PR checks did not run. Merging changes the daily publisher's runner.
- #310: names kernel 7.3.6; the published image has 7.3.9. Check whether it is stale.

## Rules for every agent

- Own worktree under `_worktrees/`, own branch. Leave the owner checkout and its untracked files alone. The one exception is writing results to `.claude/overnight/` there.
- Local conventional commits, no attribution lines. No push, PR, merge, dispatch or issue comment.
- No `sudo`, `podman build`, `rm -rf`, hardware tuning, base pin, policy or repin, `:latest` cutover, or Docker-forwarding change.
- A denied or blocked step is recorded and skipped. No agent waits for an answer.
- Each changed branch gets a fresh reviewer; security-sensitive ones also get `codex-review`. After the workflow returns, the main session fixes CRITICAL and HIGH findings and re-runs that lane's tests.
- Each lane writes its result under `.claude/overnight/` in the owner checkout as it finishes, so a stopped run keeps its work.

## Shape

Preflight, then lanes A to D through one `pipeline()` with a work stage and a
review stage. A stopped run resumes with
`resumeFromRunId` in the same session only.

## Before starting

- Stay on AC power, lid open, session open.
- Hold off sleep with this as a background task, and confirm it in `systemd-inhibit --list`:
  `distrobox-host-exec systemd-inhibit --what=idle:sleep --mode=block --why="overnight run" sleep 10h`
- Lane C pulls two base images. They stay on disk, since `podman rmi` is denied.
- Do not reboot mid-run: it ends the session and boots the staged image.

## Morning report

`.claude/overnight/REPORT.md`: per lane, branch, commands run with results,
reviewer verdict, and the decisions waiting on the owner.
