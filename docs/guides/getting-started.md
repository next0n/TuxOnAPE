<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Getting Started

This guide prepares an NVIDIA Jetson Nano host and boots one of the two
supported A9 userspace configurations for the first time. Choose the
configuration before fetching sources: Ubuntu does not require Buildroot.
Keep the checkout in a directory whose resolved path has no spaces, tabs,
or newlines. For Ubuntu, the resolved path must also contain no commas
because it becomes part of the NFS-root boot options.

## Choose a guest configuration

Both configurations use the same Guest Linux Kernel, Host APE Kernel Driver,
Host APE Service, Guest Boot Monitor, console, and lifecycle controls. Their root
filesystems and boot mechanisms differ:

| Configuration | Root filesystem | Choose it when |
|---|---|---|
| Buildroot | Self-contained BusyBox/uClibc initramfs | You want the smallest default image, recovery independence, or the complete transport test environment |
| Ubuntu | Ubuntu Base `armhf` mounted directly over NFS | You want systemd, OpenSSH, APT, or a familiar multi-user environment without building Buildroot |

## Host requirements

### Tested platform

| Item | Hardware-tested baseline | Compatibility status |
|---|---|---|
| Board and SoC | NVIDIA Jetson Nano Developer Kit (`p3448-0000-a02`); NVIDIA Tegra X1 (T210) | Other boards and Tegra generations are unsupported |
| Host memory and CPUs | 4,055,888 KiB reported RAM; four online Cortex-A57 CPUs | Recorded because memory capacity and host scheduling affect builds and performance |
| Host OS and BSP | Ubuntu 18.04.6 LTS; NVIDIA L4T R32.7.1, GCID 29818004 | Other L4T releases are untested |
| Host kernel | NVIDIA Linux 4.9.253; matching `nvidia-l4t-kernel` and `nvidia-l4t-kernel-headers` R32.7.1 packages | Requires the matching prepared external-module tree and exported Tegra interfaces |
| A9 guest kernel | Linux 6.12.112 | Pinned and patched by this repository |
| A9 userspace | Buildroot 2025.02.18 with uClibc/BusyBox; Ubuntu Base 24.04.5 `armhf` | Both configurations are pinned and configured by this repository |

“Tested” describes the configuration for which this repository records
hardware evidence; it is not a claim that nearby BSP or kernel versions are
incompatible. Such versions may require adapting the Host APE Kernel Driver's downstream
Tegra interfaces and must be qualified independently.

### Install host packages

Run the build as your ordinary host user. On the tested Ubuntu 18.04 host,
install the common build and runtime tools:

```sh
sudo apt-get update
sudo apt-get install \
  git build-essential gcc-arm-linux-gnueabihf libc6-dev-armhf-cross \
  bc bison flex cpio rsync file patch wget curl pkg-config autoconf automake \
  device-tree-compiler libssl-dev libelf-dev libfdt-dev libtirpc-dev \
  libncurses5-dev python3 screen openssh-client iproute2 iptables \
  iputils-ping procps util-linux kmod sudo ca-certificates
```

The Ubuntu `universe` component supplies packages such as `dropbear-bin`,
`iperf3`, `shellcheck`, and `graphviz`. If it is disabled, enable it before
installing those packages:

```sh
sudo apt-get install software-properties-common
sudo add-apt-repository -y universe
sudo apt-get update
```

Install the packages for the guest you selected. Install both sets for the
full hardware verification suite.

For Buildroot, install its host tools and the Dropbear key generator:

```sh
sudo apt-get install perl unzip xz-utils bzip2 dropbear-bin
```

For Ubuntu, install the tools and keyring used to verify the Base archive:

```sh
sudo apt-get install gpgv ubuntu-keyring
```

Ubuntu provisioning runs `armhf` binaries inside a chroot. The stock
Jetson Nano kernel on the tested L4T release runs them natively. First-time
provisioning needs working host DNS and access to the pinned Ubuntu archive
and APT snapshot. Both guest builds fetch missing pinned sources and
packages over the network.

For hardware verification, follow the package and board preflight in the
[Test Execution Guide](../../tests/README.md#run-all-hardware-tests).
Install `shellcheck` to run `make check` or `make check-shell`.
For generated HTML, follow [Documentation Build](../README.md#dependencies-and-build).

The hardware-tested host used GCC/Linaro 7.5.0, GNU Make 4.1, Python 3.6.9,
Doxygen 1.8.13, and ShellCheck 0.4.6. These record the tested versions.

### Clone the repository

On the GitHub repository page, copy the HTTPS clone URL from **Code**.
On the Jetson, replace `REPOSITORY_URL` with that URL and run:

```sh
git clone REPOSITORY_URL TuxOnAPE
cd TuxOnAPE
```

If you already cloned the repository, enter that checkout instead. Run the
remaining project commands from the checkout root.

### Install the matching host kernel headers

The Host APE Kernel Driver is an external module built against the running
Jetson kernel. NVIDIA's standard Jetson Linux installation provides the
prepared module tree in the `nvidia-l4t-kernel-headers` package. The package
installs the headers under `/usr/src` and creates the `build` and `source`
links under `/lib/modules/<kernel-release>/`; see NVIDIA's
[Jetson Linux package documentation](https://docs.nvidia.com/jetson/l4t/Tegra%20Linux%20Driver%20Package%20Development%20Guide/getting_started.html#nvidia-l4t-kernel-headers).

First check whether the matching tree is already installed. The command exits
with status zero when all three checks pass. Use `echo $?` immediately after
the block to see the result.

```sh
KERNEL_BUILD="/lib/modules/$(uname -r)/build"
test -r "$KERNEL_BUILD/include/generated/utsrelease.h" &&
  test -s "$KERNEL_BUILD/Module.symvers" &&
  test "$(uname -r)" = "$(sed -n 's/^#define UTS_RELEASE "\(.*\)"/\1/p' \
  "$KERNEL_BUILD/include/generated/utsrelease.h")"
```

If any check fails on an otherwise stock Jetson Linux installation, install
the header package at the **same package version** as the installed kernel:

```sh
HOST_KERNEL_PACKAGE="$(dpkg-query -W -f='${Version}' nvidia-l4t-kernel)"
sudo apt-get update
sudo apt-get install "nvidia-l4t-kernel-headers=$HOST_KERNEL_PACKAGE"
```

Specifying the version is intentional: installing the repository's newest
headers could also upgrade the kernel and other BSP packages, after which the
new kernel would not be running until a reboot. Repeat the checks above after
installation.

For a custom host kernel, the NVIDIA header package is not sufficient. Point
`/lib/modules/$(uname -r)/build` at the matching prepared build tree instead.
It must contain the exact configuration and generated headers used by the
running kernel, plus `Module.symvers` from its full build; `modules_prepare`
alone does not generate that file. See NVIDIA's
[Kernel Customization](https://docs.nvidia.com/jetson/archives/l4t-archived/l4t-3275/Tegra%20Linux%20Driver%20Package%20Development%20Guide/kernel_custom.html)
and the Linux kernel's
[external-module documentation](https://docs.kernel.org/kbuild/modules.html).

In either case, the resulting prepared tree must be available at:

```text
/lib/modules/$(uname -r)/build
```

Userspace headers from `headers_install` alone are insufficient.

### Privilege readiness

The account starting TuxOnAPE must be allowed to use `sudo`. `ape-linux`
explains the hardware and host-network changes required by each lifecycle
command before requesting authorization interactively; passwordless sudo is
not required. Sites may confirm access ahead of time with `sudo -v`, but the
normal `start`, `reboot`, `restart`, and `stop` commands handle authorization
themselves. Attaching to the console, reading logs or status, and connecting to
the guest over SSH do not request root privileges.

Lifecycle authorization trusts this checkout and its build outputs: the
launcher runs project scripts and tools as root and may load the built kernel
module. Anyone able to modify those inputs can change what the authorized
root command executes. This development workflow does not isolate root from
the repository's writers; use a checkout and artifacts you trust.

### Release the APE from NVIDIA's driver

Stop software using NVIDIA's ADSP OS. If `lsmod` lists `nvadsp`, unload it
before starting TuxOnAPE:

```sh
sudo modprobe -r nvadsp
```

If the driver cannot be released, inspect the platform binding before
continuing. See [APE device is busy or absent](troubleshooting.md#ape-device-is-busy-or-absent).

<a id="choose-fetch-and-build"></a>

## Choose and build

Run the commands for **one** configuration from the checkout root on the
Jetson Nano. To switch configurations later, stop the running guest with
`./scripts/ape-linux stop` before using the other configuration's start
command.

### Buildroot configuration

Build the complete configuration; missing pinned sources are fetched automatically:

```sh
make -j2 buildroot
```

Start the default Buildroot configuration:

```sh
./scripts/ape-linux start
```

### Ubuntu configuration

Build the direct-NFS configuration. The build fetches missing inputs
automatically. First-time provisioning requests sudo to preserve numeric
file ownership.

```sh
make -j2 ubuntu
```

Start the Ubuntu configuration:

```sh
./scripts/ape-linux start ubuntu
```

Later builds, starts, and restarts reuse the completed root and preserve
installed packages and user files. Changing the kernel or provisioning pins
does not replace it. A retry prepares an incomplete root again and keeps
the previous tree as a backup. See
[NFS Storage and Root Filesystems — Ubuntu over NFS](nfs.md#ubuntu-over-nfs).
The A9 kernel mounts the prepared tree directly over the
private NFS link; no initramfs, `switch_root`, or Buildroot output is used.

Plain `make` selects Buildroot. `make all` builds both configurations plus
diagnostics and test helpers, including first-time Ubuntu provisioning.
System package installation and matching host-kernel headers remain prerequisites.
For the single command that runs the full verification suite and writes its
report, see the [Test Execution Guide](../../tests/README.md#update-verification-reports).

The first guest build is substantial. For routine updates, stop the running
guest, then repeat the same build and start commands for your profile. Keep the
ignored `build/` and `external/` directories to reuse outputs and downloaded
sources. For a clean rebuild, stop the guest and back up any data in its
writable NFS root before running `make clean`. Then repeat the build
command. See [Clean builds](building.md#clean-builds) for component-specific
cleanup.

## Connect and stop

`ape-linux` explains its privileged setup and requests sudo authorization,
synchronizes files before releasing the A9, and returns when the Host APE Service
and console PTY are ready. Attach to the reconnectable console without sudo:

```sh
screen /run/tuxonape/ape-console
```

Wait for the guest login prompt, then detach with `Ctrl-A D`. Both
configurations use `192.168.77.2` on the default private link and permit
blank-password root SSH. If you have used a different guest profile at this
address, see [SSH reports a changed host key](troubleshooting.md#ssh-reports-a-changed-host-key)
before reconnecting.

```sh
ping -c 3 192.168.77.2
ssh root@192.168.77.2
```

After leaving the SSH session, inspect and stop the running instance:

```sh
./scripts/ape-linux status
./scripts/ape-linux stop
```

Continue with [Operating the A9](operating.md#operating-the-a9) for lifecycle
semantics and [Networking and Remote Access](networking.md#networking-and-remote-access)
for link and NAT options. If a build, start, console, or network step fails,
use [Troubleshooting](troubleshooting.md#troubleshooting) before changing live
hardware state manually. Ubuntu provisioning, NFS-root boot, security limits,
and its guarded hardware test are described under
[Ubuntu over NFS](nfs.md#ubuntu-over-nfs).
