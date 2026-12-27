#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/../..")
kernel_src=${KERNEL_SRC:-"$project_dir/external/linux-6.12"}
output_dir=${KERNEL_OUT:-"$project_dir/build/linux-6.12"}
config="$project_dir/guest/kernel/ape.config"
cross_compile=${CROSS_COMPILE:-arm-linux-gnueabihf-}
operation=${1:-menuconfig}
lock_file="$project_dir/build/.kernel-output.lock"

case "$operation" in
menuconfig|defconfig) ;;
reconfigure) operation=defconfig ;;
*) echo "Usage: $0 [menuconfig|defconfig]" >&2; exit 2 ;;
esac

mkdir -p "$output_dir" "$project_dir/build"
exec 9>"$lock_file"
if ! flock -n 9; then
	echo "kernel output is busy: $output_dir" >&2
	exit 1
fi
"$project_dir/guest/kernel/apply-patches.sh" "$kernel_src"

make -C "$kernel_src" O="$output_dir" ARCH=arm \
	CROSS_COMPILE="$cross_compile" KCONFIG_ALLCONFIG="$config" allnoconfig
make -C "$kernel_src" O="$output_dir" ARCH=arm \
	CROSS_COMPILE="$cross_compile" olddefconfig

if [ "$operation" = defconfig ]; then
	echo "Kernel output configured from $config"
	exit 0
fi

make -C "$kernel_src" O="$output_dir" ARCH=arm \
	CROSS_COMPILE="$cross_compile" menuconfig
make -C "$kernel_src" O="$output_dir" ARCH=arm \
	CROSS_COMPILE="$cross_compile" savedefconfig
if ! cmp -s "$output_dir/defconfig" "$config"; then
	cp "$output_dir/defconfig" "$config"
	echo "Updated $config"
else
	echo "Kernel configuration is unchanged"
fi
