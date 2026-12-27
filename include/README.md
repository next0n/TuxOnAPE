<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Shared ABI Headers

This directory contains the authoritative host/A9 binary-interface headers.
Their ownership, memory layout, publication ordering, reset generation, and
object-lifetime rules are documented in
[Host–Guest Shared ABI Architecture](../docs/architecture/shared-abi.md#hostguest-shared-abi).

## Header index

| Header | Contract |
|---|---|
| `uapi/ape_linux.h` | Host ioctl ABI, event bits, monitor console, boot descriptor, and early exception record |
| `ape_net.h` | Fixed-slot bidirectional Ethernet queues and link state |
| `ape_control.h` | Sequenced lifecycle commands and guest state |
| `ape_services.h` | Host time snapshot and entropy ring |
| `ape_crash.h` | Stable Linux oops/panic report |

Host userspace and the monitor include these files directly. Equivalent
definitions embedded in the guest-kernel patch series are checked by
`tests/check_abi.py`; do not edit only one copy.

## Verification

Run the static ABI and documentation checks from the repository root:

```sh
make check
```

The structure definitions and their adjacent Doxygen comments are the
authoritative field-level API reference. The architecture document explains
how those structures are combined into system transports and provides the canonical
[data structure catalog](../docs/architecture/shared-abi.md#data-structure-catalog).
