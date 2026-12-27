<!-- SPDX-License-Identifier: GPL-2.0-only -->

# Host APE Kernel Driver

The Host APE Kernel Driver (APE KMD), `ape_linux_host.ko`, is the privileged
hardware boundary between the Host APE Service and the NVIDIA Tegra X1 (T210)
APE Cortex-A9. It binds directly to the `nvidia,tegra210-adsp` platform device
and therefore cannot coexist with NVIDIA's `nvadsp` driver. The code-facing
name *APE KMD* remains in module identifiers and implementation references;
the remainder of this page calls the component *the driver*.

## Static architecture

### Component context

```mermaid
flowchart TB
    Admin[Host administrator]
    Service[Host APE Service]

    subgraph Kernel[Host Linux Kernel]
        direction LR
        KMD[Host APE Kernel Driver]
        Facilities[Standard Linux facilities]
    end

    subgraph Hardware[Tegra X1 APE hardware]
        direction LR
        Control[AMC, ABRIDGE and EVP]
        Mailbox[AMISC mailboxes]
        SMMU[Tegra SMMU]
        A9[Cortex-A9 and APE AGIC]
    end

    Admin -->|<i>module loading</i>| KMD
    Service <-->|<i>APE ioctl ABI, dma-buf and eventfd userspace ABIs</i>| KMD
    Facilities <-->|<i>platform driver, clk, reset controller, DMA,<br/>dma-buf, generic IRQ and eventfd APIs</i>| KMD
    KMD -->|<i>APE register interface</i>| Control
    KMD <-->|<i>AMISC register interface</i>| Mailbox
    Facilities -.->|<i>device DMA operations</i>| SMMU
    Control --> A9
    Mailbox <--> A9
    SMMU -->|A9-visible host DRAM| A9
```

The standard facilities in this view are introduced under
[Linux Kernel — Kernel APIs and Userspace ABIs](linux-kernel.md#kernel-apis-and-userspace-abis). In
particular, guest memory is allocated through the DMA API and exported through
the dma-buf API; the Tegra SMMU is the device DMA backend rather than a
low-level API used directly by this driver.

### Interfaces

<!-- interface-index:start -->
| Exposed interface | Consumers | Purpose and traceability |
|---|---|---|
| <a id="interface-kmd-host-control"></a>Host control and shared-memory access | Host APE Service | Expose the APE ioctl ABI, A9 RAM dma-buf, and eventfd notification endpoint.<br/><em>Required by:</em> [Host APE Service — A9 Memory Ownership](ape-service.md#a9-memory-ownership), [Host APE Service — Boot and Image Handoff](ape-service.md#boot-and-image-handoff), [Host APE Service — Clock Policy](ape-service.md#clock-policy), [Host APE Service — Doorbell Delivery](ape-service.md#doorbell-delivery), [Host APE Service — Console Transport](ape-service.md#console-transport), [Host APE Service — Ethernet Transport](ape-service.md#ethernet-transport), [Host APE Service — Time and Entropy](ape-service.md#time-and-entropy), [Host APE Service — Reset, Reboot, and Shutdown](ape-service.md#reset-reboot-and-shutdown), [Host APE Service — Crash Reporting](ape-service.md#crash-reporting), [Host APE Service — Privilege Boundary](ape-service.md#privilege-boundary), [Host APE Service — Lifecycle Ownership](ape-service.md#lifecycle-ownership), [Host APE Service — Direct APE Diagnostics](ape-service.md#direct-ape-diagnostics), [Host APE Service — Runtime Observability](ape-service.md#runtime-observability), [Host APE Service — Linux Diagnostic Profile](ape-service.md#linux-diagnostic-profile)<br/><em>Realized by:</em> [Device State](#device-state), [A9 Memory Allocation](#a9-memory-allocation), [Boot and Reset Control](#boot-and-reset-control), [Clock and Reset Contract](#clock-and-reset-contract), [Mailbox and Event Delivery](#mailbox-and-event-delivery)<br/><em>Defined by:</em> [Host Control and Boot data contract](../../include/uapi/ape_linux.h) |
| <a id="interface-kmd-reset-entry"></a>Reset-stage execution control | Guest Boot Monitor | Establish the EVP reset entry and release the Cortex-A9 from a controlled state.<br/><em>Required by:</em> [Guest Boot Monitor — Reset and Linux Handoff](a9-boot-monitor.md#reset-and-linux-handoff)<br/><em>Realized by:</em> [Boot and Reset Control](#boot-and-reset-control)<br/><em>Defined by:</em> [Host Control and Boot data contract](../../include/uapi/ape_linux.h) |
| <a id="interface-kmd-crash-notification-count"></a>Linux crash notification count | Host operator and verification tools | Read the per-probe crash mailbox notification count through the `/sys/bus/platform/devices/<adsp>/crash_events` sysfs attribute.<br/><em>Required by:</em> [Verification — Crash Reporting](../verification/system.md#crash-reporting)<br/><em>Realized by:</em> [Mailbox and Event Delivery](#mailbox-and-event-delivery) |
| <a id="interface-kmd-guest-doorbell"></a>Guest doorbell endpoint | Guest Linux Drivers | Deliver host-to-guest notifications through mailbox 1 and APE AGIC.<br/><em>Required by:</em> [Guest Linux Drivers — Doorbell Dispatch](a9-linux.md#doorbell-dispatch)<br/><em>Realized by:</em> [Mailbox and Event Delivery](#mailbox-and-event-delivery)<br/><em>Defined by:</em> [Host Control and Boot data contract](../../include/uapi/ape_linux.h) |
<!-- interface-index:end -->

### Project dependencies

<!-- project-dependency-index:start -->
| Provider | Required interfaces |
|---|---|
| [Host–Guest Shared ABI](shared-abi.md#hostguest-shared-abi) | • [Host control, boot, and early-diagnostics ABI](shared-abi.md#interface-abi-host-control) — Define host ioctls, event bits, the boot descriptor, monitor console, and early exception record.<br/><em>Required by:</em> [A9 Memory Allocation](#a9-memory-allocation), [Boot and Reset Control](#boot-and-reset-control), [Clock and Reset Contract](#clock-and-reset-contract), [Mailbox and Event Delivery](#mailbox-and-event-delivery), [Device State](#device-state), [Failure-safe Teardown](#failure-safe-teardown) |
<!-- project-dependency-index:end -->

### External dependencies

<!-- external-dependency-index -->

### Hardware boundary

The driver owns host-side APE clocks, reset, EVP programming, A9-visible DMA
allocation, AGIC routing, and AMISC mailbox acknowledgement. The detailed
resource, ordering, barrier, and failure contracts are defined under
[Hardware–software interface](#hardwaresoftware-interface).

<a id="execution-contexts-and-serialization"></a>

### Execution contexts and ownership

The driver runs control operations in process context and handles mailbox
interrupts through an IRQ path. See
[Device state](#device-state) for the execution and serialization contract.

<a id="feature-map"></a>

## Dynamic architecture

The dynamic view describes driver state transitions and hardware-control
behavior and links onward to implementation and component verification.

Register the outgoing IRQ with `IRQF_NOBALANCING` to preserve the selected
A9 route before directly enabling it. The generic host IRQ path cannot
unmask an interrupt routed to the remote A9.

### Interface-realizing features

#### Device state

```mermaid
stateDiagram-v2
    [*] --> OFF
    OFF --> RESET: platform driver API probe
    RESET --> RAM_ALLOCATING: allocate through DMA API
    RAM_ALLOCATING --> RAM_ALLOCATED: success
    RAM_ALLOCATING --> RESET: failure
    RAM_ALLOCATED --> RUNNING: validate boot and deassert reset successfully
    RAM_ALLOCATED --> RAM_ALLOCATED: boot validation or deassert failure
    RUNNING --> RAM_ALLOCATED: Reset controller API assert
    RAM_ALLOCATED --> RESET: release DMA allocation
    RESET --> OFF: successful removal
    RUNNING --> OFF: successful removal after reset and RAM detach
    RAM_ALLOCATED --> OFF: successful removal after reset and RAM detach
```

Only one state-changing open is permitted. Slow DMA allocation reserves the
`RAM_ALLOCATING` state before dropping the device lock, preventing concurrent
callers from creating multiple allocations. Reset is asserted before mappings
or boot state can be released.

`IMAGE_READY` remains a reserved ABI enum value; the current driver does not
publish it. Boot validation and successful reset release transition directly
from `RAM_ALLOCATED` to `RUNNING` while the device mutex is held.

The authoritative ioctl structures and ABI version are in
`../../include/uapi/ape_linux.h` and indexed by the
[Shared ABI data structure catalog](shared-abi.md#data-structure-catalog).
The operation contract below defines capability checks, readiness and when a
failed copy permits event consumption to be retried.

##### Control operation contract

The exclusive `/dev/ape-linux` control device exposes the command numbers and
argument layouts defined by
[Host–Guest Shared ABI — Ioctl ABI and Object Lifetime](shared-abi.md#ioctl-abi-and-object-lifetime).
This section defines the driver's operation semantics. Kernel handlers return
negative errno values; the userspace `ioctl()` call reports `-1` with `errno`
set. All successful commands return zero. Output fields are valid only after
success; a failed copy may have partially modified the caller's buffer.
An unknown command or ioctl magic returns `ENOTTY`.

`open()` enforces one exclusive open (`EBUSY` for another open), not one
thread: descriptors duplicated or inherited from that open share its state.
Normal file permissions govern access to the device. `GET_INFO` and
`GET_EVENT` do not perform an additional capability check; every other command
below requires `CAP_SYS_RAWIO` at the time of the call (`EPERM` otherwise).
Commands that copy arguments may return `EFAULT`; validation and capability
checks are not promised to run in the same order for every command.

Command names below have the prefix `APE_LINUX_IOC_`.

| Command | Preconditions and successful effect | Failure and retry contract |
|---|---|---|
| [`GET_INFO`](group__shared__abi__host__control__contract.html#ioctl-get-info) | Any state reachable through the open file. Return a zero-initialized snapshot of ABI, capabilities, resources, state, current clock rates, timer rate, and EMC policy. | `EFAULT` leaves device state unchanged. The snapshot is an observation. The enum alone cannot establish quiescence. A successful exclusive open establishes initial reset after any required recovery. |
| [`READ_REG`](group__shared__abi__host__control__contract.html#ioctl-read-reg) | Any state; one allowlisted passive 32-bit register. Return its value without changing lifecycle state. | `EINVAL` for a nonzero reserved field or invalid block; `EPERM` for an offset outside the allowlist; `ERANGE` if the word exceeds the mapped resource. A copy-out failure does not undo the read. |
| [`ALLOC_RAM`](group__shared__abi__host__control__contract.html#ioctl-alloc-ram) | Only `RESET`, with no controller-owned allocation. Zero size selects `default_ram_mb`; otherwise page-align the requested byte size. Reserve `RAM_ALLOCATING`, allocate the configured fixed IOVA, and return the actual size, IOVA, and a close-on-exec dma-buf fd. After successful copy-out, install the fd and publish `RAM_ALLOCATED` under the controller mutex. Consume the output only after the ioctl succeeds. | `EINVAL` for nonzero flags/output/reserved fields or invalid aligned size; `ERANGE` for an invalid 32-bit aperture or a different returned IOVA; `EBUSY` for the wrong state or an existing allocation; `ENOMEM` for allocation failure. Export, fd, and module-reference errors propagate. Every failed allocation unwinds its temporary resources, installs no fd, and releases its `RAM_ALLOCATING` reservation back to `RESET`. |
| [`FREE_RAM`](group__shared__abi__host__control__contract.html#ioctl-free-ram) | Except during `RAM_ALLOCATING`, stop execution and detach the controller's allocation reference. Finish in `RESET`; an already empty, reset device succeeds. | `EBUSY` during allocation. A reset-controller failure is propagated before detaching RAM. Live exported fds/VMAs retain their backing allocation and can prevent reuse of the fixed IOVA even after this command succeeds. |
| [`BOOT`](group__shared__abi__host__control__contract.html#ioctl-boot) | `RAM_ALLOCATED`, live allocation, reset asserted; valid entry/vector range and optional expected timer rate. Clear mailboxes and pending events, program EVP, publish DMA writes, then release reset and enter `RUNNING`. | `EINVAL` for invalid flags/reserved fields or a non-32-bit/unaligned entry; `EBUSY` for unmet lifecycle preconditions; `ESTALE` for a supplied timer mismatch; `ERANGE` for entry/vector/EVP bounds. A latched mailbox-routing fault returns `EIO`. A deassertion error propagates after mailbox/event clear and EVP writes. The allocation remains owned and the reported state stays `RAM_ALLOCATED`. Reset is unconfirmed until reasserted by `STOP`, `FREE_RAM`, or release cleanup. |
| [`STOP`](group__shared__abi__host__control__contract.html#ioctl-stop) | Except during `RAM_ALLOCATING`, assert reset while retaining RAM and event registration. Already asserted reset succeeds without further lifecycle changes. | `EBUSY` during allocation. Reset errors propagate without committing the stopped state. After success the state is `RAM_ALLOCATED` if RAM remains, otherwise `RESET`. |
| [`SET_EVENTFD`](group__shared__abi__host__control__contract.html#ioctl-set-eventfd) | Any state. A valid eventfd and nonzero allowlisted event mask replace the current registration; fd `-1` unregisters it. Detaching does not consume pending events. | `EINVAL` for an unknown mask bit, fd below `-1`, or zero mask with a nonnegative fd. Eventfd lookup errors propagate. Invalid registration leaves the old registration intact. Replacement does not synthesize a signal for already pending events: rescan through `poll()`/`GET_EVENT`. |
| [`GET_EVENT`](group__shared__abi__host__control__contract.html#ioctl-get-event) | Any state. Nonblocking snapshot and consumption of coalesced pending bits, plus the latest raw mailbox value; zero pending bits is successful, not a wait. Reserved output fields are zero. | `EFAULT` merges the consumed bits back, wakes poll waiters, and signals a matching eventfd only if the boot epoch is unchanged. If a new boot clears the queue during a successful copy, readers still receive that old snapshot. Serialize boot and event consumption when the next decision depends on the epoch. A routing fault returns `EIO`. Retry is safe for pending bits; the raw mailbox value is a latest-value observation, not a history or per-event payload. |
| [`KICK`](group__shared__abi__host__control__contract.html#ioctl-kick) | Only `RUNNING`; zero reserved field and a nonzero subset of `APE_LINUX_MBOX_HOST_EVENTS`. Publish prior coherent writes, then write a valid mailbox-1 hint. | `EINVAL` for reserved/mask validation; `EPIPE` outside `RUNNING`; `EIO` after a routing fault; `EBUSY` while mailbox 1 is occupied. Busy does not overwrite it: retain the unsent hint and retry after the guest can consume the mailbox. |
| [`KICK_TX`](group__shared__abi__host__control__contract.html#ioctl-kick-tx) | Same state and delivery semantics as `KICK`, with the fixed console-input bit (`APE_LINUX_MBOX_CONSOLE_RX`, also used by `APE_LINUX_MBOX_CONSOLE_TX`). No argument buffer. | Same capability, state, and busy errors as `KICK`; it cannot carry additional channel bits. |

A latched routing fault makes `poll()` report `POLLERR` in preference to
pending bits. Otherwise `poll()` reports `POLLIN | POLLRDNORM` while any pending event bit exists,
independently of the eventfd subscription mask. Reading an eventfd drains its
notification counter, not the pending-event snapshot. Conversely, `GET_EVENT`
does not drain the eventfd counter. Both are wakeup hints around authoritative
shared state; callers must not assume one counter increment per event.

Direct diagnostics use `ape_linux_reg_read` for passive snapshots. Normal
service operation does not require these reads. The policy excludes EVP,
mailboxes, interrupt-clear registers, and RAM windows. It allows these byte offsets:

| Block | Allowed offsets |
|---|---|
| AMC | `0x000`, `0x004`, `0x008`, `0x014`, `0x028` |
| AMISC | `0x000`, `0x010`, `0x014`, `0x048` |
| ABRIDGE | None |

Userspace must serialize operations that require a combined result, such as
reading `GET_INFO`, preparing a DTB with that timer rate, and requesting
`BOOT`. The driver protects individual state transitions, not a multi-ioctl
transaction. `BOOT` rechecks the expected timer rate at that boundary.

##### Probe resource ownership

The Linux platform driver maps and validates the AMC, AMISC, and ABRIDGE
extents, obtains the clock and reset controls, and registers the host mailbox
IRQ and host-side safety net for a misrouted A9 interrupt. It registers the EMC
client and establishes the [hardware quiescent state](#probe-and-quiescent-state-sequence)
before publishing the misc device and passive crash-event counter. Missing or
inconsistent resources abort probe before publication.

<a id="configuration-policy"></a>

##### Probe parameters

Module parameters are immutable after load. The remaining settings are
listed under [Allocation parameters](#allocation-parameters) and
[Clock parameters](#clock-parameters).

| Parameter | Default | Contract |
|---|---:|---|
| `assert_reset_on_probe` | `true` | Reset is asserted before the control device is exposed. Disabling this safety policy is unsupported. |
| `diagnostic_markers` | `false` | Emit emergency-level probe/remove stage markers for retained-console fault isolation; normal operation leaves them disabled. |

##### Execution and serialization

| Execution path | May sleep? | Ownership and synchronization in the current implementation |
|---|---|---|
| Platform probe/remove and file open/release | Yes | Acquire or release device resources in process context. The device mutex serializes exclusive-open and lifecycle state. Exported dma-buf references independently pin their allocation and module. |
| Ioctl lifecycle, clock snapshot, register read, and kick paths | Yes, outside IRQ-disabled sections | `ape->lock` serializes state, reset, controller RAM ownership, clock snapshots, and register/mailbox control. It protects one operation, not a caller's multi-ioctl transaction. |
| Slow RAM allocation/export | Yes | Reserve `RAM_ALLOCATING` under the mutex, drop it for allocation/export and userspace copy, then reacquire it to commit or roll back. Competing allocate/boot/stop/free calls must not invalidate that reservation. |
| Mailbox receive handler and poll readiness | No while holding the IRQ spinlock | `event_lock` protects `pending_events`, `last_mailbox`, and the eventfd pointer/mask across IRQ and process context. The handler never acquires the device mutex. Signal the selected eventfd while its registration is protected; wake poll waiters after publication. |
| `GET_EVENT` and eventfd replacement | Process context; no sleeping while holding `event_lock` | Take or replace event state under the spinlock. Copy userspace data and release a detached eventfd reference outside it. A failed event copy merges pending bits back under the same lock. |
| dma-buf mmap and final release | Normal VFS/dma-buf lifetime paths | Mappings retain the backing allocation independently of the control file. Drop the controller reference only after successful reset; perform the final dma-buf put outside the device mutex. |

The boot path may take `event_lock` while holding `ape->lock` to clear the
pending snapshot. No IRQ/event path reverses that order or waits for the
device mutex. Shared DMA payload ordering is a separate contract from these
software locks; the reset-release and kick barriers remain required.

#### A9 memory allocation

```mermaid
sequenceDiagram
    participant Owner as apectl
    participant KMD as Host APE Kernel Driver
    participant Kernel as Host Linux Kernel

    Owner->>KMD: allocate bounded guest RAM<br/><i>ioctl(2) — APE_LINUX_IOC_ALLOC_RAM</i>
    KMD->>KMD: validate request and reserve allocation state under lock<br/><i>APE KMD state machine — APE_LINUX_STATE_RAM_ALLOCATING</i>
    KMD->>Kernel: attempt coherent RAM allocation for APE device<br/><i>DMA API — dma_alloc_at_coherent()</i>
    opt coherent allocation succeeds and IOVA matches
        KMD->>Kernel: attempt to export allocation<br/><i>dma-buf API and userspace ABI — dma_buf_export()</i>
    end
    alt allocation and copy-out succeed
        KMD->>KMD: commit controller ownership and install fd
        KMD-->>Owner: return IOVA and dma-buf fd<br/><i>ioctl(2) — struct ape_linux_alloc_ram</i>
        Note over Owner,Kernel: The export supports userspace mmap. DMA mapping for another host device returns EOPNOTSUPP.
    else allocation or copy-out fails
        alt dma-buf was exported
            KMD->>Kernel: drop export and let its release callback free RAM<br/><i>dma-buf API and userspace ABI — dma_buf_put()</i>
        else RAM was allocated but export did not succeed
            KMD->>Kernel: free coherent allocation directly<br/><i>DMA API — dma_free_coherent()</i>
        end
        KMD->>KMD: release reservation and return to reset state<br/><i>APE KMD state machine — APE_LINUX_STATE_RESET</i>
        KMD-->>Owner: return error without installing an fd<br/><i>ioctl(2) — negative APE_LINUX_IOC_ALLOC_RAM result</i>
    end
    Owner->>KMD: free RAM explicitly<br/><i>ioctl(2) — APE_LINUX_IOC_FREE_RAM</i>
    Note over Owner,KMD: close(2) also drops device ownership
    KMD->>Kernel: assert reset before release<br/><i>Reset controller API — reset_control_assert()</i>
```

Allocation reserves its transient state before the potentially slow DMA API
operation, preventing a second caller from racing the first. The device DMA
operations use the Tegra SMMU to construct the A9 view; the driver does not
issue low-level IOMMU mappings itself. The downstream DMA API must allocate
the requested contiguous device address span for the ADSP stream and return
a CPU-coherent mapping. All A9 accesses to this window must resolve through
the active translation until reset is confirmed. dma-buf references pin the
backing mapping, associated metadata, and exporter until final release.
Only the control owner exports or maps this RAM, and this setup provides no
security isolation for untrusted A9 software. Final teardown asserts reset before dropping any
A9-accessible mapping.

##### Allocation parameters

| Parameter | Default | Contract |
|---|---:|---|
| `default_ram_mb` | `64` MiB | Allocation used when an ioctl requests size zero; normal service profiles request their own resolved size. |
| `max_ram_mb` | `512` MiB | Upper bound accepted by the allocation ioctl. |
| `a9_iova_base` | `0x80000000` | Required 32-bit base of the coherent A9-visible DMA window. |

#### Boot and reset control

```mermaid
sequenceDiagram
    participant Owner as apectl
    participant KMD as Host APE Kernel Driver
    participant Kernel as Host Linux Kernel
    participant EVP as APE EVP registers

    Owner->>KMD: boot with monitor entry and expected timer<br/><i>ioctl(2) — APE_LINUX_IOC_BOOT</i>
    KMD->>KMD: validate allocation, entry, state, and timer contract<br/><i>APE KMD C implementation — ape_ioctl_boot()</i>
    opt initial validation passes and expected timer rate is nonzero
        KMD->>Kernel: read the clock used to derive the timer rate<br/><i>clk API — clk_get_rate()</i>
        Kernel-->>KMD: return the clock rate<br/><i>clk API — clk_get_rate() result</i>
    end
    alt validation fails
        KMD-->>Owner: return error without changing reset<br/><i>ioctl(2) — negative APE_LINUX_IOC_BOOT result</i>
    else validation succeeds
        KMD->>KMD: synchronize receive IRQ and clear mailbox and event state for the new generation<br/><i>APE KMD C implementation — ape_ioctl_boot()</i>
        KMD->>EVP: program reset vector and read back the last word<br/><i>APE hardware interface — EVP vector and handler words</i>
        KMD->>KMD: publish coherent writes before execution<br/><i>Linux memory-ordering API — dma_wmb()</i>
        KMD->>Kernel: deassert A9 reset<br/><i>Reset controller API — reset_control_deassert()</i>
        alt reset release succeeds
            KMD-->>Owner: report running state<br/><i>ioctl(2) — APE_LINUX_IOC_BOOT return</i>
        else reset release fails
            KMD-->>Owner: return error with RAM retained and reset unconfirmed<br/><i>ioctl(2) — negative APE_LINUX_IOC_BOOT result</i>
            Note over Owner,KMD: A later stop, free, or close attempts reset assertion
        end
    end
    Owner->>KMD: stop current generation<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
    Note over Owner,KMD: close(2) also converges on reset assertion
    KMD->>Kernel: assert A9 reset<br/><i>Reset controller API — reset_control_assert()</i>
```

The driver validates the live allocation, entry point, hardware contract, and
reset-safe handoff. The Host APE Service owns image selection and DT mutation
under [Boot and Image Handoff](ape-service.md#boot-and-image-handoff). It also
owns shared-channel policy, PTY and TAP handling, and service supervision.

#### Clock and reset contract

`APE_LINUX_A9_TIMER_DIVIDER` is 2. The driver reports the divided timer
input and checks that a guest boot requesting an exact timer rate matches it.

```mermaid
sequenceDiagram
    participant Loader as Module Loader
    participant KMD as Host APE Kernel Driver
    participant Kernel as Host Linux Kernel
    participant Owner as apectl

    Loader->>KMD: load with requested clock parameters<br/><i>Linux module-parameter ABI — a9_rate_hz, ape_rate_hz, and emc_floor_*</i>
    KMD->>Kernel: enable clocks and snapshot their inherited rates<br/><i>clk API — clk_prepare_enable() and clk_get_rate()</i>
    KMD->>Kernel: assert A9 reset<br/><i>Reset controller API — reset_control_assert()</i>
    KMD->>Kernel: apply the selected A9 rate and any explicit APE rate<br/><i>clk API — clk_round_rate() and clk_set_rate()</i>
    KMD->>Kernel: read and check ADSP, NEON, APB, and timer input rates<br/><i>clk API — clk_get_rate()</i>
    opt clock checks pass
        KMD->>Kernel: apply the selected EMC floor<br/><i>Tegra bandwidth manager API — tegra_bwmgr_set_emc()</i>
        KMD->>Kernel: verify that actual EMC rate meets the floor<br/><i>Tegra bandwidth manager API — tegra_bwmgr_get_emc_rate()</i>
    end
    alt probe succeeds
        Owner->>KMD: boot with expected timer rate<br/><i>ioctl(2) — APE_LINUX_IOC_BOOT</i>
        KMD->>KMD: compare the current divided timer rate before release<br/><i>APE KMD C implementation — ape_ioctl_boot()</i>
    else probe fails
        Note over KMD,Kernel: Unwind only acquired resources
        KMD->>Kernel: release any EMC floor request<br/><i>Tegra bandwidth manager API — tegra_bwmgr_set_emc(0)</i>
        KMD->>Kernel: restore changed clock rates<br/><i>clk API — clk_set_rate()</i>
    end
```

Clock policy is fixed before boot while reset is asserted. The default selects
the clk API's maximum A9 CPU/bus and NEON rate (844.8 MHz on the tested
Nano), exact 408 MHz APE, 19.2 MHz APB-to-APE, the divided A9 timer, and
the automatic EMC floor selected by the driver.

Module parameters provide controlled overrides:

- `a9_rate_hz=0` selects maximum;
- `ape_rate_hz=0` preserves the inherited APE rate; and
- `emc_floor_auto=0 emc_floor_hz=HZ` selects an explicit EMC floor.

Explicit APE and A9 rates must round and read back exactly. Apply the APE rate first, then the A9 CPU/bus rate. Verify that ADSP and NEON follow the A9 rate, the timer divider leaves no remainder, and the actual EMC rate meets or exceeds the requested floor. Probe fails before reset
release if the clock tree cannot supply the request. The boot ioctl verifies
that the current divided timer still matches the rate embedded into the guest
DT. Live A9 DVFS is unsupported.

The driver snapshots inherited rates and attempts to restore them on probe
failure and after successful reset during removal. Rate-setting or readback
failures are logged. Successful module removal alone does not confirm that
the inherited rates were restored. The downstream L4T kernel exports GPL-only Tegra bandwidth-manager
calls but omits their vendor header from prepared module headers;
`tegra_bwmgr_compat.h` carries the minimal R32.7.1 compatibility declaration.

Available operating points are owned by the downstream BSP's DVFS data and
resolved through the clk API. TuxOnAPE deliberately neither copies that table
nor whitelists its values: the default asks the API for its maximum, while an
explicit request must round and read back exactly. The observed 844.8 MHz
maximum above is therefore test evidence for the reference board, not a
portable architectural limit or a sustained-Linux guarantee.

##### Clock parameters

| Parameter | Default | Contract |
|---|---:|---|
| `a9_rate_hz` | `0` | Zero selects the highest rate supplied by the clk API; a nonzero request must round and read back exactly. |
| `ape_rate_hz` | `408000000` | Required APE interconnect rate; zero preserves the inherited rate. |
| `emc_floor_auto` | `true` | Apply the threshold below through the BSP bandwidth manager. |
| `emc_floor_hz` | `102000000` | Minimum acceptable EMC rate when automatic policy is disabled. |

Automatic EMC policy requests a 102 MHz floor when the selected A9 rate is at
least 204.8 MHz and no floor below that threshold. The APB-to-APE clock is
fixed at 19.2 MHz. These values are project policy, not guest-controlled DVFS.
Teardown releases the enable references the driver acquired, restores
inherited rates through the downstream clock provider, and checks the
dependent ADSP and NEON rates. Releasing the driver's EMC bandwidth
request removes its floor but does not restore an observed effective EMC
rate, which can still reflect other clients.

#### Mailbox and event delivery

Mailbox values are coalescible hints. The IRQ handler reads mailbox 0, writes
the invalid value, reads it back to flush the posted clear, translates payload
bits into a pending event mask, and signals the registered eventfd. Shared RAM
contains the authoritative queue or state data.

The read-only `/sys/bus/platform/devices/<adsp>/crash_events` attribute reports a decimal
count followed by a newline, without claiming the control device. It
increments when mailbox 0 delivers the Linux crash bit, starts at zero on
probe, and survives retained A9 resets. Coalescing means it is a notification
count. Use the shared crash record and host reports to determine what was
captured or stored.

For the reverse direction, the generic kick ioctl validates the event mask,
publishes userspace's coherent-DMA writes with a barrier, and writes mailbox 1
only when it is available. APE AGIC interrupt 33 dispatches the hint to guest
drivers. If interrupt 33 reaches the host, the driver logs the routing fault, masks
that IRQ, wakes poll and eventfd consumers, and rejects subsequent BOOT,
GET_EVENT and KICK with EIO. Poll reports POLLERR while the fault is latched. Confirm
STOP, close the controller and exports, and correct the routing before
reprobe. A retained reboot cannot clear this fault. Mailbox 0 is cleared and
read back even for malformed hints. An invalid hint produces no event. A
valid hint with unrecognized bits can still produce the generic mailbox event
and preserve the raw value. Channel-specific consumers use their own masks.

##### Mailbox call flow

###### Guest-to-host notification

```mermaid
sequenceDiagram
    participant Guest as Guest Boot Monitor or Guest Linux Drivers
    participant Mailbox as AMISC Mailboxes
    participant Kernel as Host Linux Kernel
    participant Handler as Host APE Kernel Driver
    participant Owner as apectl

    Guest->>Mailbox: write mailbox 0 after publication<br/><i>APE hardware interface — AMISC_MAILBOX0</i>
    Mailbox->>Kernel: assert host interrupt<br/><i>generic IRQ API — mailbox-full0 IRQ</i>
    Kernel->>Handler: dispatch registered handler<br/><i>generic IRQ API — ape_mailbox_rx_irq()</i>
    Handler->>Mailbox: clear and read back posted clear<br/><i>APE hardware interface — AMISC_MAILBOX0</i>
    Handler->>Handler: merge payload into pending event mask<br/><i>APE KMD event interface — pending_events</i>
    opt subscribed events are pending
        Handler->>Kernel: signal registered counter<br/><i>eventfd API and userspace ABI — eventfd_signal()</i>
        Kernel-->>Owner: wake event loop<br/><i>eventfd API and userspace ABI — eventfd counter readiness</i>
    end
    Owner->>Handler: take pending event mask<br/><i>ioctl(2) — APE_LINUX_IOC_GET_EVENT</i>
    Handler-->>Owner: return retry-safe snapshot<br/><i>ioctl(2) — struct ape_linux_event</i>
```

###### Host-to-guest notification

```mermaid
sequenceDiagram
    participant Owner as apectl
    participant Handler as Host APE Kernel Driver
    participant Mailbox as AMISC Mailbox 1
    participant AGIC as APE AGIC
    participant Guest as Guest Boot Monitor or Guest Linux Drivers

    Owner->>Handler: kick combined event mask<br/><i>ioctl(2) — APE_LINUX_IOC_KICK</i>
    Handler->>Mailbox: barrier, then write mailbox 1<br/><i>APE hardware interface — wmb() and AMISC_MAILBOX1</i>
    Mailbox->>AGIC: assert guest interrupt 33<br/><i>APE hardware interface — AMISC mailbox-full1</i>
    AGIC-->>Guest: dispatch coalescible hint<br/><i>APE hardware interface — AGIC interrupt 33</i>
```

The guest side is decomposed in
[Guest Linux Drivers — Doorbell Dispatch](a9-linux.md#doorbell-dispatch).
[Monitor Stress](../verification/system.md#monitor-stress) covers the real
IRQ path, event-copy retry, and object lifetime.

### Supporting features

#### Failure-safe teardown

Reset and RAM release use the [system ownership and failure model](system.md#failure-model).
An unconfirmed reset cannot authorize releasing backing memory.

```mermaid
sequenceDiagram
    participant Owner as apectl
    participant KMD as Host APE Kernel Driver
    participant Kernel as Host Linux Kernel

    Owner->>KMD: release final device descriptor<br/><i>close(2) — close(ape_fd), including process-exit cleanup</i>
    KMD->>KMD: detach eventfd and retain exclusivity during cleanup<br/><i>APE KMD C implementation — ape_release()</i>
    Note over KMD: Failed boot also converges on reset-safe cleanup
    KMD->>Kernel: assert A9 reset<br/><i>Reset controller API — reset_control_assert()</i>
    alt reset confirmed
        Kernel-->>KMD: confirm reset assertion<br/><i>Reset controller API — reset_control_assert() return</i>
        KMD->>Kernel: drop controller reference<br/><i>dma-buf API and userspace ABI — dma_buf_put()</i>
        opt final dma-buf reference is released
            Kernel->>KMD: invoke exporter release callback<br/><i>dma-buf API and userspace ABI — dma_buf_ops.release (ape_dmabuf_release())</i>
            KMD->>Kernel: free coherent allocation<br/><i>DMA API — dma_free_coherent()</i>
        end
    else reset failed
        KMD->>KMD: retain backing RAM for recovery on the next privileged open<br/><i>APE KMD C implementation — ape_release()</i>
    end
```

Owner loss, failed boot, free, and removal all attempt to assert reset before
dropping RAM ownership. If reset assertion fails on final controller release,
the driver retains the allocation and marks the owner gone. The next
privileged open reserves ownership and retries reset and RAM release before
returning a usable descriptor. If recovery fails, the open fails and the
allocation stays pinned. Explicit `STOP` or `FREE_RAM` is the confirmation
boundary for a caller that needs the reset result.

Exported dma-buf references continue to pin the backing allocation and module.
The platform driver omits sysfs `bind` and `unbind` controls. Normal detach
uses module unload, which respects the control file and dma-buf module pins.
Removal retries reset and RAM release once on failure. If both attempts fail,
the driver logs that it could not confirm reset and retains RAM and clock
policy rather than proceeding with normal teardown. An unload result reports
module removal and is not reset confirmation. If the driver reports this
critical failure, recover by rebooting the host before attempting another
probe.



| Obligation | Evidence |
|---|---|
| Roll back partial probe and retain outstanding ownership if reset fails | [KMD reset and mailbox retry](../verification/components.md#kmd-reset-and-mailbox-retry) injects acquisition and reset failures, then checks which references and clocks survive. |
| Keep exported RAM alive independently of the control handle | [Monitor stress](../verification/system.md#monitor-stress) checks exported-object lifetime against the running driver. |
| Recover on a later privileged open after hardware reset failure | The hardware failure path remains unverified. The stubbed reset failures exercise retention and retry decisions. |


## Hardware–software interface

The driver is the sole project component that directly controls the host-owned
APE hardware. This section defines the ordering and safety contract at that
boundary. Register offsets remain defined by the Tegra X1 hardware and the
platform resources supplied by the host DT; the architectural contract is the
sequence in which those resources may be used.

### Platform resource contract

The host device tree identifies the following hardware resources for
`nvidia,tegra210-adsp`.

| Resource | Required contract |
|---|---|
| Register resources 0–2 | Ordered AMC, AMISC, and ABRIDGE windows; the driver records each physical extent and requires AMISC to cover the full mailbox 1 word through offset `0x5f`. |
| `nvidia,adsp-evp-base` | Physical base and size of the 16-word EVP area; require exactly 64 bytes wholly inside AMC for eight instructions and eight handler addresses. |
| `adspall` reset | One reset control covering the A9/ADSP execution domain. |
| APE clock set | `adsp.ape`, `adsp`, `adsp_cpu_abus`, `adspneon`, and `adsp.apb2ape`; inherited rates are sampled before project policy is applied. |
| Interrupt resources 1 and 7 | Mailbox-full0 delivered to the Host and mailbox-full1 routed to the A9 respectively. |
| Tegra APE AGIC | Distributor access and a route for AMISC mailbox-full1 to the A9 target. |
| Device DMA operations | A coherent DMA allocation whose returned device address is the configured 32-bit A9 IOVA base. |

### Probe and quiescent-state sequence

The hardware must reach the following quiescent state before it can be used.
See [Device State](#device-state) for software resource ownership.

#### Resource acquisition

```mermaid
sequenceDiagram
    participant KMD as Host APE Kernel Driver
    participant Clock as APE Clock and EMC Hardware
    participant Reset as adspall Reset

    KMD->>Clock: enable inherited clock paths<br/><i>APE hardware interface — APE clock gates</i>
    KMD->>Reset: assert adspall reset<br/><i>APE hardware interface — adspall reset</i>
    KMD->>Clock: apply fixed clock rates and EMC floor while reset is asserted<br/><i>APE hardware interface — APE clock rates and EMC floor</i>
    Clock-->>KMD: provide effective rates for readback<br/><i>APE hardware interface — effective clock rates</i>
```

<a id="hardware-quiescence-and-publication"></a>

#### Hardware quiescence

```mermaid
sequenceDiagram
    participant KMD as Host APE Kernel Driver
    participant AGIC as APE AGIC
    participant AMISC as AMISC Mailboxes

    KMD->>AGIC: route mailbox-full1 to the A9<br/><i>APE hardware interface — AGIC distributor route</i>
    KMD->>AMISC: invalidate both mailboxes<br/><i>APE hardware interface — AMISC_MAILBOX0 and AMISC_MAILBOX1</i>
    KMD->>AGIC: clear pending and active mailbox-full1 state<br/><i>APE hardware interface — AGIC distributor pending and active registers</i>
    KMD->>AGIC: read back distributor state<br/><i>APE hardware interface — AGIC distributor readback</i>
    KMD->>AGIC: explicitly enable the A9-targeted mailbox interrupt<br/><i>APE hardware interface — AGIC distributor set-enable register</i>
    KMD->>AGIC: read back the enable state<br/><i>APE hardware interface — AGIC distributor readback</i>
```

Before enablement, mailbox 0 and mailbox 1 hold the invalid value.
Mailbox-full1 has no stale pending or active state and is routed to the A9.
Mailbox-full0 is a level-high host interrupt.

For AGIC interrupt 33, the host selects distributor word 1 (byte offset
`+0x04` within each register bank), bit 1. The guest DT encodes the same
interrupt as SPI 1, level high. The host platform IRQ index is a separate
BSP resource number.

| Operation | Distributor write | Readback before proceeding |
|---|---|---|
| Enable or disable | Write the bit to the enable-set or enable-clear bank | Read the enable-set word |
| Drain stale state | Write the bit to pending-clear, then active-clear | Read the active-set word |

Readback drains posted writes. During boot, mask and drain the host receive
interrupt before invalidating both mailboxes. Clear stale A9 distributor
state, then read mailbox 0 back before re-enabling host reception.

Any probe failure after
reset assertion leaves reset asserted, disables a previously enabled A9
mailbox source, releases the EMC request, attempts to restore inherited clock rates, and
disables clocks in reverse acquisition order.

<a id="fixed-hardware-selections"></a>

### Boot and reset-release sequence

The 16-word EVP area holds eight ARM `ldr pc, [pc, #24]` vector
instructions (`0xe59ff018`), followed by eight validated handler addresses.

Release `adspall` only after the A9-visible mapping, boot image, and EVP vectors
are stable. See [Boot and Reset Control](#boot-and-reset-control) for the
software preconditions.

```mermaid
sequenceDiagram
    participant KMD as Host APE Kernel Driver
    participant IRQ as AMISC and APE AGIC
    participant EVP as AMC EVP
    participant Reset as adspall reset

    KMD->>IRQ: invalidate mailboxes and clear pending state<br/><i>APE hardware interface — invalidate AMISC_MAILBOX0/1 and clear AGIC mailbox-full1 state</i>
    KMD->>EVP: write vector instructions and handler addresses<br/><i>APE hardware interface — EVP vector and handler words</i>
    KMD->>EVP: read back final word to drain posted writes<br/><i>APE hardware interface — EVP posted-write readback</i>
    KMD->>KMD: order coherent image and shared-state writes
    KMD->>Reset: deassert reset<br/><i>APE hardware interface — adspall reset</i>
    Note over KMD,Reset: On a reported release error, the mapping stays in place until a later reset assertion succeeds
```

Without vector-table mode every vector selects the requested entry; with
vector-table mode handler `i` selects the instruction address
`entry_iova + 4 * i` for `i = 0..7`. The driver does not read eight handler
pointer values from that RAM: the monitor supplies eight branch instructions
at those addresses. If reset release fails, keep the A9-visible mapping in
place until reset can be confirmed again. Do not infer the A9 execution state from a failed release.

### Mailbox and interrupt sequence

The AMISC offsets are relative to the register window. The TRM defines the
mailbox words, TAG field, and reset value in §23.3.21.23 and level-sensitive
mailbox-full IDs in §23.1.8.1, Table 117. The BSP Device Tree supplies the
host IRQ resource indices. TuxOnAPE assigns the two directions and defines
notification and acknowledgement ordering.

TuxOnAPE treats zero as empty. The host driver clears the mailbox after
reading its value and reads back the clear before dispatch.
[Monitor Stress](../verification/system.md#monitor-stress) exercises the
hardware path without isolating the effect of the readback.

| Register | Offset and interrupt | Ownership and ordering |
|---|---|---|
| Mailbox 0 | `0x58`, host IRQ resource 1 | Guest publishes shared state before writing the hint. The host reads it, writes zero, then reads back before publishing the pending event. |
| Mailbox 1 | `0x5c`, host IRQ resource 7, routed as APE AGIC interrupt 33 | Host publishes shared state before writing a hint to an empty mailbox. Guest Linux clears a valid hint and reads back before dispatch. The boot monitor polls for a valid hint, clears it and executes a barrier before handling console input. |

The AMISC register and AGIC routing references above describe the hardware.
The named clocks and `adspall` are BSP resources. The selected rates and
EMC floor are project policy applied through the BSP clock and bandwidth
manager APIs.

#### Guest-to-host hardware path

```mermaid
sequenceDiagram
    participant Guest as Guest Publication Boundary
    participant M0 as AMISC Mailbox 0
    participant HostIRQ as Host Mailbox IRQ
    participant KMD as Host APE Kernel Driver

    Guest->>M0: write valid hint after shared-state publication<br/><i>APE mailbox protocol — AMISC_MAILBOX0 and APE_LINUX_MBOX_VALID</i>
    M0->>HostIRQ: assert level-high interrupt<br/><i>APE hardware interface — mailbox-full0 IRQ</i>
    HostIRQ->>KMD: signal the host interrupt boundary<br/><i>APE hardware interface — mailbox-full0 IRQ</i>
    KMD->>M0: read hint, write invalid value, read back clear<br/><i>APE hardware interface — AMISC_MAILBOX0</i>
```

#### Host-to-guest hardware path

```mermaid
sequenceDiagram
    participant KMD as Host APE Kernel Driver
    participant M1 as AMISC Mailbox 1
    participant AGIC as APE AGIC
    participant A9 as Guest Interrupt Boundary

    KMD->>M1: write valid hint after a write barrier<br/><i>APE mailbox protocol — AMISC_MAILBOX1</i>
    M1->>AGIC: assert interrupt 33<br/><i>APE hardware interface — mailbox-full1 route</i>
    AGIC->>A9: deliver guest interrupt<br/><i>APE hardware interface — AGIC interrupt 33</i>
```

Mailbox 0 carries A9-to-host hints. The host IRQ handler reads its value,
writes the invalid value, and reads the register back before completing the
interrupt. This acknowledgement order drains the posted
clear of the level source. Pending-mask, poll, and eventfd behavior belongs to
[Mailbox and Event Delivery](#mailbox-and-event-delivery).

Mailbox 1 carries host-to-A9 hints. Write a valid value only when the A9 is
running and the mailbox is invalid. Complete the write barrier before the
doorbell write so the receiver can observe the published data. Preserve an
unconsumed valid value.

### Stop and removal sequence

The driver keeps the A9-visible allocation until reset is asserted. The
diagram below shows platform removal. Ordinary stop asserts reset without
disabling the mailbox interrupt paths or releasing clock policy.

```mermaid
sequenceDiagram
    participant KMD as Host APE Kernel Driver
    participant Reset as adspall reset
    participant RAM as A9-visible DMA mapping
    participant IRQ as AMISC and APE AGIC
    participant Clock as Clock and bandwidth policy

    KMD->>IRQ: disable the mailbox interrupt paths<br/><i>APE hardware interface — host mailbox IRQ and APE AGIC enable state</i>
    KMD->>Reset: assert reset<br/><i>APE hardware interface — adspall reset</i>
    opt first assertion reports failure
        KMD->>Reset: retry assertion<br/><i>APE hardware interface — adspall reset</i>
    end
    alt reset confirmed
        KMD->>RAM: allow the A9-visible mapping to be removed<br/><i>APE hardware interface — Tegra SMMU mapping</i>
        KMD->>Clock: release EMC floor and attempt to restore inherited rates<br/><i>APE hardware interface — EMC floor and APE clock rates</i>
        KMD->>Clock: disable clocks in reverse order<br/><i>APE hardware interface — APE clock gates</i>
    else reset cannot be confirmed
        KMD->>KMD: retain A9-visible RAM mapping and enabled clock policy
    end
```

The project observes the reset operation result from the host reset controller.
That result is the project’s reset confirmation. RAM and clock teardown proceeds only after successful reset assertion
or when reset is already held. See
[Failure-safe Teardown](#failure-safe-teardown) for removal retries, the
lifetime of exported buffers, and how software reports errors.

Source layout, build, load, and verification instructions are in the
[Host APE Kernel Driver Source Guide](../../host/module/README.md#ape-kmd).
