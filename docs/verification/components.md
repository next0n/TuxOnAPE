<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Component Verification Design

Component verification is documented only where a focused test exercises one
component or one shared contract with an independently meaningful oracle.
Most component cases are hardware-free; the guarded APE KMD control-boundary
case uses the real driver and hardware without booting the A9. Broader
cross-component behavior remains in the
[System Verification Design](system.md#system-verification-design).

A focused design is warranted when the component exposes an independently
meaningful oracle: for example parsing or validation policy, shared-layout
agreement, bounds handling, state transitions, or resource lifetime. A
component contribution is intentionally omitted here when exercising it in
isolation would merely reproduce mocks of the cooperating system. In that
case, the parent feature is covered by the corresponding
[System Verification Design](system.md#system-verification-design), without
claiming that the system scenario is a component test.

Interface-level observations, such as the KMD ioctl results, are conformance
criteria. Tests that extract named functions, use implementation-specific
mocks, or check particular source ordering landmarks are reference regression
checks. A replacement implementation can use different test entry points to
demonstrate the same externally observable behavior and ordering.

The generated **Verification Results** page identifies the newest
locally retained execution for each design. Use `make verification-report` to
run the safe component suite and refresh that evidence.

## APE Service component tests

**Reference regression checks.** The launcher lifecycle, runtime dispatch,
and NAT cleanup harnesses exercise private helpers with fault stubs.

**Scope.** The host-tool self-tests exercise CLI and `ape-linux` privilege policy,
image layout and DT mutation, console rings, Ethernet slots, lifecycle
control, host time and entropy, and crash-record snapshots using simulated
shared state.

**Oracle.** Each test constructs valid and invalid state, invokes the same
implementation path used by `apectl`, and checks returned status, copied data,
indices, generation handling, and bounds. The aggregate passes only when every
self-test exits successfully. For Ethernet, lifecycle, time and entropy,
and crash reporting, independently add an unknown feature bit and clear
the required mask. Both attachments must fail with `EPROTO`. Also reject
zero generation at lifecycle, services and crash attachment, misplaced
entropy storage, incorrect crash log size and a console without `READY`.

The case executes `make check-host`, whose aggregate includes CLI and
launcher-policy scripts, compiled host C tests, build-profile checks, and the
crash-report oracle test. These subjects need not be separate top-level
verification commands to be executed and recorded by this case.

| Test | Test subject and principal oracle |
|---|---|
| [`ape_cli_test.sh`](../../host/tools/tests/ape_cli_test.sh) | CLI parsing rejects missing, duplicate, conflicting, and misplaced options without relying on GNU argument permutation. Image preflight rejects an incomplete monitor vector table. |
| [`ape-launcher-policy-test.sh`](../../tests/ape-launcher-policy-test.sh) | Public `ape-linux` lifecycle commands explain and cross the sudo gateway, observation commands remain unprivileged, options survive elevation, and internal entry points reject an ordinary user. |
| [`ape-launcher-lifecycle-test.sh`](../../tests/ape-launcher-lifecycle-test.sh) | Startup rejects failed FIFO creation. Control delivery expires without a reader and delivers the exact command to a live reader. Competing commands fail while the lifecycle lock is held. A caller accepts only its own startup and stop records. Reject duplicate required status fields and malformed or out-of-range generations. Reboot waits past monitor readiness, rejects a failed generation, and handles wrap. Teardown reports worker and module-unload failures. Failed NAT cleanup retains ownership for retry. Stop rejects surviving orphaned workers and helpers without erasing their records. Failed inspection preserves control and worker records. Failed restart-policy capture prevents restoration; failed restoration retains the backup. TAP setup propagates failures from the MTU, address, and link-up commands. |
| [`check_build_profiles.py`](../../tests/check_build_profiles.py) | The direct-NFS Ubuntu target reaches its required host, monitor, DTB, kernel, and Ubuntu-root dependencies without reaching Buildroot, an initramfs, or the Buildroot manifest. |
| [`ape_diagnostic_console_test.c`](../../host/tools/tests/ape_diagnostic_console_test.c) | Run the direct console with simulated device calls, a shared mapping and a pipe. Leave one TX byte free. A published console starts without a readiness hint. Failed BOOT must still issue STOP before releasing the allocation. The first byte is consumed after a busy kick, with and without a resulting eventfd wakeup. Require the second byte after wrap, EOF termination, and stop and eventfd removal before free. A leading Ctrl+] must exit without forwarding subsequent input, including with a producer keeping the output ring full. A signal while the input ring stays full must release the device without forwarding the remaining bytes. |
| [`ape_console_test.c`](../../host/tools/tests/ape_console_test.c) | Open an exclusive PTY client, close it, handle the close notification and reattach to the retained terminal. Require link removal at destruction. Check fixed console geometry at attachment and during I/O, full-ring flow control, released-space observation, byte preservation, and malformed-counter rejection. Accept committed monitor exceptions and descriptor rejections only after their separate publication markers are visible. Reject partial, incompatible, invalidated, and malformed records. |
| [`ape_net_test.c`](../../host/tools/tests/ape_net_test.c) | Ethernet readiness, sticky failure, full/writable transitions, wraparound, payload preservation, the shared descriptor corpus, and invalid counters. |
| [`ape_control_test.c`](../../host/tools/tests/ape_control_test.c) | Reject zero generation and a truncated control region before initialization. Check command publication, acknowledgement snapshots, sequence wrap, and header validation. |
| [`ape_device_test.c`](../../host/tools/tests/ape_device_test.c) | Wrapped ioctls exercise mailbox contention and retries, failed BOOT followed by STOP, failed STOP followed by confirmed reset, and retained ownership after mapping rollback fails. A coalesced monitor-ready and crash snapshot fails boot readiness, a valid READY header can arrive without a readiness event, and a readiness hint without a valid header cannot establish readiness. |
| [`ape_services_test.c`](../../host/tools/tests/ape_services_test.c) | Stable time publication, entropy refill ownership, counter validation, and header validation. |
| [`ape_crash_test.c`](../../host/tools/tests/ape_crash_test.c) | Stable crash snapshots, stale-generation rejection, duplicate suppression, payload and length validation, and stderr fallback without changing oops or panic classification. |
| [`check_crash_reports_test.py`](../../tests/check_crash_reports_test.py) | Synthetic complete oops/panic reports pass; incomplete, wrong-generation, odd/repeated-sequence, missing-register, incorrect-provenance, stale-register, and duplicate reports fail the hardware scenario's log oracle. A fixture spans one normal log rotation. |
| [`linux_image_test.c`](../../host/tools/tests/linux_image_test.c) | DT memory, initrd, timer, NFS and reserved-memory mutation, boot-argument replacement and preservation, optional-property removal, and malformed-DTB rejection. Load all four image files into a test mapping and verify payloads, the final DT and the committed descriptor. A rejected replacement must leave the ready mark clear. |
| [`ape_status_test.c`](../../host/tools/tests/ape_status_test.c) | Atomic `apectl` status records, lifecycle-state parsing, PID/generation validation, and malformed or partial record rejection. |
| [`ape_metrics_test.c`](../../host/tools/tests/ape_metrics_test.c) | Device activity, console backlog/drop, distinct guest TX and RX packet, byte and error counts, generation and effective-clock values are extracted and atomically published. Published state fields distinguish a valid zero backlog, invalid sampled distances or layouts, and unavailable counters from unpublished channels or stale Ethernet generations. |

**Limitations.** The detached launcher tests execute the foreground and
supervisor logic with simulated resources. The system tests exercise mailbox
interrupts, the A9, the Tegra SMMU, and TAP networking. The KMD reset and
mailbox retry case injects reset-controller failure through a stub. Recovery
on the next privileged open after such a failure has no hardware test.

Run `make check-host`; implementation and individual checks are described
by the [`apectl` Source Guide](../../host/tools/README.md#apectl-source-guide).

**Exceptional paths and evidence.**

| Obligation | Evidence and limits |
|---|---|
| Lifecycle command sequencing | The host control test checks sequence wrap and acknowledgement reads. The [guest lifecycle harness](../../tests/check_guest_lifecycle_test.py) compiles guest request handling and host state dispatch. It checks duplicates, invalid commands, sequence wrap, unsolicited restart during shutdown and matching poweroff acknowledgement. Hardware scheduling of overlapping requests remains untested. |
| NAT rollback and ownership | For forwarding and each of the three firewall rules, the launcher harness rejects acquisition failure, injects cancellation before the ownership update, forces a record-write failure after acquisition, and checks retry after failed cleanup. A separate case preserves a pre-existing rule. The system Outbound NAT case checks real forwarding and teardown on the Jetson. |
| Progress under TAP backpressure | [Runtime dispatch harness](../../tests/check_runtime_dispatch_test.py) compiles the worker output dispatch and TAP drain. A blocked write retains its packet, continuous TX readiness consumes at most one queue per pass, and console output progresses in both cases. This is a bounded-work test with simulated I/O. |
| Asynchronous log writer ownership | The runtime dispatch harness starts the real bounded writer through the launcher shell helper. Normal drain must flush the log before returning. After killing a supervisor with a producer still holding the pipe, the lifecycle lock must be available while the log lock remains held. Releasing the producer must flush its final bytes and release the log lock. |
| Peer Ethernet failure during active TAP | The same harness sets peer FAILED with a frame staged for TAP. The worker must discard the staged frame, take its fatal dispatch exit, attempt link failure notification, confirm reset before backend destruction, and publish a failed exit record. This check uses the reference worker statements with simulated backends. |
| Entropy interruption and recovery | The services self-test checks refill and bounds. Time, Entropy, and NFS exercises host-to-guest delivery. The guest services harness covers empty nonblocking reads, interrupted blocking wait, failed refill hint, successful refill without duplicate consumption, and invalid occupancy. |
| Process and module acquisition | Run the foreground launcher and detached supervisor against simulated resources. Cancel before the module, worker, control reader, NFS, and NAT stages. Inject a supervisor PID-record failure and a failed module unload during startup unwind. In each case require a failed start, an unopened boot gate, and unchanged restart policy. After failed unload require the marker to survive until a later `stop` removes the module. The per-resource tests also inject cancellation before recording each acquisition, fail owner-record writes, and check retention after unload or helper-inspection failures. |
| Startup commitment | Exercise normal acknowledgement, worker and policy-write failures, acknowledgement failure after policy replacement, foreground loss during acknowledgement, and control-helper loss. Let the foreground time out naturally when acknowledgement fails. Require its timeout diagnostic, the committed policy, and a live supervisor with a running worker. Check the saved policy and whether the service stays up or unwinds in the other cases. Hold the service lock independently and require stopped recovery to preserve ownership until it can acquire the lock. |
| Policy and record publication | Run the same valid and invalid policy corpus through public start and the saved-policy restart path with real launcher preflight. Compare effective policies for accepted profiles and legacy replay. Reject invalid or truncated records, prohibited option combinations, unsupported numeric representations, timer overflow, and export aliases that resolve to paths containing newlines before invoking stop. Include a sibling directory whose name differs only by a trailing newline. Reject an unsupported automatically discovered uplink before changing forwarding or firewall rules. For a valid automatic uplink, run recovery from the saved ownership record with no interface discovery. Require removal of all owned rules, restoration of forwarding, and retirement of the record. Fault directory targets and renames for each launcher record publisher, require preservation of the prior record on failed replacement, and confirm the exact destination on success. |
| Runtime observation | Report saved and live state separately during candidate startup. Check missing or invalid saved policy, valid active and inactive live NAT, missing and malformed live records, and same-PID records from a different lifetime. Compare live and saved policy only for a matching supervisor. Flag different active and explicitly requested uplinks, and accept matching, automatically chosen, or inactive uplinks. Label the backend snapshot as startup configuration and suppress it after stop. Preserve guest-generation checks for actual metrics. |
| Invalid ownership records | Run startup and stopped-service recovery with malformed, unreadable, and linked owner records for the supervisor, worker, helpers, NAT, and module. Require both commands to fail, preserve the record, and avoid acquiring the module. Require `status` to report unknown supervisor and worker identity and unknown module state when inspection fails. Reject reused or unverified process identities. |
| Reset evidence | Exercise malformed, unreadable, linked, partial, legacy, and current exit records across startup, stop, and status. Require startup and module unload to fail when reset evidence is unusable, and allow a fresh exclusive open to recover unknown reset. Fail publication of the terminal exit and verify that the pending marker overrides an older confirmed record. |
| Terminal writer and readers | Publish both reset outcomes through the C worker writer and feed them to both shell readers. Reject missing, duplicated, corrupted, and linked record fields. Require a live stop to reject a matching PID with a different process start time. |
| Final observation and reset outcome | The [runtime dispatch harness](../../tests/check_runtime_dispatch_test.py) checks STOP before capture, successful retry while the console reader is still attached, and no capture when both attempts fail. Its crash fixture uses the real reader and log writer to require a persistent report for a late stable panic and a diagnostic for an interrupted odd publication. The launcher harness checks a clean stop, worker failure with confirmed reset, recovery through an exclusive reopen when worker evidence is absent, and unconfirmed reset. In every case where the worker is known to have exited, NFS is withdrawn. Module removal requires confirmed reset. |
| Boot gate | Launcher readiness tests cover stale or malformed worker records. The worker harness checks gate release, cancellation, inspection failure and timeout using a simulated filesystem and clock. |
| Retained resources | The KMD harness injects reset failure and checks that unprivileged or failed reopening preserves RAM. Successful privileged retry releases RAM after confirming reset. This recovery path lacks board evidence. |
| Direct diagnostic execution and reset | The diagnostic harness covers partial writes, busy or missing hints, escape and EOF for `console`. It also runs the `run-test` monitor readiness and eight loopback rounds against a simulated controller. For both commands it injects a successful STOP, a failed STOP followed by reset inside `FREE_RAM`, and failure of both operations. Require a failure exit if STOP fails, no guest console bytes or hints after STOP, and no allocation release in the unconfirmed case. The KMD harness separately verifies retained backing. For `alloc`, which never boots the A9, verify that release failure is returned without requesting STOP. |
| Shared invocation contracts | The CLI harness submits the same invalid-file corpus to each image-consuming command. The runtime dispatch harness raises real signals against both session modes. SIGUSR1 requests retained reset only for Linux. Both sessions still handle stop signals. |

The console component test fills the shared output ring with IRQ readiness
disabled and verifies raw capture without opening a PTY. The worker harness
checks STOP before bind and capture, skips capture on failed STOP, handles
an absent console header, and propagates a capture error without sending
a doorbell. The fairness case observes the final poweroff line on Jetson.

The console self-test also seeds old monitor publications, invalidates the
markers and checks that a failed next boot cannot reuse them. It checks
partial headers before READY, fresh published headers, versioned early
diagnostics and the retained PTY input-flush boundary.

## Shared ABI consistency

**Reference regression check.** The checker compares the current reference
sources and build inputs against the normative ABI and hardware layout.

**Scope.** The checker compares the authoritative host headers with guest
definitions embedded in the A9 Linux patch series, including derived
constants, offsets, sizes, and complete shared structures. It also resolves
the five guest channel windows from the monitor base and ABI offsets, compares
their addresses and sizes with the base DTS, and checks the Linux RAM start,
mailbox addresses and level-high SPI 1 binding.

**Oracle.** Every compared constant and data structure must match the
authoritative definition, and every public ABI field must retain its required
documentation. The shared windows, boot descriptor and early exception
record must fit below Linux RAM without overlap. The monitor and driver must
agree on both mailbox addresses within the guest AMISC window.

**Limitations.** Static agreement cannot prove cache coherency, memory
ordering, notification delivery, or runtime ownership. Live tests exercise traffic, reboot and
notification progress under the tested conditions. Review each producer and
consumer against its mapping attributes and ordering rules to establish
whether the required barriers are present. The RTC harness below checks
snapshot acceptance independently.

Run `python3 tests/check_abi.py` or include it through `make check`.

## Guest transport endpoints

**Reference regression check.** Compile the guest console geometry and
byte-ring operations, Ethernet open, stop, transmit and receive poll, the
HVC and doorbell probes, and mailbox 1 IRQ handler from the applied patches.

**Oracle.** Console checks reject an unpublished header or incorrect fixed
geometry. Writes wrap at both the storage boundary and the absolute counter,
return `-EAGAIN` for full, and reads reject impossible occupancy. The guest
and host run the same Ethernet descriptor corpus covering both length
boundaries, missing and unknown flags, reserved bits and sequence wrap.
Invalid Ethernet descriptors leave the slot in place and fail the generation.
An skb allocation failure counts as a local drop and still releases the
valid slot. Administrative down/up preserves FAILED, and neither guest poll
nor transmit advances the queues in that state. A fresh generation must
bind before reopening. A malformed nonzero mailbox is retired without dispatch.
A valid mailbox is cleared and read back before notifier callbacks.
Missing or short console and doorbell windows fail before mapping. Failed
HVC allocation, deferred registration, notifier failure or failed IRQ registration must not
publish readiness. After successful probe the HVC path must rescan pending
input and a duplicate provider must fail. The reference guest configuration
builds both endpoints in, disables modules, and suppresses sysfs rebinding.

**Limits.** This case exercises protocol decisions and call ordering with
ordinary memory. Actual IRQ delivery, HVC binding, NAPI scheduling and
CPU/MMIO visibility are exercised by the corresponding system scenarios.

Run `python3 tests/check_guest_transports.py` or `make check-guest`.

## Monitor descriptor validation

**Reference regression check.** The harness extracts the monitor's descriptor
path and substitutes the final entry call. A malformed header must report
HEADER, an overflowing advertised RAM extent must report RANGE, and short,
unaligned or bad-magic DTBs must report DTB without entering Linux. A valid
descriptor must publish ENTERED and forward the provided entry arguments.
The [Reset-stage Diagnostics](system.md#reset-stage-diagnostics) case checks
the physical handoff.

Run `python3 tests/check_monitor_descriptor.py` or `make check-guest`.

## Guest RTC snapshot reader

**Reference regression check.** The harness extracts the reference RTC and
HWRNG readers and checks their behavior with scripted I/O.

**Scope.** Compile the actual patched guest RTC and HWRNG read functions into a small
host harness, using scripted I/O reads. Apply the tracked services-file hunks
only in a temporary tree; existing kernel sources and artifacts are untouched.

**Setup and stimulus.** Run `make check-guest` with a host C compiler and GNU
patch available. Supply initial odd sequences, a changed even sequence, a
writer becoming active during the read, a stable 64-bit timestamp, invalid
nanoseconds, and missing driver state.

**Oracle.** An odd sequence must cause a retry without reading fields. A
changed or odd final sequence must discard the snapshot. Only matching even
sequences may produce an RTC result, including seconds above 32 bits. Invalid
nanoseconds return `-EIO`; missing state returns `-ENODEV`. Every scripted read
must occur in the expected order and the compiled harness must exit zero.

**Shared-memory coverage.** The host publishes the RTC timestamp as several
shared fields. If the guest reads while the host is updating them, it can
combine fields from different updates. The shared-memory contract requires
the reader to discard that snapshot. The harness scripts the reads around
the sequence samples and checks that the reader retries instead of returning
a mixed timestamp.
It exercises neither a concurrent host writer nor actual Device-mapped I/O.
Barrier placement and coherency require source review. The live time and
entropy case supplies separate evidence of producer and consumer progress.

## Guest lifecycle transitions

**Reference regression check.** The harness extracts guest lifecycle work and
the host state dispatcher from the reference sources.

**Scope and oracle.** Run `make check-guest`. The harness compiles the patched
guest publication and command work with the host's runtime state dispatcher.
A command queued before READY must do no work until the gate opens. A zero or repeated command sequence must do no work. Invalid input must
publish `FAILED` and the error for that request, including at event-sequence
wrap. A restart during an orderly shutdown reports restart and has no
matching poweroff acknowledgement. A matching poweroff reports success.
The harness supplies sampled fields and tests transition semantics. The
shared-memory ordering case covers the separate publication overlap model.

## Shared-memory ordering

**Reference regression check.** The source oracle depends on named functions
and ordering landmarks in the current implementation.

Run `python3 tests/check_shared_ordering.py` or `make check-guest`. The
checker reconstructs the affected guest files from the tracked patches in a
temporary directory. It checks ordered access and publication landmarks in
the host, boot monitor and guest Linux paths for console, Ethernet,
lifecycle, RTC, entropy, early diagnostics, crash reporting and both
doorbell directions. Descriptor rejection and CPU exception checks cover
payload publication before the commit marker and mailbox hint, and host
acquisition of the marker before format checks. The exception path must
leave the boot descriptor unchanged.

**Oracle.** The relevant landmarks must occur in the specified order in
each function. The check must detect removal of ordering operations,
relaxed atomics, no-op barriers and standalone fences moved past the
following protected access. Mutation checks also cover unbraced and braced
conditional fences, zero-trip loops and loop-control statements that skip
a fence before publication. The checker recognizes standalone fences,
lexical branch and loop scopes, and direct jumps over a fence. Changes to
other control-flow forms still require review. The
visibility models enumerate event orders for payload publication, slot reuse,
notification and odd/even snapshots. They reject stale data, premature
overwrite and acceptance of a mixed RTC snapshot. Removing an ordering edge
must allow a forbidden outcome.

**Limits.** The models express required visibility relationships. They do
not model the ARM memory system, DMA or MMIO. The source checks detect
changes to selected operations and their textual order. Mapping attributes,
conditional paths and architecture-specific accessor guarantees still need
review when changed. Lifecycle events use the same odd/even visibility model as RTC. The host
control test verifies that an odd publication yields no actionable event
and a later committed sample yields the acknowledgement.
Jetson traffic, notification and lifecycle scenarios exercise the integration
under load. See [Shared-memory software access](../architecture/a9-linux.md#shared-memory-software-access).

## Guest crash publisher

**Reference regression check.** Compile the publisher from the tracked guest
patches and use controlled shared RAM, log and notification callbacks.

**Oracle.** An oops commits an even sequence and its exception registers.
Reenter the publisher with a panic while the real oops publisher is at
the barrier before its even commit. Require the odd sequence and oops
fields to remain intact and that the nested call sends no notification. After release, overwrite
the record with an independent panic at the wrap boundary. Require a nonzero
even sequence, no inherited register or log validity, and exactly one
notification after publication.

## KMD reset and mailbox retry

**Reference regression check.** The harness extracts the reference KMD
routines and drives their failure paths with stubs.

**Scope.** Compile the tracked allocation, boot, probe, removal, reset,
eventfd and event snapshot routines against fault stubs. No guest or
device is needed. The harness also runs the real mailbox interrupt handlers
and clock-rate restoration routine with fake MMIO and clock providers.

**Transaction checks.** Fail allocation metadata, DMA and IOVA checks,
module reference, dma-buf export, fd reservation and copy-out in turn.
Require reset-state recovery with every temporary reference released. On
success the exported fd is installed before the driver publishes
RAM_ALLOCATED. Reject timer mismatch and route failure before boot
programming. After a failed reset release, require explicit STOP before
retry and preserve RAM. Inject failures from DT discovery through IRQ and
userspace publication during probe, including lookup and enable failure for
each individual clock. Require rollback of acquired resources.
On removal, verify both reset attempts and retain RAM and clock ownership
if they fail. A successful reset releases the controller's reference while
the exported fd still owns its backing memory. Inject a clock setter failure
and a dependent-clock readback mismatch after successful reset. Report both
and still restore the other direct clock, release EMC ownership, and disable
the clocks.

**Mailbox checks.** A malformed hint is cleared without publication. A valid
unknown bit only gives the generic event, and a valid subscribed bit signals
the counter. Misrouting masks the IRQ and wakes waiters once.

**Oracle.** A reset-controller error leaves the active allocation referenced
and the device state unchanged. A successful retry asserts reset before
dropping the reference. A failed event copy restores pending bits and readiness
in the same boot epoch. If the epoch changes during the copy, the failed copy
leaves the new generation's bits and readiness untouched. A successful copy
returns its original snapshot across that same transition. A latched routing
fault returns EIO without draining the pending bits. Failed eventfd
lookup preserves the registration. Replacement releases the old reference
without signaling for pending bits. Unregistering releases the replacement
and leaves the pending snapshot available to `GET_EVENT`.

**Limitations.** This exercises the C error paths with controlled inputs. IRQ
quiescence, physical reset, and DMA-buf lifetime still require hardware tests.

## APE KMD control-boundary robustness

**Scope.** The guarded component integration test loads the real APE KMD while
the A9 remains in reset. It exercises the ioctl boundary, IOMMU allocation,
DMA-buf export and 32-bit IOVA exhaustion behavior.

**Oracle.** Malformed requests, nonzero reserved fields, invalid boot ranges,
allocation overflow, and mappings beyond the allocation must fail with the
documented errors. A passive allowlisted register read must succeed. ABRIDGE
and unlisted offsets must return `EPERM`. A second allocation while one is
owned must fail. The fixed console kick ioctl returns `EPIPE` while reset is asserted. Monitor Stress separately checks exported-object lifetime.
The allocation-race helper checks ten concurrent allocation rounds with a 4 MiB request, followed by a mismatched timer-rate rejection. Its test vectors park the core if the boot guard fails. The registered platform driver must
expose neither a `bind` nor an `unbind` attribute. A deliberately exhausted IOVA
aperture must fail without releasing reset or leaking ownership.

**Limitations and safety.** This is a focused KMD test, not a unit test and not
an A9 boot scenario. It loads and unloads the platform driver and requires
cached noninteractive sudo authorization. It is excluded from the default safe
component suite and must be selected explicitly with `HARDWARE=1`.

Run `make verify-case CASE=verification.kmd-control-boundary HARDWARE=1` as
described under
[Test Execution — Guarded APE KMD Validation](../../tests/README.md#guarded-ape-kmd-validation).

## Buildroot Userspace NFS policy

**Reference regression check.** The harness supplies test paths to the
reference init script and records its mount commands with stubs.

**Scope.** The isolated init-script test exercises the Buildroot
`S41ape-nfs` policy with a temporary device-tree view and a mocked mount
command.

**Oracle.** Missing policy must be treated as disabled. A supplied export must
produce the intended NFSv3 mount request. A mounted share is skipped on start
and unmounted on stop. Failed mount-table inspection must return an error
without changing mounts. Ten failed attempts must emit a warning and still let
guest init continue. The managed launcher owns host path validation.

**Limitations.** This test does not boot A9 Linux or contact an NFS server.
Transport, real file transfer, retained reboot, remount, and cleanup are
covered by the system-level Time, Entropy, and NFS design.

Run `tests/ape-nfs-init-test.sh`; additional NFS commands are listed in the
[Test Execution Guide — Hardware-free checks](../../tests/README.md#hardware-free-checks).

## Buildroot Userspace NFS-root recovery policy

**Reference regression check.** The harness supplies test paths to the
reference recovery script and checks command ordering with stubs.

**Scope.** The isolated early-init test supplies a temporary DT property,
network device, root tree, and mocked `ip`, `mount`, `switch_root`, and
recovery-init commands.

**Oracle.** Valid absolute policy must configure the private address, issue
the fixed-port NFSv3 mount, validate `/sbin/init`, and invoke `switch_root`.
Missing or nonabsolute policy must enter recovery without configuring the
network. A bootstrap directory failure must enter recovery before inspecting
or mounting pseudo-filesystems. Repeated mount failure must remain bounded
and enter recovery. A
non-executable target init must attempt to unmount the candidate root before
local init. If unmount fails, verify that local init still runs and that the
residual mount is reported as degraded recovery.
A failing pseudofs move must undo previous moves in reverse order, then unmount the candidate root and try recovery. A failing `switch_root` must surface its failure after the final handoff.

**Limitations.** This test does not execute as PID 1, move live mountpoints,
contact an NFS server, or boot the A9. Successful integration is covered by
the system-level Buildroot Recovery NFS Root design.

Run `tests/ape-nfsroot-init-test.sh`; it is included in `make check-nfs`.

## NFS Server configuration policy

**Scope.** The project-local NFS Server check validates UNFS3 export syntax using a test fixture, including a development share path containing spaces and the
private A9 client address.

**Oracle.** The pinned `unfsd` binary must accept the fixture exports file in
configuration-test mode with read/write and `no_root_squash` policy limited to
the private A9 endpoint.

**Limitations.** This test runs the UNFS3 configuration checker on a fixture. Launcher export
file generation and client access are outside its scope. Server lifetime, file transfer, retained reboot, remount, and cleanup
remain covered by the system-level Time, Entropy, and NFS design.

Run `make check-unfs3`; it is also included in `make check-nfs` and the safe
component verification report.
