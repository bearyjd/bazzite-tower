# Pinned upstream publisher key

`ublue-os-bazzite-cosign.pub` is the cosign public key the Bazzite project signs
`ghcr.io/ublue-os/bazzite-nvidia-open` with. `ci/base-refresh.py resolve` verifies
the resolved upstream digest against it (`cosign verify --key`) before the refresh
builds on that digest. It is not a downstream key: it never signs or verifies
bazzite-tower images (that is the repo-root `cosign.pub`).

## Provenance

- Source: `cosign.pub` at the root of <https://github.com/ublue-os/bazzite>, read
  with `gh api repos/ublue-os/bazzite/contents/cosign.pub` on 2026-12-03 (upstream
  `main` was `0a5d6062`).
- Git blob SHA-1 of the file upstream: `bd5b1927189e8af5566a8ff399c46cbf7085d3b1`
  (equals `git hash-object` of the copy here).
- Last changed upstream by commit `f8580007fb1fb4241378fd99b33800aefe62c3b5`
  ("refactor: update cosign public key (#1314)", 2024-07-02, GitHub-verified).
- Upstream signs with `cosign sign --key env://...` using its `SIGNING_SECRET`
  (`.github/workflows/build.yml` `build.py sign`, and `sign_image.yml`).

- Signature format (upstream `build.py sign`, read 2026-12-03): `cosign sign -y --key
  env://COSIGN_PRIVATE_KEY --new-bundle-format=false --use-signing-config=false <ref>@<digest>`,
  i.e. legacy `sha256-<digest>.sig` tags with a Rekor entry. That is what plain
  `cosign verify --key` (v2.6.5, as in `base-refresh.yml`) checks; no bundle or tlog flags are passed.
  Not proven against the live registry (see RUNBOOK "Upstream base signature check").

## Fingerprints

- SHA-256 of the file: `af78ecfda6eb21c35195af3739341715e9cfc3f2f5911dd9c10b0670547bf6e8`
- SHA-256 of the DER public key (pinned in `ci/base-refresh.py` as
  `UPSTREAM_KEY_DER_SHA256` and re-checked on every run, so the file cannot be
  swapped without a reviewed code change):
  `efaae036a5afefcfe2c64686db0311ab64e57ae794be634d80c25286695336a6`

Recompute: `openssl pkey -pubin -in ci/upstream-keys/ublue-os-bazzite-cosign.pub -outform DER | sha256sum`.

## Owner action: confirm the fingerprint independently

This key was fetched from one place (the GitHub API) by an automated session. Before
switching the policy to `enforce`, confirm the DER SHA-256 above against a second,
independent source, for example the key published on <https://ublue.it> / the
Universal Blue documentation, or the key installed on a machine you trust
(`/etc/pki/containers/*.pub` on a Bazzite host). Trust in this file starts from your
confirmation, not from this note.

## Rotation

If upstream rotates its key, verification fails (observe mode records it; enforce mode
stops the refresh). Re-fetch, re-confirm the fingerprint independently, replace the
`.pub` file, `UPSTREAM_KEY_DER_SHA256` and this document in one reviewed PR.
