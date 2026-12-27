#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
root_dir=${UBUNTU_ROOTFS_OUT:-"$project_dir/build/ubuntu-rootfs"}
# shellcheck source=guest/ubuntu/version.env
. "$project_dir/guest/ubuntu/version.env"

[ "$#" -eq 0 ] || { echo "usage: $0" >&2; exit 2; }
build_info=$root_dir/usr/share/tuxonape/build-info
package_manifest=$root_dir/usr/share/tuxonape/packages.manifest
if [ -d "$root_dir" ] && [ "$(id -u)" -ne 0 ] &&
   { [ ! -x "$root_dir" ] ||
     { [ -d "$root_dir/usr/share/tuxonape" ] &&
       [ ! -x "$root_dir/usr/share/tuxonape" ]; } ||
     { [ -f "$build_info" ] && [ ! -r "$build_info" ]; } ||
     { [ -f "$package_manifest" ] && [ ! -r "$package_manifest" ]; }; }; then
	echo "Validating the existing Ubuntu root requires root access to protected files."
	exec sudo -- env "UBUNTU_ROOTFS_OUT=$root_dir" "$0"
fi
[ -x "$root_dir/sbin/init" ] || {
	echo "prepared Ubuntu root is unavailable at $root_dir" >&2
	exit 1
}

for path in / /sbin/init /etc/passwd /etc/shadow; do
	uid=$(stat -c %u "$root_dir$path")
	[ "$uid" -eq 0 ] || {
		echo "Ubuntu root ownership mismatch: $path is owned by UID $uid" >&2
		exit 1
	}
done
grep -q '^ID=ubuntu$' "$root_dir/etc/os-release"
grep -q '^Name=eth0$' "$root_dir/etc/systemd/network/10-ape.network"
grep -q '^Address=192.168.77.2/30$' "$root_dir/etc/systemd/network/10-ape.network"
grep -q '^PermitRootLogin yes$' "$root_dir/etc/ssh/sshd_config.d/10-tuxonape.conf"
grep -q '^PermitEmptyPasswords yes$' "$root_dir/etc/ssh/sshd_config.d/10-tuxonape.conf"
[ "$(readlink "$root_dir/sbin/init")" = ../lib/systemd/systemd ]
[ -L "$root_dir/etc/systemd/system/getty.target.wants/tuxonape-getty.service" ]
[ "$(readlink "$root_dir/etc/systemd/system/serial-getty@hvc0.service")" = \
	/dev/null ]
grep -F -q " hvc0 \$TERM" \
	"$root_dir/etc/systemd/system/tuxonape-getty.service"
[ "$(readlink "$root_dir/etc/systemd/system/default.target")" = \
	/usr/lib/systemd/system/multi-user.target ]
[ -L "$root_dir/etc/systemd/system/multi-user.target.wants/systemd-networkd.service" ]
[ -L "$root_dir/etc/systemd/system/multi-user.target.wants/ssh.service" ]
[ -x "$root_dir/usr/bin/udevadm" ]
[ -x "$root_dir/usr/lib/systemd/systemd-udevd" ]
grep -Fx -q "ubuntu_base_version=$UBUNTU_BASE_VERSION" "$build_info"
grep -Fx -q "ubuntu_base_arch=$UBUNTU_BASE_ARCH" "$build_info"
grep -Fx -q "ubuntu_base_sha256=$UBUNTU_BASE_SHA256" "$build_info"
grep -Fx -q "ubuntu_apt_snapshot=$UBUNTU_APT_SNAPSHOT" "$build_info"
grep -Eq '^systemd(:armhf)?[[:space:]]' "$package_manifest"
grep -Eq '^openssh-server(:armhf)?[[:space:]]' "$package_manifest"

echo "Ubuntu rootfs validation: passed"
