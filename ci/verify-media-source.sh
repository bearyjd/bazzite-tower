#!/usr/bin/env bash
# Resolve <repo>:<tag> to its immutable digest and cosign-verify THAT digest.
# Prints the verified `<repo>@sha256:...` reference on stdout (nothing else) and
# exits non-zero on any failure, so installer media is built from the verified
# manifest and never from a mutable tag. Usage: verify-media-source.sh <repo> <tag> <cosign.pub>
set -euo pipefail

if [ "$#" -ne 3 ]; then
    echo "usage: $0 <repo-without-tag> <tag> <cosign-public-key>" >&2
    exit 64
fi
repo=$1 tag=$2 key=$3
[ -f "${key}" ] || { echo "::error::cosign public key not found: ${key}" >&2; exit 1; }

podman pull "${repo}:${tag}" >&2
resolved=""
while IFS= read -r ref; do
    if [[ "${ref}" =~ ^${repo//./\\.}@sha256:[0-9a-f]{64}$ ]]; then
        resolved=${ref}
        break
    fi
done < <(podman image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "${repo}:${tag}")
if [ -z "${resolved}" ]; then
    echo "::error::could not resolve ${repo}:${tag} to this repository's digest" >&2
    exit 1
fi
cosign verify --key "${key}" "${resolved}" >&2
echo "${resolved}"
