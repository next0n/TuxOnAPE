#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
scope=${1:-complete}
case "$scope" in
complete|buildroot|ubuntu) ;;
*) echo "usage: $0 [complete|buildroot|ubuntu]" >&2; exit 2 ;;
esac
# The source path is resolved from the script directory.
# shellcheck disable=SC1090
. "$project_dir/guest/versions.env"
# shellcheck disable=SC1090
. "$project_dir/host/unfs3/version.env"

kernel_src=${KERNEL_SRC:-"$project_dir/external/linux-6.12"}
buildroot_src=${BUILDROOT_SRC:-"$project_dir/external/buildroot"}
unfs3_src=${UNFS3_SRC:-"$project_dir/external/unfs3"}
temporary_dir=

cleanup()
{
	[ -z "$temporary_dir" ] || rm -rf -- "$temporary_dir"
}
trap cleanup EXIT HUP INT TERM

verify_revision()
{
	name=$1
	source_dir=$2
	expected=$3

	if [ ! -d "$source_dir/.git" ]; then
		echo "$name source not found at $source_dir" >&2
		return 1
	fi
	actual=$(git -C "$source_dir" rev-parse HEAD)
	if [ "$actual" != "$expected" ]; then
		echo "$name revision mismatch:" >&2
		echo "  expected $expected" >&2
		echo "  found    $actual" >&2
		return 1
	fi
	echo "$name revision: $actual"
}

verify_revision Linux "$kernel_src" "$KERNEL_COMMIT"
if [ "$scope" != ubuntu ]; then
	verify_revision Buildroot "$buildroot_src" "$BUILDROOT_COMMIT"
fi
if [ "$scope" != buildroot ]; then
	verify_revision UNFS3 "$unfs3_src" "$UNFS3_COMMIT"
fi

temporary_dir=$(mktemp -d "${TMPDIR:-/tmp}/ape-source-check.XXXXXX")
expected_index="$temporary_dir/kernel-index"
GIT_INDEX_FILE=$expected_index git -C "$kernel_src" read-tree HEAD
for patch_file in "$project_dir"/guest/kernel/patches/*.patch; do
	GIT_INDEX_FILE=$expected_index git -C "$kernel_src" apply \
		--unidiff-zero --cached "$patch_file"
done
expected_tree=$(GIT_INDEX_FILE=$expected_index \
	git -C "$kernel_src" write-tree)
expected_paths="$temporary_dir/expected-paths"
git -C "$kernel_src" diff-tree --no-commit-id --name-only -r \
	HEAD "$expected_tree" | LC_ALL=C sort > "$expected_paths"

actual_paths="$temporary_dir/actual-paths"
git -C "$kernel_src" status --porcelain --untracked-files=all |
	sed 's/^...//' | LC_ALL=C sort > "$actual_paths"
if ! cmp -s "$expected_paths" "$actual_paths"; then
	echo "Linux source changes do not match the tracked patch set:" >&2
	diff -u "$expected_paths" "$actual_paths" >&2 || true
	exit 1
fi

while IFS= read -r path; do
	if ! git -C "$kernel_src" show "$expected_tree:$path" |
		cmp -s - "$kernel_src/$path"; then
		echo "Linux source differs from the tracked patch: $path" >&2
		exit 1
	fi
done < "$expected_paths"

if [ "$scope" != ubuntu ] &&
   [ -n "$(git -C "$buildroot_src" status --porcelain)" ]; then
	echo "Buildroot source has local modifications" >&2
	git -C "$buildroot_src" status --short >&2
	exit 1
fi
if [ "$scope" != buildroot ] &&
   [ -n "$(git -C "$unfs3_src" status --porcelain)" ]; then
	echo "UNFS3 source has local modifications" >&2
	git -C "$unfs3_src" status --short >&2
	exit 1
fi

git -C "$kernel_src" diff --check HEAD
echo "Linux patch set: verified ($(wc -l < "$expected_paths") paths)"
if [ "$scope" != ubuntu ]; then
	echo "Buildroot tree: clean"
fi
if [ "$scope" != buildroot ]; then
	echo "UNFS3 tree: clean"
fi
