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
monitor=${APE_TEST_MONITOR:-"$project_dir/build/guest/monitor/monitor.bin"}
dtb=$project_dir/build/guest/dtb/tegra210-ape.dtb
probe_dir=$project_dir/build/diagnostic/probes
ram_size=${APE_TEST_RAM_SIZE:-256M}
undefined_sp=${APE_TEST_UNDEFINED_SP:-8000e000}
irq_sp=${APE_TEST_IRQ_SP:-8000e800}
for stack_pointer in "$undefined_sp" "$irq_sp"; do
	if ! printf '%s\n' "$stack_pointer" | grep -Eq '^[0-9a-f]{8}$'; then
		echo "Expected an eight-digit lowercase hexadecimal exception SP" >&2
		exit 2
	fi
done
module_loaded=0
probe_pid=
tmpdir=

cleanup_probe()
{
	[ -n "$probe_pid" ] || return 0
	if kill -0 "$probe_pid" 2>/dev/null; then
		kill -TERM "$probe_pid" 2>/dev/null || true
		attempt=0
		while kill -0 "$probe_pid" 2>/dev/null && [ "$attempt" -lt 150 ]; do
			sleep 0.1
			attempt=$((attempt + 1))
		done
		if kill -0 "$probe_pid" 2>/dev/null; then
			kill -KILL "$probe_pid" 2>/dev/null || true
		fi
	fi
	wait "$probe_pid" 2>/dev/null || true
	probe_pid=
}

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	cleanup_probe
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
	if [ "$status" -ne 0 ] && [ -n "$tmpdir" ]; then
		for log in "$tmpdir"/*; do
			[ -s "$log" ] || continue
			echo "--- $(basename "$log") ---" >&2
			sed -n '1,200p' "$log" >&2
		done
	fi
	[ -z "$tmpdir" ] || rm -rf "$tmpdir"
	exit "$status"
}

start_probe()
{
	name=$1
	payload=$2
	"$apectl" boot-linux --ram-size "$ram_size" \
		--log "$tmpdir/$name.console" \
		"$monitor" "$payload" "$dtb" \
		>"$tmpdir/$name.stdout" 2>"$tmpdir/$name.stderr" &
	probe_pid=$!
}

wait_for_marker()
{
	file=$1
	marker=$2
	attempt=0
	while [ "$attempt" -lt 100 ]; do
		if grep -F -q "$marker" "$file" 2>/dev/null; then
			return 0
		fi
		if ! kill -0 "$probe_pid" 2>/dev/null; then
			echo "probe exited before marker: $marker" >&2
			return 1
		fi
		sleep 0.05
		attempt=$((attempt + 1))
	done
	echo "probe marker timed out: $marker" >&2
	return 1
}

wait_for_probe_exit()
{
	attempt=0
	while kill -0 "$probe_pid" 2>/dev/null && [ "$attempt" -lt 100 ]; do
		sleep 0.05
		attempt=$((attempt + 1))
	done
	! kill -0 "$probe_pid" 2>/dev/null
}

collect_probe_status()
{
	set +e
	wait "$probe_pid"
	probe_status=$?
	set -e
	probe_pid=
}

check_exception_context()
{
	log=$1
	vector=$2
	stack=$3
	saved_flags=$4
	addresses=$(sed -n "s/^A9 exception $vector: pc=\([0-9a-f]*\) lr=\([0-9a-f]*\) cpsr=\([0-9a-f]*\) sp=\([0-9a-f]*\)$/\1 \2 \3 \4/p" "$log")
	read -r pc lr cpsr sp <<EOF
$addresses
EOF
	if [ -z "$pc" ] || [ "$pc" != "$lr" ] || [ "$sp" != "$stack" ] ||
	   [ "$((0x$cpsr & 0xff))" -ne "$saved_flags" ] ||
	   [ "$((0x$pc & 3))" -ne 0 ]; then
		echo "unexpected exception $vector context" >&2
		return 1
	fi
}

stop_idle_probe()
{
	kill -TERM "$probe_pid"
	attempt=0
	while kill -0 "$probe_pid" 2>/dev/null && [ "$attempt" -lt 150 ]; do
		sleep 0.1
		attempt=$((attempt + 1))
	done
	if kill -0 "$probe_pid" 2>/dev/null; then
		echo "probe did not stop after its result was captured" >&2
		return 1
	fi
	collect_probe_status
	[ "$probe_status" -eq 0 ]
}

if [ "$(id -u)" -ne 0 ]; then
	echo "this reset-stage test directly owns the APE KMD and must run as root" >&2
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
for artifact in "$module" "$apectl" "$monitor" "$dtb" \
	"$probe_dir/handoff-test.bin" "$probe_dir/fault-test.bin" \
	"$probe_dir/cpu-probe.bin" "$probe_dir/timer-irq-test.bin"; do
	if [ ! -r "$artifact" ]; then
		echo "missing test artifact: $artifact" >&2
		exit 1
	fi
done

tmpdir=$(mktemp -d "${TMPDIR:-/tmp}/ape-reset-stage.XXXXXX")
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
sync
module_loaded=1
insmod "$module" default_ram_mb=64 max_ram_mb=512

echo "APE reset-stage Linux handoff probe"
start_probe handoff "$probe_dir/handoff-test.bin"
wait_for_marker "$tmpdir/handoff.console" "Linux handoff passed"
if grep -F -q "Linux handoff FAILED" "$tmpdir/handoff.console"; then
	echo "monitor passed incorrect Linux entry registers" >&2
	exit 1
fi
stop_idle_probe

echo "APE reset-stage CPU-state probe"
start_probe cpu "$probe_dir/cpu-probe.bin"
wait_for_marker "$tmpdir/cpu.console" "AGICC1 IIDR= 0x"
grep -F -q "MIDR       = 0x414fc091" "$tmpdir/cpu.console"
grep -F -q "CBAR       = 0x00c00000" "$tmpdir/cpu.console"
pmu_delta=$(sed -n 's/.*PMU delta  = 0x\([0-9a-fA-F][0-9a-fA-F]*\).*/\1/p' \
	"$tmpdir/cpu.console" | tail -n 1)
twd_delta=$(sed -n 's/.*TWD delta  = 0x\([0-9a-fA-F][0-9a-fA-F]*\).*/\1/p' \
	"$tmpdir/cpu.console" | tail -n 1)
if [ -z "$pmu_delta" ] || [ -z "$twd_delta" ] ||
   [ "$((0x$pmu_delta))" -eq 0 ] || [ "$((0x$twd_delta))" -eq 0 ]; then
	echo "CPU probe did not observe advancing PMU and private timer" >&2
	exit 1
fi
stop_idle_probe

echo "APE reset-stage private-timer IRQ probe"
start_probe timer "$probe_dir/timer-irq-test.bin"
if ! wait_for_probe_exit; then
	if grep -F -q "No IRQ vector observed" "$tmpdir/timer.console"; then
		echo "private-timer PPI remained pending without vector entry" >&2
	else
		echo "private-timer IRQ probe timed out" >&2
	fi
	exit 1
fi
collect_probe_status
if [ "$probe_status" -ne 1 ] ||
   ! grep -F -q "A9 exception 6:" "$tmpdir/timer.stderr" ||
   ! grep -F -q "Private timer PPI 29 armed" "$tmpdir/timer.console"; then
	echo "unexpected private-timer IRQ result" >&2
	exit 1
fi
if grep -F -q "No IRQ vector observed" "$tmpdir/timer.console"; then
	echo "private-timer probe reached its no-IRQ path" >&2
	exit 1
fi
check_exception_context "$tmpdir/timer.stderr" 6 "$irq_sp" "$((0x53))"
timer_size=$(wc -c < "$probe_dir/timer-irq-test.bin")
if [ "$((0x$pc))" -lt "$((0x82000000))" ] ||
   [ "$((0x$pc))" -ge "$((0x82000000 + timer_size))" ]; then
	echo "IRQ resume address outside the timer probe" >&2
	exit 1
fi

echo "APE reset-stage exception probe"
start_probe fault "$probe_dir/fault-test.bin"
if ! wait_for_probe_exit; then
	echo "undefined-instruction probe did not report an exception" >&2
	exit 1
fi
collect_probe_status
if [ "$probe_status" -ne 1 ] ||
   ! grep -F -q "A9 exception 1: pc=82000028" "$tmpdir/fault.stderr"; then
	echo "unexpected undefined-instruction result" >&2
	exit 1
fi
check_exception_context "$tmpdir/fault.stderr" 1 "$undefined_sp" "$((0xd3))"

sync
rmmod ape_linux_host
module_loaded=0
echo "APE reset-stage diagnostics: passed"
