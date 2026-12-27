<!-- SPDX-License-Identifier: BSD-3-Clause -->

# NFS Storage and Root Filesystems

TuxOnAPE supports three distinct NFS uses:

| Configuration | Guest root | Boot mechanism | Buildroot required |
|---|---|---|---|
| Development share | Buildroot initramfs | Mount host files at `/mnt/host` after boot | Yes |
| Buildroot/custom NFS root | Exported tree | Recovery initramfs validates and performs `switch_root` | Yes |
| Ubuntu | Exported Ubuntu tree | Kernel mounts NFS directly and starts systemd | No |

## Development NFS Share

TuxOnAPE can build and run a project-local UNFS3 server for an optional
host-backed development directory. Build the runnable guest and its bundled
UNFS3 server, then start it with an export:

```sh
make -j2 buildroot &&
  mkdir -p share &&
  ./scripts/ape-linux start --share "$PWD/share"
```

`ape-linux` resolves the export path before starting and rejects a missing
directory.

The A9 guest mounts the export at `/mnt/host` using NFSv3 over TCP. After
logging in to the guest, check that `/mnt/host` appears in `/proc/mounts`
and contains your exported files. The server binds to the private APE link,
survives an in-place guest reboot, and stops with the APE Service. No
persistent host `/etc/exports` or system NFS daemon configuration is required.

The export uses `no_root_squash` and is intended only as a development
convenience on the private link. It is neither a security boundary nor a
substitute for testing block-device semantics. The Buildroot initramfs remains
the active root filesystem in this mode.

See [Architecture — Development NFS Share](../architecture/system.md#development-nfs-share)
for the host/guest sequence and
[Verification — Time, Entropy, and NFS](../../tests/README.md#time-entropy-and-nfs)
for end-to-end coverage.

## Buildroot over NFS

An opt-in proof can use the existing Buildroot target tree as `/`. Build the
default Buildroot configuration and recovery archive, then start with the
target directory as the root export:

```sh
make -j2 buildroot &&
  ./scripts/ape-linux start --no-nat \
    --nfs-root "$PWD/build/buildroot/target" buildroot
```

`ape-linux` boots a recovery initramfs, not the exported filesystem
directly. Its `/init` configures guest `eth0`, mounts NFSv3 from the fixed private
host address, checks that `/sbin/init` is executable, and calls `switch_root`.
If policy, networking, mounting, or validation fails, it starts the local
Buildroot recovery userspace instead. `ape-linux status` identifies the
selected NFS-root export.

The Buildroot tree contains only the single-owner development filesystem, but
NFS-root mode uses the same root-owned server path as Ubuntu so that the
service has one predictable ownership model. `--share` remains an
unprivileged, invoking-user export. `--share` and `--nfs-root` cannot be used
together in one service instance.

The guarded hardware test starts and stops its own guest. Stop the manual
guest before running it:

```sh
./scripts/ape-linux stop &&
  make verify-case CASE=verification.nfs-root-handoff HARDWARE=1
```

See [Architecture — NFS-root Boot](../architecture/system.md#nfs-root-boot)
for the boot sequence.

## Ubuntu over NFS

The Ubuntu configuration is based on the official
[Ubuntu Base `armhf` archive](https://cdimage.ubuntu.com/ubuntu-base/releases/noble/release/).
The project pins its release and digest, verifies Ubuntu's signed checksum
list, then provisions systemd, OpenSSH, private-link networking, and an `hvc0`
serial getty:

```sh
make -j2 ubuntu &&
  ./scripts/ape-linux start ubuntu
```

Normal `make ubuntu` and `make ubuntu-rootfs` reuse a completed root, as
identified by its provisioning information and package manifest under
`usr/share/tuxonape/`. They keep installed packages and user files even when
the kernel or provisioning pins change. The image manifest records the
provisioning versions from the reused root. If metadata is protected, the
manifest command requests sudo to read it and writes the result as the
invoking user.

If either completion file is missing, the build retries provisioning. It
keeps the previous tree under `build/ubuntu-rootfs.previous.*/root` after
publication. After an interrupted or failed build, rerun the same command.
Provisioning uses private staging mounts. If a forced termination leaves an
unpublished `build/ubuntu-rootfs.tmp.*` directory, the retry uses a new one.

To replace a completed root, stop the guest and back up any data you want
to keep. Then run:

```sh
make clean-ubuntu && make -j2 ubuntu
```

`clean-ubuntu` removes the default root and its image manifest before the
next build. It keeps the A9 kernel, cached archive, and any earlier recovery
backups. `make ubuntu-rootfs` can provision just the root after cleaning.
Direct Ubuntu boot paths must contain neither whitespace nor commas.

Initial provisioning requests sudo to preserve numeric ownership, modes, and
device metadata. The Host APE Service runs the NFS-root server as root to
preserve those identities in the export. The server uses `no_root_squash` and
binds to the private APE link for development use.

The Ubuntu profile mounts the prepared tree directly as `/` over the private
TAP, with outbound NAT enabled by default. See
[Architecture — NFS-root Boot](../architecture/system.md#nfs-root-boot) for
the setup and handoff sequence.

This direct path deliberately has no local recovery fallback. A missing
server or unusable export leaves the kernel in its bounded NFS-root retries
and eventual mount failure, visible on the early console. Use `--no-nat` when
only the private host-to-A9 link is wanted. The explicit `--nfs-root DIR
buildroot` form retains the fallback-capable recovery flow for Buildroot or a
custom root; it is a separate configuration rather than an Ubuntu alias.

Attach to the early and systemd console with `./scripts/ape-linux console`, or
connect to `root@192.168.77.2` with SSH after networking starts. The prepared
development image deliberately permits an empty root password on the private
link. Stop the manual guest before running the guarded test:

```sh
./scripts/ape-linux stop &&
  make verify-case CASE=verification.ubuntu-nfs-root HARDWARE=1
```

The pinned input and provisioning policy live in `guest/ubuntu`; this guide is
the reference for NFS-specific setup and persistence. See
[Troubleshooting](troubleshooting.md#ubuntu-pid-1-fails-during-boot) for
early Ubuntu userspace failures.
