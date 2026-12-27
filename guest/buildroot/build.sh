#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/../..")
buildroot_src=${BUILDROOT_SRC:-"$project_dir/external/buildroot"}
output_dir=${BUILDROOT_OUT:-"$project_dir/build/buildroot"}
download_dir=${BUILDROOT_DL:-"$project_dir/build/buildroot-downloads"}
defconfig="$project_dir/guest/buildroot/ape_defconfig"
lock_file="$project_dir/build/.buildroot-output.lock"

if [ ! -f "$buildroot_src/Makefile" ]; then
	echo "Buildroot source not found at $buildroot_src" >&2
	echo "Run 'make fetch-buildroot' first." >&2
	exit 1
fi

mkdir -p "$output_dir" "$project_dir/build"
exec 9>"$lock_file"
if ! flock -n 9; then
	echo "Buildroot output is busy: $output_dir" >&2
	exit 1
fi

make -C "$buildroot_src" O="$output_dir" BR2_EXTERNAL= \
	BR2_DEFCONFIG="$defconfig" \
	defconfig
# Inherit Make's jobserver or serial policy; do not invent a new job count.
make -C "$buildroot_src" O="$output_dir" BR2_EXTERNAL= \
	BR2_DL_DIR="$download_dir"
