<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Host NFS Server

The Host NFS Server is a pinned build of the external UNFS3 implementation.
It provides an optional NFSv3 export over the private host–guest link for a
development share or a guest root filesystem. TuxOnAPE integrates and
supervises the server but does not own its NFS protocol implementation.

## Static architecture

### Component context

```mermaid
flowchart LR
    Service[Host APE Service]
    Server[Host NFS Server<br/>UNFS3]
    Kernel[Guest Linux Kernel NFS client]
    Userspace[Guest Buildroot Userspace]

    Service -->|validated export and process lifecycle| Server
    Kernel <-->|NFSv3 direct root mount| Server
    Userspace -->|development or recovery mount policy| Kernel
```

### Interfaces

<!-- interface-index:start -->
| Exposed interface | Consumers | Purpose and traceability |
|---|---|---|
| <a id="interface-nfs-process"></a>UNFS3 command-line and process interface | Host APE Service | Start one validated export, check initial process liveness, and terminate it with the guest instance.<br/><em>Realized by:</em> [NFSv3 Export Service](#nfsv3-export-service) |
| <a id="interface-nfs-v3"></a>NFSv3 | Guest Linux Kernel or selected guest userspace | Serve a direct root filesystem, recovery root, or optional development share.<br/><em>Realized by:</em> [NFSv3 Export Service](#nfsv3-export-service) |
<!-- interface-index:end -->

### Project dependencies

<!-- project-dependency-index:start -->
| Provider | Required interfaces |
|---|---|
| [Host APE Service](ape-service.md#host-ape-service) | • [NFS export policy and process supervision](ape-service.md#interface-service-nfs-policy) — Supply a validated export path, private-link binding, and instance-owned process lifetime.<br/><em>Required by:</em> [NFSv3 Export Service](#nfsv3-export-service) |
<!-- project-dependency-index:end -->

### External dependencies

<!-- external-dependency-index -->

The ownership split around those interfaces is:

| Concern | Owner |
|---|---|
| NFSv3 protocol engine | Upstream UNFS3 |
| Source revision and host build wrapper | TuxOnAPE |
| Export-path validation and private-link restriction | Host APE Service |
| Startup, readiness, retained lifetime, and cleanup | Host APE Service |
| Guest mount or NFS-root policy | Selected Guest Userspace or Guest Linux Drivers |

UNFS3 is selected because it can export a project-selected directory without
changing persistent host NFS configuration. The server is exposed only on the
private APE link by default.

<a id="feature-map"></a>

## Dynamic architecture

### Interface-realizing features

#### NFSv3 export service

<!-- dynamic-contract: policy -->

The [NFS Server Lifecycle sequence](ape-service.md#nfs-server-lifecycle)
shows how the host starts and stops the export. The
[NFS-root boot sequence](system.md#nfs-root-boot) shows the mount handoff.

| Stage | Contract |
|---|---|
| Validate | The Host APE Service rejects a missing export directory or an invalid private-link configuration. |
| Start | The service validates the export file, launches UNFS3 on the private address, and records the PID and start time of the foreground process and verifies it has executed UNFS3 within a bounded startup check. It does not probe either RPC listener before releasing the boot gate. |
| Operate | Guest clients establish mount readiness on the private link using TCP NFS and MOUNT ports 3049 and 3050. If the server exits after startup, the launcher leaves the startup export configuration in the service snapshot and does not restart the server. |
| Stop | Instance cleanup terminates the server without editing persistent host export configuration. |

Invalid export configuration or a server exit during the startup check aborts
NFS-backed service setup.

UNFS3 performs file access, network service, and supervised execution through
the host's *filesystem / socket / process userspace ABIs*.

The [UNFS3 version pin](../../host/unfs3/version.env) selects the upstream
revision. The [host build wrapper](../../host/unfs3/build.sh) builds it out
of tree.
