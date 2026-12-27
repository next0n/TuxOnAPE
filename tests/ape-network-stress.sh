#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher=$project_dir/scripts/ape-linux
target=${APE_TEST_TARGET:-192.168.77.2}
iterations=${1:-2}
seconds=${APE_NETWORK_TEST_SECONDS:-3}
ping_interval=${APE_PING_INTERVAL:-0.2}
udp_rate=${APE_UDP_TEST_RATE:-100M}
reverse_udp_rate=${APE_REVERSE_UDP_TEST_RATE:-5M}
udp_min_mbps=${APE_UDP_TEST_MIN_MBPS:-90}
reverse_udp_min_mbps=${APE_REVERSE_UDP_TEST_MIN_MBPS:-4.5}
service_owned=0

usage()
{
	echo "usage: $0 [ITERATIONS]" >&2
	exit 2
}

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	if [ "$service_owned" -eq 1 ]; then
		if ! "$launcher" stop; then
			echo "failed to stop ape-linux during cleanup" >&2
			[ "$status" -ne 0 ] || status=1
		fi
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

start_iperf_server()
{
	guest_command 'killall iperf3 2>/dev/null || true; iperf3 -s -D'
	# Daemonization returns before bind/listen. Observe the actual listener,
	# without opening a throwaway iperf control connection.
	attempt=1
	while [ "$attempt" -le 50 ]; do
		if guest_command "awk '\$2 ~ /:1451$/ && \$4 == \"0A\" { found=1 } END { exit !found }' /proc/net/tcp /proc/net/tcp6"; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.1
	done
	echo "guest iperf3 listener did not become ready" >&2
	return 1
}

run_udp()
{
	direction=$1
	rate=$2
	minimum_mbps=$3
	reverse=
	if [ "$direction" = "A9 to host" ]; then
		reverse=-R
	fi
	result=$(timeout "$((seconds + 20))" iperf3 -c "$target" -u $reverse -b "$rate" -l 1200 \
		-t "$seconds" -O 1 -J)
	printf '%s\n' "$result" | python3 -c '
import json
import sys

report = json.load(sys.stdin)
summary = report["end"].get("sum", report["end"].get("sum_received", {}))
loss = float(summary.get("lost_percent", 100.0))
rate = float(summary.get("bits_per_second", 0.0)) / 1000000.0
print("UDP %s: %.2f Mbit/s, %.3f%% loss" % (sys.argv[1], rate, loss))
if loss > 0.1:
    raise SystemExit("UDP loss exceeds 0.1%%")
if rate < float(sys.argv[2]):
    raise SystemExit("UDP achieved rate is below %.2f Mbit/s" % float(sys.argv[2]))
' "$direction" "$minimum_mbps"
}

[ "$#" -le 1 ] || usage
case $iterations in
	''|*[!0-9]*|0) usage ;;
esac
case $seconds in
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
for command in iperf3 ping python3 setsid ssh timeout; do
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

round=1
while [ "$round" -le "$iterations" ]; do
	if [ "$round" -gt 1 ]; then
		"$launcher" restart
	fi
	echo "APE network cycle $round/$iterations"
	wait_for_guest
	# iputils reserves sub-200 ms intervals for privileged callers. Keep this
	# test under the ordinary account; iperf3 supplies the sustained load.
	ping -q -c 100 -i "$ping_interval" -W 1 "$target"

	start_iperf_server
	timeout "$((seconds + 20))" iperf3 -c "$target" -t "$seconds" -O 1
	timeout "$((seconds + 20))" iperf3 -c "$target" -R -t "$seconds" -O 1
	run_udp "host to A9" "$udp_rate" "$udp_min_mbps"
	run_udp "A9 to host" "$reverse_udp_rate" "$reverse_udp_min_mbps"
	# Prove both queues resume normal service after the high-rate UDP phase.
	ping -q -c 10 -i "$ping_interval" -W 1 "$target" >/dev/null
	timeout "$((seconds + 20))" iperf3 -c "$target" -t 1 -O 0 >/dev/null
	timeout "$((seconds + 20))" iperf3 -c "$target" -R -t 1 -O 0 >/dev/null
	guest_command 'killall iperf3 2>/dev/null || true'
	round=$((round + 1))
done

echo "APE network stress: passed ($iterations cycles)"
