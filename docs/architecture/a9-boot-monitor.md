<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Guest Boot Monitor

The Guest Boot Monitor is a small freestanding ARMv7 payload entered directly
from the APE reset vector. It creates a controlled boundary between host boot
policy and the Linux decompressor while providing diagnostics before any guest
driver is available. The remainder of this page calls it *the monitor*.

## Static architecture

### Component context

```mermaid
flowchart TB
    Service[Host APE Service]
    KMD[Host APE Kernel Driver]
    RAM[A9-visible shared RAM<br/>images, descriptor and console]
    Mailbox[AMISC mailbox]

    subgraph Monitor[Guest Boot Monitor]
        Reset[Reset entry and vectors<br/>start.S]
        Main[Monitor loop<br/>console.c]
        Console[Console ring endpoint]
        Exception[Exception capture<br/>exception.S]
        Handoff[Linux handoff]

        Reset --> Main
        Reset --> Exception
        Main --> Console
        Main --> Handoff
    end

    Linux[Guest Linux Kernel]

    Service -->|load images and descriptor| RAM
    KMD -->|program EVP and release reset| Reset
    RAM <--> Main
    RAM <--> Console
    Exception -->|early crash record| RAM
    Console -->|ready and console hints| Mailbox --> KMD
    Exception -->|crash hint| Mailbox
    Handoff -->|Linux-entry hint| Mailbox
    Handoff -->|validated zImage entry| Linux
```

### Interfaces

<!-- interface-index:start -->
| Exposed interface | Consumers | Purpose and traceability |
|---|---|---|
| <a id="interface-monitor-publication"></a>Monitor-ready, early-console, and early-crash publication | Host APE Service | Expose reset-stage progress and diagnostics through shared memory and mailbox hints.<br/><em>Required by:</em> [Host APE Service — Direct APE Diagnostics](ape-service.md#direct-ape-diagnostics)<br/><em>Realized by:</em> [Reset and Linux Handoff](#reset-and-linux-handoff), [Early Console Flow](#early-console-flow)<br/><em>Defined by:</em> [Host Control and Boot data contract](../../include/uapi/ape_linux.h), [Console Transport data contract](../../include/uapi/ape_linux.h) |
| <a id="interface-monitor-linux-handoff"></a>ARM zImage entry contract | Guest Linux Kernel | Transfer execution with the validated DTB and Linux register convention.<br/><em>Required by:</em> [Guest Linux Drivers — Clock and Timer Contract](a9-linux.md#clock-and-timer-contract), [Host APE Service — Linux Diagnostic Profile](ape-service.md#linux-diagnostic-profile)<br/><em>Realized by:</em> [Reset and Linux Handoff](#reset-and-linux-handoff)<br/><em>Defined by:</em> [Host Control and Boot data contract](../../include/uapi/ape_linux.h) |
<!-- interface-index:end -->

### Project dependencies

<!-- project-dependency-index:start -->
| Provider | Required interfaces |
|---|---|
| [Host APE Kernel Driver](ape-kmd.md#host-ape-kernel-driver) | • [Reset-stage execution control](ape-kmd.md#interface-kmd-reset-entry) — Establish the EVP reset entry and release the Cortex-A9 from a controlled state.<br/><em>Required by:</em> [Reset and Linux Handoff](#reset-and-linux-handoff) |
| [Host APE Service](ape-service.md#host-ape-service) | • [Boot images and descriptor publication](ape-service.md#interface-service-boot-publication) — Load and publish the selected guest images and validated boot descriptor.<br/><em>Required by:</em> [Reset and Linux Handoff](#reset-and-linux-handoff)<br/><br/>• [Host transport endpoints](ape-service.md#interface-service-transport-backends) — Complete host-side notification, console, Ethernet, service, lifecycle, and crash handling.<br/><em>Required by:</em> [Early Console Flow](#early-console-flow) |
| [Host–Guest Shared ABI](shared-abi.md#hostguest-shared-abi) | • [Host control, boot, and early-diagnostics ABI](shared-abi.md#interface-abi-host-control) — Define host ioctls, event bits, the boot descriptor, monitor console, and early exception record.<br/><em>Required by:</em> [Reset and Linux Handoff](#reset-and-linux-handoff), [Early Console Flow](#early-console-flow)<br/><br/>• [Shared-memory layout and ownership ABI](shared-abi.md#interface-abi-memory-layout) — Reserve the low-memory protocol area, locate shared objects relative to the A9 allocation, and define field ownership and publication lifetimes.<br/><em>Required by:</em> [Reset and Linux Handoff](#reset-and-linux-handoff), [Early Console Flow](#early-console-flow) |
<!-- project-dependency-index:end -->

### Hardware boundary

The monitor owns Cortex-A9 CPU state from EVP entry until Linux zImage entry.
The reset-entry, shared-state publication, and Linux-entry contracts are
defined under [Hardware–software interface](#hardwaresoftware-interface).

<a id="feature-map"></a>

## Dynamic architecture

The dynamic view describes reset-stage behavior and links onward to the
routines that implement it.

### Interface-realizing features

#### Reset and Linux handoff

```mermaid
sequenceDiagram
    participant KMD as Host APE Kernel Driver
    participant Monitor as Guest Boot Monitor
    participant Service as Host APE Service
    participant Linux as Guest Linux Kernel

    Service->>Monitor: publish boot descriptor before reset release<br/><i>Host–Guest Shared ABI — struct ape_linux_boot_desc</i>
    KMD->>Monitor: release reset at EVP entry<br/><i>Reset-stage execution control — EVP reset vector</i>
    Monitor->>Service: initialize and publish shared console<br/><i>Host–Guest Shared ABI — APE_LINUX_CONSOLE_FLAG_READY</i>
    Monitor-->>Service: send monitor-readiness hint<br/><i>Host–Guest Shared ABI — APE_LINUX_MBOX_MONITOR_READY</i>
    Monitor->>Monitor: validate descriptor and image ranges<br/><i>Guest Boot Monitor C implementation — maybe_boot_linux()</i>
    Monitor->>Service: publish Linux-entry state<br/><i>Host–Guest Shared ABI — APE_LINUX_BOOT_ENTERED</i>
    Monitor->>Monitor: prepare Linux entry state<br/><i>Guest Boot Monitor C interface — monitor_enter_linux()</i>
    Monitor->>Linux: branch to zImage with DTB<br/><i>ARM zImage entry contract — r0=0, r1=machine_type, r2=DTB</i>
```

Reset entry is in [`start.S`](../../guest/monitor/start.S). Final Linux entry is in [`exception.S`](../../guest/monitor/exception.S). The linker keeps the monitor below the readiness marker. Console echo makes no progress when shared occupancy exceeds the ring capacity.
The @ref guest_boot_monitor_functions "Guest Boot Monitor Function Reference"
defines the descriptor-validation, wait-loop, handoff, console, and exception
entry points. `monitor_exception()` and
[`exception.S`](../../guest/monitor/exception.S) publish failures before Linux
crash reporting is available.

The handoff payload in [Reset-stage Diagnostics](../verification/system.md#reset-stage-diagnostics)
checks the entry registers and DTB pointer by substituting a test image for
Linux.

##### Boot descriptor and failure reporting

After initializing and publishing the shared console, the monitor samples the
prepublished descriptor's ready state once. If Linux handoff does not occur,
it enters [Early Console Flow](#early-console-flow) and leaves any retry to a
new reset. The Host APE Service prepares the guest images and DTB, and the
Host APE Kernel Driver establishes the A9 mapping and clocks before release.

The monitor enters Linux only after validating the descriptor identity,
version, flags, complete kernel/DTB/initramfs ranges, and DTB magic. It first
publishes `APE_LINUX_BOOT_ENTERED`, sends the Linux-entry hint, and then branches
to the zImage with interrupts masked, caches and MMU disabled, `r0 = 0`,
`r1` from the descriptor's `machine_type`, and `r2` equal to the A9-visible
DTB address. The Host APE Service sets `machine_type` to `0xffffffff` for
DT-based Linux boot. An invalid descriptor
sets `APE_LINUX_BOOT_ERROR` and its reason in the descriptor. A reset-stage
exception instead commits the fixed exception record, leaves the descriptor
unchanged, and halts execution in the monitor. Both paths signal
`APE_LINUX_MBOX_MONITOR_CRASH`. The host uses
the shared record or descriptor to distinguish the cause.

##### Failed handoff

```mermaid
sequenceDiagram
    participant Monitor as Guest Boot Monitor
    participant Service as Host APE Service
    alt Descriptor rejected
        Monitor->>Service: publish reason, then commit error state<br/><i>Host–Guest Shared ABI — ape_linux_boot_desc.error and APE_LINUX_BOOT_ERROR</i>
    else CPU exception
        Monitor->>Service: capture exception entry state, then commit record<br/><i>Host–Guest Shared ABI — ape_linux_crash_record and APE_LINUX_CRASH_MAGIC</i>
    end
    Monitor->>Service: announce failure<br/><i>Host–Guest Shared ABI — APE_LINUX_MBOX_MONITOR_CRASH</i>
    Note over Service: Prefer a valid exception record, then a valid descriptor rejection.<br/>Report failure even if neither record qualifies.
```

The exception record stores the interrupted CPSR from SPSR and the registers
visible on handler entry, including banked FIQ r8–r12. SP is the handler's stack
pointer before it saves the frame. LR and PC both hold the adjusted exception
LR. The adjustment is 4 bytes for undefined instruction, prefetch abort, IRQ
and FIQ, 8 bytes for data abort, and zero for SVC and the reserved vector.
For IRQ and FIQ this is a resume address.
DFSR, IFSR, DFAR and IFAR are raw snapshots. Their relevance to this exception
depends on the exception class and the ARM validity rules for the fault status.

##### Private low-memory ownership

The monitor is linked at the A9 IOVA base and shares the first 64 KiB with
public control objects. The table shows the public reservations and the
private layout of the reference monitor. In every implementation, loaded
images and guest allocations must respect the public reservations and the
active monitor's private storage.

| A9-visible range or address | Owner and purpose |
|---:|---|
| `0x80000000–0x80000fff` | Monitor image and reset-stage working state; the built image must end at or below the diagnostic marker address. |
| `0x80000f00` | [Diagnostic ABI result word](shared-abi.md#direct-monitor-diagnostic-result-word), reserved by monitors that offer direct diagnostics. |
| `0x80001000–0x8000dfff` | Public console, boot, lifecycle, service, and crash objects defined by the Host–Guest Shared ABI. |
| `0x8000e000` | Undefined-mode initial SP. Its descending stack uses the upper end of the future Linux crash-log region while the monitor owns execution. |
| `0x8000e000–0x8000efff` | Descending abort, IRQ, FIQ, and SVC stacks, with initial SP values `0x8000e400`, `0x8000e800`, `0x8000ec00`, and `0x8000f000` respectively. |
| `0x8000f000–0x8000ffff` | Reserved low-memory growth space; the SVC stack begins at its lower boundary and grows into the private stack page. |

The public Linux crash region ends at `0x8000dfff`; its upper tail and the
undefined-mode stack therefore alias in address, not in execution lifetime.
Before Linux entry the monitor may use that tail as a descending exception
stack. Every monitor exception publishes the separate early-exception record
at `0x80002080` and halts instead of entering Linux. On successful handoff the
monitor stops executing, and Linux may use the complete crash-reporting
region. A new guest generation is initialized only after the host asserts
reset. An independent implementation must preserve that lifetime exclusion
or choose disjoint reservations; it must not treat a monitor stack as live
after Linux takes over. The assembly supplies initial SP values, not guarded
stack bounds. The authoritative public object sizes remain in the shared ABI.

#### Early console flow

```mermaid
sequenceDiagram
    participant Monitor as Guest Boot Monitor
    participant Ring as Shared Console Rings
    participant Service as Host APE Service
    participant Terminal as Operator Terminal

    Monitor->>Ring: publish early output<br/><i>Host–Guest Shared ABI — ape_linux_console_shared.rx_*</i>
    Monitor->>Service: ring host notification<br/><i>APE mailbox protocol — APE_LINUX_MBOX_CONSOLE_RX</i>
    Service->>Ring: drain published output<br/><i>Host–Guest Shared ABI — ape_linux_console_shared.rx_*</i>
    Service-->>Terminal: write persistent console output<br/><i>PTY userspace API — PTY master write()</i>
    Terminal->>Service: submit input<br/><i>PTY userspace API — PTY master read()</i>
    Service->>Ring: publish input bytes<br/><i>Host–Guest Shared ABI — ape_linux_console_shared.tx_*</i>
    Service-->>Monitor: notify monitor of queued input<br/><i>APE mailbox protocol — APE_LINUX_MBOX_CONSOLE_TX</i>
    Monitor->>Ring: consume available input<br/><i>Host–Guest Shared ABI — ape_linux_console_shared.tx_*</i>
    Note over Monitor,Service: Linux later claims the same rings and enables interrupt-driven wakeups
```

Without a ready Linux descriptor, the stock monitor echoes input bytes into
the output ring. This is the endpoint used by direct monitor diagnostics.
The monitor polls mailbox 1 for the input hint before consuming the TX ring.
Monitor output never waits indefinitely for host-owned space. It polls the
consumer position for a bounded interval and, if the ring remains full,
increments `rx_dropped` and discards that byte so a disconnected or delayed
host cannot prevent Linux handoff. Host input remains queued only while the
monitor has ring capacity. Linux later replaces this reset-stage policy with
the HVC endpoint's interrupt-assisted backpressure and partial-progress rules.

Linux later takes over the same rings through `hvc_ape`; see
[Guest Linux Drivers — Console Endpoint](a9-linux.md#console-endpoint).
Monitor readiness and full-ring behavior are tested by
[Monitor Stress](../verification/system.md#monitor-stress).



[Reset-stage diagnostics](../verification/system.md#reset-stage-diagnostics)
checks monitor readiness and the reset-stage console independently of Linux.
The [Host APE Service component tests](../verification/components.md#ape-service-component-tests)
exercise console notification retry and cancellation with simulated device
operations. Those cases give evidence for host-side progress while
[Monitor Stress](../verification/system.md#monitor-stress) exercises the
real mailbox and shared rings.


## Hardware–software interface

The monitor owns the Cortex-A9 execution interval from EVP entry until the
Linux zImage entry point. The Host APE Kernel Driver owns reset, clocks, EVP,
the SMMU mapping, and AGIC routing throughout that interval; the monitor must
not reconfigure them.

### Reset-entry contract

See [Private low-memory ownership](#private-low-memory-ownership) for the
monitor image and exception-stack reservations used at reset.

On entry, the A9-visible allocation and monitor image are already stable, the
EVP vectors select `_start`, and reset has just been released. No inherited A9
cache or MMU state is trusted. Cortex-A9 reset-state, cache, MMU, barrier, and
Linux-entry conventions are processor-architecture contracts rather than APE
register definitions; the monitor must establish them before entering code
that can rely on normal Linux abstractions.

```mermaid
sequenceDiagram
    participant EVP as AMC EVP
    participant Reset as Monitor Reset Entry
    participant CPU as Cortex-A9 State

    EVP->>Reset: enter reset assembly after reset release<br/><i>APE hardware interface — EVP reset vector to _start</i>
    Reset->>CPU: mask IRQ and FIQ<br/><i>ARMv7 architecture — CPSR.I and CPSR.F</i>
    Reset->>CPU: disable MMU and caches<br/><i>ARMv7 system-control interface — SCTLR.M, SCTLR.C, and SCTLR.I</i>
    Reset->>CPU: synchronize the control-register change<br/><i>ARMv7 barrier interface — DSB and ISB</i>
    Reset->>CPU: invalidate L1 without cleaning<br/><i>ARMv7 cache-maintenance interface — set/way invalidate</i>
    Reset->>CPU: invalidate TLB, instruction cache and predictor<br/><i>ARMv7 maintenance interface — TLBIALL, ICIALLU, and BPIALL</i>
    Reset->>CPU: execute synchronization barriers<br/><i>ARMv7 barrier interface — DSB and ISB</i>
    Reset->>CPU: initialize the banked exception stacks<br/><i>ARMv7 exception interface — banked SP</i>
```

The reset-installed EVP vectors provide exception entry. The monitor sets
the banked stack pointers. Invalidation deliberately avoids cleaning inherited L1 data, so stale A9 cache
lines cannot overwrite the newly loaded host image. The monitor does not enable
caches; its accesses therefore reach the A9-visible shared allocation or AMISC
mailbox registers directly.

### Shared-state and mailbox contract

The low control area remains reserved from Linux for the complete A9 lifetime.
The [Shared ABI](shared-abi.md#host-control-boot-and-early-diagnostics)
defines the records carried in that area.

```mermaid
sequenceDiagram
    participant Monitor as Guest Boot Monitor
    participant RAM as A9-visible Shared RAM
    participant M0 as AMISC Mailbox 0
    participant Host as Host Notification Boundary

    Monitor->>RAM: write payload, indices and state<br/><i>Host–Guest Shared ABI — console and boot shared fields</i>
    Monitor->>Monitor: complete full-system data barrier<br/><i>ARMv7 barrier interface — dsb sy</i>
    Monitor->>M0: rewrite valid hint with ready state<br/><i>APE mailbox protocol — AMISC_MAILBOX0 and APE_LINUX_MBOX_VALID</i>
    M0->>Host: assert host mailbox interrupt<br/><i>APE hardware interface — mailbox-full0 interrupt</i>
    Host->>RAM: rescan authoritative shared state<br/><i>Host–Guest Shared ABI — channel indices and state</i>
    Host->>RAM: publish consumed console index<br/><i>Host–Guest Shared ABI — ape_linux_console_shared.rx_consumer</i>
    Monitor->>RAM: observe released ring space after barrier<br/><i>Host–Guest Shared ABI — ape_linux_console_shared.rx_consumer</i>
```

Mailbox notifications are hints. The monitor always rewrites the ready bit
when sending later notifications so a posted host clear cannot erase the only
indication that monitor state is available. Publication and mailbox boundaries
use full-system barriers while the A9 operates with caches and MMU disabled.

The monitor publishes payload fields and indices before their ready state or
mailbox hint with a full-system data synchronization barrier. A terminal
exception publishes the crash-record magic last. A consumed console byte is
followed by the consumer index and a ring-space hint. Mailbox 0 is always
rewritten rather than conditionally coalesced because a read-before-write test
can race the host's posted acknowledgement.

### Linux-entry contract

The A9 enters the zImage in ARM state with IRQ and FIQ masked and the MMU
and caches disabled. Set `r0 = 0`, pass the selected machine type in `r1`
(`0xffffffff` for the project’s DT boot), and pass the A9-visible DTB
address in `r2`. See [Reset and Linux Handoff](#reset-and-linux-handoff)
for boot-descriptor processing and failure publication.

```mermaid
sequenceDiagram
    participant Monitor as Guest Boot Monitor
    participant CPU as Cortex-A9
    participant Linux as Linux zImage

    Monitor->>CPU: retain masked interrupts and disabled MMU and caches<br/><i>ARMv7 boot state — CPSR and SCTLR</i>
    CPU->>Linux: branch to zImage with DTB<br/><i>ARM zImage entry contract — r0=0, r1=machine_type, r2=DTB</i>
```

Source layout, build, inspection, and verification instructions are in the
[Guest Boot Monitor Source Guide](../../guest/monitor/README.md#a9-boot-monitor).
