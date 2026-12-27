<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Guest Ubuntu Userspace

Guest Ubuntu Userspace is a supported Ubuntu Base `armhf` configuration
independent of the Buildroot initramfs. The Guest Linux Kernel mounts its provisioned tree
directly over NFSv3 and starts systemd as PID 1. Source acquisition and
provisioning policy live under `guest/ubuntu/`; the Host APE Service owns the
host-side export and boot arguments. The remainder of this page calls it
*Ubuntu userspace*.

## Static architecture

### Component context

```mermaid
flowchart LR
    Operator[Operator]
    Service[Host APE Service]
    Linux[Guest Linux Kernel]
    NFSD[Host NFS Server]

    subgraph Ubuntu[Guest Ubuntu Userspace]
        Systemd[systemd]
        Network[systemd-networkd and resolved]
        SSH[OpenSSH]
        Console[hvc0 getty]
        Packages[Ubuntu package environment]

        Systemd --> Network
        Systemd --> SSH
        Systemd --> Console
        Systemd --> Packages
    end

    Service -->|kernel boot policy| Linux
    Linux <-->|NFSv3 root| NFSD
    Linux -->|execute /sbin/init| Systemd
    Operator <-->|PTY or SSH| Ubuntu
```

### Interfaces

<!-- interface-index:start -->
| Exposed interface | Consumers | Purpose and traceability |
|---|---|---|
| <a id="interface-ubuntu-console"></a>hvc0 getty | Operator Terminal | Provide direct interactive administration over the guest console.<br/><em>Realized by:</em> [Interactive Runtime Access](#interactive-runtime-access) |
| <a id="interface-ubuntu-ssh"></a>OpenSSH service | Operator | Provide network-based guest login on the private link.<br/><em>Realized by:</em> [Interactive Runtime Access](#interactive-runtime-access) |
| <a id="interface-ubuntu-environment"></a>Ubuntu package and service environment | Developer workloads | Run conventional ARMv7 Ubuntu software and system services.<br/><em>Realized by:</em> [Interactive Runtime Access](#interactive-runtime-access) |
<!-- interface-index:end -->

### Project dependencies

<!-- project-dependency-index:start -->
| Provider | Required interfaces |
|---|---|
| [Guest Linux Drivers](a9-linux.md#guest-linux-drivers) | • [HVC console and TTY endpoint](a9-linux.md#interface-linux-console) — Supply the standard devices consumed by systemd and applications.<br/><em>Required by:</em> [Interactive Runtime Access](#interactive-runtime-access)<br/><br/>• [Ethernet network device](a9-linux.md#interface-linux-ethernet) — Supply the standard devices consumed by systemd and applications.<br/><em>Required by:</em> [Interactive Runtime Access](#interactive-runtime-access), [Direct NFS-root Operation](#direct-nfs-root-operation)<br/><br/>• [Poweroff and restart handlers](a9-linux.md#interface-linux-lifecycle) — Supply the standard devices consumed by systemd and applications.<br/><br/>• [RTC and hardware-random devices](a9-linux.md#interface-linux-time-entropy) — Supply the standard devices consumed by systemd and applications. |
| [Host APE Service](ape-service.md#host-ape-service) | • [Guest boot and mount policy](ape-service.md#interface-service-guest-boot-policy) — Mount the provisioned tree and reach host or external networks.<br/><em>Required by:</em> [Direct NFS-root Operation](#direct-nfs-root-operation) |
<!-- project-dependency-index:end -->

### External dependencies

<!-- external-dependency-index -->

### Configuration

The provisioned tree contains:

- Ubuntu Base `armhf` at the pinned and checksum-verified release;
- systemd, udev, networkd, and resolved;
- OpenSSH and a direct `hvc0` getty.

<a id="feature-map"></a>

## Dynamic architecture

### Interface-realizing features

#### Interactive runtime access

```mermaid
sequenceDiagram
    participant Init as systemd
    participant Network as networkd and resolved
    participant Access as hvc0 getty and OpenSSH
    actor Operator as Operator

    par Network and DNS units
        Init->>Network: reconcile NFS-root address and start DNS policy<br/><i>systemd unit interface — systemd-networkd and systemd-resolved</i>
    and Login service units
        Init->>Access: start console and SSH services<br/><i>systemd unit interface — tuxonape-getty.service and ssh.service</i>
    end
    Operator->>Access: attach through hvc0 or SSH<br/><i>TTY and SSH interfaces — /dev/hvc0 and OpenSSH</i>
    Access-->>Operator: provide Ubuntu command, package and service environment<br/><i>POSIX process ABI — login shell and systemd services</i>
    Note over Init,Operator: The default target is multi-user.target. Login does not trigger the target.
```

The hvc0 getty can become usable before all multi-user services complete.
Provisioning masks the generated `serial-getty@hvc0.service` and enables
`tuxonape-getty.service` directly. The replacement opens `hvc0` without the
stock unit's implicit udev device dependency. The NFS image also disables
block-device maintenance jobs that have no local disk to service.
OpenSSH and package access additionally require the persistent private-link
address, route, and DNS policy. The service-side Linux handoff therefore must
not be interpreted as Ubuntu userspace readiness.

Ubuntu enables empty-password root SSH for development on the private link.

`10-ape.network` configures external DNS servers for systemd-resolved.
Outbound DNS and normal package downloads require reachable upstream
servers through the guest's route, typically over the host's NAT. The host
does not provide a DNS forwarder for this link.

### Supporting features

#### Direct NFS-root operation

Before removing the provisioned tree, stop the APE Service and ensure no
other NFS server exports the destination. Local mount checks cannot
establish remote export ownership. A normal build reuses a complete tree.
When retrying an incomplete provisioning attempt, publishing the new root
retains the previous tree as a recovery backup. See the
[system ownership and failure model](system.md#failure-model).

```mermaid
sequenceDiagram
    participant Linux as Guest Linux Kernel
    participant Server as Host NFS Server
    participant Init as systemd

    Linux->>Server: mount provisioned Ubuntu tree as /<br/><i>NFSv3 — kernel nfsroot mount</i>
    Linux->>Init: execute /sbin/init<br/><i>Linux process ABI — execve("/sbin/init")</i>
```

The kernel has already configured `eth0` for its root mount.
[Interactive runtime access](#interactive-runtime-access) describes the
userspace startup that follows. Host-requested
poweroff remains available because the NFS export and TAP stay alive while
systemd shuts down and the guest kernel publishes completed poweroff. If that
does not happen within ten seconds of the guest lifecycle request, the host
attempts forced reset before releasing its backends.

The architecture-significant provisioning and runtime command contracts are
defined by the
[Guest Ubuntu Userspace Implementation](../implementation/ubuntu-userspace.md#guest-ubuntu-userspace-implementation).
Provisioning and operating instructions are in the
[Ubuntu Source Guide](../../guest/ubuntu/README.md#ubuntu-userspace)
and [Ubuntu over NFS Guide](../guides/nfs.md#ubuntu-over-nfs). The direct boot
is verified by
[Ubuntu Direct NFS Root](../verification/system.md#ubuntu-direct-nfs-root).

| Obligation | Evidence |
|---|---|
| Boot the selected Ubuntu root directly | The system case requires NFS at `/`, the direct kernel root argument, and no initrd or recovery handoff. |
| Restore guest services after retained reboot | The case checks a new generation and restored SSH while the same host service, PTY, TAP, and root export remain in place. |
| Preserve writable root contents and perform orderly stop | The case verifies a temporary file before and after reboot and checks the guest acknowledgement of host-requested shutdown. |


The tree is exported with `no_root_squash` on the private APE link so system
UIDs, GIDs, modes, and device metadata retain their meaning. This is a
development configuration, not a security boundary. It does not contain or
depend on the Buildroot recovery environment.
