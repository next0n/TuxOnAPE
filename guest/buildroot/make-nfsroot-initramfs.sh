#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/../..")
buildroot_out=${BUILDROOT_OUT:-"$project_dir/build/buildroot"}
source_archive="$buildroot_out/images/rootfs.cpio"
output_dir="$project_dir/build/guest/nfsroot"
output_archive="$output_dir/rootfs.cpio"
init_source="$project_dir/guest/buildroot/nfsroot-init"
temporary_dir=$(mktemp -d "${TMPDIR:-/tmp}/tuxonape-nfsroot.XXXXXX")
trap 'rm -rf -- "$temporary_dir"' EXIT HUP INT TERM

[ -f "$source_archive" ] || {
	echo "missing $source_archive; build the Buildroot guest first" >&2
	exit 1
}
command -v cpio >/dev/null 2>&1 || {
	echo "cpio is required to build the NFS-root recovery initramfs" >&2
	exit 1
}

mkdir -p "$output_dir"
cp "$source_archive" "$output_archive.tmp"
install -m 0755 "$init_source" "$temporary_dir/init"
(cd "$temporary_dir" && printf './init\n' | \
	cpio --quiet -o -A -H newc -F "$output_archive.tmp")
mv -fT "$output_archive.tmp" "$output_archive"
echo "NFS-root recovery initramfs: $output_archive"
