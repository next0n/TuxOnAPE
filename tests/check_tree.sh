#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")

if find "$project_dir" -maxdepth 1 -name '.checkpatch-camelcase.*' \
	-print -quit | grep -q .; then
	echo "checkpatch cache remains in the source tree" >&2
	exit 1
fi
if [ -d "$project_dir/guest/buildroot/external" ]; then
	echo "obsolete Buildroot external tree remains in the source tree" >&2
	exit 1
fi

artifacts=$(find "$project_dir/host" "$project_dir/guest" \
	"$project_dir/diagnostic" -type f \( \
	-name '*.o' -o -name '*.ko' -o -name '*.cmd' -o -name '*.mod.c' -o \
	-name '*.elf' -o -name '*.bin' -o -name '*.dtb' -o \
	-name 'Module.symvers' -o -name 'modules.order' -o \
	-name 'apectl' -o -name 'ape-net-selftest' -o \
	-name 'ape-alloc-race-test' \) -print)
if [ -n "$artifacts" ]; then
	echo "generated artifacts found outside build/:" >&2
	printf '%s\n' "$artifacts" >&2
	exit 1
fi

echo "Source-tree hygiene: passed"
