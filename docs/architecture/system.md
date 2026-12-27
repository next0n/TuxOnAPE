<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Architecture

This document describes the deployed system, component boundaries, ownership,
and runtime data flows. It intentionally does not duplicate field-level ABI
definitions: the headers under `include/` are authoritative for shared-memory
and ioctl layouts.

<a id="architecture-scope"></a>

## Host-managed A9 Linux

TuxOnAPE provides an independent A9 Linux system while the Cortex-A57 Linux
system remains the hardware and service owner. The system features below
are the roots of the project's architectural traceability.

Start with the [deployment view](#deployment-view) to see where the host,
guest, and hardware fit together. The [component context](#component-context)
and [interfaces](#interfaces) identify responsibilities and boundaries.
For a walkthrough of boot, lifecycle, or data flow, go to
[Dynamic Architecture](#dynamic-architecture) and follow the feature links
to component design, code, and verification.

<div hidden style="display: none">
@subpage architecture_ape_service "Host APE Service"
@subpage architecture_ape_kmd "Host APE Kernel Driver"
@subpage architecture_a9_boot_monitor "Guest Boot Monitor"
@subpage architecture_a9_linux "Guest Linux Drivers"
@subpage architecture_a9_userspace "Guest Buildroot Userspace"
@subpage architecture_ubuntu_userspace "Guest Ubuntu Userspace"
@subpage architecture_shared_abi "Host–Guest Shared ABI"
@subpage architecture_host_nfs_server "Host NFS Server"
@subpage architecture_linux_kernel "Linux Kernel"
</div>

## Static architecture

The static architecture identifies the system boundary, deployed software and
hardware, component responsibilities, and interfaces. Runtime ordering and
feature collaboration are described separately under
[Dynamic Architecture](#dynamic-architecture).

### Hardware model

TuxOnAPE behaves somewhat like a small host-managed virtual machine. The
Cortex-A57 host allocates memory, loads the guest images, controls execution,
and provides console, network, time, entropy, and file-sharing services. It is
not a conventional virtual machine, however: the A9 executes directly on a
physical Cortex-A9 without a hypervisor or trap-and-emulate layer.

```mermaid
flowchart LR
    subgraph Host["Host (Cortex-A57)"]
        direction TB
        subgraph HostUserspace[Host userspace]
            Service[Host APE Service]
        end
        subgraph HostKernel[Host Linux Kernel]
            KMD[Host APE Kernel Driver]
        end
        DRAM[Host DRAM pages]
        Service -->|<i>APE ioctl ABI</i>| KMD
        Service <-->|<i>dma-buf userspace ABI</i>| DRAM
    end

    subgraph Fabric["NVIDIA Tegra X1 (T210) host-owned resources"]
        direction TB
        Control[APE control<br/>clocks · reset · EVP]
        Mailbox[AMISC mailboxes<br/>and interrupts]
        SMMU[Tegra SMMU]
    end

    subgraph APE[APE subsystem]
        direction TB
        A9[Physical Cortex-A9]
        Guest[Guest Boot Monitor<br/>Guest Linux Kernel · selected userspace]
        AGIC[APE AGIC]
        A9 --> Guest
        AGIC --> A9
    end

    KMD -->|<i>APE register and reset interfaces</i>| Control --> A9
    Guest -->|<i>A9-to-host mailbox</i>| Mailbox -->|<i>generic IRQ API</i>| KMD
    KMD -->|<i>host-to-A9 mailbox</i>| Mailbox -->|<i>APE AGIC interrupt 33</i>| AGIC
    KMD -.->|<i>DMA API and device DMA operations</i>| SMMU
    DRAM -->|<i>host page backing</i>| SMMU -->|<i>contiguous A9 IOVA</i>| Guest
```

The Tegra SMMU restricts the A9 to explicitly mapped host memory and presents
scattered host pages as one contiguous A9-visible address range. It does not
provide a recoverable VM-style fault path: an access outside that mapping
cannot be trapped by the host and serviced by mapping memory or emulating a
device. The A9 instead observes a failed access or an abort. Physical devices
therefore cannot simply be exposed through trap-and-emulate; TuxOnAPE's
guest services are deliberately implemented with shared DRAM and mailbox
doorbells while physical-resource ownership remains with the host.

The A9 owns its CPU state. The host owns physical resources and prepares the
execution environment described in [Boot and image handoff](#boot-and-image-handoff).
[Doorbell delivery](#doorbell-delivery) describes how the two CPUs signal
changes to shared state.

#### Hardware–software interfaces

Three project components establish hardware–software interfaces at different
points in the A9 lifetime. These are architectural boundaries rather than
additional deployable components:

| Interface | Project owner | Design contract |
|---|---|---|
| APE execution control | Host APE Kernel Driver | [Boot and reset control](ape-kmd.md#boot-and-reset-control) |
| APE clock and bandwidth control | Host APE Kernel Driver | [Clock and reset contract](ape-kmd.md#clock-and-reset-contract) |
| A9-visible memory | Host APE Kernel Driver | [A9 memory allocation](ape-kmd.md#a9-memory-allocation) |
| Reset-stage CPU state | Guest Boot Monitor | [Reset-entry contract](a9-boot-monitor.md#reset-entry-contract) |
| Guest-to-host notification | Host APE Kernel Driver and Guest Boot Monitor or Guest Linux Drivers | [Mailbox hardware contract](ape-kmd.md#hardwaresoftware-interface) and [Shared ABI publication](shared-abi.md#publication-and-notifications) |
| Host-to-guest notification | Host APE Kernel Driver and Guest Linux Drivers | [Guest doorbell dispatch](a9-linux.md#doorbell-dispatch) and [Shared ABI publication](shared-abi.md#publication-and-notifications) |

The ordered resource, barrier, reset-release, interrupt, and teardown contracts
are defined by [Host APE Kernel Driver — Hardware–Software Interface](ape-kmd.md#hardwaresoftware-interface),
[Guest Boot Monitor — Hardware–Software Interface](a9-boot-monitor.md#hardwaresoftware-interface),
and [Guest Linux Drivers — Hardware–Software Interface](a9-linux.md#hardwaresoftware-interface).
The Host APE Service consumes the resulting project interfaces and does not
program these hardware resources directly.

#### External references

The hardware specification is the Tegra X1 TRM, supplemented by Arm
architecture documentation for the Cortex-A9 and GIC. The Jetson BSP defines
how Linux exposes those resources. Project contracts define how TuxOnAPE
uses them, and board tests record the behavior observed on the Jetson Nano.

- [NVIDIA Tegra X1 Technical Reference Manual](https://developer.nvidia.com/embedded/dlc/tegra-x1-technical-reference-manual),
  document **DP-07225-001, revision 1.3p**. The most relevant parts are
  Section 2.2, *APE Address Map*; Section 2.3, *Available DRAM Address
  Ranges*; Section 2.4, *SMMU MC Client Address Ranges*; Chapter 23, *Audio
  Processing Engine*; Sections 23.1.6–23.1.9 on AMC, ABRIDGE, AGIC, and
  AMISC; and Section 23.2.1.5, *Boot Sequence*. The manual is also available
  through the [NVIDIA Jetson Download Center](https://developer.nvidia.com/embedded/downloads).
The following sections specify the hardware.

| Contract | TRM evidence |
|---|---|
| APE addresses and DMA clients | Section 2.2, Table 2 places AMISC, ABRIDGE, AMC, and AGIC at `0x702ec000`, `0x702ee000`, `0x702ef000`, and `0x702f8000` respectively. Its DRAM2 window spans `0x70300000` through `0xffffffff` and includes the project's `0x80000000` IOVA. Section 2.3, Table 4 identifies `csr_aper` and `csw_apew` as 32-bit clients in the `ape` software group. Section 2.4 defines the 32-bit client aperture. TuxOnAPE selects the fixed address through the BSP DMA path. |
| Clocks, reset, and entry | Section 23.1.7 describes the shared first-level clock for ABRIDGE and ACONNECT. Section 23.2.1.5 places CAR clock enablement and fabric reset release before configuring the interrupt route, loading code in DRAM, and programming the AMC EVP. ADSP reset is released last. Sections 23.3.12.8–23.3.12.23 define the vector words at AMC offsets `0x700`–`0x71c` and handler addresses at `0x720`–`0x73c`. |
| AGIC and mailbox | Section 23.1.8 distinguishes the system interrupt interface from the ADSP interface. Section 23.1.8.1, Table 117 assigns mailbox-full inputs 0–3 to level-sensitive hardware IDs 32–35. Section 23.1.8.3 describes target selection and enablement. Sections 23.3.17.1 and 23.3.17.21 place the distributor and CPU interface at AGIC offsets `0x1000` and `0x2000`. Sections 23.3.17.5–23.3.17.12 define the distributor setup and recovery registers. Sections 23.3.17.24–23.3.17.25 define interrupt acknowledgement and completion registers. Section 23.3.21.23 places the four AMISC mailbox words at `0x58`–`0x67`. Bit 31 is the tag, bits 30:0 carry data, and the reset value is zero. |

The following software integration paths are relative to the
[public Jetson Linux R32.7.1 BSP source archive](https://developer.nvidia.com/embedded/linux-tegra-r3271).

| Contract | BSP evidence |
|---|---|
| Fixed DMA address | `kernel/kernel-4.9/arch/arm64/include/asm/dma-mapping.h` dispatches `dma_alloc_at_coherent()` to the DMA operations. `kernel/kernel-4.9/drivers/iommu/dma-iommu.c`, in `iommu_dma_alloc()`, frees the IOVA and fails if allocation returns an address other than the requested one. |
| Device Tree binding and translation context | The `nvidia,tegra210-adsp` node in `hardware/nvidia/soc/t210/kernel-dts/tegra210-soc/tegra210-soc-base.dtsi` declares AMC, AMISC and ABRIDGE in platform resource order and selects `TEGRA_SWGROUP_APE` and `TEGRA_IOMMU_GROUP_APE`. `kernel/kernel-4.9/drivers/memory/tegra/tegra210.c` assigns the APE memory clients to the APE software group. The node's stock ADSP OS region starts at `0x80300000`. The `0x80000000` guest allocation is TuxOnAPE policy. |
| Clock and reset resources | The ADSP node declares five clocks and `adspall` (`TEGRA210_RST_ADSP`). Its `nvidia,adsp-evp-base` entry covers 64 bytes at `0x702ef700`, matching the AMC vector and handler words. In `kernel/kernel-4.9/drivers/clk/tegra/`, `clk-tegra-shared.c` associates the `adsp.cpu.abus` vote with the `abus` shared bus and the `aclk` client. `clk-tegra-periph.c` defines the `adsp_neon` gate sourced from `aclk`. TuxOnAPE inherits the prepared fabric. The BSP `ape` clock table in `kernel/kernel-4.9/drivers/soc/tegra/tegra210-core-dvfs.c` permits rates above 300 MHz at the corresponding voltage points. |
| AGIC routing and active state | The ADSP node lists mailbox-full0 at zero-based IRQ resource 1, level-high and routed to the host. It lists mailbox-full1 at resource 7, level-high and routed to ADSP. The downstream interface is declared in `kernel/kernel-4.9/include/linux/irqchip/tegra-agic.h`. In `kernel/kernel-4.9/drivers/irqchip/`, `irq-gic-pm.c` delegates the Tegra AGIC route and active-clear operations. `irq-gic.c` implements distributor targeting and the separate active-state clear. The GIC architecture reference specifies acknowledgement and completion for the CPU's interrupt token. |
| EMC bandwidth manager | `kernel/nvidia/include/linux/platform/tegra/emc_bwmgr.h` declares the downstream API and client identifiers. `kernel/nvidia/drivers/platform/tegra/mc/emc_bwmgr.c` implements registration and requests. See the [Tegra bandwidth manager API](linux-kernel.md#tegra-bandwidth-manager-api). |

TuxOnAPE chooses its allocation address, clock requests, EMC floor, mailbox
directions, and shared protocols. The TRM lists 300 MHz for ACONNECT in
§23.1.5. The selected 408 MHz APE policy and the timer divisor are tied to
[Jetson clock verification](../verification/system.md#clock-qualification).
The [Monitor Stress case](../verification/system.md#monitor-stress) exercises
the mailbox and shared console together. The APE has no recoverable
VM-style trap-and-emulate path for guest accesses, although the SMMU can report
faults.

### System context

TuxOnAPE treats the Tegra X1 APE Cortex-A9 as a small, host-controlled
computer. Ubuntu continues to run on the Cortex-A57 cluster. The host owns the
APE's power, clocks, reset, SMMU mappings, boot vectors, and physical mailbox
interrupts; the A9 runs its own Linux kernel with either Buildroot or Ubuntu
userspace.

```mermaid
flowchart TB
    User[Developer or operator]
    Host[Host on Cortex-A57]
    APE[Guest on APE Cortex-A9]
    Network[Host and external network]
    Share[Development files]

    User -->|ape-linux, screen, ssh| Host
    Host -->|reset, clocks, SMMU, images, doorbells| APE
    APE -->|console, packets, lifecycle, crash records| Host
    Host <-->|TAP and optional NAT| Network
    Host <-->|optional NFSv3| Share
```

This is a development environment, not a security boundary between host and
guest. The Host APE Service can inspect all allocated guest RAM and controls
whether the A9 runs. The default Buildroot guest permits root SSH with an empty
password and must remain on the private link unless deliberately hardened.

### Component context

The executing components exchange control requests and shared-memory data.
Host–Guest Shared ABI is a contract component: it specifies those binary
interfaces and protocol obligations, but is not another runtime endpoint.

```mermaid
flowchart TB
    subgraph Host[Host execution]
        Service[Host APE Service]
        KMD[Host APE Kernel Driver]
        Service <-->|control and events| KMD
    end
    subgraph Guest[Guest execution]
        Monitor[Guest Boot Monitor]
        Drivers[Guest Linux Drivers]
    end
    ABI[Host–Guest Shared ABI<br/>shared contract specification]

    Service -->|image handoff| Monitor
    Service <-->|shared channels| Drivers
    Service -. conforms to .-> ABI
    KMD -. conforms to .-> ABI
    Monitor -. conforms to .-> ABI
    Drivers -. conforms to .-> ABI
    classDef contract stroke-dasharray:5 5
    class ABI contract
```

Dashed arrows indicate conformance. The [Host–Guest Shared ABI](shared-abi.md#hostguest-shared-abi)
defines the data and protocol contracts used by the endpoints.

#### Architectural elements

| Element | Type | Deployment | Primary responsibility |
|---|---|---|---|
| [Host APE Service](ape-service.md#host-ape-service) | Project component | Cortex-A57 Ubuntu userspace | Starts and supervises one guest instance; loads images; owns the PTY, TAP, shared channels, and host service policy |
| [Host APE Kernel Driver](ape-kmd.md#host-ape-kernel-driver) | Project component | Cortex-A57 host kernel | Validates privileged operations and owns APE reset, clocks, SMMU mappings, EVP, and mailbox IRQs |
| [Host–Guest Shared ABI](shared-abi.md#hostguest-shared-abi) | Shared contract component | No independent execution; definitions used by host and guest | Defines abstract interfaces and their concrete ioctl objects, memory layouts, ownership, publication ordering, event bits, and reset generations; endpoint behavior is implemented by the service, KMD, monitor, and guest drivers |
| [Guest Boot Monitor](a9-boot-monitor.md#guest-boot-monitor) | Project component | Cortex-A9 reset-stage software | Establishes known CPU state, provides early diagnostics, validates the boot descriptor, and enters Linux |
| [Guest Linux Drivers](a9-linux.md#guest-linux-drivers) | Project component | Guest Linux Kernel | Exposes project-specific console, Ethernet, lifecycle, time, entropy, and crash endpoints |
| [Guest Buildroot Userspace](a9-userspace.md#guest-buildroot-userspace) | Project configuration | Cortex-A9 Buildroot userspace | Supplies the self-contained initramfs, recovery policy, interactive access, development tools, and optional NFS mounting |
| [Guest Ubuntu Userspace](ubuntu-userspace.md#guest-ubuntu-userspace) | Project configuration | Cortex-A9 Ubuntu systemd userspace over NFS | Supplies the independent multi-user Ubuntu configuration, OpenSSH, package management, and standard system services |
| [Host NFS Server](host-nfs-server.md#host-nfs-server) | External component | Cortex-A57 Ubuntu userspace | Provides the selected UNFS3 NFSv3 implementation under project-owned launch and private-link policy |
| [Linux Kernel](linux-kernel.md#linux-kernel) | External component | Host and guest | Provides the standard kernel APIs and userspace ABIs used by project components in both Linux instances |
| Operator Terminal | External actor | Host terminal or remote SSH client | Starts and controls the service, attaches to the PTY, or connects through SSH |

The diagnostic Linux profile is an alternative initramfs configuration. The
direct `apectl` commands and reset-stage probes reuse the deployed components
under exclusive device ownership.

### Deployment view

```mermaid
flowchart LR
    subgraph SOC["NVIDIA Jetson Nano / Tegra X1 (T210)"]
        direction LR
        subgraph A57["Host (Cortex-A57)"]
            direction TB
            subgraph HU["Host userspace"]
                SERVICE[Host APE Service]
                NFSD[Host NFS Server]
            end
            subgraph HK["Host Linux Kernel"]
                KMD[Host APE Kernel Driver]
                HOSTFAC[Standard Linux facilities]
            end
            SERVICE --> KMD
            NFSD --> HOSTFAC
        end

        HW["APE hardware boundary<br/>control · interrupts · shared DRAM"]

        subgraph A9["Guest (APE Cortex-A9)"]
            direction TB
            MON[Guest Boot Monitor]
            subgraph KERNEL[Guest Linux Kernel]
                DRIVERS[Guest Linux Drivers]
                GUESTFAC[Standard Linux facilities]
            end
            BR[Selected Guest Userspace]
            MON --> GUESTFAC --> BR
        end

        A57 --> HW --> A9
    end
```

The deployment figure emphasizes containment and the principal host-to-guest
control path. The interface catalogue below records all data and service
connections without using runtime message direction to distort deployment.
Shared ABI is absent from this deployment figure because it has no independent
process or execution lifetime.

<a id="system-interfaces"></a>

### Interfaces

These interfaces cross the TuxOnAPE system boundary and are intended for
operators, host automation, or guest applications. Component APIs, shared
ABIs, and hardware protocols are defined by their owning components and
referenced by the dynamic views below.

<!-- system-interface-index:start -->
| System interface | Endpoints | Purpose and realization |
|---|---|---|
| <a id="interface-system-operator-control"></a>Lifecycle control and observation | Operator or host automation ↔ TuxOnAPE | Use `ape-linux start`, `stop`, `reboot`, and `restart` to control the guest; use `status` and `log` to inspect activity and diagnostics. Startup options select the root filesystem, RAM, clock, and network policy.<br/><em>Realized by:</em> [Boot and Image Handoff](#boot-and-image-handoff), [NFS-root Boot](#nfs-root-boot), [Reset, Reboot, and Shutdown](#reset-reboot-and-shutdown), [Runtime Observability](#runtime-observability), [Crash Reporting](#crash-reporting) |
| <a id="interface-system-console"></a>Guest console | Operator terminal ↔ guest console | Attach to the reconnectable PTY at `/run/tuxonape/ape-console` using `screen` or another terminal client. Receive boot output and use the guest login shell without stopping the service when detaching.<br/><em>Realized by:</em> [Console Transport](#console-transport), [Guest Runtime Access](#guest-runtime-access) |
| <a id="interface-system-ethernet"></a>Guest networking | Host or external network applications ↔ guest applications | Use the private host–guest IP link, including guest SSH at the default address `192.168.77.2`. Optional host NAT provides outbound connectivity beyond the private link.<br/><em>Realized by:</em> [Ethernet Transport](#ethernet-transport), [Guest Runtime Access](#guest-runtime-access) |
| <a id="interface-system-nfs"></a>Development file sharing | Operator-provided host directory ↔ guest filesystem | Select a host directory with `ape-linux start --share DIR buildroot` and access its optional NFS development mount at `/mnt/host` in the Buildroot guest. This mode is separate from Ubuntu NFS-root boot.<br/><em>Realized by:</em> [Development NFS Share](#development-nfs-share) |
| <a id="interface-system-diagnostics"></a>Diagnostic bring-up | Operator ↔ TuxOnAPE diagnostic paths | Use direct monitor diagnostics through apectl when Linux is unavailable, or boot the Linux diagnostic profile and inspect the guest through its built-in console prompt.<br/><em>Realized by:</em> [Diagnostic Bring-up](#diagnostic-bring-up) |
<!-- system-interface-index:end -->

Lifecycle control, console attachment, and private networking are available
with either Buildroot or Ubuntu userspace. Guest SSH becomes available after
userspace starts its SSH server. The optional development share uses the
Buildroot initramfs profile; it cannot be combined with an NFS root in the
same instance. Ubuntu's NFS root is a boot configuration selected through the
lifecycle interface, not a separate development-share interface. See
[Operating the A9](../guides/operating.md#operating-the-a9),
[Networking and Remote Access](../guides/networking.md#networking-and-remote-access),
and [NFS Storage and Root Filesystems](../guides/nfs.md#nfs-storage-and-root-filesystems)
for commands and profile details.

### Guest-visible memory organization

The Host APE Kernel Driver creates one contiguous A9 IOVA window, normally at
`0x80000000`. The Linux DMA API establishes that device-visible address range;
the Tegra SMMU may back it with non-contiguous host pages. The low 16 MiB is
reserved for the monitor, shared control objects, transports, and future ABI
growth. Guest Linux-managed RAM begins at offset `0x01000000`.

| Relative region | Static purpose |
|---:|---|
| `0x00000000–0x0000ffff` | Guest Boot Monitor and fixed shared control objects |
| `0x00100000–0x002fffff` | Ethernet descriptors and fixed packet slots |
| `0x00300000–0x00ffffff` | Reserved ABI expansion space |
| `0x01000000` onward | RAM managed by the Guest Linux Kernel |

The authoritative object offsets, sizes, and ownership rules are defined by
the [Host–Guest Shared ABI — Shared-memory Map](shared-abi.md#shared-memory-map).
This static layout is independent of the allocation and release sequence
described by [A9 Memory Ownership](#a9-memory-ownership).

<a id="feature-map"></a>

## Dynamic architecture

The dynamic architecture explains cross-component behavior with sequences and
runtime contracts. Each feature explains its purpose, links to its component
contributions and verification design, and declares direct supporting-feature
dependencies where relevant. Dependency links describe collaboration, not
feature decomposition or inherited test coverage.

### Interface-realizing features

#### Diagnostic Bring-up

The diagnostic interface offers two entry points. Direct `apectl` commands
exercise monitor, reset-stage, and transport behavior without Linux. The
`diagnostic` profile boots the tracked Linux kernel with a small static
initramfs instead of Buildroot or Ubuntu, then exposes a built-in console
prompt. The latter helps distinguish monitor and Linux boot failures from the
normal distribution startup policy.

```mermaid
sequenceDiagram
    actor Operator
    participant Service as Host APE Service
    participant KMD as Host APE Kernel Driver
    participant Monitor as Guest Boot Monitor
    participant Init as Diagnostic Linux Userspace

    alt direct monitor diagnostics
        Operator->>Service: select loopback, terminal, PTY, or a probe payload<br/><i>apectl CLI — run-test, console, pty, or boot-linux</i>
        Note over Service: Acquire the diagnostic allocation<br/>Ref: Architecture — A9 Memory Ownership
        Service->>Service: Load the monitor and any selected probe payload
        Service->>KMD: request monitor boot<br/><i>ioctl(2) — APE_LINUX_IOC_BOOT</i>
        KMD->>Monitor: release reset at the prepared entry<br/><i>APE hardware interface — EVP reset vector</i>
        Monitor-->>Service: publish readiness, console, or early exception state<br/><i>Host–Guest Shared ABI — monitor publication fields</i>
        Service-->>Operator: expose monitor output or report the probe result<br/><i>apectl CLI — terminal output, console log, or exit status</i>
    else Linux diagnostic profile
        Operator->>Service: start the diagnostic profile<br/><i>ape-linux CLI — start diagnostic</i>
        Service->>Service: Select the diagnostic initramfs
        Note over Service,Init: Boot Linux and execute the selected init<br/>Ref: Architecture — Boot and Image Handoff
        Operator->>Service: attach to the guest PTY<br/><i>ape-linux CLI — console</i>
        Note over Service,Init: Carry prompt output, commands, and replies<br/>Ref: Architecture — Console Transport
        Init->>Init: Show the ape# prompt and answer built-in commands
    end
```

The linked verification covers reset-stage probes, monitor transport, and
representative commands at the Linux diagnostic prompt.

#### Boot and image handoff

Boot turns a selected root filesystem configuration and its images into a
running guest without delegating hardware ownership to it. The host prepares
RAM, clocks, and requested backends before releasing reset; the monitor
validates the handoff before entering Linux. The monitor publishes shared
console readiness before guest runtime IRQs exist. A mailbox hint can
accelerate the host’s observation of this state.

```mermaid
sequenceDiagram
    actor User as Operator
    box Host (Cortex-A57)
        participant Service as Host APE Service
        participant KMD as Host APE Kernel Driver
    end
    box Guest (APE Cortex-A9)
        participant Monitor as Guest Boot Monitor
        participant Linux as Guest Linux Kernel
        participant Userspace as Selected Guest Userspace
    end

    User->>Service: request selected profile and startup policy<br/><i>ape-linux CLI — start [options] PROFILE</i>
    Note over Service,KMD: Prepare fixed clocks<br/>Ref: Architecture — Clock and Timer Policy
    Service->>KMD: claim exclusive APE ownership<br/><i>open(2) — open("/dev/ape-linux", O_RDWR | O_CLOEXEC)</i>
    Service->>KMD: obtain verified timer frequency<br/><i>ioctl(2) — APE_LINUX_IOC_GET_INFO</i>
    Note over Service,KMD: Acquire and map guest RAM<br/>Ref: Architecture — A9 Memory Ownership
    Service->>Service: Load validated images and prepare shared channels
    opt Selected configuration uses an initramfs
        Service->>Service: Load the selected initramfs into guest RAM
    end
    opt Networking enabled by the selected configuration
        Note over Service,KMD: Prepare the private Ethernet endpoint before reset release<br/>Ref: Architecture — Ethernet Transport
    end
    opt Selected configuration needs an NFS export
        Service->>Service: Check export configuration and server liveness before reset release
    end
    Service->>KMD: boot prepared monitor with expected timer rate<br/><i>ioctl(2) — APE_LINUX_IOC_BOOT</i>
    KMD->>Monitor: release reset at the programmed entry<br/><i>APE hardware interface — EVP reset vector</i>
    Note over KMD,Monitor: A9 execution begins
    Monitor-->>Service: publish console readiness and send a hint<br/><i>Host–Guest Shared ABI — console READY and APE_LINUX_MBOX_MONITOR_READY</i>
    par Host-side readiness
        Service-->>User: report service startup outcome<br/><i>ape-linux CLI — start exit status</i>
    and Guest startup
        Monitor->>Linux: enter the validated Linux image<br/><i>ARM zImage entry contract — r0, r1, and r2</i>
        Linux->>Userspace: execute the selected init program<br/><i>Linux process ABI — /init or /sbin/init</i>
    end
    Note over User,Userspace: Host service readiness does not imply guest login or SSH readiness
```

The driver checks the supplied timer rate again at boot. The service does
not release reset until requested host network and NFS startup checks pass.
A boot failure follows the [Failure Model](#failure-model). The monitor
provides console and exception reporting before Linux initializes its own AGIC
and drivers. Host-side start completion means that the retained service,
control endpoint, and selected host backend startup checks succeeded and
the service acquired the monitor's valid shared console header. The mailbox
hint can accelerate that observation. [Guest Runtime Access](#guest-runtime-access) defines the
separate login and SSH readiness checks for each userspace profile. The internal command and process ordering is
described by [Host APE Service — Boot and Image Handoff](ape-service.md#boot-and-image-handoff).

Boot readiness and guest login are checked separately in the
[Linux diagnostic profile](../verification/system.md#linux-diagnostic-profile)
and [Ubuntu direct NFS root](../verification/system.md#ubuntu-direct-nfs-root)
cases. The [APE Service component tests](../verification/components.md#ape-service-component-tests)
distinguish a valid shared header without a hint from a hint without a valid
header. The [Monitor descriptor validation](../verification/components.md#monitor-descriptor-validation)
case checks rejection before Linux entry.

#### NFS-root boot

An NFS root provides a writable userspace tree independent of the kernel
image and avoids a Buildroot build for Ubuntu. The guest must establish
Ethernet connectivity before mounting its root. Direct Ubuntu boot and the
Buildroot recovery-mediated handoff provide different failure behavior, as
shown below. Neither can reach the host export without the Ethernet path.

```mermaid
sequenceDiagram
    actor User as Operator
    box Host (Cortex-A57)
        participant Service as Host APE Service
        participant NFSD as Host NFS Server
    end
    box Guest (APE Cortex-A9)
        participant Linux as Guest Linux Kernel
        participant Recovery as Guest Buildroot Recovery
        participant Root as Selected Guest Userspace
    end

    User->>Service: request direct or recovery-mediated NFS root<br/><i>ape-linux CLI — start ubuntu or --nfs-root</i>
    alt Ubuntu direct NFS root
        Service->>Linux: prepare direct NFS-root boot policy<br/><i>ARM Linux boot ABI — nfsroot= and ip= command line</i>
    else explicit recovery-mediated root
        Service->>Recovery: prepare recovery-mediated root policy<br/><i>Device Tree ABI — chosen.tuxonape,nfs-root</i>
    end
    Service->>NFSD: start and check the requested root export on the private link<br/><i>UNFS3 process interface — fixed-port root export</i>
    Note over Service: Start the guest with the selected boot policy<br/>Ref: Architecture — Boot and Image Handoff
    alt Ubuntu direct NFS root
        Linux->>NFSD: mount Ubuntu export as root<br/><i>NFSv3 — kernel nfsroot mount</i>
        Linux->>Root: execute Ubuntu init<br/><i>Linux process ABI — execve("/sbin/init")</i>
    else explicit recovery-mediated root
        Recovery->>Recovery: configure eth0 and validate policy<br/><i>Guest recovery-init contract — nfsroot-init</i>
        Recovery->>NFSD: mount root export<br/><i>NFSv3 — vers=3,proto=tcp,mountproto=tcp,port=3049,mountport=3050,nolock,noacl</i>
        alt valid executable /sbin/init
            Recovery->>Root: switch root and execute init<br/><i>Linux mount and process ABI — switch_root /newroot /sbin/init</i>
        else unavailable or invalid export
            Recovery->>Recovery: start local recovery init<br/><i>BusyBox process interface — exec /sbin/init</i>
        end
    end
```

Host preparation and reset release follow
[Boot and Image Handoff](#boot-and-image-handoff); this view expands only the
root-filesystem choice. [Ethernet Transport](#ethernet-transport) must work
before an NFS root can be mounted.

Ubuntu and recovery-mediated NFS root are separate configurations. The
direct configuration uses the kernel's built-in IP autoconfiguration and
NFSv3 root support, so reproducing it does not require Buildroot. The
recovery-mediated configuration instead boots an independently usable
Buildroot initramfs. Early userspace falls back locally on invalid policy,
an unreachable export, or missing target init. Failures during the final
mount moves or `switch_root` have the limitations documented by
[Guest Buildroot Userspace](a9-userspace.md#recovery-nfs-root-handoff). In both cases the Host NFS Server runs as
host root to preserve numeric ownership and remains bound to the private APE
link. Exact profile names and command syntax belong to the
[NFS guide](../guides/nfs.md#nfs-storage-and-root-filesystems).

#### Reset, reboot, and shutdown

Lifecycle control allows the guest to reboot or power down under host
supervision while keeping hardware and resource lifetime controlled. It
supports both guest requests and host commands. Normal request/acknowledgement
traffic requires doorbells; forced host reset remains the fallback when a
guest cannot respond.

An in-place reset preserves the Host APE Service, RAM allocation, PTY, TAP,
and open console descriptors. The service stops the A9, advances the
generation, clears and reinitializes all shared regions, reloads the selected
images, and boots again. Guest `reboot` requests this same path through the
lifecycle channel.

```mermaid
sequenceDiagram
    actor User as Operator
    box Host (Cortex-A57)
        participant Service as Host APE Service
        participant KMD as Host APE Kernel Driver
    end
    box Guest (APE Cortex-A9)
        participant Drivers as Guest Linux Drivers
    end

    alt Retained guest reboot
        alt Host request
            User->>Service: request retained reboot<br/><i>ape-linux CLI — reboot</i>
        else Guest request
            Drivers-->>Service: request restart<br/><i>Host–Guest Shared ABI — APE_CONTROL_STATE_RESTART</i>
        end
        Service->>KMD: stop the old generation<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
        Service->>Service: Retain RAM, PTY, and TAP, advance generation and reload selected images
        Service->>KMD: boot the new generation<br/><i>ioctl(2) — APE_LINUX_IOC_BOOT</i>
        Note over KMD,Drivers: Enter the prepared guest again<br/>Ref: Architecture — Boot and Image Handoff<br/>Guest login and SSH become ready separately
    else Host-requested shutdown
        User->>Service: request orderly stop<br/><i>ape-linux CLI — stop</i>
        Service->>Drivers: request guest poweroff<br/><i>Host–Guest Shared ABI — APE_CONTROL_COMMAND_POWEROFF</i>
        alt Poweroff completes
            Drivers-->>Service: publish completed poweroff and acknowledgement sequence<br/><i>Host–Guest Shared ABI — APE_CONTROL_STATE_POWEROFF</i>
        else Poweroff does not complete within ten seconds
            Note over Service: Timeout permits forced reset
        end
        Service->>KMD: stop guest and release controller allocation<br/><i>ioctl(2) — APE_LINUX_IOC_STOP and APE_LINUX_IOC_FREE_RAM</i>
        Service->>Service: Clean up owned host backends after worker exit
        Note over Service,KMD: An unconfirmed reset leaves the backing allocation pinned and causes stop to fail
    end
```

If orderly poweroff does not complete within ten seconds, the service requests
forced reset. Loss of the retained controller causes the service to perform the same
host cleanup. On a Linux panic the service snapshots the record and attempts
to persist it before resetting the A9. If persistence fails, it reports the
summary and available kernel-log tail through stderr.
The retained reboot reuses [Boot and Image Handoff](#boot-and-image-handoff);
resource lifetime follows [A9 Memory Ownership](#a9-memory-ownership).
The notification path follows [Doorbell Delivery](#doorbell-delivery).
Internal controller supervision is described by
[Host APE Service — Reset, Reboot, and Shutdown](ape-service.md#reset-reboot-and-shutdown).

| Obligation | Evidence |
|---|---|
| Retain host resources across guest reboot | [Lifecycle continuity](../verification/system.md#lifecycle-continuity) checks that the guest generation advances while the instance remains live. |
| Replace the instance on full restart | [Full service restart](../verification/system.md#full-service-restart) checks ownership replacement across a stop and start. |
| Recover when orderly shutdown cannot complete | [Live fault injection](../verification/system.md#live-fault-injection) exercises forced recovery on the Jetson. The [KMD reset and mailbox retry](../verification/components.md#kmd-reset-and-mailbox-retry) harness injects reset-controller failure and checks retention of the backing allocation. |

#### Console transport

The console makes bring-up and interactive access possible before networking
is ready. It carries monitor diagnostics and Linux hvc0 traffic to a retained
host PTY so terminal clients can detach and reconnect across guest reboot.
Runtime delivery uses doorbells; monitor and early Linux output remain
available through polling before the runtime interrupt path is ready.

```mermaid
sequenceDiagram
    actor Terminal as Operator Terminal
    box Host (Cortex-A57)
        participant Service as Host APE Service
    end
    box Guest (APE Cortex-A9)
        participant Monitor as Guest Boot Monitor
        participant Drivers as Guest Linux Drivers
    end

    alt Monitor output
        Monitor->>Service: publish early diagnostics<br/><i>Host–Guest Shared ABI — ape_linux_console_shared</i>
    else Linux runtime output
        Drivers->>Service: publish hvc0 output<br/><i>Host–Guest Shared ABI — ape_linux_console_shared</i>
    end
    Service-->>Terminal: expose the captured console stream<br/><i>TTY, HVC, and PTY APIs — read from /run/tuxonape/ape-console</i>
    Terminal->>Service: submit terminal input<br/><i>TTY, HVC, and PTY APIs — write to /run/tuxonape/ape-console</i>
    Service->>Drivers: deliver runtime input to hvc0<br/><i>Host–Guest Shared ABI — ape_linux_console_shared</i>
```

Full-ring behavior is endpoint-specific. During normal Linux operation, HVC
and host-input producers retain partial progress and resume when their peer
releases space. During reset-stage operation, the Guest Boot Monitor waits for
a bounded interval, then increments the shared `rx_dropped` counter and drops
the byte rather than deadlocking boot. On the host side, published A9 output is
drained into the raw log; the separate disconnected-terminal PTY
backlog is bounded and may discard old presentation data rather than stalling
the A9. The PTY and its convenience symlink survive an in-place A9 reset.

#### Ethernet transport

Guest applications need ordinary IP networking for SSH, host communication,
and optional outbound access. The shared-memory Ethernet endpoint connects
the guest network stack to a host TAP device, with backpressure and runtime
doorbells carrying frames without a dedicated physical network device. The
service applies addresses, routes, and optional NAT through the host Linux
networking userspace ABI. The
[Host APE Service Ethernet view](ape-service.md#ethernet-transport) shows
the host commands and the NAT setup and rollback sequence.

```mermaid
sequenceDiagram
    box Host (Cortex-A57)
        participant Service as Host APE Service
        participant HostKernel as Host Linux Kernel
    end
    box Guest (APE Cortex-A9)
        participant Drivers as Guest Linux Drivers
    end

    Service->>Service: apply private-link addressing, routing, and optional outbound NAT policy
    alt Guest-to-host frame
        Drivers->>Service: publish an outgoing Ethernet frame<br/><i>Host–Guest Shared ABI — ape_net_shared</i>
        Service->>HostKernel: inject the frame into the host network stack<br/><i>TUN/TAP userspace API — TAP write()</i>
    else Host-to-guest frame
        HostKernel->>Service: return a frame addressed to the guest<br/><i>TUN/TAP userspace API — TAP read()</i>
        Service->>Drivers: publish an incoming Ethernet frame<br/><i>Host–Guest Shared ABI — ape_net_shared</i>
    end
```

The fixed-slot transport deliberately presents ordinary Ethernet at both
ends. A full shared queue applies backpressure until space becomes available.
The [Shared ABI queue contract](shared-abi.md#ethernet-queue-and-status-publication)
defines when transfer can resume. With active TAP, terminal transport failure
ends the session and triggers reset-safe cleanup under the
[Host APE Service Ethernet contract](ape-service.md#ethernet-transport).

#### Guest runtime access

A booted kernel is useful to the operator only once the selected userspace
provides a login and execution environment. This feature brings together
console access, private networking, and profile-specific getty and SSH policy
for Buildroot or Ubuntu. Console availability and SSH readiness are separate
observations, not implied by successful host service startup.

```mermaid
sequenceDiagram
    actor Operator as Operator
    box Host (Cortex-A57)
        participant Service as Host APE Service
    end
    box Guest (APE Cortex-A9)
        participant Userspace as Selected Guest Userspace
    end

    alt Buildroot
        Userspace->>Userspace: BusyBox init starts getty, networking, and Dropbear
    else Ubuntu
        Userspace->>Userspace: systemd starts getty, network configuration, DNS, and OpenSSH
    end
    Note over Operator,Service: Attach to the retained terminal<br/>Ref: Architecture — Console Transport
    Operator->>Userspace: connect when the guest SSH server is ready<br/><i>SSH protocol — guest TCP port 22</i>
    Userspace-->>Operator: provide an interactive remote session<br/><i>SSH protocol — authenticated session channel</i>
```

The service `running` state means that the host observed monitor readiness
and prepared the console. It does not attest that Linux handoff, getty, SSH,
DNS, or a multi-user target has completed.
Console attachment is available throughout boot. Network login becomes ready
only after the selected userspace has configured the private link and started
its SSH server.

#### Development NFS share

A development share lets the guest access host-side source, binaries, and
results without rebuilding its initramfs. The optional Buildroot mount uses
the private Ethernet link and a service-owned NFS server, avoiding global
host export configuration. It is distinct from using NFS as the guest root.

```mermaid
sequenceDiagram
    actor User as Operator
    box Host (Cortex-A57)
        participant Service as Host APE Service
        participant NFSD as Host NFS Server
    end
    box Guest (APE Cortex-A9)
        participant Userspace as Guest Buildroot Userspace
    end

    User->>Service: request optional development export<br/><i>ape-linux CLI — start --share</i>
    Service->>Userspace: prepare export policy in the boot DT<br/><i>Device Tree ABI — chosen.tuxonape,nfs-export</i>
    Service->>NFSD: start scoped private-link export<br/><i>UNFS3 process interface — unfsd exports file</i>
    Note over Service: Start the guest with the selected boot policy<br/>Ref: Architecture — Boot and Image Handoff
    Userspace->>NFSD: mount private export<br/><i>NFSv3 — MOUNT and NFS procedures</i>
    NFSD-->>Userspace: serve development files<br/><i>NFSv3 — exported filesystem</i>
    Service->>NFSD: stop during service cleanup<br/><i>UNFS3 process interface — service-owned process termination</i>
```

The share is optional host-backed development storage, not a root filesystem
or durability boundary. It survives an in-place A9 reboot because the Linux
Kernel networking subsystem and Host NFS Server remain alive.

#### Crash reporting

Guest failures need durable host-side diagnostics even when the guest shell
and network stop working. This feature exports monitor exceptions and Linux
oops/panic records, preserves their provenance, and distinguishes recoverable
oopses from terminal panics. Normal Linux crash notification uses the
doorbell path; the service also inspects shared crash state, so notification
is not the sole copy of the evidence.

```mermaid
sequenceDiagram
    box Host (Cortex-A57)
        participant Service as Host APE Service
        participant KMD as Host APE Kernel Driver
    end
    box Guest (APE Cortex-A9)
        participant Drivers as Guest Linux Drivers
    end

    Drivers->>Service: publish a bounded Linux crash record<br/><i>Host–Guest Shared ABI — ape_crash_shared</i>
    Note over Service,Drivers: Crash notification<br/>Ref: Architecture — Doorbell Delivery<br/>Shared state remains the source of evidence
    Service->>Service: Attempt to persist the Linux report and fall back to the service log on error
    opt Terminal panic
        Service->>KMD: reset the failed guest after the logging attempt<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
        Service->>Service: Clean up owned resources and report guest-crash exit if cleanup succeeds
    end
```

IRQ and eventfd delivery are defined once under
[Doorbell Delivery](#doorbell-delivery). Report capture and persistence are
defined by [Host APE Service — Crash Reporting](ape-service.md#crash-reporting).

The Linux report includes explicit provenance for captured ARM registers and
a bounded printk tail. A recoverable oops leaves the generation running.
Monitor exceptions and boot-descriptor rejection use the reset-stage ABI and
are reported separately through the host service log.

| Obligation | Evidence |
|---|---|
| Persist Linux crash provenance and distinguish oops from panic | [Crash reporting](../verification/system.md#crash-reporting) requires a stable record, service continuity after oops, and reset after panic. |
| Reject incomplete, stale, and already consumed publications | The [guest crash publisher](../verification/components.md#guest-crash-publisher) and [APE Service component tests](../verification/components.md#ape-service-component-tests) exercise publisher and reader behavior with simulated state. |
| Report reset-stage failures through the monitor path | [Reset-stage diagnostics](../verification/system.md#reset-stage-diagnostics) exercises that path separately from Linux crash publication. |

#### Runtime observability

Operators need to distinguish guest inactivity, notification problems, and
transport backpressure without opening the exclusive control device. A
read-only snapshot exposes lifecycle, transport, and clock activity while
preserving the privileged ownership boundary.

The Host APE Service publishes a read-only snapshot once per second while the guest
is running. The operator-facing status view exposes cumulative boot/reset, mailbox and
host-doorbell activity; console progress, backlog and drops; network traffic
and errors, and the effective A9, APE, timer and EMC rates. The status command
also shows the last supervised exit after live metrics have been removed. The snapshot is an
operational aid rather than a transport contract: counters reset when the
service is fully restarted, while an in-place A9 reboot advances the generation
and preserves device activity totals.

```mermaid
sequenceDiagram
    actor User as Operator
    participant Service as Host APE Service

    Service->>Service: Publish a read-only activity snapshot once per second
    User->>Service: inspect the running instance<br/><i>ape-linux CLI — status</i>
    Service-->>User: report lifecycle, transport, and clock observations<br/><i>ape-linux CLI — status output</i>
```

The counters distinguish an inactive mailbox path from host scheduling delay
or ring backpressure without granting the observer access to the privileged
control device. Snapshot-file and command implementation details are described
by [Host APE Service — Runtime Observability](ape-service.md#runtime-observability).

### Supporting features

#### Clock and timer policy

The A9 CPU, APE fabric, and memory bandwidth need a compatible clock policy
before execution starts. The guest timer frequency must match the actual
hardware divider so timekeeping and sleeps remain correct. This feature
selects and verifies that fixed-lifetime policy rather than providing live
guest DVFS.

```mermaid
sequenceDiagram
    box Host (Cortex-A57)
        participant Service as Host APE Service
        participant KMD as Host APE Kernel Driver
    end
    box Guest (APE Cortex-A9)
        participant Linux as Guest Linux Kernel
    end

    Service->>KMD: select A9, APE, and EMC policy before boot<br/><i>Linux module-parameter ABI — a9_rate_hz, ape_rate_hz, and emc_floor_*</i>
    KMD->>KMD: Apply and verify policy while A9 reset is asserted
    Service->>KMD: read actual rates and divided timer frequency<br/><i>ioctl(2) — APE_LINUX_IOC_GET_INFO</i>
    KMD-->>Service: return the verified clock contract<br/><i>ioctl(2) — struct ape_linux_info</i>
    Service->>Linux: publish the immutable timer input<br/><i>Device Tree ABI — timer clock-frequency property</i>
    Note over Service,Linux: The verified timer contract remains fixed until guest reset
```

Clock changes occur only while the A9 is held in reset. The selected rates and
derived timer input remain fixed for one guest lifetime; live DVFS would need
a separate guest-visible clocksource transition protocol. Probe failure and
module removal attempt to restore inherited host policy. The driver logs
restore errors and retains the clock policy if removal cannot confirm reset.
The concrete clock, reset, and bandwidth-framework calls are defined by
[Host APE Kernel Driver — Clock and Reset Contract](ape-kmd.md#clock-and-reset-contract).

#### Ownership and privilege

The A9 and host-side backends need one lifecycle owner to prevent conflicting
control and ambiguous cleanup. Privilege boundaries allow that owner to
manage hardware and host networking while ordinary users attach to the
console and read status or logs without direct hardware access.

<!-- dynamic-contract: policy -->

```mermaid
sequenceDiagram
    actor Operator
    participant Service as Host APE Service
    participant Driver as Host APE Kernel Driver
    alt Lifecycle change
        Operator->>Service: authorize the requested operation<br/><i>ape-linux CLI — start, stop, restart or reboot</i>
        Service->>Driver: acquire device ownership at startup<br/><i>open(2) — /dev/ape-linux</i>
    else Observation
        Operator->>Service: read records or attach to the published PTY<br/><i>ape-linux CLI — status, log or console</i>
    end
```

Only one controller may hold the state-changing host device. The Host APE Kernel Driver requires
`CAP_SYS_RAWIO` for register, DMA, boot, reset, and doorbell operations. Module
load, clock programming, TAP creation, host NAT, and later lifecycle mutation
therefore remain behind root-authorized commands.

Lifecycle-changing operations pass through a privileged service control
boundary. Status and log readers and PTY clients remain unprivileged and
receive no access to raw ioctls. The current frontend, authorization prompt,
and control-channel mechanics are described by
[Host APE Service — Privilege Boundary](ape-service.md#privilege-boundary).

The lifecycle operator authorizes project scripts, host executables, and the
Host APE Kernel Driver to run with elevated privileges. Treat anyone able to
modify that checkout or its host build outputs as trusted to run code with
those privileges. The host kernel and NVIDIA BSP are trusted platform
dependencies. The Guest Boot Monitor and guest Linux run as trusted
development software. Host and guest endpoints still validate shared-memory
contents against their channel contracts to contain malformed data and
recover from failures.

The private TAP link scopes development traffic. Guest authentication and
reachability depend on the selected userspace and host network policy.
Keep the default guest login on the private link. Outbound NAT permits the
guest to initiate connections to external networks, whose traffic is
untrusted. A development share grants the guest read/write access to the
selected tree through the invoking user's server identity. An NFS-root export
uses a privileged server to preserve guest filesystem ownership and permits
guest root to modify the selected root tree. Console output and crash
records can include guest-controlled and sensitive data. Limit access and
sharing according to the host's local access policy.

#### Failure model

For every owned resource, distinguish successful acquisition and recorded
ownership, confirmed absence, and an observation failure. Undo only owned
changes. A failed rollback preserves enough ownership evidence for a retry
when available. Confirm reset before reclaiming A9-accessible memory. Host
TAP, NAT and NFS backends may be withdrawn after worker failure when
execution cannot be confirmed stopped. Service status reports unconfirmed
reset independently of worker exit status, and a later stop retries recovery
before the service can be started again. See the [Host APE
Service ownership records](ape-service.md#lifecycle-control-records) and
[Host APE Kernel Driver teardown](ape-kmd.md#failure-safe-teardown).

These invariants govern partial setup, malformed transport state, and loss of
the retained controller. The reset controller determines whether cleanup can
confirm that execution stopped.

<!-- dynamic-contract: invariants -->

```mermaid
sequenceDiagram
    participant Service as Host APE Service
    participant Driver as Host APE Kernel Driver
    Service->>Driver: request reset during explicit stop<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
    alt reset confirmed
        Driver-->>Service: permit allocation teardown<br/><i>ioctl(2) — successful STOP result</i>
    else reset fails
        Driver-->>Service: return error and retain the A9 mapping<br/><i>ioctl(2) — failed STOP result</i>
        Note over Driver: A later owner can recover retained state after controller release
    end
```

The design follows these rules:

- failed boot and final controller release attempt to leave the A9 in reset;
- if reset cannot be confirmed, the driver retains the backing allocation and
  its A9-visible mapping. A subsequent privileged open must recover them
  before granting control. A `stop` command that encounters the failure reports
  an error;
- exported dma-buf mappings pin their backing allocation and Host APE Kernel Driver lifetime;
- malformed counters, descriptors, layouts, reserved fields, or image ranges
  fail closed;
- pending events survive a failed copy to userspace;
- reset separates shared-channel lifetimes. The [Shared ABI reset contract](shared-abi.md#reset-generation)
  specifies where endpoints also validate the generation;
- doorbells are hints and shared state is authoritative; and
- service cleanup removes only host network state created by that service.

The system test designs covering these rules are indexed in
[System Verification Design](../verification/system.md#system-verification-design).

#### A9 memory ownership

The guest needs a bounded, host-managed RAM window for its images, Linux
memory, and shared channels. Ownership rules keep that memory valid while
the A9 can access it and prevent controller loss or shutdown from releasing
live backing storage.

The allocation is a kernel-owned DMA object exported to the Host APE Service,
not a userspace-selected physical range. The DMA address returned for the APE
device becomes the base of the A9-visible window; the Tegra SMMU operates
behind that device's DMA operations.

```mermaid
sequenceDiagram
    box Host (Cortex-A57)
        participant Service as Host APE Service
        participant KMD as Host APE Kernel Driver
        participant Kernel as Host Linux Kernel
    end

    Service->>KMD: request bounded guest RAM<br/><i>ioctl(2) — APE_LINUX_IOC_ALLOC_RAM</i>
    KMD->>Kernel: allocate coherent memory in the A9 address window<br/><i>DMA API — dma_alloc_at_coherent()</i>
    KMD->>Kernel: export the allocation for userspace access<br/><i>dma-buf API and userspace ABI — dma_buf_export()</i>
    KMD-->>Service: return allocation size, IOVA, and dma-buf fd<br/><i>ioctl(2) — struct ape_linux_alloc_ram</i>
    Service->>Kernel: map the exported allocation<br/><i>dma-buf API and userspace ABI — mmap()</i>
    Note over Service,KMD: Retain this allocation across in-place guest reboot
    Service->>KMD: stop A9 before releasing its mapping<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
    KMD->>Kernel: assert reset if it is not already held<br/><i>Reset controller API — reset_control_assert()</i>
    Service->>Kernel: unmap guest RAM and close the exported fd<br/><i>dma-buf API and userspace ABI — munmap() and close()</i>
    Service->>KMD: drop controller allocation<br/><i>ioctl(2) — APE_LINUX_IOC_FREE_RAM</i>
    Service->>KMD: close the device<br/><i>close(2) — close APE device fd</i>
    Note over KMD,Kernel: Remaining dma-buf references keep backing RAM alive<br/>Free only after the final reference is released
```

The driver verifies that the DMA API returned the configured A9 IOVA before
exporting the buffer. The controller and returned file descriptor hold
separate dma-buf references, so a surviving debugging mapping can defer the
final DMA release; it cannot prevent the driver from asserting A9 reset. The
fixed offsets inside the allocation belong to the
[Host–Guest Shared ABI — Shared-memory Map](shared-abi.md#shared-memory-map),
not to this lifetime sequence.

#### Doorbell delivery

The host and guest execute independently and need to wake each other after
publishing shared state. Mailbox interrupts provide those notifications
without making normal runtime transports poll continuously. This shared
mechanism serves several independent features; it carries hints rather than
their payloads. Monitor readiness uses the guest-to-host path before Linux
starts, while early console output is drained through bounded host polling.

```mermaid
sequenceDiagram
    box Host (Cortex-A57)
        participant Service as Host APE Service
        participant KMD as Host APE Kernel Driver
        participant HostKernel as Host Linux Kernel
    end
    box Guest (APE Cortex-A9)
        participant Drivers as Guest Linux Drivers
    end

    Drivers->>KMD: notify the host after publishing shared state<br/><i>APE mailbox protocol — AMISC_MAILBOX0</i>
    KMD->>HostKernel: signal the registered notification counter<br/><i>eventfd API and userspace ABI — eventfd_signal()</i>
    HostKernel-->>Service: wake the retained event loop<br/><i>eventfd API and userspace ABI — registered eventfd counter</i>
    Service->>KMD: request notification after host publication<br/><i>ioctl(2) — APE_LINUX_IOC_KICK</i>
    KMD->>Drivers: notify the guest through its mailbox IRQ<br/><i>APE mailbox protocol — AMISC_MAILBOX1 and AGIC interrupt 33</i>
```

The Host Linux Kernel generic IRQ API dispatches the mailbox interrupt to
the KMD, and the guest kernel dispatches the guest IRQ to the doorbell
provider. Callback and interrupt-controller details belong to the component
and HSI views.

Mailbox values are coalescible hints. In normal Linux operation, eventfd
wakes the host for shared-state work and a one-second idle timeout also
triggers a rescan. An unsent host notification is retained across
mailbox contention and retried with a 1 ms maximum event-loop sleep until
delivered; this retry is inactive when nothing is pending. Separate bounded
polling supports monitor and early-console handoff, before Linux declares the
interrupt path ready.

#### Time and entropy

The guest has no configured independent wall-clock RTC or local hardware
randomness source. Host assistance supplies an RTC/timekeeping input for
meaningful dates and timestamps, and an hwrng input feeding the guest Linux
random-number facilities used by cryptographic applications. Consumers use
standard Linux interfaces rather than the shared protocol directly.

The service publishes stable host wall-clock snapshots and fills an entropy
ring from the host random-number generator. The guest reads the RTC at boot;
this does not continuously synchronize the guest clock or replace its local
clocksource. RTC snapshot reads do not require a doorbell, but services-driver
registration and blocking entropy refill use the doorbell provider. Host
sampling/refill errors terminate the service; an interrupted blocking entropy
read returns an error. The guest consequently trusts host time and randomness,
and this feature does not create a host–guest isolation boundary.

[Time, entropy, and NFS](../verification/system.md#time-entropy-and-nfs)
checks wall-clock agreement before and after retained reboot and HWRNG
progress before reboot. The [Guest RTC snapshot reader](../verification/components.md#guest-rtc-snapshot-reader)
and [Shared-memory ordering](../verification/components.md#shared-memory-ordering)
cover snapshot validation and publication ordering at the component level.
The hardware case does not measure randomness quality or force every
interleaving of snapshot publication and consumption.

```mermaid
sequenceDiagram
    box Host (Cortex-A57)
        participant Service as Host APE Service
        participant Kernel as Host Linux Kernel
    end
    box Guest (APE Cortex-A9)
        participant Drivers as Guest Linux Drivers
    end

    Service->>Kernel: sample host clocks<br/><i>POSIX clock API — clock_gettime()</i>
    Service->>Drivers: publish stable time snapshot<br/><i>Host–Guest Shared ABI — ape_services_shared time fields</i>
    Drivers->>Service: request entropy<br/><i>Host–Guest Shared ABI — ape_services_shared.entropy_requests and services event</i>
    Note over Service,Drivers: The service also checks free space during normal runtime passes
    opt entropy ring has free space
        Service->>Kernel: obtain random bytes<br/><i>getrandom API — getrandom()</i>
        Service-->>Drivers: publish entropy<br/><i>Host–Guest Shared ABI — entropy producer index</i>
    end
```
