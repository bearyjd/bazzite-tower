# Hardware observations, 2026-11-29

Read-only readings from the target laptop's booted deployment (image digest
`sha256:1775fcd130253815c499041898b4d0d699c21cf65f6df443f12223759ff3a2bc`,
built 2026-11-25), kernel `7.3.5-ogc3.1.fc45.x86_64`. No setting was changed.
Host names are removed from journal excerpts.

## Sleep mode

`cat /sys/power/mem_sleep` (checked byte for byte; no brackets):

```
s2idle
```

`/proc/cmdline` carries `mem_sleep_default=deep` (other arguments omitted). The
journal of this boot reports `ACPI: PM: (supports S0 S4 S5)`, with no S3.

The kernel normally brackets the selected entry. With nothing bracketed, the
selected mode is apparently one that is not listed, consistent with `deep` being
selected by the argument. That reading is an inference; the kernel source for
this version was not checked.

Kernel suspend lines in the journal from 2026-11-04 to 2026-11-24 (earlier
boots, so earlier deployments and kernels): 7 `suspend entry (deep)` and 8
`suspend entry (s2idle)`. All 7 `deep` entries exited within the same second.
The 3 on 2026-11-12 and 11-13 were each followed at once by an `s2idle` entry;
the 4 on 2026-11-04 were not (`docs/RUNBOOK.md` records an `rtcwake -m mem`
failure that day). Excerpt:

```
2026-11-04T20:23:22-05:00 PM: suspend entry (deep)
2026-11-04T20:23:22-05:00 PM: suspend exit
2026-11-12T20:51:25-05:00 PM: suspend entry (deep)
2026-11-12T20:51:25-05:00 PM: suspend exit
2026-11-12T20:51:25-05:00 PM: suspend entry (s2idle)
2026-11-13T02:46:40-05:00 PM: suspend exit
2026-11-13T02:46:54-05:00 PM: suspend entry (deep)
2026-11-13T02:46:54-05:00 PM: suspend exit
2026-11-13T02:46:54-05:00 PM: suspend entry (s2idle)
```

So suspends have tried `deep`, which returned at once, before or instead of
`s2idle`. The inference is that the argument caused those attempts, and so is
not without effect; the command lines of those boots are not quoted here. That
the following `s2idle` attempt is systemd falling back is also an inference. No suspend was logged on the
boot read here, and the effect on the June 2026 resume bug is not settled.

## kvmfr

- `/proc/cmdline` carries no `kvmfr.static_size_mb` argument.
- `/proc/modules` lists `kvmfr 20480 0 ... Live` (name, size, reference count, state).
- `ls /dev/kvmfr*` on the host matches nothing.
- The booted image contains the block (`/usr/lib/modprobe.d/disable-kvmfr.conf`:
  `install kvmfr /bin/false`, `blacklist kvmfr`) and its own
  `/usr/lib/modules-load.d/kvmfr.conf` override (comment lines only).

`journalctl -b -o short-monotonic`, kvmfr and root-switch lines:

```
[    1.867277] systemd[1]: Running in initrd.
[    1.961393] systemd-modules-load[362]: Inserted module 'kvmfr'
[    1.962020] kernel: kvmfr: creating 0 static devices
[    1.962049] kernel: kvmfr: kvmfr_module_init: module loaded
[   16.586440] systemd[1]: Switching root.
```

The module is therefore inserted while the initramfs is running, before the
image's root filesystem is in use. The likely reason is that the initramfs still
holds the base image's load entry without the block; the initramfs contents were
not inspected.

## Other documents that do not yet reflect this

Left unchanged here: `docs/RUNBOOK.md` (the health table expects `[s2idle]` and no
`kvmfr`; the common-issues table and "kvmfr disabled" describe a working block),
the header comment of `20-suspend.toml`, the comment in `disable-kvmfr.conf`, the
codemaps that call `kvmfr` blocked, and the `kvmfr` checks in `tests/smoke.sh`,
which inspect the root filesystem, not the initramfs.
