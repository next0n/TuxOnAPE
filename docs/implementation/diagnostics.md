<!-- SPDX-License-Identifier: BSD-3-Clause -->

# APE Diagnostic Commands and Guest Init

## apectl diagnostic commands

`apectl` dispatches these commands in [apectl.c](../../host/tools/apectl.c).
Direct operations use [ape_diagnostics.c](../../host/tools/ape_diagnostics.c).
The `pty` and `boot-linux` commands use [ape_session.c](../../host/tools/ape_session.c).

Commands that load an image require a readable regular file whose contents
remain stable during loading. This applies to both raw diagnostic payloads
and Linux image construction. FIFOs and device files are rejected. Raw inputs
must contain at least 32 bytes for all eight reset vector entries and fit
the allocation. The raw loader checks byte count, while the caller supplies
valid entry code. Console and PTY payloads must implement the monitor console
ABI. The stress image also supplies the result word, event and loopback
behavior checked by `run-test`. Standalone reset-stage probes supply the
entry behavior of the diagnostic that invokes them.

| Command | Inputs and result |
|---|---|
| `info` | Print device state, capabilities, memory limits, and effective clocks. |
| `read-reg BLOCK OFFSET` | Print the 32-bit value at an allowlisted byte offset in the selected register block. The CLI accepts `amc`, `amisc`, and `abridge`. The current driver permits reads from AMC and AMISC through [`APE_LINUX_IOC_READ_REG`](group__shared__abi__host__control__contract.html#ioctl-read-reg). |
| `alloc SIZE` | Allocate and map guest RAM, test readback at both ends, report size and A9 IOVA, then release the allocation. |
| `run-test IMAGE [SIZE]` | Boot a monitor-format image and check the readiness marker, event delivery, console banner, and full-ring loopback driven by [`APE_LINUX_IOC_KICK_TX`](group__shared__abi__host__control__contract.html#ioctl-kick-tx). |
| `console [--log FILE] IMAGE [SIZE]` | Bridge the monitor byte rings to standard input and output using [`APE_LINUX_IOC_KICK`](group__shared__abi__host__control__contract.html#ioctl-kick) for retryable input notification. Ctrl+] exits when read. If guest backpressure delays input, signal the bridge to stop it. EOF waits for queued bytes to drain. |
| `pty [--log FILE] IMAGE [SIZE [LINK]]` | Export a retained PTY at `LINK`, defaulting to `run/ape-console`. Detaching the client leaves the session running. SIGINT or SIGTERM to the owning `apectl` stops it. Monitor-only `pty` ignores SIGUSR1. |
| `check-image [--ram-size SIZE] MONITOR ZIMAGE DTB [INITRAMFS]` | Check image layout and print selected and required RAM. This command needs no device. |
| `boot-linux [OPTIONS] MONITOR ZIMAGE DTB [INITRAMFS]` | Run a foreground session with explicit images. The caller prepares requested network and NFS backends. See the [Direct APE Diagnostics design](../architecture/ape-service.md#direct-ape-diagnostics) for image, option, and readiness contracts. |

Sizes are positive unsigned byte counts with optional case-insensitive binary
suffixes `K`, `M`, `G`, `KiB`, `MiB`, and `GiB`. Sizes and register
offsets accept decimal, hexadecimal with `0x` or `0X`, or octal with a
leading zero. For example, `010M` is 8 MiB and `010` is offset 8.
Offsets accept zero and no suffix and must fit an unsigned 32-bit value.
Sizes must fit an unsigned 64-bit value after multiplying by the suffix.
Signs and whitespace are rejected. The launcher passes RAM sizes through
this same parser. Its [clock-rate options](ape-linux.md#ape-linux-commands-and-functions)
instead use decimal Hz. The monitor commands default to 4 MiB.
Image checks and `boot-linux` default to 256 MiB. Use a trusted parent
directory for `--log FILE` or `--crash-log FILE`, especially under sudo. The
console capture replaces an existing regular file only after checking the opened
file. Symbolic links, multiply linked files and special files are rejected.
Console capture for `console`, `pty`, and `boot-linux` rotates at 8 MiB by
default and retains one previous file at `FILE.1`. A capture write or
rotation failure stops logging while leaving the session active.
Commands that open the device require exclusive access.
Invalid arguments, including unknown commands, exit 1. A manually loaded module
remains loaded.

| Command | Exit 0 | Other exits |
|---|---|---|
| `info` | Device report with matching ABI version. | 1 for open, query or ABI mismatch. |
| `read-reg` | The requested value was read. | 1 for invalid input or a rejected read. |
| `alloc` | Allocation readback and release succeeded. | 1 on allocation, mapping, readback or release failure. |
| `run-test` | Monitor checks and teardown succeeded. | 1 on setup, assertion, timeout or teardown failure. |
| `console` | The bridge ended and released its resources. | 1 on setup, transport or teardown failure. |
| `pty` | The retained terminal session stopped successfully. | 1 on setup, session or teardown failure. |
| `check-image` | Images fit the selected allocation and the stock 32-bit A9 aperture. | 1 on invalid images or a size outside those bounds. |
| `boot-linux` | The session stopped successfully. | 1 on setup, session or teardown failure. 70 reports a guest panic with successful teardown. |

The launcher uses `info` for reset recovery only with a compatible KMD that
provides the [exclusive-open reset guarantee](../architecture/ape-kmd.md#device-state).

Direct `console` and `run-test` finish their observations before requesting
STOP. If STOP fails, they still attempt `FREE_RAM`, which can recover by
asserting reset. The original STOP failure determines the command's nonzero
result. If reset remains unconfirmed, the KMD retains the A9 backing.
Retained `pty` and `boot-linux` use the worker's
[reset and final-capture policy](../architecture/ape-service.md#reset-reboot-and-shutdown).

| Option | Commands | Caller contract |
|---|---|---|
| `--ram-size SIZE` | `boot-linux`, `check-image` | Select the guest allocation size. |
| `--log FILE` | `boot-linux`, `console`, `pty` | Capture guest console output. |
| `--crash-log FILE` | `boot-linux` | Select the separate Linux crash report destination. |
| `--tap NAME` | `boot-linux` | Create a named TAP for the session. The caller configures the host link. |
| `--bootargs TEXT` | `boot-linux` | Replace the DT command line when nonempty. An empty value preserves it. |
| `--nfs-export DIR` | `boot-linux` | Publish development export policy in the guest DT. The caller starts the export. |
| `--nfs-root DIR` | `boot-linux` | Publish root export policy in the guest DT. The caller starts the root export. |
| `--console-log-limit SIZE` | `boot-linux` | Rotate the console capture at SIZE (minimum 512 bytes), retaining one previous file at `FILE.1`. Requires `--log FILE`. |
| `--console-link PATH` | `boot-linux` | Publish the retained PTY at PATH. Use a trusted parent directory. The default for direct use is `run/ape-console`. |
| `--start-gate FILE` | `boot-linux` | Hold reset until the caller creates the gate file after preparing the backends. |
| `--status-file FILE` | `boot-linux` | Publish the [worker status record](ape-linux.md#apectl-status-contract) through startup, runtime transitions, and shutdown. |
| `--metrics-file FILE` | `boot-linux` | Publish the Linux session's runtime metrics after successful boot and refresh them about once per second while running. |

The status and metrics files are optional. A requested publication failure
fails the session. See [the metrics record](ape-linux.md#show_status)
for metrics fields and lifetime.

## Bare-metal probes

The [bare-metal probe contracts](../../diagnostic/README.md#probe-intent-and-verification-status)
describe the four payloads used by Reset-stage Diagnostics, including their
source names and expected observations.

## Diagnostic initramfs entry point

The guest [init program](../../diagnostic/rootfs/init.c) is the diagnostic
initramfs's `/init`. It runs as PID 1 with no command-line options, mounts
devtmpfs, procfs, and sysfs, and uses `/dev/console` or `/dev/hvc0` for the
prompt. Build inputs and the archive layout are defined by the
[diagnostic Makefile](../../diagnostic/Makefile).

At the `ape#` prompt, enter one command per line. `help` lists the
commands, `uname` prints kernel identity, and `uptime` prints seconds since
boot. `meminfo`, `interrupts`, and `mounts` print the corresponding procfs
file or an open error. `echo TEXT` writes the text followed by a newline.
Empty input produces another prompt. Unrecognized input prints
`unknown command:` followed by the input. PID 1 keeps running across terminal
detachment. The host stops the guest through the lifecycle interface.
