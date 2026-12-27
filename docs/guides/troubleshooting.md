<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Troubleshooting

Start with the service's own state and logs. They distinguish a live instance,
a completed guest failure, and stale state without changing hardware:

```sh
./scripts/ape-linux status
./scripts/ape-linux log service
./scripts/ape-linux log console
./scripts/ape-linux log crash
```

Avoid manually removing runtime files, TAP devices, firewall rules, or the APE
KMD while a service is alive. `ape-linux stop` is idempotent and is the normal
way to converge on asserted A9 reset and owned-resource cleanup.

## Module does not build

The APE KMD requires the prepared tree for the running host kernel, not only
userspace headers:

```sh
uname -r
ls -l "/lib/modules/$(uname -r)/build"
test -r "/lib/modules/$(uname -r)/build/Module.symvers"
```

If these do not describe the kernel currently running on the Jetson, prepare
and install its matching build tree before rebuilding `host-module`. A module
from another host kernel may compile but will not have compatible vermagic or
symbols.

## APE device is busy or absent

NVIDIA's `nvadsp` and TuxOnAPE's `ape_linux_host` target the same platform
device and cannot own it together. Inspect ownership before changing it:

```sh
lsmod | grep -E '^(nvadsp|ape_linux_host)\b'
readlink /sys/bus/platform/devices/702ef000.adsp/driver
./scripts/ape-linux status
```

Stop software using NVIDIA's ADSP environment before unloading `nvadsp`.
Likewise, stop a live TuxOnAPE instance through `ape-linux stop` rather than
forcing module removal. If neither driver owns the device, inspect the service
log and host kernel log for probe, clock, SMMU, or symbol errors.

## Start fails or stale state is reported

`ape-linux start` checks its PID files and removes stale runtime endpoints only
when no service is alive. First use `status`, then retry `stop` and `start`.
Do not delete `/run/tuxonape` merely because a previous command failed: it
also records ownership needed for narrow cleanup.

Check the start command's output, `ape-linux status`, and the service and host
kernel logs. Common causes include a conflicting driver, a module built for
another kernel, an image larger than the requested RAM, or a clock request
the hardware cannot select exactly.

The service log can still contain an earlier run if startup fails before
capture opens. This can happen when a previous log writer is still draining,
when the runtime or log directory fails its ownership checks, or when
cleanup is still pending. If the log timestamp predates your attempt, check
the current status and the managed paths:

```sh
./scripts/ape-linux status
ls -ld /run/tuxonape /var/log/tuxonape
ls -l /var/log/tuxonape
```

Both directories must be root-owned with mode `0755`. Existing managed log
files must be root-owned regular files with one link and mode `0644`. Let
previous capture finish before retrying. Keep the runtime records available
for `ape-linux stop` to finish cleanup.

## Console cannot be attached

The stable console path exists only after the detached service reports ready:

```sh
./scripts/ape-linux status
screen /run/tuxonape/ape-console
```

Use `Ctrl-A D` to detach. Closing or killing a `screen` client does not stop the
PTY backend; a new client can open the same path. If `status` reports the
console unavailable, inspect the service and console logs rather than creating
the symlink manually. `/var/log/tuxonape/ape-console.log` remains the raw boot log
even when no terminal was attached.

## Private network or NAT does not work

Check the private link before diagnosing external access:

```sh
./scripts/ape-linux status
ip address show ape0
ping -c 3 192.168.77.2
```

If the guest is reachable but the internet is not, `status` shows whether NAT
is active and which uplink was selected. To change network policy, run
`./scripts/ape-linux stop`, then repeat your original `start` command with
`--uplink NAME` or `--no-nat` before the profile argument. The `restart`
command reuses the saved policy. TuxOnAPE does not write
persistent network or firewall configuration; cleanup removes only rules
recorded as owned by the current service.

If the private link works but sporadic pings are slower than a continuous
ping, see [Performance Observations](performance.md#measured-behavior) for
measurements of that pattern under different host CPU clock states.

If startup reports incomplete NAT cleanup, first run `ape-linux stop` to
retry any recorded recovery. If the service log says ownership could not
be saved, inspect its `NAT cleanup incomplete` line for the TAP, uplink,
and each outstanding rule or forwarding flag. Compare the live forwarding
and masquerade rules to the recorded interface, private subnet, and service
comment. Remove only the changes identified as service-owned, preserving
pre-existing rules. Restore IPv4 forwarding only if the service enabled it
and no other host operation now requires it. Confirm the affected state
before starting again. A stopped service can still leave host state behind
when the recovery record could not be saved. If the log instead reports
an obsolete record that could neither be removed nor cleared, verify that
the recorded host changes are already absent before clearing the stale
record with the required privileges.


## SSH reports a changed host key

Buildroot rebuilds reuse the Dropbear key under `build/ape-host-keys/`.
Deleting that ignored directory or changing `APE_DROPBEAR_KEY_DIR`
intentionally creates a new identity. Ubuntu instead keeps OpenSSH keys in
the provisioned `build/ubuntu-rootfs/` tree; reprovisioning that tree may
replace them. Switching profiles at the same private guest address also
changes the presented key. Confirm the active profile and expected key from
the guest console before removing the obsolete entry and reconnecting:

```sh
ssh-keygen -R 192.168.77.2
ssh root@192.168.77.2
```

Unexpected Buildroot rotation means the persistent key directory was
unavailable during the root-filesystem build. For Ubuntu, confirm that the
NFS-root tree was intentionally reprovisioned or that you changed profiles.
Inspect the running guest before accepting an unexpected key.

## Ubuntu PID 1 fails during boot

If Ubuntu 24.04 `armhf` reports `The futex facility returned an unexpected
error code` before login, check that the guest kernel was built with the
tracked configuration. It enables `CONFIG_COMPAT_32BIT_TIME` for the legacy
futex syscall used by glibc. An illegal-instruction message accompanying
this error can come from glibc's fatal exit path. Rebuild with `make ubuntu`
to refresh the guest artifacts and reuse the existing root.

## Guest panic or forced shutdown

`ape-linux status` reports the last APE Service termination reason. For a Linux
panic, check `/var/log/tuxonape/ape-crash.log` first. If the service could not write the
report there, check `/var/log/tuxonape/ape-linux-service.log` for the summary and available
kernel-log tail. Reset-stage exceptions and boot-descriptor errors also appear
in the service log. If guest poweroff does not complete within the shutdown
timeout, the service attempts forced reset. Preserve the
service, console, crash, and host kernel logs when diagnosing either case.

The guarded tests and their disruption levels are listed in the
[Test Execution Guide](../../tests/README.md#test-execution-guide). Do not
run a hardware test concurrently with a normal service instance.
