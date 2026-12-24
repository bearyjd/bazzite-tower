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

## 2026-12-24 · Recovery helper hardening and compressed layers

- `:snitchwatch-system` published from Tower source `35031cda` with
  Snitchwatch `2a34dfb6` (unchanged). The image digest is
  `sha256:d6552ff96c698c15aab6e1d3d088dfa2f2210b3ba94aec06ea27b86bfe263bcf`, on
  Bazzite `45.20261221` with kernel `7.3.9-ogc1.1.fc45`. All release jobs for
  this image passed and its build attestation verified.
  [Publish run](https://github.com/bearyjd/bazzite-tower/actions/runs/51521459620) · [Tower #361](https://github.com/bearyjd/bazzite-tower/pull/361)
- Published layers are now zstd-compressed: about 5.3 GB to download in full,
  down from about 13.9 GB. The first upgrade to a compressed image fetches every
  layer again. [Tower #360](https://github.com/bearyjd/bazzite-tower/pull/360)
- The firewall `migrate` and `deny off` helpers finish or record their recovery
  when interrupted, and the boot guard runs on each daemon start. Checked with
  fixture tests only. [Tower #358](https://github.com/bearyjd/bazzite-tower/pull/358)
- Helpers run inline Python in isolated mode and escape refusal messages.
  [Tower #357](https://github.com/bearyjd/bazzite-tower/pull/357)
- Laptop runtime acceptance of this image is pending.

## 2026-12-23 · Snitchwatch rule evidence bridge

- `:snitchwatch-system` published from Tower source `9b10fb8c` with
  Snitchwatch `2a34dfb6`. The image digest is
  `sha256:715c9b5263cb212ded154f4ee6c344993416ab3be6ac7b9d81452a588ec42aa0`, on
  Bazzite `45.20261221` with kernel `7.3.9-ogc1.1.fc45`. All release jobs passed.
  [Publish run](https://github.com/bearyjd/bazzite-tower/actions/runs/51225436658) ·
  [Tower #353](https://github.com/bearyjd/bazzite-tower/pull/353) · [Tower #354](https://github.com/bearyjd/bazzite-tower/pull/354)
- The bridge can report read-only evidence about rules that name an exact path
  under `/usr/bin`, and compare an executable with a baseline kept for the
  current connection. [Snitchwatch #530](https://github.com/bearyjd/snitchwatch/pull/530) · [Snitchwatch #533](https://github.com/bearyjd/snitchwatch/pull/533)
- Import preview also lists live rules that the saved file lacks. Applying an
  import is unchanged. [Snitchwatch #530](https://github.com/bearyjd/snitchwatch/pull/530)
- The matching GUI is the separately installed
  [r18 candidate Flatpak](https://github.com/bearyjd/snitchwatch/releases/tag/r18-candidate),
  a prerelease built from Snitchwatch `2059616d`. Laptop runtime acceptance of
  the image and the GUI is pending.

## 2026-12-21 · Snitchwatch daemon diagnostics and blocklist recovery

- `:snitchwatch-system` published from Tower source `38da2059` with
  Snitchwatch `10cfae30`. The image digest is `sha256:2248d9e1037fa03b8448d96f532a4239e2350f4bf16bb28b6ec1ef8f037cd72c`, on
  Bazzite `45.20261217` with kernel `7.3.9-ogc1.1.fc45`. Build, boot, smoke, and
  candidate validation passed. The registry signature, signed source attestation,
  and build provenance were verified. [Publish run](https://github.com/bearyjd/bazzite-tower/actions/runs/50723303514)
- The bridge keeps an active monitor fallback alert when the same daemon
  reconnects. Overlapping streams preserve the replacement daemon’s evidence
  and ignore late legacy reports. [Snitchwatch #521](https://github.com/bearyjd/snitchwatch/pull/521)
- The daemon reports aggregate blocklist load failures. A compatible Snitchwatch
  client shows the warning in Blocklists and Daemon Health, then clears stale
  warnings on disconnect. The bridge also refreshes live rule edits when the
  number of rules stays the same. [Tower #344](https://github.com/bearyjd/bazzite-tower/pull/344) · [Snitchwatch #520](https://github.com/bearyjd/snitchwatch/pull/520) · [Snitchwatch #522](https://github.com/bearyjd/snitchwatch/pull/522)
- Whole-store history removal is reserved for Clear. The bridge can start
  before clock synchronization. [Snitchwatch #519](https://github.com/bearyjd/snitchwatch/pull/519)
- The [daemon evidence runbook](docs/RUNBOOK.md#system-daemon-evidence-checks)
  documents VM checks for reconnects, live rule edits, and blocklist refusal and
  recovery. Laptop runtime acceptance is pending.

## 2026-12-16 · r17.2 TPM unlock and game-software clean-up

- `:snitchwatch-system` published from accepted Tower source `12e5869a` as
  `sha256:497c583a9611bdba4f197ae1a0b656092c35747d3dd001daa6c05e56a0ea5239`,
  on Bazzite `45.20261207`
  ([publish run](https://github.com/bearyjd/bazzite-tower/actions/runs/49712102398);
  every job passed and the signature was verified). The Snitchwatch bridge is
  unchanged from r17.
- `ujust tower-tpm-unlock` enrolls, replaces or removes TPM2 auto-unlock on every LUKS
  volume on the kernel command line. It leaves passphrases and recovery keys alone and
  changes nothing unless every volume passes its checks first.
- The Docker drop-in drift check and runbook now restore the shipped file instead
  of telling you to delete it, which left no drop-in at all.
- Snitchwatch readiness accepts Flatpak 1.18.5 and 1.18.6, whose socket
  evaluator is unchanged from 1.18.4.
- The leftover Steam helper scripts and the MangoHud, vkBasalt and ProtonUp-Qt
  default-flatpak entries are removed, and the build fails if removing game software takes any
  other package with it.
- Laptop check, 2026-12-18 (the image is booted there as `sha256:497c583a…`):
  - TPM unlock: `ujust tower-tpm-unlock status` found a TPM2 key on both LUKS volumes
    that this boot's unlock refused (PCR 7), so the passphrase was needed. `reenroll`
    replaced the key on both volumes (new keyslot 3, old slot 2 wiped; the passphrase
    slots were untouched). After the next reboot the volumes unlocked without a
    passphrase, and `status` shows keyslot 3 with PCR 7 on both.
  - `sudo ujust tower-health`: no failed system or user services, Secure Boot enabled,
    LUKS2 root, TPM2 token enrolled, nothing staged.
  - Snitchwatch: `sudo /usr/libexec/bazzite-tower-snitchwatch-readiness` passes
    (`ProcMonitorMethod ebpf`, 17 `bpf_link` fds, no fallback warning since the daemon
    start). `DefaultAction` is `allow`. The graphical prompt and decision round trip was
    not checked. `ujust snitchwatch-system-readiness` refuses to run without root.
  - Also checked: the daemon socket is root-owned `0600`, nothing listens on
    `127.0.0.1:50051`, both units are active, and `bootc upgrade --check` reaches the
    registry and reports no change.
  - Corrected L2-cache machine checks continue on one core (apicid 0x20), about 1.7 an hour
    this boot on kernel 7.3.6. The previous boot's `Memory failure ... unhandlable page`
    and `Soft-offlining pfn` lines (pfn 0xc4ca7b and 0x1c1f07) match the addresses in
    these cache-error records; this boot has no such lines, EDAC counts are 0 and rasdaemon
    lists no memory errors. No tuning has changed. rasdaemon also lists 8 disk errors on
    device `0:2096`, not yet identified; SMART passes on both NVMe drives.
  - Resume (suspend, then wake) was not exercised in this check.
- Build breaks found while checking, both fixed on `main` through
  [#339](https://github.com/bearyjd/bazzite-tower/pull/339): Bazzite `45.20261216` dropped
  `/usr/share/ublue-os/bazzite/flatpak/install`, and Koji purged the signed
  `golang-1.27.4-2.fc45` RPMs the daemon stage pins (the pin is now `1.27.5-2.fc45`).
  The published image above is unaffected; the next daily publish needs the accepted
  source repinned to pick the fixes up.

## 2026-12-12 · r17.1 De-gamed image

- `:snitchwatch-system` published from accepted Tower source `9360ec7d` as
  `sha256:4fd8fe85abab95cb6a6021901570c936027af0e263ab859ad709f37cfeb5425c`,
  on Bazzite `45.20261207`. The Snitchwatch bridge is unchanged from r17.
- The image no longer ships Steam, Lutris, Gamescope, ScopeBuddy, MangoHud,
  vkBasalt or the umu launcher, and no longer pins Steam or Lutris for new
  users. The open-file limit and XR glasses rules are unchanged.
- The publish run's smoke test passed.
- Partial laptop acceptance, 2026-12-15, on a later refresh of the same accepted
  source, `sha256:7abf4f0378984193ee64d01c4d9fec0ca21cae49479eed86e7abb8a0bb9ab5ab`
  ([refresh run](https://github.com/bearyjd/bazzite-tower/actions/runs/49175457718)),
  kernel `7.3.6-ogc4.1`. Passed: `steam`, `lutris` and `terra-gamescope` absent,
  no failed system units (the user `ibus-portal.service` fails, as before the
  upgrade), the one new error-level journal line seen being libvirt pointing at a
  removed ISO in a local VM definition, Docker container DNS,
  Distrobox entry, a diskless KVM guest on the libvirt NAT network, NVIDIA and
  sound devices detected, and the OpenSnitch eBPF runtime check. Snitchwatch
  readiness reports NOT READY for an unreviewed Flatpak version. Not yet checked:
  desktop use, suspend and resume, external display, audio playback and
  Snitchwatch on screen.
  [Dispatch](https://github.com/bearyjd/bazzite-tower/actions/runs/48993809822) · [Change](https://github.com/bearyjd/bazzite-tower/pull/325) · [Accepted policy](https://github.com/bearyjd/bazzite-tower/pull/326)

## 2026-12-09 · r17 Connection History bridge

- `:snitchwatch-system` published from accepted Tower source `452673cd` with
  Snitchwatch `468425c1`, which exposes the `historyV1` protocol used by the r17
  Connection History desktop page. The dispatch ran at Tower `9dc29ed`; a later
  scheduled refresh of the same source published digest
  `sha256:6e7d7621c523047983c607c75dd7ce30fc5ad49f2d27b4dc2a26072894eef4a9`,
  the digest the owner booted. The repository-key signature passed
  verification, with the signed base-refresh attestation and SPDX document
  present; GitHub build provenance was not re-checked. [Dispatch](https://github.com/bearyjd/bazzite-tower/actions/runs/48234737154) · [Refresh](https://github.com/bearyjd/bazzite-tower/actions/runs/48421293576) · [Source pin](https://github.com/bearyjd/bazzite-tower/pull/321) · [Accepted policy](https://github.com/bearyjd/bazzite-tower/pull/322)

## 2026-12-07 · History control and scanner checks

- `:snitchwatch-system` published from Tower `cb20013` and Snitchwatch
  `b69e0429`, on Bazzite `45.20261207` with kernel `7.3.6-ogc4.1.fc45`.
  The verified image digest is
  `sha256:3f021123099fb36386b376b09edfefdd98a1ff7fcc3af7693fb5b19a89401d39`.
  The repository-key signature and GitHub build provenance passed verification.
  `:latest` stayed at its existing digest. [Publication](https://github.com/bearyjd/bazzite-tower/actions/runs/47762732285) · [Accepted policy](https://github.com/bearyjd/bazzite-tower/pull/319)
- The bridge adds schema v5, authenticated history preview, clear and delete,
  and connection-owned confirmation tokens. Older Snitchwatch builds refuse
  v5 history databases. Deep Scan checks base-tree and file drift.
  [Source pin](https://github.com/bearyjd/bazzite-tower/pull/318)
- The image carries the 31-file OpenSnitch runtime patch. The separate
  32-file test patch feeds the Go and C CI gate. [Daemon split](https://github.com/bearyjd/bazzite-tower/pull/317)
- Host Firewall is available in the pinned Kirigami source. It needs a
  separately built and installed system Flatpak. The published r16.2 Flatpak
  predates Host Firewall. [Host Firewall](https://github.com/bearyjd/snitchwatch/pull/452)

## 2026-12-06 · System base refresh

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
