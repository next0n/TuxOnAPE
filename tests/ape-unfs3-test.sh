#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
unfsd=${UNFSD:-"$project_dir/build/host/unfs3/install/sbin/unfsd"}
temporary_dir=$(mktemp -d "${TMPDIR:-/tmp}/ape-unfs3.XXXXXX")
trap 'rm -rf -- "$temporary_dir"' EXIT HUP INT TERM

if [ ! -x "$unfsd" ]; then
	echo "UNFS3 self-test: missing $unfsd" >&2
	exit 1
fi
mkdir -p "$temporary_dir/share with spaces"
exports_file="$temporary_dir/exports"
printf '"%s" 192.168.77.2(rw,no_root_squash)\n' \
	"$temporary_dir/share with spaces" > "$exports_file"
"$unfsd" -T -e "$exports_file"

echo "UNFS3 self-test: passed"
