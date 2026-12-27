<!-- SPDX-License-Identifier: GPL-2.0-only -->

# A9 Linux

This directory tracks the configuration and ordered patch series applied to
the pinned upstream ARM kernel. The A9 platform model and driver interactions
are documented in
[Guest Linux Drivers Architecture](../../docs/architecture/a9-linux.md#guest-linux-drivers).

## Patch organization

The series is dependency ordered:

1. platform selection;
2. secondary AGIC support;
3. shared doorbell provider;
4. HVC console;
5. Ethernet driver;
6. lifecycle control;
7–8. host time/entropy services and RTC correction;
9, 11–12. crash reporting and follow-up correctness fixes; and
10 and 13. development-only oops and hang test triggers;
14. RTC snapshot retry correctness.

`make check-guest` compiles the actual patched RTC reader with scripted
snapshot changes on the host. It does not modify the kernel checkout, rebuild
images, or boot the A9. See the
[Guest RTC Snapshot Reader verification design](../../docs/verification/components.md#guest-rtc-snapshot-reader).

The test triggers require `CONFIG_APE_CRASH_TEST` and should be disabled in a
production configuration. Shared headers are copied into the patched kernel
tree because an upstream kernel build cannot include repository-external
project paths; static ABI checks compare those copies with `include/`.

## Build and configuration

```sh
make kernel
```

`build.sh` applies the tracked patches idempotently, constructs `.config`
from `ape.config`, and keeps all output under `build/linux-6.12/`. It preserves
the top-level GNU Make jobserver when called by a parallel build.

Use `make kernel-menuconfig` to update the minimal tracked `ape.config` and
`make kernel-defconfig` to reconstruct the output configuration. `KERNEL_SRC`,
`KERNEL_OUT`, and `CROSS_COMPILE` may override source, output, and toolchain
locations without modifying the upstream tree.

## Verification

`make check-patches` tests fresh application and repeated validation of the
complete series using committed files from the pinned kernel, then runs
`tests/check_kernel_patches.sh` for patch style checks. The fresh-application
test does not modify the existing kernel checkout or its build artifacts.
`guest/verify-sources.sh` verifies the pinned upstream revision and complete
tracked patch result. Hardware commands are indexed in the
[Test Execution Guide](../../tests/README.md#system-test-commands).

## Patch application and recovery

Fetching a missing kernel stages the pinned checkout and applies the complete
series before publishing it at `external/linux-6.12`. Existing checkouts are
validated without applying newly added patches; the build or configuration
command applies the remainder under the kernel-output lock.

Validation accepts only an exact, complete prefix of the tracked series.
Application uses Git for both the expected contents and the remaining working
tree delta, without changing the real Git index. Git checks the remaining
delta before writing it and does not create `.orig` or `.rej` files. Repeating
fetch or build therefore accepts the result without reapplying patches.

Older GNU `patch` application could leave `.orig` backups when hunks needed
offsets or fuzz. These untracked files cause exact-prefix validation to fail
even if the patched source is correct. On rejection, inspect the reported Git
status and preserve any local work. Move confirmed obsolete backups outside
the kernel checkout and retry `make fetch-kernel`. Do not blindly reset or
delete a rejected tree: validation also rejects genuine local edits and a
different patch series. A failing tracked patch reports its filename and the
kernel HEAD so the pinned revision and patch input can be checked separately.
