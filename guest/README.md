<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Guest Source Guide

<a id="guest-software"></a>

This subtree contains the tracked monitor, device tree, kernel configuration
and patches, Buildroot policy, and image metadata needed to boot the guest on
the APE Cortex-A9. Their runtime decomposition is documented in the
[Architecture element catalogue](../docs/architecture/system.md#architectural-elements).

## Source layout

- `monitor/` contains the reset-stage A9 Boot Monitor.
- `dtb/` contains the minimal A9 platform device tree.
- `kernel/` contains the pinned-kernel fetch, configuration, build, and patch
  inputs.
- `buildroot/` contains the default Buildroot initramfs configuration and
  overlay used to produce the initramfs.
- `ubuntu/` pins and provisions the independent Ubuntu Base `armhf` direct
  NFS-root configuration.
- `image-manifest.sh`, `ubuntu/image-manifest.sh`, `verify-sources.sh`, and
  the version environment files pin and identify upstream inputs and resulting
  profile images.

Bare-metal probes and the small diagnostic initramfs are kept under
`../diagnostic/` rather than in either supported userspace configuration.

## Focused source guides

- [Guest Boot Monitor](monitor/README.md#a9-boot-monitor)
- [Guest Linux Kernel](kernel/README.md#a9-linux)
- [Guest Buildroot Userspace](buildroot/README.md#buildroot-userspace)
- [Guest Ubuntu Userspace](ubuntu/README.md#ubuntu-userspace)
- [Diagnostic Guest and Probes](../diagnostic/README.md#diagnostic-guest-and-probes)

## Build and focused checks

Build the default Buildroot configuration with:

```sh
make -j2 buildroot
```

Alternatively, build the independent direct-NFS Ubuntu configuration without
fetching or building Buildroot:

```sh
make -j2 ubuntu
```

Important artifacts are:

```text
build/guest/monitor/monitor.bin
build/guest/dtb/tegra210-ape.dtb
build/linux-6.12/arch/arm/boot/zImage
build/buildroot/images/rootfs.cpio
build/ape-image-manifest.txt
build/ape-image-manifest-ubuntu.txt
```

`make kernel` and `make buildroot-rootfs` rebuild individual upstream components.
The Ubuntu target's `ubuntu-rootfs` step downloads, verifies, and provisions
the Ubuntu tree and is deliberately not part of `buildroot` because initial provisioning needs
network access and root ownership preservation.
The matching `*-menuconfig` targets edit and save minimal tracked
configuration; `*-defconfig` reconstructs an output `.config` without opening
a menu. Output locks prevent configuration from racing an active build.

Component-specific checks are documented by the focused source guides. See
[Building and Configuration](../docs/guides/building.md#building-and-configuration)
for the complete build workflow, [Getting Started](../docs/guides/getting-started.md#getting-started)
for first boot, and the [Test Execution Guide](../tests/README.md#test-execution-guide)
for guarded hardware commands.

## Upstream source maintenance

- The component `fetch.sh` scripts read the pinned refs or archive identity,
  obtain and validate the inputs, and refuse to replace local source changes.
- `verify-sources.sh` checks the pinned revisions and tracked Linux patch
  result. It rejects unexpected modifications to the upstream trees.
- The Buildroot and Ubuntu `image-manifest.sh` scripts inventory prepared
  artifacts and their provenance. A missing required artifact fails manifest
  generation. The manifests describe the prepared images and inputs.

Update the ref and its matching commit in `versions.env` together when changing
the Linux or Buildroot pin. Test the new pin with a fresh upstream checkout
and preserve any local work in the old tree. For Linux, review the tracked
patch series against the new base and run `make check-patches`. For Buildroot,
rebuild the initramfs with the tracked defconfig and overlay.

Run `make verify-sources` to check the Linux, Buildroot, and UNFS3 revisions,
the complete tracked kernel patch result, and cleanliness of the upstream trees.
Update the pin summary in [Building and Configuration](../docs/guides/building.md#reproducibility-and-verification).
