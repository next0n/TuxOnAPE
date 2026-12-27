<!-- SPDX-License-Identifier: BSD-3-Clause -->

# `apectl` Tests

These tests cover `apectl` and its helper units. System-level hardware
orchestration remains under the repository's top-level `tests/`.

The hardware-free tests exercise CLI option parsing and the console, network,
lifecycle, services, crash, device-notification, and Linux-image helpers. The
device test wraps device access and ioctls to force busy-mailbox retries and
verify channel-mask retention and reset cleanup. `make check-host` builds
and runs them without accessing APE hardware. The CLI test covers missing,
duplicate, disallowed, interspersed, and `--`-terminated options with
`POSIXLY_CORRECT` set, so behavior does not rely on GNU argument permutation.

The allocation-race, exported-object lifetime, and malformed-ioctl programs
are helpers for guarded hardware scripts. Build every helper with:

```sh
make host-test-tools
```

All binaries are written under `build/host/tools/`; the source directory
remains artifact-free.
