# Hardware observations, 2026-11-29

Read-only readings from the target laptop's booted deployment (image digest
`sha256:1775fcd130253815c499041898b4d0d699c21cf65f6df443f12223759ff3a2bc`,
built 2026-11-25), kernel `7.3.5-ogc3.1.fc45.x86_64`. No setting was changed.
Host names are removed from journal excerpts.

## Sleep mode

`cat /sys/power/mem_sleep`:

```
s2idle
```

`/proc/cmdline` carries `mem_sleep_default=deep` (other arguments omitted).

So on this deployment the kernel offers no `deep` state and the argument has no
effect. This says nothing about older kernels or about the cause of the earlier
resume bug.

## kvmfr

- `/proc/cmdline` carries no `kvmfr.static_size_mb` argument.
- `/proc/modules` lists `kvmfr` as loaded, reference count 0.
- No `/dev/kvmfr*` node exists on the host.
- The booted image contains the block (`/usr/lib/modprobe.d/disable-kvmfr.conf`:
  `install kvmfr /bin/false`, `blacklist kvmfr`) and its own
  `/usr/lib/modules-load.d/kvmfr.conf` override.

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
