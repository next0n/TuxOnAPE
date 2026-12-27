# SPDX-License-Identifier: BSD-3-Clause
# shellcheck shell=sh
# shellcheck disable=SC2154
# A managed test may temporarily replace the operator's restart policy.
# Callers supply runtime_dir, and may restore only after confirmed stop.

start_state_backup=
start_state_saved=0

verification_root()
{
	if [ "$(id -u)" -eq 0 ]; then
		"$@"
	else
		sudo -n "$@"
	fi
}

save_start_state()
{
	if [ -e "$runtime_dir/start.state" ] || [ -L "$runtime_dir/start.state" ]; then
		start_state_backup=$(mktemp "${TMPDIR:-/tmp}/ape-start-state.XXXXXX") || return 1
		if ! cp -- "$runtime_dir/start.state" "$start_state_backup"; then
			rm -f -- "$start_state_backup"
			start_state_backup=
			return 1
		fi
	fi
	start_state_saved=1
}

restore_start_state()
{
	[ "$start_state_saved" -eq 1 ] || return 0
	if [ -n "$start_state_backup" ]; then
		# The privileged shell expands its own positional arguments.
		# shellcheck disable=SC2016
		if ! verification_root sh -c '
			file=$1/start.state
			tmp=$(mktemp "$1/.test-start-state.XXXXXX") || exit 1
			trap '\''rm -f -- "$tmp"'\'' EXIT
			install -o root -g root -m 0644 "$2" "$tmp" &&
				mv -fT -- "$tmp" "$file"
		' sh "$runtime_dir" "$start_state_backup"; then
			echo "Could not restore restart policy; saved at $start_state_backup" >&2
			return 1
		fi
		rm -f -- "$start_state_backup" || return 1
		start_state_backup=
	else
		verification_root rm -f -- "$runtime_dir/start.state" || return 1
	fi
	start_state_saved=0
}
