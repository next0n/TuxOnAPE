#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher="$project_dir/scripts/ape-linux"
root_dir=${UBUNTU_ROOTFS_OUT:-"$project_dir/build/ubuntu-rootfs"}
target=${APE_TEST_TARGET:-192.168.77.2}
service_log=/var/log/tuxonape/ape-linux-service.log
runtime_dir=/run/tuxonape
console_link=/run/tuxonape/ape-console
tap_name=ape0
service_owned=0
marker=
if [ "$root_dir" != "$project_dir/build/ubuntu-rootfs" ]; then
	echo "Direct Ubuntu boot verification requires $project_dir/build/ubuntu-rootfs" >&2
	exit 2
fi

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	if [ -n "$marker" ]; then
		sudo -n rm -f -- "$root_dir/$marker" || { [ "$status" -ne 0 ] || status=1; }
	fi
	if [ "$service_owned" -eq 1 ]; then
		"$launcher" stop || { [ "$status" -ne 0 ] || status=1; }
	fi
	exit "$status"
}

guest_command()
{
	timeout 15 env SSH_ASKPASS=/bin/true SSH_ASKPASS_REQUIRE=force DISPLAY=:0 \
		setsid -w ssh -o ConnectTimeout=5 -o LogLevel=ERROR \
		-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
		-o PreferredAuthentications=password -o PubkeyAuthentication=no \
		-o NumberOfPasswordPrompts=1 root@"$target" "$@"
}

wait_for_ubuntu()
{
	attempt=1
	while [ "$attempt" -le 600 ]; do
		if guest_command 'grep -qx ID=ubuntu /etc/os-release' \
		   >/dev/null 2>&1; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.1
	done
	echo "A9 did not reach Ubuntu userspace" >&2
	return 1
}

wait_for_console()
{
	attempt=1
	while [ "$attempt" -le 300 ]; do
		if grep -F -q 'tuxonape-a9 login:' "/var/log/tuxonape/ape-console.log"; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.1
	done
	echo "Ubuntu hvc0 login prompt did not appear" >&2
	return 1
}

read_pid()
{
	pid=$(sed -n '1p' "$1")
	case $pid in
	''|*[!0-9]*) return 1 ;;
	esac
	printf '%s\n' "$pid"
}

wait_for_console_count()
{
	pattern=$1
	minimum=$2
	attempt=1
	while [ "$attempt" -le 300 ]; do
		count=$(grep -F -c "$pattern" "/var/log/tuxonape/ape-console.log" || true)
		if [ "$count" -ge "$minimum" ]; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.1
	done
	echo "Ubuntu console did not publish a new $pattern record" >&2
	return 1
}

[ "$#" -eq 0 ] || { echo "usage: $0" >&2; exit 2; }
"$project_dir/tests/ape-ubuntu-rootfs-test.sh"
if "$launcher" _service-running; then
	echo "APE Service is running; stop it before testing" >&2
	exit 1
fi
if grep -q '^nvadsp ' /proc/modules || grep -q '^ape_linux_host ' /proc/modules; then
	echo "an APE platform driver is already loaded; refusing ambiguous ownership" >&2
	exit 1
fi
if [ "$(id -u)" -ne 0 ] && ! sudo -n true; then
	echo "cached noninteractive sudo authorization is required; run sudo -v" >&2
	exit 1
fi
for command in setsid ssh; do
	command -v "$command" >/dev/null 2>&1 || {
		echo "missing host test command: $command" >&2
		exit 1
	}
done

trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

sync
service_owned=1
"$launcher" start --no-nat ubuntu
wait_for_ubuntu
status_output=$("$launcher" status)
if ! printf '%s\n' "$status_output" | grep -Fxq 'startup:     committed' ||
   ! printf '%s\n' "$status_output" | grep -Fxq '  Image: ubuntu' ||
   ! printf '%s\n' "$status_output" | grep -Fxq "NFS root:    $root_dir -> /"; then
	echo "Status did not report committed Ubuntu startup and the live NFS root" >&2
	printf '%s\n' "$status_output" >&2
	exit 1
fi
guest_command 'grep -qx systemd /proc/1/comm'
# The awk expression is intentionally interpreted by the guest shell.
# shellcheck disable=SC2016
guest_command 'awk '\''$2 == "/" && $3 ~ /^nfs/ { found = 1 } END { exit !found }'\'' /proc/mounts'
guest_command 'ip route show default | grep -Eq "^default via 192[.]168[.]77[.]1 dev eth0( |$)"'
guest_command 'networkctl --no-pager status eth0 | grep -Fq "/etc/systemd/network/10-ape.network"'
guest_command 'resolvectl dns eth0 | grep -Fq "1.1.1.1 8.8.8.8"'
guest_command 'test -r /proc/device-tree/chosen/tuxonape,nfs-root'
guest_command 'grep -qw root=/dev/nfs /proc/cmdline'
guest_command 'test ! -e /proc/device-tree/chosen/linux,initrd-start'
if grep -Fq 'Switching to NFS root' "/var/log/tuxonape/ape-console.log"; then
	echo "Ubuntu unexpectedly used the recovery initramfs" >&2
	exit 1
fi
wait_for_console

service_pid=$(read_pid "$runtime_dir/service.pid")
apectl_pid=$(read_pid "$runtime_dir/apectl.pid")
pty_target=$(readlink "$console_link")
tap_identity=$(cat "/sys/class/net/$tap_name/ifindex")
marker=.tuxonape-verify-$(cat /proc/sys/kernel/random/uuid)
guest_command "set -C; printf '%s\\n' $marker > /$marker"
sudo -n grep -Fxq "$marker" "$root_dir/$marker"
boot_count=$(grep -F -c 'Booting Linux on physical CPU' \
	"/var/log/tuxonape/ape-console.log" || true)

"$launcher" reboot
wait_for_console_count 'Booting Linux on physical CPU' $((boot_count + 1))
wait_for_ubuntu
[ "$(read_pid "$runtime_dir/service.pid")" = "$service_pid" ] || {
	echo "ape-linux PID changed across Ubuntu retained reboot" >&2
	exit 1
}
[ "$(read_pid "$runtime_dir/apectl.pid")" = "$apectl_pid" ] || {
	echo "apectl PID changed across Ubuntu retained reboot" >&2
	exit 1
}
[ "$(readlink "$console_link")" = "$pty_target" ] || {
	echo "console PTY changed across Ubuntu retained reboot" >&2
	exit 1
}
[ "$(cat "/sys/class/net/$tap_name/ifindex")" = "$tap_identity" ] || {
	echo "TAP changed across Ubuntu retained reboot" >&2
	exit 1
}
status_output=$("$launcher" status)
printf '%s\n' "$status_output" | grep -Eq '^generation:[[:space:]]+2$'
guest_command 'grep -qx systemd /proc/1/comm'
# The awk expression is intentionally interpreted by the guest shell.
# shellcheck disable=SC2016
guest_command 'awk '\''$2 == "/" && $3 ~ /^nfs/ { found = 1 } END { exit !found }'\'' /proc/mounts'

guest_command "grep -Fxq $marker /$marker && rm -- /$marker"
marker=
"$launcher" stop
service_owned=0
if ! grep -Fq 'APE guest completed orderly poweroff' "$service_log"; then
	echo "Ubuntu did not acknowledge the host-requested orderly poweroff" >&2
	exit 1
fi
if grep -Fq 'guest poweroff did not acknowledge request' "$service_log"; then
	echo "Ubuntu poweroff acknowledgement did not match the host request" >&2
	exit 1
fi
if grep -Fq 'APE poweroff timed out' "$service_log"; then
	echo "Ubuntu host-requested poweroff reached the forced-reset timeout" >&2
	exit 1
fi
if grep -q '^ape_linux_host ' /proc/modules || [ -d /sys/class/net/ape0 ]; then
	echo "A9 service resources remained after stop" >&2
	exit 1
fi

echo "APE Ubuntu NFS-root hardware test: passed"
