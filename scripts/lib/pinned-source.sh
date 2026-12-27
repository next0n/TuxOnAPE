#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
# Shared fetch policy. Callers supply project_dir and pinned source identity.

ensure_pinned_source()
{
	: "${project_dir:?caller must set project_dir}"
	fetch_label=$1
	fetch_source=$2
	fetch_repository=$3
	fetch_ref=$4
	fetch_commit=$5
	fetch_policy=$6
	mkdir -p "$project_dir/build" "$(dirname -- "$fetch_source")"
	exec 9>"$project_dir/build/.fetch-$fetch_label.lock"
	flock 9 || return 1
	if [ -e "$fetch_source" ]; then
		[ -d "$fetch_source/.git" ] || {
			echo "$fetch_source is not a source checkout; preserving it" >&2
			return 1
		}
	else
		fetch_temporary=$(mktemp -d "${fetch_source}.fetch.XXXXXX") || return 1
		trap 'rm -rf -- "$fetch_temporary"' EXIT HUP INT TERM
		git clone --depth 1 --branch "$fetch_ref" "$fetch_repository" "$fetch_temporary" || return 1
		[ "$(git -C "$fetch_temporary" rev-parse HEAD)" = "$fetch_commit" ] || {
			echo "$fetch_label clone does not match pinned revision $fetch_commit" >&2
			return 1
		}
		if [ "$fetch_policy" = patched ]; then
			"$project_dir/guest/kernel/apply-patches.sh" "$fetch_temporary" || return 1
		fi
		mv -T -- "$fetch_temporary" "$fetch_source" || return 1
		trap - EXIT HUP INT TERM
	fi
	[ "$(git -C "$fetch_source" rev-parse HEAD)" = "$fetch_commit" ] || {
		echo "$fetch_label revision mismatch; preserving $fetch_source" >&2
		return 1
	}
	if [ "$fetch_policy" = clean ]; then
		fetch_changes=$(git -C "$fetch_source" status --porcelain --untracked-files=all) || return 1
		[ -z "$fetch_changes" ] || {
			echo "$fetch_label source has local changes; preserving them" >&2
			return 1
		}
	else
		# Accept only an intact prefix of project patches. Do not alter sources
		# here: the kernel build/configuration output lock guards application.
		"$project_dir/guest/kernel/apply-patches.sh" "$fetch_source" --check || return 1
	fi
	echo "Using $fetch_label source: $fetch_source ($fetch_commit)"
}
