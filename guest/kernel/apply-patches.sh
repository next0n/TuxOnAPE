#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/../..")
kernel_src=${1:-"$project_dir/external/linux-6.12"}
operation=${2:-apply}
case "$operation" in
apply|--check) ;;
*) echo "usage: $0 [SOURCE] [--check]" >&2; exit 2 ;;
esac
temporary_dir=

cleanup()
{
	[ -z "$temporary_dir" ] || rm -rf -- "$temporary_dir"
}
trap cleanup EXIT HUP INT TERM

if [ ! -f "$kernel_src/Makefile" ]; then
	echo "kernel source not found at $kernel_src" >&2
	exit 1
fi

if [ ! -d "$kernel_src/.git" ]; then
	echo "kernel source is not a Git work tree: $kernel_src" >&2
	exit 1
fi

temporary_dir=$(mktemp -d "${TMPDIR:-/tmp}/ape-patch-state.XXXXXX")
expected_index="$temporary_dir/kernel-index"
trees="$temporary_dir/trees"
actual_paths="$temporary_dir/actual-paths"

GIT_INDEX_FILE=$expected_index git -C "$kernel_src" read-tree HEAD
printf '0 %s\n' "$(GIT_INDEX_FILE=$expected_index \
	git -C "$kernel_src" write-tree)" > "$trees"
patch_count=0
for patch_file in "$project_dir"/guest/kernel/patches/*.patch; do
	if ! GIT_INDEX_FILE=$expected_index git -C "$kernel_src" apply \
		--whitespace=nowarn --unidiff-zero --cached "$patch_file"; then
		echo "tracked kernel patch cannot apply: $(basename "$patch_file")" >&2
		echo "kernel HEAD: $(git -C "$kernel_src" rev-parse HEAD)" >&2
		echo "preserving the existing source tree unchanged" >&2
		exit 1
	fi
	patch_count=$((patch_count + 1))
	printf '%s %s\n' "$patch_count" "$(GIT_INDEX_FILE=$expected_index \
		git -C "$kernel_src" write-tree)" >> "$trees"
done
final_tree=$(tail -n 1 "$trees" | awk '{print $2}')

git -C "$kernel_src" status --porcelain --untracked-files=all |
	sed 's/^...//' | LC_ALL=C sort > "$actual_paths"
applied=-1
while read -r count tree; do
	expected_paths="$temporary_dir/expected-paths-$count"
	git -C "$kernel_src" diff-tree --no-commit-id --name-only -r \
		HEAD "$tree" | LC_ALL=C sort > "$expected_paths"
	cmp -s "$expected_paths" "$actual_paths" || continue
	matches=true
	while IFS= read -r path; do
		if git -C "$kernel_src" cat-file -e "$tree:$path" 2>/dev/null; then
			if ! git -C "$kernel_src" show "$tree:$path" |
				cmp -s - "$kernel_src/$path"; then
				matches=false
				break
			fi
		elif [ -e "$kernel_src/$path" ]; then
			matches=false
			break
		fi
	done < "$expected_paths"
	if [ "$matches" = true ]; then
		applied=$count
		applied_tree=$tree
	fi
done < "$trees"

if [ "$applied" -lt 0 ]; then
	echo "kernel source does not match any complete tracked patch prefix" >&2
	echo "preserving the existing source tree unchanged" >&2
	echo "Inspect local edits and untracked files (including .orig/.rej backups):" >&2
	git -C "$kernel_src" status --short --untracked-files=all >&2
	exit 1
fi

[ "$operation" != --check ] || exit 0

if [ "$applied" -eq "$patch_count" ]; then
	echo "All $patch_count tracked kernel patches are already applied"
	exit 0
fi

# Use the same engine as validation. GNU patch can create .orig backups on
# offset/fuzzy hunks, which then invalidate an otherwise correct checkout.
# Applying the remaining delta together checks every affected file before
# writing; the caller's real Git index is left untouched.
pending_patch="$temporary_dir/pending.patch"
git -C "$kernel_src" diff-tree --no-ext-diff --no-textconv --binary -p \
	"$applied_tree" "$final_tree" > "$pending_patch"
echo "Applying tracked kernel patches $((applied + 1)) through $patch_count"
git -C "$kernel_src" apply --whitespace=nowarn "$pending_patch"
