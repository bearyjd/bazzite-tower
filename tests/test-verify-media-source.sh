#!/usr/bin/env bash
# Offline test for ci/verify-media-source.sh: stubs podman and cosign, so no network, registry or image pull.
set -euo pipefail
repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
script="${repo_root}/ci/verify-media-source.sh"
work=$(mktemp -d)
trap 'rm -rf "${work}"' EXIT
mkdir "${work}/bin"
repo=ghcr.io/example/bazzite-tower
good=$(printf 'a%.0s' {1..64})
other=$(printf 'b%.0s' {1..64})
fails=0
bad() { echo "FAIL: $*" >&2; fails=$((fails + 1)); }

# ${work}/digests = lines `podman image inspect` prints as RepoDigests; ${work}/pullfail / cosignfail switch failures.
cat > "${work}/bin/podman" << EOS
#!/usr/bin/env bash
echo "podman \$*" >> "${work}/log"
case "\$1" in
pull) [ ! -e "${work}/pullfail" ] ;;
image) cat "${work}/digests" ;;
*) exit 2 ;;
esac
EOS
cat > "${work}/bin/cosign" << EOS
#!/usr/bin/env bash
echo "cosign \$*" >> "${work}/log"
[ ! -e "${work}/cosignfail" ]
EOS
chmod +x "${work}/bin/podman" "${work}/bin/cosign"
run() { : > "${work}/log"; PATH="${work}/bin:${PATH}" bash "${script}" "${repo}" latest "${repo_root}/cosign.pub" 2> "${work}/err"; }

# 1. Happy path: prints exactly the digest ref, verified that same ref with the pinned key.
printf '%s\n' "${repo}@sha256:${good}" > "${work}/digests"
out=$(run) || bad "happy path failed"
[ "${out}" = "${repo}@sha256:${good}" ] || bad "stdout was '${out}'"
grep -qF "cosign verify --key ${repo_root}/cosign.pub ${repo}@sha256:${good}" "${work}/log" || bad "verify not run on digest with key"
[ "$(wc -l < "${work}/log" | tr -d ' ')" = 3 ] || bad "unexpected command count"

# 2. A foreign-repo digest is skipped; only this repository's digest is accepted.
printf '%s\n' "ghcr.io/evil/x@sha256:${other}" "${repo}@sha256:${good}" > "${work}/digests"
out=$(run) || bad "foreign-first failed"
[ "${out}" = "${repo}@sha256:${good}" ] || bad "picked foreign digest: '${out}'"

# 3. Fail closed: only a foreign digest, none, or a malformed one.
for d in "ghcr.io/evil/x@sha256:${other}" "" "${repo}@sha256:short" "${repo}:latest"; do
    printf '%s\n' "${d}" > "${work}/digests"
    if out=$(run); then bad "accepted digests '${d}'"; fi
    [ -z "${out:-}" ] || bad "stdout not empty on failure for '${d}'"
    grep -q '^cosign' "${work}/log" && bad "cosign ran for unresolvable '${d}'"
done

# 4. Verification failure, pull failure: non-zero, nothing on stdout.
printf '%s\n' "${repo}@sha256:${good}" > "${work}/digests"
touch "${work}/cosignfail"
if out=$(run); then bad "cosign failure accepted"; fi
[ -z "${out:-}" ] || bad "stdout set despite cosign failure"
rm "${work}/cosignfail"
touch "${work}/pullfail"
if out=$(run); then bad "pull failure accepted"; fi
rm "${work}/pullfail"

# 5. Bad usage / missing key.
if PATH="${work}/bin:${PATH}" bash "${script}" "${repo}" latest "${work}/nokey" 2> /dev/null; then bad "missing key accepted"; fi
if PATH="${work}/bin:${PATH}" bash "${script}" "${repo}" 2> /dev/null; then bad "missing args accepted"; fi

# 6. The requested tag is the one pulled and inspected, cosign gets exactly the pinned key and the digest,
# and chatter from either tool never reaches stdout.
cat > "${work}/bin/podman" << EOS
#!/usr/bin/env bash
echo "podman \$*" >> "${work}/log"
case "\$1" in
pull) echo pulled-image-id ;;
image) cat "${work}/digests" ;;
*) exit 2 ;;
esac
EOS
cat > "${work}/bin/cosign" << EOS
#!/usr/bin/env bash
echo "cosign \$*" >> "${work}/log"
echo '[{"critical":"chatter"}]'
EOS
printf '%s\n' "${repo}@sha256:${good}" > "${work}/digests"
: > "${work}/log"
out=$(PATH="${work}/bin:${PATH}" bash "${script}" "${repo}" v-test "${repo_root}/cosign.pub" 2> "${work}/err") || bad "tagged run failed"
[ "${out}" = "${repo}@sha256:${good}" ] || bad "tool output leaked to stdout: '${out}'"
want="podman pull ${repo}:v-test
podman image inspect --format {{range .RepoDigests}}{{println .}}{{end}} ${repo}:v-test
cosign verify --key ${repo_root}/cosign.pub ${repo}@sha256:${good}"
[ "$(cat "${work}/log")" = "${want}" ] || bad "unexpected commands: $(cat "${work}/log")"

# 7. Only <this repo>@sha256:<exactly 64 lowercase hex>, with nothing before or after, is a digest.
for d in "evil.example/${repo}@sha256:${good}" "ghcrXio/example/bazzite-tower@sha256:${good}" \
    "${repo}@sha256:${good}0" "${repo}@sha256:${good%?}" "${repo}@sha256:${good}-x" \
    "${repo}@sha256:${good%?}g" "${repo}@sha256:${good%?}A"; do
    printf '%s\n' "${d}" > "${work}/digests"
    if run > /dev/null; then bad "accepted digest '${d}'"; fi
    grep -q '^cosign' "${work}/log" && bad "cosign ran for '${d}'"
done

# 8. Exit 64 means usage, for too few and too many arguments.
for args in "${repo} latest" "${repo} latest ${repo_root}/cosign.pub extra"; do
    rc=0
    # shellcheck disable=SC2086 # The argument list is split on purpose.
    PATH="${work}/bin:${PATH}" bash "${script}" ${args} > /dev/null 2>&1 || rc=$?
    [ "${rc}" = 64 ] || bad "args '${args}' exited ${rc}, want 64"
done

[ "${fails}" = 0 ] && echo "ok: verify-media-source" || exit 1
