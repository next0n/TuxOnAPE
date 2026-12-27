<!-- SPDX-License-Identifier: BSD-3-Clause -->

# A9 Boot Monitor

This directory contains the freestanding ARMv7 reset-stage runtime. Its reset,
early-console, exception, descriptor-validation, and Linux-handoff behavior is
documented in
[Guest Boot Monitor Architecture](../../docs/architecture/a9-boot-monitor.md#guest-boot-monitor).

## Source layout

- `start.S` implements reset entry, CPU-state preparation, the private stack,
  and the diagnostic readiness marker. Each exception mode gets its initial
  stack pointer before entering the monitor C runtime.
- `exception.S` implements exception vectors, register capture, and final
  ARM Linux entry.
- `console.c` implements shared rings, mailbox hints, boot-descriptor
  validation, and the wait loop.
- `linker.ld` places the monitor image at the guest IOVA base and bounds its
  image and BSS below the diagnostic marker. The architecture defines the
  [stack reservations and lifetime](../../docs/architecture/a9-boot-monitor.md#private-low-memory-ownership).

The monitor consumes the public boot and console definitions from
`../../include/uapi/ape_linux.h`.

## Build and inspect

```sh
make monitor
make -C guest/monitor disassemble
```

Artifacts are written under `build/guest/monitor/`; generated files are not
kept in this source directory.

## Verification

`apectl run-test` uses the monitor as a repeatable transport payload. The
guarded `tests/ape-hardware-stress.sh` exercises monitor readiness, event-copy
retry, full rings, stop/reopen, DMA-buf lifetime, and module removal. Lower
level handoff, exception, CPU, and timer/IRQ probes are described in
`../../diagnostic/README.md`.
