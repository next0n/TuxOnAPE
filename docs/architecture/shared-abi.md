<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Host–Guest Shared ABI

Host–Guest Shared ABI is a **shared contract component**, not an executing
service or driver. It defines the abstract interfaces agreed between host and
guest: binary data types, field ownership, valid states, publication ordering,
notifications, compatibility, and failure semantics. The Host APE Service,
Host APE Kernel Driver, Guest Boot Monitor, and Guest Linux Drivers implement
their respective endpoint behavior. Data passes between those endpoints;
it does not pass through a separate Shared ABI process.

The headers under `include/` provide the authoritative binary layouts and
field-level contracts. Host userspace and the monitor consume them directly;
equivalent definitions are embedded into the tracked guest-kernel patch series
and checked for consistency by `tests/check_abi.py`. Thus data-definition code
belongs here, while the functions which publish, validate, consume, and notify
belong to the endpoint components.

The system-level use of these interfaces is described in
[Architecture — Dynamic Architecture](system.md#dynamic-architecture).
This page explains the contracts and their protocol obligations; the linked
header descriptions specify individual fields and bounds. It does not define
a second copy of the layouts. The remainder of this page calls these contracts
*the shared ABI*.

## Static architecture

### Component context

```mermaid
flowchart TB
    Service[Host APE Service]
    KMD[Host APE Kernel Driver]
    Monitor[Guest Boot Monitor]
    Linux[Guest Linux Drivers]

    subgraph ABI[Host–Guest Shared ABI contracts]
        Ioctl[Host ioctl and object lifetime]
        Layout[Shared-memory layout and ownership]
        Boot[Boot descriptor and early console]
        Net[Ethernet queues]
        Control[Lifecycle control]
        Services[Time and entropy]
        Crash[Crash reporting]
    end

    Service -. conforms to .-> ABI
    KMD -. conforms to .-> ABI
    Monitor -. conforms to .-> ABI
    Linux -. conforms to .-> ABI
```

The enclosing box groups specifications, not deployed software. Dashed arrows
mean that an endpoint conforms to the applicable contracts; they are not
runtime calls or data paths. The interface table identifies which contracts
each endpoint uses.

Contract traceability links **Implemented by** to data definitions in the
headers. **Required by** identifies the consuming endpoint features;
follow those endpoint architecture links for their concrete execution
sequences and functions. Decomposition within this page splits a contract into
its constituent obligations, not into executing Shared ABI subcomponents.

### Interfaces

<!-- interface-index:start -->
| Exposed interface | Consumers | Purpose and traceability |
|---|---|---|
| <a id="interface-abi-host-control"></a>Host control, boot, and early-diagnostics ABI | Host APE Service, Host APE Kernel Driver, Guest Boot Monitor, and Guest Linux Drivers | Define host ioctls, event bits, the boot descriptor, monitor console, and early exception record.<br/><em>Required by:</em> [Host APE Service — A9 Memory Ownership](ape-service.md#a9-memory-ownership), [Host APE Kernel Driver — A9 Memory Allocation](ape-kmd.md#a9-memory-allocation), [Host APE Service — Boot and Image Handoff](ape-service.md#boot-and-image-handoff), [Host APE Kernel Driver — Boot and Reset Control](ape-kmd.md#boot-and-reset-control), [Guest Boot Monitor — Reset and Linux Handoff](a9-boot-monitor.md#reset-and-linux-handoff), [Host APE Service — Clock Policy](ape-service.md#clock-policy), [Host APE Kernel Driver — Clock and Reset Contract](ape-kmd.md#clock-and-reset-contract), [Host APE Kernel Driver — Mailbox and Event Delivery](ape-kmd.md#mailbox-and-event-delivery), [Host APE Service — Doorbell Delivery](ape-service.md#doorbell-delivery), [Guest Linux Drivers — Doorbell Dispatch](a9-linux.md#doorbell-dispatch), [Host APE Service — Console Transport](ape-service.md#console-transport), [Guest Boot Monitor — Early Console Flow](a9-boot-monitor.md#early-console-flow), [Guest Linux Drivers — Console Endpoint](a9-linux.md#console-endpoint), [Host APE Kernel Driver — Device State](ape-kmd.md#device-state), [Host APE Kernel Driver — Failure-safe Teardown](ape-kmd.md#failure-safe-teardown), [Host APE Service — Runtime Observability](ape-service.md#runtime-observability)<br/><em>Realized by:</em> [Host Control, Boot, and Early Diagnostics](#host-control-boot-and-early-diagnostics), [Boot and Early Diagnostics Structures](#boot-and-early-diagnostics-structures), [Notification Structures](#notification-structures), [Console Transport Structures](#console-transport-structures), [Publication and Notifications](#publication-and-notifications), [Ioctl ABI and Object Lifetime](#ioctl-abi-and-object-lifetime)<br/><em>Defined by:</em> [Host Control, Boot, and Early Diagnostics](#host-control-boot-and-early-diagnostics), [Boot and Early Diagnostics Structures](#boot-and-early-diagnostics-structures), [Notification Structures](#notification-structures), [Console Transport Structures](#console-transport-structures) |
| <a id="interface-abi-ethernet"></a>Ethernet transport ABI | Host APE Service and Guest Linux Drivers | Define fixed-slot bidirectional Ethernet queues and link state.<br/><em>Required by:</em> [Host APE Service — Ethernet Transport](ape-service.md#ethernet-transport), [Guest Linux Drivers — Ethernet Endpoint](a9-linux.md#ethernet-endpoint)<br/><em>Realized by:</em> [Ethernet Transport Structures](#ethernet-transport-structures), [Publication and Notifications](#publication-and-notifications)<br/><em>Defined by:</em> [Ethernet Transport Structures](#ethernet-transport-structures) |
| <a id="interface-abi-lifecycle"></a>Lifecycle-control ABI | Host APE Service and Guest Linux Drivers | Define sequenced poweroff commands and guest poweroff/restart state.<br/><em>Required by:</em> [Host APE Service — Reset, Reboot, and Shutdown](ape-service.md#reset-reboot-and-shutdown), [Guest Linux Drivers — Lifecycle Control](a9-linux.md#lifecycle-control)<br/><em>Realized by:</em> [Lifecycle Structures](#lifecycle-structures), [Publication and Notifications](#publication-and-notifications), [Reset Generation](#reset-generation)<br/><em>Defined by:</em> [Lifecycle Structures](#lifecycle-structures) |
| <a id="interface-abi-services"></a>Time-and-entropy services ABI | Host APE Service and Guest Linux Drivers | Define the host time snapshot and host-to-guest entropy ring.<br/><em>Required by:</em> [Host APE Service — Time and Entropy](ape-service.md#time-and-entropy), [Guest Linux Drivers — Time and Entropy Services](a9-linux.md#time-and-entropy-services)<br/><em>Realized by:</em> [Time and Entropy Structures](#time-and-entropy-structures), [Publication and Notifications](#publication-and-notifications)<br/><em>Defined by:</em> [Time and Entropy Structures](#time-and-entropy-structures) |
| <a id="interface-abi-crash"></a>Crash-report ABI | Host APE Service and Guest Linux Drivers | Define stable oops/panic metadata, registers, description, and printk tail.<br/><em>Required by:</em> [Host APE Service — Crash Reporting](ape-service.md#crash-reporting), [Guest Linux Drivers — Crash Reporting](a9-linux.md#crash-reporting)<br/><em>Realized by:</em> [Crash-reporting Structures](#crash-reporting-structures), [Publication and Notifications](#publication-and-notifications)<br/><em>Defined by:</em> [Crash-reporting Structures](#crash-reporting-structures) |
| <a id="interface-abi-memory-layout"></a>Shared-memory layout and ownership ABI | Host APE Service, Guest Boot Monitor, and Guest Linux Drivers | Reserve the low-memory protocol area, locate shared objects relative to the A9 allocation, and define field ownership and publication lifetimes.<br/><em>Required by:</em> [Host APE Service — A9 Memory Ownership](ape-service.md#a9-memory-ownership), [Host APE Service — Boot and Image Handoff](ape-service.md#boot-and-image-handoff), [Guest Boot Monitor — Reset and Linux Handoff](a9-boot-monitor.md#reset-and-linux-handoff), [Host APE Service — Console Transport](ape-service.md#console-transport), [Guest Boot Monitor — Early Console Flow](a9-boot-monitor.md#early-console-flow), [Guest Linux Drivers — Console Endpoint](a9-linux.md#console-endpoint), [Host APE Service — Ethernet Transport](ape-service.md#ethernet-transport), [Guest Linux Drivers — Ethernet Endpoint](a9-linux.md#ethernet-endpoint), [Host APE Service — Time and Entropy](ape-service.md#time-and-entropy), [Guest Linux Drivers — Time and Entropy Services](a9-linux.md#time-and-entropy-services), [Host APE Service — Reset, Reboot, and Shutdown](ape-service.md#reset-reboot-and-shutdown), [Guest Linux Drivers — Lifecycle Control](a9-linux.md#lifecycle-control), [Host APE Service — Crash Reporting](ape-service.md#crash-reporting), [Guest Linux Drivers — Crash Reporting](a9-linux.md#crash-reporting), [Guest Linux Drivers — Shared-memory Software Access](a9-linux.md#shared-memory-software-access)<br/><em>Realized by:</em> [Shared-memory Map](#shared-memory-map), [Ownership Model](#ownership-model) |
<!-- interface-index:end -->

Every ABI has an explicit version, fixed-width Linux integer types, fixed
offsets, and reserved expansion fields. New readers must reject unsupported
versions and invalid layouts. Writers initialize reserved fields to zero.

**Channel attachment.** The Host APE Service initializes Ethernet, lifecycle,
time and entropy, and crash reporting before releasing reset. For each of
these four channels, host attachment and guest driver probe require the
channel's exact magic, version, shared header size (`sizeof` the shared
structure), region size and feature mask from the ABI headers. Reject both
missing and unknown feature bits, even if the version matches. Initialization
and guest probe require a nonzero generation on all four channels.

| Channel | Required feature mask | Additional checks at attachment and probe |
|---|---|---|
| Ethernet | `APE_NET_FEATURE_FIXED_SLOTS` | Match the fixed MTU, queue and buffer sizes and both descriptor and buffer offsets in each direction. Host attachment checks power-of-two queue size and bounds of all four arrays. It relies on initialization for the nonzero generation check. |
| Lifecycle | `APE_CONTROL_FEATURE_LIFECYCLE` | Host attachment also requires a nonzero generation. |
| Time and entropy | `APE_SERVICES_FEATURES` | Match the fixed entropy offset and size. Host attachment also requires a nonzero generation. |
| Crash reporting | `APE_CRASH_FEATURES` | Match the fixed offsets and sizes of both description and log. Host attachment also requires a nonzero generation. Validate record lengths separately when reading a snapshot. |

Invalid headers prevent use of that channel. Guest probe returns `-EPROTO`.
Host attachment returns `-1` with `errno` set to `EPROTO` for header mismatch,
`EINVAL` for invalid arguments or insufficient backing memory, or `ERANGE`
for Ethernet arrays outside the region.

The Guest Boot Monitor initializes the console separately. The host,
earlycon, and guest HVC acquire `READY` before reading the magic, version,
header size, and fixed ring offsets and capacities. Other flag bits are
permitted. The host and HVC platform probe require a mapping large enough
for both rings. ARM DT earlycon supplies a page mapping. Both sides use
fixed offsets for data accesses. The host reports `ENODATA` for unpublished
readiness, `EPROTO` for an invalid published header, and `EINVAL` for invalid
inputs or a short mapping. Guest probe rejects an incompatible layout and
HVC returns `-EIO` if an active endpoint observes an invalid header or
out-of-range ring occupancy.

### External dependencies

<!-- external-dependency-index -->

### Data structure catalog

Each section owns a specific data contract. Its generated traceability links
to the exact C types, their field definitions, and ownership rules. Consumers
select these sections through the provided interfaces; common ordering rules
do not imply that every consumer uses every channel.

#### Host control, boot, and early diagnostics

The host-control contract defines the requests and results:
`ape_linux_info`, `ape_linux_reg_read`, `ape_linux_alloc_ram`, and
`ape_linux_boot`, together with device-state, capability, clock, and register
window enums. These objects cross the Host APE Service/KMD boundary. The
monitor consumes the separate boot descriptor below, not an ioctl request.

The request validation, reset-release preconditions, returned errno values,
and reference lifetime are specified by
[Ioctl ABI and Object Lifetime](#ioctl-abi-and-object-lifetime).

#### Boot and early diagnostics structures

`ape_linux_boot_desc` publishes the loaded image layout, the ARM machine
type, and monitor status/error. The timer rate belongs to the boot ioctl and
guest DT. Generation numbers belong to the runtime channels that carry them. `ape_linux_crash_record` records a
reset-stage exception. Their state, error, and exception enums define the
corresponding values. See [Boot and early diagnostic publication](#boot-and-early-diagnostic-publication)
for the descriptor handoff and exception precedence.

##### Direct monitor diagnostic result word

The direct monitor result is a 32-bit little-endian word at allocation offset
`0x0f00` (A9 IOVA `0x80000f00`), reserved outside the monitor image. See
[Boot and early diagnostic publication](#boot-and-early-diagnostic-publication)
for the validity and ordering rules.

#### Notification structures

`ape_linux_eventfd` registers a host notification endpoint;
`ape_linux_event` retrieves the retry-safe pending-event snapshot;
`ape_linux_kick` submits host-to-guest channel hints. `ape_linux_event_type`
and `APE_LINUX_MBOX_HOST_EVENTS` define the accepted event bits. None carries
channel payload. See [Publication and Notifications](#publication-and-notifications)
for ordering and coalescing, and
[Host APE Kernel Driver — Mailbox and Event Delivery](ape-kmd.md#mailbox-and-event-delivery)
for event retrieval and delivery behavior.

#### Console transport structures

| Type | Purpose |
|---|---|
| `ape_linux_console_shared` | Configuration and independently owned indices for the two byte rings |

The ring offsets are relative to the console region. See
[Console ring attachment](#console-ring-attachment) for geometry validation.

#### Ethernet transport structures

| Type | Purpose |
|---|---|
| `ape_net_shared` | Versioned network layout, link state, generation, and queue indices |
| `ape_net_desc` | Fixed-slot frame length, readiness, and absolute sequence |
| `ape_net_index` | Cache-line-isolated producer or consumer counter and statistics |
| `ape_net_status` | Cache-line-isolated host or guest link state |

Each endpoint owns its own status word. See
[Ethernet queue and status publication](#ethernet-queue-and-status-publication)
for descriptor validation and status transitions.

#### Lifecycle structures

| Type | Purpose |
|---|---|
| `ape_control_shared` | Sequenced host command and guest lifecycle acknowledgement/state |
| `ape_control_command`, `ape_control_state` | Command values and lifecycle states |

See [Lifecycle command and event publication](#lifecycle-command-and-event-publication)
for the command sequence, transition table, compatibility and reset rules.

#### Time and entropy structures

The host owns the time snapshot and the entropy producer index. The guest owns
the entropy consumer index. See
[Time and entropy publication](#time-and-entropy-publication) for acceptance
and consumption rules.

| Type | Purpose |
|---|---|
| `ape_services_shared` | Sequence-protected time snapshot and host-to-A9 entropy ring indices |

#### Crash-reporting structures

See [Crash record publication](#crash-record-publication) for snapshot
validity, provenance and loss behavior.

| Type | Purpose |
|---|---|
| `ape_crash_shared` | Stable Linux oops/panic metadata, registers, description, and printk-tail location |
| `ape_crash_type` | Report kind published in the stable snapshot |

### Shared-memory map

This layout is consumed by host image/channel initialization, monitor fixed
addresses, and the guest drivers' shared-region mappings. The KMD allocates
the address aperture but does not assign these protocol offsets. The generated
traceability identifies those consumers and the individual region contracts.

Offsets are relative to the base of the A9 IOVA allocation, normally
`0x80000000`:

| Offset | Size | Owner/interface |
|---:|---:|---|
| `0x00001000` | console header and two 1 KiB rings | Guest Boot Monitor/Guest Linux Kernel and Host APE Service |
| `0x00002000` | boot descriptor | Host publishes; monitor consumes |
| `0x00002080` | early exception record | Monitor publishes; host consumes |
| `0x00003000` | 4 KiB | Lifecycle control channel |
| `0x00004000` | 4 KiB | Time and entropy services |
| `0x00005000` | 36 KiB | Linux crash-reporting region |
| `0x00100000` | 2 MiB | Ethernet descriptors and fixed packet slots |
| `0x01000000` | remainder | Linux-visible RAM begins |

The complete low 16 MiB remains outside the guest Linux allocator. Static
checks verify that tracked structures and derived offsets remain consistent.

### Ownership model

Host initialization and both shared-channel endpoints consume these ownership
rules. They define which side may modify a field, when published data becomes
readable, and when a slot or a previous generation may be reused. The protocol
sections below specify the corresponding ordering and lifetime contracts.

The shared channels avoid locks by assigning each mutable field or cache line
to one writer. Typical patterns are:

- single-producer/single-consumer rings with monotonic 32-bit indices;
- host and guest status values on different cache lines;
- command and event sequence numbers for lifecycle state; and
- odd/even sequence publication for multi-field snapshots.

See [Publication and notifications](#publication-and-notifications) for
counter validation, transfer of ownership, and recovery after stale or
malformed observations.

<a id="feature-map"></a>
<a id="contract-map"></a>

## Dynamic architecture

The dynamic views specify **required protocol behavior between endpoints**.
They do not describe execution by Shared ABI itself. Producer and consumer
roles are fulfilled by the components named in each interface contract. The
publication sequence specifies their observable ordering obligations, while
service reset and KMD object-lifetime execution sequences remain in the owning
component views.

### Interface-realizing features

#### Publication and notifications

The unsigned difference `producer - consumer` is the queue occupancy. A value
greater than capacity is malformed. Equality with capacity means full. Monitor and HVC reject progress on an invalid snapshot, Ethernet can fail the link, and the host entropy publisher returns a protocol error. Ethernet descriptor sequences identify reused slots within a generation. Reset and queue reinitialization establish a fresh generation.

| Channel | Publisher and guarantee | Stale or malformed observations |
|---|---|---|
| Console | The host owns the guest-input producer and guest-output consumer. The monitor, then HVC, owns the opposite indices. A producer transfers readable bytes and a consumer returns writable space. | Both endpoints check fixed layout before use. Impossible occupancy prevents progress. Reset reinitializes the rings. |
| Ethernet | Each endpoint publishes its own producer, consumer, and link status. Producer publication transfers a descriptor and payload slot. Consumer publication returns the slot. | Reject bad layout at attach. Check descriptor sequence, flags, reserved word and length before delivering data. Malformed descriptors or impossible occupancy fail the generation. Treat a changed guest generation as stale. |
| Lifecycle | Host commands use a commit marker and guest events use matching even sequence samples for a coherent snapshot. | Ignore consumed sequences. Use the [lifecycle transition contract](#lifecycle-command-and-event-publication) for unknown commands, acknowledgements and recovery. |
| Time | Host publishes a split timestamp between odd/even updates. The guest accepts a coherent snapshot only with matching even samples. | Retry odd or changing samples without a deadline. An invalid stable timestamp fails the RTC read. |
| Entropy | Host publishes available bytes and the guest returns space. A notification can request refill or wake the reader. | Enforce ring bounds. Empty nonblocking reads return zero after requesting refill, and blocking reads wait interruptibly until data arrives or the guest is reset. |
| Crash reporting | Guest publishes an odd/even record with provenance and bounded payload. Host accepts a stable record for its attached generation. | Retry in-progress publication and ignore an already processed sequence. Reject stale generations and malformed records. |
| Mailbox notifications | Each direction carries coalescible hints. Channel state supplies the authoritative payload. | Clear and read back as specified by the hardware contract. Do not treat repeated hints as repeated operations. Retry retained host hints when busy and discard pending hints at reset. |


```mermaid
sequenceDiagram
    participant Producer
    participant Shared as Shared ABI Object
    participant Bell as Mailbox Doorbell
    participant Consumer

    Producer->>Shared: write payload and metadata<br/><i>Host–Guest Shared ABI — channel payload and descriptor fields</i>
    Producer->>Shared: publish index with release ordering<br/><i>Host–Guest Shared ABI — producer index or stable sequence</i>
    opt channel sends a notification
        alt Guest to host
            Producer->>Bell: rewrite hint even if occupied<br/><i>APE mailbox protocol — AMISC_MAILBOX0</i>
        else Host to guest
            Producer->>Bell: write only when empty, retain and retry busy bits<br/><i>APE mailbox protocol — AMISC_MAILBOX1</i>
        end
        Bell-->>Consumer: identify possibly changed channels<br/><i>APE mailbox protocol — mailbox event payload</i>
    end
    Consumer->>Shared: acquire published index or sequence<br/><i>Host–Guest Shared ABI — consumer-visible index or sequence</i>
    Consumer->>Shared: read and validate authoritative state<br/><i>Host–Guest Shared ABI — version, generation, bounds, and payload</i>
    Consumer->>Shared: release slot or publish consumer index<br/><i>Host–Guest Shared ABI — consumer index or acknowledgement</i>
    Note over Bell,Consumer: A consumer may also rescan during normal progress
```

A producer writes payload and metadata before publishing its producer or even
sequence value with release ordering. A consumer observes the publication with
acquire ordering before reading payload, and publishes its consumer index only
after it has finished with the slot. The exact accessors differ between host C
atomics, coherent DMA mappings, Linux I/O accessors, and the freestanding
monitor, but the ordering contract is the same.

The reference host uses the driver's coherent DMA allocation and dma-buf
mapping. Guest Linux maps these windows as Device memory with `ioremap`.
The reset-stage monitor uses explicit `dsb sy` with its freestanding
accesses. The table identifies the ordering that must survive a change
to the mapping or accessors.

| Publication | Reference ordering and receiving obligation |
|---|---|
| Ring producer index | Host C release stores and acquire loads of the peer index order accesses to coherent RAM. Guest HVC and Ethernet order payload writes with ARM `wmb()` before publishing. Guest readers use `readl()` or `readl_relaxed()` followed by `rmb()` before reading data. |
| Ring consumer index | The host releases its index after payload reads. Guest HVC, Ethernet and entropy issue full `mb()` before returning space, ordering the preceding reads before the store. A producer checks the acquired consumer index before reusing the slot. |
| READY and channel magic | Host release stores publish initialized channel headers. Guest MMIO readers read magic before the rest of the header. The monitor orders console fields before READY with `dsb sy`. The host acquires READY and Linux console uses ordered `readl()` before inspecting geometry. |
| Lifecycle, time and runtime crash sequences | Publish the odd marker before modifying fields and order all fields before the even marker. A reader brackets the payload reads with ordering and accepts only matching even markers for the active generation. |
| Reset-stage failure and reset release | The monitor orders exception payload before exception magic and boot rejection reason before ERROR. The host reads committed markers before payload. The driver uses `dma_wmb()` before releasing reset after image and ABI initialization. Reset must be confirmed before mappings or previous-generation slots may be reused. |
| Mailbox hint | Shared publication precedes AMISC MMIO writes. The host driver orders the handoff with `wmb()`; guest Linux uses `wmb()` and `writel()`; the monitor uses `dsb sy`. Interrupt receivers clear and read back the mailbox before notifying software. |

The ordering relies on the Linux coherent DMA and ordered MMIO access
contracts and the ARM barrier definitions in the pinned guest kernel. See
[Linux Kernel APIs](linux-kernel.md#linux-kernel), the
[host publication and quiescence contract](ape-kmd.md#hardware-quiescence-and-publication)
and the [guest Device memory contract](a9-linux.md#shared-memory-software-access).
The [ordering regression](../verification/components.md#shared-memory-ordering)
checks the source obligations. Integrated hardware tests exercise progress on
the tested mapping and board.

This sequence describes the shared-ring publication pattern. Channel-specific
contracts still determine the publication marker and completion conditions:
for example, an odd/even snapshot is committed by a stable sequence rather than
by releasing a queue slot. The mailbox lane denotes notification semantics;
register programming, IRQ dispatch, and retry-loop implementation are defined
by the endpoint component views.

Mailbox hints may coalesce. Shared state remains authoritative.

**Guest to host.** Guest Linux writes mailbox 0 on every notification after
ordering shared writes. Testing for an empty mailbox first can suppress a
notification while a posted host clear is still in flight. A later hint can
replace earlier channel bits. The host therefore rescans shared channels
during normal progress even when the latest hint names only one channel.

**Host to guest.** The host writes mailbox 1 only when empty. In the retained session, on `EBUSY`,
retain the unsent bits, merge new ones and retry even without an incoming
interrupt. Guest Linux clears and reads back the mailbox before dispatch.
Console and Ethernet rescan on any hint. Lifecycle and entropy filter by
channel bit, so overwriting a pending hint could lose their wakeup.

**Monitor-only console.** Direct `apectl console` sends only the console-input
bit through `KICK_TX`. It treats a busy mailbox as a pending wakeup for that
same ring. The stock monitor clears mailbox 1 and completes a synchronization
barrier before sampling the TX producer. This assumption depends on a single
sender and a single hint type. The lockstep `run-test` command instead fails
on any rejected kick.

##### Boot and early diagnostic publication

The host initializes the descriptor before reset release;
the monitor validates it before entering Linux and publishes status or failure.
The descriptor error field carries only image-validation reasons. A CPU
exception leaves the descriptor unchanged and commits the separate exception
record. Both failures use the same mailbox hint.
The host acquires the early exception magic published after the payload and
checks the version and exception class before reading registers. If no valid
exception is available, the host checks the boot descriptor's magic, version,
size, committed error state and error code. The monitor can signal a failure
even when the rejected descriptor's own magic, version or size prevents the
host from trusting its reason. If neither source qualifies, the boot still
fails and the host reports that early diagnostic details are unavailable.

The exception record's DFSR, IFSR, DFAR and IFAR fields are raw architectural
snapshots. Interpret them for the current exception only where the ARM
architecture defines them as valid for that exception class and fault status.

| Boot boundary | Validation responsibility |
|---|---|
| Host loader before READY | Use the actual KMD allocation. Check the monitor vector table, ARM zImage, complete DTB, fixed entry placement and image separation from the shared control area. Publish only verified image ranges and lengths. |
| Monitor after READY | Reject incompatible descriptor identity or flags as HEADER. Reject a wrapping advertised RAM extent, unaligned kernel entry or out-of-range images as RANGE. Reject a short or unaligned DTB before reading its first word, or incorrect DTB magic, as DTB. |

The monitor can trust a conforming loader to describe the actual SMMU-backed
allocation and to validate complete image formats. Its local range checks
operate within the advertised extent.

For a direct monitor diagnostic, before BOOT the host clears the word
while reset is asserted. A monitor offering direct diagnostics stores `0x41504521` after establishing the reset
context. It completes a full-system barrier before continuing to the console
and notifying the host. The host checks the value with an acquire load.
Ordinary Linux handoff relies on the separate console and boot publications
and can use a monitor without this diagnostic capability.

See [Guest Boot Monitor — Reset and Linux Handoff](a9-boot-monitor.md#reset-and-linux-handoff).

##### Console ring attachment

Attachment checks the fixed offsets and capacities defined by the console
ABI and verifies that
both rings fit in the mapping. The host, earlycon and HVC use that fixed
geometry for later reads and writes.

##### Ethernet queue and status publication

The host publishes `HOST_READY` after initialization and adds `LINK_UP`
when it has a TAP. The guest publishes
`GUEST_READY` on administrative open and clears readiness on stop. Ordinary
down/up leaves both rings intact and is recoverable. Either endpoint sets
`FAILED` on malformed descriptors or impossible queue occupancy. That bit is
sticky. Once observed, stop transfers in both directions without draining
pending slots. An invalid descriptor is left at its current index. Only
reset and initialization of a fresh generation clear failure. A full queue applies
backpressure until the producer observes an updated consumer index with
available space. Space notifications are hints to rescan. A producer can also
discover available space during normal dispatch without receiving a hint.
[Host APE Service — Ethernet transport](ape-service.md#ethernet-transport)
defines the effect on the running session.

| Descriptor field | Producer obligation | Reader acceptance |
|---|---|---|
| Length | Publish a complete Ethernet frame of 14–1518 bytes. | Reject lengths outside this inclusive range. |
| Flags | Publish exactly `APE_NET_DESC_READY`. | Reject missing READY or any additional flag bit. |
| Reserved word | Write zero. | Reject a nonzero value. |
| Sequence | Use the absolute producer index modulo 2³². | Require equality with the absolute consumer index, including on wraparound. |

Producer counts represent published frames and bytes. Consumer counts
represent valid slots and bytes released, including valid frames dropped
when guest skb allocation fails. Malformed slots increment consumer errors
without advancing. Failed skb allocation increments the guest shared
consumer error count and local netdev drop/error counts. Guest delivery
counts reflect frames submitted to the network stack. A released host
receive slot counts as consumed even if the frame has yet to reach TAP.

##### Time and entropy publication

Time is a host-owned latest-value snapshot. A guest RTC read accepts only
matching even sequence samples around seconds and nanoseconds. An odd sample
forces retry and an unpublished or invalid sample cannot supply wall time.
Entropy is a host-producer, guest-consumer byte queue. Publishing consumption
returns writable space to the host. An interrupted read may acknowledge only
the bytes it already delivered. A stale generation or invalid ring metadata
cannot supply entropy.

##### Lifecycle command and event publication

The runtime host worker is the command writer. It serializes requests and
issues at most one orderly shutdown request per generation. The command
slot contains the latest command and has no queue or replacement handshake.
Publish the command before its sequence. Advance the sequence modulo
32 bits, skipping zero. The guest ignores zero and its last observed
sequence. A caller must avoid overwriting a command that still needs to
be acted on. The host's explicit retained-session reset bypasses this
command slot and starts a fresh generation.

| Input or observation | Guest publication |
|---|---|
| Driver registers both system-off handlers and subscribes to notifications | `READY`, acknowledgement zero |
| New `POWEROFF` or `RESTART` command | Schedule the corresponding orderly action. Publish terminal state only in the system-off callback. Acknowledge the observed sequence if the callback matches the command. |
| New sequence with an unsupported command | `FAILED`, offending sequence, `EINVAL` |
| Guest initiates poweroff or restart without a matching pending command | `POWEROFF` or `RESTART`, acknowledgement zero, then wait for host reset |
| Pending orderly shutdown overlaps committed guest restart | `RESTART` |
| Repeated event sequence or an unrecognized state | No new actionable event |

The host response, including timeout, competing restart, and unknown-state
policy, is specified by [Host APE Service lifecycle handling](ape-service.md#reset-reboot-and-shutdown).

Lifecycle ABI version 2 publishes an odd event marker before writing guest
state, acknowledgement and error, then commits with an even marker before
sending the hint. Zero denotes the initial state. The writer wraps to
marker 2 after the largest even marker. The host accepts only matching
even samples around the fields. An odd or changing snapshot is deferred
to the next runtime pass. These snapshots carry current state without
retaining an event history. Both endpoints reject version 1. Rebuild the
guest kernel and host tools together when upgrading across this change. Guest command
work is gated until both system-off handlers are installed and READY has
been published. The driver explicitly rescans commands queued during probe.

Monitor readiness establishes A9 execution and monitor communication.
Worker `running` means the host-side transports are active. Guest
lifecycle `READY` separately confirms a compatible guest driver.
Guest userspace readiness is profile-specific. If lifecycle READY is
absent, boot may still proceed. The worker reports the observation in
`lifecycle_ready` and uses the normal shutdown deadline and reset fallback
when the guest does not complete the request.

##### Crash record publication

The crash region is a latest-record slot. A newer stable report can overwrite
an unread one. Notifications and sequence changes cannot recover missing
reports. Sequence zero means empty. The writer marks an update odd, publishes
bounded fields, then commits the matching even sequence. Wrap skips zero.
A host accepts only a matching generation and stable even sample. It retries
busy publication during normal dispatch, and treats a permanently odd value
after reset as loss of an incomplete report.

The guest sets only defined flags. Invalid length or flag combinations and
unknown flags make a stable report malformed. Register provenance requires
valid registers and applies only to a panic. Reserved fields are initialized
to zero and ignored by receivers in this version. The current guest consumes the most recent unconsumed die context in an oops
publication. The pinned ARM path normally invokes the die notifier before
`oops_exit()` triggers the dump, but the callbacks have no shared event
identifier. Another die callback can supersede an earlier context before
publication, so the register payload is diagnostic context. A standalone panic
has no register provenance. A nested panic cannot preempt an active publisher
and may escape crash observation entirely. A notification never promises that
a report was persisted.

#### Reset generation

<!-- dynamic-contract: invariants -->

The Host APE Service owns the allocation and initializes shared channels
while holding the A9 in reset. After stopping the old A9 and before rebuilding
shared state, the worker drains the old eventfd counter to discard stale
wakeups. The next boot ioctl clears the KMD's pending event bits.
Each retained reboot advances the shared
generation and initializes fresh queues, service state, and crash state
before releasing reset. The monitor initializes the console at each entry
without a console generation field. The guest Ethernet driver captures a
nonzero generation at probe and rejects changes during that driver's lifetime.
Guest lifecycle, time/entropy, and crash drivers require a nonzero generation
at attachment and rely on reset separating lifetimes. The host crash reader
also verifies each copied snapshot against its attached generation.

| Resource | At confirmed STOP | Before next BOOT |
|---|---|---|
| Monitor console and early exception | Capture stable console output when published and retain available diagnostics. | Invalidate old console READY and exception magic while the monitor is held in reset. |
| Boot descriptor | Treat the old descriptor as historical data. | Invalidate its magic before replacing the image. Publish a new descriptor for Linux boot. |
| Lifecycle, time, entropy and Linux crash records | End the old ownership lifetime. Retain crash evidence already collected. | Initialize new shared regions and generation. |
| Ethernet and retained host TAP | Quiesce shared rings. | Initialize new rings, drop the staged frame and perform bounded TAP discard. In-flight and residual packets may arrive afterward. |
| Retained host PTY and raw log | Capture the stable output without sending a hint to the stopped guest. | Flush host PTY input at the reset boundary. Input written after the flush may reach the next guest. Retain the output backlog, CR/LF presentation state, PTY attachment and raw log. |
| Mailbox and eventfd | Quiesce the guest and drain stale wakeups. | Clear pending old mailbox events and host hints before reset release. |

```mermaid
sequenceDiagram
    participant Host as Host APE Service
    participant Driver as Host APE Kernel Driver
    participant Guest as Guest Boot Monitor
    Host->>Driver: hold old generation in reset<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
    Host->>Host: capture final bytes, flush old PTY input, invalidate monitor markers and initialize next generation<br/><i>Host APE Service C API — restart_generation()</i>
    Host->>Driver: clear pending events and boot<br/><i>ioctl(2) — APE_LINUX_IOC_BOOT</i>
    Driver->>Guest: release reset at monitor entry<br/><i>APE hardware interface — EVP reset vector</i>
    Guest-->>Host: publish fresh console and readiness<br/><i>Host–Guest Shared ABI — console header and monitor-ready hint</i>
```

The reset ordering is also shown in
[Host APE Service — Reset, Reboot, and Shutdown](ape-service.md#reset-reboot-and-shutdown).
The PTY, TAP, `apectl` process, and allocation may remain alive across that
reset, so generation—not host descriptor lifetime—is the boundary between A9
instances.

#### Ioctl ABI and object lifetime

A failed `APE_LINUX_IOC_GET_EVENT` copy restores readiness only in the
same boot epoch. Clearing the queue for a new boot discards older snapshots,
including snapshots whose copy failure returns after the clear.

The @ref ape_ioctl_commands "device ioctl catalogue" lists the exact request
identifiers and argument types.

<!-- dynamic-contract: invariants -->

`uapi/ape_linux.h` is the only installed-style host interface. It defines the
device state, advertised feature bits, clock information, allocation/boot
requests, eventfd registration, retry-safe event retrieval, and validated
doorbell kicks.

The dma-buf API and dma-buf userspace ABI retain exported memory independently
of the control file. Their allocation and final-release interactions are shown
in [Host APE Kernel Driver — A9 Memory Allocation](ape-kmd.md#a9-memory-allocation).

For `APE_LINUX_IOC_BOOT`, the reset-release request is `struct ape_linux_boot`:

- `entry_iova` is a four-byte-aligned, 32-bit A9 address within the live
  allocation. With `APE_LINUX_BOOT_USE_VECTOR_TABLE`, the complete vector table
  must fit in that allocation.
- `flags` accepts only `APE_LINUX_BOOT_USE_VECTOR_TABLE`; reserved words are
  zero. Unknown flags or nonzero reserved words are rejected.
- A nonzero `timer_rate_hz` must match the actual divided timer rate. Zero
  skips that check; the normal Host APE Service supplies the expected rate.
- Success returns zero after reset release. Invalid requests return a negative
  errno; boot requires an allocated image with reset asserted. The driver owns
  validation and reset ordering, as described in
  [Host APE Kernel Driver — Boot and Reset Control](ape-kmd.md#boot-and-reset-control).

All state-changing operations require `CAP_SYS_RAWIO` and one exclusive APE
driver open through `apectl`. The Host APE Kernel Driver owns the allocation until
`FREE_RAM` or `apectl` release, while each exported dma-buf mapping independently
pins its backing pages and exporter module. Boot addresses must fall inside the
caller's live allocation. Reset is asserted before any mapping accessible by
the A9 can be released.

See [Host APE Kernel Driver — Device State](ape-kmd.md#device-state) for the
device state machine and
[Control Operation Contract](ape-kmd.md#control-operation-contract) for every
ioctl's preconditions, outcomes, errors, and retry behavior. See
[Host APE Service — Boot and Image Handoff](ape-service.md#boot-and-image-handoff)
for the userspace use of these interfaces.
