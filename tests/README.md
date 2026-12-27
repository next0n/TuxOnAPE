<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Test Execution Guide

## Update verification reports

To generate one report for **all automated verification cases**, run the
following on the Jetson from the repository root as the ordinary host user.
First install both guest profiles' prerequisites and complete the
[hardware preflight](#run-all-hardware-tests).

```sh
make -j2 verify-all HARDWARE=1
```

This prepares the union of case build inputs and runs the component, system,
and explicit KMD hardware cases in one invocation. Hardware cases deliberately
exercise guest crashes, hangs, resets, and module restarts. Manual checks
remain manual. The command prints its timestamped report path and updates
`build/test-results/latest.json` and `latest.html`. Use the timestamped
report for evidence from one revision. The rolling index may also contain
earlier runs. See the [individual targets](#traceable-result-reports) for
smaller runs.

To show the updated results in the project HTML documentation, install the
[Documentation Build Dependencies](../docs/README.md#dependencies-and-build),
then run:

```sh
make docs
```

Open `build/docs/html/index.html` and select **Verification → Verification Results**.
`make docs` and `make verification-results` only regenerate views of existing
evidence; neither executes tests. `make check` runs development checks but
does not update verification reports. To refresh only the hardware-free
results, run `make -j2 verify` and then `make docs`.

This page is the operational runbook for repository and hardware tests. The
rationale, stimulus, observations, pass criteria, and limitations of the A9
scenarios are documented in the
[System Verification Design](../docs/verification/system.md#system-verification-design).
Focused hardware-free tests are described in
[Component Verification Design](../docs/verification/components.md#component-verification-design).

Never run two guarded APE tests concurrently. Hardware scripts refuse
ambiguous APE Service, module, or `nvadsp` ownership and synchronize files
before disruptive phases. Scripts that start the APE Service remember whether
they own it and clean it up through traps; they do not take ownership of an
unrelated running service or module.

Host reboot and suspend are intentionally excluded because this development
setup has no independent way to regain or wake the host.

## Run all hardware tests

First install the host packages and matching kernel headers described in
[Getting Started](../docs/guides/getting-started.md#getting-started). Run from
the repository root as the ordinary host user. Install the prerequisites for
both Buildroot and Ubuntu, then install the host traffic generator used by
the network cases:

```sh
sudo apt-get install iperf3
```

Stop any running APE Service with
`./scripts/ape-linux stop`. The runner requires both `nvadsp` and
`ape_linux_host` to be unloaded, even if idle. Check with
`lsmod | awk '$1 == "nvadsp" || $1 == "ape_linux_host"'`. If either appears,
stop the software using it and release the driver before continuing.

```sh
make -j2 verify-hardware HARDWARE=1
```

This single command selects **all hardware cases**, including the normally
explicit APE KMD control-boundary case. It fetches missing pinned inputs and
builds host tools/module, monitor, diagnostics, the Buildroot configuration,
and the direct-NFS Ubuntu configuration as required by the selected cases.
Existing source checkouts and build outputs are reused. A first run needs
network access and substantial build time; installed host packages and the
matching host-kernel build tree are not installed automatically.

Run the command from a terminal as your ordinary host user. Before preparing
the build inputs, the runner requests sudo authorization if needed. It
refreshes that authorization once a minute during the build and tests without
prompting again. Tests run sequentially under an exclusive hardware lock.
If authorization cannot be refreshed, the runner starts no further cases.
Preparation honors the Make job limit. Guest crashes, hangs, resets, and
service/module restarts are intentional parts of the suite. Host reboot and
suspend are not tests.

The command prints a timestamped report path and exits nonzero if any case
fails. Preparation errors stop before tests begin. Case failures are recorded
and the runner proceeds to subsequent cases; ownership guards reject leftover
ambiguous resources. An interrupt or termination signal during a case is
forwarded to the active case leader. The runner keeps the hardware lock
while the leader and its process group get up to 45 seconds to exit. If
group members remain or their exit cannot be confirmed, it attempts SIGKILL
for the group, checks again for up to five seconds and records the outcome.
An unreadable, malformed or incomplete process inventory does not establish
group exit. It marks the case interrupted and
skips the remaining cases. Each case must stop its detached services and
release its privileged hardware and networking resources. If cleanup was
incomplete, check ownership before reusing the board.
After the first signal, repeated cancellation signals are deferred through
cleanup and diagnostics collection. Once the selected outcomes are final,
report and latest-index publication run to completion. Signals during that
phase leave the recorded outcomes and exit status unchanged.
The runner escapes undecodable subprocess bytes. A failure to read or present
case output still runs the active case's cleanup path.

Cases arrange cleanup before an acquisition that can partly succeed. They
follow the [system ownership and failure model](../docs/architecture/system.md#failure-model)
when a case cannot confirm release.
Cleanup failures are reported without replacing an earlier failure or
interruption status.
After a failed or interrupted hardware case, the runner preserves changed
project-run service, console, NFS and crash logs in that case's diagnostics
directory. It skips unchanged logs and retains only newly appended crash
records. The case log identifies the directory when evidence was available.
Expected fault messages do not themselves mean failure:
use each case's result and log. Inspect `./scripts/ape-linux status` afterward;
if a service remains, use `./scripts/ape-linux stop`. Inspect the failing
cleanup log before manually unloading any residual driver or retrying.

### Filesystem effects

| Input or state | Effect |
|---|---|
| Ubuntu NFS root | Preparation reuses a completed tree and preserves installed packages and user files. If provisioning was incomplete, preparation creates a usable tree and keeps the previous one as a backup. Boot/reboot can update logs, machine identity, and other ordinary runtime state. |
| Buildroot initramfs | Tests write to guest RAM, preserving the stored archive. Preparation may regenerate build artifacts from tracked inputs. |
| Buildroot NFS root | The recovery case boots `build/buildroot/target` read/write. Its temporary marker is removed, but ordinary init/shutdown writes may remain. Buildroot preparation can regenerate files in this generated target tree. |
| Recovery archive | Regenerated separately under `build/guest/nfsroot/`; the original Buildroot archive is not edited by recovery-image creation. |
| Host runtime state | Tests create and remove their own TAP, NFS server, module, and service state. Operational logs can be replaced/rotated; verification reports remain under `build/test-results/`. |

The Ubuntu validation case checks the root's recorded provenance against the
current pins and checks the project-provided guest configuration. A completed
root from older pins can still be used by a normal build, but may fail
verification. To use a freshly provisioned root, stop the guest, back up its
data, and run `make clean-ubuntu` before verification. Use separate root copies
if byte-for-byte immutability is required: NFS-root execution is writable.

## Traceable result reports

Run the safe component verification suite and retain a machine-readable and
browsable report with:

```sh
make verify
```

`verification-report` remains as a descriptive alias. Both commands run the
safe component suite.

Each invocation creates an immutable timestamped directory under
`build/test-results/runs/`. It contains `report.json`, `report.html`, and one
log per executed design. `build/test-results/latest.json` and `latest.html`
form a mutable index from every stable `verification.*` fragment ID to its
newest local execution. Rebuilding the project documentation copies that
index into **Verification → Verification Results**, and each verification design
links to its own entry.

The report records the repository revision and dirty state, Jetson board and
memory identity, online CPU count, host OS, L4T release and NVIDIA package
versions, host kernel, APE KMD ABI and module hash, pinned source revisions,
and the Buildroot and Ubuntu image manifests independently when available,
commands, durations, outcomes, logs, and features derived from
`docs/traceability.json`. Retained diagnostic files are listed as paths
relative to the timestamped run in each result's `artifacts` field. The run
HTML links to those files. Older reports without the field still work.
A previous pass remains evidence for its recorded
configuration; it does not imply that the current revision passed.

The latest index deliberately combines per-case runs. It reports the number
of source revisions and dirty-worktree entries and is not a coherent release
qualification. Dirty executions are development evidence. Use a timestamped
run report for one invocation's exact selected cases and configuration; a
clean component run still does not qualify the A9 hardware scenarios.

List all designs and their execution policy with:

```sh
make verification-list
```

Run one guarded hardware design by stable ID only after reviewing its
disruption notes:

```sh
make verify-case CASE=verification.monitor-stress HARDWARE=1
```

To run the **default system cases**, excluding the KMD component case, use:

```sh
make verify-system HARDWARE=1
```

Both commands prepare the inputs declared by their selected cases.
`verify-case` likewise prepares only its case inputs. To inspect selection
and preparation without fetching, building, authorizing, or testing:

```sh
python3 tests/run_verification.py --all-hardware --plan
```

The `HARDWARE=1` acknowledgement is deliberately required for execution. The Make targets
delegate selection, execution, metadata capture, and reporting to
`tests/run_verification.py`; automation may call that Python interface
directly. Run the orchestration as the ordinary host user. Individual commands
that require root obtain it themselves, while the privilege-boundary case
must observe the non-root caller.

## Hardware-free checks

Run the normal repository aggregate before committing:

```sh
make check
```

Useful narrower commands are:

| Scope | Command |
|---|---|
| APE Service host-tool self-tests | `make check-host` |
| Guest RTC reader snapshot/control flow | `make check-guest` |
| Shared ABI consistency | `python3 tests/check_abi.py` |
| Documentation and traceability | `make check-docs` |
| Shell scripts | `make check-shell` |
| Guest kernel patch integration | `make check-patches` |
| Source-tree hygiene | `make check-tree` |
| Pinned external sources | `make verify-sources` |
| NFS export and init policy | `make check-nfs` |

These commands do not start the A9. The aggregate `make check` and
`make verify-sources` commands validate the complete development checkout and
require the pinned Linux, Buildroot, and UNFS3 clones even when the runtime
configuration under development is Ubuntu. Narrower commands may need only
their normal build dependencies or the project-built UNFS3 server.

Documentation, shell, source-pin, and tree-hygiene checks are development
consistency gates, not additional A9 behavioral verification cases. Formal
case commands may invoke several subjects: `make check-host` includes the CLI,
launcher-policy, and host C tests; `make check-abi` invokes `check_abi.py`;
the Ubuntu NFS-root scenario invokes `ape-ubuntu-rootfs-test.sh` before boot.
Absence from a case's top-level command is therefore not evidence of an
unexecuted script. The designs describe the aggregate scope and limitations.

## Guarded APE KMD validation

This component integration test loads the APE KMD but does not boot the A9.

Run it through the traceable result workflow; scope and pass criteria are in
[APE KMD Control-Boundary Robustness](../docs/verification/components.md#ape-kmd-control-boundary-robustness):

```sh
make verify-case CASE=verification.kmd-control-boundary HARDWARE=1
```

## System test commands

| Scenario | Verification ID | Disruption |
|---|---|---|
| [Reset-stage Diagnostics](#reset-stage-diagnostics) | `verification.reset-stage-diagnostics` | four A9 resets and one module load/unload |
| [Monitor Stress](#monitor-stress) | `verification.monitor-stress` | repeated A9 reset and module load/unload |
| [Linux Diagnostic Profile](#linux-diagnostic-profile) | `verification.linux-diagnostic-profile` | one diagnostic Linux boot and host stop |
| [Outbound NAT](#outbound-nat) | `verification.outbound-nat` | translated TCP traffic over an isolated uplink and cleanup |
| [Network Stress](#network-stress) | `verification.network-stress` | repeated A9 boot/reset |
| [Lifecycle Continuity](#lifecycle-continuity) | `verification.lifecycle-continuity` | repeated guest reboot |
| [Lifecycle Privilege Boundary](#lifecycle-privilege-boundary) | `verification.lifecycle-privilege-boundary` | authorized lifecycle changes and unprivileged observation |
| [Full Service Restart](#full-service-restart) | `verification.full-service-restart` | explicit module removal/reprobe; included in the system suite |
| [Time, Entropy, and NFS](#time-entropy-and-nfs) | `verification.time-entropy-and-nfs` | guest reboot and temporary NFS export |
| [Crash Reporting](#crash-reporting) | `verification.crash-reporting` | intentional A9-only faults |
| [Live Fault Injection](#live-fault-injection) | `verification.live-fault-injection` | deliberately destructive to the guest |
| [Clock Qualification](#clock-qualification) | `verification.clock-qualification` | clock programming and one Linux boot |
| [Runtime Observability](#runtime-observability) | `verification.runtime-observability` | network traffic and one retained A9 reboot |
| [Buildroot Recovery NFS Root](#buildroot-recovery-nfs-root) | `verification.nfs-root-handoff` | writable generated Buildroot root |
| [Ubuntu Direct NFS Root](#ubuntu-direct-nfs-root) | `verification.ubuntu-nfs-root` | writable persistent Ubuntu root and retained reboot |

Run `make verify-case CASE=ID HARDWARE=1` from a terminal as your ordinary host
user. It requests sudo authorization if needed, refreshes it during
preparation and execution, and records a report. The case metadata owns the underlying
script and its default arguments; `make verification-list` shows them. Direct
script invocation is an advanced path: it bypasses preparation/reporting and
requires prepared artifacts and working noninteractive sudo authorization. The
monitor and reset-stage scripts themselves run through sudo; the other test
logic remains unprivileged.

### Reset-stage diagnostics

```sh
make verify-case CASE=verification.reset-stage-diagnostics HARDWARE=1
```

No guest kernel or root filesystem is required. To verify a replacement
monitor with the same report format, set its image and expected exception
stack pointers before running the case.

```sh
APE_TEST_MONITOR=/absolute/path/to/monitor.bin \
APE_TEST_UNDEFINED_SP=8000e000 APE_TEST_IRQ_SP=8000e800 \
make verify-case CASE=verification.reset-stage-diagnostics HARDWARE=1
```

Use eight lowercase hexadecimal digits for each stack pointer. The optional
`APE_TEST_RAM_SIZE` overrides the default `256M`. The JSON report records the
effective inputs, hashes of the monitor, probes, DTB, KMD and host worker,
and the revision and link to the
[verification design](../docs/verification/system.md#reset-stage-diagnostics).

### Monitor stress

```sh
make verify-case CASE=verification.monitor-stress HARDWARE=1
```

The standard case uses ten iterations. For a custom count after preparation,
invoke `sudo tests/ape-hardware-stress.sh N` directly. This test requires the
monitor and host tools; it does not require the Buildroot image. See
[System Verification — Monitor Stress](../docs/verification/system.md#monitor-stress).

### Linux diagnostic profile

```sh
make verify-case CASE=verification.linux-diagnostic-profile HARDWARE=1
```

This prepares the host driver and tools, monitor, Linux kernel and DTB, and
diagnostic initramfs. It uses the retained PTY directly and needs neither
Buildroot nor Ubuntu. See
[System Verification — Linux Diagnostic Profile](../docs/verification/system.md#linux-diagnostic-profile).

### Outbound NAT

Run as the ordinary host user with host `iperf3`, `ip`,
`ss`, and `iptables` installed.

```sh
make verify-case CASE=verification.outbound-nat HARDWARE=1
```

The test uses a temporary network namespace as the uplink destination.
See [Outbound NAT design](../docs/verification/system.md#outbound-nat).

### Network stress

```sh
make verify-case CASE=verification.network-stress HARDWARE=1
```

The standard case uses two cold cycles. For a custom count after preparation,
invoke `tests/ape-network-stress.sh N` directly. The configured Buildroot
image and host `ssh`, `iperf3`, and Python 3 are required. UDP rates and loss
thresholds can be overridden with the `APE_UDP_TEST_*` variables documented
in the script. See
[System Verification — Network Stress](../docs/verification/system.md#network-stress).

### Runtime fairness

```sh
make verify-case CASE=verification.runtime-fairness HARDWARE=1
```

Run on a Jetson with the Buildroot guest and host `iperf3`, `ssh`,
`setsid`, and Python 3. Stop an existing APE service first.
The case starts a private TAP session and deliberately requests orderly
stop under concurrent traffic. `APE_TEST_TARGET` overrides the guest IPv4
address when the private link uses a different address.

The case log identifies the evidence directory in the timestamped run.
It contains TCP interval JSON from both directions for the trial and
shutdown phases, service and raw console logs, and a summary on success.
On failure or interruption, partial iperf output and any changed logs remain
available. `observations.jsonl` records console probe starts and replies, and
orderly or cleanup stop attempts and their outcomes as they happen. Evidence
collection is best effort and preserves the original case outcome.
Nonzero intervals show activity at the host sender for forward traffic and
the host receiver for reverse traffic at the iperf sampling resolution.
Completed trials also require positive receiver totals in both directions.
The shutdown test requires usable interval JSON from the interrupted
clients. See [Runtime Fairness design](../docs/verification/system.md#runtime-fairness-under-simultaneous-tcp-traffic).

### Lifecycle continuity

```sh
make verify-case CASE=verification.lifecycle-continuity HARDWARE=1
```

The standard case uses three retained guest reboots. For a custom count after
preparation, invoke `tests/ape-lifecycle-stress.sh N` directly. See
[System Verification — Lifecycle Continuity](../docs/verification/system.md#lifecycle-continuity).

### Lifecycle privilege boundary

```sh
make verify-case CASE=verification.lifecycle-privilege-boundary HARDWARE=1
```

Run as the ordinary host user so the test can exercise the privilege boundary.
See
[System Verification — Lifecycle Privilege Boundary](../docs/verification/system.md#lifecycle-privilege-boundary).

### Full service restart

```sh
make verify-case CASE=verification.full-service-restart HARDWARE=1
```

This case removes and reloads the APE KMD. It is part of
`make verify-system HARDWARE=1`. Like the other disruptive system tests, it
should run only where an unexpected host failure is recoverable because it
cycles host clock, reset, EMC, and driver ownership.
See
[System Verification — Full Service Restart](../docs/verification/system.md#full-service-restart).

### Time, entropy, and NFS

```sh
make verify-case CASE=verification.time-entropy-and-nfs HARDWARE=1
```

The test creates a temporary project-local export and requires the configured
Buildroot image. See
[System Verification — Time, Entropy, and NFS](../docs/verification/system.md#time-entropy-and-nfs).

### Buildroot recovery NFS root

```sh
make verify-case CASE=verification.nfs-root-handoff HARDWARE=1
```

The case copies the generated Buildroot root at `build/buildroot/target` to a
temporary export and uses the separate recovery archive. Guest writes land
in the temporary copy. See
[System Verification — Buildroot Recovery NFS Root](../docs/verification/system.md#buildroot-recovery-nfs-root).

### Ubuntu direct NFS root

Provision and validate the pinned Ubuntu Base tree, then run the guarded A9
proof:

```sh
make verify-case CASE=verification.ubuntu-nfs-root HARDWARE=1
```

Initial preparation and the live NFS-root server require host root to preserve
multiple numeric owners. The existing Ubuntu root is reused. See
[System Verification — Ubuntu Direct NFS Root](../docs/verification/system.md#ubuntu-direct-nfs-root).

### Crash reporting

```sh
make verify-case CASE=verification.crash-reporting HARDWARE=1
```

The guest kernel must include the development-only crash triggers. See
[System Verification — Crash Reporting](../docs/verification/system.md#crash-reporting).

### Live fault injection

```sh
make verify-case CASE=verification.live-fault-injection HARDWARE=1
```

This deliberately resets, hangs, and terminates the `apectl` process while
traffic is active. Sync unrelated work before running it. The script does not
intentionally reboot, suspend, or crash the host. See
[System Verification — Live Fault Injection](../docs/verification/system.md#live-fault-injection).

### Clock qualification

The standard case boots Buildroot using the default maximum A9 policy, checks
the exact KMD clock snapshot, waits for the login prompt, and stops cleanly:

```sh
make verify-case CASE=verification.clock-qualification HARDWARE=1
```

On the recorded Jetson Nano baseline, `max` must resolve to an 844.8 MHz A9,
844.8 MHz ADSP and NEON, a 408 MHz APE fabric, and a 422.4 MHz timer. An
explicit characterized A9 rate can be checked without changing the standard
verification definition:

```sh
./tests/ape-clock-boot-test.sh 422400000
```

`APE_EXPECTED_A9_RATE` may override the expected default maximum when
qualifying another compatible board; `APE_EXPECTED_APE_RATE` similarly
overrides the expected APE rate. This short test is not a sustained thermal or
performance qualification. See
[System Verification — Clock Qualification](../docs/verification/system.md#clock-qualification).

### Runtime observability

```sh
make verify-case CASE=verification.runtime-observability HARDWARE=1
```

The test starts Buildroot without NAT, drives console and ICMP activity,
checks the unprivileged metrics snapshot, performs one retained A9 reboot, and
verifies final cleanup. See
[System Verification — Runtime Observability](../docs/verification/system.md#runtime-observability).
