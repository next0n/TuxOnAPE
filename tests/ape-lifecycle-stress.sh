#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher=$project_dir/scripts/ape-linux
console_link=/run/tuxonape/ape-console
service_log=/var/log/tuxonape/ape-linux-service.log
runtime_dir=/run/tuxonape
target=${APE_TEST_TARGET:-192.168.77.2}
tap_name=${APE_TEST_TAP:-ape0}
iterations=${1:-3}
service_owned=0
reader_pid=
capture=
reader_ready=

usage()
{
	echo "usage: $0 [ITERATIONS]" >&2
	exit 2
}

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	if [ -n "$reader_pid" ]; then
		kill "$reader_pid" 2>/dev/null || true
		wait "$reader_pid" 2>/dev/null || true
	fi
	if [ "$service_owned" -eq 1 ]; then
		if ! "$launcher" stop; then
			echo "failed to stop ape-linux during cleanup" >&2
			[ "$status" -ne 0 ] || status=1
		fi
	fi
	[ -z "$capture" ] || rm -f "$capture"
	[ -z "$reader_ready" ] || rm -f "$reader_ready"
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

request_guest_reboot()
{
	# The persistent TAP cannot signal link loss when the A9 resets, so the
	# rebooting SSH connection may otherwise wait for TCP retransmission.
	timeout 5 env SSH_ASKPASS=/bin/true SSH_ASKPASS_REQUIRE=force DISPLAY=:0 \
		setsid -w ssh -o ConnectTimeout=5 -o LogLevel=ERROR \
		-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
		-o PreferredAuthentications=password -o PubkeyAuthentication=no \
		-o NumberOfPasswordPrompts=1 root@"$target" reboot
}

request_guest_poweroff()
{
	timeout 5 env SSH_ASKPASS=/bin/true SSH_ASKPASS_REQUIRE=force DISPLAY=:0 \
		setsid -w ssh -o ConnectTimeout=5 -o LogLevel=ERROR \
		-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
		-o PreferredAuthentications=password -o PubkeyAuthentication=no \
		-o NumberOfPasswordPrompts=1 root@"$target" poweroff
}

wait_for_guest()
{
	attempt=1
	while [ "$attempt" -le 30 ]; do
		if ping -q -c 1 -W 1 "$target" >/dev/null 2>&1 &&
		   guest_command true >/dev/null 2>&1; then
			return 0
		fi
		attempt=$((attempt + 1))
	done
	echo "A9 network did not become ready" >&2
	return 1
}

wait_for_console_count()
{
	text=$1
	expected=$2
	attempt=1
	while [ "$attempt" -le 300 ]; do
		count=$(grep -F -c "$text" "$capture" 2>/dev/null || true)
		if [ "$count" -ge "$expected" ]; then
			return 0
		fi
		if ! kill -0 "$reader_pid" 2>/dev/null; then
			echo "console reader exited during guest reboot" >&2
			return 1
		fi
		attempt=$((attempt + 1))
		sleep 0.1
	done
	echo "console did not receive '$text' $expected time(s)" >&2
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

stop_console_reader()
{
	if [ -n "$reader_pid" ]; then
		kill "$reader_pid" 2>/dev/null || true
		wait "$reader_pid" 2>/dev/null || true
		reader_pid=
	fi
}

start_console_reader()
{
	rm -f "$reader_ready"
	(
		exec 3<"$console_link"
		: >"$reader_ready"
		exec cat <&3 >>"$capture"
	) &
	reader_pid=$!

	attempt=1
	while [ ! -f "$reader_ready" ]; do
		if ! kill -0 "$reader_pid" 2>/dev/null; then
			echo "console reader failed to open $console_link" >&2
			exit 1
		fi
		attempt=$((attempt + 1))
		if [ "$attempt" -gt 100 ]; then
			echo "timed out opening the persistent console reader" >&2
			exit 1
		fi
		sleep 0.05
	done
}

wait_for_service_exit()
{
	attempt=1
	while [ "$attempt" -le 300 ]; do
		if ! "$launcher" _service-running; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.1
	done
	echo "APE service did not exit after guest poweroff" >&2
	return 1
}

[ "$#" -le 1 ] || usage
case $iterations in
	''|*[!0-9]*|0) usage ;;
esac

if [ "$(id -u)" -eq 0 ]; then
	echo "run this test as the ordinary host user, not through sudo" >&2
	exit 1
fi
if ! sudo -n true 2>/dev/null; then
	echo "cached sudo authorization is required for APE start/stop; run: sudo -v" >&2
	exit 1
fi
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
for command in ping setsid ssh stat timeout; do
	if ! command -v "$command" >/dev/null 2>&1; then
		echo "missing host test command: $command" >&2
		exit 1
	fi
done

trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

service_owned=1
"$launcher" start --no-nat buildroot
wait_for_guest

service_pid=$(read_pid "$runtime_dir/service.pid")
apectl_pid=$(read_pid "$runtime_dir/apectl.pid")
pty_target=$(readlink "$console_link")
pty_identity=$(stat -Lc '%d:%i' "$console_link")
tap_identity=$(cat "/sys/class/net/$tap_name/ifindex")

capture=$(mktemp /tmp/ape-lifecycle-console.XXXXXX)
reader_ready=$(mktemp /tmp/ape-lifecycle-ready.XXXXXX)
: >"$capture"
start_console_reader

round=1
while [ "$round" -le "$iterations" ]; do
	expected_generation=$((round + 1))
	echo "APE guest reboot cycle $round/$iterations"
	request_guest_reboot >/dev/null 2>&1 || true

	wait_for_console_count "reboot: Restarting system" "$round"
	wait_for_console_count "APE monitor ready" "$round"
	wait_for_console_count "Booting Linux on physical CPU" "$round"
	wait_for_guest

	[ "$(read_pid "$runtime_dir/service.pid")" = "$service_pid" ] || {
		echo "service PID changed across guest reboot" >&2
		exit 1
	}
	[ "$(read_pid "$runtime_dir/apectl.pid")" = "$apectl_pid" ] || {
		echo "apectl PID changed across guest reboot" >&2
		exit 1
	}
	[ "$(readlink "$console_link")" = "$pty_target" ] || {
		echo "console PTY target changed across guest reboot" >&2
		exit 1
	}
	[ "$(stat -Lc '%d:%i' "$console_link")" = "$pty_identity" ] || {
		echo "console PTY identity changed across guest reboot" >&2
		exit 1
	}
	[ "$(cat "/sys/class/net/$tap_name/ifindex")" = "$tap_identity" ] || {
		echo "TAP identity changed across guest reboot" >&2
		exit 1
	}
	if ! grep -Fq "generation $expected_generation" "$service_log"; then
		echo "apectl did not report generation $expected_generation" >&2
		exit 1
	fi
	if ! guest_command "dmesg | grep -F 'generation $expected_generation'" \
	     >/dev/null; then
		echo "guest did not attach network generation $expected_generation" >&2
		exit 1
	fi

	stop_console_reader
	start_console_reader
	reconnect_marker="APE PTY reconnect generation $expected_generation"
	guest_command "printf '%s\\n' '$reconnect_marker' > /dev/hvc0"
	wait_for_console_count "$reconnect_marker" 1
	round=$((round + 1))
done

echo "APE guest orderly poweroff"
request_guest_poweroff >/dev/null 2>&1 || true
wait_for_service_exit
service_owned=0
stop_console_reader

[ ! -f "$runtime_dir/service.pid" ] || {
	echo "service PID file remained after guest poweroff" >&2
	exit 1
}
[ ! -f "$runtime_dir/apectl.pid" ] || {
	echo "apectl PID file remained after guest poweroff" >&2
	exit 1
}
[ ! -p "$runtime_dir/control" ] || {
	echo "control FIFO remained after guest poweroff" >&2
	exit 1
}
[ ! -L "$console_link" ] || {
	echo "console link remained after guest poweroff" >&2
	exit 1
}
[ ! -e "/sys/class/net/$tap_name" ] || {
	echo "TAP remained after guest poweroff" >&2
	exit 1
}
if grep -q '^ape_linux_host ' /proc/modules; then
	echo "APE KMD remained loaded after guest poweroff" >&2
	exit 1
fi
if ! grep -Fq 'APE guest completed orderly poweroff' "$service_log"; then
	echo "apectl did not record orderly guest poweroff" >&2
	exit 1
fi

echo "APE lifecycle stress: passed ($iterations retained reboots, PTY reconnect, orderly poweroff)"
