<!-- SPDX-License-Identifier: BSD-3-Clause -->

<a id="guest-ubuntu-userspace-implementation"></a>
# Guest Ubuntu Userspace

These entry points realize the provisioning and runtime contracts named by the
[Guest Ubuntu Userspace Architecture](../architecture/ubuntu-userspace.md#guest-ubuntu-userspace).
They are command and filesystem interfaces rather than a C API. Incidental
shell helpers remain implementation details.

<a id="prepare-ubuntu-rootfs"></a>
## Provision and publish the NFS root

`guest/ubuntu/prepare.sh` accepts optional `UBUNTU_BASE_DL` and
`UBUNTU_ROOTFS_OUT` environment overrides,
preserved across sudo. A root containing both provisioning metadata and
a package manifest is complete and is reused. The recorded fingerprint
describes the provisioning inputs. Kernel changes and new pins do not
require replacing the root. Reuse skips fetching the Ubuntu Base archive.
Metadata checks can request sudo if the existing directories are protected.

Provisioning a missing or incomplete root requires root privileges to preserve
numeric owners, modes, ACLs, extended attributes, and device metadata and
to mount the staging tree's chroot inputs.

The script expands the authenticated Ubuntu Base archive into a temporary
staging tree, installs packages from the pinned Ubuntu snapshot, and provisions
systemd-networkd, systemd-resolved, OpenSSH, and the `hvc0` getty. It records a
package manifest and build inputs under `/usr/share/tuxonape`, requires the package query to succeed before publication, validates
root-owned system paths, and unmounts all staging mounts. The published root
is searchable and its provisioning metadata is readable by the build user.
The rename that publishes the new root is the commit boundary. The provisioner
keeps an incomplete tree as a backup after publication. If publication fails,
it attempts to restore the displaced tree and reports its retained location if
recovery fails. The archive is rechecked against its pinned digest before
extraction.

`make clean-ubuntu` invokes `prepare.sh --clean` and removes the Ubuntu image
manifest after the root is removed. Cleanup targets the default root, shares
the provisioning lock, refuses redirected paths or a running APE Service, and
requires confirmation that the tree has no local mounts. It requests sudo to
remove guest-owned files. Stop other NFS exports of the tree and back up any
guest data before invoking it. Previous backups and downloads are kept.

Each provisioning attempt creates a unique staging directory. Cleanup
and provisioning run in a private mount namespace so staging bind mounts
cannot survive on the host if the provisioning processes are killed.
Cleanup defers repeated termination signals and
consults the live mount table and detaches the known staging mounts in
child-first order, including a bind completed immediately before cancellation.
Publication and recursive removal require confirmed absence of mounts at or
beneath the affected tree. If inspection or detachment fails, the script
reports the preserved path. It restores a displaced root independently of
staging mount cleanup.

<a id="ubuntu-runtime-policy"></a>
## Runtime service policy

The provisioned standard `/sbin/init` starts systemd as PID 1. The generated
`10-ape.network` unit retains the private-link address and installs the host
gateway and DNS policy; the enabled networkd and resolved units reconcile this
policy after the kernel's NFS-root configuration. `tuxonape-getty.service`
provides the `hvc0` login, and the enabled OpenSSH unit provides private-link
SSH. The development image deliberately permits an empty root password and is
not a security boundary.

Inputs are the files installed by the provisioning step and the standard Guest
Linux console and network devices. Successful output is a multi-user Ubuntu
environment; individual unit failures are reported through systemd and remain
observable from the host console.

For archive authentication and image manifests, see the
[Ubuntu Source Guide](../../guest/ubuntu/README.md#upstream-source-maintenance).
