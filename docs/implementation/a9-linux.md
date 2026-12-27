<!-- SPDX-License-Identifier: BSD-3-Clause -->

<a id="a9-linux-endpoint-reference"></a>
# Guest Linux Drivers

This is a curated reference for functions introduced by the tracked guest
kernel patch series. The patched upstream tree is an ignored build input, so
these functions cannot be extracted by the repository's Doxygen run. Links
below point to the patches that introduce the implementation.

The [Guest Linux Drivers architecture](../architecture/a9-linux.md#guest-linux-drivers) allocates
these functions to cross-component features and endpoint behaviors.

<a id="device-tree-input"></a>
## Device Tree input

The platform-selection patch `0001-arm-tegra-add-APE-platform-selection.patch`
selects the APE guest platform for the tracked kernel configuration.

`guest/dtb/tegra210-ape.dts` supplies the base flattened tree for the
single Cortex-A9 guest. Its compatible strings, register regions, interrupts,
and reserved ranges must satisfy the [Guest Device Tree bindings](../architecture/a9-linux.md#guest-device-tree-bindings).
The loader may patch only the selected boot policy and runtime values listed
under [Device Tree mutation](../architecture/ape-service.md#device-tree-mutation).
Guest drivers obtain their resources from the resulting tree during probe.

<a id="clock-and-timer-configuration"></a>
## Clock and timer configuration

The tracked A9 device tree describes the ARM private timer, watchdog, and
global timer using one fixed-clock input patched by the host before boot. The
standard ARM global-timer clocksource and TWD clockevent drivers consume that
immutable rate; no guest DVFS path may change it after reset release.

<a id="direct-nfs-root-configuration"></a>
## Direct NFS-root configuration

`guest/kernel/ape.config` builds IP autoconfiguration, the APE Ethernet
endpoint, NFSv3 client support, and kernel NFS-root mounting into the image.
This permits the network endpoint to become usable before `/sbin/init` and
allows the kernel to mount a Host NFS Server export directly as `/`.

## Interrupt and doorbell provider

Source: patches
[`0002`](../../guest/kernel/patches/0002-irqchip-gic-support-the-Tegra-APE-secondary-AGIC.patch)
[`0003`](../../guest/kernel/patches/0003-soc-ape-add-shared-mailbox-doorbell-provider.patch), and
[`0015`](../../guest/kernel/patches/0015-ape-retain-doorbell-and-validate-console.patch).

<a id="tegra_ape_agic_bridge_irq"></a>
### `tegra_ape_agic_bridge_irq()`

Consumes the interrupt ID captured by the APE FIQ bridge and dispatches it
through the secondary AGIC domain. Its IRQ-handler inputs are the bridge IRQ
and per-CPU device token. It returns `IRQ_HANDLED` for a dispatched ID and
`IRQ_NONE` for a spurious ID. The captured ID is cleared before generic IRQ
dispatch; end-of-interrupt is written if dispatch rejects the ID.

<a id="doorbell-provider-bind-and-unbind"></a>
### Doorbell provider probe

`ape_doorbell_probe(pdev)` maps the platform's AMISC resource, initializes
the notifier chain, and installs the mailbox IRQ before publishing the
singleton. It returns zero on success, `-EBUSY` for a second instance, or
the resource or IRQ setup error. The built-in, fixed-DT provider suppresses
sysfs bind/unbind. Its published instance remains valid until reset.

<a id="ape_doorbell_register"></a>
### `ape_doorbell_register()`

Registers one transport consumer on the doorbell provider's atomic notifier
chain. The input notifier must remain valid until it is unregistered. It
returns zero on success or a negative kernel error, including
`-EPROBE_DEFER` while the provider is not ready. Callbacks execute in
interrupt context and must not sleep.

<a id="ape_doorbell_unregister"></a>
### `ape_doorbell_unregister()`

Removes a previously registered notifier from the active provider. It accepts
the same notifier object passed to `ape_doorbell_register()` and returns zero
or a negative kernel error. Successful unregistration synchronizes callbacks.
Drivers unregister before releasing callback state.

<a id="ape_doorbell_ring"></a>
### `ape_doorbell_ring()`

Notifies the host after a guest producer has published shared state. Its input
is a nonzero set of transport event bits without the hardware-valid bit. It
executes the required write barrier and returns zero when the mailbox write is
issued, otherwise a negative kernel error. Shared memory remains authoritative
when mailbox values coalesce.

<a id="ape_doorbell_interrupt"></a>
### `ape_doorbell_interrupt()`

Acknowledges one host-to-A9 mailbox value and passes decoded event bits to the
atomic notifier chain. Its IRQ-handler inputs identify the mailbox
IRQ and provider instance. It returns an IRQ disposition; consumers must
rescan their shared state rather than infer queue contents from the bitmask.
The provider invokes the registered atomic notifier chain for the event bits;
the event definitions identify which endpoint to rescan but never carry queue
contents.

## Console endpoint

Source: patches
[`0004`](../../guest/kernel/patches/0004-tty-hvc-add-APE-shared-memory-console.patch) and
[`0015`](../../guest/kernel/patches/0015-ape-retain-doorbell-and-validate-console.patch).

<a id="ape_earlycon_setup"></a>
### `ape_earlycon_setup()` and early console writes

The flattened DT earlycon binding for `tuxonape,ape-console` invokes
`ape_earlycon_setup(device, options)`. It checks that the console registers
are mapped and the shared ring header is valid, then installs
`ape_early_write(con, text, count)`. Setup returns zero or `-ENODEV`.
The write callback returns no status. It publishes bytes to the monitor's
output ring, bounds retries when the ring is full, and accounts for any
remaining bytes as dropped. This early path precedes HVC notifier binding.

<a id="hvc-bind-and-unbind"></a>
### HVC probe

`hvc_ape_probe(pdev)` maps and validates the console ring, allocates HVC
index zero, and registers the doorbell notifier before publishing IRQ
readiness. It returns zero on success or a negative setup error. Notifier
registration failure removes the newly allocated HVC and propagates its error,
including probe deferral. Failure clears transient attachment pointers. On
success the fixed-DT built-in driver stays bound until reset and rescans
pending input. Sysfs bind/unbind is disabled.

<a id="hvc_ape_put_chars"></a>
### `hvc_ape_put_chars()`

Copies HVC output into available A9-to-host console-ring space. Inputs are the
HVC virtual terminal number, source buffer, and requested byte count. It
returns the number accepted, `-EAGAIN` under normal ring backpressure, or
another negative error for invalid shared state. During a panic it accounts a
bounded drop rather than allowing a full ring to deadlock the guest. It rings
the host only after publishing the producer index.

<a id="hvc_ape_get_chars"></a>
### `hvc_ape_get_chars()`

Consumes host-to-A9 console bytes into the HVC input buffer. Inputs are the
terminal number, destination, and capacity. It returns the number consumed or
a negative error, and publishes released ring space before notifying the host.

<a id="hvc_ape_doorbell"></a>
### `hvc_ape_doorbell()`

Receives a notifier block, event mask, and unused callback data. For every
delivered hint it calls `hvc_poll()` if an HVC instance is bound and calls
`hvc_kick()` if polling reports pending work. It returns `NOTIFY_OK`. The ring
state determines whether any console work is available.

## Ethernet endpoint

Source: patch
[`0005`](../../guest/kernel/patches/0005-net-add-APE-shared-memory-Ethernet-driver.patch).

<a id="ape_net_probe"></a>
### `ape_net_probe()`

The platform callback takes the Ethernet device's DT resources. It maps and
validates the shared layout, records its generation, checks the shared MAC,
and initializes NAPI before registering the netdev with carrier off. It then
registers the doorbell notifier. Success returns zero. Invalid layout or MAC
returns `-EPROTO` or `-EINVAL` respectively. Resource errors, including
doorbell probe deferral, propagate through the managed unwind. The
administrative open callback subsequently publishes guest readiness.

### Ethernet administrative open and stop

`ape_net_open(netdev)` implements `ndo_open`. It returns `-EIO` for a stale
generation. On success it enables NAPI, publishes guest readiness, orders the
shared write before sending the network-state hint, and updates carrier.

`ape_net_stop(netdev)` implements `ndo_stop`. It stops the transmit queue,
drops carrier, disables NAPI, clears guest readiness, and orders the clear
before sending the network-state hint. Both callbacks return zero on success.

<a id="ape_net_start_xmit"></a>
### `ape_net_start_xmit()`

Publishes one socket buffer into the next free A9-to-host fixed slot. Inputs
are the skb and guest net device. It returns the standard netdev transmit
status, stops the queue when no slot is available, and rings the host only
after descriptor and producer publication.

<a id="ape_net_poll"></a>
### `ape_net_poll()`

Runs the NAPI receive path for host-to-A9 slots. Inputs are the NAPI context
and work budget. It returns the number of packets processed, releases each
consumed slot in order, and completes NAPI only after a final empty check.

<a id="ape_net_doorbell"></a>
### `ape_net_doorbell()`

Receives standard notifier arguments and returns `NOTIFY_OK`. On every
delivered hint it rescans link state. For an administratively up netdev it
schedules NAPI when possible and wakes a stopped transmit queue if carrier
is up and a shared slot is free.

## Lifecycle control

Source: patch
[`0006`](../../guest/kernel/patches/0006-soc-ape-add-lifecycle-control-channel.patch).

<a id="ape_control_probe"></a>
### `ape_control_probe()`

Takes a platform device, maps and validates its lifecycle channel, initializes
request work, registers a doorbell notifier, and then registers the kernel
poweroff and restart handlers. It publishes `READY` only after registration
succeeds. It returns zero or a negative setup error, including `-EPROTO` for an
invalid layout or probe deferral if the doorbell provider is absent. Managed
cleanup unregisters the notifier and waits for pending request work to end.

<a id="ape_control_doorbell"></a>
### `ape_control_doorbell()`

Receives the standard notifier block, event mask, and unused callback data.
It schedules lifecycle work for `APE_DOORBELL_CONTROL` and returns
`NOTIFY_OK`. The worker reads and validates the shared command sequence in
process context.

<a id="ape_control_publish"></a>
### `ape_control_publish()`

Publishes guest lifecycle state, acknowledgement, and error fields with the
required ordering, then rings the host control doorbell. Inputs select the
state and error being reported. It is the common publication primitive for
poweroff, restart, readiness, and failed requests.

<a id="ape_control_poweroff"></a>
### `ape_control_poweroff()`

Implements the registered system-off poweroff handler. Its callback data is
the control-channel instance. It publishes `POWEROFF`, then waits indefinitely
for host-owned reset and therefore does not return during normal operation.

<a id="ape_control_restart"></a>
### `ape_control_restart()`

Implements the registered restart handler. It publishes `RESTART`, then waits
for host-owned reset so the retained service can boot the next generation; it
does not return during normal operation.

<a id="ape_control_process_request"></a>
### `ape_control_process_request()`

Runs deferred work for a sequenced host command. Its input work item identifies
the control instance. It validates a new command sequence, invokes orderly
poweroff or reboot for a supported request, and publishes failure for an
unknown command. A successful acknowledgement is published by the matching
system-off handler immediately before waiting for host reset.

## Time and entropy services

Source: patches
[`0007`](../../guest/kernel/patches/0007-soc-ape-add-host-time-and-entropy-services.patch),
[`0008`](../../guest/kernel/patches/0008-soc-ape-fix-RTC-device-data-lookup.patch),
and [`0014`](../../guest/kernel/patches/0014-soc-ape-fix-RTC-snapshot-retry.patch).

<a id="ape_services_probe"></a>
### `ape_services_probe()`

Takes a platform device and validates its mapped services page. Initializes
the entropy wait queue, registers the doorbell notifier, then registers the
RTC and hardware RNG. It returns zero or the negative setup or registration
error. An invalid layout returns `-EPROTO`. An unavailable doorbell provider
defers probe, and managed unwind removes earlier registrations on failure.

<a id="ape_services_doorbell"></a>
### `ape_services_doorbell()`

Receives the notifier block, event mask, and unused callback data. It wakes
interruptible entropy readers when `APE_DOORBELL_SERVICES` is set and returns
`NOTIFY_OK`. Readers recheck the producer and consumer indices after wakeup.

<a id="ape_services_read_time"></a>
### `ape_services_read_time()`

Reads the host's sequence-protected realtime snapshot into the RTC API's time
structure. Inputs identify the RTC device and destination. It retries an
in-progress or changed update, accepting fields only after observing matching
even sequence values. It returns zero for a coherent snapshot, `-ENODEV` for
missing driver state, or `-EIO` for an invalid nanosecond field. Retry is not
bounded if the host never publishes a stable snapshot.

<a id="ape_services_request_entropy"></a>
### `ape_services_request_entropy()`

Publishes current entropy demand and rings the host services doorbell after
the required barrier. Its input is the services instance. It returns zero or
the negative error from the doorbell provider; requests may safely coalesce
because the counters are authoritative.

<a id="ape_services_hwrng_read"></a>
### `ape_services_hwrng_read()`

Consumes available host-produced entropy for the HWRNG API. Inputs are the
RNG object, destination, maximum size, and whether waiting is allowed. It
returns up to the available byte count and updates the consumer counter after
reading. An empty ring triggers a refill request. A nonblocking call returns
zero after a successful request. A blocking call waits interruptibly and
rechecks the ring. Invalid counters or failed notification produce `-EIO`.

## Crash reporting

Patch `0010-soc-ape-add-oops-self-test-trigger.patch` adds the controlled
oops trigger. Patch `0013-soc-ape-add-hang-self-test-trigger.patch` adds the
hang trigger for lifecycle fault injection. Patch
[`0018`](../../guest/kernel/patches/0018-ape-harden-crash-publication.patch)
bounds the resource, consumes the most recent unconsumed die context in an oops, and skips
sequence zero on wrap. Earlier reference kernels used the reserved provenance
flag for preceding-oops registers.

Sources: patches
[`0009`](../../guest/kernel/patches/0009-soc-ape-add-host-visible-crash-reporting.patch)
through
[`0012`](../../guest/kernel/patches/0012-soc-ape-defer-recoverable-crash-doorbell.patch).

<a id="ape_crash_probe"></a>
### `ape_crash_probe()`

Takes a platform device and maps and validates its crash record. It prepares
capture storage, registers the die notifier, then registers the kmsg dumper.
With the development crash-test option enabled, probe also exposes the test
attribute below. It returns zero or a negative setup error, including
`-EPROTO` for an invalid shared layout. Managed cleanup unregisters its
callbacks and removes the test attribute where present.

### Guest crash-test trigger

The write-only `trigger` sysfs attribute on the crash platform device is
available with `CONFIG_APE_CRASH_TEST`. Its `trigger_store()` callback accepts
the `oops`, `panic`, and `hang` test commands. These enter the corresponding
guest fault or hang path, so the write need not return. Unrecognized input
returns `-EINVAL`. The attribute is intended for the crash and live
fault-injection verification designs. The hang stimulus exercises host
recovery without publishing a guest crash record.

<a id="ape_crash_die"></a>
### `ape_crash_die()`

Captures register and exception metadata from a recoverable ARM oops notifier.
Inputs are the notifier, die event, and `die_args`. It returns a notifier status
without claiming the exception and retains the snapshot for the subsequent
bounded kernel-log publication.

<a id="ape_crash_dump"></a>
### `ape_crash_dump()`

Copies a bounded printk tail and available exception metadata into the shared
crash record. Inputs are the kmsg dumper and reason details. It serializes
publishers, marks the sequence unstable while writing, and publishes the final
even sequence last. Panic notification is immediate; recoverable notification
is deferred out of the fragile dump context.

<a id="ape_crash_notify"></a>
### `ape_crash_notify()`

Runs deferred work for a recoverable record after its shared sequence is
stable. Its work-item input identifies no independently owned state; it rings
the crash doorbell and returns no value. Driver removal cancels pending work
before releasing the instance.
