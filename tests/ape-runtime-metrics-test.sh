#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher=$project_dir/scripts/ape-linux
metrics=/run/tuxonape/metrics
service_pid_file=/run/tuxonape/service.pid
guest=192.168.77.2
service_owned=0

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	if [ "$service_owned" -eq 1 ]; then
		if ! "$launcher" stop; then
			[ "$status" -ne 0 ] || status=1
		fi
	fi
	exit "$status"
}

value()
{
	sed -n "s/^$1=//p" "$metrics" | sed -n '1p'
}

wait_for_value()
{
	name=$1
	minimum=$2
	attempt=0
	while [ "$attempt" -lt 200 ]; do
		current=$(value "$name" 2>/dev/null || true)
		case $current in
		''|*[!0-9]*) ;;
		*) [ "$current" -ge "$minimum" ] && return 0 ;;
		esac
		sleep 0.1
		attempt=$((attempt + 1))
	done
	echo "metric $name did not reach $minimum" >&2
	return 1
}

[ "$(id -u)" -ne 0 ] || {
	echo "run this test as the ordinary host user, not through sudo" >&2
	exit 1
}
sudo -n true || {
	echo "cached noninteractive sudo authorization is required; run sudo -v" >&2
	exit 1
}
if "$launcher" _service-running; then
	echo "ape-linux service is running; stop it before testing" >&2
	exit 1
fi

trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

service_owned=1
"$launcher" start --no-nat buildroot
wait_for_value boots 1
wait_for_value mailbox_events 1
wait_for_value console_rx_bytes 1
wait_for_value clock_a9_hz 1
wait_for_value lifecycle_ready 1
[ "$(stat -c '%a' "$metrics")" = 644 ] || {
	echo "metrics record is not mode 0644" >&2
	exit 1
}
service_pid=$(sed -n '1p' "$service_pid_file")
case $service_pid in
''|*[!0-9]*) echo "invalid service PID" >&2; exit 1 ;;
esac
ping -q -c 3 -W 2 "$guest" >/dev/null
wait_for_value net_rx_packets 1
wait_for_value net_tx_packets 1

"$launcher" reboot
wait_for_value boots 2
wait_for_value resets 1
wait_for_value generation 2
wait_for_value lifecycle_ready 1
[ "$(sed -n '1p' "$service_pid_file")" = "$service_pid" ] || {
	echo "service PID changed across retained reboot" >&2
	exit 1
}

"$launcher" stop
service_owned=0
[ ! -e "$metrics" ] || {
	echo "metrics record survived final service cleanup" >&2
	exit 1
}
echo "APE runtime metrics: passed"
