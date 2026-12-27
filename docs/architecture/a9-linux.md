<!-- SPDX-License-Identifier: GPL-2.0-only -->

# Guest Linux Drivers

Guest Linux Drivers are the TuxOnAPE-specific platform and endpoint additions
to the pinned upstream stable Linux 6.12.112 Guest Linux Kernel. The ordered
patch series, configuration, and build/fetch wrappers are tracked by the
project; the upstream clone is ignored. Code-facing A9 identifiers remain
unchanged in implementation references.

Functions named under **Downstream — implemented by** link to the curated
[Guest Linux Driver Endpoint Reference](../implementation/a9-linux.md#a9-linux-endpoint-reference),
which describes their inputs, results, and ordering and links the defining
patches.
End-to-end endpoint behavior is traced from the corresponding System
Architecture feature rather than repeated in this component document.

## Static architecture

### Component context

```mermaid
flowchart TB
    Monitor[Guest Boot Monitor]
    Userspace[Selected Guest Userspace]
    Service[Host APE Service]
    RAM[A9-visible shared RAM]
    AGIC[APE AGIC and AMISC]

    subgraph Kernel[Guest Linux Kernel]
        Core[Linux core subsystems]
        subgraph Drivers[Guest Linux Drivers]
            Platform[ARM Tegra APE platform]
            Bridge[Tegra APE AGIC bridge]
            Doorbell[APE doorbell provider]
            Console[hvc_ape console]
            Net[ape_net Ethernet]
            Control[ape_control lifecycle]
            Services[ape_services RTC and HWRNG]
            Crash[ape_crash reporting]
        end

        Platform --> Core
        Bridge --> Core
        Bridge --> Doorbell
        Doorbell --> Console
        Doorbell --> Net
        Doorbell --> Control
        Doorbell --> Services
        Crash -->|publish host hint| Doorbell
        Console --> Core
        Net --> Core
        Control --> Core
        Services --> Core
        Core -->|die notifier and kmsg dump| Crash
    end

    Monitor -->|zImage and DTB handoff| Platform
    Userspace <-->|hvc, netdev, RTC, HWRNG and system lifecycle| Core
    Service <-->|shared state and payloads| RAM
    RAM <--> Console
    RAM <--> Net
    RAM <--> Control
    RAM <--> Services
    RAM <--> Crash
    AGIC <-->|mailbox doorbells| Bridge
```

The surrounding kernel APIs and ABIs are introduced by the
[Linux Kernel](linux-kernel.md#linux-kernel) element. This page documents only
the project-specific drivers and their integration with those facilities.

### Interfaces

<!-- interface-index:start -->
| Exposed interface | Consumers | Purpose and traceability |
|---|---|---|
| <a id="interface-linux-console"></a>HVC console and TTY endpoint | Guest userspace and Operator Terminal | Provide early and interactive console access over the shared byte rings.<br/><em>Required by:</em> [Guest Buildroot Userspace — Interactive Runtime Access](a9-userspace.md#interactive-runtime-access), [Guest Ubuntu Userspace — Interactive Runtime Access](ubuntu-userspace.md#interactive-runtime-access), [Host APE Service — Linux Diagnostic Profile](ape-service.md#linux-diagnostic-profile)<br/><em>Realized by:</em> [Console Endpoint](#console-endpoint)<br/><em>Defined by:</em> [Console Transport data contract](../../include/uapi/ape_linux.h) |
| <a id="interface-linux-ethernet"></a>Ethernet network device | Guest Linux Kernel and selected guest userspace | Connect the guest network stack to the shared-memory Ethernet transport.<br/><em>Required by:</em> [Guest Buildroot Userspace — Interactive Runtime Access](a9-userspace.md#interactive-runtime-access), [Guest Ubuntu Userspace — Interactive Runtime Access](ubuntu-userspace.md#interactive-runtime-access), [Guest Buildroot Userspace — NFS Mount Flow](a9-userspace.md#nfs-mount-flow), [Guest Buildroot Userspace — Recovery NFS-root Handoff](a9-userspace.md#recovery-nfs-root-handoff), [Guest Ubuntu Userspace — Direct NFS-root Operation](ubuntu-userspace.md#direct-nfs-root-operation)<br/><em>Realized by:</em> [Ethernet Endpoint](#ethernet-endpoint)<br/><em>Defined by:</em> [Ethernet Transport data contract](../../include/ape_net.h) |
| <a id="interface-linux-lifecycle"></a>Poweroff and restart handlers | Guest Linux Kernel and Host APE Service | Coordinate guest lifecycle requests and acknowledgements.<br/><em>Realized by:</em> [Lifecycle Control](#lifecycle-control)<br/><em>Defined by:</em> [Lifecycle Control data contract](../../include/ape_control.h) |
| <a id="interface-linux-time-entropy"></a>RTC and hardware-random devices | Guest Linux Kernel and selected guest userspace | Consume host time and entropy through standard guest interfaces.<br/><em>Realized by:</em> [Time and Entropy Services](#time-and-entropy-services)<br/><em>Defined by:</em> [Time and Entropy data contract](../../include/ape_services.h) |
| <a id="interface-linux-crash"></a>Crash-report publication | Host APE Service | Preserve guest oops and panic information in shared memory.<br/><em>Realized by:</em> [Crash Reporting](#crash-reporting)<br/><em>Defined by:</em> [Crash Reporting data contract](../../include/ape_crash.h) |
| <a id="interface-linux-crash-test-trigger"></a>Guest crash-test trigger | System verification | Inject a development-only fault or hang to verify crash reporting and forced recovery.<br/><em>Required by:</em> [Verification — Crash Reporting](../verification/system.md#crash-reporting), [Verification — Live Fault Injection](../verification/system.md#live-fault-injection)<br/><em>Realized by:</em> [Crash Reporting](#crash-reporting)<br/><em>Defined by:</em> [Guest crash-test trigger](../implementation/a9-linux.md#guest-crash-test-trigger) |
<!-- interface-index:end -->

### Project dependencies

<!-- project-dependency-index:start -->
| Provider | Required interfaces |
|---|---|
| [Guest Boot Monitor](a9-boot-monitor.md#guest-boot-monitor) | • [ARM zImage entry contract](a9-boot-monitor.md#interface-monitor-linux-handoff) — Transfer execution with the validated DTB and Linux register convention.<br/><em>Required by:</em> [Clock and Timer Contract](#clock-and-timer-contract) |
| [Host APE Kernel Driver](ape-kmd.md#host-ape-kernel-driver) | • [Guest doorbell endpoint](ape-kmd.md#interface-kmd-guest-doorbell) — Deliver host-to-guest notifications through mailbox 1 and APE AGIC.<br/><em>Required by:</em> [Doorbell Dispatch](#doorbell-dispatch) |
| [Host APE Service](ape-service.md#host-ape-service) | • [Host transport endpoints](ape-service.md#interface-service-transport-backends) — Complete host-side notification, console, Ethernet, service, lifecycle, and crash handling.<br/><em>Required by:</em> [Doorbell Dispatch](#doorbell-dispatch), [Console Endpoint](#console-endpoint), [Ethernet Endpoint](#ethernet-endpoint), [Time and Entropy Services](#time-and-entropy-services), [Lifecycle Control](#lifecycle-control), [Crash Reporting](#crash-reporting)<br/><br/>• [Guest boot and mount policy](ape-service.md#interface-service-guest-boot-policy) — Publish private-link, root-filesystem, and optional development-mount policy.<br/><em>Required by:</em> [Direct NFS-root Boot](#direct-nfs-root-boot) |
| [Host–Guest Shared ABI](shared-abi.md#hostguest-shared-abi) | • [Host control, boot, and early-diagnostics ABI](shared-abi.md#interface-abi-host-control) — Define host ioctls, event bits, the boot descriptor, monitor console, and early exception record.<br/><em>Required by:</em> [Doorbell Dispatch](#doorbell-dispatch), [Console Endpoint](#console-endpoint)<br/><br/>• [Shared-memory layout and ownership ABI](shared-abi.md#interface-abi-memory-layout) — Reserve the low-memory protocol area, locate shared objects relative to the A9 allocation, and define field ownership and publication lifetimes.<br/><em>Required by:</em> [Console Endpoint](#console-endpoint), [Ethernet Endpoint](#ethernet-endpoint), [Time and Entropy Services](#time-and-entropy-services), [Lifecycle Control](#lifecycle-control), [Crash Reporting](#crash-reporting), [Shared-memory Software Access](#shared-memory-software-access)<br/><br/>• [Ethernet transport ABI](shared-abi.md#interface-abi-ethernet) — Define fixed-slot bidirectional Ethernet queues and link state.<br/><em>Required by:</em> [Ethernet Endpoint](#ethernet-endpoint)<br/><br/>• [Time-and-entropy services ABI](shared-abi.md#interface-abi-services) — Define the host time snapshot and host-to-guest entropy ring.<br/><em>Required by:</em> [Time and Entropy Services](#time-and-entropy-services)<br/><br/>• [Lifecycle-control ABI](shared-abi.md#interface-abi-lifecycle) — Define sequenced poweroff commands and guest poweroff/restart state.<br/><em>Required by:</em> [Lifecycle Control](#lifecycle-control)<br/><br/>• [Crash-report ABI](shared-abi.md#interface-abi-crash) — Define stable oops/panic metadata, registers, description, and printk tail.<br/><em>Required by:</em> [Crash Reporting](#crash-reporting) |
<!-- project-dependency-index:end -->

### External dependencies

<!-- external-dependency-index -->

<a id="driver-structure"></a>

### Structure

The APE-specific drivers have distinct standard Linux integration points. The
table names each project-owned driver, the Linux API it consumes, and
the host–guest or hardware contract at its other boundary:

| Driver | Required Linux integration | Provided endpoint or external contract |
|---|---|---|
| ARM Tegra APE platform | machine selection, DT population, timers and memory | Monitor-provided CPU state and host-patched DT |
| Tegra APE AGIC bridge | secondary irqchip domain | APE AGIC and parent interrupt |
| APE doorbell provider | platform driver and atomic notifier chain | AMISC mailbox bits |
| `hvc_ape` | earlycon, HVC console and TTY | `ape_linux_console_shared` |
| `ape_net` | Ethernet netdev and NAPI | `ape_net_shared`, `ape_net_desc`, `ape_net_index`, and `ape_net_status` |
| `ape_control` | sys-off poweroff and restart handlers | `ape_control_shared` |
| `ape_services` | RTC and HWRNG devices | `ape_services_shared` |
| `ape_crash` | die notifier and kmsg dumper | `ape_crash_shared` |

The contract types are indexed by
[Shared ABI — Data Structure Catalog](shared-abi.md#data-structure-catalog).

### Platform model

The A9 is selected as an ARMv7 Tegra platform but does not boot through the
normal Tegra primary-CPU path. Its minimal DT describes:

- one Cortex-A9 CPU and Linux-visible RAM;
- the A9 private timer and local interrupt resources;
- the host-owned APE AGIC as a secondary interrupt domain;
- the shared mailbox doorbell provider;
- the shared HVC console and fixed-slot Ethernet device;
- lifecycle, time/entropy, and crash-reporting pages; and
- the optional initramfs and command line inserted by the host loader.

Linux owns guest CPU execution. The host retains authority over SMMU
mappings, APE clocks, reset, and APE MMIO outside the guest resources.
See the [Linux-entry and timer contract](#linux-entry-and-timer-contract)
for the monitor handoff.

The [Guest Device Tree bindings](#guest-device-tree-bindings) define the
fixed platform identities and addresses. The host supplies per-boot memory,
timer, and image policy.

### Hardware boundary

The guest drivers inherit the monitor-established Cortex-A9 state and own the
A9 side of timer use, APE AGIC dispatch, AMISC mailbox acknowledgement, and
shared-memory publication. The detailed contracts are defined under
[Hardware–software interface](#hardwaresoftware-interface).

### Driver relationships

```mermaid
flowchart TB
    AGIC[APE secondary AGIC]
    Bell[ape-doorbell provider]
    HVC[hvc_ape]
    Net[ape_net]
    Control[ape-control]
    Services[ape-services]
    Crash[ape-crash]

    AGIC -->|interrupt 33| Bell
    Bell --> HVC
    Bell --> Net
    Bell --> Control
    Bell --> Services
    Crash -->|publish host hint| Bell
```

The doorbell provider owns the host-to-A9 AMISC mailbox interrupt. The
shared channel drivers consume its notifications, except the crash driver,
which only uses its guest-to-host publication path.

### Execution contexts and ownership

The guest has one Cortex-A9 CPU. Its drivers run in FIQ, hardirq, softirq,
workqueue, and process contexts. The owning features define each context's
execution restrictions and ownership rules.

| Execution paths | Owning feature |
|---|---|
| AGIC bridge, mailbox IRQ, atomic notifier dispatch | [Doorbell dispatch](#doorbell-dispatch) |
| HVC, earlycon, and panic console paths | [Console endpoint](#console-endpoint) |
| Ethernet transmit and receive NAPI | [Ethernet endpoint](#ethernet-endpoint) |
| Lifecycle work and final sys-off callbacks | [Lifecycle control](#lifecycle-control) |
| RTC and HWRNG reads | [Time and entropy services](#time-and-entropy-services) |
| Die notifier and kmsg dump | [Crash reporting](#crash-reporting) |
| Single-producer and single-consumer shared rings | [Shared-memory software access](#shared-memory-software-access) |

<a id="feature-map"></a>

## Dynamic architecture

The dynamic view describes endpoint behavior and links onward to the kernel
routines and tracked patches that implement it.

### Interface-realizing features

#### Console endpoint

HVC and the doorbell provider are built in and bind to the fixed Device Tree
for one generation. HVC supports neither sysfs bind and unbind nor dynamic
removal or replacement. Probe clears
its shared mapping pointer on failure, publishes IRQ_READY only after its
notifier is registered, and rescans pending input after success. Console
paths cannot block on host progress. Normal writes return partial progress
or `-EAGAIN`. Early and panic paths bound their retries and account for drops.

```mermaid
sequenceDiagram
    participant Kernel as Guest Linux Kernel
    participant HVC as hvc_ape
    participant Ring as Shared Console Rings
    participant Host as Host APE Service

    opt early console configured
        Kernel->>HVC: validate the mapped ring and install the early writer<br/><i>earlycon API — ape_earlycon_setup()</i>
        Kernel->>HVC: write early output with bounded retries<br/><i>earlycon API — ape_early_write()</i>
    end
    Kernel->>HVC: write console bytes<br/><i>HVC API — hvc_ape_put_chars()</i>
    alt host receive ring has space
        HVC->>Ring: publish bytes<br/><i>Host–Guest Shared ABI — ape_linux_console_shared.rx_*</i>
        HVC->>Host: ring console doorbell<br/><i>APE mailbox protocol — APE_LINUX_MBOX_CONSOLE_RX</i>
    else ring full
        HVC-->>Kernel: return -EAGAIN or count dropped bytes and report success during an oops<br/><i>HVC API — hvc_ape_put_chars() return value</i>
        Host->>Ring: consume bytes and publish space<br/><i>Host–Guest Shared ABI — ape_linux_console_shared.rx_consumer</i>
        opt guest IRQ delivery is ready
            Host-->>HVC: ring the console rescan doorbell<br/><i>APE mailbox protocol — APE_LINUX_MBOX_CONSOLE_RX</i>
        end
    end
    Host->>Ring: publish terminal input<br/><i>Host–Guest Shared ABI — ape_linux_console_shared.tx_*</i>
    Host-->>HVC: ring console-input doorbell<br/><i>APE mailbox protocol — APE_LINUX_MBOX_CONSOLE_TX</i>
    HVC->>Ring: consume input<br/><i>Host–Guest Shared ABI — ape_linux_console_shared.tx_consumer</i>
    opt guest consumed input
        HVC->>Host: notify freed input space<br/><i>APE mailbox protocol — APE_LINUX_MBOX_CONSOLE_TX_SPACE</i>
    end
    HVC-->>Kernel: deliver received bytes<br/><i>HVC API — hvc_ape_get_chars()</i>
```

The implementation is introduced by
[`0004-tty-hvc-add-APE-shared-memory-console.patch`](../../guest/kernel/patches/0004-tty-hvc-add-APE-shared-memory-console.patch).
Bounded polling covers monitor/earlycon handoff; normal Linux operation uses
doorbell wakeups and shared-ring backpressure.

#### Ethernet endpoint

Transmit runs without sleeping and serializes the producer with IRQs saved.
On a full ring, it stops the queue, barriers, and rereads the consumer before
returning `NETDEV_TX_BUSY` with the skb still owned by the caller. Traffic
statistics use separate IRQ-safe serialization. NAPI serializes the guest RX
consumer, bounds work by its budget, and rereads the producer after completing
a poll so work arriving across completion gets rescheduled.

```mermaid
sequenceDiagram
    participant Kernel as Guest Linux Kernel
    participant Driver as APE Ethernet Driver
    participant Ring as Shared Ethernet Slots
    participant Host as Host APE Service

    Kernel->>Driver: transmit skb<br/><i>network device API — ape_net_start_xmit()</i>
    alt transmit slot available
        Driver->>Ring: copy frame and publish producer index<br/><i>Host–Guest Shared ABI — ape_net_shared.tx_producer.value</i>
        opt Ring was empty before publication
            Driver->>Host: ring transmit-ready doorbell<br/><i>APE mailbox protocol — APE_DOORBELL_NET_TX</i>
        end
    else transmit ring full
        Driver->>Kernel: stop netdev transmit queue<br/><i>network device API — netif_stop_queue()</i>
        Host->>Ring: consume frame and publish free slot<br/><i>Host–Guest Shared ABI — ape_net_shared.tx_consumer.value</i>
        Host-->>Driver: ring network-space doorbell<br/><i>APE mailbox protocol — APE_LINUX_MBOX_NET_TX_SPACE</i>
        Driver->>Kernel: wake transmit queue<br/><i>network device API — netif_wake_queue()</i>
    end
    Host->>Ring: publish received frame<br/><i>Host–Guest Shared ABI — ape_net_shared.rx_producer.value</i>
    Host-->>Driver: ring receive-ready doorbell<br/><i>APE mailbox protocol — APE_LINUX_MBOX_NET_RX</i>
    Driver->>Kernel: schedule receive polling<br/><i>NAPI API — napi_schedule()</i>
    Kernel->>Driver: run bounded receive poll<br/><i>NAPI API — ape_net_poll()</i>
    Driver->>Ring: validate published descriptor<br/><i>Host–Guest Shared ABI — ape_net_shared receive descriptors</i>
    alt Descriptor valid
        opt skb allocation succeeds
            Driver->>Ring: copy received payload<br/><i>Host–Guest Shared ABI — fixed Ethernet receive slot</i>
            Driver-->>Kernel: deliver received packet<br/><i>NAPI and network device APIs — napi_gro_receive()</i>
        end
        Driver->>Ring: release the valid slot<br/><i>Host–Guest Shared ABI — ape_net_shared.rx_consumer.value</i>
    else Descriptor malformed
        Driver->>Ring: publish FAILED without advancing the consumer<br/><i>Host–Guest Shared ABI — ape_net_shared.guest_status.value</i>
    end
    opt Poll released one or more slots
        Driver->>Host: notify host of receive space<br/><i>APE mailbox protocol — APE_DOORBELL_NET_RX_SPACE</i>
    end
```

The implementation is introduced by
[`0005-net-add-APE-shared-memory-Ethernet-driver.patch`](../../guest/kernel/patches/0005-net-add-APE-shared-memory-Ethernet-driver.patch).
NAPI bounds receive work while normal netdev backpressure bounds transmit.
The guest marks itself ready when the netdev opens. Carrier requires a
matching generation, a ready host with link up, and no failed endpoint.
Closing the netdev clears guest readiness. A bad generation or malformed
queue state drops carrier, stops the transmit queue, and publishes failure
to the host. Failure is terminal for the current transport generation.
Ordinary full queues use backpressure without changing carrier.

| Obligation | Evidence |
|---|---|
| Reject invalid attachment and descriptor data without consuming the malformed slot | [Guest transport endpoints](../verification/components.md#guest-transport-endpoints) exercises invalid geometry and the shared descriptor corpus. |
| Preserve FAILED across administrative down/up and reopen with a fresh generation | The same harness checks queue indices remain unchanged after failure and requires a fresh bind before reopening. |
| Transmit backpressure, NAPI rescheduling, and IRQ delivery | [Network stress](../verification/system.md#network-stress) exercises sustained traffic and forward progress on hardware. The guest endpoint code and its sequence define individual scheduling and skb ownership rules. The hardware throughput result alone does not prove each rule. |


#### Lifecycle control

The atomic callback only schedules request work. The sleepable workqueue
context observes the command and requests orderly shutdown or reboot.
Unregistration and work cancellation complete before freeing driver state.
Final sys-off callbacks do no sleeping work. They publish guest state and any
matching acknowledgement, notify the host, then wait in `wfi()` for reset.

```mermaid
sequenceDiagram
    participant Host as Host APE Service
    participant Bell as Doorbell Dispatcher
    participant Control as A9 Lifecycle Driver
    participant Kernel as Guest Linux Kernel

    Kernel->>Control: bind the driver before accepting lifecycle requests<br/><i>platform driver API — ape_control_probe()</i>
    Note over Control: Gate command work until both handlers are installed and READY is committed
    Host->>Bell: publish request and ring lifecycle doorbell<br/><i>Host–Guest Shared ABI — ape_control_shared command and sequence</i>
    Bell->>Control: schedule lifecycle work<br/><i>Guest doorbell notifier API — lifecycle notifier callback</i>
    Control->>Kernel: enqueue request processing from the notifier<br/><i>workqueue API — schedule_work()</i>
    Control->>Control: ignore requests before READY or with zero or duplicate sequence<br/><i>Guest lifecycle implementation — ape_control_process_request()</i>
    alt Host requests orderly poweroff
        Control->>Kernel: request orderly poweroff<br/><i>sys-off handler API — orderly_poweroff(true)</i>
        Kernel->>Control: invoke the final poweroff handler<br/><i>sys-off handler API — ape_control_poweroff()</i>
        Control->>Host: publish completed poweroff and acknowledge the request<br/><i>Host–Guest Shared ABI — APE_CONTROL_STATE_POWEROFF</i>
    else Host requests orderly restart over the shared channel
        Control->>Kernel: request orderly reboot<br/><i>sys-off handler API — orderly_reboot()</i>
        Kernel->>Control: invoke the final restart handler<br/><i>sys-off handler API — ape_control_restart()</i>
        Control->>Host: publish restart state and acknowledge the request<br/><i>Host–Guest Shared ABI — APE_CONTROL_STATE_RESTART</i>
    end
    Note over Host,Control: The guest waits for the host to reset the A9
```

The managed `ape-linux reboot` command takes a separate path. The launcher
signals `apectl` with `SIGUSR1` to start a retained reset directly.

Lifecycle behavior is introduced by
[`0006-soc-ape-add-lifecycle-control-channel.patch`](../../guest/kernel/patches/0006-soc-ape-add-lifecycle-control-channel.patch).

#### Time and entropy services

Only the entropy read path consumes the ring. The atomic notification callback
only wakes the reader, which rechecks for available bytes.

```mermaid
sequenceDiagram
    participant Consumer as Guest Linux Kernel
    participant Driver as APE Services Driver
    participant Shared as Services Shared Page
    participant Host as Host APE Service

    Consumer->>Driver: bind the services driver before RTC and RNG use<br/><i>platform driver API — ape_services_probe()</i>
    Note over Driver: Register the doorbell notifier before exposing the RTC and HWRNG
    alt Read the RTC
        Consumer->>Driver: request host time<br/><i>RTC API — rtc_class_ops.read_time → ape_services_read_time()</i>
        Driver->>Shared: read stable host-time sequence<br/><i>Host–Guest Shared ABI — ape_services_shared.time_sequence</i>
        Driver-->>Consumer: return translated time snapshot<br/><i>RTC API — ape_services_read_time()</i>
    else Read entropy
        Consumer->>Driver: request random bytes<br/><i>hwrng API — hwrng.read → ape_services_hwrng_read()</i>
        Driver->>Shared: check available bytes<br/><i>Host–Guest Shared ABI — entropy ring indices</i>
        alt bytes available
            Driver->>Shared: consume up to the requested size<br/><i>Host–Guest Shared ABI — entropy consumer index</i>
            Driver-->>Consumer: return bytes read, which may be fewer than requested<br/><i>hwrng API — ape_services_hwrng_read()</i>
        else ring empty
            Driver->>Shared: increment refill request counter<br/><i>Host–Guest Shared ABI — ape_services_shared.entropy_requests</i>
            Driver->>Host: ring services doorbell<br/><i>APE mailbox protocol — services event bit</i>
            alt nonblocking read
                Driver-->>Consumer: return zero after a successful request<br/><i>hwrng API — ape_services_hwrng_read()</i>
            else blocking read
                Host->>Shared: publish newly obtained random bytes<br/><i>Host–Guest Shared ABI — entropy producer index</i>
                Host-->>Driver: ring services doorbell<br/><i>APE mailbox protocol — services event bit</i>
                Driver->>Shared: recheck availability and consume bytes<br/><i>Host–Guest Shared ABI — entropy consumer index</i>
                Driver-->>Consumer: return bytes read<br/><i>hwrng API — ape_services_hwrng_read()</i>
            end
        end
    end
```

These services are introduced by
[`0007-soc-ape-add-host-time-and-entropy-services.patch`](../../guest/kernel/patches/0007-soc-ape-add-host-time-and-entropy-services.patch).
The RTC reader retries odd or changing sequences without accepting partial
fields. The acceptance check is reached only after reading both sequence
values; the isolated snapshot test exercises these retries and invalid input.
A writer that stops on an odd sequence can hold the RTC reader indefinitely.
An empty blocking entropy read remains interruptible. The guest has no
stand-alone provider after the host stops serving the page.

#### Crash reporting

Die and dump callbacks run without sleeping, publish into preallocated storage,
and reject nested or concurrent record publication. The Host APE Service owns
persistent file I/O.

```mermaid
sequenceDiagram
    participant Kernel as Guest Linux Kernel
    participant Driver as APE Crash Driver
    participant Shared as Crash Shared Page
    participant Host as Host APE Service

    Kernel->>Driver: bind the crash driver and register capture callbacks<br/><i>platform driver API — ape_crash_probe()</i>
    opt ARM die notification
        Kernel->>Driver: capture registers and fault provenance<br/><i>die notifier API — ape_crash_die()</i>
    end
    Kernel->>Driver: deliver an oops or panic log dump<br/><i>kmsg dumper API — ape_crash_dump()</i>
    Driver->>Shared: begin odd sequence and write record<br/><i>Host–Guest Shared ABI — ape_crash_shared.sequence and payload</i>
    Driver->>Shared: publish even stable sequence<br/><i>Host–Guest Shared ABI — ape_crash_shared.sequence</i>
    opt Recoverable oops
        Driver->>Driver: Defer the host notification to workqueue context
    end
    Driver->>Host: ring crash doorbell<br/><i>APE mailbox protocol — crash event bit</i>
    Host->>Shared: copy stable record<br/><i>Host–Guest Shared ABI — ape_crash_shared</i>
```

Crash reporting is introduced by
[`0009-soc-ape-add-host-visible-crash-reporting.patch`](../../guest/kernel/patches/0009-soc-ape-add-host-visible-crash-reporting.patch)
with later correctness patches in the same series.
The panic path notifies the host immediately after publishing, since it
cannot rely on scheduled work running. An oops uses deferred notification,
and removal cancels pending notification work before releasing state.
The development-only fault triggers in verification exercise these paths.

### Supporting features

#### Clock and timer contract

```mermaid
sequenceDiagram
    participant Service as Host APE Service
    participant DT as Guest Device Tree
    participant Kernel as Guest Linux Kernel

    Service->>Service: Read verified host clock policy before constructing the DT
    Service->>DT: replace timer clock frequency<br/><i>Device Tree ABI — timer clock-frequency property</i>
    Note over Service,Kernel: Host boot control verifies the timer contract before guest execution
    Kernel->>DT: read fixed timer description<br/><i>Device Tree ABI — timer clock-frequency property</i>
```

The A9 does not perform DVFS. Before each boot, the Host APE Service replaces the
timer clock frequency in the DT with the divided rate reported by the Host APE Kernel Driver.
The boot ioctl rejects a mismatch immediately before reset release. Linux then
uses that fixed description for sched-clock, clocksource, and local timer
operation throughout the A9 lifetime.

#### Doorbell dispatch

The FIQ bridge captures the AGIC acknowledgement token and raises private
SGI 15. Its handoff uses a single token on the supported single-CPU interrupt
route. It performs no notifier dispatch or allocation in FIQ. The Linux
hardirq path clears and reads back mailbox 1 before calling atomic notifiers.
Those callbacks cannot block.

The provider publishes its singleton only after IRQ setup. Consumer
registration defers until then, and unregistration drains in-flight callbacks
before the consumer frees its state. The built-in provider remains bound for
the generation. Sysfs bind and unbind and dynamic removal or replacement of
its Device Tree node are unsupported.

The guest DT is a trusted platform contract. Its register and shared-channel
resources must cover the entire windows in the shared ABI and the mailbox
register range before any driver uses them. Console, Ethernet, lifecycle,
time/entropy, crash, and doorbell probes reject missing or short resources
before reading shared headers or registers. The APE AGIC checks its full
4 KiB distributor and the CPU interface through the active-priority registers
before initialization. These checks cover resource length. The supported DT
still supplies the correct physical addresses, access attributes, and routing.

```mermaid
sequenceDiagram
    participant AGIC as APE AGIC
    participant Kernel as Guest Linux Kernel
    participant Drivers as Guest Linux Drivers
    participant Mailbox as AMISC Mailbox 1

    AGIC->>Kernel: raise mapped guest interrupt 33<br/><i>generic IRQ API — APE mailbox-full1 IRQ</i>
    Kernel->>Drivers: dispatch registered handler<br/><i>generic IRQ API — ape_doorbell_interrupt()</i>
    Drivers->>Mailbox: read and acknowledge mailbox<br/><i>APE mailbox protocol — AMISC_MAILBOX1 event payload</i>
    Drivers->>Kernel: publish decoded event bits<br/><i>Linux notifier API — atomic_notifier_call_chain()</i>
    Note over Kernel,Drivers: HVC and Ethernet rescan on every hint. Lifecycle and entropy filter their channel bits.
    Kernel->>Drivers: request console-state rescan<br/><i>Guest doorbell notifier API — hvc_ape_doorbell()</i>
    Kernel->>Drivers: update link and schedule receive polling<br/><i>Guest doorbell notifier API — ape_net_doorbell()</i>
    opt Lifecycle event bit set
        Kernel->>Drivers: schedule lifecycle work<br/><i>Guest doorbell notifier API — ape_control_doorbell()</i>
    end
    opt Services event bit set
        Kernel->>Drivers: wake entropy waiter<br/><i>Guest doorbell notifier API — ape_services_doorbell()</i>
    end
```

The AGIC bridge is introduced by
[`0002-irqchip-gic-support-the-Tegra-APE-secondary-AGIC.patch`](../../guest/kernel/patches/0002-irqchip-gic-support-the-Tegra-APE-secondary-AGIC.patch)
and the shared dispatcher by
[`0003-soc-ape-add-shared-mailbox-doorbell-provider.patch`](../../guest/kernel/patches/0003-soc-ape-add-shared-mailbox-doorbell-provider.patch).

#### Direct NFS-root boot

```mermaid
sequenceDiagram
    participant Service as Host APE Service
    participant Kernel as Guest Linux Kernel
    participant Net as APE Ethernet Driver
    participant Server as Host NFS Server
    participant Init as Ubuntu systemd

    Service->>Kernel: boot with IP and NFS-root arguments<br/><i>ARM Linux boot ABI — DT chosen.bootargs</i>
    Kernel->>Net: bind built-in platform driver<br/><i>platform driver API — ape_net_probe()</i>
    Net->>Kernel: register Ethernet device before root mounting<br/><i>network device API — devm_register_netdev()</i>
    Kernel->>Net: apply static boot-time IPv4 policy<br/><i>IP autoconfiguration boot ABI — ip= kernel parameter</i>
    Kernel->>Server: mount the Ubuntu export over eth0<br/><i>NFSv3 — kernel nfsroot mount</i>
    Kernel->>Kernel: install NFS mount as root filesystem<br/><i>Linux VFS API — ROOT_NFS mount</i>
    Kernel->>Init: execute /sbin/init<br/><i>Linux process ABI — execve("/sbin/init")</i>
```

The Ubuntu configuration relies on built-in `CONFIG_IP_PNP`,
`CONFIG_NFS_FS`, `CONFIG_NFS_V3`, `CONFIG_ROOT_NFS`, and `CONFIG_APE_NET`.
Because the root mount occurs before userspace, the Host APE Service holds A9 in
reset until TAP addressing is configured and the NFS Server passes the
initial liveness check. Mount failures remain
visible on the early console but cannot fall back to a local shell; the
recovery-mediated Buildroot configuration provides that separate behavior.

#### Shared-memory software access

Shared rings have one producer and one consumer per direction. The host
changes the reset generation only after stopping the previous guest.

<!-- dynamic-contract: invariants -->

The guest shared regions use default device mappings (`ioremap` for early
console, `devm_platform_ioremap_resource` for platform drivers), not cached
normal-memory pointers. Linux `Documentation/memory-barriers.txt`, section
*KERNEL I/O BARRIER EFFECTS*, orders accesses to the same default I/O mapping
even for relaxed accessors. Relaxed accessors do not provide the corresponding
guarantees for ordinary cached memory or a differently attributed mapping.
The ARM implementations are in `arch/arm/include/asm/io.h` and `barrier.h`.
The guest configuration enables `CONFIG_ARM_DMA_MEM_BUFFERABLE`. In that
configuration `mb()` uses a full DSB and `wmb()` uses a store-only DSB.
A slot release after reading payload uses the full barrier.

| Endpoint | Publication and consumption mechanism |
|---|---|
| Console | Relaxed byte/index I/O accesses within one mapped region; `wmb()` before producer publication and `rmb()` before payload reads. Full `mb()` orders payload reads before consumer publication. |
| Ethernet | Ordered `readl`/`writel` and I/O-copy helpers, explicit `wmb()` before producer publication and `rmb()` before descriptor/payload consumption. Full `mb()` orders the I/O reads and descriptor clearing before slot release. The `smp_mb()` at queue stop is a separate lost-wakeup recheck, not the shared-payload publication barrier. |
| Lifecycle | Ordered field accesses, command-before-sequence publication, and a read barrier before consuming a newly observed command. |
| RTC | Skip odd sequences. Read barriers surround the time fields. Retry unless the final sequence matches the initial even value. |
| Entropy | Observe the producer before reading available bytes with ordered `readb()`. Full `mb()` orders the byte reads before consumer publication. |
| Crash | Record and text I/O writes precede `wmb()` and publication of the stable even sequence. |

See [Shared-memory publication sequence](#shared-memory-publication-sequence) for the guest-to-host ordering and [Publication and notifications](shared-abi.md#publication-and-notifications) for both mailbox directions.

The doorbell provider orders shared publication before its mailbox write.
Host endpoints pair these contracts with acquire/release accesses to their
coherent allocation. These arguments depend on the existing mapping attributes;
changing to cached guest mappings requires a new ordering and coherency review.
The component verification checks RTC snapshot acceptance and retry. The
system cases for [Network Stress](../verification/system.md#network-stress),
[Lifecycle Continuity](../verification/system.md#lifecycle-continuity),
[Time, Entropy, and NFS](../verification/system.md#time-entropy-and-nfs), and
[Crash Reporting](../verification/system.md#crash-reporting) exercise the
corresponding endpoints on the tested board and workload. These tests cannot
establish that every required memory barrier is present or correctly placed.
The [ordering check](../verification/components.md#shared-memory-ordering)
guards the documented landmarks and models the required visibility
relationships. Changes to the mapping attributes or accessors also require
review against the ARM and Linux I/O ordering rules.

If a shared header, generation, index distance, descriptor, or sequence is
invalid, the endpoint fails closed or drops the malformed item according to
its channel contract; it must not derive an address outside the fixed shared
region. Loss or coalescing of a doorbell cannot lose payload because the
authoritative state remains in shared memory and is rescanned.



## Hardware–software interface

The Guest Linux Kernel inherits a running Cortex-A9 and a host-defined hardware
description; it does not perform the host's clock, reset, EVP, or SMMU setup.
The project-specific guest drivers own only the following hardware-facing
contracts.

### Guest Device Tree bindings

The root compatible `tuxonape,tegra210-ape` identifies the A9 board
description. The interrupt-controller compatible `tuxonape,tegra210-ape-gic`
selects the APE GIC setup with the FIQ-to-SGI bridge described in
[Shared-memory software access](#shared-memory-software-access).

The tracked DTS is the executable guest-platform contract. The Host APE Service may replace memory,
timer, command-line, initramfs, and NFS properties before boot, but it must not
change the device identities or interrupt topology below:

| Platform object | Device Tree contract | Project use |
|---|---|---|
| Cortex-A9 CPU | `arm,cortex-a9`, CPU 0 | The only guest CPU |
| Private GIC | distributor `0x00c01000`, CPU interface `0x00c00100` | Primary ARM interrupt controller |
| Global timer | `0x00c00200`, GIC PPI 11, rising edge | Guest clocksource and sched-clock input |
| Local timer | `0x00c00600`, GIC PPI 13, rising edge | Per-CPU clockevent |
| APE AGIC bridge | distributor `0x702f9000`, CPU interface `0x702fa000` | Secondary interrupt domain owned and routed by the Host APE Kernel Driver |
| AMISC doorbell | `tuxonape,ape-doorbell` at `0x702ec000`, AGIC SPI index 1 / hardware ID 33, level high | Host-to-guest notification provider |
| Console | `tuxonape,ape-console` at A9 address `0x80001000`, size `0x1000` | Shared HVC rings |
| Lifecycle control | `tuxonape,ape-control` at `0x80003000`, size `0x1000` | Poweroff and restart protocol |
| Time and entropy | `tuxonape,ape-services` at `0x80004000`, size `0x1000` | RTC and HWRNG backing state |
| Crash report | `tuxonape,ape-crash` at `0x80005000`, size `0x9000` | Oops and panic publication |
| Ethernet transport | `tuxonape,ape-net` at `0x80100000`, size `0x200000` | Fixed-slot network transport |
| Reserved control area | `0x80000000–0x8000ffff`, `no-map` | Monitor and host–guest control state excluded from Linux RAM |
| Guest RAM | starts at `0x81000000`; size is replaced for the selected allocation | Memory managed by the Guest Linux Kernel |

The addresses above are A9-visible addresses. They describe an intentionally
small, synthetic platform rather than assigning the physical Tegra devices to
the guest. Project-defined compatible strings use the `tuxonape,` prefix.

### Linux-entry and timer contract

The Guest Boot Monitor enters the zImage with the ARM DT boot convention,
interrupts masked, and caches and MMU disabled. The host-patched DT describes
the exact A9-visible RAM interval, private timer resources, fixed divided timer
frequency, APE AGIC, AMISC mailbox window, and shared channel regions. Linux
must treat the timer frequency as fixed for that boot generation and must not
attempt A9 DVFS or remap host-owned memory. The timer frequency is supplied by
the host-patched DT rather than derived from an AMISC or AGIC register.

### AGIC and mailbox sequence

The supported DT describes one A9 CPU with one serialized AGIC forwarding
source. The private GIC reserves self-SGI 15 for this bridge. Of the APE AGIC
sources, only mailbox-full1 (SPI 33) is enabled and routed to this A9 path.
An IAR read transitions the level-triggered SPI to active. If the level
remains asserted or reasserts before EOI, the SPI can become active and
pending, but the CPU interface cannot acknowledge it again until the active
instance completes. With one CPU and no second eligible source, a new
acknowledgement cannot overwrite the one retained for the self-SGI.

The ordinary GIC IRQ handler also polls the APE CPU interface after draining
the private GIC. It can dispatch an eligible APE interrupt directly, without
using the retained slot. If FIQ already claimed the SPI, the ordinary path
cannot acknowledge the same active instance. The configured SPI carries
no SGI source-CPU information.
If the private handler cannot dispatch an acknowledged interrupt, it writes
the original token for EOI. After dispatch of the supported SPI, Linux writes
the SPI ID, which is sufficient for this source.
A new routing or SMP topology needs a different forwarding contract.

The APE AGIC delivers Group 0 interrupts to the Cortex-A9 FIQ input.

```mermaid
sequenceDiagram
    participant AGIC as APE AGIC
    participant FIQ as Cortex-A9 FIQ Handler
    participant GIC as Private GIC
    participant Bell as Bridged Guest IRQ Path
    participant Mailbox as AMISC Mailbox 1

    AGIC->>FIQ: assert Group 0 interrupt<br/><i>APE hardware interface — AGIC interrupt 33</i>
    FIQ->>AGIC: acknowledge and retain interrupt token<br/><i>ARM GIC CPU interface — GICC_IAR</i>
    FIQ->>GIC: raise self-SGI 15<br/><i>ARM GIC distributor interface — GICD_SGIR</i>
    GIC->>Bell: deliver the self-SGI<br/><i>APE hardware interface — private GIC SGI 15</i>
    Bell->>Mailbox: read, clear and read back mailbox 1<br/><i>APE hardware interface — AMISC_MAILBOX1</i>
    Bell->>AGIC: complete the supported SPI by interrupt ID<br/><i>ARM GIC CPU interface — GICC_EOIR</i>
```

Retain the AGIC acknowledgement token across the private-GIC SGI. For
mailbox-full1 interrupt 33, clear and read back any nonzero value before
completing the level-triggered source. Only valid messages are dispatched. The IRQ chip’s end-of-interrupt callback completes
the AGIC SPI by writing its interrupt ID after dispatch. An unhandled token
is returned unchanged. See [Doorbell Dispatch](#doorbell-dispatch)
for software dispatch and endpoint notification.

### Shared-memory publication sequence

```mermaid
sequenceDiagram
    participant Producer as Guest Producer
    participant Shared as Coherent Shared RAM
    participant Mailbox as AMISC Mailbox 0
    participant HostIRQ as Host Mailbox IRQ

    Producer->>Shared: write payload and descriptor fields<br/><i>Host–Guest Shared ABI — channel payload and descriptor</i>
    Producer->>Producer: order payload stores before publication
    Producer->>Shared: publish producer index or stable even sequence<br/><i>Host–Guest Shared ABI — channel producer index or sequence</i>
    Producer->>Mailbox: publish coalescible hint after shared state<br/><i>APE mailbox protocol — mailbox 0 event payload</i>
    Mailbox-->>HostIRQ: assert the host mailbox interrupt<br/><i>APE hardware interface — mailbox-full0 IRQ</i>
```

The host-side IRQ acknowledgement and subsequent channel consumption are
described by [Doorbell delivery](system.md#doorbell-delivery) and
[Shared ABI publication](shared-abi.md#publication-and-notifications).

Guest consumers observe the producer or sequence, issue a read barrier before
reading payload, and publish released space only after the data has been
consumed. Crash publication writes the record body first and its stable
sequence last. These rules are part of the Host–Guest Shared ABI and remain
required even though the host allocation is coherent.

Map the guest shared regions with Device memory attributes. The guarantees
here apply to accesses through those mappings. Complete payload writes before
publishing availability, order payload reads after observing publication, and
complete consumption before publishing released space. Order publication
before the AMISC mailbox write. See [Shared-memory software access](#shared-memory-software-access)
for Linux accessors and per-channel implementation choices.

Patch ordering, build, configuration, and verification instructions are in
the [Guest Linux Kernel Source Guide](../../guest/kernel/README.md#a9-linux).
