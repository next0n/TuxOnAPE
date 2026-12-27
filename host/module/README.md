<!-- SPDX-License-Identifier: GPL-2.0-only -->

# APE KMD

This directory contains the out-of-tree kernel-mode driver that owns the
NVIDIA Tegra X1 (T210) APE hardware on behalf of the APE Service. Its state,
allocation, clock, reset, and mailbox design is documented in
[Host APE Kernel Driver Architecture](../../docs/architecture/ape-kmd.md#host-ape-kernel-driver).

## Source layout

- `ape_linux_host.c` implements platform probing, exclusive device ownership,
  DMA API allocation backed by the Tegra SMMU, dma-buf export, boot/reset,
  clocks, and mailbox
  delivery.
- `tegra_bwmgr_compat.h` supplies the narrow downstream Tegra bandwidth-manager
  declaration missing from the prepared L4T module headers.
- `Kbuild` and `Makefile` provide the external-module build entry points.

The public ioctl ABI is defined in `../../include/uapi/ape_linux.h`; shared
transport contracts are indexed by
[Host–Guest Shared ABI Architecture](../../docs/architecture/shared-abi.md#hostguest-shared-abi).

## Build and load

Build from the repository root:

```sh
make host-module
```

The wrapper stages Kbuild links under `build/host/module/` because Linux 4.9
does not provide a separate external-module output option. The running kernel
must match `/lib/modules/$(uname -r)/build`, including generated headers and
`Module.symvers`.

The normal `scripts/ape-linux start` path loads the module with the selected
clock and memory policy. For a manual development load, first synchronize new
sources and binaries and ensure NVIDIA's mutually exclusive `nvadsp` driver is
not bound:

```sh
sync
sudo insmod build/host/module/ape_linux_host.ko
```

## Verification

`tests/ape-driver-fault-test.sh` covers malformed ioctls, allocation policy,
and bounds. `tests/ape-hardware-stress.sh` covers mailbox delivery,
event-copy retry, DMA-buf lifetime, stop/reopen, and clean removal on hardware.
See the [Test Execution Guide](../../tests/README.md#system-test-commands)
for prerequisites and guarded invocation.
