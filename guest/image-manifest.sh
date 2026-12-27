#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
# The source path is resolved from the script directory.
# shellcheck disable=SC1090
. "$project_dir/guest/versions.env"
kernel_src=${KERNEL_SRC:-"$project_dir/external/linux-6.12"}
buildroot_src=${BUILDROOT_SRC:-"$project_dir/external/buildroot"}
output=${1:-"$project_dir/build/ape-image-manifest.txt"}
cross_compile=${CROSS_COMPILE:-arm-linux-gnueabihf-}

"$project_dir/guest/verify-sources.sh" buildroot >/dev/null
mkdir -p "$(dirname -- "$output")"
temporary="$output.tmp.$$"
trap 'rm -f "$temporary"' EXIT HUP INT TERM

artifact()
{
	name=$1
	path=$2
	if [ ! -f "$path" ]; then
		echo "missing artifact: $path" >&2
		exit 1
	fi
	printf '%s.path=%s\n' "$name" "${path#"$project_dir/"}"
	printf '%s.size=%s\n' "$name" "$(stat -c %s "$path")"
	printf '%s.sha256=%s\n' "$name" "$(sha256sum "$path" | awk '{print $1}')"
}

{
	echo "format=tuxonape-image-manifest-v2"
	echo "profile=buildroot"
	printf 'project.commit=%s\n' "$(git -C "$project_dir" rev-parse HEAD)"
	if [ -n "$(git -C "$project_dir" status --porcelain)" ]; then
		echo "project.dirty=1"
	else
		echo "project.dirty=0"
	fi
	printf 'kernel.ref=%s\n' "$KERNEL_REF"
	printf 'kernel.commit=%s\n' "$(git -C "$kernel_src" rev-parse HEAD)"
	printf 'kernel.config.sha256=%s\n' \
		"$(sha256sum "$project_dir/guest/kernel/ape.config" | awk '{print $1}')"
	for patch_file in "$project_dir"/guest/kernel/patches/*.patch; do
		name=$(basename "$patch_file")
		printf 'kernel.patch.%s.sha256=%s\n' "$name" \
			"$(sha256sum "$patch_file" | awk '{print $1}')"
	done
	printf 'buildroot.ref=%s\n' "$BUILDROOT_REF"
	printf 'buildroot.commit=%s\n' \
		"$(git -C "$buildroot_src" rev-parse HEAD)"
	printf 'buildroot.config.sha256=%s\n' \
		"$(sha256sum "$project_dir/guest/buildroot/ape_defconfig" | awk '{print $1}')"
	printf 'toolchain=%s\n' \
		"$("${cross_compile}gcc" -dumpfullversion -dumpversion)"
	artifact monitor "$project_dir/build/guest/monitor/monitor.bin"
	artifact kernel "$project_dir/build/linux-6.12/arch/arm/boot/zImage"
	artifact dtb "$project_dir/build/guest/dtb/tegra210-ape.dtb"
	artifact rootfs "$project_dir/build/buildroot/images/rootfs.cpio"
	artifact nfsroot_recovery "$project_dir/build/guest/nfsroot/rootfs.cpio"
} > "$temporary"
chmod 0644 "$temporary"
mv -fT "$temporary" "$output"
trap - EXIT HUP INT TERM
echo "Wrote $output"
