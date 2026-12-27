<!-- SPDX-License-Identifier: BSD-3-Clause -->
<!-- architecture-reference -->

# Linux Kernel

TuxOnAPE runs two Linux kernel instances: the existing host kernel on the
Cortex-A57 cluster and the project-built guest kernel on the APE Cortex-A9.
This page records the standard Linux APIs and userspace ABIs on which project
components depend. It does not treat the Linux implementations that provide
those interfaces as TuxOnAPE components.

Each interface subsection links to the project features that depend on it.
Linux's internal design remains outside this page's scope.

## Static architecture

### Component context

```mermaid
flowchart LR
    Service[Host APE Service]
    GuestUserspace[Selected Guest Userspace]

    subgraph HostKernel[Host Linux Kernel]
        HostFacilities[Standard kernel APIs and ABIs]
        KMD[Host APE Kernel Driver]
        HostFacilities <-->|kernel APIs| KMD
    end

    subgraph GuestKernel[Guest Linux Kernel]
        GuestFacilities[Standard kernel APIs and ABIs]
        Drivers[Guest Linux Drivers]
        GuestFacilities <-->|kernel APIs| Drivers
    end

    Service <-->|device, dma-buf, eventfd, TAP and PTY interfaces| HostKernel
    GuestUserspace <-->|console, network and filesystems| GuestKernel
```

The Host APE Kernel Driver and Guest Linux Drivers are project components
deployed inside different Linux instances. They use the interfaces below;
they do not own global kernel policy or the underlying implementations.

### Kernel instances

| Instance | Deployment | TuxOnAPE extension |
|---|---|---|
| Host Linux Kernel | Cortex-A57 Ubuntu host | [Host APE Kernel Driver](ape-kmd.md#host-ape-kernel-driver) |
| Guest Linux Kernel | APE Cortex-A9 | [Guest Linux Drivers](a9-linux.md#guest-linux-drivers) |

### Kernel APIs and userspace ABIs

#### DMA API

The Host APE Kernel Driver uses the Linux **DMA API** to allocate coherent
guest RAM and expose it through the APE device's DMA address space. The Tegra
SMMU is selected by the device's DMA operations; the project driver does not
program the low-level IOMMU API directly. The authoritative upstream
documentation is `Documentation/core-api/dma-api.rst`.

#### dma-buf API and userspace ABI

The Host APE Kernel Driver uses the kernel **dma-buf API** to export the
file-descriptor-backed object containing the complete A9-visible allocation.
The Host APE Service consumes the **dma-buf userspace ABI** by mapping and
closing the returned descriptor. Linux implements both contracts through the
dma-buf subsystem documented in `Documentation/driver-api/dma-buf.rst`.

#### clk API

The Host APE Kernel Driver uses the consumer-facing Linux **clk API** for clock
lookup, rate selection, enablement, and reporting for the APE and A9 clocks.
The driver owns APE-specific ordering and validation, while the Common Clk
Framework (CCF) implements shared clock arbitration. The pinned Linux source
documents the split in `Documentation/driver-api/clk.rst` and the consumer API
in `include/linux/clk.h`.

#### Tegra bandwidth manager API

The downstream NVIDIA Jetson Linux kernel provides the **Tegra bandwidth
manager API** used to request and report the EMC floor. This
is a vendor BSP interface, not part of the upstream Common Clk Framework
(CCF).
TuxOnAPE requires it for EMC policy, including a zero floor, associated with APE clock
setup.

#### Platform driver API

The Linux **platform driver API** binds the Host APE Kernel
Driver to the `nvidia,tegra210-adsp` device and owns normal probe/remove
lifetime. The project driver and NVIDIA `nvadsp` driver therefore cannot bind
the same device simultaneously. Upstream Linux describes this interface in
`Documentation/driver-api/driver-model/platform.rst`.

#### Reset controller API

The Linux **Reset controller API** provides the reset controls used when the
Host APE Kernel Driver starts, stops, and cold-resets the Cortex-A9. TuxOnAPE
owns the surrounding hardware sequence, not the reset-controller
implementation. See `Documentation/driver-api/reset.rst`.

#### Generic IRQ API

The Linux **generic IRQ API** registers and dispatches the host mailbox interrupt to the
Host APE Kernel Driver and guest AGIC interrupts to Guest Linux Drivers. The
mailbox values remain coalescible hints; shared memory contains authoritative
transport state. See `Documentation/core-api/genericirq.rst`.

#### eventfd API and userspace ABI

The Host APE Kernel Driver uses the kernel **eventfd API** to signal a
registered counter. The Host APE Service creates and consumes that counter
through the **eventfd userspace ABI**. The counter is a wakeup mechanism rather
than the authoritative event record.

#### TUN/TAP userspace API

The Host APE Service uses the Linux **TUN/TAP userspace API** to create a TAP
interface and exchange Ethernet frames. TuxOnAPE owns creation, private
addressing, optional forwarding policy, and cleanup; the kernel's TUN/TAP
driver owns normal packet delivery. See `Documentation/networking/tuntap.rst`.

#### TTY, HVC, and PTY APIs

The Host APE Service uses the **PTY API** for its reconnectable host terminal.
The Guest Linux Drivers use the kernel **HVC API** to connect the shared-memory
console to the guest TTY core. TuxOnAPE owns the transport and PTY lifetime,
not generic terminal semantics. See `Documentation/driver-api/tty/index.rst`.

#### Networking APIs and userspace ABIs

The Guest Linux Drivers use the **network device API** and **NAPI API** to
connect shared Ethernet slots to the guest network stack. Host setup reaches
the kernel's routing and netfilter userspace ABIs through the `ip` and
`iptables` command-line interfaces. TuxOnAPE defines the shared-memory
transport and scoped host policy; Linux provides the surrounding network
stack.

#### Filesystem, socket, and process userspace ABIs

The Host NFS Server uses normal Linux **filesystem, socket, and process
userspace ABIs** to read an exported tree, listen on the private host–guest
link, and run under Host APE Service supervision. TuxOnAPE owns the scoped
launch and cleanup policy; Linux provides these standard host facilities.


#### Guest lifecycle callbacks

The guest drivers use the Linux system-off API for final poweroff and restart.
An atomic doorbell notifier schedules orderly lifecycle work. The final
system-off callback publishes terminal state and waits for host reset.
The pinned declarations are in [reboot.h](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/tree/include/linux/reboot.h?id=7aba70ab2e8d8ab3cd45abcaa15e1119a00dc42a) and
[workqueue.h](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/tree/include/linux/workqueue.h?id=7aba70ab2e8d8ab3cd45abcaa15e1119a00dc42a). Queueing from the atomic notifier keeps
blocking lifecycle work in process context. Unregister the notifier and
cancel its work before releasing driver state.

#### Guest time and entropy callbacks

RTC reads retry a timestamp snapshot. The HWRNG read callback may wait
interruptibly, while its IRQ notification callback only wakes a waitqueue.
The pinned callback declarations are in [rtc.h](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/tree/include/linux/rtc.h?id=7aba70ab2e8d8ab3cd45abcaa15e1119a00dc42a) and
[hw_random.h](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/tree/include/linux/hw_random.h?id=7aba70ab2e8d8ab3cd45abcaa15e1119a00dc42a).

#### Guest packet and crash callbacks

The netdev transmit callback and NAPI poll run without sleeping. NAPI owns
receive consumption, limits work to its budget, and rechecks the producer
after completion. See the pinned [netdev and NAPI declarations](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/tree/include/linux/netdevice.h?id=7aba70ab2e8d8ab3cd45abcaa15e1119a00dc42a).
The die notifier and kmsg dumper use preallocated crash
storage and must avoid blocking. The [Guest Linux Drivers execution-context
contract](a9-linux.md#execution-contexts-and-ownership) defines the callback
obligations and their publication ordering.

The pinned crash callback declarations are in [kdebug.h](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/tree/include/linux/kdebug.h?id=7aba70ab2e8d8ab3cd45abcaa15e1119a00dc42a)
and [kmsg_dump.h](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/tree/include/linux/kmsg_dump.h?id=7aba70ab2e8d8ab3cd45abcaa15e1119a00dc42a).
