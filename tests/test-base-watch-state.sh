#!/usr/bin/env bash
# Offline test for ci/base-watch-state.sh against a local bare repository: no network, no GitHub.
set -euo pipefail
repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
script="${repo_root}/ci/base-watch-state.sh"
fixtures="${repo_root}/tests/fixtures/base-diff"
workflow="${repo_root}/.github/workflows/base-watch.yml"
work=$(mktemp -d)
trap 'rm -rf "${work}"' EXIT

# Isolate from the caller's git setup (signing, hooks, default branch, an enclosing repo).
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
REAL_GIT=$(command -v git)
export REAL_GIT SHIM_DIR="${work}"

fail() { echo "FAIL: $*" >&2; exit 1; }

branch=base-watch-state
file=bazzite-nvidia-open-stable.txt
v1="${fixtures}/old-baseline.manifest"
v2="${fixtures}/new-bump.manifest"
v3="${fixtures}/new-added.manifest"
remote="${work}/remote.git"
old="${work}/old-manifest.txt"

mkdir "${work}/bin"
printf '#!/usr/bin/%s\n' 'env bash' > "${work}/bin/sleep" # no real retry back-off in tests

# git shim: logs every call. ${work}/fetchfail makes fetch fail. ${work}/race (holding a manifest
# path) makes another writer publish that manifest just before the next push, exactly once.
cat > "${work}/bin/git" << 'EOS'
#!/usr/bin/env bash
echo "$*" >> "${SHIM_DIR}/git.log"
if [[ "$1" == fetch && -e "${SHIM_DIR}/fetchfail" ]]; then exit 128; fi
if [[ "$1" == push && -e "${SHIM_DIR}/race" ]]; then
    content=$(< "${SHIM_DIR}/race")
    rm "${SHIM_DIR}/race"
    "${SHIM_DIR}/compete" "${content}"
fi
exec "${REAL_GIT}" "$@"
EOS

# compete <manifest>: an independent writer commits <manifest> onto the state branch of the remote.
cat > "${work}/compete" << 'EOS'
#!/usr/bin/env bash
set -euo pipefail
export GIT_AUTHOR_NAME=other GIT_AUTHOR_EMAIL=other@example.invalid
export GIT_COMMITTER_NAME=other GIT_COMMITTER_EMAIL=other@example.invalid
clone=$(mktemp -d "${SHIM_DIR}/competitor.XXXXXX")
"${REAL_GIT}" clone --quiet "file://${SHIM_DIR}/remote.git" "${clone}"
cd "${clone}"
blob=$("${REAL_GIT}" hash-object -w "$1")
tree=$(printf '100644 blob %s\tbazzite-nvidia-open-stable.txt\n' "${blob}" | "${REAL_GIT}" mktree)
parent=()
if tip=$("${REAL_GIT}" rev-parse --verify --quiet origin/base-watch-state); then parent=(-p "${tip}"); fi
commit=$("${REAL_GIT}" commit-tree "${tree}" "${parent[@]}" -m competitor)
"${REAL_GIT}" push --quiet origin "${commit}:refs/heads/base-watch-state"
echo "${commit}" > "${SHIM_DIR}/competitor.sha"
EOS
chmod +x "${work}/bin/sleep" "${work}/bin/git" "${work}/compete"

# A remote that rejects history rewrites, seeded with a main branch that carries "source".
new_remote() {
    rm -rf "${remote}" "${work}/seed"
    git init --quiet --bare --initial-branch=main "${remote}"
    git -C "${remote}" config receive.denyNonFastForwards true
    git init --quiet --initial-branch=main "${work}/seed"
    echo 'FROM scratch' > "${work}/seed/Containerfile"
    git -C "${work}/seed" add Containerfile
    git -C "${work}/seed" -c user.name=t -c user.email=t@example.invalid commit --quiet -m seed
    git -C "${work}/seed" push --quiet "${remote}" main
    main_sha=$(git -C "${remote}" rev-parse refs/heads/main)
}

# Each workflow run gets a fresh depth-1 checkout, like actions/checkout.
runs=0
fresh_runner() {
    runs=$((runs + 1))
    runner="${work}/runner-${runs}"
    git clone --quiet --depth=1 "file://${remote}" "${runner}"
    : > "${work}/git.log"
}
# state <args...>: run the script in the current runner; combined output lands in ${work}/out.
state() { (cd "${runner}" && PATH="${work}/bin:${PATH}" "${script}" "$@") > "${work}/out" 2>&1; }
tip() { git -C "${remote}" rev-parse --verify --quiet "refs/heads/${branch}" || true; }
pushes() { grep -c '^push ' "${work}/git.log" || true; }
assert_state_content() { # $1 = expected manifest
    git -C "${remote}" cat-file blob "refs/heads/${branch}:${file}" | cmp -s - "$1" \
        || fail "state branch does not hold $(basename "$1")"
    [[ "$(git -C "${remote}" ls-tree -r --name-only "refs/heads/${branch}")" == "${file}" ]] \
        || fail "state branch must hold only the manifest"
}
assert_no_force() {
    if grep -E '^push .*' "${work}/git.log" | grep -E ' (-[a-z]*f|--force|--mirror|--delete|\+)'; then
        fail "forced or destructive push attempted"
    fi
}
diff_changed() { # $1 = old, $2 = new; prints the `changed` output the workflow gates the issue on
    : > "${work}/gh"
    GITHUB_OUTPUT="${work}/gh" python3 "${repo_root}/ci/base-diff.py" "$1" "$2" > /dev/null
    grep '^changed=' "${work}/gh"
}

echo "== first run: no state branch, so no baseline; record creates a source-free branch"
new_remote
fresh_runner
echo stale > "${old}"
state restore "${old}" || fail "first-run restore should succeed: $(cat "${work}/out")"
[[ ! -e "${old}" ]] || fail "first-run restore left a stale baseline behind"
grep -qi 'first run' "${work}/out" || fail "first run not announced"
[[ "$(diff_changed "${old}" "${v1}")" == "changed=false" ]] || fail "first run must not report changes"
head_before=$(git -C "${runner}" rev-parse HEAD)
state record "${v1}" || fail "first record failed: $(cat "${work}/out")"
[[ -n "$(tip)" ]] || fail "state branch not created"
assert_state_content "${v1}"
[[ "$(git -C "${remote}" rev-list --count "refs/heads/${branch}")" == 1 ]] || fail "state branch must be an orphan"
[[ "$(git -C "${remote}" rev-parse refs/heads/main)" == "${main_sha}" ]] || fail "main moved"
[[ "$(git -C "${runner}" rev-parse HEAD)" == "${head_before}" ]] || fail "checkout HEAD moved"
[[ -z "$(git -C "${runner}" status --porcelain)" ]] || fail "checkout dirtied"
assert_no_force

echo "== persisted then unchanged: baseline is restored and nothing is pushed"
fresh_runner
first_tip=$(tip)
state restore "${old}" || fail "restore failed: $(cat "${work}/out")"
cmp -s "${old}" "${v1}" || fail "restored baseline differs from what was recorded"
[[ "$(diff_changed "${old}" "${v1}")" == "changed=false" ]] || fail "unchanged manifest reported as changed"
state record "${v1}" || fail "unchanged record failed: $(cat "${work}/out")"
[[ "$(tip)" == "${first_tip}" ]] || fail "unchanged manifest created a commit"
[[ "$(pushes)" == 0 ]] || fail "unchanged manifest attempted a push"

echo "== changed content: diff sees it and one commit is appended"
fresh_runner
state restore "${old}" || fail "restore failed: $(cat "${work}/out")"
[[ "$(diff_changed "${old}" "${v2}")" == "changed=true" ]] || fail "change against the baseline not detected"
state record "${v2}" || fail "changed record failed: $(cat "${work}/out")"
assert_state_content "${v2}"
[[ "$(git -C "${remote}" rev-parse "refs/heads/${branch}^")" == "${first_tip}" ]] || fail "history not appended"
assert_no_force

echo "== remote errors are fatal and never look like a first run"
fresh_runner
good_tip=$(tip)
echo stale > "${old}"
if STATE_REMOTE="${work}/no-such-repo.git" state restore "${old}"; then fail "unreachable remote accepted"; fi
[[ ! -e "${old}" ]] || fail "unreachable remote left a baseline behind"
grep -q '::error::' "${work}/out" || fail "unreachable remote not reported as an error"
if grep -qi 'first run' "${work}/out"; then fail "unreachable remote treated as first run"; fi
if STATE_REMOTE="${work}/no-such-repo.git" state record "${v3}"; then fail "record to unreachable remote succeeded"; fi
touch "${work}/fetchfail"
if state restore "${old}"; then fail "fetch failure accepted"; fi
[[ ! -e "${old}" ]] || fail "fetch failure left a baseline behind"
if grep -qi 'first run' "${work}/out"; then fail "fetch failure treated as first run"; fi
if state record "${v3}"; then fail "record succeeded despite fetch failure"; fi
rm "${work}/fetchfail"
if STATE_FILE=missing.txt state restore "${old}"; then fail "branch without the manifest accepted"; fi
[[ ! -e "${old}" ]] || fail "missing manifest left a baseline behind"
[[ "$(tip)" == "${good_tip}" ]] || fail "failed runs moved the state branch"

echo "== an empty or missing new manifest is never recorded"
: > "${work}/empty"
if state record "${work}/empty"; then fail "empty manifest recorded"; fi
if state record "${work}/does-not-exist"; then fail "missing manifest recorded"; fi
[[ "$(tip)" == "${good_tip}" ]] || fail "bad manifest moved the state branch"

echo "== only the state branch may be named: anything else is refused before any git write"
for other in main refs/heads/main feature/x; do
    : > "${work}/git.log"
    if STATE_BRANCH="${other}" state record "${v3}"; then fail "record accepted branch ${other}"; fi
    grep -q '::error::.*refusing' "${work}/out" || fail "branch ${other} not refused explicitly"
    if STATE_BRANCH="${other}" state restore "${old}"; then fail "restore accepted branch ${other}"; fi
    [[ "$(pushes)" == 0 ]] || fail "push attempted for branch ${other}"
done
[[ "$(git -C "${remote}" for-each-ref --format='%(refname)' | sort | tr '\n' ' ')" == "refs/heads/${branch} refs/heads/main " ]] \
    || fail "a refused branch was created"
[[ "$(git -C "${remote}" rev-parse refs/heads/main)" == "${main_sha}" ]] || fail "main moved"
[[ "$(tip)" == "${good_tip}" ]] || fail "refused runs moved the state branch"
STATE_BRANCH="${branch}" state restore "${old}" || fail "the state branch itself was refused"

echo "== push race: the rejected push is retried on top of the other writer, without force"
fresh_runner
echo "${v3}" > "${work}/race"
state record "${v1}" || fail "raced record failed: $(cat "${work}/out")"
competitor=$(< "${work}/competitor.sha")
git -C "${remote}" merge-base --is-ancestor "${competitor}" "refs/heads/${branch}" || fail "other writer's commit was lost"
[[ "$(tip)" != "${competitor}" ]] || fail "our manifest was not committed after the race"
assert_state_content "${v1}"
[[ "$(pushes)" == 2 ]] || fail "expected exactly one retry, saw $(pushes) pushes"
assert_no_force

echo "== push race where the other writer recorded the same manifest: nothing more to push"
fresh_runner
echo "${v2}" > "${work}/race"
state record "${v2}" || fail "same-content race failed: $(cat "${work}/out")"
[[ "$(tip)" == "$(< "${work}/competitor.sha")" ]] || fail "redundant commit after same-content race"
[[ "$(pushes)" == 1 ]] || fail "redundant push after same-content race"

echo "== push race while creating the branch"
new_remote
fresh_runner
echo "${v3}" > "${work}/race"
state record "${v1}" || fail "creation race failed: $(cat "${work}/out")"
git -C "${remote}" merge-base --is-ancestor "$(< "${work}/competitor.sha")" "refs/heads/${branch}" \
    || fail "creation race lost the other writer's commit"
assert_state_content "${v1}"
assert_no_force

echo "== persistently rejected push: bounded retries, then a loud failure"
fresh_runner
good_tip=$(tip)
printf '#!/bin/sh\nexit 1\n' > "${remote}/hooks/pre-receive"
chmod +x "${remote}/hooks/pre-receive"
if state record "${v2}"; then fail "rejected push reported success"; fi
[[ "$(pushes)" == 4 ]] || fail "expected 4 push attempts, saw $(pushes)"
grep -q '::error::' "${work}/out" || fail "exhausted retries not reported as an error"
[[ "$(tip)" == "${good_tip}" ]] || fail "rejected push moved the state branch"
assert_no_force

echo "== workflow wiring: exact steps, commands and order; no overrides; no direct git writes"
python3 - "${workflow}" << 'EOF' || fail "workflow wiring"
import sys

import yaml

doc = yaml.safe_load(open(sys.argv[1]))


def check(ok, what):
    if not ok:
        sys.exit(f'FAIL: {what}')


check(doc['env'] == {'BASE_IMAGE': 'ghcr.io/ublue-os/bazzite-nvidia-open:stable',
                     'OLD_MANIFEST': '/tmp/old-manifest.txt'}, 'unexpected workflow env')
check('defaults' not in doc and list(doc['jobs']) == ['watch'], 'unexpected defaults or jobs')
job = doc['jobs']['watch']
# An exact key set rules out job-level if, env, defaults and continue-on-error.
check(set(job) == {'name', 'runs-on', 'steps'}, f'unexpected job keys: {sorted(job)}')
steps = job['steps']
check([s.get('name') for s in steps] == [
    'Checkout', 'Generate current manifest', 'Restore last-seen manifest',
    'Diff against last-seen manifest', 'Open/refresh heads-up issue',
    'Record refreshed manifest'], 'workflow steps missing, added or out of order')
checkout, generate, restore, diff, issue, record = steps
check(set(checkout) == {'name', 'uses'}, 'checkout step has overrides')
check(set(generate) == {'name', 'id', 'run'}, 'generate step has overrides')
check('| sort > /tmp/new-manifest.txt\n' in generate['run'], 'generate step output path changed')
# Whole-step equality: exact command, and no if, env, shell or continue-on-error.
check(restore == {'name': restore['name'],
                  'run': 'ci/base-watch-state.sh restore "${OLD_MANIFEST}"'}, 'restore step changed')
check(diff == {'name': diff['name'], 'id': 'diff',
               'run': 'python3 ci/base-diff.py "${OLD_MANIFEST}" /tmp/new-manifest.txt'}, 'diff step changed')
check(set(issue) == {'name', 'if', 'uses', 'env', 'with'}, f'issue step has overrides: {sorted(issue)}')
check(issue['if'] == "steps.diff.outputs.changed == 'true'", 'issue step condition changed')
check(record == {'name': record['name'],
                 'run': 'ci/base-watch-state.sh record /tmp/new-manifest.txt'}, 'record step changed')
EOF
if grep -qE 'git (push|commit|add)|docs/manifests' "${workflow}"; then fail "workflow still writes to the checkout branch"; fi

echo "All base-watch-state tests passed."
