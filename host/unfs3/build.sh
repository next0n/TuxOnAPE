#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/../..")
source_dir=${UNFS3_SRC:-"$project_dir/external/unfs3"}
# shellcheck source=scripts/lib/build-output.sh
. "$project_dir/scripts/lib/build-output.sh"
lock_build_output "${UNFS3_OUT:-"$project_dir/build/host/unfs3"}" "$project_dir" "$source_dir"
output_dir=$build_output
if [ "$#" -eq 1 ] && [ "$1" = --clean ]; then
	require_build_output unfs3 "$project_dir" clean
	rm -rf --one-file-system -- "$output_dir"
	exit 0
fi
source_copy="$output_dir/source"
object_dir="$output_dir/obj"
install_dir="$output_dir/install"
revision_file="$output_dir/source.revision"

if ! resolve_build_path -f "$source_dir" || [ ! -d "$build_path/.git" ]; then
	echo "UNFS3 source not found at $source_dir; run make fetch-unfs3" >&2
	exit 1
fi
source_dir=$build_path
reject_source_overlap "$source_dir" || { echo "UNFS3 output overlaps selected source" >&2; exit 1; }
if ! pkg-config --exists libtirpc; then
	echo "libtirpc development files are required to build UNFS3" >&2
	echo "Install them with: sudo apt-get install libtirpc-dev" >&2
	exit 1
fi
revision=$(git -C "$source_dir" rev-parse HEAD)
require_build_output unfs3 "$project_dir" build
for slot in "$source_copy" "$object_dir/Config" "$install_dir/sbin" \
	"$install_dir/share/man/man7" "$install_dir/share/man/man8" "$revision_file"; do
	check_fixed_build_path "$slot"
done
if [ ! -f "$revision_file" ] ||
   [ "$(sed -n '1p' "$revision_file")" != "$revision" ]; then
	rm -f -- "$revision_file"
	rm -rf --one-file-system -- "$source_copy" "$object_dir" "$install_dir"
	mkdir -p "$source_copy"
	temporary=$(mktemp "$output_dir/.source-preparation.XXXXXX")
	trap 'rm -f -- "$temporary"' EXIT
	git -C "$source_dir" archive --output="$temporary" "$revision"
	tar -x -f "$temporary" -C "$source_copy"
	(
		cd "$source_copy"
		./bootstrap
	)
	printf '%s\n' "$revision" > "$temporary"
	mv -fT -- "$temporary" "$revision_file"
	trap - EXIT
fi
automake_libdir=$(automake --print-libdir)
for auxiliary in install-sh config.guess config.sub; do
	if [ ! -x "$source_copy/$auxiliary" ]; then
		install -m 0755 "$automake_libdir/$auxiliary" \
			"$source_copy/$auxiliary"
	fi
done
mkdir -p "$object_dir" "$install_dir"
if [ ! -f "$object_dir/Makefile" ]; then
	(
		cd "$object_dir"
		"$source_copy/configure" --prefix="$install_dir"
	)
fi
make -C "$object_dir" "$@"
make -C "$object_dir" install
