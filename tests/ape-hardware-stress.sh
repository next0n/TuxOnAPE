#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher=$project_dir/scripts/ape-linux
module=$project_dir/build/host/module/ape_linux_host.ko
apectl=$project_dir/build/host/tools/apectl
monitor=$project_dir/build/guest/monitor/monitor.bin
lifetime_test=$project_dir/build/host/tools/ape-lifetime-test
iterations=${1:-10}
ram_size=${APE_TEST_RAM_SIZE:-4194304}
module_loaded=0

usage()
{
	echo "usage: sudo $0 [ITERATIONS]" >&2
	exit 2
}

interrupt_count()
{
	awk '
		/ape-linux-mailbox-rx/ {
			total = 0
			for (field = 2; field <= NF; field++) {
				if ($field !~ /^[0-9]+$/)
					break
				total += $field
			}
			print total
			found = 1
		}
		END { if (!found) print 0 }
	' /proc/interrupts
}

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	if [ "$module_loaded" -eq 1 ]; then
		if grep -q '^ape_linux_host ' /proc/modules; then
			sync
			if ! rmmod ape_linux_host; then
				echo "failed to unload ape_linux_host during cleanup" >&2
				[ "$status" -ne 0 ] || status=1
			fi
		elif [ "$?" -ne 1 ]; then
			echo "Cannot inspect loaded modules; APE cleanup is uncertain" >&2
			[ "$status" -ne 0 ] || status=1
		fi
	fi
	exit "$status"
}

[ "$#" -le 1 ] || usage
case $iterations in
	''|*[!0-9]*|0) usage ;;
esac

if [ "$(id -u)" -ne 0 ]; then
	echo "this hardware test must run as root" >&2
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
for artifact in "$module" "$apectl" "$monitor" "$lifetime_test"; do
	if [ ! -r "$artifact" ]; then
		echo "missing test artifact: $artifact" >&2
		exit 1
	fi
done

trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
sync
module_loaded=1
insmod "$module" default_ram_mb=4 max_ram_mb=64
before=$(interrupt_count)

round=1
while [ "$round" -le "$iterations" ]; do
	echo "APE hardware probe cycle $round/$iterations"
	cycle_before=$(interrupt_count)
	"$apectl" run-test "$monitor" "$ram_size"
	cycle_observed=$(($(interrupt_count) - cycle_before))
	if [ "$cycle_observed" -ne 9 ]; then
		echo "cycle $round: $cycle_observed mailbox IRQs, expected banner + 8 loopbacks" >&2
		exit 1
	fi
	round=$((round + 1))
done

after=$(interrupt_count)
expected=$((iterations * 9))
observed=$((after - before))
if [ "$observed" -ne "$expected" ]; then
	echo "unexpected mailbox interrupt count: $observed, expected $expected" >&2
	exit 1
fi

echo "APE hardware stress: passed ($iterations cycles, $observed interrupts)"

echo "APE exported-object lifetime test"
"$lifetime_test"
module_loaded=0
