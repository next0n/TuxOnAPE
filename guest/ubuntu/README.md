<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Ubuntu Userspace

This directory pins and provisions the Ubuntu Base `armhf` root used by the
Cortex-A9 as a direct kernel NFS root. Ubuntu is a supported guest
configuration independent of Buildroot: the kernel configures the private
link from its command line, mounts the exported tree as `/`, and starts
Ubuntu's `/sbin/init` without loading an initramfs.

## Source layout

- `version.env` pins the Ubuntu Base series, release, architecture, digest,
  and Ubuntu archive snapshot used for package provisioning.
- `fetch.sh` verifies Ubuntu's signed checksum list and downloads the archive.
- `prepare.sh` preserves numeric ownership, installs systemd and OpenSSH, and
  configures `eth0` and an `hvc0` getty for TuxOnAPE. It records the snapshot
  and complete resolved package set under `/usr/share/tuxonape/`. Its small
  getty unit opens the console directly instead of depending on udev
  device-unit synthesis.

Provisioning requires root because a multi-user filesystem contains files
owned by several numeric UIDs and GIDs. Runtime root access is also required
to export that tree with its ownership intact. These privileges apply to the
host preparation and NFS server; attaching to the console and using guest SSH
remain unprivileged.

The minimal Ubuntu Base archive omits a CA bundle. Provisioning temporarily
copies the host's `/etc/ssl/certs/ca-certificates.crt` into the staging tree so
APT can authenticate the official snapshot service; the signed
`ca-certificates` package then manages the guest copy.

## Upstream source maintenance

To refresh the Ubuntu packages deliberately, advance `UBUNTU_APT_SNAPSHOT` in
`version.env`, stop the guest, and back up its root. Run
`make clean-ubuntu && make ubuntu-rootfs`. Normal `make ubuntu` and `make ubuntu-rootfs`
reuse a completed tree, preserving installed packages and user files across
builds and restarts. A root without provisioning information and a package
manifest is treated as incomplete and kept as a backup if provisioning
succeeds on retry. `clean-ubuntu` covers the default root. Keep or remove
custom output trees explicitly.
Rebuilding an old snapshot remains
subject to the upstream snapshot service's retention policy; the generated
package manifest records exactly what was resolved when the tree was prepared.
Update the pin summary in [Building and Configuration](../../docs/guides/building.md#reproducibility-and-verification).

<a id="fetch-ubuntu-base"></a>
### Fetch and authenticate Ubuntu Base

`guest/ubuntu/fetch.sh` reads the pinned release, architecture, and digest from
`guest/ubuntu/version.env`. It accepts optional `UBUNTU_BASE_DL` and
`UBUNTU_ARCHIVE_KEYRING` environment overrides, downloads the archive and its
signed checksum list into the build tree, verifies the Ubuntu archive
signature, and requires both the signed and project-pinned SHA-256 values to
match. Existing authenticated downloads are reused, while invalid cached data
is preserved and reported rather than silently replaced. It prints the authenticated archive path and returns nonzero without
publishing a replacement archive when authentication or download fails.

<a id="ubuntu-image-manifest"></a>
### Record reproducible image inputs

`guest/ubuntu/image-manifest.sh` accepts an optional output filename and the
documented source/output environment overrides. It verifies the pinned source
trees and provisioned build information, then atomically writes the project,
kernel, patch, toolchain, NFS server, Ubuntu release, snapshot, package, and
artifact identities and hashes. It returns nonzero rather than writing a
partial manifest when a source, artifact, or provisioned input is missing or
inconsistent.

## Kernel and runtime integration

Ubuntu 24.04's 32-bit glibc still uses the legacy futex syscall for some
untimed waits. The tracked A9 kernel therefore enables
`CONFIG_COMPAT_32BIT_TIME` in addition to systemd's normal cgroup, namespace,
inotify, and file-handle requirements.

Run `make ubuntu` and `./scripts/ape-linux start ubuntu`. This target does not
fetch or build Buildroot. The explicit `ape-linux start --nfs-root DIR buildroot`
form remains available when a fallback-capable recovery handoff is wanted.
Complete preparation, operation, and verification instructions are in the
[NFS Storage and Root Filesystems guide](../../docs/guides/nfs.md#ubuntu-over-nfs).
