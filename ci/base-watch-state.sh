#!/usr/bin/env bash
# Keeps base-watch.yml's last-seen package manifest on a dedicated orphan branch that
# holds that one file and none of the repo's source. main is protected and is never written.
# Uses git plumbing, so the current checkout, index and HEAD are left alone.
#
# Usage: ci/base-watch-state.sh restore <outfile>   # no branch = first run, <outfile> left absent
#        ci/base-watch-state.sh record <manifest>   # commit and push only if it differs
# Env:   STATE_REMOTE (origin), STATE_FILE (bazzite-nvidia-open-stable.txt)
#        STATE_BRANCH, if set, must be base-watch-state: record replaces the branch's tree.
set -euo pipefail

remote=${STATE_REMOTE:-origin}
branch=base-watch-state
file=${STATE_FILE:-bazzite-nvidia-open-stable.txt}
ref="refs/heads/${branch}"
max_attempts=4

die() {
    echo "::error::base-watch-state: $*" >&2
    exit 1
}

[[ "${STATE_BRANCH:-${branch}}" == "${branch}" ]] \
    || die "refusing branch ${STATE_BRANCH}: only ${branch} may be used"

# Sets TIP to the remote state branch's commit, or empty if the branch does not exist.
# Every other git failure is fatal. Never call from a condition or $(...): die must exit.
fetch_tip() {
    local rc=0
    TIP=
    git ls-remote --exit-code "${remote}" "${ref}" > /dev/null || rc=$?
    # ls-remote --exit-code reserves 2 for "no matching ref"; errors use other codes.
    [[ "${rc}" != 2 ]] || return 0
    [[ "${rc}" == 0 ]] || die "git ls-remote ${remote} failed (exit ${rc})"
    git fetch --quiet --no-tags "${remote}" "${ref}" || die "could not fetch ${branch} from ${remote}"
    TIP=$(git rev-parse --verify 'FETCH_HEAD^{commit}') || die "could not resolve the fetched ${branch}"
}

restore() {
    local outfile=$1
    rm -f -- "${outfile}"
    fetch_tip
    if [[ -z "${TIP}" ]]; then
        echo "No ${branch} branch on ${remote}: first run, no baseline to restore."
        return 0
    fi
    if ! git cat-file blob "${TIP}:${file}" > "${outfile}"; then
        rm -f -- "${outfile}"
        die "${branch} exists but ${file} cannot be read from it"
    fi
    echo "Restored ${file} from ${branch} at ${TIP}."
}

record() {
    local manifest=$1 blob tree commit attempt parent
    [[ -s "${manifest}" ]] || die "refusing to record a missing or empty manifest: ${manifest}"
    blob=$(git hash-object -w --no-filters -- "${manifest}")
    tree=$(printf '100644 blob %s\t%s\n' "${blob}" "${file}" | git mktree)
    export GIT_AUTHOR_NAME="github-actions[bot]" GIT_COMMITTER_NAME="github-actions[bot]"
    export GIT_AUTHOR_EMAIL="41898282+github-actions[bot]@users.noreply.github.com"
    export GIT_COMMITTER_EMAIL="${GIT_AUTHOR_EMAIL}"
    for ((attempt = 1; attempt <= max_attempts; attempt++)); do
        # Re-read the tip every attempt, so a retry builds on whatever won the race.
        fetch_tip
        parent=()
        if [[ -n "${TIP}" ]]; then
            if [[ "$(git rev-parse "${TIP}^{tree}")" == "${tree}" ]]; then
                echo "Manifest unchanged on ${branch}; nothing to commit."
                return 0
            fi
            parent=(-p "${TIP}")
        fi
        commit=$(git commit-tree --no-gpg-sign "${tree}" "${parent[@]}" \
            -m "chore(base-watch): refresh bazzite-nvidia-open:stable manifest")
        # Plain push only: a non-fast-forward is rejected by the remote and retried.
        if git push --quiet "${remote}" "${commit}:${ref}"; then
            echo "Recorded manifest on ${branch} at ${commit}."
            return 0
        fi
        if ((attempt < max_attempts)); then
            echo "push failed (attempt ${attempt}); retrying in $((2 ** attempt))s"
            sleep $((2 ** attempt))
        fi
    done
    die "could not push the manifest to ${branch} after ${max_attempts} attempts"
}

case "${1:-}:$#" in
restore:2) restore "$2" ;;
record:2) record "$2" ;;
*) die "usage: base-watch-state.sh restore <outfile> | record <manifest>" ;;
esac
