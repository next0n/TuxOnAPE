<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Buildroot Userspace

This directory contains the Buildroot configuration, rootfs overlay, and
post-build policy for the default self-contained A9 image. Runtime policy and NFS
integration are documented in
[Guest Buildroot Userspace Architecture](../../docs/architecture/a9-userspace.md#guest-buildroot-userspace).

## Source layout

- `ape_defconfig` is the minimal tracked Buildroot configuration.
- `rootfs-overlay/` supplies network, DNS, Dropbear, NFS, and sysctl policy.
- `post-build.sh` installs the persistent project-local Dropbear host key.
- `nfsroot-init` is the early recovery-to-NFS handoff policy.
- `make-nfsroot-initramfs.sh` adds that policy to a copy of the default CPIO.
- `fetch.sh`, `configure.sh`, and `build.sh` manage the pinned upstream tree
  and out-of-tree output.

## Build and configuration

```sh
make buildroot-rootfs
```

The ignored upstream clone lives under `external/buildroot`; output is under
`build/buildroot`, and downloads are cached in `build/buildroot-downloads`.
`BUILDROOT_SRC`, `BUILDROOT_OUT`, and `BUILDROOT_DL` may override those paths.
The resulting rootfs is `build/buildroot/images/rootfs.cpio`.
`make nfsroot-initramfs` produces the opt-in recovery image at
`build/guest/nfsroot/rootfs.cpio` without modifying the default archive.

Use `make buildroot-menuconfig` to update the tracked `ape_defconfig` and
`make buildroot-defconfig` to reconstruct the output configuration. An output
lock prevents configuration and build commands from modifying the same tree.

## Runtime policy

The APE Service inserts the initramfs range, private-link configuration,
optional NFS export, and shared-service locations into the guest DT. Guest
reboot reloads the same in-memory rootfs; only explicitly host-backed data such
as the development NFS share persists.

The optional NFS-root proof and its recovery behavior are documented in
[NFS Storage and Root Filesystems](../../docs/guides/nfs.md#buildroot-over-nfs).

The image intentionally permits blank-password root login on the private
development link. Do not expose it to an untrusted network. Use
[Getting Started](../../docs/guides/getting-started.md#getting-started) for the
first boot and [Operating the A9](../../docs/guides/operating.md#operating-the-a9)
plus [Networking and Remote Access](../../docs/guides/networking.md#networking-and-remote-access)
for console, SSH, and lifecycle procedures.
