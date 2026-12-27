<!-- SPDX-License-Identifier: BSD-3-Clause -->

<a id="ape-service-ape-linux-reference"></a>
# ape-linux Commands and Functions

This page describes the architecturally significant functions in
`scripts/ape-linux`. This script process is an internal implementation unit,
not a stable library API. Its functions communicate through process state,
runtime files, and the immutable argument vector passed to `apectl`. The
private `scripts/lib/ape-linux-runtime.sh` unit centralizes PID identity and
screen-session checks shared by command, readiness, and service paths; it is
not an independently supported command.

The [APE Service architecture](../architecture/ape-service.md#runtime-structure)
defines why these functions exist. This reference defines their inputs,
observable results, ownership, and ordering constraints.

## Startup and supervision

| Option | Command | Caller contract |
|---|---|---|
| `--tap` | `start` | Select the TAP name and enable networking. |
| `--no-network` | `start` | Disable TAP. Incompatible with NAT, development sharing, and NFS-root boot. |
| `--nat` | `start` | Request IPv4 forwarding and NAT through the selected or default uplink. |
| `--no-nat` | `start` | Disable NAT and keep the private link when networking is enabled. |
| `--uplink` | `start` | Select the host uplink by interface name and request NAT. |
| `--ram-size` | `start` | Select the guest RAM size using the [same size syntax as `apectl`](diagnostics.md#apectl-diagnostic-commands). |
| `--a9-rate` | `start` | Request the A9 clock rate in Hz or use `max`. |
| `--ape-rate` | `start` | Request the APE clock rate in Hz or use `inherited`. |
| `--emc-floor` | `start` | Select the EMC floor in Hz or use `auto`. |
| `--share` | `start` | Export a host development directory to the guest. Requires networking. |
| `--nfs-root` | `start` | Select a host directory for the explicit Buildroot recovery-mediated NFS root. Requires networking and conflicts with a development share. |

RAM size arguments are passed unchanged to `apectl check-image` on both
start and restart, then to `apectl boot-linux`. Clock rates accept digits
only when numeric. Leading zeros are decimal and removed before use.
Signs, whitespace, hexadecimal prefixes, and unit suffixes are rejected.
An explicit zero is accepted only for the EMC floor. Each option also
accepts its separately listed named mode.

| Launcher setting | Default | Precedence |
|---|---|---|
| `default_tap` | `ape0` | `--tap` selects a name, `--no-network` disables the link where supported, and the profile selects whether a default link is needed. |
| `default_ram_size` | `256M` | `--ram-size` overrides. Restart uses the saved value if present. |
| `default_a9_rate` | `max` | `--a9-rate` overrides. Restart uses the saved value if present. |
| `default_ape_rate` | `408000000` | `--ape-rate` overrides. Restart uses the saved value if present. |
| `default_emc_floor` | `auto` | `--emc-floor` overrides. Restart uses the saved value if present. |

See [Operating the A9](../guides/operating.md#operating-the-a9) for invocation and profile defaults.

<a id="parse_start"></a>
### `parse_start()`

Parses `ape-linux start` options and named Buildroot, Ubuntu, or diagnostic
profiles into the session policy used by the detached
service. Inputs are the remaining command-line arguments and the launcher
defaults above. It parses options, selects defaults, and resolves the profile. The start path performs artifact and resource validation. On success it calls
`start_guest()`; invalid or conflicting input terminates the command with a
diagnostic and nonzero status. The Ubuntu profile selects direct kernel NFS
root with no initramfs; explicit `--nfs-root DIR buildroot` selects the
recovery-mediated configuration.

<a id="start_guest"></a>
### `start_guest()`

Accepts positional policy from `parse_start()` or the saved restart state. Validates paths, resource and network policy, and invokes `apectl check-image` before spawning the detached service. It
returns success after it receives acknowledgement of a committed restart
policy. The live `running` generation and successful host backend startup
are prerequisites for commitment. An existing instance, failed readiness,
failed policy publication, or missing acknowledgement returns nonzero. If
acknowledgement is missing after commitment, the detached service keeps running.

<a id="serve_guest"></a>
### `serve_guest()`

Owns one complete detached APE Service generation. It synchronizes durable
state before risky hardware actions, loads or validates the APE KMD policy,
starts `apectl boot-linux`, configures requested host networking and NFS while
`apectl` waits at its one-shot boot gate, releases A9 only after
those startup checks succeed, publishes state, and serves runtime control
requests. Once entered, this function is the sole cleanup owner: every exit
path passes through `service_cleanup()`.

Inputs are the immutable positional policy supplied by `start_guest()` plus
the inherited environment. Normal completion follows an explicit stop,
guest poweroff, or `apectl` exit. Failure is recorded in runtime status and is
returned as a nonzero process status.

<a id="apectl-status-contract"></a>
### `apectl` status contract

`apectl` publishes `/run/tuxonape/worker.status` by writing a complete
temporary record and atomically replacing the visible file. Version 1 contains
the `apectl` PID, lifecycle state, guest generation, and stable transition or
failure reason. A terminal record also includes `reset=confirmed` or
`reset=unknown` independently of the exit status. Defined states are `initializing`, `backends-ready`,
`monitor-ready`, `running`, `rebooting`, `stopping`, `stopped`, and `failed`.
Each line is an ASCII `key=value` pair. The writer emits `version=1`, `pid`,
`state`, `generation`, and `reason` in that order. Read one regular file and
require exactly one of each of those keys. The positive decimal PID
must match the expected worker. Generation is unsigned decimal without leading
zeros, at most 4294967295. Zero is valid only for `initializing` and `failed`.
Reject unknown states, linked status files, malformed fields, and reset fields
on active states. The reason may be empty. A legacy terminal record without
`reset` establishes no reset evidence.

The authoritative transitions
are shown in [APE Service — `apectl` Status State
Machine](../architecture/ape-service.md#apectl-status-state-machine).

This record describes `apectl` and guest-generation state. `backends-ready`
means the worker has prepared shared memory and its session backends,
including TAP when requested, while A9 remains behind the one-shot boot gate.
`ape-linux` configures any requested host networking and NFS before releasing
that gate. The separate `ape-linux` readiness marker is published only after privileged
TAP, NAT, NFS, and control-endpoint setup has completed. `start_guest()`
requires both records and validates their live process identities. Diagnostic
logs are never parsed as a lifecycle or generation interface.

<a id="service_cleanup"></a>
### `service_cleanup()`

Stops accepting lifecycle commands and waits for `apectl` shutdown while
guest network and NFS-root dependencies remain available. It then removes
instance-owned NAT rules, stops the NFS supervisor, retires session artifacts,
and unloads the driver if the service loaded it. Failed NAT cleanup leaves a
retry record. A surviving helper or failed helper inspection preserves its
ownership record and fails cleanup. If the worker identity cannot be checked,
the supervisor reports the failure and leaves its backends and runtime
records for recovery. The service records its exit status and reason for
the stop caller.

## Runtime control

<a id="run_privileged"></a>
### `run_privileged()`

Defines the single elevation gateway for public lifecycle commands. Its input
is one of `start`, `reboot`, `restart`, or `stop` plus that command's arguments.
For an unprivileged caller it first prints the operation-specific reason root
access is required, then invokes exactly one internal command through
interactive sudo. The privileged entry point validates command arguments, and
`require_root_operation()` rejects direct unprivileged use of those internal
entry points. Observation commands do not enter this path.

<a id="start_control"></a>
### `start_control()`

Creates the root-owned runtime control endpoint after `apectl` is launched.
The endpoint remains owned by the detached service; clients do not receive the
APE device or `apectl` descriptors. Failure prevents startup from being reported
ready.

<a id="control_loop"></a>
### `control_loop()`

Accepts serialized `stop` and `reboot` requests from the runtime control
endpoint and dispatches them to the service or `apectl` process. `apectl` liveness
is supervised separately by `serve_guest()`; both paths converge on the same
cleanup owner. The loop returns after a stop request or endpoint closure.

<a id="request_control"></a>
### `request_control()`

Implements the privileged client side of runtime `stop` and `reboot`. Its input is the
requested operation and the current runtime directory. Success means the
request was written to the live root-owned FIFO. The write has a two-second
deadline. An unavailable endpoint, timeout, or write failure returns nonzero.

<a id="reboot_guest"></a>
### `reboot_guest()`

Requests an in-place restart from a live retained `apectl` process and waits for its
atomic status record to report a newer running generation. It never parses
the diagnostic log as a control interface. It preserves the service PID and
host-owned resources and fails if no live service exists. A failed live
reboot is reported without independently taking ownership of service cleanup.

<a id="restart_guest"></a>
### `restart_guest()`

Implements the `restart` command. Read and preflight the last saved policy
before stopping the service. Start a new instance with the same options after
successful shutdown. Its result is the result of
that full stop/start cycle. The `reboot` command instead enters
`reboot_guest()`.

<a id="stop_guest"></a>
### `stop_guest()`

For a live instance, sends a stop request, waits for service exit, and requires
a matching successful exit record. With no live service, checks for a surviving
worker or helper before clearing stale state, then retries any recorded NAT
cleanup. Recover uncertain reset through a privileged exclusive open before
unloading an owned module. An invalid exit record blocks recovery unless the
pending reset marker authorizes a fresh confirmation. Stop reports success
after those checks and any retry succeed.

## Host integration

<a id="configure_host_network"></a>
### `configure_host_network()`

Checks that `ip` is available and the requested TAP exists, sets its MTU to
1500, assigns the private IPv4 address, and brings it up. An empty interface
name succeeds without network setup. Any failed check or configuration command
returns nonzero, keeping the boot gate closed.

<a id="configure_nat"></a>
### `configure_nat()`

Enables the optional forwarding path from the private APE link through the
selected uplink. It installs instance-scoped forwarding and masquerade rules
and records them for cleanup.

The setup result is 0 for active NAT, 1 for a safe private-link fallback,
or 2 for incomplete rollback. The supervisor leaves the boot gate closed
on result 2 even if no cleanup record could be saved.


<a id="cleanup_nat"></a>
### `cleanup_nat()`

Takes the acquired TAP and uplink names plus four ownership flags for
masquerade, inbound and outbound forwarding rules, and the forwarding setting.
Removes only the named, owned changes. Missing rules count as already removed.
Returns the remaining ownership flags to live teardown and atomically publishes
them for a later `stop` if cleanup fails. Live teardown keeps the remaining flags
even when publication fails. Stopped-instance recovery passes a validated
snapshot directly and leaves current startup policy and live ownership alone.
Successful cleanup retires the retry record. Failure to remove an obsolete
record fails cleanup and attempts to replace it with an empty ownership set.

<a id="start_nfs_share"></a>
### `start_nfs_share()`

Starts the project-built userspace NFS server for the validated export path
and private APE address. It validates the generated exports file and starts
`unfsd` under the selected account by applying credentials before replacing
the child process image. It records the server PID and start time, then waits
for that same process to execute UNFS3 within the launch deadline. Failure keeps the boot
gate closed. Disabled NFS policy is a successful no-op.

<a id="stop_nfs_share"></a>
### `stop_nfs_share()`

Runs after the guest worker exits, using the foreground server PID, recorded
start time, and generated exports file. Signal the matching server and wait
for it to exit. If the owned process and any legacy identity are absent, delete the
ownership and export files and return zero. A surviving process, failed ownership
inspection, or deletion failure returns nonzero. Preserve the relevant files
when ownership remains live or unknown.

### Launcher responsibilities

The frontend validates the requested policy and dispatches public commands.
The supervisor owns the startup lease, the commit decision, and the cleanup
order for the retained instance. These responsibilities are internal to the
Host APE Service.

| Responsibility | Inputs and outputs | Ownership and failure boundary |
|---|---|---|
| Policy and configuration | CLI arguments or a saved policy yield validated startup settings. | Reject invalid policy before acquiring hardware or replacing a running instance. |
| Runtime observation | Runtime records and process identities yield status, logs, or a terminal attachment. | Observation does not acquire lifecycle ownership. |
| Module ownership | Clock policy and module inspection yield a usable driver. | Live release requires supervisor-confirmed acquisition and reset. Recovery release requires a valid ownership record and module inspection. Retain the record if reset or unload cannot be confirmed. |
| Network ownership | TAP and uplink policy yield a link and recorded NAT changes. The NAT routines keep their acquired TAP and uplink separately from startup policy. | Roll back only acquired changes. Keep unresolved obligations for retry. Validate the entire recovery record before passing its ownership to cleanup. |
| NFS ownership | An export path and server identity yield a live export. | Teardown receives the acquired PID and start time, the current and legacy ownership record paths, and the export path. Keep the export and records until server absence is confirmed. |
| Worker and control | A child PID and owner-record path yield a sampled process identity and a publication result. | Keep the sampled identity for live cleanup even if writing the record fails. Control teardown takes the acquired PID and start time plus the owner, FIFO, and readiness paths. The worker receives orderly shutdown before its dependent backends are retired. |
| Runtime record operations | A destination, mode, and writer yield one atomically published record. | A failed writer or replacement preserves the previous record. Record-specific validation stays with the caller. |

The supervisor owns the acquisition phase. It enters acquisition before a
host mutation or child launch. A stop signal during acquisition records a
pending stop, including when a second signal arrives. Once ownership or
rollback has been recorded, the supervisor honors the stop and starts
cleanup. Resource routines own their acquired identities and cleanup
obligations. The supervisor passes those to the corresponding teardown
operations in dependency order.

### Runtime files and signals

Unprefixed file names are relative to `/run/tuxonape`. The managed PTY link
is published there by the worker. Direct diagnostics may specify their own
link path.

| Runtime record | Classification | Publication and identity | Consumption and retirement |
|---|---|---|---|
| `service.pid`, `apectl.pid` | Component-private | The supervisor atomically publishes its own and the worker's positive decimal PID and procfs start time on two lines, as each becomes owned. | Launcher and supervisor verify the process role and both identity fields. A legacy PID-only record can establish absence but cannot authorize control of a live process. Malformed or unreadable ownership blocks stale-state cleanup. Remove the records after confirmed exit. |
| `apectl.owner`, `control.owner`, `unfs3.owner`, `unfs3-server.owner` | Component-private | The supervisor records PID and start time on one line when acquiring a helper. An `unknown` start time preserves evidence when inspection fails. `unfs3-server.owner` is read for compatibility with earlier launches. | Cleanup validates each snapshot before acting. A malformed record or a live PID with unknown identity blocks cleanup. Confirmed absence or PID reuse permits retirement. |
| `controller.pid` | Legacy | Legacy path, with no current writer. | Removed with stale runtime state after ownership checks. It does not authorize control of a process. |
| `unfs3.exports` | Implementation-private | The supervisor writes and validates the export before launching UNFS3. The export is a quoted path scoped to the guest private address with the configured access options. | Invalid or unwritable exports fail NFS startup. Keep the export while server ownership is live or unknown. Remove it after confirming the server is gone. |
| `ready`, `boot-ready`, `control.ready` | Component-private | The supervisor writes its PID to `ready` after worker and backend readiness, and an empty `boot-ready` marker to open the worker's one-shot gate after backend setup. The helper creates empty `control.ready` after opening the FIFO. | Startup verifies the ready PID against its own supervisor and the running worker. The worker and supervisor respectively wait on the boot and control markers with bounded waits. Missing readiness cannot authorize startup. Remove markers during teardown. |
| `worker.status` | Operator-facing | The worker atomically replaces the [versioned status snapshot](#apectl-status-contract) on state transitions. It includes the worker PID and guest generation. | Launcher readiness uses the matching worker. Reset recovery uses only valid terminal evidence for that worker. After confirmed worker exit and reset handling, cleanup removes the snapshot. |
| `metrics` | Operator-facing | The worker atomically replaces a [version-1 metrics snapshot](#show_status) of generation, counters, clocks, and readiness. | Status and test readers use the generation to distinguish current from old data. Missing metrics do not establish readiness or authorize cleanup. Remove the snapshot on teardown. |
| `log-writers.lock` | Implementation-private | The supervisor locks this file before initializing fixed log paths. The two asynchronous log writers inherit the lock descriptor, and their producers close it. | Normal teardown closes the output streams and waits up to about three seconds per writer. A surviving writer keeps the lock until exit, including after supervisor death. Startup rejects a busy lock before touching the logs. Stopped-instance lifecycle recovery uses the separate service lock. |
| `module.owner` | Implementation-private | The supervisor atomically publishes one line containing `ape_linux_host` after inserting the module or when saving ownership after a failed unload. | A later stop validates the exact marker before retrying unload. A malformed or unreadable marker blocks recovery and is retained. Failed unload retains the marker. Successful unload or confirmed absence retires it. |
| `start.state` | Implementation-private | The supervisor atomically replaces the [saved policy](../architecture/ape-service.md#runtime-control-and-observation-contracts) after the foreground authorizes startup. Replacement is the commit point. The current record adds the supervisor PID and start time on line thirteen. Legacy records have twelve lines without identity, or seven lines with historical defaults. | Restart reads one complete snapshot, applies legacy defaults, and preflights before stopping the existing guest. Incomplete, unsupported, or invalid policies reject restart. Stop preserves the last committed policy. Legacy policy is replayable but cannot identify the live supervisor. |
| `startup.XXXXXX`, `startup.XXXXXX/lease`, `startup.XXXXXX/commit`, `startup.XXXXXX/committed` | Implementation-private | The foreground creates the request directory and exclusively locks its lease file. It writes the empty commit marker after observing its own ready supervisor. The supervisor checks the lease at acceptance and writes the empty acknowledgement after committing policy. | Missing authorization or a lost lease before acceptance cancels startup. Missing acknowledgement after commitment leaves the service running. The foreground releases the lease and removes the request files. The supervisor can remove an abandoned request during cleanup. |
| `last-status` | Implementation-private | The supervisor atomically replaces six lines containing timestamp, exit status, reason, PID, reset outcome, and start time. Stopped-state recovery can publish its own confirmed-reset exit result. | Live stop requires the observed PID and start time. A legacy five-line record carries historical reset evidence, and a four-line record carries none. Malformed or unreadable evidence blocks startup or stopped recovery unless `reset.pending` already requires fresh confirmation. The record survives stop. |
| `reset.pending` | Implementation-private | The supervisor creates an empty marker before starting the worker. It represents the outstanding reset obligation for the single instance. | Any marker presence overrides historical exit evidence. The supervisor removes it after confirming reset, or a later stop removes it after a successful recovery open and confirmed result publication. |
| `network.state` | Implementation-private | Before releasing the boot gate the supervisor atomically writes six lines: NAT flag, uplink, TAP, NFS share path, NFS root path, and supervisor PID and start time. Active NAT requires a valid TAP and a distinct nonempty uplink. Inactive NAT requires a blank uplink. Networkless startup has blank TAP and export fields. | Status requires the live supervisor identity and reports unknown for a missing, invalid, legacy two-line, or differently owned record. It compares with saved policy only for the same supervisor. The snapshot describes startup configuration and supplies neither a backend health observation nor authority to clean up NAT. Remove it at teardown. |
| `nat-cleanup.state` | Implementation-private | NAT setup atomically writes six lines in order: TAP, selected uplink, masquerade rule ownership, inbound rule ownership, outbound rule ownership, and forwarding restoration. The interface names must be distinct and contain one to 15 ASCII letters, digits, dots, underscores, or hyphens, with no leading hyphen. The four flags are `0` or `1`. | Stopped recovery uses the recorded names and flags under the service lock. A malformed or unreadable record is preserved and blocks recovery. Retain remaining obligations after partial cleanup and remove the record after successful cleanup. |
| `service.lock`, `lifecycle.lock` | Implementation-private | Privileged lifecycle commands acquire the command lock. The detached supervisor owns the service lock through cleanup. | Stopped recovery takes the same service lock and rechecks ownership before mutating stale state. The live lock is the open file descriptor's lock. A leftover lock file does not establish ownership. |
| `control` | Component-private | Supervisor creates a root-owned FIFO with mode `0600`. The current helper accepts one line containing `reboot` or `stop`. | Malformed requests are ignored and logged. Opening or delivering to a missing reader cannot report a successful request. Retire the endpoint after the helper exits. |
| `ape-console`, `/var/log/tuxonape/ape-console.log`, `/var/log/tuxonape/ape-crash.log` | Operator-facing | The worker publishes the PTY link and writes console and crash evidence for operators. | Terminal attachment requires the link and a live service. Remove the link at teardown and retain logs for inspection. Logs never authorize a lifecycle transition. |
| `/var/log/tuxonape/ape-linux-service.log`, `/var/log/tuxonape/ape-unfs3.log` | Operator-facing | The supervisor redirects service and NFS output to inspection logs. | The operator can read them with `ape-linux log`. A missing log supplies no lifecycle evidence. |

| Signals | Sender and receiver contract |
|---|---|
| `SIGINT`, `SIGTERM`, `SIGHUP` | Worker treats these as stop requests. The launcher uses `SIGINT` for orderly worker stop and may escalate with `SIGTERM`. |
| `SIGUSR1` | Supervisor requests an in-place worker reset. |

## Operator access and observation

| Command | Success | Failure |
|---|---|---|
| `start` | Exit 0 after acknowledging the committed startup. | Nonzero for rejection, failure, cancellation, or missing acknowledgement. After an acknowledgement timeout, the committed service may already be running. |
| `restart` | Exit 0 after stopping the old service and acknowledging the new startup with saved policy. | Nonzero if saved policy is invalid or unavailable, stop or start fails, or acknowledgement is missing. On an acknowledgement timeout, the old service has already stopped and the replacement may be running. |
| `reboot` | Exit 0 after the same worker reports a newer running generation. | Nonzero if control fails or the expected generation does not become ready. |
| `stop` | Exit 0 after clean shutdown, or when already stopped with cleanup complete. | Nonzero if control or cleanup fails or a worker survives without its supervisor. |
| `status` | Reports the current state, including stopped and unknown when process identity cannot be inspected. | Nonzero if the command fails. |
| `console` / `connect` | Attaches through `screen` and returns its status. | Fails if the console is unavailable or the terminal command fails. |
| `log` | Returns the log reader's status. | Exit 1 if no logs are available, 2 for an unsupported argument, or the log reader's error status. |

Unknown commands and invalid argument counts on fixed-arity commands exit 2.
Authorization and external command errors can propagate their own status.
After an acknowledgement timeout, check `ape-linux status` before retrying.

| Resource | Owner or authorization |
|---|---|
| Managed runtime and log directories | Root owns `/run/tuxonape` and `/var/log/tuxonape`, both mode `0755`. |
| Managed diagnostic logs | Root owns the files. Mode `0644` allows all local users to read them, including through `ape-linux log` without sudo. |
| Guest console PTY slave | A root-run worker assigns the slave to the invoking UID and GID from `SUDO_UID` and `SUDO_GID` when both are available, with mode `0600`. Invalid IDs or failed ownership or mode changes fail console setup. |
| Development NFS server | Runs as the user named by `SUDO_USER`, falling back to `id -un` if unset or empty. Startup fails if the account cannot be resolved. |
| NFS-root server | Runs as root to preserve guest filesystem ownership semantics. |

<a id="connect_console"></a>
### `connect_console()`

The launcher supplies `TERM=xterm` to `screen` if `TERM` is unset,
empty, or `dumb`. Other terminal types are passed through.

Attaches the terminal to the stable PTY link published by `apectl`. It may
create or reuse the named `screen` session, but it does not own the PTY or A9
session. Detaching or terminating a terminal attachment therefore cannot stop
the guest.

<a id="show_status"></a>
### `show_status()`

Reads validated runtime state and reports `ape-linux`, `apectl`, saved policy,
console, network, and optional-service status. It labels saved choices as the
last committed configuration and shows the TAP, NAT, and NFS configuration
established at startup separately. It checks differences, including an
explicit uplink with active NAT, only when both records identify the same
live service. The host IPv4 display queries the interface separately.
The backend snapshot provides no current health measurements. Status is
read-only and can report a stopped service successfully.

For a live session read one snapshot of `/run/tuxonape/metrics`. The first
line must be `version=1`. Subsequent lines contain one unsigned decimal
`key=value` each. The display takes the first occurrence of a key and leaves
missing values blank. An absent or unsupported snapshot omits the activity
display. The worker replaces the file after boot and about once per second.

| Keys | Meaning |
|---|---|
| `generation` | Current guest generation. |
| `lifecycle_ready` | 1 after the worker observes a compatible guest lifecycle READY in this generation, otherwise 0. |
| `boots`, `resets`, `doorbell_requests`, `doorbell_coalesced`, `event_snapshots`, `mailbox_events` | Session totals for releases, resets, requested and coalesced kicks, consumed snapshots and snapshots with a mailbox event. |
| `console_tx_bytes`, `console_tx_pending`, `console_tx_dropped` and corresponding `console_rx_*` | TX goes to the guest. RX goes to the host. Bytes are producer counters. Pending is the unsigned producer minus consumer distance when it fits within the ring. |
| `console_tx_pending_state`, `console_rx_pending_state`, `net_counters_state` | 0 means unavailable, 1 means valid, and 2 means invalid. A zero pending count means empty when its state is valid. Readers of older records without state keys retain the numeric display. |
| `net_tx_packets`, `net_tx_bytes`, `net_tx_errors` and corresponding `net_rx_*` | TX counts guest frames consumed by the host. RX counts frames published by the host to the guest. Errors belong to the same ring direction. |
| `clock_ape_hz`, `clock_a9_hz`, `clock_timer_hz`, `clock_emc_hz` | Rates in hertz from the session's device information snapshot. |

Console and Ethernet counters are generation-local 32-bit samples and can
wrap. Console metrics require a published READY state and a compatible layout.
Ethernet metrics require a compatible published layout and the current
generation. The numeric fields retain their zero fallback for older readers.
New readers use the state fields to identify unpublished channels, stale
Ethernet generations, invalid layouts and out-of-range console distances.
Status displays generation-local metrics and clock observations only when
their generation matches the worker status. Cumulative session counts remain
visible while the new generation's metrics are pending.

<a id="show_log"></a>
### `show_log()`

Prints or follows `apectl`'s raw console log. The log is independent of PTY
attachment state, so it includes early boot and disconnected output.

| Log option | Command | Caller contract |
|---|---|---|
| `-f` / `--follow` | `log` | Continue reading as the selected logs grow. |
