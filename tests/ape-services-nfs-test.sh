#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher=$project_dir/scripts/ape-linux
unfsd=$project_dir/build/host/unfs3/install/sbin/unfsd
runtime_dir=/run/tuxonape
# shellcheck source=tests/verification-start-state.sh
. "$project_dir/tests/verification-start-state.sh"
target=${APE_TEST_TARGET:-192.168.77.2}
share_dir=
service_owned=0

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	if [ "$service_owned" -eq 1 ]; then
		if ! "$launcher" stop; then
			echo "failed to stop ape-linux during cleanup" >&2
			[ "$status" -ne 0 ] || status=1
			if [ -n "$start_state_backup" ]; then
				echo "Saved restart policy: $start_state_backup" >&2
			fi
			exit "$status"
		fi
	fi
	if ! restore_start_state; then
		[ "$status" -ne 0 ] || status=1
		exit "$status"
	fi
	[ -z "$share_dir" ] || rm -rf -- "$share_dir"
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

wait_for_guest()
{
	attempt=1
	while [ "$attempt" -le 100 ]; do
		if ping -q -c 1 -W 1 "$target" >/dev/null 2>&1 &&
		   guest_command 'grep -q " /mnt/host " /proc/mounts' \
				>/dev/null 2>&1; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.1
	done
	echo "A9 network/NFS service did not become ready" >&2
	return 1
}

request_guest_reboot()
{
	# The TAP remains present across a retained-session A9 reboot, so bound the
	# old SSH connection independently of the subsequent readiness check.
	timeout 5 env SSH_ASKPASS=/bin/true SSH_ASKPASS_REQUIRE=force DISPLAY=:0 \
		setsid -w ssh -o ConnectTimeout=5 -o LogLevel=ERROR \
		-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
		-o PreferredAuthentications=password -o PubkeyAuthentication=no \
		-o NumberOfPasswordPrompts=1 root@"$target" reboot
}

read_pid()
{
	pid=$(sed -n '1p' "$1")
	case $pid in
	''|*[!0-9]*) return 1 ;;
	esac
	printf '%s\n' "$pid"
}

worker_generation()
{
	awk -F= -v expected="$apectl_pid" '
		$1 == "pid" { pid = $2 }
		$1 == "state" { state = $2 }
		$1 == "generation" { generation = $2 }
		END {
			if (pid != expected || state != "running" || generation !~ /^[1-9][0-9]*$/)
				exit 1;
			print generation;
		}' "$runtime_dir/worker.status" 2>/dev/null
}

wait_for_next_generation()
{
	remaining=300
	while [ "$remaining" -gt 0 ]; do
		if after_generation=$(worker_generation) &&
		   [ "$after_generation" != "$before_generation" ]; then
			return 0
		fi
		remaining=$((remaining - 1))
		sleep 0.1
	done
	echo "A9 did not publish a new running generation after guest reboot" >&2
	return 1
}

check_guest_time()
{
	host_seconds=$(date +%s)
	guest_seconds=$(guest_command date +%s)
	difference=$((guest_seconds - host_seconds))
	if [ "$difference" -lt -5 ] || [ "$difference" -gt 5 ]; then
		echo "A9 wall clock differs from host by $difference seconds" >&2
		return 1
	fi
}

unfsd_running()
{
	for executable in /proc/[0-9]*/exe; do
		executable_target=$(readlink -n -- "$executable" 2>/dev/null && printf '.') || continue
		[ "$executable_target" != "$unfsd." ] || return 0
	done
	return 1
}

[ "$#" -eq 0 ] || {
	echo "usage: $0" >&2
	exit 2
}

if "$launcher" _service-running; then
	echo "ape-linux service is running; stop it before testing" >&2
	exit 1
fi
if grep -q '^nvadsp ' /proc/modules; then
	echo "nvadsp is loaded; unload it before testing" >&2
	exit 1
fi
if grep -q '^ape_linux_host ' /proc/modules; then
	echo "ape_linux_host is already loaded; refusing ambiguous ownership" >&2
	exit 1
fi
if unfsd_running; then
	echo "project UNFS3 server is already running; refusing ambiguous ownership" >&2
	exit 1
fi
for command in ping setsid ssh timeout; do
	if ! command -v "$command" >/dev/null 2>&1; then
		echo "missing host test command: $command" >&2
		exit 1
	fi
done
if [ "$(id -u)" -ne 0 ] && ! sudo -n true; then
	echo "cached noninteractive sudo authorization is required; run sudo -v" >&2
	exit 1
fi

trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

share_dir=$(mktemp -d "${TMPDIR:-/tmp}/ape-services-nfs.XXXXXX")
save_start_state
printf '%s\n' tuxonape-nfs-test > "$share_dir/host-data"

service_owned=1
"$launcher" start --no-nat --share "$share_dir" buildroot
wait_for_guest
if ! unfsd_running; then
	echo "project UNFS3 server did not remain running after startup" >&2
	exit 1
fi

service_pid=$(read_pid "$runtime_dir/service.pid")
apectl_pid=$(read_pid "$runtime_dir/apectl.pid")
check_guest_time
# This script is intentionally expanded by the guest shell, not the host.
# shellcheck disable=SC2016
guest_command '
	set -eu
	test -e /sys/class/rtc/rtc0
	test -c /dev/hwrng
	test "$(cat /proc/sys/kernel/random/entropy_avail)" -gt 0
	dd if=/dev/hwrng of=/tmp/ape-hwrng-test bs=1024 count=16
	test "$(wc -c < /tmp/ape-hwrng-test)" -eq 16384
	grep -qx tuxonape-nfs-test /mnt/host/host-data
	cp /etc/os-release /mnt/host/a9-write
	sync
'
test -s "$share_dir/a9-write"

before_boots=$(grep -F -c 'Booting Linux on physical CPU' \
	"/var/log/tuxonape/ape-console.log")
before_generation=$(worker_generation)
request_guest_reboot >/dev/null 2>&1 || true
# The previous guest may still answer SSH during orderly shutdown.
wait_for_next_generation
wait_for_guest
after_boots=$(grep -F -c 'Booting Linux on physical CPU' \
	"/var/log/tuxonape/ape-console.log")

[ "$(read_pid "$runtime_dir/service.pid")" = "$service_pid" ] || {
	echo "service PID changed across guest reboot" >&2
	exit 1
}
[ "$(read_pid "$runtime_dir/apectl.pid")" = "$apectl_pid" ] || {
	echo "apectl PID changed across guest reboot" >&2
	exit 1
}
[ "$after_boots" -gt "$before_boots" ] || {
	echo "console did not capture the rebooted A9" >&2
	exit 1
}
check_guest_time
guest_command 'grep -qx tuxonape-nfs-test /mnt/host/host-data'

"$launcher" stop
service_owned=0
if grep -q '^ape_linux_host ' /proc/modules ||
   [ -d /sys/class/net/ape0 ] ||
   [ -e "$runtime_dir/unfs3.exports" ] ||
   unfsd_running; then
	echo "A9 service resources remained after stop" >&2
	exit 1
fi

echo "APE time, entropy, and NFS hardware test: passed"
