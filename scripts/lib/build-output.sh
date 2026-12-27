#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause

# Preserve even a trailing newline while resolving the path.
resolve_build_path()
{
	build_path=$(readlink "$1" -n -- "$2" && printf '.') || return 1
	build_path=${build_path%.}
}

reject_source_overlap()
{
	resolve_build_path -m "$1" || return 1
	case "$build_output/" in
	"${build_path%/}/"*) return 1 ;;
	esac
	case "$build_path/" in
	"${build_output%/}/"*) return 1 ;;
	esac
}

check_build_output_path()
{
	[ -n "$1" ] && resolve_build_path -m "$1" || return 1
	build_output=$build_path
	case "$2/" in
	"${build_output%/}/"*) echo "unsafe build output: $build_output" >&2; return 1 ;;
	esac
	case "$build_output" in
	"$2"/build/*) ;;
	"$2"/*) echo "unsafe build output inside checkout: $build_output" >&2; return 1 ;;
	esac
	shift 2
	for build_source do
		if ! reject_source_overlap "$build_source"; then
			echo "build output overlaps source: $build_output ($build_source)" >&2
			return 1
		fi
	done
}

# Keep the lock beside the canonical output, so clean cannot unlink it.
# The caller retains fd 9 through every operation on the output.
lock_build_output()
{
	check_build_output_path "$@" || return 1
	output_parent=${build_output%/*}
	mkdir -p -- "${output_parent:-/}" || return 1
	build_lock="$output_parent/.${build_output##*/}.build.lock"
	[ ! -L "$build_lock" ] || return 1
	exec 9>>"$build_lock" || return 1
	flock 9
}

refuse_build_output()
{
	echo "refusing to use $build_output as $1 output: select a dedicated empty directory" >&2
	return 1
}

# Upgrade only the old default caches, and require their original layout.
legacy_build_output()
{
	case "$1" in
	module)
		[ "$(readlink -- "$build_output/Kbuild")" = "$2/host/module/Kbuild" ] &&
		[ "$(readlink -- "$build_output/ape_linux_host.c")" = "$2/host/module/ape_linux_host.c" ] &&
		[ "$(readlink -- "$build_output/tegra_bwmgr_compat.h")" = "$2/host/module/tegra_bwmgr_compat.h" ] &&
		[ -f "$build_output/kernel-build-path" ] &&
		find "$build_output" -mindepth 1 -maxdepth 1 \
			! \( -name Kbuild -o -name tegra_bwmgr_compat.h -o -name 'ape_linux_host.*' \
			-o -name '.ape_linux_host.*.cmd' -o -name Module.symvers -o -name modules.order \
			-o -name '.Module.symvers.cmd' -o -name '.modules.order.cmd' \
			-o -name .tmp_versions -o -name kernel-build-path \) -print -quit
		;;
	unfs3)
		[ -f "$build_output/source.revision" ] &&
		[ -f "$build_output/source/bootstrap" ] && [ -f "$build_output/obj/Makefile" ] &&
		find "$build_output" -mindepth 1 -maxdepth 1 \
			! \( -name source -o -name obj -o -name install -o -name source.revision \
			-o -name .build.lock \) -print -quit
		;;
	esac
}

# Call under the output lock. Only a build may claim a fresh directory.
require_build_output()
{
	build_owner="$build_output/.tuxonape-build-output"
	if [ -e "$build_owner" ] || [ -L "$build_owner" ]; then
		if [ -f "$build_owner" ] && [ ! -L "$build_owner" ] &&
		   printf '%s\n' "$1" | cmp -s - "$build_owner"; then
			return 0
		fi
		refuse_build_output "$1"
		return 1
	fi
	if [ ! -e "$build_output" ] && [ "$3" = clean ]; then
		return 0
	fi
	build_ancestor=${build_output%/*}
	while [ -n "$build_ancestor" ]; do
		if [ -e "$build_ancestor/.tuxonape-build-output" ]; then
			refuse_build_output "$1"
			return 1
		fi
		build_ancestor=${build_ancestor%/*}
	done
	mkdir -p -- "$build_output" || return 1
	build_entry=$(find "$build_output" -mindepth 1 -maxdepth 1 -print -quit) || return 1
	if [ -n "$build_entry" ]; then
		if [ "$build_output" != "$2/build/host/$1" ] ||
		   ! legacy_entry=$(legacy_build_output "$1" "$2") ||
		   [ -n "$legacy_entry" ]; then
			refuse_build_output "$1"
			return 1
		fi
	elif [ "$3" = clean ]; then
		refuse_build_output "$1"
		return 1
	fi
	if [ "$3" = build ]; then
		( set -C; printf '%s\n' "$1" > "$build_owner" ) || return 1
	fi
}

# Fixed project cleanup targets must never follow an alias in their path.
check_fixed_build_path()
{
	if ! resolve_build_path -m "$1" || [ "$build_path" != "$1" ]; then
		echo "refusing redirected build path: $1" >&2
		return 1
	fi
}
