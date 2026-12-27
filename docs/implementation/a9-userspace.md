<!-- SPDX-License-Identifier: BSD-3-Clause -->

<a id="buildroot-userspace-script-reference"></a>
# Guest Buildroot Userspace

This page documents the small policy entry points added to the Buildroot
filesystem. They are init/build hooks rather than stable shell libraries.

The [Guest Buildroot Userspace architecture](../architecture/a9-userspace.md#guest-buildroot-userspace)
defines the policies implemented by these hooks.

<a id="buildroot-runtime-policy"></a>
## Buildroot runtime policy

The tracked Buildroot configuration and rootfs overlay install BusyBox init,
the `hvc0` getty, private-link network and resolver policy, and Dropbear. These
standard programs expose the minimal recovery and development environment;
project-owned init hooks below add only TuxOnAPE-specific policy.

## DNS initialization

<a id="s39ape-resolv-action-dispatch"></a>
### `S39ape-resolv` action dispatch

The BusyBox init action is the script's first argument. `start`, `restart`,
and `reload` replace the tmpfs-backed resolver file with the development DNS
servers; `stop` is a no-op. A missing or unsupported action returns nonzero.
The script owns no persistent host or guest filesystem state.

## Development NFS mount

<a id="s41ape-nfs-is_mounted"></a>
### `S41ape-nfs has_mount()`

Matches the configured mountpoint in the mounts file after escaping it for the procfs record format. The ownership mode also compares the configured NFS source and filesystem type. Stop verifies the NFS type and configured source before unmounting. Restart propagates an unmount failure. Inputs
come from `APE_NFS_MOUNTS` and `APE_NFS_MOUNTPOINT`, primarily to permit
memory-only tests. Its shell status is success only when the mount is present.

<a id="s41ape-nfs-start"></a>
### `S41ape-nfs start()`

Reads the host-published DT export property, validates that it is nonempty,
creates the target mountpoint, and attempts the private-link NFSv3 TCP mount.
Configuration comes from `APE_NFS_PROPERTY`, `APE_NFS_MOUNTPOINT`,
`APE_NFS_SERVER`, and `APE_NFS_RETRY_DELAY`. An absent property disables the
feature successfully; a temporarily unavailable development share is warned
after bounded retries but does not fail guest boot.

<a id="s41ape-nfs-stop"></a>
### `S41ape-nfs stop()`

Unmounts the configured development mount only when `is_mounted()` confirms it
is present. It accepts no direct arguments and leaves an absent mount alone.

## NFS-root recovery handoff

<a id="nfs-root-recovery-handoff"></a>
### `nfsroot-init`

Reads the absolute export path from `tuxonape,nfs-root`, waits for the APE
network device, assigns the fixed private address, and mounts the root through
the project NFSv3 ports. It requires an executable `/sbin/init` before moving
`/dev`, `/proc`, and `/sys` and executing BusyBox `switch_root`. Missing or
invalid policy, unavailable networking or NFS, and an invalid root all execute
the initramfs `/sbin/init` instead. A pseudofs move failure restores completed moves in reverse order and unmounts the export before invoking local init. A failed restoration stops the handoff. There is no fallback after
`exec switch_root`. Environment overrides exist only for the
hardware-free policy test.

<a id="make-nfsroot-initramfs"></a>
### `make-nfsroot-initramfs.sh`

Copies the configured Buildroot CPIO archive and appends `nfsroot-init` as
the archive's executable `/init`. `BUILDROOT_OUT` selects an alternate
Buildroot output. The source archive is never modified.

## Stable Dropbear identity

<a id="post-buildsh-generate_key"></a>
### `post-build.sh generate_key()`

Creates one persistent Dropbear key only when the requested destination is
missing or empty. Inputs are the key algorithm and destination path. It writes
through a mode-0600 temporary file and atomically renames it; traps remove
partial files on interruption. The caller then installs the retained ECDSA key
into the target filesystem and disables delayed runtime key generation.
