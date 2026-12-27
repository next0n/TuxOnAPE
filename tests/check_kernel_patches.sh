#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
checkpatch=$project_dir/external/linux-6.12/scripts/checkpatch.pl
temporary_dir=$(mktemp -d "${TMPDIR:-/tmp}/ape-checkpatch.XXXXXX")

trap 'rm -rf -- "$temporary_dir"' EXIT HUP INT TERM
cd "$temporary_dir"

for patch in "$project_dir"/guest/kernel/patches/*.patch; do
	# These are known findings in the tree-identical split of the original
	# hardware-tested patch. Keep exceptions local to their owning patch so
	# every other strict checkpatch category remains active.
	case $(basename "$patch") in
	0002-*) ignore=CAMELCASE,OPEN_ENDED_LINE ;;
	0003-*)
		ignore=FILE_PATH_CHANGES,CONFIG_DESCRIPTION,UNDOCUMENTED_DT_STRING
		;;
	0004-*)
		ignore=FILE_PATH_CHANGES,BRACES,MEMORY_BARRIER,UNDOCUMENTED_DT_STRING
		;;
	0005-*)
		ignore=FILE_PATH_CHANGES,CONFIG_DESCRIPTION,UNCOMMENTED_DEFINITION,MEMORY_BARRIER,UNDOCUMENTED_DT_STRING
		;;
	0006-*)
		# Patch 0017 documents these barriers in the resulting source.
		ignore=FILE_PATH_CHANGES,MEMORY_BARRIER,UNDOCUMENTED_DT_STRING
		;;
	0007-*) ignore=FILE_PATH_CHANGES,CONFIG_DESCRIPTION,UNDOCUMENTED_DT_STRING ;;
	0009-*) ignore=FILE_PATH_CHANGES,CONFIG_DESCRIPTION,UNDOCUMENTED_DT_STRING ;;
	0010-*) ignore=AVOID_BUG ;;
	*) ignore= ;;
	esac

	if [ -n "$ignore" ]; then
		"$checkpatch" --no-tree --strict \
			--root="$project_dir/external/linux-6.12" \
			--ignore "$ignore" "$patch"
	else
		"$checkpatch" --no-tree --strict \
			--root="$project_dir/external/linux-6.12" "$patch"
	fi
done
