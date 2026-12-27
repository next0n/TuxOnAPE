<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Guest Buildroot Userspace

Guest Buildroot Userspace is the default self-contained A9 root filesystem.
The pinned baseline is Buildroot 2025.02.18 with BusyBox init, uClibc, and an
uncompressed CPIO initramfs loaded by the Host APE Service. The remainder of
this page calls it *Buildroot userspace*.

## Static architecture

### Component context

```mermaid
flowchart LR
    Operator[Operator]
    Linux[Guest Linux Kernel]
    Service[Host APE Service]
    NFSD[Host NFS Server]

    subgraph Userspace[Guest Buildroot Userspace]
        Init[BusyBox init]
        Network[Network and resolver policy]
        SSH[Dropbear and interactive shell]
        Mount[NFS mount policy]
        Recovery[NFS-root recovery policy]
        Tools[Development utilities]
        Init --> Network
        Init --> SSH
        Init --> Mount
        Recovery --> Init
        SSH --> Tools
    end

    Operator <-->|SSH| SSH
    Linux <-->|process, device and network interfaces| Userspace
    Service -->|boot-time DT policy| Linux
    Network <-->|private Ethernet| Service
    Mount <-->|NFSv3| NFSD
    Recovery <-->|NFSv3 root| NFSD
```

### Interfaces

<!-- interface-index:start -->
| Exposed interface | Consumers | Purpose and traceability |
|---|---|---|
| <a id="interface-buildroot-console"></a>hvc0 login shell | Operator Terminal | Provide direct interactive administration over the guest console.<br/><em>Realized by:</em> [Interactive Runtime Access](#interactive-runtime-access) |
| <a id="interface-buildroot-ssh"></a>Dropbear SSH service | Operator | Provide network-based guest login on the private link.<br/><em>Realized by:</em> [Interactive Runtime Access](#interactive-runtime-access) |
| <a id="interface-buildroot-environment"></a>Guest command environment | Developer workloads | Supply diagnostic, editing, and network-development tools.<br/><em>Realized by:</em> [Interactive Runtime Access](#interactive-runtime-access) |
<!-- interface-index:end -->

### Project dependencies

<!-- project-dependency-index:start -->
| Provider | Required interfaces |
|---|---|
| [Guest Linux Drivers](a9-linux.md#guest-linux-drivers) | • [HVC console and TTY endpoint](a9-linux.md#interface-linux-console) — Provide standard devices used by init scripts and interactive programs.<br/><em>Required by:</em> [Interactive Runtime Access](#interactive-runtime-access)<br/><br/>• [Ethernet network device](a9-linux.md#interface-linux-ethernet) — Provide standard devices used by init scripts and interactive programs.<br/><em>Required by:</em> [Interactive Runtime Access](#interactive-runtime-access), [NFS Mount Flow](#nfs-mount-flow), [Recovery NFS-root Handoff](#recovery-nfs-root-handoff)<br/><br/>• [Poweroff and restart handlers](a9-linux.md#interface-linux-lifecycle) — Provide standard devices used by init scripts and interactive programs.<br/><br/>• [RTC and hardware-random devices](a9-linux.md#interface-linux-time-entropy) — Provide standard devices used by init scripts and interactive programs. |
| [Host APE Service](ape-service.md#host-ape-service) | • [Guest boot and mount policy](ape-service.md#interface-service-guest-boot-policy) — Select private-link configuration and publish requested mount policy.<br/><em>Required by:</em> [NFS Mount Flow](#nfs-mount-flow), [Recovery NFS-root Handoff](#recovery-nfs-root-handoff) |
<!-- project-dependency-index:end -->

### External dependencies

<!-- external-dependency-index -->

<a id="runtime-structure"></a>

### Structure

The runtime areas use standard Linux interfaces rather than accessing shared
memory directly:

| Runtime area | Responsibility | External interface |
|---|---|---|
| BusyBox init | start and supervise boot-time policy scripts | Linux process and sysfs/procfs interfaces |
| Network and resolver policy | configure the private `eth0` link, route, and DNS | Guest Linux Drivers `ape_net` netdev |
| Dropbear and shell | provide SSH and interactive development access | TCP/IP and PTY interfaces |
| NFS mount policy | validate host-published policy and mount the development share | chosen DT property and NFSv3 mount syscall |
| NFS-root recovery policy | configure the early private link, validate a root export, hand off or fall back | chosen DT property, `ip`, NFSv3 mount, and `switch_root` |
| Development utilities | provide diagnostics, editing, and traffic tools | normal Linux userspace APIs |

### Configuration

#### Policy and packages

The tracked `ape_defconfig` enables the facilities used by hardware tests and
normal development, including:

- BusyBox init and shell utilities;
- Dropbear server and client;
- `iperf3` and network utilities;
- locale/wide-character support and Vim; and
- an uncompressed full CPIO root filesystem.

<a id="rootfs-overlay"></a>

The rootfs overlay supplies networking, login, and optional development-share
configuration. See the feature sections below for their runtime contracts.

<a id="feature-map"></a>

## Dynamic architecture

The dynamic view describes guest runtime behavior and links onward to the
scripts that implement it. Image-construction policy remains in the static
view above.

### Interface-realizing features

#### Interactive runtime access

```mermaid
sequenceDiagram
    participant Kernel as Guest Linux Kernel
    participant Init as BusyBox init
    participant Access as getty and Dropbear
    actor Operator as Operator

    Kernel->>Init: start the initramfs entry point, which runs BusyBox init<br/><i>Linux process ABI — rdinit=/init and /sbin/init</i>
    Init->>Init: run startup scripts including resolver and network setup<br/><i>BusyBox init interface — /etc/init.d/rcS, S39ape-resolv, and S40network</i>
    Init->>Access: start Dropbear from rcS<br/><i>BusyBox init interface — S50dropbear</i>
    Init->>Access: start the hvc0 getty after sysinit<br/><i>BusyBox init interface — /etc/inittab respawn action</i>
    Operator->>Access: attach through hvc0 or SSH<br/><i>TTY and SSH interfaces — /dev/hvc0 and Dropbear</i>
    Access-->>Operator: provide BusyBox shell and development utilities<br/><i>POSIX process ABI — login shell</i>
```

Console readiness does not depend on networking. SSH readiness requires the
private `eth0` policy and Dropbear service to be active. Both access paths use
an intentionally empty root password on the private development link.
`/etc/default/dropbear` enables this login policy.

`/etc/network/interfaces` configures `192.168.77.2/30` with
`192.168.77.1` as gateway. `S39ape-resolv` installs the resolver policy.
The overlay’s `/etc/sysctl.conf` sets the network buffers used by transport tests.

##### Stable SSH identity

`post-build.sh` generates one Dropbear ECDSA host key under
`build/ape-host-keys/` and installs that key into every subsequent image. It
also removes Buildroot's delayed runtime key generation. Guest resets and clean
Buildroot output rebuilds therefore retain the same SSH identity.

Deleting the ignored key directory intentionally rotates the identity on the
next build. `APE_DROPBEAR_KEY_DIR` can place it elsewhere. The host must provide
`dropbearkey`, normally from Ubuntu's `dropbear-bin` package. The implementation
is described by
[`post-build.sh generate_key()`](../implementation/a9-userspace.md#post-buildsh-generate_key).

### Supporting features

#### NFS mount flow

Mount recovery follows the [system ownership and failure model](system.md#failure-model)
when mount state cannot be established.

Treat an unreadable or malformed mount-table snapshot as unknown. Do not
retry the mount or report that the target is unmounted from an invalid
snapshot.

```mermaid
sequenceDiagram
    participant Init as BusyBox init
    participant Script as S41ape-nfs
    participant DT as /proc/device-tree/chosen
    participant Mount as BusyBox mount
    participant Host as Host NFS Server on 192.168.77.1

    Init->>Script: start development-share policy<br/><i>BusyBox init interface — S41ape-nfs start</i>
    Script->>DT: check the export property is readable<br/><i>Device Tree filesystem ABI — /proc/device-tree/chosen/tuxonape,nfs-export</i>
    opt readable policy and target is not mounted
        Script->>Script: read the path and skip if empty<br/><i>Guest Buildroot script API — S41ape-nfs start()</i>
        opt export path is nonempty
            loop stop after success or ten attempts
                Script->>Mount: attempt mount using the fixed service ports<br/><i>BusyBox mount CLI — mount -t nfs -o vers=3,proto=tcp,mountproto=tcp,port=3049,mountport=3050,nolock,noacl</i>
                Mount->>Host: request private-link mount<br/><i>NFSv3 — MOUNT and NFS procedures</i>
                Host-->>Mount: return mount result when reachable<br/><i>NFSv3 — mount status</i>
            end
            Note over Init,Script: If all attempts fail, warn and continue local boot
        end
    end
```

The function contract is described in the
[Guest Buildroot Userspace Script Reference](../implementation/a9-userspace.md#development-nfs-mount).
The script mounts the development share at `/mnt/host`. The managed launcher
validates and supplies the export path. The guest
skips an absent or empty property and does not repeat absolute-path
validation. If all ten mount attempts fail, it warns and continues boot
without the share. The script is tested without hardware by
[Buildroot Userspace NFS Policy](../verification/components.md#buildroot-userspace-nfs-policy)
and end to end by [Time, Entropy, and NFS](../verification/system.md#time-entropy-and-nfs).

| Obligation | Evidence |
|---|---|
| Skip absent export policy and leave an existing mount in place | The component policy test supplies Device Tree and mount-table fixtures and checks which cases invoke mount. |
| Bound retries and continue local boot after a failed optional mount | The component test injects mount failures and checks the retry limit and warning behavior. |
| Mount the real private export | The system case requires `/mnt/host` to be mounted and reads the exported fixture over the private link. |

#### Recovery NFS-root handoff

For recovery-mediated NFS root, mount moves performed while the
original init is still executing can be reversed on failure. Invoking
`switch_root` hands execution over irrevocably. Failure at or beyond this
boundary is terminal to that boot and reopening the recovery shell is not
guaranteed.

```mermaid
sequenceDiagram
    participant Init as Recovery /init
    participant DT as /proc/device-tree/chosen
    participant Net as Guest eth0 and IP configuration
    participant Host as Host NFS Server
    participant Root as Exported /sbin/init

    Init->>Init: mount procfs, sysfs, and devtmpfs before reading policy
    Init->>DT: read root-export path<br/><i>Device Tree filesystem ABI — /proc/device-tree/chosen/tuxonape,nfs-root</i>
    Init->>Net: wait for eth0, then configure address<br/><i>network-device userspace ABI — ip link and ip address</i>
    Init->>Host: mount root with bounded retries<br/><i>NFSv3 — vers=3,proto=tcp,mountproto=tcp,port=3049,mountport=3050,nolock,noacl</i>
    Init->>Init: validate target init executable<br/><i>Guest recovery-init contract — /newroot/sbin/init</i>
    alt root contains executable /sbin/init
        Init->>Init: attempt to move /dev, /proc, and /sys<br/><i>Linux mount and process ABI — mount --move</i>
        alt all moves succeed
            Init->>Root: attempt the final handoff<br/><i>Linux mount and process ABI — exec switch_root /newroot /sbin/init</i>
            Note over Init,Root: Failure of the final handoff has no local fallback
        else a move fails
            Init->>Init: undo completed moves in reverse order and unmount the export<br/><i>Linux mount and process ABI — mount --move and umount</i>
            opt Rollback succeeds
                Init->>Init: execute recovery init<br/><i>BusyBox process interface — exec /sbin/init</i>
            end
        end
    else missing, unavailable, or invalid
        Init->>Init: execute recovery init<br/><i>BusyBox process interface — exec /sbin/init</i>
    end
```

The generated recovery archive is the default Buildroot initramfs with this
early `/init` added. It starts as PID 1 in the stock initramfs with exclusive
mount control. The real directories `/proc`, `/sys` and `/dev` must be
reachable and either bare or already mounted with their corresponding
kernel filesystems. In this bootstrap environment, before an authoritative
mount table is available, BusyBox `mountpoint` selects which mounts are
needed. Do not invoke this bootstrap in an existing or shared mount namespace.
Missing policy, unavailable networking or export, and
a missing executable target init fall back to the local root. The default
retry count is 30 each for device discovery and NFS mounting, with one second
between attempts. Mount durations are additional.

A failed move restores earlier pseudo-filesystem moves before local init.
If a pseudo-filesystem cannot be restored, early init reports the error
and exits after trying the remaining restores. A missing target init or
failed move then attempts to unmount the candidate root. If unmount fails
after the pseudo-filesystems have been restored, local recovery can still
start and reports the residual mount as degraded recovery. The final
`exec switch_root` has no fallback if it fails. The shell
entry point is described in the
[Guest Buildroot Userspace Script Reference](../implementation/a9-userspace.md#nfs-root-recovery-handoff).
The validated root may be the Buildroot target tree or another compatible
custom tree; the recovery policy deliberately depends only on the private-link
mount and executable `/sbin/init` contract. Ubuntu's named profile uses the
separate direct kernel NFS-root design instead.

Source layout, build, configuration, boot, and access instructions are in the
[Buildroot Source Guide](../../guest/buildroot/README.md#buildroot-userspace).
