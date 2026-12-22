# Roadmap

What has shipped, what comes next and what is waiting. This is a personal image
for one laptop, so there are no dates. Evidence and done criteria for every open
item are in the [detailed roadmap](.agent_native/agent_roadmap.md); the numbers
match. Published images are recorded in the [changelog](CHANGELOG.md).

## Shipped

- A daily refresh of the `:snitchwatch-system` image on the current Bazzite base,
  published after build, smoke and boot checks, with a cosign signature, SPDX and
  source attestations and build provenance.
- The OpenSnitch daemon with the Snitchwatch bridge and eBPF process monitoring.
- One-command TPM2 unlock enrollment for the encrypted volumes.
- Virtualization, container and development tooling, without the game launchers.
- Retirement of the legacy build profile. `:stable` is frozen and
  `:latest-kernel` is retired.

## Next

In priority order. "Proposed" items have not been accepted yet.

| # | Item | State |
|---|---|---|
| 13 | Accept the current system image on the laptop: unlock, health, firewall prompts, suspend | open |
| 14 | Decide the dependency updates [#345](https://github.com/bearyjd/bazzite-tower/pull/345) (disk image builder) and [#346](https://github.com/bearyjd/bazzite-tower/pull/346) (CI runners) | open |
| 10 | Publish the profile without OpenSnitch and Snitchwatch to `:latest`, which still holds the frozen legacy image | open |
| 15 | Try a new image on the laptop before the followed tag moves to it | proposed |
| 16 | Compress the published image layers | proposed |
| 17 | Off-device backup recipe and a restore drill | proposed |
| 12 | Follow up the audit of local customizations against the base image | open |
| 18 | Suspend and discrete-GPU power checklist | proposed |
| 19 | Lint the CI workflows with zizmor and actionlint | proposed |

## On hold

| # | Item | Waiting on |
|---|---|---|
| 20 | Simplify the triggers that keep libvirt networking working beside Docker | journal evidence from a Docker-enabled host |
