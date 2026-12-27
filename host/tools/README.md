<!-- SPDX-License-Identifier: BSD-3-Clause -->

# `apectl` Source Guide

This directory builds `apectl`, the low-level diagnostic CLI and long-lived A9
session process used by the APE Service. `apectl` owns one open APE KMD session,
its A9 allocation, image loading, PTY and TAP backends, shared-memory protocols,
and the runtime event loop.

`apectl` publishes `/run/tuxonape/metrics` once per second. The unprivileged
`ape-linux status` command uses it to report session activity, transport
progress, and effective clocks without reopening the exclusive APE KMD device.

Its process boundary and internal units are described in
[APE Service — Runtime Structure](../../docs/architecture/ape-service.md#runtime-structure).
Feature-to-function traceability is in
[APE Service — Dynamic Architecture](../../docs/architecture/ape-service.md#dynamic-architecture).

From the repository root:

```sh
make host-tools
make host-test-tools
make check-host
```

All generated binaries remain under `build/host/tools/`. The supported
operator interface is `scripts/ape-linux`; direct `apectl` commands are for
diagnostics and require the corresponding device privilege.

## Direct diagnostic commands

`host/tools/apectl.c` dispatches these commands. `host/tools/ape_diagnostics.c`
implements the direct operations. The `pty` command uses the session backend
in `host/tools/ape_session.c`.

See [Direct APE Diagnostics](../../docs/architecture/ape-service.md#direct-ape-diagnostics)
for the ownership, boot, and cleanup contract. Commands that open the APE
device need the Host APE Kernel Driver loaded and exclusive access. Stop the
APE Service first and keep `nvadsp` unloaded.

From the repository root on the Jetson:

```sh
make host-module host-tools monitor
# Load the module only if it is not already loaded.
sudo insmod build/host/module/ape_linux_host.ko
sudo build/host/tools/apectl console build/guest/monitor/monitor.bin
```

The monitor prints `APE monitor ready` and echoes typed bytes. Press **Ctrl+]**
to stop the session. To capture output, put `--log FILE` before the monitor
path. Opening the log overwrites an existing file.

For accepted options, defaults, and exit behavior, see the
[apectl diagnostic command reference](../../docs/implementation/diagnostics.md#apectl-diagnostic-commands).
