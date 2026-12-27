#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause

# Resolve and validate inside the subshell before command substitution can
# strip trailing newlines from the physical path.
checkout_root()
(
	unset CDPATH
	cd -P -- "$1" || return 1
	case "$PWD" in
	*[[:space:]]*)
		echo "TuxOnAPE checkout paths must not contain whitespace" >&2
		return 1
		;;
	esac
	printf '%s\n' "$PWD"
)
