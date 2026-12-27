#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher=$project_dir/scripts/ape-linux
module=$project_dir/build/host/module/ape_linux_host.ko
test_tool=$project_dir/build/host/tools/ape-ioctl-fault-test
race_tool=$project_dir/build/host/tools/ape-alloc-race-test
maximum=$((64 * 1024 * 1024))
module_loaded=0

as_root()
{
	if [ "$(id -u)" -eq 0 ]; then
		"$@"
	else
		sudo -n "$@"
	fi
}

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	if [ "$module_loaded" -eq 1 ]; then
		if grep -q '^ape_linux_host ' /proc/modules; then
			as_root rmmod ape_linux_host || { [ "$status" -ne 0 ] || status=1; }
		elif [ "$?" -ne 1 ]; then
			echo "Cannot inspect loaded modules; APE cleanup is uncertain" >&2
			[ "$status" -ne 0 ] || status=1
		fi
	fi
	exit "$status"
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
for artifact in "$module" "$test_tool" "$race_tool"; do
	if [ ! -r "$artifact" ]; then
		echo "missing test artifact: $artifact" >&2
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

sync
module_loaded=1
as_root insmod "$module" default_ram_mb=4 max_ram_mb=64
driver_dir=/sys/bus/platform/drivers/ape-linux-host
if [ ! -d "$driver_dir" ] || [ -e "$driver_dir/bind" ] || [ -e "$driver_dir/unbind" ]; then
	echo "APE driver must register without manual bind or unbind controls" >&2
	exit 1
fi
as_root "$test_tool" "$maximum"
as_root "$race_tool" $((4 * 1024 * 1024)) 10
as_root rmmod ape_linux_host
module_loaded=0

module_loaded=1
as_root insmod "$module" default_ram_mb=4 max_ram_mb=64 \
	a9_iova_base=0xfffff000
as_root "$test_tool" "$maximum" iova-exhaustion
as_root rmmod ape_linux_host
module_loaded=0

echo "APE driver fault injection: passed"
