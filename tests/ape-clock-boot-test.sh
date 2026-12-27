#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher=$project_dir/scripts/ape-linux
service_log=/var/log/tuxonape/ape-linux-service.log
console_log=/var/log/tuxonape/ape-console.log
runtime_dir=/run/tuxonape
# shellcheck source=tests/verification-start-state.sh
. "$project_dir/tests/verification-start-state.sh"
requested_a9_rate=${1:-max}
expected_default_a9_rate=${APE_EXPECTED_A9_RATE:-844800000}
expected_ape_rate=${APE_EXPECTED_APE_RATE:-408000000}
service_owned=0

usage()
{
	echo "usage: $0 [max|A9_RATE_HZ]" >&2
	exit 2
}

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	if [ "$service_owned" -eq 1 ]; then
		if ! "$launcher" stop; then
			echo "failed to stop ape-linux during clock-test cleanup" >&2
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

clock_value()
{
	key=$1
	printf '%s\n' "$clock_contract" | sed -n \
		"s/.*[[:space:]]$key=\\([0-9][0-9]*\\).*/\\1/p"
}

wait_for_linux()
{
	attempt=1
	while [ "$attempt" -le 150 ]; do
		if grep -F -q 'ape login:' "$console_log" 2>/dev/null; then
			return 0
		fi
		if ! "$launcher" _service-running; then
			echo "APE service exited before Linux reached the login prompt" >&2
			return 1
		fi
		attempt=$((attempt + 1))
		sleep 0.1
	done
	echo "A9 Linux did not reach the login prompt" >&2
	return 1
}

[ "$#" -le 1 ] || usage
case $requested_a9_rate in
max) expected_a9_rate=$expected_default_a9_rate ;;
''|*[!0-9]*|0) usage ;;
*) expected_a9_rate=$requested_a9_rate ;;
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

trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

save_start_state
sync
service_owned=1
if [ "$requested_a9_rate" = max ]; then
	"$launcher" start --no-network buildroot
else
	"$launcher" start --no-network --a9-rate "$requested_a9_rate" buildroot
fi
wait_for_linux

clock_contract=$(sed -n '/^APE clock contract: /p' "$service_log" | tail -n 1)
[ -n "$clock_contract" ] || {
	echo "apectl did not report its clock contract" >&2
	exit 1
}
actual_a9_rate=$(clock_value a9)
actual_adsp_rate=$(clock_value adsp)
actual_neon_rate=$(clock_value neon)
actual_ape_rate=$(clock_value ape)
actual_timer_rate=$(clock_value timer)
expected_timer_rate=$((expected_a9_rate / 2))

[ "$actual_a9_rate" = "$expected_a9_rate" ] || {
	echo "A9 clock is $actual_a9_rate Hz, expected $expected_a9_rate Hz" >&2
	exit 1
}
[ "$actual_adsp_rate" = "$expected_a9_rate" ] || {
	echo "ADSP clock is $actual_adsp_rate Hz, expected $expected_a9_rate Hz" >&2
	exit 1
}
[ "$actual_neon_rate" = "$expected_a9_rate" ] || {
	echo "NEON clock is $actual_neon_rate Hz, expected $expected_a9_rate Hz" >&2
	exit 1
}
[ "$actual_ape_rate" = "$expected_ape_rate" ] || {
	echo "APE clock is $actual_ape_rate Hz, expected $expected_ape_rate Hz" >&2
	exit 1
}
[ "$actual_timer_rate" = "$expected_timer_rate" ] || {
	echo "timer clock is $actual_timer_rate Hz, expected $expected_timer_rate Hz" >&2
	exit 1
}

printf '%s\n' "$clock_contract"
"$launcher" stop
service_owned=0
if grep -q '^ape_linux_host ' /proc/modules; then
	echo "APE KMD remained loaded after clock-test stop" >&2
	exit 1
fi

echo "APE Linux clock boot test: passed"
