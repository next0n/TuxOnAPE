<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Diagnostic guest and probes

This directory contains the components used only for bring-up and hardware
diagnostics. The `diagnostic` target combines them with the shared guest
monitor, device tree, and Linux kernel:

```sh
make diagnostic
```

The four bare-metal probes are written under `build/diagnostic/probes/`. The
small static Linux initramfs is written to `build/diagnostic/initramfs.cpio`.
`make diagnostic-clean` removes only these diagnostic outputs; it does not
clean the shared guest kernel or Buildroot output trees.

## Components

- `probes/` contains focused bare-metal tests for Linux handoff, exception
  vectors, initial CPU state, and private-timer/AGIC delivery.
- `rootfs/init.c` provides a small static diagnostic userspace independently of the
  normal Buildroot image.
- `../guest/monitor/` is reused as the reset-stage transport and boot monitor.

These payloads are bring-up and verification alternatives within the
[Architecture](../docs/architecture/system.md#architecture); they are
not additional long-running host components or a replacement for the normal
Buildroot operating configuration. Their guest-side position is described by
[Architecture — Architectural Elements](../docs/architecture/system.md#architectural-elements).

## Linux diagnostic prompt

After `make diagnostic`, use `./scripts/ape-linux start diagnostic` and
`./scripts/ape-linux console`. The `ape#` prompt is a small Linux init program
with the built-ins `help`, `uname`, `uptime`, `meminfo`, `interrupts`,
`mounts`, and `echo TEXT`. TAP and NAT are off by default. Detach from the
terminal client and run `./scripts/ape-linux stop` on the host to stop the
service. The bare-metal monitor echo console is a separate command, described
in the [apectl Source Guide](../host/tools/README.md#direct-diagnostic-commands).

## Probe intent and verification status

<a id="handoff-test"></a>

### handoff-test.bin

Confirm the monitor enters the payload with `r0 = 0`, `r1 = ~0`, and `r2` naming the loaded DTB, then print an explicit pass or fail marker.
Source: `diagnostic/probes/handoff_test.S`.

<a id="fault-test"></a>

### fault-test.bin

Execute an undefined instruction and confirm that the monitor publishes its reset-stage exception record to the host.
Source: `diagnostic/probes/fault_test.S`.

<a id="cpu-probe"></a>

### cpu-probe.bin

Report Cortex-A9 identity, control, PMU, SCU, private-timer, private GIC, and APE AGIC state for bring-up diagnosis.
Source: `diagnostic/probes/cpu_probe.S`.

<a id="timer-irq-test"></a>

### timer-irq-test.bin

Arm private-timer PPI 29 and distinguish monitor IRQ-vector entry from a bounded no-interrupt result.
Source: `diagnostic/probes/timer_irq_test.S`.

Building `diagnostic` proves only that the payloads compile. The guarded
`sudo tests/ape-reset-stage-test.sh` runner loads all four payloads, applies
the stable oracles above, and can record revision-specific evidence through
`make verify-case CASE=verification.reset-stage-diagnostics HARDWARE=1`.
See [System Verification — Reset-stage Diagnostics](../docs/verification/system.md#reset-stage-diagnostics)
for the test design and safety boundary.

## Hardware stress

The A9 Boot Monitor also serves as the repeatable APE KMD transport probe.
`sudo tests/ape-hardware-stress.sh 10` loads it repeatedly to exercise event
fault recovery, mailbox interrupts, complete console rings, and lifecycle
cleanup without booting the full Linux guest. Its final exported-object probe
also exercises abrupt instance-worker release, stale DMA-buf mapping validity,
and module pinning through the last VMA reference. This stress test exercises
the monitor transport loop; it does not execute the four diagnostic payloads
listed above.

See `../tests/README.md` for safety rules and the complete verification matrix.
