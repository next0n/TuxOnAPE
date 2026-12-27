#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/../..")
# shellcheck disable=SC1090
. "$project_dir/guest/versions.env"
# shellcheck disable=SC1090
. "$project_dir/host/unfs3/version.env"

kernel_src=${KERNEL_SRC:-"$project_dir/external/linux-6.12"}
unfs3_src=${UNFS3_SRC:-"$project_dir/external/unfs3"}
ubuntu_rootfs=${UBUNTU_ROOTFS_OUT:-"$project_dir/build/ubuntu-rootfs"}
unfs3_out=${UNFS3_OUT:-"$project_dir/build/host/unfs3"}
output=${1:-"$project_dir/build/ape-image-manifest-ubuntu.txt"}
cross_compile=${CROSS_COMPILE:-arm-linux-gnueabihf-}

metadata_access()
{
	metadata_path=$1
	shift
	if [ -r "$metadata_path" ]; then
		"$@"
	else
		sudo -- "$@"
	fi
}

artifact()
{
	name=$1
	path=$2
	case "$name" in
	ubuntu_build_info|ubuntu_packages)
		metadata_access "$path" test -f "$path" || return 1
		size=$(metadata_access "$path" stat -c %s "$path") || return 1
		digest=$(metadata_access "$path" sha256sum "$path") || return 1
		;;
	*)
		[ -f "$path" ] || { echo "missing artifact: $path" >&2; return 1; }
		size=$(stat -c %s "$path") || return 1
		digest=$(sha256sum "$path") || return 1
		;;
	esac
	printf '%s.path=%s\n' "$name" "${path#"$project_dir/"}"
	printf '%s.size=%s\n' "$name" "$size"
	printf '%s.sha256=%s\n' "$name" "${digest%% *}"
}

KERNEL_SRC=$kernel_src UNFS3_SRC=$unfs3_src \
	"$project_dir/guest/verify-sources.sh" ubuntu >/dev/null

# Hold the cache lock while collecting provenance and hashes from the root.
exec 9>"$project_dir/build/.ubuntu-rootfs.lock"
flock -s 9
build_info="$ubuntu_rootfs/usr/share/tuxonape/build-info"
package_manifest="$ubuntu_rootfs/usr/share/tuxonape/packages.manifest"
if [ ! -r "$build_info" ] || [ ! -r "$package_manifest" ]; then
	echo "Reading protected Ubuntu provisioning metadata requires root access." >&2
fi
metadata_access "$build_info" test -f "$build_info" || {
	echo "missing Ubuntu build information: $build_info" >&2
	exit 1
}
ubuntu_info=$(metadata_access "$build_info" cat -- "$build_info")
ubuntu_field()
{
	printf '%s\n' "$ubuntu_info" | awk -v key="$1" '
		index($0, key "=") == 1 { value = substr($0, length(key) + 2); count++ }
		END { if (count != 1 || value == "") exit 1; print value }
	'
}
ubuntu_version=$(ubuntu_field ubuntu_base_version)
ubuntu_arch=$(ubuntu_field ubuntu_base_arch)
ubuntu_digest=$(ubuntu_field ubuntu_base_sha256)
ubuntu_snapshot=$(ubuntu_field ubuntu_apt_snapshot)

mkdir -p "$(dirname -- "$output")"
temporary=$(mktemp -- "$output.tmp.XXXXXX")
trap 'rm -f "$temporary"' EXIT HUP INT TERM
{
	echo "format=tuxonape-image-manifest-v2"
	echo "profile=ubuntu"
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
	printf 'unfs3.ref=%s\n' "$UNFS3_REF"
	printf 'unfs3.commit=%s\n' "$(git -C "$unfs3_src" rev-parse HEAD)"
	printf 'ubuntu.base.version=%s\n' "$ubuntu_version"
	printf 'ubuntu.base.arch=%s\n' "$ubuntu_arch"
	printf 'ubuntu.base.sha256=%s\n' "$ubuntu_digest"
	printf 'ubuntu.apt.snapshot=%s\n' "$ubuntu_snapshot"
	printf 'toolchain=%s\n' \
		"$("${cross_compile}gcc" -dumpfullversion -dumpversion)"
	artifact monitor "$project_dir/build/guest/monitor/monitor.bin"
	artifact kernel "$project_dir/build/linux-6.12/arch/arm/boot/zImage"
	artifact dtb "$project_dir/build/guest/dtb/tegra210-ape.dtb"
	artifact nfs_server "$unfs3_out/install/sbin/unfsd"
	artifact ubuntu_build_info "$build_info"
	artifact ubuntu_packages "$package_manifest"
} > "$temporary"
chmod 0644 "$temporary"
mv -fT "$temporary" "$output"
trap - EXIT HUP INT TERM
echo "Wrote $output"
