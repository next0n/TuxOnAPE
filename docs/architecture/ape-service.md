<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Host APE Service

The Host APE Service is the host-userspace component that manages one running
guest instance on the Cortex-A9. It supplies the operator interface, lifecycle
policy, image loader, console and network backends, and optional Host NFS Server
integration. Privileged hardware access is delegated to the separate Host APE
Kernel Driver. The remainder of this page calls it *the service*.

## Static architecture

The static view defines the service process boundary, owned resources,
and internal units. Cross-component feature behavior is described separately
under [Dynamic Architecture](#dynamic-architecture).

### Component context

This view places the service boundary between its operator-facing,
host-kernel, host-network, and A9-facing collaborators.

```mermaid
flowchart LR
    Operator[Operator]

    subgraph HostUserspace[Host userspace]
        subgraph Service[Host APE Service]
            Frontend[ape-linux<br/>service control and host integration]
            Worker[apectl<br/>guest session and transports]
            Frontend --> Worker
        end
        NFSD[Host NFS Server<br/>UNFS3]
    end

    subgraph HostKernel[Host Linux Kernel]
        KMD[Host APE Kernel Driver]
        Facilities[Standard Linux facilities]
    end

    Monitor[Guest Boot Monitor]
    Drivers[Guest Linux Kernel and project drivers]
    Userspace[Selected Guest Userspace]

    Operator -->|<i>ape-linux CLI</i>| Frontend
    Frontend -->|<i>UNFS3 process interface</i>| NFSD
    Worker <-->|<i>APE ioctl ABI, eventfd and dma-buf userspace ABIs</i>| KMD
    Worker <-->|<i>PTY, TUN/TAP and networking userspace APIs</i>| Facilities
    Worker <-->|<i>Host–Guest Shared ABI</i>| Monitor
    Worker <-->|<i>Host–Guest Shared ABI</i>| Drivers
    NFSD <-->|<i>NFSv3</i>| Drivers
    Userspace -->|mount policy| Drivers
```

The Host APE Service consumes the standard host facilities described by
[Linux Kernel — Kernel APIs and Userspace ABIs](linux-kernel.md#kernel-apis-and-userspace-abis). The
[Host NFS Server](host-nfs-server.md#host-nfs-server) remains a separately
supervised external process rather than an internal service unit.

### Interfaces

<!-- interface-index:start -->
| Exposed interface | Consumers | Purpose and traceability |
|---|---|---|
| <a id="interface-service-operator-control"></a>ape-linux CLI and service-control protocol | Operator | Start, inspect, attach to, restart, and stop a guest instance.<br/><em>Realized by:</em> [Boot and Image Handoff](#boot-and-image-handoff), [Privilege Boundary](#privilege-boundary), [Lifecycle Ownership](#lifecycle-ownership), [Reset, Reboot, and Shutdown](#reset-reboot-and-shutdown), [Runtime Observability](#runtime-observability) |
| <a id="interface-service-worker-start"></a>Worker startup and boot gate | ape-linux supervisor | Pass image and backend configuration to the worker and release the one-shot gate after backend preparation.<br/><em>Realized by:</em> [Boot and Image Handoff](#boot-and-image-handoff), [NFS-root Boot Policy](#nfs-root-boot-policy) |
| <a id="interface-service-worker-observation"></a>Worker status and metrics records | ape-linux supervisor and host observers | Publish worker identity, selected generation, lifecycle state, and runtime counters.<br/><em>Realized by:</em> [Boot and Image Handoff](#boot-and-image-handoff), [Reset, Reboot, and Shutdown](#reset-reboot-and-shutdown), [Runtime Observability](#runtime-observability) |
| <a id="interface-service-control-fifo"></a>Supervisor lifecycle control FIFO | Privileged ape-linux launcher | Submit stop and reboot to the retained supervisor for delivery to the worker.<br/><em>Realized by:</em> [Lifecycle Ownership](#lifecycle-ownership), [Reset, Reboot, and Shutdown](#reset-reboot-and-shutdown) |
| <a id="interface-service-console"></a>PTY endpoint and console log | Operator Terminal | Provide reconnectable guest interaction and persistent output.<br/><em>Realized by:</em> [Console Transport](#console-transport) |
| <a id="interface-service-boot-publication"></a>Boot images and descriptor publication | Guest Boot Monitor | Load and publish the selected guest images and validated boot descriptor.<br/><em>Required by:</em> [Guest Boot Monitor — Reset and Linux Handoff](a9-boot-monitor.md#reset-and-linux-handoff)<br/><em>Realized by:</em> [Boot and Image Handoff](#boot-and-image-handoff) |
| <a id="interface-service-transport-backends"></a>Host transport endpoints | Guest Boot Monitor and Guest Linux Drivers | Complete host-side notification, console, Ethernet, service, lifecycle, and crash handling.<br/><em>Required by:</em> [Guest Linux Drivers — Doorbell Dispatch](a9-linux.md#doorbell-dispatch), [Guest Boot Monitor — Early Console Flow](a9-boot-monitor.md#early-console-flow), [Guest Linux Drivers — Console Endpoint](a9-linux.md#console-endpoint), [Guest Linux Drivers — Ethernet Endpoint](a9-linux.md#ethernet-endpoint), [Guest Linux Drivers — Time and Entropy Services](a9-linux.md#time-and-entropy-services), [Guest Linux Drivers — Lifecycle Control](a9-linux.md#lifecycle-control), [Guest Linux Drivers — Crash Reporting](a9-linux.md#crash-reporting)<br/><em>Realized by:</em> [Doorbell Delivery](#doorbell-delivery), [Console Transport](#console-transport), [Ethernet Transport](#ethernet-transport), [Time and Entropy](#time-and-entropy), [Reset, Reboot, and Shutdown](#reset-reboot-and-shutdown), [Crash Reporting](#crash-reporting) |
| <a id="interface-service-guest-boot-policy"></a>Guest boot and mount policy | Guest Linux Drivers and selected guest userspace | Publish private-link, root-filesystem, and optional development-mount policy.<br/><em>Required by:</em> [Guest Buildroot Userspace — NFS Mount Flow](a9-userspace.md#nfs-mount-flow), [Guest Linux Drivers — Direct NFS-root Boot](a9-linux.md#direct-nfs-root-boot), [Guest Buildroot Userspace — Recovery NFS-root Handoff](a9-userspace.md#recovery-nfs-root-handoff), [Guest Ubuntu Userspace — Direct NFS-root Operation](ubuntu-userspace.md#direct-nfs-root-operation)<br/><em>Realized by:</em> [Boot and Image Handoff](#boot-and-image-handoff), [NFS-root Boot Policy](#nfs-root-boot-policy) |
| <a id="interface-service-nfs-policy"></a>NFS export policy and process supervision | Host NFS Server | Supply a validated export path, private-link binding, and instance-owned process lifetime.<br/><em>Required by:</em> [Host NFS Server — NFSv3 Export Service](host-nfs-server.md#nfsv3-export-service)<br/><em>Realized by:</em> [NFS Server Lifecycle](#nfs-server-lifecycle), [NFS-root Boot Policy](#nfs-root-boot-policy) |
<!-- interface-index:end -->

### Project dependencies

<!-- project-dependency-index:start -->
| Provider | Required interfaces |
|---|---|
| [Host APE Kernel Driver](ape-kmd.md#host-ape-kernel-driver) | • [Host control and shared-memory access](ape-kmd.md#interface-kmd-host-control) — Expose the APE ioctl ABI, A9 RAM dma-buf, and eventfd notification endpoint.<br/><em>Required by:</em> [A9 Memory Ownership](#a9-memory-ownership), [Boot and Image Handoff](#boot-and-image-handoff), [Clock Policy](#clock-policy), [Doorbell Delivery](#doorbell-delivery), [Console Transport](#console-transport), [Ethernet Transport](#ethernet-transport), [Time and Entropy](#time-and-entropy), [Reset, Reboot, and Shutdown](#reset-reboot-and-shutdown), [Crash Reporting](#crash-reporting), [Privilege Boundary](#privilege-boundary), [Lifecycle Ownership](#lifecycle-ownership), [Direct APE Diagnostics](#direct-ape-diagnostics), [Runtime Observability](#runtime-observability), [Linux Diagnostic Profile](#linux-diagnostic-profile) |
| [Host–Guest Shared ABI](shared-abi.md#hostguest-shared-abi) | • [Host control, boot, and early-diagnostics ABI](shared-abi.md#interface-abi-host-control) — Define host ioctls, event bits, the boot descriptor, monitor console, and early exception record.<br/><em>Required by:</em> [A9 Memory Ownership](#a9-memory-ownership), [Boot and Image Handoff](#boot-and-image-handoff), [Clock Policy](#clock-policy), [Doorbell Delivery](#doorbell-delivery), [Console Transport](#console-transport), [Runtime Observability](#runtime-observability)<br/><br/>• [Shared-memory layout and ownership ABI](shared-abi.md#interface-abi-memory-layout) — Reserve the low-memory protocol area, locate shared objects relative to the A9 allocation, and define field ownership and publication lifetimes.<br/><em>Required by:</em> [A9 Memory Ownership](#a9-memory-ownership), [Boot and Image Handoff](#boot-and-image-handoff), [Console Transport](#console-transport), [Ethernet Transport](#ethernet-transport), [Time and Entropy](#time-and-entropy), [Reset, Reboot, and Shutdown](#reset-reboot-and-shutdown), [Crash Reporting](#crash-reporting)<br/><br/>• [Ethernet transport ABI](shared-abi.md#interface-abi-ethernet) — Define fixed-slot bidirectional Ethernet queues and link state.<br/><em>Required by:</em> [Ethernet Transport](#ethernet-transport)<br/><br/>• [Time-and-entropy services ABI](shared-abi.md#interface-abi-services) — Define the host time snapshot and host-to-guest entropy ring.<br/><em>Required by:</em> [Time and Entropy](#time-and-entropy)<br/><br/>• [Lifecycle-control ABI](shared-abi.md#interface-abi-lifecycle) — Define sequenced poweroff commands and guest poweroff/restart state.<br/><em>Required by:</em> [Reset, Reboot, and Shutdown](#reset-reboot-and-shutdown)<br/><br/>• [Crash-report ABI](shared-abi.md#interface-abi-crash) — Define stable oops/panic metadata, registers, description, and printk tail.<br/><em>Required by:</em> [Crash Reporting](#crash-reporting) |
| [Guest Boot Monitor](a9-boot-monitor.md#guest-boot-monitor) | • [Monitor-ready, early-console, and early-crash publication](a9-boot-monitor.md#interface-monitor-publication) — Expose reset-stage progress and diagnostics through shared memory and mailbox hints.<br/><em>Required by:</em> [Direct APE Diagnostics](#direct-ape-diagnostics)<br/><br/>• [ARM zImage entry contract](a9-boot-monitor.md#interface-monitor-linux-handoff) — Transfer execution with the validated DTB and Linux register convention.<br/><em>Required by:</em> [Linux Diagnostic Profile](#linux-diagnostic-profile) |
| [Guest Linux Drivers](a9-linux.md#guest-linux-drivers) | • [HVC console and TTY endpoint](a9-linux.md#interface-linux-console) — Provide early and interactive console access over the shared byte rings.<br/><em>Required by:</em> [Linux Diagnostic Profile](#linux-diagnostic-profile) |
<!-- project-dependency-index:end -->

### External dependencies

<!-- external-dependency-index -->

<a id="runtime-structure"></a>

### Structure

The service is implemented by two cooperating processes with one service
lifecycle. Their executable names identify them throughout this component
view; they are internal processes, not separately deployed architectural
components:

- `scripts/ape-linux` owns the operator interface,
  detached supervision, readiness, privileged host setup, saved restart
  policy, network/NAT configuration, optional Host NFS Server, and final cleanup;
- `apectl boot-linux` exclusively owns `/dev/ape-linux`,
  the A9 allocation, image loading, shared protocols, PTY, optional TAP, and
  the runtime event loop.

The process boundary prevents `ape-linux` from directly manipulating
shared-memory protocols while allowing it to retain host policy and cleanup
ownership. `apectl` receives an immutable session policy at launch and
remains the sole owner of hardware-facing descriptors until shutdown.

```mermaid
flowchart TB
    Operator[Operator]
    Frontend[ape-linux<br/>service control and host integration]
    CLI[apectl command dispatch]
    Session[ape_session coordinator]
    Resources[device, image, terminal and TAP units]
    Protocols[console, network, control, services and crash units]
    KMD[Host APE Kernel Driver]
    Host[Host OS resources]
    A9[Guest Software]

    Operator --> Frontend --> CLI --> Session
    Session --> Resources
    Session --> Protocols
    Resources <--> KMD
    Resources <--> Host
    Protocols <--> A9
```

#### `ape-linux` internals

[`parse_start()`](../implementation/ape-linux.md#parse_start) constructs policy,
[`start_guest()`](../implementation/ape-linux.md#start_guest) creates the
detached service process, and
[`serve_guest()`](../implementation/ape-linux.md#serve_guest) supervises
`apectl` and coordinates readiness. Their inputs, results, and ownership rules
are collected in the
[ape-linux Commands and Functions](../implementation/ape-linux.md#ape-linux-commands-and-functions).

#### `apectl` internals

The `apectl` process keeps dependencies directed toward small resource and
protocol units:

| Unit | Responsibility |
|---|---|
| `ape_session` | single lifecycle and event-loop coordinator |
| `ape_device` | driver fd, dma-buf, eventfd, boot/reset and doorbells |
| `linux_image` | image validation, placement and DT mutation |
| `ape_terminal` / `ape_console` | PTY, raw log and shared byte rings |
| `ape_tap` / `ape_net` | TAP ownership and fixed-slot Ethernet queues |
| `ape_control` | sequenced poweroff and restart protocol |
| `ape_services` | host time snapshot and entropy production |
| `ape_crash` / `ape_crash_log` | stable snapshot and bounded persistence |
| `ape_metrics` | validated shared/device activity snapshot and atomic publication |
| `ape_diagnostics` | bounded direct diagnostic commands using `ape_linux_info` and `ape_linux_reg_read` outside a service session |

`apectl.c` parses and dispatches commands but owns no long-lived guest state.
In the reference implementation, `ape_session` keeps resources that survive
reset in session state. Generation state owns protocol views and shutdown sequences
rebuilt for each boot, and a small image-policy value object carries immutable
loader inputs. `ape_session_run()` combines the units above and remains the
only code that combines pending notification bits into hardware doorbells.
Host helper APIs follow the userspace convention of returning `-1` with
`errno` set; the internal DT mutation helper alone retains libfdt's native
error namespace, which the image-loader boundary translates before returning.

#### Development diagnostics scope

[Direct APE Diagnostics](#direct-ape-diagnostics) describes the `apectl`
commands used for development and verification outside a supervised session.

<a id="runtime-objects-and-event-loop"></a>

#### Runtime objects

One `apectl` process owns the control fd, A9 allocation and dma-buf mapping, eventfd,
shared-channel handles, PTY master and keeper, optional TAP descriptor, image
set, and shared generation. See [Lifecycle ownership](#lifecycle-ownership)
for what happens when these objects are released.

| Process boundary | Contract |
|---|---|
| Supervisor to worker | [Boot gate and explicit image inputs](../implementation/diagnostics.md#apectl-diagnostic-commands) |
| Worker to supervisor and observers | [Worker status](../implementation/ape-linux.md#apectl-status-contract) and [runtime metrics](../implementation/ape-linux.md#show_status) |
| Launcher to supervisor | [Control FIFO and delivery](../implementation/ape-linux.md#request_control) |

The [Architecture — Deployment View](system.md#deployment-view) owns
cross-component deployment. [Shared ABI — Shared-memory Map](shared-abi.md#shared-memory-map)
owns the binary contracts. Source layout, build, and test commands remain in
the [Host Source Guide](../../host/README.md#host-source-guide).

<a id="feature-map"></a>

## Dynamic architecture

The dynamic view describes each service feature through both service
processes and links onward to implementation and component verification.

### Interface-realizing features

#### Boot and image handoff

The supervisor opens the one-shot worker boot gate after the requested
backends are ready. The gate and explicit image inputs form the startup
contract for any compatible frontend.

The `ape-linux` process turns one foreground operator request into a detached,
readiness-aware service. The selected profile determines the root filesystem
and host network defaults before launch.

| `start` profile | Root filesystem and boot path | Default TAP | Default outbound NAT |
|---|---|---|---|
| `buildroot` or omitted | Buildroot initramfs | `ape0` | Requested when TAP is enabled |
| `buildroot` with `--nfs-root DIR` | Recovery initramfs hands off to the exported directory | `ape0` | Requested |
| `ubuntu` | Kernel mounts the prepared Ubuntu NFS root directly | `ape0` | Requested |
| `diagnostic` | Built-in diagnostic command prompt from the diagnostic initramfs | None | Off |
| Initramfs path | Operator-provided archive passed to the guest kernel | None | Off |

`--tap NAME` selects a TAP. `--share DIR` enables a TAP if needed and is
mutually exclusive with NFS root. Ubuntu always needs networking and selects
its own root export. Explicit `--nfs-root` is valid only with Buildroot.
Resolve export aliases without changing pathname bytes, then reject unsupported
characters in the resolved path. The path passed to the NFS server must name
the directory selected by the operator or the Ubuntu profile.
`--no-network` conflicts with an explicit TAP, NAT, or NFS. `--uplink NAME`
requests NAT, which requires a TAP. `--no-nat` keeps the chosen link private
and conflicts with `--nat` or `--uplink`. If NAT cannot be configured, the
service reports the fallback to a private link after successful rollback. If rollback fails, startup fails with reset still asserted. Missing images, invalid image
placement, and unusable export paths fail before the guest boots. The CLI
resolves defaults and saved records decode their recorded choices. Both
paths validate the same resolved policy. On restart, complete policy and
image preflight before stopping the current service. Normalize decimal rates
to remove leading zeros. Explicit A9 and APE rates must be positive, while
an explicit EMC floor may be zero. All fit the host module's unsigned rate
type. An explicit A9 rate must yield an integral timer rate that fits the
guest Device Tree cell. The KMD separately qualifies the requested rates
against the clock tree.

Follow startup by phase. The boot gate marks when `apectl` can release reset.

- [Validate and launch](#validate-and-launch)
- [Prepare backends and open the boot gate](#prepare-backends-and-open-the-boot-gate)
- [Release reset and report readiness](#release-reset-and-report-readiness)

##### Validate and launch

```mermaid
sequenceDiagram
    actor Operator
    participant Frontend as ape-linux command
    participant Service as ape-linux service process
    participant Session as apectl

    Operator->>Frontend: start profile with immutable policy<br/><i>ape-linux CLI — start</i>
    Frontend->>Frontend: parse and select start options<br/><i>Host APE Service shell API — parse_start()</i>
    Frontend->>Frontend: validate paths, resource policy, and images<br/><i>Host APE Service shell API — start_guest(), including apectl check-image</i>
    Frontend->>Service: spawn retained service process<br/><i>POSIX process ABI — execute ape-linux _serve with immutable arguments</i>
    Service->>Service: prepare owned runtime directory<br/><i>Host APE Service shell API — prepare_runtime_dir()</i>
    Service->>Session: start owned guest session<br/><i>POSIX process ABI — execute apectl boot-linux with immutable arguments</i>
```

The detached service owns the runtime directory and has started `apectl` with
the validated policy. The foreground command waits for the startup result
while the A9 remains in reset. Invalid options or images, an invalid DTB, or
insufficient requested RAM fail preflight. A failed KMD load or other service
prerequisite aborts startup before reset release and may leave no worker record.

##### Prepare backends and open the boot gate

```mermaid
sequenceDiagram
    participant Service as ape-linux service process
    participant Session as apectl
    participant KMD as Host APE Kernel Driver
    participant Kernel as Host Linux Kernel

    par Worker validates images and prepares its backends
        Session->>Session: validate required allocation<br/><i>Host APE Service C API — ape_linux_image_required_size()</i>
        Session->>KMD: acquire exclusive device ownership<br/><i>open(2) — open("/dev/ape-linux", O_RDWR | O_CLOEXEC)</i>
        Session->>KMD: check ABI capabilities and read the expected timer rate<br/><i>ioctl(2) — APE_LINUX_IOC_GET_INFO</i>
        Session->>KMD: allocate A9 RAM<br/><i>ioctl(2) — APE_LINUX_IOC_ALLOC_RAM</i>
        KMD-->>Session: return dma-buf handle and A9 IOVA<br/><i>ioctl(2) — struct ape_linux_alloc_ram</i>
        Session->>Kernel: map exported guest allocation<br/><i>dma-buf API and userspace ABI — mmap()</i>
        Session->>Session: load images and bind control, services and crash channels<br/><i>Host APE Service C API — ape_linux_prepare_shared() and ape_linux_image_load()</i>
        opt TAP requested
            Session->>Kernel: create TAP endpoint<br/><i>TUN/TAP userspace API — TUNSETIFF</i>
        end
        Session->>Session: set up event delivery before boot<br/><i>Host APE Service C API — ape_device_enable_events()</i>
        Session->>Kernel: create notification counter<br/><i>eventfd API and userspace ABI — eventfd()</i>
        Session->>KMD: register eventfd<br/><i>ioctl(2) — APE_LINUX_IOC_SET_EVENTFD</i>
        Session-->>Service: publish backends-ready and wait at boot gate<br/><i>Host APE Service process protocol — backends-ready marker and start gate</i>
    and service prepares lifecycle control
        Service->>Service: create control endpoint after spawning apectl<br/><i>Host APE Service control protocol — start_control()</i>
    end
    Service->>Service: observe the live worker in backends-ready<br/><i>Host APE Service shell API — worker_is_in_state()</i>
    opt TAP requested
        Service->>Kernel: configure TAP MTU, address, and link state<br/><i>iproute2 and iptables CLIs — ip link and ip address</i>
        Note over Service: TAP setup failure aborts before reset release
    end
    Service->>Service: start and check the optional NFS service<br/><i>Host APE Service shell API — start_nfs_share()</i>
    Note over Service: Requested NFS startup failure aborts before reset release
    opt NAT requested
        Service->>Kernel: attempt forwarding and NAT setup<br/><i>iproute2 and iptables CLIs — ip route and iptables MASQUERADE rules</i>
        Note over Service: Continue without NAT only if rollback succeeds
    end
    Service->>Session: release boot gate<br/><i>Host APE Service process protocol — start-gate file</i>
```

With reset still asserted, load the images, then initialize and attach
lifecycle control, time and entropy, and crash reporting in that order.
All three use the same nonzero generation. Prepare Ethernet separately
through `ape_tap_create()`. Any load, initialization or attachment error
aborts startup before the worker can publish `backends-ready`.

The guest images and shared state are ready, and the required host backends
have passed their startup checks. Opening the gate permits the boot ioctl.
An open, allocation, mapping, or backend failure during `initializing` makes
the worker publish `failed` and unwind acquired resources. A failed required
host check keeps the gate closed and ends the waiting worker. If the gate
never opens, `apectl` fails and cleans up after a 30-second wait without
releasing reset.

##### Release reset and report readiness

```mermaid
sequenceDiagram
    participant Service as ape-linux service process
    participant Session as apectl
    participant KMD as Host APE Kernel Driver
    participant Kernel as Host Linux Kernel
    participant Monitor as Guest Boot Monitor

    Session->>KMD: release A9 reset<br/><i>ioctl(2) — APE_LINUX_IOC_BOOT</i>
    Session->>Session: wait up to two seconds for readiness and reject monitor failure<br/><i>Host APE Service C API — ape_device_wait_monitor()</i>
    Monitor-->>KMD: send monitor-readiness hint<br/><i>Host–Guest Shared ABI — APE_LINUX_MBOX_MONITOR_READY</i>
    KMD-->>Session: wake for pending event<br/><i>eventfd API and userspace ABI — poll(POLLIN) on registered eventfd</i>
    Session->>Kernel: drain notification counter<br/><i>eventfd API and userspace ABI — read(eventfd, count, sizeof count)</i>
    Session->>KMD: read event snapshot and check for monitor failure<br/><i>ioctl(2) — APE_LINUX_IOC_GET_EVENT</i>
    Session->>Session: bind console and expose PTY link<br/><i>Host APE Service C API — ape_terminal_bind() and ape_terminal_open_frontend()</i>
    par Worker finishes initial capture
        Session->>Session: capture console output and publish running generation<br/><i>Host APE Service C API — ape_terminal_capture() and ape_status_publish()</i>
    and Service observes PTY link
        Service->>Service: publish service PID in readiness file<br/><i>Host APE Service process protocol — readiness file</i>
    end
```

An acquired compatible console READY publication establishes monitor readiness.
The worker checks it on eventfd wakeups and at bounded polling intervals.
A monitor crash hint or committed diagnostic failure takes precedence over
shared readiness.
An unsuccessful BOOT ioctl leaves reset confirmation uncertain. The device
adapter must issue STOP and obtain confirmation before treating the A9 as
quiescent. It retries STOP after a failed STOP and skips the ioctl only when
reset is already confirmed.
On monitor failure or expiry of the two-second readiness wait, `apectl` reports
the available monitor diagnostics, attempts reset, and publishes `failed`.
The same reporting path handles a failed retained reboot. It first validates
the committed exception record and then falls back to a committed descriptor
rejection according to the [early diagnostics ABI](shared-abi.md#boot-and-early-diagnostics-structures).

The two branches can finish in either order. The foreground holds an
exclusive lock on the request lease and checks that its launched service
and current worker are ready before authorizing commitment. The supervisor
checks the lease before opening the boot gate and again when accepting the
commit request. Losing the lease before acceptance triggers cleanup,
including when process inspection is unavailable. Acceptance binds the
supervisor to attempt policy publication. Failed publication unwinds startup
and preserves the old policy. Successful exact-path replacement commits the
new policy. The supervisor then attempts acknowledgement. If delivery fails,
the guest stays up and the caller can check service status.
`start` rejects an existing service and leaves its configuration intact.
Guest login and SSH readiness follow independently.

```mermaid
sequenceDiagram
    participant Caller as Foreground ape-linux
    participant Service as Detached ape-linux
    Caller->>Service: launch with an exclusive startup lease<br/><i>POSIX process ABI — setsid and flock</i>
    Service->>Service: check lease and establish control FIFO reader before boot
    Service-->>Caller: publish candidate readiness<br/><i>Host APE Service process protocol — readiness file</i>
    alt Lease remains held and caller verifies readiness
        Caller->>Service: authorize startup commitment<br/><i>Host APE Service process protocol — startup commit marker</i>
        alt Exact-path policy replacement succeeds
            Service->>Service: commit new restart policy
            Service-->>Caller: attempt acknowledgement<br/><i>Host APE Service process protocol — startup committed marker</i>
        else Policy publication fails
            Service->>Service: keep the previous policy and unwind
        end
    else Foreground disappears before acceptance
        Service->>Service: cancel startup and clean owned resources
    end
```

##### Guest image and Device Tree contract

Both the offline size check and online loader bound the image against the
32-bit A9 aperture. The online loader checks the actual allocation and file
lengths again. Input files are trusted, readable regular files that must
remain unchanged for the run, including retained reboot. The supplied DTB
must describe the tracked Tegra X1 A9 topology, including fixed phandles,
interrupts, clocks and reserved protocol windows. Structural validation
does not authenticate that topology. A failed load can leave partial image
or DT bytes, but once mutation starts the old descriptor is invalidated and
no new READY state is published. Reset stays asserted until a complete load.

The image loader owns the complete A9 allocation layout before reset release.
It validates the source images and requested capacity before opening the APE
device, then repeats the layout checks against the actual allocation and IOVA
returned by the driver. All addresses passed to the monitor are 32-bit A9
IOVAs inside that allocation.

###### Image placement

Stock Linux profiles require allocation base `0x80000000` and a complete monitor vector table. The loader checks the actual staged DTB length. Raw diagnostic commands may use other bases when their payload supports them.

The constants in `include/uapi/ape_linux.h` define the stable control and image
locations; the loader applies the following policy:

| Allocation-relative location | Content and constraint |
|---:|---|
| `0x00000000` | Guest Boot Monitor. The stock image and BSS must end at or before offset `0x00000f00`, where the diagnostic marker begins. |
| `0x00001000` onward | Fixed shared objects described by the [Shared-memory Map](shared-abi.md#shared-memory-map). |
| `0x01000000` onward | RAM advertised to Guest Linux; the complete low 16 MiB remains reserved. |
| `0x02000000` | ARM zImage. The image must contain magic `0x016f2818` at offset `0x24` and end before the DTB region. |
| `0x08000000` | Writable DTB staging region. The source DTB is at most 64 KiB; the loader reserves its size plus 64 KiB mutation slack, rounded to 64 KiB. |
| first 2 MiB boundary after the DTB capacity | Optional initramfs. Absence is represented by zero addresses and removal of initrd DT properties. |

The smallest accepted boot allocation is 160 MiB. A larger initramfs raises
the calculated minimum to its aligned end. The requested allocation must
contain every region, fit wholly in one 32-bit address window, and remain
within the Host APE Kernel Driver's allocation policy. Images are rejected for
overflow, overlap, truncation, malformed DT data, or an invalid zImage before
the A9 can execute.

###### Device Tree mutation

The loader preserves the device identities and interrupt topology in the
[Guest Device Tree bindings](a9-linux.md#guest-device-tree-bindings).

The source DTB must use one 32-bit root address cell and one 32-bit root size
cell, contain a `device_type = "memory"` node, and describe an
`arm,cortex-a9-global-timer` whose clock phandle resolves to a writable clock
node. The loader expands and packs a private copy, applying these mutations:

| DT location | Published value |
|---|---|
| memory-node `reg` | A9 IOVA base plus 16 MiB, and allocation size minus 16 MiB. |
| global-timer clock `clock-frequency` | Divided timer rate read back from the Host APE Kernel Driver for this boot. |
| `/chosen/bootargs` | Selected nonempty command line; otherwise the source DT value remains in force. |
| `/chosen/tuxonape,nfs-export` | Optional NUL-terminated absolute development-share export path; removed when disabled. |
| `/chosen/tuxonape,nfs-root` | NUL-terminated absolute export path for either NFS-root profile; removed for local initramfs. The Buildroot recovery init consumes this property. Ubuntu publishes it for observation and uses `nfsroot=` and `ip=` for the mount. |
| `/chosen/linux,initrd-start` and `linux,initrd-end` | Optional initramfs A9 IOVA range; both properties are removed when no initramfs is selected. |
| DT memory reservation | Allocation base and the complete low 16 MiB control/transport area. |

The Buildroot profile normally supplies its self-contained initramfs. An
explicit Buildroot `--nfs-root` request instead supplies the generated recovery
initramfs and publishes `tuxonape,nfs-root`. The Ubuntu profile supplies no
initramfs or recovery property; it replaces `bootargs` with the `hvc0`
console/earlycon settings, static private-link IP configuration,
`root=/dev/nfs`, and the fixed-port NFSv3/TCP root-mount options. A development
share and an NFS root are mutually exclusive.

###### Boot-descriptor publication

After all image copies and DT mutations succeed, the loader zero-initializes
`ape_linux_boot_desc` at offset `0x00002000` and fills its ABI identity,
allocation, image ranges, Linux flag, and `machine_type = 0xffffffff`. It
publishes `APE_LINUX_BOOT_READY` only after a full memory barrier, followed by
another full barrier before boot control returns to the session coordinator.
The monitor therefore cannot observe a ready descriptor whose image or DT
contents are still being constructed. Each retained reboot reloads the images
and republishes a fresh descriptor for the new shared generation.

##### Startup records

| Runtime object | Access and format | Contract |
|---|---|---|
| `/run/tuxonape/ready` | Mode `0644`; one service PID, published last. | Host-side readiness marker. It is valid only when the PID identifies the live detached service and `worker.status` identifies its live `apectl` in `running`. |
| `/run/tuxonape/boot-ready` | Root-owned, one-shot presence gate. | `apectl` may publish `backends-ready` but must not release A9 reset until the service has configured requested TAP and NFS dependencies and creates the gate. |

#### Doorbell delivery

`ape-linux` does not handle mailbox traffic. `apectl` receives KMD eventfd
hints, immediately handles monitor and crash states, and rescans console,
network, lifecycle, services, and crash pages during normal loop progress.
Protocol helpers never ring independently; they return pending event bits to
the session coordinator, preserving one owner for ordering and error handling.

```mermaid
sequenceDiagram
    participant Guest as Guest Software
    participant KMD as Host APE Kernel Driver
    participant Worker as apectl

    Guest->>Worker: publish authoritative state<br/><i>Host–Guest Shared ABI — channel indices, sequences, and state</i>
    KMD-->>Worker: wake event loop<br/><i>eventfd API and userspace ABI — registered eventfd counter</i>
    Worker->>KMD: take pending event mask<br/><i>ioctl(2) — APE_LINUX_IOC_GET_EVENT</i>
    Worker->>Worker: rescan indicated shared objects<br/><i>Host APE Service C API — console, network, control, services, and crash helpers</i>
    Worker->>Guest: publish updated shared state<br/><i>Host–Guest Shared ABI — consumer indices and acknowledgements</i>
    Worker->>KMD: kick combined pending event bits<br/><i>ioctl(2) — APE_LINUX_IOC_KICK</i>
    opt mailbox busy
        KMD-->>Worker: no new channel bits delivered<br/><i>ioctl(2) — EBUSY</i>
        Worker->>Worker: Retain and merge unsent bits, cap poll sleep at 1 ms
        loop until accepted, error, or generation stop
            Worker->>Worker: retry pending hints before the next poll<br/><i>Host APE Service C API — ape_device_flush_kicks()</i>
            Worker->>KMD: retry retained channel mask<br/><i>ioctl(2) — APE_LINUX_IOC_KICK</i>
        end
    end
    Note right of Worker: Normal loop progress also rescans authoritative state
```

##### Runtime event loop

After the guest kernel advertises interrupt readiness, `apectl` blocks in `poll()`
on eventfd, PTY, TAP, and PTY-watch descriptors. Each wake drains available
work across all transports. Full rings apply backpressure by suppressing input
readiness until the consumer publishes space. Doorbells are coalescible hints;
the event loop always treats shared state as authoritative. If `KICK` returns
`EBUSY`, `ape_device_kick()` retains the unsent channel bits and merges later
requests into that mask. Before sleeping, the event loop calls
`ape_device_flush_kicks()`; while the mailbox remains busy it caps the sleep at
1 ms and retries without needing another guest notification. Successful delivery
clears the mask; successful stop discards it before another guest generation.
Mailbox consumption itself does not wake the host, so an occupied mailbox
cannot safely stand in for a new notification naming different channels.
The 1 ms retry ends once the mask is empty. The event loop still rescans
shared state after up to 20 ms idle before guest console IRQ readiness, or
after up to one second during normal Linux operation. Shutdown uses a 100 ms
idle wait while the poweroff request is pending.

#### Console transport

The managed console keeps a bounded diagnostic capture independently of the
live PTY. Retained bytes preserve their original representation and order.
Retention covers bounded recent output. Rotation and capture failures can
leave gaps in the history. A capture failure must leave the PTY and
shared-ring delivery active. The reference implementation rotates at 8 MiB,
writes later bytes to the active file, and retains one previous file.

The [APE Service component tests](../verification/components.md#ape-service-component-tests)
check PTY reattachment, byte preservation and file rotation. The file test
checks that capture continues in the new file without changing the order of
bytes. On-target follow behavior depends on the operator's log reader.

`apectl` owns the shared console attachment, raw log,
bounded and intentionally lossy disconnected-terminal backlog, PTY master,
PTY keeper, and stable convenience link. `ape-linux` only provides the
optional named `screen` attachment in the invoking user’s session. The frontend prunes dead entries when attaching.

The worker offers captured bytes to the diagnostic sink independently of
PTY attachment. The reference PTY presentation queue discards its 1 MiB
backlog when it cannot reserve space and retries with the newly captured
chunk. Dropping presentation backlog does not disable diagnostic capture.
A client can leave the PTY slave
exclusive after closing it. The service watches for slave close events and
clears stale exclusivity with `TIOCNXCL` so a new client can attach.
PTY input is stopped while the
host-to-A9 ring is full and resumes only after the guest publishes space.

```mermaid
sequenceDiagram
    actor Terminal as Operator Terminal
    box Host APE Service
        participant Frontend as ape-linux
        participant Worker as apectl
    end
    participant Kernel as Host Linux Kernel
    participant KMD as Host APE Kernel Driver
    participant A9 as Guest Boot Monitor or Guest Linux Drivers

    Note over Frontend,Worker: apectl retains the PTY across terminal attachments
    A9->>Worker: publish output<br/><i>Host–Guest Shared ABI — ape_linux_console_shared.rx_*</i>
    KMD-->>Worker: wake for pending notification<br/><i>eventfd API and userspace ABI — poll(POLLIN) on registered eventfd</i>
    Worker->>KMD: read console event mask<br/><i>ioctl(2) — APE_LINUX_IOC_GET_EVENT</i>
    Worker->>Worker: rescan and capture output<br/><i>Host APE Service C API — ape_terminal_capture()</i>
    Worker->>Kernel: write PTY output<br/><i>TTY, HVC, and PTY APIs — PTY master write()</i>
    Kernel-->>Terminal: deliver terminal output<br/><i>TTY, HVC, and PTY APIs — PTY slave read()</i>
    Terminal->>Kernel: submit terminal input<br/><i>TTY, HVC, and PTY APIs — PTY slave write()</i>
    Kernel->>Worker: return PTY input<br/><i>TTY, HVC, and PTY APIs — PTY master read()</i>
    Worker->>A9: publish input<br/><i>Host–Guest Shared ABI — ape_linux_console_shared.tx_*</i>
    Worker->>KMD: request input doorbell<br/><i>ioctl(2) — APE_LINUX_IOC_KICK</i>
```

##### Console attachment

| Runtime object | Access and format | Contract |
|---|---|---|
| `/run/tuxonape/ape-console` | Invoking-user-accessible symbolic link to the retained PTY slave. | Reconnectable terminal endpoint. Removing an attachment or a named `screen` session does not destroy the PTY, controller, or guest. |

#### Ethernet transport

When the transport reports [FAILED](shared-abi.md#ethernet-queue-and-status-publication),
the host drops any receive frame still staged for TAP. A frame already
written to the host network is outside the channel's ownership. A running
session with configured TAP treats a fatal channel failure as a session
failure and attempts reset-safe cleanup. A session with no TAP has no
active Ethernet backend. The [APE Service component tests](../verification/components.md#ape-service-component-tests)
exercise peer failure with a staged frame through the worker's failed exit
after confirmed reset.

`apectl` owns the TAP descriptor and fixed-slot Ethernet data
plane. `ape-linux` waits for TAP readiness, then applies the selected private
address, route, forwarding, and narrowly scoped NAT policy. Cleanup removes
only network state created by that service instance.

The TAP adapter forwards guest frames to the host and stages host frames
in available guest receive slots. It stops polling TAP input while that
ring is full. The adapter owns descriptor polling and forwarding. The
Ethernet endpoint owns shared status, counters, descriptor validation,
and the ordering used to transfer slots. The implementation interfaces for
both units are listed in this feature's traceability.

TAP setup publishes host ready and link up. The host queues frames only
while the guest is ready, neither endpoint has failed, and a receive slot is
available. A retained reboot clears the old ring state and reattaches the
existing TAP to the new generation. A fatal TAP I/O or ring error ends the
session and attempts to publish transport failure to the guest before reset.
Optional NAT setup failure instead leaves the private link usable.

```mermaid
sequenceDiagram
    participant Guest as Guest Linux Drivers - ape_net
    participant Frontend as ape-linux
    participant Worker as apectl
    participant Kernel as Host Linux Kernel
    participant KMD as Host APE Kernel Driver

    Frontend->>Kernel: configure private link and optional NAT<br/><i>iproute2 and iptables CLIs — ip address, ip route, and iptables MASQUERADE rules</i>
    Guest->>Worker: publish transmit slots<br/><i>Host–Guest Shared ABI — ape_net_shared.tx_producer.value</i>
    Worker->>Guest: copy frames and release transmit slots<br/><i>Host–Guest Shared ABI — ape_net_shared.tx_consumer.value</i>
    Worker->>Kernel: attempt to write buffered frame to TAP<br/><i>TUN/TAP userspace API — TAP write()</i>
    opt write returns EAGAIN or EINTR
        Worker->>Worker: retain the buffered frame for retry
    end
    Worker->>KMD: notify released guest transmit space<br/><i>ioctl(2) — APE_LINUX_IOC_KICK</i>
    alt guest receive slot available
        Kernel-->>Worker: deliver host frame<br/><i>TUN/TAP userspace API — TAP read()</i>
        Worker->>Guest: publish frame in receive slot<br/><i>Host–Guest Shared ABI — ape_net_shared.rx_producer.value</i>
        Worker->>KMD: request network doorbell<br/><i>ioctl(2) — APE_LINUX_IOC_KICK</i>
    else receive ring full
        Worker->>Worker: remove TAP read readiness<br/><i>Host APE Service C API — ape_tap_poll_events()</i>
        Guest->>Worker: publish receive space<br/><i>Host–Guest Shared ABI — ape_net_shared.rx_consumer.value</i>
        Worker->>Worker: restore TAP read readiness<br/><i>Host APE Service C API — ape_tap_poll_events()</i>
    end
```

Managed TAP creation requires an unused interface name. A failed MTU, address,
or link-up command keeps the boot gate closed. Optional NAT failure can leave
a host-only link when rollback succeeds. Status then reports NAT as requested
but inactive. Incomplete rollback aborts startup. Incomplete teardown is
reported as a failure and attempts to persist the remaining rule and forwarding ownership
in `/run/tuxonape/nat-cleanup.state` for a subsequent stop. Startup
uses the rollback result directly. Failed persistence cannot authorize
boot when cleanup remains incomplete.

##### NAT setup and rollback

Catchable stop requests are deferred across forwarding changes, rule
insertion, and rollback until ownership is correct or remaining recovery
state has been saved. A successful chain query must return a recognizable
listing of the expected chain before an absent rule can be inferred.
External firewall managers must serialize changes to the rules and IPv4
forwarding state owned by the service during this transaction.
An unreadable, malformed, or truncated recovery record authorizes no cleanup
and is preserved for operator inspection.


```mermaid
sequenceDiagram
    participant Service as ape-linux
    participant Host as Host Linux networking
    Service->>Host: validate uplink and inspect rule state<br/><i>iproute2 and iptables CLIs — ip link and iptables -C and -S</i>
    loop Forwarding, outbound accept, established inbound accept, masquerade
        Service->>Host: apply missing forwarding or firewall change<br/><i>iproute2 and iptables CLIs — iptables -I and -A for rule changes</i>
        Service->>Service: record ownership of each successful change
    end
    alt setup and ownership records succeed
        Service->>Service: report NAT active
    else setup fails after a host change
        Service->>Host: delete owned rules in reverse order<br/><i>iproute2 and iptables CLIs — iptables -D</i>
        alt rollback and record cleanup succeed
            Service->>Service: allow private-link fallback
        else incomplete cleanup
            Service->>Service: keep boot gate closed and report unresolved ownership
        end
    else NAT unavailable before any change
        Service->>Service: allow private-link fallback
    end
```

The launcher enables IPv4 forwarding through procfs before installing rules
and restores the previous disabled state after rule removal if it owns that change.
The outbound rule is scoped to the guest subnet from TAP to the uplink.
The return rule permits established or related traffic back to that subnet.
Masquerade applies to the guest subnet leaving that uplink. Existing
matching rules and forwarding that was already enabled are outside service
ownership. The service treats the rule as absent only when the rule check
returns a known no-match diagnostic in the C locale and the readable chain
listing confirms the rule is absent. Legacy iptables uses an ambiguous
diagnostic, so the listing is also checked for an existing matching rule. Inspection failure triggers
rollback rather than adding a rule or treating an owned rule as gone. If rollback completes, the private link may still boot.

#### Time and entropy

The timestamp writer orders the odd sequence before the payload stores and
publishes the even sequence after the complete payload. The guest accepts only
matching even sequence samples around its reads.

```mermaid
sequenceDiagram
    participant Kernel as Host Linux Kernel
    participant Worker as apectl
    participant Shared as Services Shared Page
    participant Guest as Guest Linux Drivers
    participant KMD as Host APE Kernel Driver

    Worker->>Kernel: sample host clocks<br/><i>POSIX clock API — clock_gettime()</i>
    Worker->>Shared: publish time snapshot<br/><i>Host–Guest Shared ABI — ape_services_shared time fields</i>
    Guest->>Shared: read stable time snapshot<br/><i>Host–Guest Shared ABI — ape_services_shared.time_sequence</i>
    Guest->>Shared: consume entropy and publish free space<br/><i>Host–Guest Shared ABI — entropy consumer index</i>
    Worker->>Shared: inspect ring indices on each runtime pass<br/><i>Host–Guest Shared ABI — entropy producer and consumer indices</i>
    opt free entropy slots
        Worker->>Kernel: obtain random bytes<br/><i>getrandom API — getrandom()</i>
        Worker->>Shared: fill available entropy slots<br/><i>Host–Guest Shared ABI — entropy producer index</i>
        Worker->>KMD: request services doorbell after publishing bytes<br/><i>ioctl(2) — APE_LINUX_IOC_KICK</i>
    end
```

`apectl` initializes the versioned services page, refreshes its
sequence-protected host clock snapshot, and fills entropy-ring space exposed by
A9 consumption. `ape-linux` has no protocol role. The entropy producer asks
the session coordinator for one services doorbell only when it publishes new
bytes. The host uses blocking `getrandom()` and retries `EINTR`. Host RNG
initialization is a prerequisite for runtime progress. A permanent RNG or
transport error fails the worker and triggers reset-safe teardown. Guest
blocking entropy calls have no independent refill deadline.

#### Privilege boundary

The service assumes a shared host PID namespace and a readable procfs for
controller ownership checks. A failed identity observation is unknown and
cannot justify taking ownership or signaling a PID. Catchable cancellation
is deferred across spawning owned children and inserting a module until they
are recorded. Abrupt host or process loss can leave resources for a later
privileged stop. Do not remove ownership records to bypass that recovery.

```mermaid
sequenceDiagram
    actor User as Invoking User
    participant Frontend as ape-linux
    participant Worker as apectl
    participant Runtime as Unprivileged Observation Interfaces

    User->>Frontend: start guest<br/><i>ape-linux CLI — start</i>
    Frontend->>Frontend: authorize and perform privileged setup<br/><i>Host APE Service shell API — run_privileged() and start_guest()</i>
    Frontend->>Worker: launch exclusive hardware owner<br/><i>POSIX process ABI — execute apectl boot-linux</i>
    Frontend-->>User: report whether startup commitment was acknowledged<br/><i>ape-linux CLI — start exit status</i>
    User->>Runtime: attach console or inspect status and logs<br/><i>Host runtime interface — PTY link and mode-0644 records</i>
    User->>Frontend: request authorized reboot or stop<br/><i>ape-linux CLI — reboot or stop</i>
    Frontend->>Frontend: submit the request to the retained service<br/><i>Host APE Service control protocol — mode-0600 control FIFO</i>
    Frontend->>Worker: signal reboot, or stop through service cleanup<br/><i>POSIX process ABI — SIGUSR1 for reboot or SIGINT for stop</i>
    Note over User,Runtime: Observation access does not expose lifecycle control or host administration
```

Startup is privileged because it may load the driver, configure clocks, reset
the A9, allocate DMA-backed guest RAM, create a TAP, and modify narrowly scoped
host IP/NAT state. The raw device remains restricted by `CAP_SYS_RAWIO`.

After startup, the invoking user interacts through the PTY, logs, and status
files without elevation. Lifecycle commands obtain root authorization before
using the service's root-owned control FIFO, which accepts only `reboot` and
`stop`. Runtime observation never grants direct lifecycle, register, DMA,
clock, or network-administration authority.

The NVIDIA `nvadsp` driver and `ape_linux_host` match the same platform device
and are mutually exclusive. Stop users of the NVIDIA ADSP OS and unload
`nvadsp` before loading TuxOnAPE.

##### Acquisition and cleanup ownership

These resources follow the [system ownership and failure model](system.md#failure-model).
A failed observation never changes an owned resource to absent.

A matching live process keeps its ownership. An absent process or a PID
with a different recorded start time permits stale-record removal. A failed
identity inspection makes lifecycle cleanup fail and preserve its records.
Ownership records must be readable regular files with exactly the expected
fields. Malformed contents and symbolic links leave ownership unknown.
Check PID and start time immediately before signaling. On the supported host
these operations are separate, so the check does not provide an atomic process
handle. Found-stale ownership records can be removed only after confirming
absence, and removal failures remain cleanup failures. Failed module
inventory inspection blocks new module acquisition and leaves any recovery
marker in place. Status displays unknown until the inventory can be read.

| Resource | Acquisition and ownership | Failure and retry |
|---|---|---|
| Module and exclusive device | Supervisor tracks whether it loaded the module. Worker holds the exclusive controller descriptor. | Worker closes its own descriptor. Supervisor unloads only its own module and reports unload failure. |
| RAM and mapping | Worker records the allocation and exported mapping after each succeeds. | Close the mapping and release the allocation through the device cleanup path. The driver retains backing when reset cannot be confirmed. |
| PTY and TAP | Worker retains the descriptors and creates the console link. TAP address, MTU and link-up must succeed before opening the gate. | Destroy worker-owned endpoints during unwind. Retain the configuration across in-place guest reset. |
| NFS export and helper | Supervisor owns generated exports and records the foreground server PID and start time. | Stop after worker shutdown. Preserve ownership evidence when the helper survives for later stop handling. |
| Boot gate and runtime records | Supervisor owns the one-shot gate and readiness record. Worker publishes status and metrics. | Preparation failure aborts before gate release. Supervisor removes owned markers after reaping the worker. |
| Control FIFO and supervisor | The foreground holds the startup lease. Supervisor records the helper PID and start time and waits for the FIFO reader's ready marker before boot. | If the helper exits after readiness, stop the worker and clean up. A privileged stop can signal the verified supervisor if FIFO delivery fails. Remove the FIFO and ownership record after confirmed exit. Keep both when inspection fails or the helper remains live. |
| Worker process | Supervisor records the spawned worker PID and captures its start time. | If worker identity inspection fails during teardown, report the failure and leave its records and backends available for recovery. |
| NAT | Supervisor records each successful host change while preparing the private link. | Roll back only owned changes. Abort startup if rollback is incomplete and retain unresolved ownership for stop retry. |

#### Lifecycle ownership

Closing the worker's control descriptor invokes the KMD release path. The
reset and allocation lifetime contract belongs to
[Failure-safe teardown](ape-kmd.md#failure-safe-teardown). An outstanding
debugging dma-buf mapping can survive the worker and keep the module pinned
until its final reference is released.

| Obligation | Evidence |
|---|---|
| Accept startup commitment only from the current caller and preserve it if the acknowledgement is lost | The launcher lifecycle tests inject cancellation before commitment and loss of acknowledgement afterward. |
| Keep backends available through worker shutdown | The launcher lifecycle tests check that unconfirmed worker identity preserves the dependent resources. [Lifecycle continuity](../verification/system.md#lifecycle-continuity) checks that the live retained session survives an in-place reboot. |
| Create a new service instance after full restart | [Full service restart](../verification/system.md#full-service-restart) checks the observable replacement path. |


Supervisor output follows the same bounded retention policy as NFS output.
The service owns both asynchronous writers. After stopping their producers,
it closes its output streams and gives each writer a bounded drain before
reporting final status. A drain failure is a cleanup error.

The fixed log destinations have an ownership guard independent of lifecycle
recovery. A writer that survives abnormal termination retains this guard
until it exits. A new service must acquire the guard before truncating
logs. If capture is still draining, startup fails and the operator can
retry. The guard does not prevent lifecycle recovery from acquiring the
service lock.
A capture failure does not change lifecycle ownership or replace the
supervisor's exit evidence. The [APE Service component tests](../verification/components.md#ape-service-component-tests)
check that the stream reader retains the newest two segments and keeps
draining after a destination error.

The Host APE Service has one cleanup owner after startup begins.
Only one privileged `start`, `stop`, `restart`, or `reboot` may mutate
the instance at a time. A competing command fails as busy.
The detached service owns its lifetime and cleanup. It must acquire ownership
before it clears stale state or opens instance logs for writing. The reference
launcher uses separate command and lifetime file locks to enforce these rules.

```mermaid
sequenceDiagram
    participant Frontend as ape-linux
    participant Worker as apectl
    participant KMD as Host APE Kernel Driver

    Frontend->>Worker: start one retained session<br/><i>POSIX process ABI — execute apectl boot-linux</i>
    Worker->>KMD: acquire exclusive device ownership<br/><i>open(2) — open("/dev/ape-linux", O_RDWR | O_CLOEXEC)</i>
    Worker->>Worker: create and retain runtime objects<br/><i>Host APE Service C API — ape_session_run()</i>
    alt in-place reset
        Worker->>KMD: stop A9 while retaining allocation<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
        Worker->>Worker: advance generation and rebind objects<br/><i>Host APE Service C API — restart_generation()</i>
        Worker->>KMD: boot next A9 generation<br/><i>ioctl(2) — APE_LINUX_IOC_BOOT</i>
    else apectl exits or full stop
        Worker->>KMD: stop guest before releasing owner<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
        Worker->>Worker: bind stable console and append final output after confirmed reset<br/><i>Host APE Service C API — stop_and_capture(), ape_terminal_bind() and ape_terminal_capture()</i>
        Worker->>KMD: release device descriptor<br/><i>close(2) — close(ape_fd)</i>
        Note over Worker,KMD: Kernel release also handles unexpected process death
        Frontend->>Frontend: remove owned host-side resources<br/><i>Host APE Service shell API — service_cleanup()</i>
    end
```

`ape-linux` starts exactly one `apectl` process. `apectl`
holds the exclusive device open and owns the guest allocation, dma-buf mapping,
eventfd, PTY, TAP descriptor, and shared-memory generation. Loss of that
`apectl` causes the driver release path to attempt reset and `ape-linux`
to remove only the resources owned by that instance. If reset cannot be
confirmed, the driver retains the A9-visible allocation and the service reports
failure. The [KMD recovery contract](ape-kmd.md#failure-safe-teardown) governs
the next open. If the supervisor is absent and its worker is still alive,
startup and stop report the orphan and preserve its records. The same guard
applies to surviving control and NFS helpers. Helper records pair PID with
process start time so stale PIDs do not block cleanup. With no live
owner, stop retries any pending NAT teardown and otherwise succeeds without
changing hardware.

An in-place reset preserves the service, `apectl`, allocation, PTY, and TAP. A
full restart tears down and recreates the service. If the driver is absent,
`ape-linux` loads it with the selected policy and records unload ownership
only after a successful load. If the driver is already loaded, `ape-linux`
checks explicit A9 and APE rates and the automatic or numeric EMC policy
before launching `apectl`. Symbolic `max` and `inherited` accept the existing
readable rate parameters. A missing parameter or policy mismatch aborts startup.
Normal stop and failed startup attempt to unload only a service-owned module,
after the worker releases its device. A preloaded module remains loaded.

##### `apectl` status state machine

`apectl` publishes the following lifecycle states as a stable
status contract. These are `apectl` and guest-generation states; service
readiness is published separately after `ape-linux` finishes privileged
host setup.

```mermaid
stateDiagram-v2
    state "initializing" as Initializing
    state "backends-ready" as BackendsReady
    state "monitor-ready" as MonitorReady
    state "running" as Running
    state "rebooting" as Rebooting
    state "stopping" as Stopping
    state "stopped" as Stopped
    state "failed" as Failed

    [*] --> Initializing: apectl starts
    Initializing --> BackendsReady: shared memory and requested worker backends prepared
    BackendsReady --> MonitorReady: boot gate released and shared console READY acquired
    MonitorReady --> Running: terminal and transports attached
    Running --> Rebooting: host reboot or guest restart
    Rebooting --> MonitorReady: next generation boots
    Running --> Stopping: stop requested
    Stopping --> Stopped: poweroff completes or forced-reset cleanup succeeds
    Running --> Stopped: guest reports orderly poweroff

    Initializing --> Failed: setup or first-boot error
    BackendsReady --> Failed: boot-gate cancellation or boot failure
    MonitorReady --> Failed: apectl console attachment error
    Running --> Failed: crash or runtime error
    Rebooting --> Failed: stop, reload, or boot error
    Stopping --> Failed: shutdown or cleanup error

    Stopped --> [*]
    Failed --> [*]
```

A stop signal observed while the boot gate is closed ends the wait and
publishes `failed` after cleanup. During the monitor wait, the signal sets
the stop flag and an interrupted poll resumes waiting within the existing
deadline. If startup succeeds, the worker publishes `running` and handles
the pending stop in the runtime loop.

`backends-ready` is the pre-boot handshake used by `ape-linux` to configure
Host networking and NFS before reset release. The first successful boot
publishes generation 1. An in-place reboot retains
`apectl` and the allocation, publishes `rebooting` for the current generation,
then increments the generation before the next `monitor-ready` transition.
`stopped` and `failed` are terminal records for that `apectl` process. The
final record includes independent reset evidence. The worker retries STOP
while its readers and mapping remain available and captures final data after
confirmation. If the worker exits without a confirmed result, the supervisor
tries a fresh exclusive KMD open to confirm reset through controller recovery.
If recovery fails, report reset as unconfirmed, withdraw the host backends,
and retain driver ownership. The KMD retains A9-accessible backing until
reset is confirmed. A later stop retries recovery. After cleanup starts,
repeat catchable signals are ignored until the outcome has been recorded.

<a id="runtime-control-and-observation-contracts"></a>

##### Lifecycle control records

The detached service and worker share a root-owned runtime directory. A
replacement frontend must preserve ownership, atomicity, and readiness.

| Runtime object | Access and format | Contract |
|---|---|---|
| `/run/tuxonape/worker.status` | Mode `0644`; version-1 `key=value` record. Every publication has `version`, `pid`, `state`, `generation`, and `reason`. The reason may be empty. The terminal writer adds `reset=confirmed` or `reset=unknown` to a `stopped` or `failed` record. | Both readers validate one complete regular-file snapshot and reject duplicate fields. Runtime observation requires the matching live worker. After worker exit, teardown accepts confirmed reset only from that worker's structurally valid terminal record. A terminal record without reset evidence leaves recovery to a fresh controller open. |
| `/run/tuxonape/control` | Root-owned FIFO, mode `0600`; one line containing exactly `reboot` or `stop`. | Privileged lifecycle endpoint. Invalid requests are ignored and logged. The launcher bounds delivery to two seconds before starting the operation's completion wait. |

Private coordination state has the following obligations. An alternative
frontend can change its encoding while preserving these behaviors.

| State | Required behavior |
|---|---|
| `service.pid`, `apectl.pid`, `control.owner`, `unfs3.owner`, and `unfs3-server.owner` | Check live process identity by matching PID and start time. Service and worker PID records publish the PID and start time on consecutive lines. A live legacy PID without a start time has unknown ownership. Preserve the records and report an orphan if a known worker or helper survives without the service. |
| `lifecycle.lock` and `service.lock` | Serialize privileged lifecycle commands and ownership of service resources respectively. The detached service retains its lock through cleanup. Stopped-state recovery takes that same service lock and rechecks ownership before mutating stale state. Live stop signals the supervisor before waiting for it to release the service lock. |
| `module.owner` | Record a successful service-owned module insertion before accepting cancellation. Preserve the marker after failed unload and retry from a subsequent stop under the lifecycle lock. Never replace or reconfigure the module externally while the marker exists. If it is manually unloaded, run stop to confirm absence and retire the marker before loading another instance. |
| `control.ready` | The matching helper creates this after reading its process identities and opening the FIFO. |
| `start.state` | After readiness and foreground authorization, the supervisor commits the policy containing profile, resolved initramfs, TAP, NAT and uplink policy, RAM, A9 and APE rates, EMC floor, development share, NFS root, timestamp, and supervisor PID and start time. The previous twelve-line layout lacks the owner. The seven-line layout ends at RAM and its timestamp, and uses default clocks and empty export paths. Both legacy formats can supply restart policy but provide no evidence that a live supervisor committed it. Validate one complete policy and preflight its inputs before stopping the old guest for restart. |
| `network.state`, `nat-cleanup.state`, and `unfs3.exports` | Publish the TAP, NFS exports, and NAT configuration established before boot under the supervisor's identity. NAT teardown reads its separate ownership record. Keep export configuration available while the owned server is in use. Preserve incomplete cleanup state for the next stop. |

The stable version-1 worker states are `initializing`, `backends-ready`,
`monitor-ready`, `running`, `rebooting`, `stopping`, `stopped`, and `failed`.
Before the first guest exists, generation is zero; the first boot is generation
one, and every retained reboot increments it. Stable failure reasons currently
include `image-invalid`, `ram-too-small`, `device-open-failed`, `setup-failed`,
`reset-failed`, `restart-failed`, and `guest-crash`. An empty reason accompanies
ordinary progress and successful termination.

#### Reset, reboot, and shutdown

The supervisor owns the control FIFO. It accepts `stop` and `reboot` from
authorized launcher instances and translates them into the worker signal
protocol. The component tests check exact delivery and bounded failure when
no reader is listening. The system lifecycle cases exercise the resulting
guest transitions.

```mermaid
sequenceDiagram
    actor User as Invoking User
    participant Frontend as ape-linux
    participant Worker as apectl
    participant Guest as Guest Linux Drivers
    participant KMD as Host APE Kernel Driver

    alt authorized host reboot or guest restart
        alt host CLI reboot
            User->>Frontend: request reboot and authorize lifecycle control<br/><i>ape-linux CLI — reboot</i>
            Frontend->>Worker: signal retained reset through the service control loop<br/><i>POSIX process ABI — kill(apectl_pid, SIGUSR1)</i>
        else guest kernel restart
            Guest-->>Worker: publish restart state<br/><i>Host–Guest Shared ABI — APE_CONTROL_STATE_RESTART</i>
        end
        Worker->>KMD: stop current generation<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
        KMD-->>Worker: report guest held in reset<br/><i>ioctl(2) — APE_LINUX_IOC_STOP return</i>
        Worker->>Worker: bind stable console and append the old-generation output<br/><i>Host APE Service C API — stop_and_capture(), ape_terminal_bind() and ape_terminal_capture()</i>
        Worker->>Worker: discard old PTY input<br/><i>Host APE Service C API — ape_terminal_discard_input()</i>
        Worker->>Worker: advance generation and drain stale wakeups<br/><i>Host APE Service C API — ape_device_drain_events()</i>
        Worker->>Worker: reload images, rebuild shared channels and discard bounded TAP input<br/><i>Host APE Service C API — restart_generation(), ape_linux_prepare_shared() and ape_tap_reset()</i>
        Worker->>KMD: boot next generation<br/><i>ioctl(2) — APE_LINUX_IOC_BOOT</i>
        Worker->>Worker: acquire shared console readiness and reject monitor failure<br/><i>Host APE Service C API — ape_device_wait_monitor()</i>
        Worker->>Worker: rebind console and publish newer running generation<br/><i>Host APE Service C API — boot_generation() and ape_status_publish()</i>
        Worker-->>Frontend: expose newer running-generation record<br/><i>Host APE Service status-file contract — /run/tuxonape/worker.status</i>
    else owner stop
        User->>Frontend: request stop<br/><i>ape-linux CLI — stop</i>
        Frontend->>Worker: request orderly termination through service cleanup<br/><i>POSIX process ABI — kill(apectl_pid, SIGINT)</i>
        Worker->>Guest: request orderly poweroff<br/><i>Host–Guest Shared ABI — APE_CONTROL_COMMAND_POWEROFF</i>
        alt guest reports completed poweroff
            Guest-->>Worker: publish completed poweroff and acknowledgement sequence<br/><i>Host–Guest Shared ABI — APE_CONTROL_STATE_POWEROFF</i>
        else ten-second timeout
            Note over Worker,Guest: Proceed to forced reset
        end
        Worker->>KMD: stop guest before releasing owner<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
        Worker->>Worker: bind stable console and append final output after confirmed reset<br/><i>Host APE Service C API — stop_and_capture(), ape_terminal_bind() and ape_terminal_capture()</i>
        Worker->>KMD: release device descriptor<br/><i>close(2) — close(ape_fd)</i>
        Frontend->>Frontend: remove owned host resources<br/><i>Host APE Service shell API — service_cleanup()</i>
    end
```

`ape-linux` turns an authorized request into either a signal for in-place
reboot or a request for full service termination. `apectl` also observes A9-originated
restart and poweroff state through the shared control page. Both reset sources
converge on the same retained-session path.

The worker acts on the [Shared ABI lifecycle publication](shared-abi.md#lifecycle-command-and-event-publication).
A rejected guest command starts reset-safe cleanup. Repeated events and
unrecognized guest states do not alter the current shutdown deadline. A
committed guest restart enters retained reboot even during orderly shutdown.
The pending host stop is handled against the new generation when dispatch
resumes. An explicit host reset is handled before guest events. If completed
poweroff arrives without the matching acknowledgement, the worker logs the
mismatch and still performs shutdown.

An in-place reset retains `apectl`, the allocation, PTY, TAP, mapping, and open
console clients. It increments the shared generation, reloads the images, reattaches shared
transports, and boots the A9 again. Generation wraps from the largest 32-bit
value to 1. The foreground command waits for the same live worker to report
the newer generation in state `running` in one status record. If stopping,
reloading, or booting fails, the worker reports `failed` and starts reset-safe
cleanup. Monitor readiness uses the same bound as
[initial boot](#release-reset-and-report-readiness).

After confirmed STOP, `stop_and_capture()` binds the stable shared console
and drains it before ring replacement or terminal teardown. A failed
early boot may have an unpublished console and can complete cleanup without
a drain. A malformed header, including a console that disappears after
binding in the current generation, fails the transition. Teardown still
releases resources after confirmed reset. No console hint is sent to the
stopped guest. The worker retries a failed STOP once with the console and
crash readers still attached. If both attempts fail, the worker skips final
capture because the producer may still run. Device close or a later
exclusive open can recover reset after the readers have been destroyed.
That recovery can establish quiescence but cannot recover the skipped capture.

STOP, final capture and the PTY input flush must succeed before the worker
advances the generation. A flush failure leaves the generation unchanged and
starts reset-safe cleanup. The flush is the boundary for queued commands. Input written
after the flush can reach the new guest. The raw log and presentation
backlog remain available across reboot, including their CR/LF state.

Retained reboot clears shared rings and any staged TAP frame. The worker
discards at most one ring's worth of reads from the retained host TAP
descriptor. Residual or in-flight packets may reach the next generation.


For a full stop, `apectl` requests orderly guest poweroff and waits up to ten
seconds from the request. A timeout triggers forced reset. A different
acknowledgement sequence is logged, and cleanup still attempts reset. The
host network and any exported NFS root remain available until poweroff
completes or the wait expires. Stop succeeds only after the supervised service
records a clean exit. Worker cleanup and module unload failures are reported
to the caller.

#### Crash reporting

```mermaid
sequenceDiagram
    participant Guest as Guest Linux Drivers
    participant KMD as Host APE Kernel Driver
    participant Worker as apectl
    participant Frontend as ape-linux

    Guest->>Worker: publish stable crash record<br/><i>Host–Guest Shared ABI — ape_crash_shared</i>
    opt crash notification arrives before the normal rescan
        KMD-->>Worker: wake for pending notification<br/><i>eventfd API and userspace ABI — poll(POLLIN) on registered eventfd</i>
        Worker->>KMD: read crash event mask<br/><i>ioctl(2) — APE_LINUX_IOC_GET_EVENT</i>
    end
    Worker->>Worker: validate and copy stable crash snapshot<br/><i>Host APE Service C API — ape_crash_host_snapshot()</i>
    Worker->>Worker: attempt report persistence with stderr fallback<br/><i>Host APE Service C API — ape_crash_log_process()</i>
    alt recoverable oops
        Worker->>Worker: continue normal event loop<br/><i>Host APE Service C API — recoverable crash result</i>
    else panic
        Worker->>KMD: reset the guest before releasing its resources<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
        alt reset and cleanup succeed
            Worker-->>Frontend: exit with guest-crash status<br/><i>Host APE Service process protocol — APE_GUEST_CRASH_EXIT</i>
        else cleanup fails
            Worker-->>Frontend: report worker failure<br/><i>POSIX process ABI — nonzero exit status</i>
        end
    end
    opt confirmed STOP during shutdown or retained reboot
        Worker->>Worker: persist any final stable snapshot without changing the selected outcome<br/><i>Host APE Service C API — ape_crash_log_process()</i>
    end
```

`apectl` retries interrupted publications and treats only a stable malformed record as a protocol error. It validates the generation and takes a stable odd/even-sequence
snapshot. It scans during normal event-loop progress as well as on a crash
event, because the notification is only a hint. It appends Linux reports to
`/var/log/tuxonape/ape-crash.log` in the managed service. If the append or sync fails,
or direct boot supplies no crash log path, it writes the report summary and
available kernel-log tail to stderr. An oops still leaves the session running.
A panic ends the session after the logging attempt. Successful reset and
cleanup yield worker exit status 70 and service reason `guest-crash`. A monitor exception
or boot-descriptor rejection instead goes to stderr, captured in
`/var/log/tuxonape/ape-linux-service.log` for the managed service. It uses the reset-stage
record or descriptor error and normal failure cleanup. The active Linux crash
log is limited to 1 MiB. Before an append would exceed that limit, the service
renames the log with a `.1` suffix and starts a new active file. On rotation
or append failure the host prints the summary and available log tail to
stderr. A partially appended report may remain and is not replayed. Prior
rotations are replaced. If rotation succeeds but opening or appending the
new active log fails, the preceding records remain in `.1`. The stderr
fallback contains a summary and available kernel tail and may omit registers.
After a successful STOP the host makes one final observation before
discarding the mapping or replacing the generation. It attempts to persist a
late stable report once and preserves the lifecycle outcome already chosen.
An odd sequence after reset records interrupted publication, with no attempt
to persist incomplete fields.

#### NFS Server lifecycle

NFS output is diagnostic evidence. The supervisor must retain a bounded log
without altering the server process identity used for ownership checks.
A logging error must not terminate the server. In the reference launcher,
a separate reader rotates the stream. It discards output after a capture
failure while continuing to drain the pipe.

```mermaid
sequenceDiagram
    participant Frontend as ape-linux
    participant Server as Host NFS Server
    participant Worker as apectl
    participant Guest as Guest Buildroot Userspace

    Frontend->>Worker: launch with immutable export policy<br/><i>Host APE Service process protocol — --nfs-export</i>
    Worker->>Guest: publish mount policy in the prepared DT<br/><i>Device Tree ABI — chosen.tuxonape,nfs-export</i>
    Note over Frontend,Worker: Worker waits at the boot gate
    Frontend->>Frontend: write and validate per-instance exports file<br/><i>Host APE Service shell API — start_nfs_share()</i>
    Frontend->>Server: launch configured export under the selected account<br/><i>UNFS3 process interface — unfsd -d -s -t -p -n 3049 -m 3050 -l 192.168.77.1 -e exports</i>
    alt Owned process identity confirmed
        Frontend->>Worker: release reset gate<br/><i>Host APE Service process protocol — start-gate file</i>
        Guest->>Server: mount exported filesystem<br/><i>NFSv3 — MOUNT and NFS procedures</i>
        Worker-->>Frontend: finish shutdown before the export is stopped<br/><i>POSIX process ABI — wait on worker PID</i>
    else Startup or ownership recording fails
        Note over Frontend,Worker: Keep the gate closed and cancel the worker
    end
    opt Server process identity still matches
        Frontend->>Server: terminate owned server<br/><i>POSIX process ABI — kill(unfsd_pid, SIGTERM)</i>
    end
    alt Owned process confirmed absent
        Frontend->>Frontend: remove export configuration and ownership files<br/><i>Host APE Service shell API — stop_nfs_share()</i>
    else A helper remains live or inspection fails
        Frontend->>Frontend: preserve ownership evidence and report cleanup failure<br/><i>Host APE Service shell API — stop_nfs_share()</i>
    end
```

`ape-linux` writes a per-instance export file and passes the immutable export
path to `apectl`. A development `--share` server runs as the invoking user;
an `--nfs-root` server runs as host root so a multi-user tree retains numeric
ownership. Image loading places the path in the guest DT so the A9 init script
can mount it without a second configuration channel. Its entry points are
documented in the
[ape-linux Commands and Functions — Host Integration](../implementation/ape-linux.md#host-integration),
the server build is under
[the Host NFS Server](host-nfs-server.md#host-nfs-server), and guest mounting is allocated to
[Guest Buildroot Userspace — NFS Mount Flow](a9-userspace.md#nfs-mount-flow).

The launcher checks the exports file. The child applies the configured host
credentials and executes foreground UNFS3 in the same process. The service
records its PID and start time, then checks the executable identity before
opening the boot gate. This is a process check. The guest observes RPC and
mount readiness.
Mount success is observed by the guest. The launcher keeps the process
associated with the instance for cleanup and does not restart it if it
exits after startup.

A failed startup leaves the boot gate closed. Cleanup signals only the
matching child. If the identity was never established and absence cannot be
proved, preserve the record and export file for operator inspection.
A previous release's server identity record is also checked before cleanup.
A PID with a different start time permits removal of the obsolete record.
Normal shutdown waits for the guest before stopping the export, including
when the guest uses it as its root filesystem.

The initial launch check validates the export configuration and checks server
process liveness. A failed requested export keeps the boot gate closed. The
guest mount is the end-to-end check of export access.

#### NFS-root boot policy

```mermaid
sequenceDiagram
    participant Frontend as ape-linux
    participant Worker as apectl
    participant Server as Host NFS Server
    participant Linux as Guest Linux Kernel
    participant Recovery as Guest Buildroot Recovery

    Frontend->>Frontend: resolve Ubuntu profile or root option<br/><i>Host APE Service shell API — parse_start()</i>
    alt ubuntu profile
        Frontend->>Worker: start with root path and direct-NFS arguments, without an initramfs<br/><i>Host APE Service process protocol — --nfs-root and --bootargs</i>
    else explicit --nfs-root with buildroot
        Frontend->>Worker: start with the root path and recovery initramfs<br/><i>Host APE Service process protocol — --nfs-root and positional INITRD</i>
    end
    Worker-->>Frontend: publish backends-ready and wait at boot gate<br/><i>Host APE Service process protocol — backends-ready marker and start gate</i>
    Frontend->>Server: start and check the root export on fixed private ports<br/><i>UNFS3 process interface — unfsd fixed-port options</i>
    Frontend->>Worker: release the start gate<br/><i>Host APE Service process protocol — start-gate file</i>
    alt ubuntu profile
        Worker->>Linux: hand off the prepared boot arguments without an initramfs<br/><i>ARM Linux boot ABI — DT chosen.bootargs</i>
        Linux->>Server: mount Ubuntu root<br/><i>NFSv3 — kernel nfsroot mount</i>
    else explicit --nfs-root with buildroot
        Worker->>Linux: hand off the recovery image and root-export policy<br/><i>ARM Linux boot ABI — initrd and DT chosen properties</i>
        Linux->>Recovery: execute recovery init<br/><i>Linux process ABI — /init</i>
        Recovery->>Server: attempt to mount the root export<br/><i>NFSv3 — vers=3,proto=tcp,mountproto=tcp,port=3049,mountport=3050,nolock,noacl</i>
    end
    Frontend->>Server: terminate owned server during cleanup<br/><i>POSIX process ABI — kill(unfsd_pid, SIGTERM)</i>
```

This mode reuses the normal detached-service, TAP, and Host NFS Server lifetime.
The `ubuntu` profile binds the standard prepared tree to a direct kernel
NFS-root policy and supplies no initramfs. The explicit `--nfs-root` form
selects the Buildroot-derived recovery image and DT handoff policy for a
custom tree. Development sharing and NFS-root boot are deliberately mutually
exclusive so one service instance owns one unambiguous UNFS3 export. The
server is root-owned in this mode to preserve numeric identities; access
remains limited to the private APE network. The pre-boot gate is also used by
other profiles, ensuring requested Host backends exist before A9 execution.

#### Runtime observability

The worker publishes its state and generation in the status record and
activity in the separate metrics record. A compatible frontend must keep
these observations distinct and correlate them with the current generation.

See [Runtime observability verification](../verification/system.md#runtime-observability)
for live-generation progress and the [APE Service component tests](../verification/components.md#ape-service-component-tests)
for publication and rejection of malformed records.

`ape_device` counts operations performed through the exclusive control fd.
Once per second, `ape_metrics` combines that activity with validated console
and Ethernet counters and the immutable clock contract, then atomically
replaces `/run/tuxonape/metrics`. `ape-linux` reads this public snapshot;
it neither opens the KMD nor maps guest memory for status requests.

```mermaid
sequenceDiagram
    participant Console as Console Shared State
    participant Network as Ethernet Shared State
    participant Worker as apectl
    participant Frontend as ape-linux

    Worker-->>Worker: report boots, resets, events, and doorbell requests<br/><i>Host APE Service C API — ape_device_get_activity()</i>
    Console-->>Worker: report byte positions, pending depth, and drops<br/><i>Host–Guest Shared ABI — ape_linux_console_shared counters</i>
    Network-->>Worker: report packets, bytes, and errors<br/><i>Host–Guest Shared ABI — ape_net_shared counters</i>
    Worker->>Worker: validate layouts and create one snapshot<br/><i>Host APE Service C API — ape_metrics_collect()</i>
    Worker->>Worker: publish atomic mode-0644 record<br/><i>Host APE Service C API — ape_metrics_publish()</i>
    Worker-->>Frontend: expose persisted metrics snapshot<br/><i>Host APE Service status-file contract — /run/tuxonape/metrics</i>
```

Metrics reuse the transport attach checks for publication and layout. Console
counters require READY, and Ethernet counters must belong to the current
generation. A pending observation or Ethernet counter group explicitly reports
whether it is valid, unavailable, or invalid. A valid zero console pending
count means the ring was observed empty. The focused metrics self-test checks
these distinctions, snapshot extraction and record replacement without APE
hardware.

`ape-linux status` labels saved policy as the last committed configuration.
It reports the TAP, NAT, and NFS configuration established at startup from a
valid backend snapshot belonging to the observed supervisor. It compares
that configuration with saved policy only when both the PID and start time
match. Active NAT must then match an explicitly requested uplink. Automatic
selection can use any valid uplink. The snapshot can outlive a failed backend,
such as an NFS server that exits after startup. The displayed host IPv4 address
is a separate interface query. Status performs no backend health probes.

`ape-linux status` also displays the last supervised exit independently of
the current worker. `/run/tuxonape/last-status` is atomically replaced at
service exit and contains the timestamp, numeric status, reason, and service
PID followed by the reset result (`confirmed` or `unknown`) and supervisor
start time on separate lines. A live stop accepts the record only for the PID
and start time it observed before signaling. Older five-line exits retain
historical reset information for stopped-service recovery. The exit record
is still available after stop removes the live worker and metrics
records. The launcher validates a complete snapshot before interpreting it.
A four-line legacy exit has no reset result. It requires recovery if the
module is loaded or still owned. Malformed or unreadable evidence blocks
startup and module unload. A pending reset marker allows `stop` to replace
invalid exit evidence after fresh confirmation.

The supervisor creates `reset.pending` before starting the worker and clears
it after confirmed reset. If the supervisor disappears or cannot publish its
exit result while reset is uncertain, this marker takes precedence over any
older confirmed record. A privileged `stop` can confirm reset through a
fresh exclusive open before it clears the marker and releases module ownership.
This recovery requires a matching ABI version and a loaded KMD that
implements the [exclusive-open reset contract](ape-kmd.md#device-state).

`ape-linux log` shows the most recent 100 lines of the available logs
by default, or of the selected service, console, NFS, or crash log.
`--follow` follows the selected file names across rotation.

##### Observation records

| Runtime object | Access and format | Contract |
|---|---|---|
| `/run/tuxonape/metrics` | Mode `0644`; atomically replaced operational snapshot. | Unprivileged status input, not a transport ABI. Readers tolerate absent or malformed data without direct KMD access. Failure to publish the snapshot is fatal to `apectl` and follows the normal stop/reset cleanup path. |
| `/var/log/tuxonape/ape-console.log` and service/NFS/crash logs | Invoking-user-readable append or capture files. | Diagnostic evidence only. No lifecycle decision or readiness transition may depend on parsing log text. |

### Supporting features

#### Runtime event dispatch

After monitor READY, the loop still checks committed early exceptions and
boot rejection during ordinary progress. Direct monitor console draining
uses a ring-sized budget per dispatch to return to event, input, and error
handling. On input EOF, the direct console waits for the guest to consume
queued input and makes one bounded final output capture. The escape key and
signals can stop without that final drain. Output still in shared RAM after
the last capture, or never accepted by the output sink, can be lost. Blocking
output sinks are outside this progress guarantee.

<!-- dynamic-contract: policy -->

```mermaid
flowchart TD
    Poll["Poll readiness, deadline or retained kick retry"]
    Work["Observe time, entropy, crash and control state"]
    Work -->|continue| Drain["Drain TAP and console, then update poll interests"]
    Drain --> Retry["Flush retained doorbell hints"]
    Retry --> Poll
    Poll --> Ready["Handle device events and TAP, PTY and watcher readiness"]
    Ready --> Work
    Work -->|guest restart or host reset| Boot["Reset and boot next generation"]
    Work -->|terminal stop, crash or fatal error| Stop["Attempt reset-safe teardown"]
    Boot --> Poll
```

The worker samples shared state and drains transports on subsequent loop
passes even when an interrupt is missed. A full guest RX ring suppresses
TAP input readiness until space is available. If TAP output would block,
the pending packet stays buffered and console servicing continues. The
terminal likewise adjusts its own interests when its buffers cannot
progress. After disconnect, the terminal watcher can admit a new client
while output still goes to the console log.

Shared-ring consumption drives an immediate pass. Console bytes captured
before IRQ readiness still count. Delivery of an already staged TAP packet
or an existing PTY backlog uses descriptor readiness and may send no hint. The work
bounds assume that host writes to the raw log complete.

The poll timeout is 20 ms while console IRQ delivery is unavailable,
1,000 ms in normal operation, or 100 ms while waiting for orderly shutdown.
Each TAP drain handles at most one queue's worth of packets and each console
capture handles about one ring's worth of bytes before yielding. Shared-ring
consumption triggers an immediate readiness check and another pass, including
the other channels. When there is no such progress, an unsent mailbox hint
shortens the wait to 1 ms. Metrics are
refreshed about once per second. During orderly shutdown the loop continues
servicing shared control, crash, time and entropy, TAP and console. The
supervisor keeps NFS and host network configuration alive until the worker
exits. Poll timeout and interrupted waits return to the dispatch loop.
Fatal channel or notification errors converge on reset and device cleanup.
An explicit host reset is handled before sampling guest crash and lifecycle
state. When both guest observations are pending, crash classification
precedes ordinary lifecycle handling.

#### Direct APE diagnostics

`apectl` can inspect an idle device or run the reset-stage monitor without the
detached service. Commands that open `/dev/ape-linux` require device privilege
and exclusive ownership. `check-image` operates on files and needs no device.

The [diagnostic command reference](../implementation/diagnostics.md#apectl-diagnostic-commands)
lists invocation syntax, defaults, and results. The direct commands leave a
manually loaded module in place.

```mermaid
sequenceDiagram
    participant Worker as apectl
    participant KMD as Host APE Kernel Driver
    participant Monitor as Guest Boot Monitor

    Worker->>KMD: claim exclusive access<br/><i>open(2) — /dev/ape-linux</i>
    Worker->>KMD: allocate guest RAM<br/><i>ioctl(2) — APE_LINUX_IOC_ALLOC_RAM</i>
    Worker->>Worker: map the dma-buf and load the monitor at its base
    Worker->>KMD: register notifications<br/><i>ioctl(2) — APE_LINUX_IOC_SET_EVENTFD</i>
    Worker->>KMD: start the monitor<br/><i>ioctl(2) — APE_LINUX_IOC_BOOT</i>
    Monitor-->>KMD: send a readiness hint<br/><i>APE mailbox protocol — APE_LINUX_MBOX_MONITOR_READY</i>
    opt run-test
        Worker->>Worker: wait for the diagnostic result word before consuming events
    end
    KMD-->>Worker: wake the waiting owner<br/><i>eventfd API and userspace ABI — poll() and read()</i>
    opt run-test checks event recovery
        Worker->>KMD: supply an invalid destination and require EFAULT<br/><i>ioctl(2) — APE_LINUX_IOC_GET_EVENT</i>
        Worker->>KMD: require immediate device readability<br/><i>Linux VFS API — poll() on the APE fd with timeout 0</i>
        KMD-->>Worker: confirm eventfd readability and drain the counter<br/><i>eventfd API and userspace ABI — poll() and read()</i>
    end
    alt run-test
        Worker->>KMD: require readiness and console events<br/><i>ioctl(2) — APE_LINUX_IOC_GET_EVENT</i>
        Worker->>Worker: validate rings, check the banner and enqueue a full ring per round
        Worker->>KMD: signal queued input<br/><i>ioctl(2) — APE_LINUX_IOC_KICK_TX</i>
    else console
        Worker->>Worker: acquire shared console readiness<br/><i>Host APE Service C API — ape_device_wait_monitor()</i>
        Worker->>Worker: enqueue available input and retain any unwritten suffix
        Worker->>KMD: signal queued input and retry if busy<br/><i>ioctl(2) — APE_LINUX_IOC_KICK</i>
    end
    Monitor-->>Worker: publish echoed bytes and released space<br/><i>Host–Guest Shared ABI — console RX producer and TX consumer</i>
    Worker->>KMD: stop execution<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
    Worker->>KMD: unregister notifications<br/><i>ioctl(2) — APE_LINUX_IOC_SET_EVENTFD</i>
    Worker->>KMD: release allocation ownership<br/><i>ioctl(2) — APE_LINUX_IOC_FREE_RAM</i>
    Worker->>KMD: release device ownership<br/><i>close(2) — device descriptor</i>
```

The diagram shows one exchange for `run-test` and `console`. Repeat event
consumption and ring processing for each round or input batch. A busy
`KICK_TX` fails the loopback test. The interactive bridge and `pty` use the
same general `KICK` retry path as the retained service.

Use mailbox and eventfd notifications to observe progress and the shared
producer and consumer indices to determine what can be transferred. Preserve
pending input across partial writes and drain output while waiting for ring
space. Poll and rescan at least every 100 ms while waiting on notification or
space and retry retained kicks even without a new event. With the stock
monitor, input is echoed until a Linux handoff is prepared. Interactive startup
has two seconds to acquire a valid shared console header. A crash hint or
committed failure record, when present in the mapping, takes precedence over
readiness. `run-test` explicitly checks the
result word, the readiness and console-RX event bits, and the exact
`APE monitor ready` banner terminated by CRLF. Missing events, timeouts, or
mismatched bytes fail the command. Exit or failure after boot
enters cleanup, which stops the A9 before freeing its backing RAM and releases
the mappings, notifications, and terminal resources.

The direct terminal bridge uses raw input and restores terminal settings on
exit. Ctrl+] (byte `0x1d`) ends the session when the bridge reads it. While a
previous input batch is backpressured the bridge defers further input, so
use SIGINT, SIGTERM or SIGHUP to interrupt that wait. There is no deadline for
the guest to release ring space. EOF waits for already queued bytes to drain. Detaching a PTY client leaves the PTY and guest
running for reattachment. Send SIGINT or SIGTERM to the PTY owner to stop the
session and remove its link.
[Monitor Stress](../verification/system.md#monitor-stress) exercises `run-test`
and the shared transport. The component console test exercises partial input,
a busy kick, progress without a wakeup, EOF and Ctrl+] through a pipe. Live terminal settings,
log capture and direct PTY reattachment remain outside that test. See the
[apectl Source Guide](../../host/tools/README.md#direct-diagnostic-commands)
for usage examples.

**Direct Linux or probe boot.** Load the APE driver first and use the
privileged device owner with the detached service stopped. `boot-linux`
defaults to 256 MiB, uses the same image layout and monitor entry contract
as managed boot, and requires a matching driver ABI with clock, lifecycle,
services, and crash reporting capabilities. Without `--bootargs TEXT`, or
with an empty value, the supplied DTB's command line remains in force.
A nonempty value replaces it. Omitting the initramfs removes its DT range.

The caller owns host setup. `--tap NAME` creates a TAP for the session, but
the caller configures its address, link, and any forwarding.
`--nfs-export DIR` and `--nfs-root DIR` publish guest DT policy. The caller
starts the export and supplies any needed kernel arguments for direct NFS
root. With `--start-gate FILE`, the caller releases the boot gate after
preparing the backends. `--log FILE` captures console bytes and
`--crash-log FILE` selects the separate Linux crash report destination.

The ready PTY follows monitor readiness and shared-console validation.
Check the selected payload's own output to confirm it reached its entry
point or finished a check. Signal the owning process to stop the session.
A clean stop exits successfully. Setup or monitor failure exits nonzero,
and a Linux panic reports status 70 if teardown succeeds. The reset-stage
verification exercises direct boot with explicit payloads.

#### Linux diagnostic profile

<!-- dynamic-contract: policy -->

`ape-linux start diagnostic` selects `build/diagnostic/initramfs.cpio`,
built by `make diagnostic`, and passes it to the normal boot path with the
tracked monitor, Linux kernel, and DTB. The default allocation is 256 MiB,
with neither TAP nor NAT enabled by default. An unavailable archive fails
startup. A successful start reports host service readiness after the monitor
handshake. Attach with `./scripts/ape-linux console` and wait for `ape#` to
confirm that Linux has reached diagnostic userspace.

The initramfs PID 1 mounts `devtmpfs`, `proc`, and `sysfs`, redirects its
standard streams to `/dev/console` or `/dev/hvc0`, prints the kernel identity,
and enters the `ape#` prompt. It accepts a line of input per command and
shows the prompt again after the command completes.

See the [Diagnostic Bring-up sequence](system.md#diagnostic-bring-up) for the operator and guest interactions.

The [diagnostic initramfs reference](../implementation/diagnostics.md#diagnostic-initramfs-entry-point)
lists the prompt commands and their results. Detach the terminal client and use
`./scripts/ape-linux stop` to end the session. The launcher uses the normal
stop path, including the reset fallback if the guest does not acknowledge
poweroff.

#### Clock policy

```mermaid
sequenceDiagram
    participant Frontend as ape-linux
    participant Worker as apectl
    participant KMD as Host APE Kernel Driver

    Frontend->>KMD: load requested fixed clock policy<br/><i>Linux module-parameter ABI — a9_rate_hz, ape_rate_hz, and emc_floor_*</i>
    Worker->>KMD: read programmed clock contract<br/><i>ioctl(2) — APE_LINUX_IOC_GET_INFO</i>
    KMD-->>Worker: return actual rates and divided timer frequency<br/><i>ioctl(2) — struct ape_linux_info</i>
    Worker->>Worker: patch timer frequency before each boot<br/><i>Host APE Service C API — ape_linux_image_patch_dtb()</i>
    Worker->>KMD: boot with expected timer frequency<br/><i>ioctl(2) — APE_LINUX_IOC_BOOT</i>
```

`ape-linux` accepts symbolic defaults or explicit rates, persists the policy
for in-place reset, and never assumes that a requested framework rate was
actually selected. `apectl` reads the driver's verified rate contract and
patches the guest timer description before each boot. The boot request returns
that expected timer rate to the driver for a final check before reset release.

#### A9 memory ownership

```mermaid
sequenceDiagram
    participant Worker as apectl
    participant KMD as Host APE Kernel Driver
    participant Kernel as Host Linux Kernel

    Worker->>Worker: calculate and validate image layout<br/><i>Host APE Service C API — ape_linux_image_required_size()</i>
    Worker->>KMD: allocate one A9 IOVA window<br/><i>ioctl(2) — APE_LINUX_IOC_ALLOC_RAM</i>
    KMD-->>Worker: return dma-buf handle and A9 base<br/><i>ioctl(2) — struct ape_linux_alloc_ram</i>
    Worker->>Kernel: map exported allocation<br/><i>dma-buf API and userspace ABI — mmap()</i>
    alt Mapping succeeds
        Worker->>Worker: load validated image ranges<br/><i>Host APE Service C API — ape_linux_image_load()</i>
        Worker->>Worker: initialize every shared generation<br/><i>Host APE Service C API — transport initialize functions</i>
        Note over Worker,Kernel: Allocation remains owned across in-place reset
        Worker->>KMD: stop final generation<br/><i>ioctl(2) — APE_LINUX_IOC_STOP</i>
    else Mapping fails
        Worker->>KMD: attempt to release the allocation<br/><i>ioctl(2) — APE_LINUX_IOC_FREE_RAM</i>
        Note over Worker: If rollback fails, retain ownership for device cleanup
    end
    Worker->>KMD: release device descriptor<br/><i>close(2) — close(ape_fd)</i>
```

`apectl` validates the complete image layout before opening the APE device,
requests one bounded allocation, maps its dma-buf, and remains its sole
userspace owner. It loads only validated ranges and initializes every shared
channel inside that mapping. In-place reset retains the allocation but
advances its shared generation; final close lets the driver assert reset
before releasing the mapping.
