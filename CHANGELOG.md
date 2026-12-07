# Bazzite Tower changelog

Tower publishes signed OCI images to `ghcr.io/bearyjd/bazzite-tower`. The entries
below group feature changes by verified publication checkpoints. Routine
refreshes of the same accepted source are omitted. Dates are UTC, and r15.1 and
r16.1 are historical names used in the project documentation.

## Unreleased

- The `none` profile and its reviewed `:latest` dispatch are merged. It retains
  Bazzite's firewalld and omits OpenSnitch and Snitchwatch. No successful
  `publish-none` run has been recorded. `:stable` remains frozen.
  [Source](https://github.com/bearyjd/bazzite-tower/pull/311) · [Publisher](https://github.com/bearyjd/bazzite-tower/pull/313) · [Legacy retirement](https://github.com/bearyjd/bazzite-tower/pull/314)
- The daemon patch split is merged and verified in PR CI. The image stages the
  31-file runtime patch, and the separate 32-file patch feeds the Go/C test gate.
  Publication requires the follow-up policy repin and a successful refresh.
  [Daemon split](https://github.com/bearyjd/bazzite-tower/pull/317)
- The Snitchwatch source pin `b69e0429` adds Host Firewall, history schema v5,
  preview ownership and other history control fixes, and scanner file-drift
  checks. The current verified public system image uses the older bridge pin
  `7c29f7ea`. Host Firewall is implemented in the newer GUI source and requires
  a separately built and installed system Flatpak. The published r16.2 Flatpak
  predates Host Firewall.
  [Source pin](https://github.com/bearyjd/bazzite-tower/pull/318)

## 2026-12-06 · Latest verified system image

- `:snitchwatch-system` published from Tower source `029240ff` with Snitchwatch
  `7c29f7ea`. Image digest
  `sha256:3884456a590abf2b7764dd8f9c0c86385cdb4c3eff027e9bd219a8d3fc748b7c`.
  This refresh still includes the combined OpenSnitch patch. The workflow ran at
  a newer Tower commit than the accepted source it built.
  [Publication](https://github.com/bearyjd/bazzite-tower/actions/runs/47673086299) · [Attestation](https://github.com/bearyjd/bazzite-tower/attestations/77150597)

## 2026-12-03 to 2026-12-04 · Daemon fixes and CI transition

- The December 3 refresh published Tower source `f271401d`, with the OpenSnitch
  UI disconnect crash fix. The December 4 system dispatch published
  `029240ff`, with the SW-3 buffered packet hand-off and timeout accounting
  follow-ups. System publication now runs independently of the retired legacy
  verify lanes.
  [December 3 publication](https://github.com/bearyjd/bazzite-tower/actions/runs/47073308729) · [December 4 publication](https://github.com/bearyjd/bazzite-tower/actions/runs/47276268070)

## 2026-11-27 to 2026-11-30 · Release path simplification

- Daily refresh continued on Snitchwatch `7c29f7ea` while Tower retired the
  candidate/promoter workflow. The new support changes included reporting user
  units in Tower Health and narrowing the Docker repository configuration.
  [November 27 publication](https://github.com/bearyjd/bazzite-tower/actions/runs/46042362040) · [November 28 publication](https://github.com/bearyjd/bazzite-tower/actions/runs/46164121974) · [November 30 publication](https://github.com/bearyjd/bazzite-tower/actions/runs/46505002033)

## 2026-11-18 to 2026-11-21 · eBPF and native source updates

- The system profile moved to OpenSnitch `a1353848` with matching per-kernel
  eBPF objects and a documented `proc` fallback. The November 18 and November 21
  publications selected Snitchwatch `c221512b` and `7c29f7ea`, respectively.
  The latter carries the updated native Rust toolchain pins.
  [November 18 publication](https://github.com/bearyjd/bazzite-tower/actions/runs/44321169478) · [November 21 publication](https://github.com/bearyjd/bazzite-tower/actions/runs/44910370365)

## 2026-10-28 to 2026-11-01 · Deep Scan and endpoint events

- The system image added the unmodified upstream Deep Scan integration and
  opt-in endpoint-event staging. The November 1 refresh used Snitchwatch
  `5860dcdb`, which requires administrator authorization for each deep scan.
  [October 28 publication](https://github.com/bearyjd/bazzite-tower/actions/runs/40610954164) · [November 1 publication](https://github.com/bearyjd/bazzite-tower/actions/runs/41280923741)

## 2026-10-24 · r15.1 source and r16.1 transition

- The refreshed system image established the allow-by-default configuration.
  The r16.1 transition included the reviewed diagnostic preparation and moved
  automatic refresh to the r16.1 Tower source `1c01f086`, with Snitchwatch
  `5c969a2e`. The historical protected promoter was still in use at this point.
  [Allow-by-default publication](https://github.com/bearyjd/bazzite-tower/actions/runs/40065554755) · [r16.1 refresh](https://github.com/bearyjd/bazzite-tower/actions/runs/40140069426)
