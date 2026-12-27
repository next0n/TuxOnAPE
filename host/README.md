<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Host Source Guide

<a id="host-components"></a>

The host subtree contains the APE Service implementation units, APE KMD, and
project-local NFS Server. The APE Service starts, controls, and connects one A9
Linux instance: `scripts/ape-linux` owns service policy and privileged host
setup, while the long-lived `apectl boot-linux` process owns the A9 session.

Design and implementation traceability for both processes is in the
[Host APE Service Architecture](../docs/architecture/ape-service.md#host-ape-service).
Hardware-facing behavior is in
[Host APE Kernel Driver Architecture — Dynamic Architecture](../docs/architecture/ape-kmd.md#dynamic-architecture).

## Source layout

Paths are relative to the repository root.

- `scripts/ape-linux` handles detached startup, readiness, runtime commands,
  network and NAT policy, optional NFS setup, and cleanup.
- `host/tools/` contains the `apectl` process, protocol helpers, and memory-only tests.
- `host/module/` contains the out-of-tree Host APE Kernel Driver.
- `host/unfs3/` contains the build support for the pinned local NFSv3 server.

## Focused source guides

- [apectl Source Guide](tools/README.md#apectl-source-guide)
- [Host APE Kernel Driver](module/README.md#ape-kmd)

## Build and focused checks

From the repository root:

```sh
make host
make check-host
```

Individual build targets are `host-module`, `host-tools`, and `unfs3`.
Generated files remain under `build/host/`. `check-host` runs the memory-only
console, network, lifecycle, services, crash, status, CLI, and
image-loader tests. Their intent and oracles are defined by
[Component Verification — APE Service Component Tests](../docs/verification/components.md#ape-service-component-tests).

Complete build instructions belong to
[Building and Configuration](../docs/guides/building.md#building-and-configuration).
Use [Operating the A9](../docs/guides/operating.md#operating-the-a9) for the
supported lifecycle and console workflow, and the
[Test Execution Guide](../tests/README.md#test-execution-guide) for guarded
hardware commands.

## UNFS3 source maintenance

Update the ref and its matching commit in `host/unfs3/version.env` together when
changing the UNFS3 pin. Build from the new pinned checkout with `make unfs3`
and run `make check-unfs3` to verify the project server configuration policy.
Update the pin summary in [Building and Configuration](../docs/guides/building.md#reproducibility-and-verification).
