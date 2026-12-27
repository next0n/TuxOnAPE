<!-- SPDX-License-Identifier: BSD-3-Clause -->

# TuxOnAPE

TuxOnAPE runs a fully independent ARMv7 Linux system on the Cortex-A9 hidden
inside the NVIDIA Tegra X1 (T210) Audio Processing Engine (APE). Unlike
conventional ADSP firmware, it runs a complete Linux kernel with userspace
applications, networking, and an interactive console. The Cortex-A57 host
Linux manages the A9's memory, boot process, clocks, and communication through
shared memory.

```mermaid
flowchart LR
    subgraph T210["NVIDIA Tegra X1 (T210)"]
        direction LR

        subgraph HOST["Host — Cortex-A57"]
            direction TB
            HL["Linux"]
            HS["Host Services"]
            HL --- HS
        end

        subgraph APE["APE — Cortex-A9"]
            direction TB
            AS["Userspace Applications"]
            AL["Independent ARMv7 Linux"]
            AS --- AL
        end

        HOST <-->|"Shared Memory & IPC"| APE
    end

    style HOST fill:#e8efff,stroke:#5877a8,color:#202b40
    style APE fill:#e8f5e9,stroke:#4c9564,color:#203a28
```

TuxOnAPE replaces NVIDIA's nvadsp driver with the out-of-tree Host APE Kernel
Driver (`ape_linux_host.ko`, also called APE KMD by the implementation), which
allocates configurable guest RAM from host memory and maps it into a
contiguous A9 address range through the Tegra System Memory Management Unit
(SMMU). It also sets the boot-time clocks and controls reset. The userspace
Host APE Service loads guest images and handles lifecycle, console, and
networking. Both drivers require exclusive ownership of the ADSP platform
device.

The hardware-tested guest kernel is Linux 6.12.112. Two supported userspace
configurations are available: a self-contained Buildroot 2025.02.18
BusyBox/uClibc initramfs and an Ubuntu Base `armhf` system mounted directly by
the kernel over NFS. Together they provide:

- an early console and reconnectable interactive `hvc0` terminal;
- shared-memory Ethernet with automatic private addressing and optional NAT;
- guest reboot with the host service and console retained, plus orderly poweroff
  with a bounded forced-reset fallback;
- host wall-clock, entropy, and optional NFSv3 development services;
- direct Ubuntu NFS root without a Buildroot dependency, plus an explicit
  recovery-mediated NFS-root path for Buildroot or custom roots;
- persisted Linux oops and panic reports; and
- guarded hardware, transport, lifecycle, and fault-injection tests.

This is a development system, not an isolation boundary. The default guest
permits root SSH with an empty password, and the Host APE Service has privileged
access to APE reset, clocks, DMA, and registers.

<div hidden style="display: none">
@subpage guides_documentation "Guides"
@subpage architecture_system "Architecture"
@subpage verification_documentation "Verification"
@subpage api_reference "Code Reference"
@subpage developer_reference "Development Reference"
@subpage repository_licensing "Repository licensing"
</div>

## Getting started

See [Getting Started](docs/guides/getting-started.md#getting-started) for packages,
hardware precautions, and the complete first-boot procedure.

## Architecture

The [Architecture](docs/architecture/system.md#architecture)
contains the deployment view, feature sequences, ownership model, and
traceability from system behavior to components, code, and tests.

## Documentation

Documentation follows a lightweight, SPICE-inspired approach, connecting system
architecture, implementation, verification, and test evidence. See
the [Documentation Approach](docs/documentation-style.md#documentation-approach)
for details.

Generating the HTML documentation requires Doxygen and Graphviz. See
[Documentation Build](docs/README.md#dependencies-and-build) for the package
installation command, then run `make docs`.

- [Test Execution Guide](tests/README.md#test-execution-guide) covers running
  tests and updating reports. The [System Verification Design](docs/verification/system.md#system-verification-design)
  explains what the tests verify.
- [Verification](docs/verification/README.md#tested-baseline) records the last
  full verification run and later focused results.
- [Host Source Guide](host/README.md#host-source-guide) and
  [Guest Source Guide](guest/README.md#guest-source-guide) orient contributors.

## Repository layout

```text
docs/          architecture, guides, and generated-documentation support
include/       shared transport and userspace ABI headers
host/          Host APE Service, Host APE Kernel Driver, and Host NFS Server build
guest/         Guest Boot Monitor, DT, kernel patches, Buildroot, and Ubuntu policy
diagnostic/    bare-metal probes and small diagnostic initramfs
scripts/       high-level A9 lifecycle command
tests/         static and hardware regression tests
external/      ignored pinned upstream shallow clones
build/         ignored generated output
run/           persistent logs and convenience console symlink
```

Generated component artifacts stay under `build/`; volatile installed-service
state is kept under `/run/tuxonape`.

## Licensing

Project-authored non-kernel code is generally BSD-3-Clause. The host kernel
module and guest Linux changes are GPL-2.0-only. Upstream Linux, Buildroot,
UNFS3, and rootfs packages retain their own licenses. See the
[repository licensing policy](LICENSES/README.md#repository-licensing) for details.

## Author

TuxOnAPE is authored by
[Arto Merilainen](mailto:arto.merilainen@gmail.com).

## Project provenance

I developed and tested TuxOnAPE on my own Jetson Nano, using publicly
available documentation and source code, with assistance from my personal
Codex account. TuxOnAPE is an independent project. NVIDIA does not sponsor
or support it.
