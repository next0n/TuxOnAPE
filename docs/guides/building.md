<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Building and Configuration

Choose a userspace configuration before building. Both configurations
need the pinned Linux source; Buildroot needs its pinned upstream tree, while
Ubuntu needs the pinned Ubuntu Base archive and project-local UNFS3 server.
Install the [host packages and matching kernel build tree](getting-started.md#host-requirements)
before running the complete profile targets. Run Make as your ordinary host
user. The Ubuntu provisioner requests sudo when it needs to create the root
filesystem.

Use a checkout whose resolved path contains no whitespace. The build and
deployment commands check the resolved path before loading project
configuration or modifying build or guest resources.

For the default Buildroot configuration:

```sh
make -j2 buildroot
```

For the independent Ubuntu configuration:

```sh
make -j2 ubuntu
```

The `ubuntu` target builds the host components, A9 Boot Monitor, DTB, kernel,
project-local NFS Server, and provisioned Ubuntu NFS root. It deliberately
omits Buildroot and the recovery initramfs.

## Top-level targets

Build both complete configurations, diagnostics, and host test helpers:

```sh
make -j2 all
```

Documentation is optional and is not included in `all`. To build everything
including HTML documentation, use `make -j2 all docs` after installing the
[Documentation Build Dependencies](../README.md#dependencies-and-build).

CPU-count parallelism can exceed the available memory during Linux or
Buildroot compilation. Start with `-j2` and retry the same target with
`-j1` if necessary. The top-level job limit also applies to the kernel and
Buildroot sub-builds.

The main target groups are:

| Target | Result |
|---|---|
| `all` | Both complete configurations, diagnostic guest, and test helpers |
| `buildroot` (default) | Complete runnable Buildroot configuration, including host, recovery archive, and manifest |
| `host` | APE KMD, `apectl`, and project-local UNFS3 |
| `diagnostic` | Host components, monitor, DTB, A9 Linux, diagnostic initramfs, and probes |
| `kernel` | A9 Linux kernel only |
| `buildroot-rootfs` | Buildroot initramfs only |
| `ubuntu-rootfs` | Reuse a completed Ubuntu root or fetch inputs and provision a missing or incomplete one |
| `ubuntu` | Build the direct-NFS Ubuntu configuration required by `ape-linux start ubuntu`; no Buildroot dependency |
| `docs` | Generate HTML documentation from the current sources and retained verification results; see [Documentation Build](../README.md#dependencies-and-build) for dependencies and commands |

`host-module`, `host-tools`, `host-test-tools`, `unfs3`, `monitor`, `dtb`, `diagnostic-probes`, and
`diagnostic-rootfs` expose narrower component builds. Run `make help` for the
complete fetch, build, verification, and clean target list.

Missing pinned inputs are fetched by build and configuration targets.
Matching source checkouts are reused; unexpected revisions or local source
changes are preserved and reported as errors. Explicit `fetch-*` targets remain
useful for prefetching. For a rejected kernel checkout, see
[Patch application and recovery](../../guest/kernel/README.md#patch-application-and-recovery).

`buildroot-manifest` and `ubuntu-manifest` build the corresponding artifacts
before recording identities. `make buildroot-rootfs` builds only the Buildroot
rootfs; `make ubuntu-rootfs` provisions or reuses only the Ubuntu root.
For Ubuntu persistence and explicit replacement, see
[NFS Storage and Root Filesystems — Ubuntu over NFS](nfs.md#ubuntu-over-nfs).

## Artifacts

| Component | Output |
|---|---|
| APE KMD | `build/host/module/ape_linux_host.ko` |
| APE Service `apectl` process | `build/host/tools/apectl` |
| A9 Boot Monitor | `build/guest/monitor/monitor.bin` |
| A9 Linux | `build/linux-6.12/arch/arm/boot/zImage` |
| Guest DTB | `build/guest/dtb/tegra210-ape.dtb` |
| Buildroot initramfs | `build/buildroot/images/rootfs.cpio` |
| Ubuntu NFS root | `build/ubuntu-rootfs/` |
| Buildroot image manifest | `build/ape-image-manifest.txt` |
| Ubuntu image manifest | `build/ape-image-manifest-ubuntu.txt` |

Generated artifacts remain under `build/`; the source tree does not receive
object files.

The host module build and clean commands take the same lock beside the
resolved output directory. The build holds it from source staging through
compilation. It resolves `KDIR` once and uses that directory for both
compilation and cache identity. Keep the selected kernel build tree stable
until compilation finishes. When the kernel context changes, the build must
remove the previous objects before committing the new identity. Failed
removal or publication aborts the build.

UNFS3 build and clean also share a lock beside their output directory. The
build snapshots the selected source revision before recording it in the cache.

Use a dedicated directory for each build output, separate from source trees
and other outputs. The host module and UNFS3 builds accept aliases to their
output directories and record ownership in `.tuxonape-build-output`. Their
clean commands check the resolved destination and its owner before removing
the directory. Existing default caches with the expected layout are accepted
and marked on the next build. For an older custom cache without a marker,
select a new, empty output directory and keep the old directory for inspection.

The fixed documentation, guest kernel, Buildroot, and recovery cleanup paths
reject redirected destinations. Host tools, the boot monitor, the device tree,
and diagnostic cleanup remove their named artifacts from the selected output.
Diagnostic probe build and cleanup require a real `probes/` directory under the
resolved output root. Manifest cleanup also rejects a redirected `build/`
directory. Buildroot's post-build hook checks the guest configuration paths
before updating Dropbear keys and startup policy. The host module and UNFS3
builds also check nested working and installation directories before handing
them to the underlying build tools.

## Kernel and Buildroot configuration

```sh
make kernel-menuconfig
make buildroot-menuconfig
```

Each menu starts from the tracked minimal configuration and saves the resulting
minimal configuration back into the source tree without committing it. The
matching `kernel-defconfig` and `buildroot-defconfig` targets discard output
tree configuration drift and reconstruct `.config` from the tracked input.

## Source preparation scripts

| Entry points | Caller and responsibility |
|---|---|
| [Kernel fetch](../../guest/kernel/fetch.sh), [Buildroot fetch](../../guest/buildroot/fetch.sh), [UNFS3 fetch](../../host/unfs3/fetch.sh) | The corresponding fetch targets select and validate pinned Git sources. |
| [Ubuntu fetch](../../guest/ubuntu/fetch.sh) | Ubuntu provisioning retrieves or reuses the pinned archive and verifies it against signed checksums. Completed roots can be reused without fetching the archive. |
| [Kernel configuration](../../guest/kernel/configure.sh), [Buildroot configuration](../../guest/buildroot/configure.sh) | The configuration targets open the respective configuration tools using the project inputs. |
| [Kernel patches](../../guest/kernel/apply-patches.sh) | The kernel build and configuration scripts check and apply the tracked patch series. |
| [Pinned source helper](../../scripts/lib/pinned-source.sh) | Git source fetchers share revision and checkout validation. |

## Reproducibility and verification

Source revisions are recorded in `guest/versions.env`,
`guest/ubuntu/version.env`, and `host/unfs3/version.env`. The currently
supported inputs are:

| Input | Upstream | Reference | Pinned identity |
|---|---|---|---|
| Guest Linux | [Linux stable tree](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git) | `v6.12.112` | commit `7aba70ab2e8d8ab3cd45abcaa15e1119a00dc42a` |
| Buildroot | [Buildroot Git](https://gitlab.com/buildroot.org/buildroot.git) | `2025.02.18` | commit `d030e36bbc9669230c015be971b14b6e062cfdde` |
| UNFS3 | [UNFS3 Git](https://github.com/unfs3/unfs3.git) | `unfs3-0.11.0` | commit `ec1660ba33c80d5c67131e163e68834c1a10e243` |
| Ubuntu Base | [Ubuntu Base releases](https://cdimage.ubuntu.com/ubuntu-base/releases/noble/release/) | 24.04.5 `armhf` | archive SHA-256 `4fcee4d278f1c5232e085a021a85e4c6cef3853557a88d98ff380b5e5d5841bb` |
| Ubuntu packages | [Ubuntu archive snapshots](https://snapshot.ubuntu.com/) | Noble | `20261025T000000Z` |

The environment files are authoritative if this summary changes. Fetch
scripts verify Git commits or the signed Ubuntu checksum list before use.
Ubuntu provisioning
uses the dated official archive snapshot recorded beside the pinned Base-image
digest and writes the complete resolved package list to
`build/ubuntu-rootfs/usr/share/tuxonape/packages.manifest`.

Each runtime profile has a separate image manifest recording its sources,
configuration, patches, toolchain, and artifact hashes. `make buildroot` writes
the Buildroot manifest and `make ubuntu` writes the Ubuntu manifest.

Use `make verify-sources` to fetch and validate the pinned Linux, Buildroot,
and UNFS3 source trees. This covers the complete checkout, including Buildroot
when your runtime profile is Ubuntu. For test commands and report updates, see
the [Test Execution Guide](../../tests/README.md#test-execution-guide).

For changing the pinned inputs, see the source maintenance notes for
[UNFS3](../../host/README.md#unfs3-source-maintenance),
[Linux and Buildroot](../../guest/README.md#upstream-source-maintenance), and
[Ubuntu](../../guest/ubuntu/README.md#upstream-source-maintenance).

<a id="rebuilding-after-guest-abi-changes"></a>

## Incremental builds

Builds are incremental by default. The first build creates missing outputs.
Later invocations of the same profile target rebuild changed inputs and
reuse existing outputs.

Stop any running guest before refreshing its artifacts, especially when it
uses the Buildroot NFS root. Rerun the same profile target as your ordinary
host user to keep the host and guest artifacts and image manifest in sync.
The kernel build refreshes its configuration from `guest/kernel/ape.config`
and reuses up-to-date objects.

Buildroot picks up changes to the root filesystem overlay and post-build
script on the next build. Ubuntu reuses a completed writable NFS root even
when the kernel is rebuilt or the provisioning pins change. A failed initial
provisioning can be retried with the same build command.

If a source pin or an existing kernel patch changes, the fetcher may reject
the old checkout. Inspect the reported changes and move the rejected source
directory aside to preserve local work. The next complete profile build fetches
the expected revision. See
[Patch application and recovery](../../guest/kernel/README.md#patch-application-and-recovery)
for kernel-specific details.

## Clean builds

Stop the guest, run `make clean`, then build the profile you need. For example:

```sh
make clean && make -j2 buildroot
```

Use `ubuntu` or `all` in the second command as appropriate. Cleanup removes
the compiled outputs and generated images, including the A9 kernel, Buildroot
output tree, and Ubuntu NFS root. It keeps pinned sources, downloads, and
verification reports. Stop the guest and back up any changes in
`build/buildroot/target` or `build/ubuntu-rootfs` before cleaning. Removing
the Ubuntu root requests sudo because the guest files have numeric owners.
`distclean` is an alias for `clean`.

To clear only one output, use `clean-host`, `clean-kernel`, `clean-buildroot`,
or `clean-ubuntu`, then rerun the profile build. A fresh Buildroot output
is useful after changing the toolchain or removing packages. `clean-ubuntu`
removes the default Ubuntu rootfs and its image manifest. The A9 kernel is
shared with Buildroot and has its own `clean-kernel` target. See
[Ubuntu over NFS](nfs.md#ubuntu-over-nfs) for replacement steps.
