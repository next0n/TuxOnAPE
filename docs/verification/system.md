<!-- SPDX-License-Identifier: BSD-3-Clause -->

# System Verification Design

System verification demonstrates behavior that emerges from collaboration
between the Host APE Service, Host APE Kernel Driver, shared transports, and
Guest Software. These
designs define the intended stimulus, observations, and pass criteria. The
[Test Execution Guide](../../tests/README.md#test-execution-guide) provides
commands, prerequisites, and disruption warnings.

The generated **Verification Results** page links each design below to
its newest locally retained execution. Results are revision- and
configuration-specific evidence; an earlier pass is not a status assertion
for a changed worktree.

Repository consistency verification uses a complete development checkout:
the pinned Guest Linux, Buildroot, and UNFS3 trees must all be present for
`make check` and `make verify-sources`. This requirement is independent of the
runtime profile exercised by a system test. Runtime evidence records separate
Buildroot and Ubuntu image manifests when those profiles have been built.

## Verification strategy

The scenarios use externally visible behavior wherever practical: retained
console output, network traffic, service state, persistent crash records, and
kernel interrupt counters. Internal counters and logs supplement those
observations but are not accepted as the only proof of an end-to-end path.

These scenarios also provide the project's integration coverage. The
important runtime boundaries span host userspace, the host kernel, shared
memory and mailboxes, reset-stage software, the guest kernel, and guest
userspace; duplicating those paths in a separate integration-test catalogue
would add labels without adding an independently useful oracle. Focused
component tests remain separate where behavior can be checked meaningfully
without booting the complete system.

Each hardware script refuses ambiguous ownership and records whether it
started the APE Service. Tests clean up only resources they own. Host suspend
and reboot are excluded because the development setup has no independent host
recovery channel.

## System test matrix

| Design | Primary stimulus | Principal observations | Execution |
|---|---|---|---|
| [Reset-stage Diagnostics](#reset-stage-diagnostics) | four focused bare-metal payloads under one KMD ownership interval | Linux entry registers, exception reporting, CPU/private-peripheral state, timer PPI delivery | [instructions](../../tests/README.md#reset-stage-diagnostics) |
| [Monitor Stress](#monitor-stress) | repeated monitor boot, stop, and ownership transitions | mailbox IRQs, console data, reset state, DMA-buf lifetime | [instructions](../../tests/README.md#monitor-stress) |
| [Linux Diagnostic Profile](#linux-diagnostic-profile) | boot the diagnostic initramfs and issue two built-in commands | prompt, exact echo reply, Linux memory information, and console cleanup | [instructions](../../tests/README.md#linux-diagnostic-profile) |
| [Outbound NAT](#outbound-nat) | guest TCP transfer to a temporary host namespace | translated source address, transferred bytes, NAT cleanup | [instructions](../../tests/README.md#outbound-nat) |
| [Network Stress](#network-stress) | host-to-guest ICMP and bidirectional TCP/UDP traffic | UDP loss/rate, successful transfers, queue recovery, cold restart | [instructions](../../tests/README.md#network-stress) |
| [Lifecycle Continuity](#lifecycle-continuity) | guest-initiated reboot with an attached console | continuous console, stable host objects, recovered SSH | [instructions](../../tests/README.md#lifecycle-continuity) |
| [Lifecycle Privilege Boundary](#lifecycle-privilege-boundary) | ordinary-user observation and authorized start, retained reboot, and stop | root-only control, accessible PTY/logs, stable retained service, cleanup | [instructions](../../tests/README.md#lifecycle-privilege-boundary) |
| [Full Service Restart](#full-service-restart) | full service restart after retained reboot, including module removal/reprobe and cold boot | replacement service, restored ownership, Linux readiness | [instructions](../../tests/README.md#full-service-restart) |
| [Time, Entropy, and NFS](#time-entropy-and-nfs) | service consumption, file transfer, and reboot | clock accuracy, entropy progress, remount, cleanup | [instructions](../../tests/README.md#time-entropy-and-nfs) |
| [Buildroot Recovery NFS Root](#buildroot-recovery-nfs-root) | recovery initramfs mounts exported Buildroot target | NFS is `/`, marker is visible, DT policy and cleanup are correct | [instructions](../../tests/README.md#buildroot-recovery-nfs-root) |
| [Ubuntu Direct NFS Root](#ubuntu-direct-nfs-root) | kernel directly mounts provisioned Ubuntu export | no initramfs, systemd and OpenSSH readiness, network policy, orderly shutdown | [instructions](../../tests/README.md#ubuntu-direct-nfs-root) |
| [Crash Reporting](#crash-reporting) | development-only A9 oops and panic triggers | stable records, logs, continued or terminated service | [instructions](../../tests/README.md#crash-reporting) |
| [Live Fault Injection](#live-fault-injection) | resets, `apectl` death, and an A9 interrupt-disabled hang | bounded recovery, resource cleanup, subsequent cold boot | [instructions](../../tests/README.md#live-fault-injection) |
| [Clock Qualification](#clock-qualification) | default or requested clock policy and one Linux boot | exact KMD readback, timer relationship, Linux login | [instructions](../../tests/README.md#clock-qualification) |
| [Runtime Observability](#runtime-observability) | console and network traffic followed by retained reboot | activity advances, effective clocks are nonzero, generation totals persist, cleanup removes snapshot | [instructions](../../tests/README.md#runtime-observability) |

## System test designs

### Reset-stage diagnostics

**Purpose.** Verify the architectural assumptions needed between A9 reset
release and Linux entry without depending on a working guest kernel or
userspace.

**Setup and stimulus.** Load the APE KMD once, then use `apectl boot-linux`
to boot four payloads through the normal Boot Monitor handoff. The payloads
check Linux-entry registers, undefined-instruction reporting, CPU and private
peripheral state, and private-timer PPI 29 delivery. Collect each result before starting the next payload. Each invocation
acquires a fresh allocation while the APE KMD remains loaded. See
[Reset and Linux Handoff](../architecture/a9-boot-monitor.md#reset-and-linux-handoff)
for the monitor contract.

**Observations and pass criteria.** The handoff payload must observe the
expected `r0`, `r1`, and DTB register values. The deliberate fault must reach
the monitor's undefined-instruction exception record at its known address.
The CPU probe must identify the Cortex-A9 and private-peripheral base and show
advancing PMU and private-timer counters. The timer payload must arm PPI 29
and enter the monitor IRQ vector instead of its bounded no-interrupt path.

| Payload | Required result |
|---|---|
| [Linux handoff](../../diagnostic/README.md#handoff-test) | Entry `r0 = 0`, `r1 = 0xffffffff`, `r2 = 0x88000000` (loaded DTB). The payload checks these values and emits `Linux handoff passed`; `Linux handoff FAILED` must be absent. It then idles until host SIGTERM, which must produce exit status 0. |
| [CPU state](../../diagnostic/README.md#cpu-probe) | `MIDR = 0x414fc091`, `CBAR = 0x00c00000`, and nonzero hexadecimal PMU and TWD deltas. Wait for the final `AGICC1 IIDR= 0x` marker before checking the complete dump, then stop with SIGTERM and require exit status 0. These identity values qualify the tested board, not every possible Cortex-A9 revision. |
| [Private timer](../../diagnostic/README.md#timer-irq-test) | `Private timer PPI 29 armed` appears, followed by monitor exception 6 (IRQ) and `apectl` exit status 1. `No IRQ vector observed` must be absent. |
| [Undefined instruction](../../diagnostic/README.md#fault-test) | Monitor exception 1 at `pc=82000028`, followed by `apectl` exit status 1. An unrelated nonzero exit or signal termination does not pass. |

Both exception probes require equal, aligned PC and LR and the corresponding
handler's pre-frame SP. The undefined vector must report saved CPSR low byte
`0xd3` (ARM SVC, IRQ and FIQ masked). The IRQ vector must report `0x53`
(ARM SVC, IRQ enabled, FIQ masked), and its resume address must lie inside the
timer probe image. These criteria apply to any monitor implementation.
For the reference monitor the stack expectations are `0x8000e000` (undefined)
and `0x8000e800` (IRQ). A replacement monitor supplies the values for its own
stack layout through the test execution inputs.

Each console-marker or exception-exit wait permits 100 attempts with a
50 ms pause; host-requested termination permits 150 attempts with a 100 ms
pause. These are retry bounds, not scheduling guarantees. The four payloads
run sequentially under one module load, using 256 MiB RAM by default
(`APE_TEST_RAM_SIZE` overrides it), the tracked monitor and DTB, and the
payload image at `0x82000000`.

**Limitations and safety.** This is guarded A9 hardware verification, not a
simulation or a complete Linux boot. It directly owns the KMD, resets the A9
between payloads, and loads/unloads the module once; no service may be active.

Run it as described in the
[Test Execution Guide — Reset-stage Diagnostics](../../tests/README.md#reset-stage-diagnostics).

### Runtime observability

**Purpose.** Verify that an ordinary host user can distinguish lifecycle,
notification, transport and clock activity without accessing the APE KMD.

**Setup and stimulus.** Start Buildroot on the private link, wait for the
public metrics record, exchange ICMP traffic, and perform one retained reboot.
Read only the mode-0644 record used by `ape-linux status`.

**Observations and pass criteria.** Boot, mailbox, console and network counters
must advance; effective A9 clock data must be nonzero; retained reboot must
advance boot, reset and generation values without replacing the service; and
final stop must remove the runtime snapshot.

The implemented minima are `boots >= 1`, `mailbox_events >= 1`,
`console_rx_bytes >= 1`, and `clock_a9_hz >= 1` before traffic; then
`net_rx_packets >= 1` and `net_tx_packets >= 1` after three ICMP probes.
After retained reboot require `boots >= 2`, `resets >= 1`, and
`generation >= 2`. Each metric wait makes at most 200 attempts with a
0.1-second pause. This is a polling bound, not a guaranteed host scheduling
deadline.

**Limitations and safety.** Counters are diagnostic observations, not stable
performance guarantees. The case performs one A9 reboot but no module reprobe.

Run it as described in the
[Test Execution Guide — Runtime Observability](../../tests/README.md#runtime-observability).

### Monitor stress

**Purpose.** Verify the minimum host-to-monitor lifecycle and the shared
ownership rules on which every Linux boot depends.

The loopback phase uses `run-test` from
[Direct APE Diagnostics](../architecture/ape-service.md#direct-ape-diagnostics).
Interactive `console` and `pty` behavior is outside this scenario's scope.

**Setup and stimulus.** Repeatedly allocate A9 RAM, load and boot the monitor,
exercise eventfd and poll delivery, wrap the complete console ring, stop the
A9, and release the owner. A final phase retains a DMA-buf VMA after `apectl`
close and attempts reopen and module removal around that retained reference.

**Observations and pass criteria.** Monitor readiness and console patterns
must be complete; notification must increment the real mailbox IRQ path; an
injected `GET_EVENT` copy failure must remain retryable. Explicit STOP in the boot cycles must assert reset. The final lifetime phase closes an allocated owner with the A9 in reset; its retained VMA must remain valid and pin the module. That phase checks reopening while the VMA remains live and unloading after the final release.

The script defaults to ten cycles (its optional positional argument selects
another positive count). Its selected monitor exchanges must produce exactly
nine mailbox interrupts in **each** cycle and `9 × cycles` overall. The
sequence is:

1. Allocate and map 4 MiB by default (`APE_TEST_RAM_SIZE` overrides it),
   load the monitor at `0x80000000`, register eventfd, and boot. Require the
   result word at allocation offset `0x0f00` to become `0x41504521` within
   2000 attempts with a 1 ms pause.
2. Require `MONITOR_READY` and `CONSOLE_RX` events and the exact banner
   `APE monitor ready\r\n`. Deliberately make `GET_EVENT` fail with `EFAULT`,
   then retry and require the pending event to survive.
3. Perform eight 1024-byte loopbacks, filling a complete console ring per
   round. Byte `i` of zero-based round `r` is `(r * 31 + i) & 0xff`.
   Issue the fixed console hint with `APE_LINUX_IOC_KICK_TX`, require a
   console-RX event, and compare every returned byte.
   Each event wait uses a 2000 ms poll timeout.
4. Stop and release the allocation. The banner contributes one mailbox IRQ
   and each loopback contributes one: nine total. Eventfd counts need not
   equal IRQ counts because the failed-copy retry may signal again.

The separate exported-object lifetime test then closes the owner and requires
a reopened device to report `RESET`. A retained DMA-buf VMA must preserve its
first/last-word markers (`0x4c494645`, `0x5354414c`) and reject module removal
with `EBUSY` or `EWOULDBLOCK`; releasing the final VMA must permit removal.
The IRQ count is specific to this payload and procedure, not a general
one-interrupt-per-byte transport guarantee.

**Limitations and safety.** This scenario validates the reset-stage monitor,
not Linux transports. It repeatedly changes module and A9 reset state and
must not run concurrently with another guarded APE test.

Run it as described in the
[Test Execution Guide — Monitor Stress](../../tests/README.md#monitor-stress).

### Linux diagnostic profile

**Purpose.** Check that the Linux diagnostic initramfs reaches userspace and
accepts commands through the retained guest console.

**Setup and stimulus.** Start with the service stopped and both APE drivers
unloaded. From an ordinary host account with cached sudo authorization,
run `ape-linux start diagnostic` using the profile's default settings. Open
`/run/tuxonape/ape-console` as the invoking user and wait for `ape#`. Send `echo TEXT`
with a unique marker, then send `meminfo`.

**Pass criteria.** Observe the prompt, the exact marker as a reply line, and
a `MemTotal` line with a positive value in kB. Allow 30 seconds per console
observation. Close the terminal endpoint, stop the service, and confirm that
the console path is gone, including any dangling symlink. If a console check
fails after startup, still request host stop.

**Scope.** This boots and stops the A9 using the diagnostic initramfs without
Buildroot or Ubuntu. Interactive escape in the direct monitor terminal and
direct PTY reconnection are separate manual checks.

Run it as described in the
[Test Execution Guide — Linux Diagnostic Profile](../../tests/README.md#linux-diagnostic-profile).

### Outbound NAT

**Purpose.** Verify outbound IPv4 translation and cleanup of service-owned
firewall rules.

**Setup and stimulus.** As the ordinary host user with cached sudo, create
a temporary network namespace and veth pair using `198.18.254.0/30`. Start
Buildroot with the host veth selected as its uplink. After guest SSH and
the namespace's one-shot iperf3 listener become ready, run a one-second TCP
transfer from the guest. The namespace has only the directly connected
route. This case has no Internet or DNS dependency.

**Pass criteria.** Status must report a committed startup, the test TAP,
and active NAT via the test uplink. The service masquerade rule must target
that uplink.
The listener must receive TCP payload and report the
host-side veth address as the peer. After stopping the service, firewall
rules scoped to the test interfaces must match the baseline, including the
unrelated sentinel rule. IPv4 forwarding must equal its pre-start value.
The case checks that its sentinel marker is unused before claiming the rule.
On exit it removes the owned sentinel, veth pair and namespace. Each
successful inspection distinguishes a present resource from a confirmed
absence. An inspection or removal failure is reported and fails an
otherwise passing run. The hardware-free
[`check_outbound_nat_cleanup.py`](../../tests/check_outbound_nat_cleanup.py)
injects these failures and checks that cleanup continues and preserves the
primary case status.

Run it as described in the
[Test Execution Guide — Outbound NAT](../../tests/README.md#outbound-nat).

### Network stress

**Purpose.** Verify the complete shared-memory Ethernet path and its recovery
under sustained traffic.

**Setup and stimulus.** From the ordinary host account with cached sudo
authorization, boot the Buildroot guest without NAT, issue host-to-guest ICMP
and bidirectional TCP/UDP traffic, drive configurable UDP rates, and perform a
cold APE Service restart. Only lifecycle operations through `ape-linux` elevate.
After starting the guest's `iperf3 -s -D`, confirm a TCP listener on port
5201 before sending traffic: inspect `/proc/net/tcp` and `/proc/net/tcp6` for
local port `1451` (hexadecimal) in state `0A` (`LISTEN`). Allow 50 checks
with a 0.1-second pause. Daemon-process creation alone is not readiness.

**Observations and pass criteria.** The private link and SSH must become
ready; TCP transfers must complete within the command deadlines; UDP loss and achieved rates must remain
within the thresholds below; host-to-guest ICMP and bidirectional TCP must
recover after the pair of high-rate UDP transfers; and the traffic sequence
must work again after restart. Ring-index and byte-preservation behavior is
covered directly by the APE Service network component test rather than
inferred from inaccessible live shared state.

| Setting or oracle | Default or required outcome |
|---|---|
| Cycles | Two; optional positional `ITERATIONS` changes the count. Cycles after the first use a cold service restart. |
| Transfer duration | `APE_NETWORK_TEST_SECONDS=3`; principal iperf3 runs also use `-O 1`. |
| Host-to-guest UDP | `APE_UDP_TEST_RATE=100M`; observed rate at least `APE_UDP_TEST_MIN_MBPS=90` Mbit/s. |
| Guest-to-host UDP | `APE_REVERSE_UDP_TEST_RATE=5M`; observed rate at least `APE_REVERSE_UDP_TEST_MIN_MBPS=4.5` Mbit/s. |
| UDP loss | At most 0.1 percent in each direction; 1200-byte datagrams. This loss limit is fixed in the script. |
| ICMP | The 100-probe phase and ten-probe recovery phase must return success from `ping`; `APE_PING_INTERVAL=0.2` seconds, `-W 1`. No latency or zero-loss threshold is asserted. |
| TCP | Both directions must return success from iperf3, including the one-second recovery runs. No minimum TCP throughput or independent application-payload hash is checked. |

UDP thresholds apply to iperf3's JSON `end.sum` object, falling back to
`end.sum_received`, as selected by the script. They are test-run acceptance
settings, not general architectural performance guarantees. Record environment
overrides with the invocation when comparing results.

**Shared-memory coverage.** Bidirectional traffic and recovery exercise live
Ethernet slot publication, consumption, and queue progress. The test
observes packets at the transport endpoints. It does not inspect individual
indices, descriptor updates, or barriers.

**Limitations and safety.** Results include host and guest scheduling effects
and do not isolate raw transport throughput. The scenario requires `ssh`,
`iperf3`, Python 3, and the configured Buildroot image.

Run it as described in the
[Test Execution Guide — Network Stress](../../tests/README.md#network-stress).

### Runtime fairness under simultaneous TCP traffic

Run `make verify-case CASE=verification.runtime-fairness HARDWARE=1` for a
current-revision pass. It requires successful traffic in both directions,
console replies under load, orderly shutdown while both clients are active,
and the final poweroff line in the raw log. Throughput and latency are recorded.

The automated case aligns each console probe and the final pre-stop window
with nonzero iperf interval samples at both host endpoints. For host-to-guest
traffic the samples measure the host sender. With `-R` they measure the host
receiver. The comparison allows for the one-second resolution of the iperf
start timestamp. Each completed trial also requires positive receiver
throughput in both directions. The shutdown phase requires usable interval
JSON even when a client terminates early. The case retains ownership of its
service and child processes through cleanup after a partial launch, timeout
or cancellation. It preserves partial iperf output, available service and
console logs, and incremental probe and stop observations in the run's
diagnostics directory. An evidence-copy error leaves the original case
outcome intact.

A focused Jetson Nano comparison on 2026-12-06 tested the runtime drain
change in `cde69c6` against its parent `ae721f7`. Both runs used the same
host kernel (L4T R32.7.1, Linux 4.9.253), APE kernel module, guest kernel,
DTB, and Buildroot initramfs. The guest ran with 256 MiB RAM and the private
TAP link without NAT. The baseline worker was built separately.

For each revision, run two guest iperf3 servers on ports 5201 and 5202.
Start both host clients concurrently, one in the normal direction and one
with `-R`. Repeat for three trials with `-t 10 -O 1` and record receiver
throughput. During each trial, send five shell commands over the guest
console and time the matching output lines. Start a fourth transfer pair
with `-t 30`, send one more console command, and request `ape-linux stop`
while both clients are still active. Check for completed guest poweroff in
the service log and check that forced reset was not needed.

| Worker revision | Host → guest TCP (Mbit/s) | Guest → host TCP (Mbit/s) | Console median / max (ms) | Stop elapsed (s) |
|---|---|---|---|---|
| `ae721f7` | 220.37, 219.47, 217.06 | 64.59, 62.39, 63.44 | 9.4 / 17.1 | 3.490 |
| `cde69c6` | 214.51, 218.42, 221.26 | 68.42, 67.00, 65.01 | 12.85 / 27.0 | 3.586 |

All 16 console probes per revision completed. Both runs reported orderly
guest poweroff while the traffic clients were active. The current median
host-to-guest rate was about 0.5% below baseline and the reverse rate was
about 5.6% above baseline. Console response times increased in this sample
and remained under 30 ms. These measurements describe the tested
configuration and workloads.

### Lifecycle continuity

**Purpose.** Verify that guest reboot uses the retained-session path, console
clients can reconnect, and guest poweroff performs complete service teardown.

**Setup and stimulus.** From the ordinary host account with cached sudo
authorization, keep a console descriptor open, record the `ape-linux` and
`apectl` PIDs plus PTY and TAP identity, and repeatedly invoke `reboot` inside the A9
guest. After each generation, detach and reopen the PTY and exchange a marker.
Finally invoke guest `poweroff`. Only lifecycle operations through `ape-linux`
elevate.

The script defaults to three retained reboots; its optional positive
positional argument selects the repetition count. This is cooperative
lifecycle coverage, not a long-duration endurance qualification.

**Observations and pass criteria.** In round N the retained console must
contain at least N occurrences each of `reboot: Restarting system`,
`APE monitor ready`, and `Booting Linux on physical CPU`. Ping and an SSH
`true` command must succeed within 30 attempts. Service and worker PIDs,
PTY target and identity, and TAP interface index must stay unchanged.
Both the service log and guest `dmesg` must report generation N+1.
Write `APE PTY reconnect generation N+1` to guest `/dev/hvc0` and require
that the reopened console receives it.
Guest poweroff must publish orderly completion, terminate the service, remove
the control FIFO, PTY link and TAP, and unload the service-owned APE KMD.

**Shared-memory coverage.** The generation checks and post-reboot HVC marker
exercise lifecycle publication and console progress after reinitialization.
The observed teardown also exercises guest poweroff publication. The test
does not inspect command and acknowledgement field ordering directly.

**Limitations and safety.** This proves cooperative reboot, reconnect, and
poweroff behavior. Forced hangs and `apectl` loss are covered by Live Fault
Injection.

Run it as described in the
[Test Execution Guide — Lifecycle Continuity](../../tests/README.md#lifecycle-continuity).

### Lifecycle privilege boundary

**Purpose.** Verify that lifecycle mutation remains root-authorized while the
ordinary host user can observe and interact with the running guest.

**Setup and stimulus.** From a non-root account with cached sudo authorization,
start the Buildroot guest through `ape-linux` and wait for its login
prompt. Inspect the control FIFO, logs, PTY, status, and log commands; attempt
the internal reboot and stop entry points without elevation; then invoke public
`reboot` and `stop` commands. Each boot must reach the login prompt before the
next lifecycle transition is requested. Hardware-free `ape-linux` tests verify
the wording and dispatch of `start`, `reboot`, `restart`, and `stop` without
performing those operations.

**Observations and pass criteria.** Each exercised public lifecycle command
must explain why it requests sudo. The control FIFO must remain `root:root`
mode `0600`, while the invoking user can read logs, access the PTY, and run
status/log commands without invoking sudo. Direct unprivileged lifecycle
entry points must fail without stopping the service. Public reboot must
preserve `ape-linux` and `apectl` PIDs while advancing the generation; stop
must remove the FIFO, TAP, and service-owned APE KMD.

**Limitations and safety.** This checks the privilege boundary exposed by
`ape-linux`, not a future installed systemd or polkit policy. It must run as
the ordinary host account, never by applying sudo to the complete test script.
The checkout and build outputs are trusted inputs to authorized root commands.
This test does not establish protection against someone who can modify those
inputs; it tests lifecycle authorization and unprivileged observation access.

Run it as described in the
[Test Execution Guide — Lifecycle Privilege Boundary](../../tests/README.md#lifecycle-privilege-boundary).

### Full service restart

**Purpose.** Verify the explicit cold-restart path separately from ordinary
privilege-boundary and retained-reboot coverage.

**Setup and stimulus.** Run the lifecycle privilege scenario with its
`--restart` extension. After a successful retained reboot, request a full APE
Service restart, which stops `apectl`, unloads and reprobes the APE KMD,
recreates host resources, and cold-boots Linux.

**Observations and pass criteria.** The replacement service must have a new
PID, recreate a root-only control FIFO, retain unprivileged observation
access, and reach the guest login prompt before final cleanup.

**Limitations and safety.** This case deliberately cycles host clock, reset,
EMC, and driver ownership. It is included in the explicitly authorized
`make verify-system HARDWARE=1` suite and should run only where an unexpected
host failure is recoverable.

Run it as described in the
[Test Execution Guide — Full Service Restart](../../tests/README.md#full-service-restart).

### Time, entropy, and NFS

**Purpose.** Verify host-provided time and entropy together with the optional
development NFS service across a retained guest reboot.

**Setup and stimulus.** Start a temporary project-local export, boot the
Buildroot guest, consume wall clock and entropy, transfer files in both
directions, reboot the guest in place, and stop the service.

**Observations and pass criteria.** Before and after reboot, compare the
guest's `date +%s` with the immediately preceding host sample: the signed
difference must lie in the inclusive range -5 to +5 seconds. This comparison
includes SSH command latency; it does not measure oscillator drift or apply
round-trip compensation. Before reboot, `/sys/class/rtc/rtc0` and `/dev/hwrng`
must exist, `entropy_avail` must be positive, and sixteen 1024-byte HWRNG reads
must produce exactly 16384 bytes. This proves progress, not entropy quality.

The guest must read the exact host marker `tuxonape-nfs-test` from the share,
copy `/etc/os-release` back to a nonempty host file, and read the marker again
after reboot. The case does not compare a hash of the copied file. The
service and `apectl` PIDs must remain unchanged and the console kernel-boot
count must increase. After requesting reboot, wait for the same worker to
publish a different running generation before checking SSH or the share. Final stop must remove the owned KMD, TAP, export file,
and UNFS3 process.

**Shared-memory coverage.** The time bound and exact HWRNG byte count exercise
the host-to-guest snapshot and the entropy producer/consumer path. They do
not deliberately interrupt the RTC read between sequence samples or inspect
individual entropy indices.

**Limitations and safety.** The scenario verifies the project-local NFSv3
development path, not general NFS interoperability or hostile-client
isolation.

Run it as described in the
[Test Execution Guide — Time, Entropy, and NFS](../../tests/README.md#time-entropy-and-nfs).

### Buildroot recovery NFS root

**Purpose.** Verify that the recovery initramfs can configure the private APE
link and hand control to a host-exported Buildroot root filesystem.

**Setup and stimulus.** Append the tracked early-init policy to a copy of the
default Buildroot CPIO, copy the Buildroot target tree to a temporary export,
and place a unique marker in the copy. Start with `--nfs-root` and wait for
SSH. Restore the previous restart policy after confirming stop, then remove the
temporary export. Preserve the export if stop or policy restoration fails.

**Observations and pass criteria.** `/proc/mounts` must identify `/` as NFS,
the marker and `tuxonape,nfs-root` DT policy must be visible, the console must
record the handoff, and final stop must remove the KMD and TAP resources.
Allow 150 SSH checks for the NFS mount with a 5-second connection timeout
and 0.1-second pauses between failures. Host status must show the development
share disabled and the selected host tree exported as `/`.

**Limitations and safety.** This proves one successful Buildroot handoff. The
hardware-free recovery-policy test covers missing and invalid policy; a live
unavailable-server fallback is outside this case. It cold-starts and stops one
A9 service but does not rapidly reprobe it.

Run it as described in the
[Test Execution Guide — Buildroot Recovery NFS Root](../../tests/README.md#buildroot-recovery-nfs-root).

### Ubuntu direct NFS root

This test boots the named Ubuntu profile from `build/ubuntu-rootfs`.
A nondefault `UBUNTU_ROOTFS_OUT` is rejected before starting a guest.

**Purpose.** Verify the complete multi-user NFS-root path using a pinned
Ubuntu Base `armhf` filesystem, repeatable package provisioning, and systemd
as PID 1.

**Setup and stimulus.** Validate root ownership, provisioned policy, and the
Buildroot-independent `make ubuntu` dependency graph. The scenario first runs
[`ape-ubuntu-rootfs-test.sh`](../../tests/ape-ubuntu-rootfs-test.sh) to check the
prepared tree and its provisioning metadata. Export the Ubuntu tree
through the root-owned private-link NFS Server, wait for Host TAP and server
readiness, boot the kernel without an initramfs, and wait for OpenSSH through
the APE network. Request one retained A9 reboot before the final stop.

**Observations and pass criteria.** Status must report committed startup,
Ubuntu as the saved profile, and the prepared tree as the live NFS root.
SSH must identify Ubuntu, PID 1 must be
systemd, `/` must be NFS, `root=/dev/nfs` must be present, no initrd DT range
may exist, and the recovery `switch_root` path must not run. Udev/networkd must
apply the private-link default route and DNS policy, and an `hvc0` login prompt
must appear. The retained reboot must keep the `ape-linux` and `apectl`
processes, PTY, TAP, and exported root in place, advance the shared generation,
emit a second kernel boot on the console, restore SSH into systemd userspace, and retain the temporary file verified through both the host and guest views of the export. A host-requested stop must be acknowledged as an orderly guest
poweroff while the exported root remains available; it must not reach the
forced-reset timeout, and final cleanup must remove KMD and TAP resources.

**Limitations and safety.** This is a development image with empty-password
root login and `no_root_squash`; it is safe only on the private APE link. The
test performs one cold start, one retained reboot, and one stop. Final cleanup
unloads its service-owned KMD; no intermediate removal/reprobe is requested.

Run it as described in the
[Test Execution Guide — Ubuntu Direct NFS Root](../../tests/README.md#ubuntu-direct-nfs-root).

### Crash reporting

**Purpose.** Verify that A9 Linux failures produce stable host-visible records
and that recoverable and terminal failures lead to different lifecycle
outcomes.

**Setup and stimulus.** Invoke the development-only guest-kernel oops trigger,
then the panic trigger, while observing the APE Service and persistent crash
log.

**Observations and pass criteria.** Both records must carry the expected ARM
register provenance and stable sequence data. The oops must be logged without
ending the service. The panic must be persisted before `apectl` reports its
guest-crash status, after which normal cleanup must leave the A9 in reset.

Boot Buildroot with `panic_on_oops = 0`; refuse the test otherwise. Write
`oops`, then `panic`, to
`/sys/bus/platform/devices/80005000.crash/trigger` through SSH. Each triggering
SSH command has a five-second timeout; its exit status is not the oracle
because the writing task may die or the guest may stop. Synchronize guest
and host files before each trigger.

Record the initial inode and byte length of `/var/log/tuxonape/ape-crash.log`. If it
rotates, read the saved inode from `.1` before the active log. Only newly appended,
complete `=== APE Linux crash ... ===` / `=== end APE Linux crash ===`
records count. Require exactly one oops, then exactly that oops followed by
one panic. Check the following fields within each individual record, never
by combining matches from different reports:

| Field or behavior | Oops | Subsequent panic |
|---|---|---|
| Type, generation | `oops`, generation 1 | `panic`, generation 1 |
| Sequence | Positive and even | Positive, even, and greater than the oops sequence |
| Identity | CPU 0 and positive PID | CPU 0 and positive PID |
| Description | `Oops - undefined instruction` | `APE crash-reporting self-test` |
| Registers | All `r0`–`r17`, nonzero `r15` (PC), valid-register flag bit 0 set | No register values; valid-register flag bit 0 clear |
| Provenance | Flag bit 4 clear; source `unconsumed die context` | Flag bit 4 clear; no register source |
| Service outcome | SSH works again with unchanged service and `apectl` PIDs; host `crash_events` increases | Service exits; `last-status` lines 2 and 3 are `70` and `guest-crash` |

The host [crash notification counter](../architecture/ape-kmd.md#interface-kmd-crash-notification-count)
and the persisted report are independent observations.
The panic's kernel-log section must also contain
`Kernel panic - not syncing: APE crash-reporting self-test`.
Oops-report and crash-event waits each allow 100 checks with 50 ms pauses;
panic service-exit detection allows 200 checks with 50 ms pauses. Readiness
allows 100 ping/SSH attempts with 100 ms pauses; each ping has a one-second
reply timeout and SSH a five-second connect timeout. These attempt counts
include command overhead, so are not exact wall-clock deadlines. Final
cleanup must remove the service-owned KMD, TAP, and console link.

**Shared-memory coverage.** The stable even sequences, report fields, and
register checks exercise guest crash publication and host snapshot consumption
for both an oops and the subsequent panic. They do not force the host to read
while the guest is writing or isolate the effect of an individual barrier.

**Limitations and safety.** The triggers intentionally fault only the A9.
This hardware scenario uses a writable log. The Host APE Service component
test separately exercises the stderr fallback when the configured log cannot
be written. The log must not be externally truncated or rotated
during the scenario; shrinkage is reported as a test failure. Even sequence
values and complete logs are observable snapshot checks, not exhaustive proof
of every concurrent publication interleaving.

Run it as described in the
[Test Execution Guide — Crash Reporting](../../tests/README.md#crash-reporting).

### Live fault injection

**Purpose.** Verify bounded recovery and ownership cleanup when faults occur
during active Linux service.

**Setup and stimulus.** Attempt module removal while active, perform a retained
A9 reboot during simultaneous host-to-guest TCP and guest-to-host ICMP
traffic, kill `apectl`, cold-boot afterward, and invoke the A9 test
trigger that disables interrupts and spins the only core.

**Observations and pass criteria.** Unsafe module removal must be rejected;
bidirectional TCP and host-to-guest UDP must work after reboot; `apectl` death must assert reset and clean
owned resources; a later cold boot must succeed; and the hung guest must be
forced into reset after the orderly-shutdown timeout.

The required sequence and recovery oracles are:

1. Start Buildroot and require ping plus SSH readiness. An active
   `rmmod ape_linux_host` must fail, and the guest must remain reachable.
2. Start a 20-second, two-stream host-to-guest TCP transfer and a guest
   100-probe ping toward `192.168.77.1` at 10 ms intervals. Require the host
   traffic process to still be running before requesting `ape-linux reboot`.
   Traffic interrupted by reset may fail; after SSH returns, fresh forward
   and reverse two-second TCP runs and a three-second 100 Mbit/s UDP run
   (`-l 1200`, each with `-O 1`) must succeed within ten seconds per command.
   This recovery check asserts command success, not the Network Stress UDP
   loss/rate thresholds.
3. Start TCP activity again, send SIGKILL to the recorded `apectl` PID,
   require service exit, and require owned resources to disappear. A cold
   boot must subsequently regain SSH and complete ten host-to-guest pings.
4. Write `hang` to the same guest crash-test trigger used above. The trigger
   disables guest interrupts and spins; the three-second trigger-command
   timeout is expected, and a subsequent SSH command must fail.
5. Run host `stop` with a 20-second command timeout. It must not complete
   before nine elapsed seconds (one-second sampling tolerance around the
   ten-second orderly wait), must log `APE poweroff timed out; forcing reset`,
   and must not log orderly guest poweroff. Require complete resource cleanup.
6. Cold-boot once more, regain SSH, complete ten pings, and stop normally.

For both owner death and hang recovery, cleanup means no loaded
`ape_linux_host`, TAP, console symlink, control FIFO, or metrics file. Service
exit permits 200 checks at 50 ms pauses; resource removal permits 100 checks
at 50 ms pauses. Guest readiness permits 100 ping/SSH attempts at 100 ms
pauses, with one-second ping and five-second SSH connect timeouts. These
retry bounds include command overhead rather than defining exact elapsed
deadlines. Fresh successful boot proves usable reset/recovery externally;
this scenario does not independently inspect the reset register.

**Limitations and safety.** This is deliberately disruptive to the guest. It
does not reboot, suspend, or intentionally fault the Cortex-A57 host.
The hang case exercises successful forced reset after guest nonresponse.
It does not inject a reset assertion or deassertion error, or verify the next
privileged open's recovery path when reset could not be confirmed.

Run it as described in the
[Test Execution Guide — Live Fault Injection](../../tests/README.md#live-fault-injection).

### Clock qualification

**Purpose.** Verify that the default or explicitly requested boot-time clock
policy is programmed exactly and can boot Linux on the tested NVIDIA Jetson
Nano.

**Setup and stimulus.** From the ordinary host account with cached sudo
authorization, start one Buildroot guest with the selected A9 rate and the
normal 408 MHz APE rate. Wait for the Linux login prompt and capture the clock
snapshot that `apectl` obtained directly from the APE KMD before loading
the guest. The standard verification uses the default `max` A9 policy; an
explicit numeric A9 rate may be supplied for a focused development run. Only
lifecycle operations and root-owned state restoration performed through
`ape-linux` elevate.

**Observations and pass criteria.** A9 bus, ADSP, and NEON rates must match the
resolved request; APE must read back at 408 MHz; the timer must run at half the
A9 rate; Linux must reach its login prompt; and service stop must unload the
APE KMD cleanly. On the recorded Jetson Nano baseline, the default `max`
policy resolves to 844.8 MHz with a 422.4 MHz timer.

**Limitations and safety.** This is a boot-contract regression, not a
long-duration thermal, performance, or stability qualification. The 844.8 MHz
expectation is specific to the recorded Jetson Nano baseline and can be
overridden when qualifying another compatible board.

The login wait uses at most 150 attempts with a 0.1-second pause and fails
early if the service exits. `APE_EXPECTED_A9_RATE` selects the expected
readback for the `max` request (default 844800000 Hz);
`APE_EXPECTED_APE_RATE` selects the APE readback expectation (default
408000000 Hz). An explicit numeric A9 request is its own exact expectation;
the timer expectation is integer A9 Hz divided by two. These settings change
the test oracle, not the driver's supported-rate policy.

Run it as described in the
[Test Execution Guide — Clock Qualification](../../tests/README.md#clock-qualification).
The wider exploratory rate sweep remains in pre-v0.1 Git history and is not
part of the release qualification evidence.
