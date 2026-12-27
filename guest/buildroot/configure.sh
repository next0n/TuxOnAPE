#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/../..")
buildroot_src=${BUILDROOT_SRC:-"$project_dir/external/buildroot"}
output_dir=${BUILDROOT_OUT:-"$project_dir/build/buildroot"}
defconfig="$project_dir/guest/buildroot/ape_defconfig"
operation=${1:-menuconfig}
lock_file="$project_dir/build/.buildroot-output.lock"

case "$operation" in
menuconfig|defconfig) ;;
reconfigure) operation=defconfig ;;
*) echo "Usage: $0 [menuconfig|defconfig]" >&2; exit 2 ;;
esac
if [ ! -f "$buildroot_src/Makefile" ]; then
	echo "Buildroot source not found at $buildroot_src" >&2
	exit 1
fi

mkdir -p "$output_dir" "$project_dir/build"
exec 9>"$lock_file"
if ! flock -n 9; then
	echo "Buildroot output is busy: $output_dir" >&2
	exit 1
fi

make -C "$buildroot_src" O="$output_dir" BR2_EXTERNAL= \
	BR2_DEFCONFIG="$defconfig" defconfig
if [ "$operation" = defconfig ]; then
	echo "Buildroot output configured from $defconfig"
	exit 0
fi

make -C "$buildroot_src" O="$output_dir" BR2_EXTERNAL= menuconfig
saved="$output_dir/ape_defconfig.saved"
make -C "$buildroot_src" O="$output_dir" BR2_EXTERNAL= \
	BR2_DEFCONFIG="$saved" savedefconfig
if ! cmp -s "$saved" "$defconfig"; then
	cp "$saved" "$defconfig"
	echo "Updated $defconfig"
else
	echo "Buildroot configuration is unchanged"
fi
rm -f "$saved"
