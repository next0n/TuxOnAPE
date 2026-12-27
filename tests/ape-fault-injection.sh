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
console_link=/run/tuxonape/ape-console
service_log=/var/log/tuxonape/ape-linux-service.log
target=${APE_TEST_TARGET:-192.168.77.2}
tap_name=${APE_TEST_TAP:-ape0}
trigger=/sys/bus/platform/devices/80005000.crash/trigger
service_owned=0
traffic_pid=
guest_traffic_pid=
traffic_log=

stop_traffic()
{
	if [ -n "$guest_traffic_pid" ]; then
		kill "$guest_traffic_pid" 2>/dev/null || true
		wait "$guest_traffic_pid" 2>/dev/null || true
		guest_traffic_pid=
	fi
	[ -n "$traffic_pid" ] || return 0
	kill "$traffic_pid" 2>/dev/null || true
	wait "$traffic_pid" 2>/dev/null || true
	traffic_pid=
}

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	stop_traffic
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
	[ -z "$traffic_log" ] || rm -f "$traffic_log"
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
		   guest_command true >/dev/null 2>&1; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.1
	done
	echo "A9 network did not become ready" >&2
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
	echo "APE service did not clean up after apectl death" >&2
	return 1
}

resources_gone()
{
	! grep -q '^ape_linux_host ' /proc/modules &&
		[ ! -d "/sys/class/net/$tap_name" ] && [ ! -L "$console_link" ] &&
		[ ! -e "$runtime_dir/control" ] && [ ! -e "$runtime_dir/metrics" ]
}

wait_for_resources_gone()
{
	attempt=1
	while [ "$attempt" -le 100 ]; do
		if resources_gone; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.05
	done
	echo "APE resources remained after forced cleanup" >&2
	return 1
}

start_traffic()
{
	guest_command 'killall iperf3 2>/dev/null || true; iperf3 -s -D'
	attempt=1
	while [ "$attempt" -le 5 ]; do
		sleep 0.2
		timeout 30 iperf3 -c "$target" -P 2 -t 20 \
			>"$traffic_log" 2>&1 &
		traffic_pid=$!
		sleep 0.5
		if kill -0 "$traffic_pid" 2>/dev/null; then
			return 0
		fi
		wait "$traffic_pid" 2>/dev/null || true
		traffic_pid=
		attempt=$((attempt + 1))
	done
	echo "traffic process ended before fault injection" >&2
	tail -10 "$traffic_log" >&2
	return 1
}

read_apectl_pid()
{
	pid=$(sed -n '1p' "$runtime_dir/apectl.pid")
	case $pid in
		''|*[!0-9]*) return 1 ;;
	esac
	printf '%s\n' "$pid"
}

[ "$#" -eq 0 ] || {
	echo "usage: $0" >&2
	exit 2
}
if "$launcher" _service-running; then
	echo "ape-linux service is running; stop it before testing" >&2
	exit 1
fi
if grep -q '^nvadsp ' /proc/modules || grep -q '^ape_linux_host ' /proc/modules; then
	echo "an APE owner is already loaded; refusing ambiguous ownership" >&2
	exit 1
fi
for command in iperf3 ping setsid ssh timeout; do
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
traffic_log=$(mktemp "${TMPDIR:-/tmp}/ape-fault-traffic.XXXXXX")

echo "Starting A9 for live fault injection"
service_owned=1
"$launcher" start --no-nat buildroot
wait_for_guest

echo "Checking live-module removal rejection"
if verification_root rmmod ape_linux_host 2>/dev/null; then
	echo "host module unloaded while apectl owned it" >&2
	exit 1
fi
wait_for_guest

echo "Rebooting the A9 in place during bidirectional transport activity"
start_traffic
guest_command 'ping -q -c 100 -i 0.01 -W 1 192.168.77.1' >/dev/null &
guest_traffic_pid=$!
sync
"$launcher" reboot
stop_traffic
wait_for_guest
guest_command 'killall iperf3 2>/dev/null || true; iperf3 -s -D'
timeout 10 iperf3 -c "$target" -t 2 -O 1 >/dev/null
timeout 10 iperf3 -c "$target" -R -t 2 -O 1 >/dev/null
timeout 10 iperf3 -c "$target" -u -b 100M -l 1200 -t 3 -O 1 >/dev/null

echo "Killing apectl during active traffic"
start_traffic
apectl_pid=$(read_apectl_pid)
sync
verification_root kill -KILL "$apectl_pid"
wait_for_service_exit
service_owned=0
stop_traffic
wait_for_resources_gone

echo "Verifying clean recovery after apectl death"
service_owned=1
"$launcher" start --no-nat buildroot
wait_for_guest
ping -q -c 10 -i 0.2 -W 1 "$target" >/dev/null

echo "Hanging the A9 and exercising bounded forced-reset cleanup"
guest_command sync
sync
timeout 3 env SSH_ASKPASS=/bin/true SSH_ASKPASS_REQUIRE=force DISPLAY=:0 \
	setsid -w ssh -o ConnectTimeout=5 -o LogLevel=ERROR \
	-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
	-o PreferredAuthentications=password -o PubkeyAuthentication=no \
	-o NumberOfPasswordPrompts=1 root@"$target" \
	"echo hang > $trigger" >/dev/null 2>&1 || true
if guest_command true >/dev/null 2>&1; then
	echo "A9 remained responsive after the hang trigger" >&2
	exit 1
fi
stop_started=$(date +%s)
timeout 20 "$launcher" stop
stop_elapsed=$(($(date +%s) - stop_started))
if [ "$stop_elapsed" -lt 9 ]; then
	echo "hung guest stopped before the ten-second orderly-shutdown wait" >&2
	exit 1
fi
service_owned=0
wait_for_resources_gone
if ! grep -Fq 'APE poweroff timed out; forcing reset' "$service_log"; then
	echo "hung guest did not exercise the forced-reset timeout path" >&2
	exit 1
fi
if grep -Fq 'APE guest completed orderly poweroff' "$service_log"; then
	echo "hung guest unexpectedly reported orderly poweroff" >&2
	exit 1
fi

echo "Verifying clean recovery after the A9 hang"
service_owned=1
"$launcher" start --no-nat buildroot
wait_for_guest
ping -q -c 10 -i 0.2 -W 1 "$target" >/dev/null
"$launcher" stop
service_owned=0
wait_for_resources_gone

echo "APE live fault injection: passed"
