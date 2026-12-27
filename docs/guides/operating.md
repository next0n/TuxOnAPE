<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Operating the A9

`scripts/ape-linux` is the command and service process for one detached APE Service
and A9 Linux instance. Install the host prerequisites and build the selected
configuration before starting it. See [Getting Started](getting-started.md#getting-started).
Start the prepared default Buildroot guest with:

```sh
./scripts/ape-linux start
```

The default allocation is 256 MiB. Startup selects the characterized maximum
A9 rate, a 408 MHz APE fabric, TAP `ape0`, and outbound NAT through the host's
default IPv4 route.

## Boot profiles

Choose one start command for the prepared profile. Stop a running guest
with `./scripts/ape-linux stop` before starting another. The build steps for
both standard profiles are in [Getting Started](getting-started.md#choose-and-build).

### Buildroot

```sh
./scripts/ape-linux start buildroot
```

### Ubuntu

```sh
./scripts/ape-linux start ubuntu
```

The Ubuntu profile uses `build/ubuntu-rootfs` over the private TAP and enables
outbound NAT by default. Use `--no-nat` to retain only the private link.

### Diagnostic and custom profiles

Build the minimal diagnostic guest before starting it:

```sh
make -j2 diagnostic &&
  ./scripts/ape-linux start diagnostic
```

Its console prompt can report kernel identity, memory, interrupts, and
mounts. See [Diagnostic guest and probes](../../diagnostic/README.md#linux-diagnostic-prompt).

To boot your own image, build the host components and common guest artifacts:

```sh
make -j2 host monitor kernel dtb
```

Then pass the path to your ARMv7 initramfs with an executable `/init` as the
profile argument. Diagnostic and custom profiles start without TAP or NAT by
default. Use `--tap NAME` to request a TAP and `--nat` to request outbound NAT.

The explicit `--nfs-root DIR buildroot` form remains a separate
recovery-mediated configuration. It boots the Buildroot-derived recovery
initramfs, mounts and validates `DIR`, then calls `switch_root`; it is not an
alias for the Ubuntu profile. See [Buildroot over NFS](nfs.md#buildroot-over-nfs)
for recovery setup and [Ubuntu over NFS](nfs.md#ubuntu-over-nfs) for Ubuntu
provisioning and persistence.

## Resource and clock configuration

The APE Service accepts guest-memory and fixed-lifetime clock policy when an
instance starts. Examples:

```sh
./scripts/ape-linux start --ram-size 192M buildroot
./scripts/ape-linux start --a9-rate 422400000 --ape-rate 204000000 buildroot
./scripts/ape-linux start --emc-floor 102000000 buildroot
```

### Guest RAM

The default allocation is 256 MiB. The loader calculates the real monitor,
kernel, DTB, and initramfs extent and rejects an allocation that is too small
before opening the APE device. The APE KMD's `max_ram_mb` module parameter is
an independent safety ceiling.

The allocation consists of host pages mapped through the Tegra SMMU as one
contiguous A9 IOVA window; it is not a statically reserved physical carveout.

### Clock policy

The default policy uses the clock framework's characterized maximum A9 rate,
a 408 MHz APE fabric, and automatic EMC floor selection. Automatic policy
requests a 102 MHz floor at A9 rates of 204.8 MHz or higher and requests no
floor below that threshold. Use `--emc-floor HZ` to override it. The launcher
normalizes numeric input to decimal Hz, rejects zero for explicit A9 and
APE rates, and accepts an explicit zero EMC floor. Values must fit the
host module's rate type. A numeric A9 rate must yield a whole-Hz timer
frequency that fits the guest Device Tree cell. The Tegra clock tree must
also accept numeric A9 and APE rates exactly. A probe that cannot establish
the requested rates fails with the A9 held in reset.

Clock policy is fixed before boot. The APE KMD reports the actual divided timer
input, the APE Service writes it into the guest DT, and the boot operation
validates the same contract again immediately before reset release. Live A9
DVFS is deliberately unsupported because it would require a guest-visible
clocksource transition protocol.

Module removal restores inherited clock and bandwidth policy. See
[Architecture — Clock and Timer Policy](../architecture/system.md#clock-and-timer-policy)
for the design and [Clock Qualification](../verification/system.md#clock-qualification)
for the boot-time rate check.

## Console and logs

Attach directly to the persistent PTY:

```sh
screen /run/tuxonape/ape-console
```

Detach with `Ctrl-A D`. Killing a screen window does not stop the APE Service;
the same command can open the PTY again. The captured raw console stream is
stored in `/var/log/tuxonape/ape-console.log`. The managed service keeps its
logs in this root-owned directory. The files are root-owned and mode `0644`,
so any local user can read them with `ape-linux log` without sudo.
Managed console, supervisor, and NFS captures each rotate at 8 MiB and
retain one previous file with the suffix `.1`. The console PTY stays active
across rotation. Use `ape-linux log -f` to follow the active file. Console
capture failures leave the PTY active. Supervisor and NFS capture failures
discard subsequent output so that producers can continue.
Logs from earlier versions may still be in the checkout's `run/` directory.
A named screen frontend is also available:

```sh
./scripts/ape-linux console
```

Inspect the service or follow its log with:

```sh
./scripts/ape-linux status
./scripts/ape-linux log -f
```

The last committed configuration is the policy used by `restart`. The current
supervisor's backend snapshot shows the TAP, NAT, and NFS setup established
at startup. For example, an export can remain listed after the NFS server
exits. Status queries the host IPv4 address separately. While a service is
starting, saved settings may describe an earlier launch.

While running, `status` also reports cumulative boot/reset, mailbox and
doorbell activity, console bytes/backlog/drops, Ethernet packets/bytes/errors,
and boot-sampled clocks. Device activity remains cumulative across a retained reboot. Console and Ethernet counts are 32-bit generation-local values and can wrap.

## Lifecycle commands

```sh
./scripts/ape-linux reboot
./scripts/ape-linux restart
./scripts/ape-linux stop
```

- `start` creates an instance. If one already exists, stop it before starting
  with a different configuration.
- `reboot` performs an in-place cold reset and reload while retaining the APE
  Service, `apectl` process, PTY, TAP, and RAM allocation.
- `restart` performs a full privileged stop/start using the last successful
  configuration, with a short settling interval between APE KMD removal and
  reprobe for the shared Tegra clock and EMC frameworks.
- `stop` is idempotent, requests orderly guest poweroff, falls back to forced
  reset after ten seconds, and unloads only a module loaded by that service.

Guest `reboot` uses the retained in-place reset path, so an attached console
continues into the next boot. Guest poweroff ends the service after the host
observes the completed shutdown.

If `stop` reports an unconfirmed reset or incomplete cleanup, run it again
before starting another guest. The driver retains the A9 memory mapping until
reset is confirmed. Leave the kernel module in place during recovery. If it
was already removed manually, run `stop` to confirm its absence and retire the
old ownership record before loading it again. If recovery still cannot confirm
reset, reboot the host.

`start` and `restart` return success after the new service commits and
acknowledges startup. If acknowledgement times out, check `ape-linux status`
before retrying. The new service may already be running. On `restart`, the
old service has stopped by that point.

## Privilege model

`start`, `reboot`, `restart`, and `stop` request root authorization. Before the
sudo prompt, `ape-linux` states why that command needs it. These commands may
load or unload the APE KMD, program clocks and reset, allocate DMA memory,
create or remove the TAP, and modify narrowly scoped host network state.

`status`, `log`, and `console` remain unprivileged, as does SSH access to the
guest. The service's root-owned control FIFO accepts only `reboot` and `stop`;
it does not grant the invoking user raw KMD, register, DMA, clock, or network
administration access. See
[Host APE Service Architecture — Privilege Boundary](../architecture/ape-service.md#privilege-boundary)
for the design-level decomposition.
