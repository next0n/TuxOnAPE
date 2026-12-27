#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher=$project_dir/scripts/ape-linux
runtime_dir=/run/tuxonape
# shellcheck source=tests/verification-start-state.sh
. "$project_dir/tests/verification-start-state.sh"
crash_log=/var/log/tuxonape/ape-crash.log
target=${APE_TEST_TARGET:-192.168.77.2}
tap_name=${APE_TEST_TAP:-ape0}
trigger=/sys/bus/platform/devices/80005000.crash/trigger
crash_events=/sys/bus/platform/devices/702ef000.adsp/crash_events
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

wait_for_guest()
{
	attempt=1
	while [ "$attempt" -le 100 ]; do
		if ping -q -c 1 -W 1 "$target" >/dev/null 2>&1 &&
		   guest_command "test -w $trigger" >/dev/null 2>&1; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.1
	done
	echo "A9 crash trigger did not become ready" >&2
	return 1
}

wait_for_service_exit()
{
	attempt=1
	while [ "$attempt" -le 200 ]; do
		if ! "$launcher" _service-running; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.05
	done
	echo "APE service did not stop after the guest panic" >&2
	return 1
}

wait_for_oops_report()
{
	attempt=1
	while [ "$attempt" -le 100 ]; do
		if check_reports oops >/dev/null 2>&1; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.05
	done
	check_reports oops
}

wait_for_crash_event()
{
	previous=$1
	attempt=1
	while [ "$attempt" -le 100 ]; do
		if [ "$(cat "$crash_events")" -gt "$previous" ]; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.05
	done
	echo "oops report arrived without a decoded crash doorbell" >&2
	return 1
}

check_reports()
{
	python3 "$project_dir/tests/check_crash_reports.py" \
		"$crash_log" "$before_bytes" "$1" ${before_inode:+--inode "$before_inode"}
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
for command in ping setsid ssh timeout python3; do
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

save_start_state
before_bytes=0
before_inode=
if [ -f "$crash_log" ]; then
	before_stat=$(stat -c '%i %s' -- "$crash_log")
	before_inode=${before_stat%% *}
	before_bytes=${before_stat#* }
fi

service_owned=1
"$launcher" start --tap "$tap_name" --no-nat buildroot
wait_for_guest
service_pid=$(cat "$runtime_dir/service.pid")
apectl_pid=$(cat "$runtime_dir/apectl.pid")
if [ ! -r "$crash_events" ]; then
	echo "host crash-doorbell counter is unavailable" >&2
	exit 1
fi
if [ "$(guest_command cat /proc/sys/kernel/panic_on_oops)" != 0 ]; then
	echo "refusing oops test while guest panic_on_oops is enabled" >&2
	exit 1
fi
guest_command sync
sync

before_events=$(cat "$crash_events")
echo "Triggering the recoverable A9 oops"
timeout 5 env SSH_ASKPASS=/bin/true SSH_ASKPASS_REQUIRE=force DISPLAY=:0 \
	setsid -w ssh -o ConnectTimeout=5 -o LogLevel=ERROR \
	-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
	-o PreferredAuthentications=password -o PubkeyAuthentication=no \
	-o NumberOfPasswordPrompts=1 root@"$target" \
	"echo oops > $trigger" >/dev/null 2>&1 || true
wait_for_oops_report
wait_for_guest
wait_for_crash_event "$before_events"
if ! "$launcher" _service-running; then
	echo "recoverable oops stopped the APE service" >&2
	exit 1
fi
if [ "$(cat "$runtime_dir/service.pid")" != "$service_pid" ] ||
   [ "$(cat "$runtime_dir/apectl.pid")" != "$apectl_pid" ]; then
	echo "recoverable oops replaced the service or apectl" >&2
	exit 1
fi
guest_command sync
sync

echo "Triggering the intentional A9-only panic"
timeout 5 env SSH_ASKPASS=/bin/true SSH_ASKPASS_REQUIRE=force DISPLAY=:0 \
	setsid -w ssh -o ConnectTimeout=5 -o LogLevel=ERROR \
	-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
	-o PreferredAuthentications=password -o PubkeyAuthentication=no \
	-o NumberOfPasswordPrompts=1 root@"$target" \
	"echo panic > $trigger" >/dev/null 2>&1 || true

wait_for_service_exit
service_owned=0
check_reports panic
if [ ! -f "$runtime_dir/last-status" ] ||
   [ "$(sed -n '2p' "$runtime_dir/last-status")" != 70 ] ||
   [ "$(sed -n '3p' "$runtime_dir/last-status")" != guest-crash ]; then
	echo "service did not record the guest-crash exit status" >&2
	exit 1
fi
if grep -q '^ape_linux_host ' /proc/modules ||
   [ -d "/sys/class/net/$tap_name" ] ||
   [ -L "/run/tuxonape/ape-console" ]; then
	echo "APE resources remained after crash cleanup" >&2
	exit 1
fi

echo "APE crash-reporting hardware test: passed"
